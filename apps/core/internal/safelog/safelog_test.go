package safelog

import (
	"bytes"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
	"strconv"
	"strings"
	"testing"
	"time"
)

func TestStartupEvents(t *testing.T) {
	cases := []struct {
		name  string
		event StartupEvent
		want  string
	}{
		{name: "invalid config", event: InvalidConfig, want: "startup.invalid_config"},
		{name: "invalid arguments", event: InvalidArguments, want: "startup.invalid_arguments"},
		{name: "framework failure", event: FrameworkFailure, want: "startup.framework_failed"},
		{name: "listen failure", event: ListenFailure, want: "startup.listen_failed"},
		{name: "serve failure", event: ServeFailure, want: "startup.serve_failed"},
		{name: "shutdown failure", event: ShutdownFailure, want: "startup.shutdown_failed"},
		{name: "runtime failure", event: RuntimeFailure, want: "startup.runtime_failed"},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			var sink bytes.Buffer
			logger := New(&sink)

			if err := logger.Startup(tc.event); err != nil {
				t.Fatalf("Startup: %v", err)
			}
			if err := logger.Err(); err != nil {
				t.Fatalf("Err after valid record: %v", err)
			}

			records := parseRecords(t, sink.Bytes())
			if len(records) != 1 {
				t.Fatalf("want one record, got %d", len(records))
			}
			verifyTrustedRecord(t, records[0])
			if records[0].Event != tc.want {
				t.Fatalf("event = %q, want %q", records[0].Event, tc.want)
			}
			if records[0].Level != "error" || records[0].Status != 0 {
				t.Fatalf("startup level/status = %q/%d, want error/0", records[0].Level, records[0].Status)
			}
		})
	}
}

func TestStartupInvalidEvent(t *testing.T) {
	var sink bytes.Buffer
	logger := New(&sink)

	for _, event := range []StartupEvent{0, 8, 255} {
		if err := logger.Startup(event); !errors.Is(err, ErrInvalidEvent) {
			t.Fatalf("Startup(%d) error = %v, want ErrInvalidEvent", event, err)
		}
	}
	if sink.Len() != 0 {
		t.Fatal("invalid events wrote output")
	}
	if err := logger.Err(); err != nil {
		t.Fatalf("invalid events poisoned the logger: %v", err)
	}

	if err := logger.Startup(InvalidConfig); err != nil {
		t.Fatalf("valid startup after invalid event: %v", err)
	}
	if got := len(parseRecords(t, sink.Bytes())); got != 1 {
		t.Fatalf("records after recovery = %d, want 1", got)
	}
}

func TestStartupIDsAreFresh(t *testing.T) {
	var sink bytes.Buffer
	logger := New(&sink)

	const count = 16
	for i := 0; i < count; i++ {
		if err := logger.Startup(InvalidConfig); err != nil {
			t.Fatalf("Startup %d: %v", i, err)
		}
	}

	seen := make(map[string]bool, count)
	for _, rec := range parseRecords(t, sink.Bytes()) {
		verifyTrustedRecord(t, rec)
		if seen[rec.RequestID] {
			t.Fatalf("duplicate request ID %q", rec.RequestID)
		}
		seen[rec.RequestID] = true
	}
	if len(seen) != count {
		t.Fatalf("unique IDs = %d, want %d", len(seen), count)
	}
}

func TestRequestIDEntropyFailure(t *testing.T) {
	canary := freshCanary(t)
	var sink bytes.Buffer
	logger := New(&sink)

	logger.newID = func() (string, error) {
		return "", errors.New(canary)
	}
	err := logger.Startup(InvalidConfig)
	if !errors.Is(err, ErrRequestID) {
		t.Fatalf("error = %v, want ErrRequestID", err)
	}
	if strings.Contains(err.Error(), canary) {
		t.Fatal("returned error exposed generator text")
	}
	if sink.Len() != 0 {
		t.Fatal("entropy failure wrote output")
	}
	if logger.Err() != nil {
		t.Fatal("entropy failure poisoned the sink")
	}

	logger.newID = func() (string, error) {
		return "ABCDEF0123456789ABCDEF0123456789", nil
	}
	if err := logger.Startup(InvalidArguments); !errors.Is(err, ErrRequestID) {
		t.Fatalf("malformed ID error = %v, want ErrRequestID", err)
	}
	if sink.Len() != 0 {
		t.Fatal("malformed ID wrote output")
	}

	const fixedID = "0123456789abcdef0123456789abcdef"
	logger.newID = func() (string, error) { return fixedID, nil }
	if err := logger.Startup(FrameworkFailure); err != nil {
		t.Fatalf("recovered startup: %v", err)
	}
	records := parseRecords(t, sink.Bytes())
	if len(records) != 1 || records[0].RequestID != fixedID {
		t.Fatalf("recovered record = %+v, want fixed ID", records)
	}
}

func TestStartupPanickingIDSource(t *testing.T) {
	cases := []struct {
		name  string
		value any
		leak  string
	}{
		{name: "panic", value: "startup-id-panic", leak: "startup-id-panic"},
		{name: "panic nil", value: nil},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			var sink bytes.Buffer
			logger := New(&sink)
			logger.newID = func() (string, error) {
				panic(tc.value)
			}

			err := logger.Startup(InvalidConfig)
			if !errors.Is(err, ErrRequestID) {
				t.Fatalf("error = %v, want ErrRequestID", err)
			}
			if tc.leak != "" && strings.Contains(err.Error(), tc.leak) {
				t.Fatal("returned error exposed panic text")
			}
			if sink.Len() != 0 {
				t.Fatal("panicking ID source wrote a record")
			}
			if logger.Err() != nil {
				t.Fatal("panicking ID source poisoned the sink")
			}
		})
	}
}

func TestSinkFailurePoisonsPermanently(t *testing.T) {
	canary := freshCanary(t)

	t.Run("nil sink", func(t *testing.T) {
		logger := New(nil)
		if err := logger.Startup(InvalidConfig); !errors.Is(err, ErrSink) {
			t.Fatalf("error = %v, want ErrSink", err)
		}
		if !errors.Is(logger.Err(), ErrSink) {
			t.Fatalf("Err = %v, want ErrSink", logger.Err())
		}
	})

	t.Run("write error", func(t *testing.T) {
		writer := &errorWriter{err: errors.New(canary)}
		logger := New(writer)

		err := logger.Startup(InvalidConfig)
		if !errors.Is(err, ErrSink) {
			t.Fatalf("error = %v, want ErrSink", err)
		}
		if strings.Contains(err.Error(), canary) {
			t.Fatal("returned error exposed sink text")
		}
		if writer.calls != 1 {
			t.Fatalf("write calls = %d, want 1", writer.calls)
		}
		if !errors.Is(logger.Err(), ErrSink) {
			t.Fatalf("Err = %v, want ErrSink", logger.Err())
		}

		if err := logger.Startup(InvalidArguments); !errors.Is(err, ErrSink) {
			t.Fatalf("second error = %v, want ErrSink", err)
		}
		if writer.calls != 1 {
			t.Fatalf("poisoned logger wrote again: calls = %d", writer.calls)
		}
	})

	t.Run("full write with error", func(t *testing.T) {
		writer := &fullErrorWriter{err: errors.New(canary)}
		logger := New(writer)

		if err := logger.Startup(InvalidConfig); !errors.Is(err, ErrSink) {
			t.Fatalf("error = %v, want ErrSink", err)
		}
		if writer.calls != 1 {
			t.Fatalf("write calls = %d, want 1", writer.calls)
		}
		if !errors.Is(logger.Err(), ErrSink) {
			t.Fatalf("logger Err = %v, want ErrSink", logger.Err())
		}
		// A full returned count is not a durability guarantee; the line is
		// complete here only because this test writer stores it before failing.
		data := writer.Bytes()
		if len(data) == 0 || data[len(data)-1] != '\n' {
			t.Fatalf("full write did not persist a complete line: %q", data)
		}
		if bytes.Contains(data, []byte(canary)) {
			t.Fatal("sink error text appeared in the complete line")
		}
		if err := logger.Startup(InvalidConfig); !errors.Is(err, ErrSink) {
			t.Fatalf("second error = %v, want ErrSink", err)
		}
		if writer.calls != 1 {
			t.Fatalf("poisoned logger wrote again: calls = %d", writer.calls)
		}
		if !bytes.Equal(writer.Bytes(), data) {
			t.Fatal("subsequent attempt appended to the complete record")
		}
	})

	t.Run("panic", func(t *testing.T) {
		writer := &panicWriter{value: canary}
		logger := New(writer)

		err := logger.Startup(InvalidConfig)
		if !errors.Is(err, ErrSink) {
			t.Fatalf("error = %v, want ErrSink", err)
		}
		if strings.Contains(err.Error(), canary) {
			t.Fatal("returned error exposed panic text")
		}
		if writer.calls != 1 {
			t.Fatalf("write calls = %d, want 1", writer.calls)
		}
		if err := logger.Startup(InvalidArguments); !errors.Is(err, ErrSink) {
			t.Fatalf("second error = %v, want ErrSink", err)
		}
		if writer.calls != 1 {
			t.Fatalf("poisoned logger wrote again: calls = %d", writer.calls)
		}
	})

	t.Run("panic nil", func(t *testing.T) {
		writer := &panicWriter{value: nil}
		logger := New(writer)

		err := logger.Startup(InvalidConfig)
		if !errors.Is(err, ErrSink) {
			t.Fatalf("error = %v, want ErrSink", err)
		}
		if writer.calls != 1 {
			t.Fatalf("write calls = %d, want 1", writer.calls)
		}
		if err := logger.Startup(InvalidArguments); !errors.Is(err, ErrSink) {
			t.Fatalf("second error = %v, want ErrSink", err)
		}
		if writer.calls != 1 {
			t.Fatalf("poisoned logger wrote again: calls = %d", writer.calls)
		}
	})

	t.Run("zero logger", func(t *testing.T) {
		var logger Logger
		if err := logger.Startup(InvalidConfig); !errors.Is(err, ErrSink) {
			t.Fatalf("error = %v, want ErrSink", err)
		}
		if !errors.Is(logger.Err(), ErrSink) {
			t.Fatalf("Err = %v, want ErrSink", logger.Err())
		}
	})
}

func TestShortWriteLeavesPrefixAndStops(t *testing.T) {
	writer := &shortWriter{}
	logger := New(writer)

	err := logger.Startup(InvalidConfig)
	if !errors.Is(err, ErrSink) {
		t.Fatalf("error = %v, want ErrSink", err)
	}
	if writer.calls != 1 {
		t.Fatalf("write calls = %d, want 1", writer.calls)
	}
	prefix := writer.Bytes()
	if len(prefix) == 0 {
		t.Fatal("short writer persisted no prefix")
	}
	if !json.Valid(prefix) {
		t.Fatalf("prefix is not the complete JSON object: %q", prefix)
	}
	if bytes.Contains(prefix, []byte("\n")) {
		t.Fatal("short write unexpectedly persisted the line terminator")
	}

	if err := logger.Startup(InvalidArguments); !errors.Is(err, ErrSink) {
		t.Fatalf("second error = %v, want ErrSink", err)
	}
	if writer.calls != 1 {
		t.Fatalf("poisoned logger wrote again: calls = %d", writer.calls)
	}
	if got := writer.Bytes(); !bytes.Equal(got, prefix) {
		t.Fatal("subsequent attempt appended to the partial prefix")
	}
}

func TestAllowlistPairs(t *testing.T) {
	const id = "0123456789abcdef0123456789abcdef"
	allowed := []struct {
		level  string
		event  string
		status int
	}{
		{level: "error", event: "startup.invalid_config", status: 0},
		{level: "error", event: "startup.invalid_arguments", status: 0},
		{level: "error", event: "startup.framework_failed", status: 0},
		{level: "error", event: "startup.listen_failed", status: 0},
		{level: "error", event: "startup.serve_failed", status: 0},
		{level: "error", event: "startup.shutdown_failed", status: 0},
		{level: "error", event: "startup.runtime_failed", status: 0},
		{level: "info", event: "request.completed", status: 204},
		{level: "info", event: "request.rejected", status: 404},
		{level: "error", event: "request.failed", status: 500},
		{level: "error", event: "request.panic", status: 500},
	}
	for _, tc := range allowed {
		if !validRecord(tc.level, tc.event, tc.status, id) {
			t.Fatalf("allowlist rejected %+v", tc)
		}
	}

	invalid := []struct {
		level  string
		event  string
		status int
		id     string
	}{
		{level: "info", event: "request.completed", status: 200, id: id},
		{level: "info", event: "request.completed", status: 500, id: id},
		{level: "error", event: "request.rejected", status: 404, id: id},
		{level: "info", event: "request.rejected", status: 500, id: id},
		{level: "error", event: "request.failed", status: 204, id: id},
		{level: "error", event: "request.panic", status: 200, id: id},
		{level: "info", event: "request.failed", status: 500, id: id},
		{level: "error", event: "request.completed", status: 204, id: id},
		{level: "error", event: "startup.invalid_config", status: 500, id: id},
		{level: "info", event: "startup.invalid_config", status: 0, id: id},
		{level: "error", event: "startup.unknown", status: 0, id: id},
		{level: "error", event: "request.failed", status: 500, id: ""},
		{level: "error", event: "request.failed", status: 500, id: strings.Repeat("A", 32)},
		{level: "error", event: "request.failed", status: 500, id: strings.Repeat("a", 31)},
	}
	for _, tc := range invalid {
		if validRecord(tc.level, tc.event, tc.status, tc.id) {
			t.Fatalf("allowlist accepted %+v", tc)
		}
	}

	var sink bytes.Buffer
	logger := New(&sink)
	if err := logger.record("info", "request.failed", 204, id); !errors.Is(err, errInvalidRecord) {
		t.Fatalf("record error = %v, want errInvalidRecord", err)
	}
	if sink.Len() != 0 || logger.Err() != nil {
		t.Fatal("invalid record wrote output or poisoned the sink")
	}
}

func TestRequestIDSourceFailures(t *testing.T) {
	canary := freshCanary(t)

	if _, err := newRequestIDFrom(nil); !errors.Is(err, ErrRequestID) {
		t.Fatalf("nil reader error = %v, want ErrRequestID", err)
	}
	if _, err := newRequestIDFrom(errorReader{err: errors.New(canary)}); !errors.Is(err, ErrRequestID) {
		t.Fatalf("reader error = %v, want ErrRequestID", err)
	}
	if _, err := newRequestIDFrom(strings.NewReader("short")); !errors.Is(err, ErrRequestID) {
		t.Fatalf("short reader error = %v, want ErrRequestID", err)
	}

	raw := bytes.NewReader([]byte{
		0x00, 0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07,
		0x08, 0x09, 0x0a, 0x0b, 0x0c, 0x0d, 0x0e, 0x0f,
	})
	id, err := newRequestIDFrom(raw)
	if err != nil {
		t.Fatalf("exact reader: %v", err)
	}
	if want := "000102030405060708090a0b0c0d0e0f"; id != want {
		t.Fatalf("id = %q, want %q", id, want)
	}
}

func parseRecords(t *testing.T, data []byte) []logRecord {
	t.Helper()
	if len(data) == 0 {
		return nil
	}
	if data[len(data)-1] != '\n' {
		t.Fatalf("record stream does not end with a newline: %q", data)
	}

	lines := strings.Split(strings.TrimSuffix(string(data), "\n"), "\n")
	records := make([]logRecord, 0, len(lines))
	for i, line := range lines {
		if line == "" {
			t.Fatalf("record %d is empty", i)
		}
		records = append(records, parseRecordLine(t, line))
	}
	return records
}

func parseRecordLine(t *testing.T, line string) logRecord {
	t.Helper()

	dec := json.NewDecoder(strings.NewReader(line))
	dec.UseNumber()
	if tok, err := dec.Token(); err != nil || tok != json.Delim('{') {
		t.Fatalf("record is not a JSON object: %q", line)
	}

	var rec logRecord
	seen := make(map[string]bool, 5)
	for dec.More() {
		keyToken, err := dec.Token()
		if err != nil {
			t.Fatalf("read key: %v", err)
		}
		key, ok := keyToken.(string)
		if !ok {
			t.Fatalf("non-string key: %q", line)
		}
		if seen[key] {
			t.Fatalf("duplicate key %q: %q", key, line)
		}
		seen[key] = true

		switch key {
		case "time":
			rec.Time = decodeString(t, dec)
		case "level":
			rec.Level = decodeString(t, dec)
		case "event":
			rec.Event = decodeString(t, dec)
		case "status":
			rec.Status = decodeInt(t, dec)
		case "request_id":
			rec.RequestID = decodeString(t, dec)
		default:
			t.Fatalf("untrusted key %q: %q", key, line)
		}
	}

	if tok, err := dec.Token(); err != nil || tok != json.Delim('}') {
		t.Fatalf("record object not closed: %q", line)
	}
	for _, key := range []string{"time", "level", "event", "status", "request_id"} {
		if !seen[key] {
			t.Fatalf("missing key %q: %q", key, line)
		}
	}
	if len(seen) != 5 {
		t.Fatalf("record has %d keys, want 5: %q", len(seen), line)
	}
	if _, err := dec.Token(); !errors.Is(err, io.EOF) {
		t.Fatalf("trailing JSON content: %q", line)
	}
	return rec
}

func decodeString(t *testing.T, dec *json.Decoder) string {
	t.Helper()
	var value any
	if err := dec.Decode(&value); err != nil {
		t.Fatalf("decode string: %v", err)
	}
	s, ok := value.(string)
	if !ok {
		t.Fatalf("field is not a string: %T", value)
	}
	return s
}

func decodeInt(t *testing.T, dec *json.Decoder) int {
	t.Helper()
	var value any
	if err := dec.Decode(&value); err != nil {
		t.Fatalf("decode integer: %v", err)
	}
	number, ok := value.(json.Number)
	if !ok {
		t.Fatalf("field is not a number: %T", value)
	}
	n, err := strconv.Atoi(number.String())
	if err != nil {
		t.Fatalf("status is not an integer: %q", number)
	}
	return n
}

// verifyTrustedRecord deliberately repeats the contract instead of calling the
// production allowlist or ID validator.
func verifyTrustedRecord(t *testing.T, rec logRecord) {
	t.Helper()

	if len(rec.RequestID) != 32 {
		t.Fatalf("request ID length = %d, want 32", len(rec.RequestID))
	}
	for i := 0; i < len(rec.RequestID); i++ {
		c := rec.RequestID[i]
		if (c < '0' || c > '9') && (c < 'a' || c > 'f') {
			t.Fatalf("request ID is not lowercase hex: %q", rec.RequestID)
		}
	}

	at, err := time.Parse(time.RFC3339Nano, rec.Time)
	if err != nil {
		t.Fatalf("time is not RFC3339Nano: %q", rec.Time)
	}
	if !strings.HasSuffix(rec.Time, "Z") || at.Location() != time.UTC {
		t.Fatalf("time is not UTC: %q", rec.Time)
	}
	if canonical := at.UTC().Format(time.RFC3339Nano); canonical != rec.Time {
		t.Fatalf("time is not canonical: %q != %q", rec.Time, canonical)
	}
	if age := time.Since(at); age < -time.Minute || age > time.Minute {
		t.Fatalf("time is not current: %q", rec.Time)
	}

	switch rec.Event {
	case "startup.invalid_config",
		"startup.invalid_arguments",
		"startup.framework_failed",
		"startup.listen_failed",
		"startup.serve_failed",
		"startup.shutdown_failed",
		"startup.runtime_failed":
		if rec.Level != "error" || rec.Status != 0 {
			t.Fatalf("startup pair = %q/%d, want error/0", rec.Level, rec.Status)
		}
	case "request.completed":
		if rec.Level != "info" || rec.Status != 204 {
			t.Fatalf("completed pair = %q/%d, want info/204", rec.Level, rec.Status)
		}
	case "request.rejected":
		if rec.Level != "info" || rec.Status != 404 {
			t.Fatalf("rejected pair = %q/%d, want info/404", rec.Level, rec.Status)
		}
	case "request.failed", "request.panic":
		if rec.Level != "error" || rec.Status != 500 {
			t.Fatalf("failure pair = %q/%d, want error/500", rec.Level, rec.Status)
		}
	default:
		t.Fatalf("untrusted event %q", rec.Event)
	}
}

func freshCanary(t *testing.T) string {
	t.Helper()
	var raw [16]byte
	if _, err := rand.Read(raw[:]); err != nil {
		t.Fatalf("generate canary: %v", err)
	}
	return "canary-" + hex.EncodeToString(raw[:])
}

type errorWriter struct {
	calls int
	err   error
}

func (w *errorWriter) Write([]byte) (int, error) {
	w.calls++
	return 0, w.err
}

type errorReader struct {
	err error
}

func (r errorReader) Read([]byte) (int, error) {
	return 0, r.err
}

type fullErrorWriter struct {
	calls int
	err   error
	buf   bytes.Buffer
}

func (w *fullErrorWriter) Write(p []byte) (int, error) {
	w.calls++
	_, _ = w.buf.Write(p)
	return len(p), w.err
}

func (w *fullErrorWriter) Bytes() []byte {
	return w.buf.Bytes()
}

type shortWriter struct {
	calls int
	buf   bytes.Buffer
}

func (w *shortWriter) Write(p []byte) (int, error) {
	w.calls++
	n := len(p) - 1
	if n < 0 {
		n = 0
	}
	_, _ = w.buf.Write(p[:n])
	return n, nil
}

func (w *shortWriter) Bytes() []byte {
	return w.buf.Bytes()
}

type panicWriter struct {
	calls int
	value any
}

func (w *panicWriter) Write([]byte) (int, error) {
	w.calls++
	panic(w.value)
}

type panicReader struct {
	value any
}

func (r panicReader) Read([]byte) (int, error) {
	panic(r.value)
}

var (
	_ io.Writer = (*errorWriter)(nil)
	_ io.Writer = (*fullErrorWriter)(nil)
	_ io.Writer = (*shortWriter)(nil)
	_ io.Writer = (*panicWriter)(nil)
)
