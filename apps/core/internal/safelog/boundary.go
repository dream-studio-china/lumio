package safelog

import (
	"context"
	"encoding/json"
	"net/http"
)

// Operation is the trusted work behind a Boundary. It receives no request,
// ResponseWriter or inbound identifier, so it cannot write a raw error,
// partial body or caller-controlled header.
type Operation func(context.Context) error

// Boundary runs one operation with fixed response and record policy. It is not
// a router and must stay behind the future literal health guard. It is safe for
// concurrent use when the operation is.
type Boundary struct {
	logger    *Logger
	operation Operation
}

// NewBoundary returns a boundary around operation. A nil logger, nil operation
// or poisoned logger fails closed with a generic 500; a nil logger or poisoned
// logger also prevents the operation from running.
func NewBoundary(logger *Logger, operation Operation) *Boundary {
	return &Boundary{logger: logger, operation: operation}
}

// ServeHTTP generates a fresh request ID, ignores all inbound identifiers,
// runs operation, writes exactly one five-field record and returns either an
// empty 204 or a generic correlated 500. Successful work whose record cannot
// be written also returns 500 so log loss is observable.
func (b *Boundary) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	if w == nil {
		return
	}
	w.Header().Set("Cache-Control", "no-store")
	w.Header().Del("X-Request-Id")

	ctx := context.Background()
	if r != nil {
		ctx = r.Context()
	}

	id, err := b.requestID()
	if err != nil {
		// With no generated ID, omit correlation_id and X-Request-Id rather
		// than borrowing a caller-provided value.
		writeGenericError(w, "")
		return
	}
	w.Header().Set("X-Request-Id", id)

	if b == nil || b.logger == nil {
		writeGenericError(w, id)
		return
	}
	if b.logger.Err() != nil {
		writeGenericError(w, id)
		return
	}
	if b.operation == nil {
		_ = b.logger.record(levelError, eventRequestFailed, statusFailure, id)
		writeGenericError(w, id)
		return
	}

	level := levelInfo
	event := eventRequestCompleted
	status := statusCompleted

	returned := false
	func() {
		defer func() {
			if !returned {
				_ = recover()
				level = levelError
				event = eventRequestPanic
				status = statusFailure
			}
		}()
		err := b.operation(ctx)
		returned = true
		if err != nil {
			level = levelError
			event = eventRequestFailed
			status = statusFailure
		}
	}()

	logErr := b.logger.record(level, event, status, id)
	if event == eventRequestCompleted {
		// A full byte count with a sink error still persisted a complete
		// record and poisons the sink. Keep 204 for this request so the
		// response matches that record; the next request is refused by the
		// preflight above.
		if logErr == nil || logErr == errSinkComplete {
			w.WriteHeader(statusCompleted)
			return
		}
		writeGenericError(w, id)
		return
	}
	writeGenericError(w, id)
}

// Reject denies a request without running an operation and without reading
// request data. It generates a fresh server ID, writes one request.rejected
// record at status 404, and returns an empty 404 with no redirect or Allow
// header. A nil boundary, nil or poisoned logger, or failed ID generation
// still denies the request; it never writes raw output or borrows a caller ID.
func (b *Boundary) Reject(w http.ResponseWriter) {
	if w == nil {
		return
	}
	w.Header().Set("Cache-Control", "no-store")
	w.Header().Set("X-Content-Type-Options", "nosniff")
	w.Header().Del("X-Request-Id")
	w.Header().Del("Location")
	w.Header().Del("Allow")

	id, err := b.requestID()
	if err != nil {
		w.WriteHeader(statusRejected)
		return
	}
	w.Header().Set("X-Request-Id", id)

	if b == nil || b.logger == nil || b.logger.Err() != nil {
		w.WriteHeader(statusRejected)
		return
	}
	// A record failure poisons the sink, but the denial itself is unchanged.
	_ = b.logger.record(levelInfo, eventRequestRejected, statusRejected, id)
	w.WriteHeader(statusRejected)
}

func (b *Boundary) requestID() (string, error) {
	if b != nil && b.logger != nil {
		return b.logger.requestID()
	}
	return safeRequestID(nil)
}

// writeGenericError emits only static text and the validated server ID.
func writeGenericError(w http.ResponseWriter, id string) {
	w.Header().Set("Cache-Control", "no-store")

	if id == "" {
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(statusFailure)
		_, _ = w.Write([]byte(`{"error":"internal_error"}`))
		return
	}

	body, err := json.Marshal(struct {
		Error         string `json:"error"`
		CorrelationID string `json:"correlation_id"`
	}{
		Error:         "internal_error",
		CorrelationID: id,
	})
	if err != nil {
		// The fields are fixed strings and a validated hex ID; this path is
		// unreachable. Keep the response generic rather than exposing err.
		body = []byte(`{"error":"internal_error"}`)
	}
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(statusFailure)
	_, _ = w.Write(body)
}
