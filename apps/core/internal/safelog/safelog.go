// Package safelog provides the foundation's fail-closed, constructed log and
// the request boundary for the local health ingress.
//
// A record contains exactly five fields: time, level, event, status and a
// server-generated request ID. Callers cannot supply a message, error text,
// panic value, stack, request field or arbitrary attribute. The logger has one
// sink and no fallback. Once the sink is nil, fails, short-writes or panics it
// is poisoned permanently; later records are refused rather than appended.
package safelog

import (
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"sync"
	"time"
)

// StartupEvent is a closed set of fixed startup failures.
type StartupEvent uint8

const (
	// InvalidConfig reports configuration rejected before listening.
	InvalidConfig StartupEvent = iota + 1
	// InvalidArguments reports command-line arguments rejected before listening.
	InvalidArguments
	// FrameworkFailure reports that the health application could not be built.
	FrameworkFailure
	// ListenFailure reports that the loopback listener could not be opened or
	// that the bound address was not the validated loopback target.
	ListenFailure
	// ServeFailure reports that the listener stopped with an unexpected error.
	ServeFailure
	// ShutdownFailure reports that graceful shutdown or application close failed.
	ShutdownFailure
	// RuntimeFailure reports a recovered panic that bypassed a fixed path.
	RuntimeFailure
)

// Event names are fixed here. They are not exported so callers cannot choose
// an arbitrary event string.
const (
	eventStartupInvalidConfig    = "startup.invalid_config"
	eventStartupInvalidArguments = "startup.invalid_arguments"
	eventStartupFrameworkFailure = "startup.framework_failed"
	eventStartupListenFailure    = "startup.listen_failed"
	eventStartupServeFailure     = "startup.serve_failed"
	eventStartupShutdownFailure  = "startup.shutdown_failed"
	eventStartupRuntimeFailure   = "startup.runtime_failed"

	eventRequestCompleted = "request.completed"
	eventRequestRejected  = "request.rejected"
	eventRequestFailed    = "request.failed"
	eventRequestPanic     = "request.panic"
)

const (
	levelInfo  = "info"
	levelError = "error"

	statusStartup   = 0 // not an HTTP status
	statusCompleted = http.StatusNoContent
	statusRejected  = http.StatusNotFound
	statusFailure   = http.StatusInternalServerError
)

// Errors are static. They never include sink, request, error or panic text.
var (
	// ErrSink reports a poisoned sink. The sink is never retried or replaced.
	// A complete line may have reached the sink before the error was reported.
	ErrSink = errors.New("safelog: sink failure")
	// ErrInvalidEvent reports a value outside the startup event set.
	ErrInvalidEvent = errors.New("safelog: invalid startup event")
	// ErrRequestID reports unavailable or malformed request ID entropy.
	ErrRequestID = errors.New("safelog: request identifier unavailable")

	errInvalidRecord = errors.New("safelog: invalid record")
	// errSinkComplete reports a writer that returned a full byte count and an
	// error. The line may exist, so the sink is poisoned, but a completed
	// request keeps its matching status. This is internal; Startup exposes
	// ErrSink.
	errSinkComplete = errors.New("safelog: complete line with sink error")
)

type logRecord struct {
	Time      string `json:"time"`
	Level     string `json:"level"`
	Event     string `json:"event"`
	Status    int    `json:"status"`
	RequestID string `json:"request_id"`
}

// Logger serializes complete records to one writer.
//
// New and Startup are safe for concurrent use. A zero Logger is unusable and
// reports ErrSink; it does not select a standard stream.
type Logger struct {
	mu       sync.Mutex
	sink     io.Writer
	poisoned bool
	newID    func() (string, error)
}

// New returns a logger bound to sink. A nil sink is poisoned immediately and
// is never replaced by stdout, stderr or a default logger.
func New(sink io.Writer) *Logger {
	l := &Logger{sink: sink, newID: newRequestID}
	if sink == nil {
		l.poisoned = true
	}
	return l
}

// Err reports ErrSink once the logger is permanently unusable, or if the
// logger has no sink. A healthy logger returns nil. No raw sink error is kept.
func (l *Logger) Err() error {
	if l == nil {
		return ErrSink
	}
	l.mu.Lock()
	defer l.mu.Unlock()
	if l.poisoned || l.sink == nil {
		return ErrSink
	}
	return nil
}

// Startup writes one fixed startup failure at error level with a fresh
// request ID and status 0. It returns ErrInvalidEvent for an unknown event,
// ErrRequestID when entropy is unavailable and ErrSink when the sink is or
// becomes unusable. Invalid events and entropy failures do not poison the sink.
func (l *Logger) Startup(event StartupEvent) error {
	name, ok := startupEventName(event)
	if !ok {
		return ErrInvalidEvent
	}
	if l == nil {
		return ErrSink
	}
	if l.Err() != nil {
		return ErrSink
	}

	id, err := l.requestID()
	if err != nil {
		return err
	}
	if err := l.record(levelError, name, statusStartup, id); err != nil {
		// Startup exposes only the permanent sink failure; a complete line
		// with an error is normalized to ErrSink.
		return ErrSink
	}
	return nil
}

// requestID obtains and validates fresh entropy. A nil logger or generator is
// treated as unavailable rather than replaced. A panicking source is converted
// to ErrRequestID.
func (l *Logger) requestID() (string, error) {
	if l == nil {
		return "", ErrRequestID
	}
	return safeRequestID(l.newID)
}

// safeRequestID converts a panicking, failing or malformed ID source into
// ErrRequestID. The completion flag also detects panic(nil) under
// GODEBUG=panicnil=1, where recover returns nil.
func safeRequestID(source func() (string, error)) (id string, err error) {
	if source == nil {
		source = newRequestID
	}

	completed := false
	defer func() {
		if !completed {
			_ = recover()
			id = ""
			err = ErrRequestID
		}
	}()

	id, err = source()
	if err != nil || !validRequestID(id) {
		return "", ErrRequestID
	}
	completed = true
	return id, nil
}

// record validates the complete allowlist before constructing one flat JSON
// object. No untrusted value reaches the writer.
func (l *Logger) record(level, event string, status int, id string) error {
	if l == nil {
		return ErrSink
	}
	if !validRecord(level, event, status, id) {
		return errInvalidRecord
	}

	out := logRecord{
		Time:      time.Now().UTC().Format(time.RFC3339Nano),
		Level:     level,
		Event:     event,
		Status:    status,
		RequestID: id,
	}
	line, err := json.Marshal(out)
	if err != nil {
		return errInvalidRecord
	}
	line = append(line, '\n')
	return l.write(line)
}

// write holds the mutex over the single sink call. A returned byte count is not
// a durability guarantee: a writer may accept every byte and still return an
// error. That case poisons the sink and returns errSinkComplete so a completed
// request can keep its matching status. Errors, short counts and panics poison
// and return ErrSink. Bytes already written are not truncated, retried or
// followed by another record.
func (l *Logger) write(line []byte) (err error) {
	l.mu.Lock()
	defer l.mu.Unlock()

	if l.poisoned || l.sink == nil {
		l.poisoned = true
		return ErrSink
	}

	returned := false
	defer func() {
		if !returned {
			_ = recover()
			l.poisoned = true
			err = ErrSink
		}
	}()

	n, writeErr := l.sink.Write(line)
	returned = true
	if writeErr == nil && n == len(line) {
		return nil
	}

	l.poisoned = true
	if n == len(line) {
		return errSinkComplete
	}
	return ErrSink
}

func startupEventName(event StartupEvent) (string, bool) {
	switch event {
	case InvalidConfig:
		return eventStartupInvalidConfig, true
	case InvalidArguments:
		return eventStartupInvalidArguments, true
	case FrameworkFailure:
		return eventStartupFrameworkFailure, true
	case ListenFailure:
		return eventStartupListenFailure, true
	case ServeFailure:
		return eventStartupServeFailure, true
	case ShutdownFailure:
		return eventStartupShutdownFailure, true
	case RuntimeFailure:
		return eventStartupRuntimeFailure, true
	default:
		return "", false
	}
}

func validRecord(level, event string, status int, id string) bool {
	if !validRequestID(id) {
		return false
	}
	switch event {
	case eventStartupInvalidConfig,
		eventStartupInvalidArguments,
		eventStartupFrameworkFailure,
		eventStartupListenFailure,
		eventStartupServeFailure,
		eventStartupShutdownFailure,
		eventStartupRuntimeFailure:
		return level == levelError && status == statusStartup
	case eventRequestCompleted:
		return level == levelInfo && status == statusCompleted
	case eventRequestRejected:
		return level == levelInfo && status == statusRejected
	case eventRequestFailed, eventRequestPanic:
		return level == levelError && status == statusFailure
	default:
		return false
	}
}

// newRequestID reads crypto/rand.Reader directly so a reader failure returns
// ErrRequestID. crypto/rand.Read aborts the process on failure in this Go
// version, which would bypass the logger's static failure path.
func newRequestID() (string, error) {
	return newRequestIDFrom(rand.Reader)
}

func newRequestIDFrom(reader io.Reader) (string, error) {
	if reader == nil {
		return "", ErrRequestID
	}
	var raw [16]byte
	if _, err := io.ReadFull(reader, raw[:]); err != nil {
		return "", ErrRequestID
	}
	return hex.EncodeToString(raw[:]), nil
}

func validRequestID(id string) bool {
	if len(id) != 32 {
		return false
	}
	for i := 0; i < len(id); i++ {
		c := id[i]
		if (c < '0' || c > '9') && (c < 'a' || c > 'f') {
			return false
		}
	}
	return true
}
