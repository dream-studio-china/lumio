package safelog

import (
	"bytes"
	"context"
	"crypto/rand"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
)

func TestBoundaryCompleted(t *testing.T) {
	canary := freshCanary(t)
	var sink bytes.Buffer
	logger := New(&sink)

	calls := 0
	boundary := NewBoundary(logger, func(context.Context) error {
		calls++
		return nil
	})

	rec := httptest.NewRecorder()
	boundary.ServeHTTP(rec, newBoundaryRequest(canary))

	headerID := requireCompleted(t, rec)
	assertForgedIDsRejected(t, headerID)
	if calls != 1 {
		t.Fatalf("operation calls = %d, want 1", calls)
	}
	if logger.Err() != nil {
		t.Fatalf("logger Err = %v", logger.Err())
	}

	records := parseRecords(t, sink.Bytes())
	if len(records) != 1 {
		t.Fatalf("records = %d, want 1", len(records))
	}
	verifyTrustedRecord(t, records[0])
	if records[0].Event != "request.completed" || records[0].Level != "info" || records[0].Status != 204 {
		t.Fatalf("completed record = %+v", records[0])
	}
	if records[0].RequestID != headerID {
		t.Fatalf("log ID %q != header ID %q", records[0].RequestID, headerID)
	}
	if bytes.Contains(sink.Bytes(), []byte(canary)) {
		t.Fatal("request canary appeared in the log")
	}
}

func TestBoundaryReject(t *testing.T) {
	t.Run("empty correlated 404", func(t *testing.T) {
		var sink bytes.Buffer
		logger := New(&sink)
		calls := 0
		boundary := NewBoundary(logger, func(context.Context) error {
			calls++
			return nil
		})

		rec := httptest.NewRecorder()
		rec.Header().Set("X-Request-Id", forgedID)
		rec.Header().Set("Location", "https://example.invalid/")
		boundary.Reject(rec)

		if rec.Code != http.StatusNotFound {
			t.Fatalf("status = %d, want 404", rec.Code)
		}
		if rec.Body.Len() != 0 {
			t.Fatalf("rejected body = %q, want empty", rec.Body.String())
		}
		if calls != 0 {
			t.Fatal("rejection ran the operation")
		}
		if got := rec.Header().Get("Location"); got != "" {
			t.Fatalf("Location = %q, want none", got)
		}
		if got := rec.Header().Get("Allow"); got != "" {
			t.Fatalf("Allow = %q, want none", got)
		}
		if got := rec.Header().Get("Cache-Control"); got != "no-store" {
			t.Fatalf("Cache-Control = %q, want no-store", got)
		}
		if got := rec.Header().Get("X-Content-Type-Options"); got != "nosniff" {
			t.Fatalf("X-Content-Type-Options = %q, want nosniff", got)
		}

		id := rec.Header().Get("X-Request-Id")
		verifyLowerHexID(t, id)
		assertForgedIDsRejected(t, id)

		records := parseRecords(t, sink.Bytes())
		if len(records) != 1 {
			t.Fatalf("records = %d, want 1", len(records))
		}
		verifyTrustedRecord(t, records[0])
		if records[0].Event != "request.rejected" || records[0].Level != "info" || records[0].Status != http.StatusNotFound {
			t.Fatalf("rejected record = %+v", records[0])
		}
		if records[0].RequestID != id {
			t.Fatalf("log ID %q != header ID %q", records[0].RequestID, id)
		}
	})

	t.Run("poisoned logger still denies", func(t *testing.T) {
		logger := New(nil)
		boundary := NewBoundary(logger, nil)
		rec := httptest.NewRecorder()
		boundary.Reject(rec)

		if rec.Code != http.StatusNotFound || rec.Body.Len() != 0 {
			t.Fatalf("rejection = %d/%q, want empty 404", rec.Code, rec.Body.String())
		}
		verifyLowerHexID(t, rec.Header().Get("X-Request-Id"))
		if !errors.Is(logger.Err(), ErrSink) {
			t.Fatalf("logger Err = %v, want ErrSink", logger.Err())
		}
	})

	t.Run("nil logger still denies", func(t *testing.T) {
		boundary := NewBoundary(nil, nil)
		rec := httptest.NewRecorder()
		boundary.Reject(rec)

		if rec.Code != http.StatusNotFound || rec.Body.Len() != 0 {
			t.Fatalf("rejection = %d/%q, want empty 404", rec.Code, rec.Body.String())
		}
		verifyLowerHexID(t, rec.Header().Get("X-Request-Id"))
	})

	t.Run("nil boundary still denies", func(t *testing.T) {
		var boundary *Boundary
		rec := httptest.NewRecorder()
		boundary.Reject(rec)

		if rec.Code != http.StatusNotFound || rec.Body.Len() != 0 {
			t.Fatalf("rejection = %d/%q, want empty 404", rec.Code, rec.Body.String())
		}
		verifyLowerHexID(t, rec.Header().Get("X-Request-Id"))
	})

	t.Run("entropy failure denies without an ID", func(t *testing.T) {
		canary := freshCanary(t)
		var sink bytes.Buffer
		logger := New(&sink)
		logger.newID = func() (string, error) {
			return "", errors.New(canary)
		}
		boundary := NewBoundary(logger, nil)

		rec := httptest.NewRecorder()
		boundary.Reject(rec)

		if rec.Code != http.StatusNotFound || rec.Body.Len() != 0 {
			t.Fatalf("rejection = %d/%q, want empty 404", rec.Code, rec.Body.String())
		}
		if id := rec.Header().Get("X-Request-Id"); id != "" {
			t.Fatalf("X-Request-Id = %q, want empty", id)
		}
		if sink.Len() != 0 {
			t.Fatal("entropy failure wrote a record")
		}
		if strings.Contains(rec.Body.String(), canary) {
			t.Fatal("entropy error text appeared in the response")
		}
		if logger.Err() != nil {
			t.Fatal("entropy failure poisoned the logger")
		}
	})

	t.Run("sink loss still denies once", func(t *testing.T) {
		writer := &shortWriter{}
		logger := New(writer)
		boundary := NewBoundary(logger, nil)

		rec := httptest.NewRecorder()
		boundary.Reject(rec)
		firstID := rec.Header().Get("X-Request-Id")
		verifyLowerHexID(t, firstID)
		if rec.Code != http.StatusNotFound {
			t.Fatalf("status = %d, want 404", rec.Code)
		}
		if writer.calls != 1 {
			t.Fatalf("sink writes = %d, want 1", writer.calls)
		}
		if !errors.Is(logger.Err(), ErrSink) {
			t.Fatalf("logger Err = %v, want ErrSink", logger.Err())
		}
		prefix := writer.Bytes()

		rec = httptest.NewRecorder()
		boundary.Reject(rec)
		secondID := rec.Header().Get("X-Request-Id")
		verifyLowerHexID(t, secondID)
		if secondID == firstID {
			t.Fatal("request ID was reused")
		}
		if rec.Code != http.StatusNotFound {
			t.Fatalf("poisoned status = %d, want 404", rec.Code)
		}
		if writer.calls != 1 || !bytes.Equal(writer.Bytes(), prefix) {
			t.Fatal("poisoned sink was written again")
		}
	})
}

func TestBoundaryFailureAndPanic(t *testing.T) {
	cases := []struct {
		name      string
		event     string
		operation func(string) Operation
	}{
		{
			name:  "operation error",
			event: "request.failed",
			operation: func(canary string) Operation {
				return func(context.Context) error {
					return errors.New(canary)
				}
			},
		},
		{
			name:  "operation panic",
			event: "request.panic",
			operation: func(canary string) Operation {
				return func(context.Context) error {
					panic(canary)
				}
			},
		},
		{
			name:  "operation panic nil",
			event: "request.panic",
			operation: func(string) Operation {
				return func(context.Context) error {
					panic(nil)
				}
			},
		},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			canary := freshCanary(t)
			var sink bytes.Buffer
			logger := New(&sink)

			calls := 0
			boundary := NewBoundary(logger, func(ctx context.Context) error {
				calls++
				return tc.operation(canary)(ctx)
			})

			rec := httptest.NewRecorder()
			boundary.ServeHTTP(rec, newBoundaryRequest(canary))

			headerID := requireGeneric500(t, rec, true)
			assertForgedIDsRejected(t, headerID)
			if strings.Contains(rec.Body.String(), canary) {
				t.Fatal("raw operation value appeared in the response")
			}
			if calls != 1 {
				t.Fatalf("operation calls = %d, want 1", calls)
			}

			records := parseRecords(t, sink.Bytes())
			if len(records) != 1 {
				t.Fatalf("records = %d, want 1", len(records))
			}
			verifyTrustedRecord(t, records[0])
			if records[0].Event != tc.event || records[0].Level != "error" || records[0].Status != 500 {
				t.Fatalf("failure record = %+v", records[0])
			}
			if records[0].RequestID != headerID {
				t.Fatalf("log ID %q != header ID %q", records[0].RequestID, headerID)
			}
			if bytes.Contains(sink.Bytes(), []byte(canary)) {
				t.Fatal("raw operation value appeared in the log")
			}
			if logger.Err() != nil {
				t.Fatalf("logger Err = %v", logger.Err())
			}
		})
	}
}

func TestBoundaryEntropyFailure(t *testing.T) {
	canary := freshCanary(t)
	var sink bytes.Buffer
	logger := New(&sink)

	calls := 0
	boundary := NewBoundary(logger, func(context.Context) error {
		calls++
		return nil
	})

	logger.newID = func() (string, error) {
		return "", errors.New(canary)
	}
	rec := httptest.NewRecorder()
	rec.Header().Set("X-Request-Id", forgedID)
	boundary.ServeHTTP(rec, newBoundaryRequest(canary))

	requireGeneric500(t, rec, false)
	if strings.Contains(rec.Body.String(), canary) {
		t.Fatal("entropy error text appeared in the response")
	}
	if calls != 0 {
		t.Fatal("operation ran without a server ID")
	}
	if sink.Len() != 0 {
		t.Fatal("entropy failure wrote a record")
	}
	if logger.Err() != nil {
		t.Fatal("entropy failure poisoned the sink")
	}

	logger.newID = func() (string, error) { return strings.Repeat("A", 32), nil }
	rec = httptest.NewRecorder()
	boundary.ServeHTTP(rec, newBoundaryRequest(canary))
	requireGeneric500(t, rec, false)
	if calls != 0 || sink.Len() != 0 {
		t.Fatal("malformed ID ran the operation or wrote a record")
	}
}

func TestBoundaryUnavailableDependencies(t *testing.T) {
	canary := freshCanary(t)

	t.Run("nil logger", func(t *testing.T) {
		calls := 0
		boundary := NewBoundary(nil, func(context.Context) error {
			calls++
			return nil
		})
		rec := httptest.NewRecorder()
		boundary.ServeHTTP(rec, newBoundaryRequest(canary))

		headerID := requireGeneric500(t, rec, true)
		assertForgedIDsRejected(t, headerID)
		if calls != 0 {
			t.Fatal("operation ran without a logger")
		}
	})

	t.Run("poisoned logger", func(t *testing.T) {
		calls := 0
		logger := New(nil)
		boundary := NewBoundary(logger, func(context.Context) error {
			calls++
			return nil
		})
		rec := httptest.NewRecorder()
		boundary.ServeHTTP(rec, newBoundaryRequest(canary))

		requireGeneric500(t, rec, true)
		if calls != 0 {
			t.Fatal("operation ran with a poisoned logger")
		}
		if !errors.Is(logger.Err(), ErrSink) {
			t.Fatalf("logger Err = %v, want ErrSink", logger.Err())
		}
	})

	t.Run("zero logger", func(t *testing.T) {
		calls := 0
		var logger Logger
		boundary := NewBoundary(&logger, func(context.Context) error {
			calls++
			return nil
		})
		rec := httptest.NewRecorder()
		boundary.ServeHTTP(rec, newBoundaryRequest(canary))

		requireGeneric500(t, rec, true)
		if calls != 0 {
			t.Fatal("operation ran with a zero logger")
		}
	})

	t.Run("nil operation", func(t *testing.T) {
		var sink bytes.Buffer
		logger := New(&sink)
		boundary := NewBoundary(logger, nil)
		rec := httptest.NewRecorder()
		boundary.ServeHTTP(rec, newBoundaryRequest(canary))

		headerID := requireGeneric500(t, rec, true)
		records := parseRecords(t, sink.Bytes())
		if len(records) != 1 {
			t.Fatalf("records = %d, want 1", len(records))
		}
		verifyTrustedRecord(t, records[0])
		if records[0].Event != "request.failed" || records[0].RequestID != headerID {
			t.Fatalf("nil operation record = %+v", records[0])
		}
	})

	t.Run("nil boundary", func(t *testing.T) {
		var boundary *Boundary
		rec := httptest.NewRecorder()
		boundary.ServeHTTP(rec, newBoundaryRequest(canary))

		requireGeneric500(t, rec, true)
	})
}

func TestBoundaryLogLossFailsClosed(t *testing.T) {
	t.Run("short write", func(t *testing.T) {
		writer := &shortWriter{}
		logger := New(writer)
		calls := 0
		boundary := NewBoundary(logger, func(context.Context) error {
			calls++
			return nil
		})

		rec := httptest.NewRecorder()
		boundary.ServeHTTP(rec, newBoundaryRequest(freshCanary(t)))
		firstID := requireGeneric500(t, rec, true)
		if calls != 1 || writer.calls != 1 {
			t.Fatalf("calls = %d/%d, want 1/1", calls, writer.calls)
		}
		if !errors.Is(logger.Err(), ErrSink) {
			t.Fatalf("logger Err = %v, want ErrSink", logger.Err())
		}
		prefix := writer.Bytes()
		if len(prefix) == 0 || !json.Valid(prefix) || bytes.Contains(prefix, []byte("\n")) {
			t.Fatalf("unexpected corrupt prefix: %q", prefix)
		}

		rec = httptest.NewRecorder()
		boundary.ServeHTTP(rec, newBoundaryRequest(freshCanary(t)))
		secondID := requireGeneric500(t, rec, true)
		if secondID == firstID {
			t.Fatal("request ID was reused")
		}
		if calls != 1 || writer.calls != 1 {
			t.Fatalf("poisoned calls = %d/%d, want 1/1", calls, writer.calls)
		}
		if !bytes.Equal(writer.Bytes(), prefix) {
			t.Fatal("subsequent attempt appended to the partial record")
		}
	})

	t.Run("write error", func(t *testing.T) {
		canary := freshCanary(t)
		writer := &errorWriter{err: errors.New(canary)}
		logger := New(writer)
		calls := 0
		boundary := NewBoundary(logger, func(context.Context) error {
			calls++
			return nil
		})

		rec := httptest.NewRecorder()
		boundary.ServeHTTP(rec, newBoundaryRequest(canary))
		requireGeneric500(t, rec, true)
		if strings.Contains(rec.Body.String(), canary) {
			t.Fatal("sink error text appeared in the response")
		}
		if calls != 1 || writer.calls != 1 {
			t.Fatalf("calls = %d/%d, want 1/1", calls, writer.calls)
		}

		rec = httptest.NewRecorder()
		boundary.ServeHTTP(rec, newBoundaryRequest(freshCanary(t)))
		requireGeneric500(t, rec, true)
		if calls != 1 || writer.calls != 1 {
			t.Fatalf("poisoned calls = %d/%d, want 1/1", calls, writer.calls)
		}
	})

	t.Run("panic", func(t *testing.T) {
		canary := freshCanary(t)
		writer := &panicWriter{value: canary}
		logger := New(writer)
		calls := 0
		boundary := NewBoundary(logger, func(context.Context) error {
			calls++
			return nil
		})

		rec := httptest.NewRecorder()
		boundary.ServeHTTP(rec, newBoundaryRequest(canary))
		requireGeneric500(t, rec, true)
		if strings.Contains(rec.Body.String(), canary) {
			t.Fatal("sink panic text appeared in the response")
		}
		if calls != 1 || writer.calls != 1 {
			t.Fatalf("calls = %d/%d, want 1/1", calls, writer.calls)
		}

		rec = httptest.NewRecorder()
		boundary.ServeHTTP(rec, newBoundaryRequest(freshCanary(t)))
		requireGeneric500(t, rec, true)
		if calls != 1 || writer.calls != 1 {
			t.Fatalf("poisoned calls = %d/%d, want 1/1", calls, writer.calls)
		}
	})

	t.Run("panic nil", func(t *testing.T) {
		writer := &panicWriter{value: nil}
		logger := New(writer)
		calls := 0
		boundary := NewBoundary(logger, func(context.Context) error {
			calls++
			return nil
		})

		rec := httptest.NewRecorder()
		boundary.ServeHTTP(rec, newBoundaryRequest(freshCanary(t)))
		requireGeneric500(t, rec, true)
		if calls != 1 || writer.calls != 1 {
			t.Fatalf("calls = %d/%d, want 1/1", calls, writer.calls)
		}

		rec = httptest.NewRecorder()
		boundary.ServeHTTP(rec, newBoundaryRequest(freshCanary(t)))
		requireGeneric500(t, rec, true)
		if calls != 1 || writer.calls != 1 {
			t.Fatalf("poisoned calls = %d/%d, want 1/1", calls, writer.calls)
		}
	})
}

func TestBoundaryFullWriteErrorPreservesCompleted(t *testing.T) {
	canary := freshCanary(t)
	// The writer stores every byte before returning an error. A full count is
	// not a durability guarantee, but it does mean the complete line exists.
	writer := &fullErrorWriter{err: errors.New(canary)}
	logger := New(writer)
	calls := 0
	boundary := NewBoundary(logger, func(context.Context) error {
		calls++
		return nil
	})

	rec := httptest.NewRecorder()
	boundary.ServeHTTP(rec, newBoundaryRequest(canary))

	headerID := requireCompleted(t, rec)
	if calls != 1 || writer.calls != 1 {
		t.Fatalf("calls = %d/%d, want 1/1", calls, writer.calls)
	}
	if !errors.Is(logger.Err(), ErrSink) {
		t.Fatalf("logger Err = %v, want ErrSink", logger.Err())
	}
	data := writer.Bytes()
	records := parseRecords(t, data)
	if len(records) != 1 {
		t.Fatalf("records = %d, want 1", len(records))
	}
	verifyTrustedRecord(t, records[0])
	if records[0].Event != "request.completed" || records[0].Status != 204 || records[0].RequestID != headerID {
		t.Fatalf("completed record = %+v, want 204/%s", records[0], headerID)
	}
	if bytes.Contains(data, []byte(canary)) || strings.Contains(rec.Body.String(), canary) {
		t.Fatal("sink error text appeared in the record or response")
	}

	rec = httptest.NewRecorder()
	boundary.ServeHTTP(rec, newBoundaryRequest(freshCanary(t)))
	nextID := requireGeneric500(t, rec, true)
	if nextID == headerID {
		t.Fatal("request ID was reused after poisoning")
	}
	if calls != 1 || writer.calls != 1 {
		t.Fatalf("poisoned calls = %d/%d, want 1/1", calls, writer.calls)
	}
	if !bytes.Equal(writer.Bytes(), data) {
		t.Fatal("next request attempted another sink write")
	}
	if !errors.Is(logger.Err(), ErrSink) {
		t.Fatalf("logger Err after next request = %v, want ErrSink", logger.Err())
	}
}

func TestBoundaryOperationFailureWithSinkFailure(t *testing.T) {
	cases := []struct {
		name      string
		event     string
		operation func(string) Operation
	}{
		{
			name:  "operation error",
			event: "request.failed",
			operation: func(canary string) Operation {
				return func(context.Context) error {
					return errors.New(canary)
				}
			},
		},
		{
			name:  "operation panic",
			event: "request.panic",
			operation: func(canary string) Operation {
				return func(context.Context) error {
					panic(canary)
				}
			},
		},
		{
			name:  "operation panic nil",
			event: "request.panic",
			operation: func(string) Operation {
				return func(context.Context) error {
					panic(nil)
				}
			},
		},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			canary := freshCanary(t)
			writer := &shortWriter{}
			logger := New(writer)
			calls := 0
			boundary := NewBoundary(logger, func(ctx context.Context) error {
				calls++
				return tc.operation(canary)(ctx)
			})

			rec := httptest.NewRecorder()
			boundary.ServeHTTP(rec, newBoundaryRequest(canary))
			firstID := requireGeneric500(t, rec, true)
			if strings.Contains(rec.Body.String(), canary) {
				t.Fatal("operation value appeared in the failure response")
			}
			if calls != 1 || writer.calls != 1 {
				t.Fatalf("calls = %d/%d, want 1/1", calls, writer.calls)
			}
			if !errors.Is(logger.Err(), ErrSink) {
				t.Fatalf("logger Err = %v, want ErrSink", logger.Err())
			}
			prefix := writer.Bytes()
			if len(prefix) == 0 || !json.Valid(prefix) || bytes.Contains(prefix, []byte("\n")) {
				t.Fatalf("unexpected corrupt prefix: %q", prefix)
			}
			if bytes.Contains(prefix, []byte(canary)) {
				t.Fatal("operation value appeared in the log prefix")
			}
			record := parseRecordLine(t, string(prefix))
			verifyTrustedRecord(t, record)
			if record.Event != tc.event || record.Status != 500 || record.RequestID != firstID {
				t.Fatalf("short-written record = %+v, want %q/500/%s", record, tc.event, firstID)
			}

			rec = httptest.NewRecorder()
			boundary.ServeHTTP(rec, newBoundaryRequest(freshCanary(t)))
			secondID := requireGeneric500(t, rec, true)
			if secondID == firstID {
				t.Fatal("request ID was reused")
			}
			if calls != 1 || writer.calls != 1 {
				t.Fatalf("poisoned calls = %d/%d, want 1/1", calls, writer.calls)
			}
			if !bytes.Equal(writer.Bytes(), prefix) {
				t.Fatal("subsequent attempt appended to the partial record")
			}
		})
	}
}

func TestBoundaryConcurrentShortWrite(t *testing.T) {
	const requests = 64
	canary := freshCanary(t)
	writer := &shortWriter{}
	logger := New(writer)

	var operationCalls atomic.Int64
	boundary := NewBoundary(logger, func(context.Context) error {
		operationCalls.Add(1)
		return nil
	})

	start := make(chan struct{})
	results := make(chan *httptest.ResponseRecorder, requests)
	var wg sync.WaitGroup
	for i := 0; i < requests; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			<-start
			rec := httptest.NewRecorder()
			boundary.ServeHTTP(rec, newBoundaryRequest(canary))
			results <- rec
		}()
	}
	close(start)
	wg.Wait()
	close(results)

	ids := make(map[string]bool, requests)
	for rec := range results {
		id := requireGeneric500(t, rec, true)
		if ids[id] {
			t.Fatalf("duplicate response ID %q", id)
		}
		ids[id] = true
		if strings.Contains(rec.Body.String(), canary) {
			t.Fatal("request canary appeared in a failure response")
		}
	}

	if len(ids) != requests {
		t.Fatalf("unique response IDs = %d, want %d", len(ids), requests)
	}
	if writer.calls != 1 {
		t.Fatalf("sink write attempts = %d, want exactly 1", writer.calls)
	}
	if operationCalls.Load() < 1 {
		t.Fatal("no operation reached the short write")
	}
	if !errors.Is(logger.Err(), ErrSink) {
		t.Fatalf("logger Err = %v, want ErrSink", logger.Err())
	}
	prefix := writer.Bytes()
	if len(prefix) == 0 || !json.Valid(prefix) || bytes.Contains(prefix, []byte("\n")) {
		t.Fatalf("unexpected corrupt prefix: %q", prefix)
	}
	if bytes.Contains(prefix, []byte(canary)) {
		t.Fatal("request canary appeared in the log prefix")
	}
}

func TestBoundaryPanickingIDSource(t *testing.T) {
	cases := []struct {
		name  string
		value any
	}{
		{name: "panic", value: "id-source-panic"},
		{name: "panic nil", value: nil},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			var sink bytes.Buffer
			logger := New(&sink)
			logger.newID = func() (string, error) {
				panic(tc.value)
			}
			calls := 0
			boundary := NewBoundary(logger, func(context.Context) error {
				calls++
				return nil
			})

			rec := httptest.NewRecorder()
			boundary.ServeHTTP(rec, newBoundaryRequest(freshCanary(t)))
			requireGeneric500(t, rec, false)
			if strings.Contains(rec.Body.String(), "id-source-panic") {
				t.Fatal("panic value appeared in the response")
			}
			if calls != 0 {
				t.Fatal("operation ran without a server ID")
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

func TestBoundaryPanickingIDFallback(t *testing.T) {
	cases := []struct {
		name  string
		value any
	}{
		{name: "panic", value: "fallback-panic"},
		{name: "panic nil", value: nil},
	}
	canary := freshCanary(t)
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			original := rand.Reader
			rand.Reader = panicReader{value: tc.value}
			t.Cleanup(func() { rand.Reader = original })

			calls := 0
			boundary := NewBoundary(nil, func(context.Context) error {
				calls++
				return nil
			})

			rec := httptest.NewRecorder()
			boundary.ServeHTTP(rec, newBoundaryRequest(canary))
			requireGeneric500(t, rec, false)
			if strings.Contains(rec.Body.String(), "fallback-panic") {
				t.Fatal("panic value appeared in the response")
			}
			if calls != 0 {
				t.Fatal("operation ran without a fallback ID")
			}
		})
	}
}

func TestBoundaryConcurrentRecords(t *testing.T) {
	canary := freshCanary(t)
	var sink bytes.Buffer
	logger := New(&sink)

	var completedCalls, failedCalls, panicCalls atomic.Int64
	completed := NewBoundary(logger, func(context.Context) error {
		completedCalls.Add(1)
		return nil
	})
	failed := NewBoundary(logger, func(context.Context) error {
		failedCalls.Add(1)
		return errors.New(canary)
	})
	panicked := NewBoundary(logger, func(context.Context) error {
		panicCalls.Add(1)
		panic(canary)
	})

	const perKind = 32
	boundaries := []struct {
		boundary   *Boundary
		event      string
		wantStatus int
	}{
		{boundary: completed, event: "request.completed", wantStatus: http.StatusNoContent},
		{boundary: failed, event: "request.failed", wantStatus: http.StatusInternalServerError},
		{boundary: panicked, event: "request.panic", wantStatus: http.StatusInternalServerError},
	}

	type result struct {
		event      string
		wantStatus int
		status     int
		id         string
		body       string
		cache      string
	}
	results := make(chan result, perKind*len(boundaries))
	startupErrs := make(chan error, 16)
	start := make(chan struct{})
	var wg sync.WaitGroup

	for i := 0; i < perKind; i++ {
		for _, tc := range boundaries {
			wg.Add(1)
			go func(tc struct {
				boundary   *Boundary
				event      string
				wantStatus int
			}) {
				defer wg.Done()
				<-start
				rec := httptest.NewRecorder()
				tc.boundary.ServeHTTP(rec, newBoundaryRequest(canary))
				results <- result{
					event:      tc.event,
					wantStatus: tc.wantStatus,
					status:     rec.Code,
					id:         rec.Header().Get("X-Request-Id"),
					body:       rec.Body.String(),
					cache:      rec.Header().Get("Cache-Control"),
				}
			}(tc)
		}
	}

	startupEvents := []StartupEvent{InvalidConfig, InvalidArguments, FrameworkFailure}
	for i := 0; i < 16; i++ {
		event := startupEvents[i%len(startupEvents)]
		wg.Add(1)
		go func() {
			defer wg.Done()
			<-start
			if err := logger.Startup(event); err != nil {
				startupErrs <- err
			}
		}()
	}

	close(start)
	wg.Wait()
	close(results)
	close(startupErrs)

	for err := range startupErrs {
		t.Errorf("startup: %v", err)
	}

	records := parseRecords(t, sink.Bytes())
	if want := perKind*len(boundaries) + 16; len(records) != want {
		t.Fatalf("records = %d, want %d", len(records), want)
	}

	byID := make(map[string]string, len(records))
	eventCounts := make(map[string]int)
	for _, rec := range records {
		verifyTrustedRecord(t, rec)
		if _, ok := byID[rec.RequestID]; ok {
			t.Fatalf("duplicate log ID %q", rec.RequestID)
		}
		byID[rec.RequestID] = rec.Event
		eventCounts[rec.Event]++
	}

	responseIDs := make(map[string]bool, perKind*len(boundaries))
	for result := range results {
		verifyLowerHexID(t, result.id)
		assertForgedIDsRejected(t, result.id)
		if responseIDs[result.id] {
			t.Fatalf("duplicate response ID %q", result.id)
		}
		responseIDs[result.id] = true

		if result.status != result.wantStatus {
			t.Fatalf("status = %d, want %d", result.status, result.wantStatus)
		}
		if result.cache != "no-store" {
			t.Fatalf("Cache-Control = %q, want no-store", result.cache)
		}
		if event := byID[result.id]; event != result.event {
			t.Fatalf("ID %q logged as %q, want %q", result.id, event, result.event)
		}

		if result.wantStatus == http.StatusNoContent {
			if result.body != "" {
				t.Fatalf("completed body = %q", result.body)
			}
			continue
		}
		wantBody := `{"error":"internal_error","correlation_id":"` + result.id + `"}`
		if result.body != wantBody {
			t.Fatalf("failure body = %q, want %q", result.body, wantBody)
		}
	}

	if len(responseIDs) != perKind*len(boundaries) {
		t.Fatalf("unique response IDs = %d, want %d", len(responseIDs), perKind*len(boundaries))
	}
	if got := eventCounts["request.completed"]; got != perKind {
		t.Fatalf("completed records = %d, want %d", got, perKind)
	}
	if got := eventCounts["request.failed"]; got != perKind {
		t.Fatalf("failed records = %d, want %d", got, perKind)
	}
	if got := eventCounts["request.panic"]; got != perKind {
		t.Fatalf("panic records = %d, want %d", got, perKind)
	}
	if got := eventCounts["startup.invalid_config"]; got != 6 {
		t.Fatalf("invalid config records = %d, want 6", got)
	}
	if got := eventCounts["startup.invalid_arguments"]; got != 5 {
		t.Fatalf("invalid arguments records = %d, want 5", got)
	}
	if got := eventCounts["startup.framework_failed"]; got != 5 {
		t.Fatalf("framework failure records = %d, want 5", got)
	}
	if got := completedCalls.Load(); got != perKind {
		t.Fatalf("completed operation calls = %d", got)
	}
	if got := failedCalls.Load(); got != perKind {
		t.Fatalf("failed operation calls = %d", got)
	}
	if got := panicCalls.Load(); got != perKind {
		t.Fatalf("panic operation calls = %d", got)
	}
	if logger.Err() != nil {
		t.Fatalf("logger Err = %v", logger.Err())
	}
	raw := sink.Bytes()
	if bytes.Contains(raw, []byte(canary)) {
		t.Fatal("operation canary appeared in the log")
	}
	if bytes.Contains(raw, []byte(forgedID)) || bytes.Contains(raw, []byte(forgedID2)) {
		t.Fatal("forged request ID appeared in the log")
	}
}

const (
	forgedID  = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
	forgedID2 = "ffffffffffffffffffffffffffffffff"
)

func requireCompleted(t *testing.T, rec *httptest.ResponseRecorder) string {
	t.Helper()
	if rec.Code != http.StatusNoContent {
		t.Fatalf("status = %d, want 204", rec.Code)
	}
	if rec.Body.Len() != 0 {
		t.Fatalf("completed body = %q, want empty", rec.Body.String())
	}
	if got := rec.Header().Get("Cache-Control"); got != "no-store" {
		t.Fatalf("Cache-Control = %q, want no-store", got)
	}
	id := rec.Header().Get("X-Request-Id")
	verifyLowerHexID(t, id)
	return id
}

func requireGeneric500(t *testing.T, rec *httptest.ResponseRecorder, wantID bool) string {
	t.Helper()
	if rec.Code != http.StatusInternalServerError {
		t.Fatalf("status = %d, want 500", rec.Code)
	}
	if got := rec.Header().Get("Content-Type"); got != "application/json" {
		t.Fatalf("Content-Type = %q, want application/json", got)
	}
	if got := rec.Header().Get("Cache-Control"); got != "no-store" {
		t.Fatalf("Cache-Control = %q, want no-store", got)
	}

	id := rec.Header().Get("X-Request-Id")
	if !wantID {
		if id != "" {
			t.Fatalf("X-Request-Id = %q, want empty", id)
		}
		if got := rec.Body.String(); got != `{"error":"internal_error"}` {
			t.Fatalf("body = %q, want generic error", got)
		}
		return ""
	}

	verifyLowerHexID(t, id)
	wantBody := `{"error":"internal_error","correlation_id":"` + id + `"}`
	if got := rec.Body.String(); got != wantBody {
		t.Fatalf("body = %q, want %q", got, wantBody)
	}
	return id
}

func newBoundaryRequest(canary string) *http.Request {
	req := httptest.NewRequest(http.MethodGet, "/up?token="+canary, strings.NewReader(canary))
	req.Header.Add("X-Request-Id", forgedID)
	req.Header.Add("X-Request-Id", forgedID2)
	req.Header.Add("X-Request-Id", "malformed-"+canary)
	req.Header.Set("Cookie", "session="+canary)
	req.Header.Set("X-Forwarded-For", canary)
	return req
}

func assertForgedIDsRejected(t *testing.T, id string) {
	t.Helper()
	if id == forgedID || id == forgedID2 {
		t.Fatalf("server reused forged ID %q", id)
	}
}

func verifyLowerHexID(t *testing.T, id string) {
	t.Helper()
	if len(id) != 32 {
		t.Fatalf("request ID length = %d, want 32: %q", len(id), id)
	}
	for i := 0; i < len(id); i++ {
		c := id[i]
		if (c < '0' || c > '9') && (c < 'a' || c > 'f') {
			t.Fatalf("request ID is not lowercase hex: %q", id)
		}
	}
}
