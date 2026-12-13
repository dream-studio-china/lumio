package main

import (
	"bufio"
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"os/exec"
	"runtime"
	"strconv"
	"strings"
	"syscall"
	"testing"
	"time"

	"app/bootstrap"
	"app/internal/safelog"
)

const (
	testMainFlag = "LUMIO_TEST_MAIN=1"

	// A valid deterministic APP_KEY: base64 of the bytes 1..32.
	testKeyPayload = "AQIDBAUGBwgJCgsMDQ4PEBESExQVFhcYGRobHB0eHyA="
	testKey        = "base64:" + testKeyPayload

	envCanary = "lumio-env-canary-9a7d"
	dbCanary  = "postgres://lumio-db-canary:secret@127.0.0.1:1/lumio"

	forgedRemoteID = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
)

// TestMain lets the test binary invoke the real main function in a subprocess,
// so startup and serving are tested without building a second harness. The
// diagnostic-sink branch injects a failing writer while the parent captures the
// child's actual stdout and stderr.
func TestMain(m *testing.M) {
	if sink := os.Getenv("LUMIO_TEST_DIAGNOSTIC_SINK"); sink != "" {
		var diagnostics io.Writer
		switch sink {
		case "error":
			diagnostics = failingSink{}
		case "panic":
			diagnostics = panickingSink{}
		default:
			os.Exit(90)
		}
		os.Exit(run(os.Args[1:], os.LookupEnv, diagnostics))
	}
	if os.Getenv("LUMIO_TEST_MAIN") == "1" {
		main()
		return
	}
	os.Exit(m.Run())
}

type failingSink struct{}

func (failingSink) Write([]byte) (int, error) {
	return 0, errors.New("diagnostic sink failure canary")
}

type panickingSink struct{}

func (panickingSink) Write([]byte) (int, error) {
	panic("diagnostic sink panic canary")
}

func TestMainRefusesInvalidInvocations(t *testing.T) {
	cases := []struct {
		name     string
		args     []string
		env      []string
		event    string
		canaries []string
	}{
		{
			name:     "serve argument is rejected",
			args:     []string{"serve"},
			env:      []string{"APP_KEY=" + testKey},
			event:    "startup.invalid_arguments",
			canaries: []string{testKey, testKeyPayload},
		},
		{
			name:     "serve options are rejected",
			args:     []string{"serve", "--host", "0.0.0.0", "--port", "8080"},
			env:      []string{"APP_KEY=" + testKey},
			event:    "startup.invalid_arguments",
			canaries: []string{testKey, testKeyPayload},
		},
		{
			name:     "help argument is rejected",
			args:     []string{"--help"},
			env:      []string{"APP_KEY=" + testKey},
			event:    "startup.invalid_arguments",
			canaries: []string{testKey, testKeyPayload},
		},
		{
			name:     "missing key",
			env:      []string{"LUMIO_EXTRA=" + envCanary},
			event:    "startup.invalid_config",
			canaries: []string{envCanary},
		},
		{
			name:     "malformed key",
			env:      []string{"APP_KEY=base64:lumio-key-canary-4c2e"},
			event:    "startup.invalid_config",
			canaries: []string{"lumio-key-canary-4c2e"},
		},
		{
			name:     "debug enabled",
			env:      []string{"APP_KEY=" + testKey, "APP_DEBUG=lumio-debug-canary-7f1a"},
			event:    "startup.invalid_config",
			canaries: []string{testKey, testKeyPayload, "lumio-debug-canary-7f1a"},
		},
		{
			name:     "non-loopback host",
			env:      []string{"APP_KEY=" + testKey, "SERVER_HOST=lumio-host-canary-3b8c"},
			event:    "startup.invalid_config",
			canaries: []string{testKey, testKeyPayload, "lumio-host-canary-3b8c"},
		},
		{
			name:     "malformed port",
			env:      []string{"APP_KEY=" + testKey, "SERVER_PORT=lumio-port-canary-6d2f"},
			event:    "startup.invalid_config",
			canaries: []string{testKey, testKeyPayload, "lumio-port-canary-6d2f"},
		},
		{
			name:     "arguments take precedence over invalid config",
			args:     []string{"migrate", "--force"},
			env:      []string{"APP_KEY=" + testKey, "SERVER_PORT=lumio-port-canary-6d2f"},
			event:    "startup.invalid_arguments",
			canaries: []string{testKey, testKeyPayload, "lumio-port-canary-6d2f"},
		},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			exit, stdout, stderr := runMain(t, tc.args, tc.env)
			if exit != 1 {
				t.Fatalf("exit status = %d, want 1", exit)
			}
			if len(stdout) != 0 {
				t.Fatal("unexpected stdout output")
			}
			assertDiagnostic(t, stderr, tc.event, tc.canaries)
		})
	}
}

func TestRunRejectsArgumentsBeforeConfiguration(t *testing.T) {
	exit := run([]string{"serve"}, func(string) (string, bool) {
		t.Fatal("argument rejection read configuration")
		return "", false
	}, io.Discard)
	if exit != 1 {
		t.Fatalf("exit status = %d, want 1", exit)
	}
}

func TestRunRecoversConfigurationPanic(t *testing.T) {
	cases := []struct {
		name  string
		value any
	}{
		{name: "panic", value: "lookup-panic-canary"},
		{name: "panic nil"},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			var sink bytes.Buffer
			code := run(nil, func(string) (string, bool) {
				panic(tc.value)
			}, &sink)
			if code != 1 {
				t.Fatalf("exit status = %d, want 1", code)
			}
			assertDiagnostic(t, sink.Bytes(), "startup.runtime_failed", []string{"lookup-panic-canary"})
		})
	}
}

func TestMainReportsBindFailure(t *testing.T) {
	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal("reserve loopback port failed")
	}
	defer listener.Close()
	port := listener.Addr().(*net.TCPAddr).Port

	exit, stdout, stderr := runMain(t, nil, []string{
		"APP_KEY=" + testKey,
		"SERVER_HOST=127.0.0.1",
		"SERVER_PORT=" + strconv.Itoa(port),
	})
	if exit != 1 {
		t.Fatalf("exit status = %d, want 1", exit)
	}
	if len(stdout) != 0 {
		t.Fatal("unexpected stdout output")
	}
	assertDiagnostic(t, stderr, "startup.listen_failed", []string{testKey, testKeyPayload})
}

func TestNewHealthRejectsInvalidKey(t *testing.T) {
	app, err := newHealth("not-a-key")
	if app != nil || !errors.Is(err, errHealthUnavailable) {
		t.Fatal("newHealth() returned a usable result for an invalid key")
	}
}

type closeApplication struct {
	err        error
	panics     bool
	panicValue any
}

func (closeApplication) ServeHTTP(http.ResponseWriter, *http.Request) {}

func (a closeApplication) Close() error {
	if a.panics {
		panic(a.panicValue)
	}
	return a.err
}

func TestCloseHealthSanitizesFailures(t *testing.T) {
	cases := []struct {
		name string
		app  application
	}{
		{name: "nil", app: nil},
		{name: "error", app: closeApplication{err: errors.New("close-error-canary")}},
		{name: "panic", app: closeApplication{panics: true, panicValue: "close-panic-canary"}},
		{name: "panic nil", app: closeApplication{panics: true}},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			err := closeHealth(tc.app)
			if !errors.Is(err, errHealthUnavailable) {
				t.Fatal("closeHealth() did not return the static unavailable error")
			}
			if strings.Contains(err.Error(), "canary") {
				t.Fatal("closeHealth() exposed raw close text")
			}
		})
	}
	if err := closeHealth(closeApplication{}); err != nil {
		t.Fatal("closeHealth() failed for a healthy application")
	}
}

// TestShutdownTimeoutExitsTwoWithBlockedStderr fills the child's stderr pipe
// until a health handler blocks inside the logger. SIGTERM must then produce a
// bounded exit 2 without re-entering that logger or waiting for application
// cleanup.
func TestShutdownTimeoutExitsTwoWithBlockedStderr(t *testing.T) {
	if runtime.GOOS == "windows" {
		t.Skip("SIGTERM is not available on Windows")
	}
	if testing.Short() {
		t.Skip("waits for the shutdown timeout")
	}

	reader, writer, err := os.Pipe()
	if err != nil {
		t.Fatal("create stderr pipe failed")
	}
	fillerDone := make(chan struct{})
	go func() {
		defer close(fillerDone)
		// Keep the write end full and blocked; a full pipe makes the child's
		// next record hold the logger mutex indefinitely.
		_, _ = writer.Write(make([]byte, 1<<20))
	}()
	defer func() {
		_ = reader.Close()
		<-fillerDone
		_ = writer.Close()
	}()

	port := freeLoopbackPort(t)
	addr := net.JoinHostPort("127.0.0.1", strconv.Itoa(port))
	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer cancel()

	var stdout bytes.Buffer
	process := startProcess(t, ctx, subprocessEnv(t, []string{
		"APP_KEY=" + testKey,
		"SERVER_HOST=127.0.0.1",
		"SERVER_PORT=" + strconv.Itoa(port),
	}), &stdout, writer)
	var blocked net.Conn
	defer func() {
		if blocked != nil {
			_ = blocked.Close()
		}
		if !process.exited() {
			_ = process.cmd.Process.Kill()
			<-process.done
		}
	}()

	waitForListener(t, process, addr)
	blocked = waitForBlockedHealth(t, addr)
	if err := process.cmd.Process.Signal(syscall.SIGTERM); err != nil {
		t.Fatal("signal server failed")
	}

	started := time.Now()
	err = process.waitWithin(t, shutdownTimeout+5*time.Second)
	elapsed := time.Since(started)
	var exit *exec.ExitError
	if !errors.As(err, &exit) || exit.ExitCode() != 2 {
		t.Fatal("server did not exit 2 within the shutdown bound")
	}
	if elapsed < shutdownTimeout-time.Second {
		t.Fatal("server exited before the shutdown timeout")
	}
	if stdout.Len() != 0 {
		t.Fatal("unexpected stdout output")
	}
}

// waitForBlockedHealth leaves the first connection open after its response
// deadline expires, so Shutdown still has an active handler to wait for.
func waitForBlockedHealth(t *testing.T, addr string) net.Conn {
	t.Helper()
	deadline := time.Now().Add(10 * time.Second)
	for time.Now().Before(deadline) {
		conn, err := net.DialTimeout("tcp", addr, 500*time.Millisecond)
		if err != nil {
			t.Fatal("dial health failed")
		}
		if err := conn.SetDeadline(time.Now().Add(500 * time.Millisecond)); err != nil {
			_ = conn.Close()
			t.Fatal("set health deadline failed")
		}
		if _, err := fmt.Fprintf(conn, "GET /up HTTP/1.1\r\nHost: %s\r\nConnection: close\r\n\r\n", addr); err != nil {
			_ = conn.Close()
			continue
		}
		resp, err := http.ReadResponse(bufio.NewReader(conn), &http.Request{Method: http.MethodGet})
		if err != nil {
			if netErr, ok := err.(net.Error); ok && netErr.Timeout() {
				_ = conn.SetDeadline(time.Time{})
				return conn
			}
			_ = conn.Close()
			continue
		}
		_, _ = io.Copy(io.Discard, resp.Body)
		_ = resp.Body.Close()
		_ = conn.Close()
	}
	t.Fatal("stderr pipe did not block a health handler")
	return nil
}

func TestDiagnosticFailureExitsTwoSilently(t *testing.T) {
	full, err := os.OpenFile("/dev/full", os.O_WRONLY, 0)
	if err != nil {
		t.Skip("/dev/full unavailable")
	}
	defer full.Close()

	cases := []struct {
		name string
		args []string
		env  []string
	}{
		{name: "invalid arguments", args: []string{"serve"}, env: []string{"APP_KEY=" + testKey}},
		{name: "invalid configuration", env: []string{"APP_KEY=base64:lumio-key-canary-4c2e"}},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
			defer cancel()

			cmd := exec.CommandContext(ctx, os.Args[0], tc.args...)
			cmd.Env = subprocessEnv(t, tc.env)
			var stdout bytes.Buffer
			cmd.Stdout = &stdout
			cmd.Stderr = full
			err := cmd.Run()
			if ctx.Err() != nil {
				t.Fatal("executable did not exit")
			}
			var exit *exec.ExitError
			if !errors.As(err, &exit) || exit.ExitCode() != 2 {
				t.Fatal("want exit status 2")
			}
			if stdout.Len() != 0 {
				t.Fatal("failed diagnostic wrote to stdout")
			}
		})
	}
}

func TestInjectedDiagnosticFailureExitsTwoSilently(t *testing.T) {
	for _, sink := range []string{"error", "panic"} {
		t.Run(sink, func(t *testing.T) {
			ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
			defer cancel()

			cmd := exec.CommandContext(ctx, os.Args[0])
			cmd.Env = []string{
				"GOCOVERDIR=" + t.TempDir(),
				"LUMIO_TEST_DIAGNOSTIC_SINK=" + sink,
				// A missing key keeps this on the fixed startup-failure path
				// instead of starting a listener that would wait for a signal.
			}
			var stdout, stderr bytes.Buffer
			cmd.Stdout = &stdout
			cmd.Stderr = &stderr
			err := cmd.Run()
			if ctx.Err() != nil {
				t.Fatal("executable did not exit")
			}
			var exit *exec.ExitError
			if !errors.As(err, &exit) || exit.ExitCode() != 2 {
				t.Fatal("want exit status 2")
			}
			if stdout.Len() != 0 || stderr.Len() != 0 {
				t.Fatal("failed diagnostic wrote raw output")
			}
		})
	}
}

func TestClosedStderrReaderExitsTwoSilently(t *testing.T) {
	if runtime.GOOS == "windows" {
		t.Skip("SIGPIPE is not available on Windows")
	}
	reader, writer, err := os.Pipe()
	if err != nil {
		t.Fatal("create stderr pipe failed")
	}
	if err := reader.Close(); err != nil {
		_ = writer.Close()
		t.Fatal("close stderr reader failed")
	}

	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	cmd := exec.CommandContext(ctx, os.Args[0])
	// Intentionally omit APP_KEY so a fixed startup record, not a listener,
	// reaches the closed pipe.
	cmd.Env = subprocessEnv(t, nil)
	var stdout bytes.Buffer
	cmd.Stdout = &stdout
	cmd.Stderr = writer
	if err := cmd.Start(); err != nil {
		_ = writer.Close()
		t.Fatal("start executable failed")
	}
	_ = writer.Close()
	err = cmd.Wait()
	if ctx.Err() != nil {
		t.Fatal("executable did not exit")
	}
	var exit *exec.ExitError
	if !errors.As(err, &exit) || exit.ExitCode() != 2 {
		t.Fatal("want exit status 2")
	}
	if stdout.Len() != 0 {
		t.Fatal("failed diagnostic wrote to stdout")
	}
}

type fakeHealth struct {
	status     int
	body       string
	panicNow   bool
	panicValue any
	writeNone  bool
	calls      int
	request    *http.Request
	bodyText   string
}

func (f *fakeHealth) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	f.calls++
	f.request = r
	if r.Body != nil {
		body, _ := io.ReadAll(r.Body)
		f.bodyText = string(body)
	}
	if f.panicNow {
		panic(f.panicValue)
	}
	if f.writeNone {
		return
	}
	status := f.status
	if status == 0 {
		status = http.StatusOK
	}
	w.WriteHeader(status)
	_, _ = io.WriteString(w, f.body)
}

func TestGuardOnlyExactHealth(t *testing.T) {
	canary := "lumio-guard-canary-5d2b"
	var sink bytes.Buffer
	logger := safelog.New(&sink)
	health := &fakeHealth{status: http.StatusOK, body: canary}
	handler := guard(logger, health)

	req := guardRequest(http.MethodGet, "/up")
	req.Header.Set("X-Request-Id", forgedRemoteID)
	req.Header.Set("Cookie", "session="+canary)
	req.Header.Set("X-Canary", canary)
	req.Body = io.NopCloser(strings.NewReader(canary))
	req.ContentLength = int64(len(canary))

	rec := httptest.NewRecorder()
	handler.ServeHTTP(rec, req)

	if rec.Code != http.StatusNoContent {
		t.Fatalf("status = %d, want 204", rec.Code)
	}
	if rec.Body.Len() != 0 {
		t.Fatal("completed body is not empty")
	}
	if got := rec.Header().Get("Cache-Control"); got != "no-store" {
		t.Fatal("Cache-Control is not no-store")
	}
	headerID := rec.Header().Get("X-Request-Id")
	if headerID == forgedRemoteID {
		t.Fatal("server reused a caller-supplied request ID")
	}
	verifyRequestID(t, headerID)
	if health.calls != 1 {
		t.Fatalf("health calls = %d, want 1", health.calls)
	}
	if health.request == nil {
		t.Fatal("health handler received no request")
	}
	if health.request.Method != http.MethodGet || health.request.RequestURI != "/up" || health.request.URL.Path != "/up" {
		t.Fatal("synthetic request is not a clean GET /up")
	}
	if health.request.URL.RawQuery != "" || health.request.URL.RawPath != "" {
		t.Fatal("synthetic request carried a query or encoded path")
	}
	if len(health.request.Header) != 0 {
		t.Fatal("synthetic request carried headers")
	}
	if health.request.Host != "localhost" || health.request.RemoteAddr != "127.0.0.1:0" {
		t.Fatal("synthetic request host or remote address is not fixed")
	}
	if health.bodyText != "" {
		t.Fatal("synthetic request body is not empty")
	}
	if strings.Contains(rec.Body.String(), canary) {
		t.Fatal("synthetic health body reached the caller")
	}

	rejections := []struct {
		name   string
		method string
		target string
	}{
		{name: "head", method: http.MethodHead, target: "/up"},
		{name: "options star", method: http.MethodOptions, target: "*"},
		{name: "post", method: http.MethodPost, target: "/up"},
		{name: "query", method: http.MethodGet, target: "/up?probe=" + canary},
		{name: "empty query", method: http.MethodGet, target: "/up?"},
		{name: "trailing slash", method: http.MethodGet, target: "/up/"},
		{name: "double slash", method: http.MethodGet, target: "//up"},
		{name: "encoded", method: http.MethodGet, target: "/%75p"},
		{name: "absolute target", method: http.MethodGet, target: "http://example.invalid/up"},
		{name: "root", method: http.MethodGet, target: "/"},
	}
	for _, tc := range rejections {
		t.Run(tc.name, func(t *testing.T) {
			rec := httptest.NewRecorder()
			rec.Header().Set("X-Request-Id", forgedRemoteID)
			handler.ServeHTTP(rec, guardRequest(tc.method, tc.target))

			if rec.Code != http.StatusNotFound {
				t.Fatalf("status = %d, want 404", rec.Code)
			}
			if rec.Body.Len() != 0 {
				t.Fatal("rejected body is not empty")
			}
			if got := rec.Header().Get("Location"); got != "" {
				t.Fatal("Location header is present")
			}
			if got := rec.Header().Get("Allow"); got != "" {
				t.Fatal("Allow header is present")
			}
			if got := rec.Header().Get("Cache-Control"); got != "no-store" {
				t.Fatal("Cache-Control is not no-store")
			}
			if got := rec.Header().Get("X-Content-Type-Options"); got != "nosniff" {
				t.Fatal("X-Content-Type-Options is not nosniff")
			}
			id := rec.Header().Get("X-Request-Id")
			if id == forgedRemoteID {
				t.Fatal("server reused a caller-supplied request ID")
			}
			verifyRequestID(t, id)
		})
	}

	rec = httptest.NewRecorder()
	handler.ServeHTTP(rec, nil)
	if rec.Code != http.StatusNotFound || rec.Body.Len() != 0 {
		t.Fatal("nil request did not produce an empty 404")
	}

	if health.calls != 1 {
		t.Fatalf("health calls after rejections = %d, want 1", health.calls)
	}
	records := parseDiagnosticStream(t, sink.Bytes())
	if len(records) != 1+len(rejections)+1 {
		t.Fatalf("records = %d, want %d", len(records), 1+len(rejections)+1)
	}
	eventCounts := make(map[string]int)
	for _, record := range records {
		eventCounts[record.event]++
	}
	if eventCounts["request.completed"] != 1 {
		t.Fatalf("completed records = %d, want 1", eventCounts["request.completed"])
	}
	if eventCounts["request.rejected"] != len(rejections)+1 {
		t.Fatalf("rejected records = %d, want %d", eventCounts["request.rejected"], len(rejections)+1)
	}
	if bytes.Contains(sink.Bytes(), []byte(canary)) {
		t.Fatal("caller canary appeared in the log")
	}
}

func TestGuardDispatchFailures(t *testing.T) {
	cases := []struct {
		name       string
		handler    http.Handler
		event      string
		healthCall int
	}{
		{
			name:       "framework error",
			handler:    &fakeHealth{status: http.StatusInternalServerError, body: "framework-error-canary"},
			event:      "request.failed",
			healthCall: 1,
		},
		{
			name:       "framework created",
			handler:    &fakeHealth{status: http.StatusCreated, body: "framework-created-canary"},
			event:      "request.failed",
			healthCall: 1,
		},
		{
			name:       "framework wrote nothing",
			handler:    &fakeHealth{writeNone: true},
			event:      "request.failed",
			healthCall: 1,
		},
		{
			name:       "framework panic",
			handler:    &fakeHealth{panicNow: true, panicValue: "framework-panic-canary"},
			event:      "request.panic",
			healthCall: 1,
		},
		{
			name:       "framework panic nil",
			handler:    &fakeHealth{panicNow: true},
			event:      "request.panic",
			healthCall: 1,
		},
		{
			name:       "nil framework",
			handler:    nil,
			event:      "request.failed",
			healthCall: 0,
		},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			canary := "lumio-dispatch-canary-7e4c"
			var sink bytes.Buffer
			logger := safelog.New(&sink)
			handler := guard(logger, tc.handler)

			req := guardRequest(http.MethodGet, "/up")
			req.Header.Set("X-Request-Id", forgedRemoteID)
			req.Header.Set("X-Canary", canary)
			rec := httptest.NewRecorder()
			handler.ServeHTTP(rec, req)

			if rec.Code != http.StatusInternalServerError {
				t.Fatalf("status = %d, want 500", rec.Code)
			}
			id := rec.Header().Get("X-Request-Id")
			verifyRequestID(t, id)
			if id == forgedRemoteID {
				t.Fatal("server reused a caller-supplied request ID")
			}
			wantBody := `{"error":"internal_error","correlation_id":"` + id + `"}`
			if got := rec.Body.String(); got != wantBody {
				t.Fatal("failure body is not the generic correlated error")
			}
			if strings.Contains(rec.Body.String(), canary) {
				t.Fatal("caller canary appeared in the failure response")
			}
			if fake, ok := tc.handler.(*fakeHealth); ok && fake.calls != tc.healthCall {
				t.Fatalf("health calls = %d, want %d", fake.calls, tc.healthCall)
			}

			records := parseDiagnosticStream(t, sink.Bytes())
			if len(records) != 1 {
				t.Fatalf("records = %d, want 1", len(records))
			}
			if records[0].event != tc.event || records[0].level != "error" || records[0].status != http.StatusInternalServerError {
				t.Fatal("failure record has the wrong five-field pair")
			}
			if records[0].requestID != id {
				t.Fatal("record ID does not match the response ID")
			}
			if bytes.Contains(sink.Bytes(), []byte(canary)) || strings.Contains(string(sink.Bytes()), "framework-error-canary") || strings.Contains(string(sink.Bytes()), "framework-created-canary") {
				t.Fatal("raw framework or caller text appeared in the log")
			}
		})
	}

	t.Run("poisoned logger refuses dispatch", func(t *testing.T) {
		health := &fakeHealth{status: http.StatusOK}
		handler := guard(safelog.New(nil), health)
		rec := httptest.NewRecorder()
		handler.ServeHTTP(rec, guardRequest(http.MethodGet, "/up"))

		if rec.Code != http.StatusInternalServerError {
			t.Fatalf("status = %d, want 500", rec.Code)
		}
		id := rec.Header().Get("X-Request-Id")
		verifyRequestID(t, id)
		wantBody := `{"error":"internal_error","correlation_id":"` + id + `"}`
		if got := rec.Body.String(); got != wantBody {
			t.Fatal("failure body is not the generic correlated error")
		}
		if health.calls != 0 {
			t.Fatal("poisoned logger ran the health handler")
		}
	})
}

func TestBoundLoopback(t *testing.T) {
	cases := []struct {
		name string
		addr net.Addr
		cfg  bootstrap.Config
		want bool
	}{
		{
			name: "ipv4",
			addr: &net.TCPAddr{IP: net.ParseIP("127.0.0.1"), Port: 8080},
			cfg:  bootstrap.Config{Host: "127.0.0.1", Port: 8080},
			want: true,
		},
		{
			name: "ipv6",
			addr: &net.TCPAddr{IP: net.ParseIP("::1"), Port: 8443},
			cfg:  bootstrap.Config{Host: "::1", Port: 8443},
			want: true,
		},
		{
			name: "wildcard",
			addr: &net.TCPAddr{IP: net.ParseIP("0.0.0.0"), Port: 8080},
			cfg:  bootstrap.Config{Host: "127.0.0.1", Port: 8080},
		},
		{
			name: "different loopback",
			addr: &net.TCPAddr{IP: net.ParseIP("127.0.0.2"), Port: 8080},
			cfg:  bootstrap.Config{Host: "127.0.0.1", Port: 8080},
		},
		{
			name: "wrong port",
			addr: &net.TCPAddr{IP: net.ParseIP("127.0.0.1"), Port: 8081},
			cfg:  bootstrap.Config{Host: "127.0.0.1", Port: 8080},
		},
		{
			name: "not tcp",
			addr: &net.UnixAddr{Name: "/tmp/lumio.sock", Net: "unix"},
			cfg:  bootstrap.Config{Host: "127.0.0.1", Port: 8080},
		},
		{
			name: "nil ip",
			addr: &net.TCPAddr{Port: 8080},
			cfg:  bootstrap.Config{Host: "127.0.0.1", Port: 8080},
		},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			if got := boundLoopback(tc.addr, tc.cfg); got != tc.want {
				t.Fatal("boundLoopback() result mismatch")
			}
		})
	}
}

func TestNewServerIsHardened(t *testing.T) {
	var sink bytes.Buffer
	logger := safelog.New(&sink)
	server := newServer(guard(logger, &fakeHealth{status: http.StatusOK}))

	if !server.DisableGeneralOptionsHandler {
		t.Fatal("DisableGeneralOptionsHandler = false")
	}
	for name, value := range map[string]time.Duration{
		"ReadHeaderTimeout": server.ReadHeaderTimeout,
		"ReadTimeout":       server.ReadTimeout,
		"WriteTimeout":      server.WriteTimeout,
		"IdleTimeout":       server.IdleTimeout,
	} {
		if value <= 0 {
			t.Fatalf("%s is not a positive timeout", name)
		}
	}
	if server.MaxHeaderBytes != maxHeaderBytes {
		t.Fatal("MaxHeaderBytes is not the expected bound")
	}
	if server.ErrorLog == nil {
		t.Fatal("ErrorLog is nil")
	}
	if server.ErrorLog.Writer() != io.Discard {
		t.Fatal("ErrorLog writer is not discarded")
	}
	server.ErrorLog.Print("server-error-canary")
	if sink.Len() != 0 {
		t.Fatal("server error log wrote a trusted record sink")
	}
}

type runningProcess struct {
	cmd  *exec.Cmd
	done chan struct{}
	err  error
}

func startProcess(t *testing.T, ctx context.Context, env []string, stdout, stderr io.Writer) *runningProcess {
	t.Helper()
	cmd := exec.CommandContext(ctx, os.Args[0])
	cmd.Env = env
	cmd.Stdout = stdout
	cmd.Stderr = stderr
	if err := cmd.Start(); err != nil {
		t.Fatal("start executable failed")
	}
	process := &runningProcess{cmd: cmd, done: make(chan struct{})}
	go func() {
		process.err = cmd.Wait()
		close(process.done)
	}()
	return process
}

func (p *runningProcess) exited() bool {
	select {
	case <-p.done:
		return true
	default:
		return false
	}
}

func (p *runningProcess) waitWithin(t *testing.T, timeout time.Duration) error {
	t.Helper()
	select {
	case <-p.done:
		return p.err
	case <-time.After(timeout):
		return fmt.Errorf("timed out after %s", timeout)
	}
}

func waitForListener(t *testing.T, process *runningProcess, addr string) {
	t.Helper()
	deadline := time.Now().Add(10 * time.Second)
	for {
		if process.exited() {
			t.Fatal("server exited before listening")
		}
		conn, err := net.DialTimeout("tcp", addr, 200*time.Millisecond)
		if err == nil {
			_ = conn.Close()
			return
		}
		if time.Now().After(deadline) {
			t.Fatal("server did not listen")
		}
		time.Sleep(20 * time.Millisecond)
	}
}

func freeLoopbackPort(t *testing.T) int {
	t.Helper()
	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal("reserve loopback port failed")
	}
	defer listener.Close()
	return listener.Addr().(*net.TCPAddr).Port
}

func guardRequest(method, target string) *http.Request {
	return &http.Request{
		Method:     method,
		URL:        &url.URL{Path: target},
		Proto:      "HTTP/1.1",
		ProtoMajor: 1,
		ProtoMinor: 1,
		Header:     make(http.Header),
		Body:       http.NoBody,
		Host:       "example.invalid",
		RequestURI: target,
		RemoteAddr: "192.0.2.1:1234",
	}
}

// subprocessEnv isolates the child from inherited settings. GOCOVERDIR points
// at a disposable directory so an instrumented test binary does not warn on
// stderr at exit.
func subprocessEnv(t *testing.T, env []string) []string {
	t.Helper()
	return append([]string{testMainFlag, "GOCOVERDIR=" + t.TempDir()}, env...)
}

func runMain(t *testing.T, args, env []string) (int, []byte, []byte) {
	t.Helper()
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()

	cmd := exec.CommandContext(ctx, os.Args[0], args...)
	cmd.Env = subprocessEnv(t, env)
	var stdout, stderr bytes.Buffer
	cmd.Stdout = &stdout
	cmd.Stderr = &stderr
	err := cmd.Run()
	if ctx.Err() != nil {
		t.Fatal("executable did not exit")
	}
	exit := 0
	if err != nil {
		var exitErr *exec.ExitError
		if !errors.As(err, &exitErr) {
			t.Fatal("executable error")
		}
		exit = exitErr.ExitCode()
	}
	return exit, stdout.Bytes(), stderr.Bytes()
}

func assertDiagnostic(t *testing.T, output []byte, wantEvent string, canaries []string) {
	t.Helper()
	for _, canary := range canaries {
		if bytes.Contains(output, []byte(canary)) {
			t.Fatal("diagnostic echoed synthetic input")
		}
	}
	if len(output) == 0 || output[len(output)-1] != '\n' {
		t.Fatal("diagnostic is not one newline-terminated record")
	}
	line := output[:len(output)-1]
	if bytes.ContainsAny(line, "\r\n") {
		t.Fatal("diagnostic contains a line break")
	}

	fields := decodeFlatRecord(t, line)
	for key := range fields {
		switch key {
		case "time", "level", "event", "status", "request_id":
		default:
			t.Fatal("unexpected diagnostic field")
		}
	}
	for _, key := range []string{"time", "level", "event", "status", "request_id"} {
		if _, ok := fields[key]; !ok {
			t.Fatal("missing diagnostic field")
		}
	}
	if len(fields) != 5 {
		t.Fatalf("diagnostic has %d fields, want 5", len(fields))
	}

	var level, event, requestID, timestamp string
	unmarshalField(t, fields, "level", &level)
	unmarshalField(t, fields, "event", &event)
	unmarshalField(t, fields, "request_id", &requestID)
	unmarshalField(t, fields, "time", &timestamp)

	if level != "error" {
		t.Fatal("diagnostic level is not error")
	}
	if event != wantEvent {
		t.Fatal("diagnostic event is not the expected fixed event")
	}
	if string(fields["status"]) != "0" {
		t.Fatal("diagnostic status is not zero")
	}
	if !validRequestID(requestID) {
		t.Fatal("diagnostic request ID is malformed")
	}
	if _, err := time.Parse(time.RFC3339Nano, timestamp); err != nil {
		t.Fatal("diagnostic time is not RFC 3339")
	}
}

type diagnosticRecord struct {
	time      string
	level     string
	event     string
	status    int
	requestID string
}

func parseDiagnosticStream(t *testing.T, output []byte) []diagnosticRecord {
	t.Helper()
	if len(output) == 0 {
		return nil
	}
	if output[len(output)-1] != '\n' {
		t.Fatal("record stream does not end with a newline")
	}
	lines := strings.Split(strings.TrimSuffix(string(output), "\n"), "\n")
	records := make([]diagnosticRecord, 0, len(lines))
	for _, line := range lines {
		if line == "" {
			t.Fatal("record stream contains an empty line")
		}
		fields := decodeFlatRecord(t, []byte(line))
		var record diagnosticRecord
		unmarshalField(t, fields, "time", &record.time)
		unmarshalField(t, fields, "level", &record.level)
		unmarshalField(t, fields, "event", &record.event)
		unmarshalField(t, fields, "request_id", &record.requestID)
		if err := json.Unmarshal(fields["status"], &record.status); err != nil {
			t.Fatal("status is not an integer")
		}
		if !validRequestID(record.requestID) {
			t.Fatal("record request ID is malformed")
		}
		if _, err := time.Parse(time.RFC3339Nano, record.time); err != nil {
			t.Fatal("record time is not RFC 3339")
		}
		records = append(records, record)
	}
	return records
}

func verifyRequestID(t *testing.T, value string) {
	t.Helper()
	if !validRequestID(value) {
		t.Fatal("request ID is malformed")
	}
}

func decodeFlatRecord(t *testing.T, line []byte) map[string]json.RawMessage {
	t.Helper()
	decoder := json.NewDecoder(bytes.NewReader(line))
	token, err := decoder.Token()
	if err != nil {
		t.Fatal("decode diagnostic failed")
	}
	if delim, ok := token.(json.Delim); !ok || delim != '{' {
		t.Fatal("diagnostic is not a JSON object")
	}
	fields := make(map[string]json.RawMessage)
	for decoder.More() {
		token, err := decoder.Token()
		if err != nil {
			t.Fatal("decode diagnostic key failed")
		}
		key, ok := token.(string)
		if !ok {
			t.Fatal("diagnostic key is not a string")
		}
		if _, duplicate := fields[key]; duplicate {
			t.Fatal("duplicate diagnostic key")
		}
		var value json.RawMessage
		if err := decoder.Decode(&value); err != nil {
			t.Fatal("decode diagnostic value failed")
		}
		fields[key] = value
	}
	if token, err = decoder.Token(); err != nil {
		t.Fatal("decode diagnostic end failed")
	} else if delim, ok := token.(json.Delim); !ok || delim != '}' {
		t.Fatal("diagnostic object is not closed")
	}
	if token, err = decoder.Token(); err != io.EOF {
		t.Fatal("trailing diagnostic data")
	}
	return fields
}

func unmarshalField(t *testing.T, fields map[string]json.RawMessage, key string, target *string) {
	t.Helper()
	if err := json.Unmarshal(fields[key], target); err != nil {
		t.Fatal("field is not a string")
	}
}

func validRequestID(value string) bool {
	if len(value) != 32 {
		return false
	}
	for i := 0; i < len(value); i++ {
		switch {
		case value[i] >= '0' && value[i] <= '9':
		case value[i] >= 'a' && value[i] <= 'f':
		default:
			return false
		}
	}
	return true
}
