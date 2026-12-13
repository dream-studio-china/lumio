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
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strconv"
	"strings"
	"sync/atomic"
	"syscall"
	"testing"
	"time"
)

const (
	healthITKeyPayload = "AQIDBAUGBwgJCgsMDQ4PEBESExQVFhcYGRobHB0eHyA="
	healthITKey        = "base64:" + healthITKeyPayload

	healthITCanary      = "lumio-health-integration-canary-4d1e"
	healthITAssetCanary = "lumio-health-static-canary-8b2c"
	healthITForgedID    = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"

	// Responses are empty by contract; the bound only prevents an unbounded
	// read if the child misbehaves.
	healthITMaxResponseBytes = 64 << 10
)

var (
	errHealthITResponseTooLarge    = errors.New("health response exceeds bound")
	errHealthITHeaderTerminator    = errors.New("health response header terminator missing")
	errHealthITTrailingBytes       = errors.New("health response has bytes after header terminator")
	errHealthITResponseParseFailed = errors.New("health response parse failed")
)

// TestHealthIntegrationServingContract starts the real main function through
// the existing LUMIO_TEST_MAIN TestMain hook. The child runs on a free loopback
// port from a disposable working directory that contains public assets. Only a
// literal GET /up may complete; every probed method and target must be an empty
// 404 without redirects. The stderr stream is checked after SIGTERM shutdown.
func TestHealthIntegrationServingContract(t *testing.T) {
	if runtime.GOOS == "windows" {
		t.Skip("SIGTERM is not available on Windows")
	}

	workdir := healthITSeedWorkdir(t)
	// Start the trap before reserving the server port so the free-port probe
	// cannot select the trap's address. The trap is loopback-only.
	dependencyTrap := healthITNewDependencyTrap(t)
	defer dependencyTrap.Close()
	port := healthITFreeLoopbackPort(t)
	addr := net.JoinHostPort("127.0.0.1", strconv.Itoa(port))

	ctx, cancel := context.WithTimeout(context.Background(), 45*time.Second)
	defer cancel()

	cmd := exec.CommandContext(ctx, os.Args[0])
	cmd.Dir = workdir
	// Do not inherit the test host environment. Every value the child may read
	// is synthetic and explicit. The dependency endpoints point at a local trap
	// that records any connection attempt during startup, probes or shutdown.
	cmd.Env = []string{
		"LUMIO_TEST_MAIN=1",
		"GOCOVERDIR=" + t.TempDir(),
		"APP_KEY=" + healthITKey,
		"APP_DEBUG=false",
		"SERVER_HOST=127.0.0.1",
		"SERVER_PORT=" + strconv.Itoa(port),
		"DATABASE_URL=postgres://lumio:" + healthITCanary + "@" + dependencyTrap.addr() + "/lumio",
		"REDIS_URL=redis://:" + healthITCanary + "@" + dependencyTrap.addr() + "/0",
		"OTEL_EXPORTER_OTLP_ENDPOINT=http://" + dependencyTrap.addr() + "/" + healthITCanary,
	}
	var stdout, stderr bytes.Buffer
	cmd.Stdout = &stdout
	cmd.Stderr = &stderr
	if err := cmd.Start(); err != nil {
		t.Fatal("start server failed")
	}
	process := &healthITProcess{cmd: cmd, done: make(chan error, 1)}
	go func() { process.done <- cmd.Wait() }()
	defer process.stop()

	healthITWaitForListener(t, process, addr)
	dependencyTrap.assertNone(t, "after startup")

	cases := []struct {
		name   string
		method string
		target string
		body   string
		status int
		event  string
	}{
		{name: "literal GET /up", method: http.MethodGet, target: "/up", status: http.StatusNoContent, event: "request.completed"},
		{name: "HEAD /up", method: http.MethodHead, target: "/up", status: http.StatusNotFound, event: "request.rejected"},
		{name: "OPTIONS *", method: http.MethodOptions, target: "*", status: http.StatusNotFound, event: "request.rejected"},
		{name: "POST /up", method: http.MethodPost, target: "/up", body: healthITCanary, status: http.StatusNotFound, event: "request.rejected"},
		{name: "encoded /up", method: http.MethodGet, target: "/%75p", status: http.StatusNotFound, event: "request.rejected"},
		{name: "query /up", method: http.MethodGet, target: "/up?probe=" + healthITCanary, status: http.StatusNotFound, event: "request.rejected"},
		{name: "empty query /up", method: http.MethodGet, target: "/up?", status: http.StatusNotFound, event: "request.rejected"},
		{name: "trailing slash /up/", method: http.MethodGet, target: "/up/", status: http.StatusNotFound, event: "request.rejected"},
		{name: "double slash //up", method: http.MethodGet, target: "//up", status: http.StatusNotFound, event: "request.rejected"},
		{name: "debug reload", method: http.MethodGet, target: "/_laravel/reload", status: http.StatusNotFound, event: "request.rejected"},
		{name: "root", method: http.MethodGet, target: "/", status: http.StatusNotFound, event: "request.rejected"},
		{name: "seeded favicon", method: http.MethodGet, target: "/favicon.ico", status: http.StatusNotFound, event: "request.rejected"},
		{name: "seeded build asset", method: http.MethodGet, target: "/build/app.js", status: http.StatusNotFound, event: "request.rejected"},
		{name: "seeded build manifest", method: http.MethodGet, target: "/build/.vite/manifest.json", status: http.StatusNotFound, event: "request.rejected"},
		{name: "seeded index", method: http.MethodGet, target: "/index.html", status: http.StatusNotFound, event: "request.rejected"},
		{name: "business api version", method: http.MethodGet, target: "/api/version", status: http.StatusNotFound, event: "request.rejected"},
		{name: "business videos", method: http.MethodGet, target: "/v1/videos", status: http.StatusNotFound, event: "request.rejected"},
		{name: "business login", method: http.MethodGet, target: "/login", status: http.StatusNotFound, event: "request.rejected"},
		{name: "test-only authorization", method: http.MethodGet, target: "/_test/authorization", status: http.StatusNotFound, event: "request.rejected"},
		{name: "storage path", method: http.MethodGet, target: "/storage/missing.txt", status: http.StatusNotFound, event: "request.rejected"},
		{name: "private storage write", method: http.MethodPut, target: "/storage/private/local/probe.txt", body: healthITCanary, status: http.StatusNotFound, event: "request.rejected"},
	}

	expected := make(map[string]struct {
		event  string
		status int
	}, len(cases))
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			response := healthITRawRequest(t, addr, tc.method, tc.target, tc.body)
			if response.status != tc.status {
				t.Fatalf("status mismatch: got %d, want %d", response.status, tc.status)
			}
			if len(response.body) != 0 {
				t.Fatalf("unexpected response body bytes: %d", len(response.body))
			}
			for _, values := range response.header {
				for _, value := range values {
					for _, secret := range []string{healthITCanary, healthITAssetCanary, healthITKey, healthITKeyPayload, healthITForgedID} {
						if strings.Contains(value, secret) {
							t.Fatal("response header leaked a synthetic value")
						}
					}
				}
			}
			if response.header.Get("Location") != "" {
				t.Fatal("unexpected redirect header")
			}
			if response.header.Get("Allow") != "" {
				t.Fatal("unexpected allow header")
			}
			if response.header.Get("Cache-Control") != "no-store" {
				t.Fatal("cache-control policy mismatch")
			}
			if tc.status == http.StatusNotFound && response.header.Get("X-Content-Type-Options") != "nosniff" {
				t.Fatal("nosniff policy mismatch")
			}
			id := response.header.Get("X-Request-Id")
			if id == healthITForgedID || id == healthITCanary {
				t.Fatal("caller-supplied request ID accepted")
			}
			if !healthITValidID(id) {
				t.Fatal("request ID format invalid")
			}
			if _, ok := expected[id]; ok {
				t.Fatal("response ID reused")
			}
			expected[id] = struct {
				event  string
				status int
			}{event: tc.event, status: tc.status}
		})
	}

	dependencyTrap.assertNone(t, "after probes")

	if err := process.cmd.Process.Signal(syscall.SIGTERM); err != nil {
		t.Fatal("signal server failed")
	}
	if err := process.waitWithin(t, 10*time.Second); err != nil {
		t.Fatal("server did not exit cleanly after SIGTERM")
	}
	dependencyTrap.Close()
	dependencyTrap.assertNone(t, "through shutdown")

	if stdout.Len() != 0 {
		t.Fatalf("stdout bytes through shutdown: %d, want 0", stdout.Len())
	}
	for _, stream := range [][]byte{stdout.Bytes(), stderr.Bytes()} {
		for _, value := range []string{healthITCanary, healthITAssetCanary, healthITKey, healthITKeyPayload} {
			if bytes.Contains(stream, []byte(value)) {
				t.Fatal("output stream leaked a synthetic value")
			}
		}
	}

	records := healthITParseRecords(t, stderr.Bytes())
	if len(records) != len(cases) {
		t.Fatalf("stderr record count mismatch: got %d, want %d", len(records), len(cases))
	}
	seen := make(map[string]bool, len(records))
	for _, record := range records {
		want, ok := expected[record.requestID]
		if !ok {
			t.Fatal("stderr record does not match a response")
		}
		if record.level != "info" {
			t.Fatal("stderr record level mismatch")
		}
		if record.event != want.event {
			t.Fatal("stderr record event mismatch")
		}
		if record.status != want.status {
			t.Fatalf("stderr record status mismatch: got %d, want %d", record.status, want.status)
		}
		if seen[record.requestID] {
			t.Fatal("duplicate stderr record")
		}
		seen[record.requestID] = true
	}
	if len(seen) != len(expected) {
		t.Fatalf("missing stderr records: got %d, want %d", len(seen), len(expected))
	}
}

// TestHealthITRawResponseSafety is a synthetic regression check for the raw
// response verifier. Trailing bytes after the header terminator are rejected
// without echoing their content, including for HEAD and 204 responses.
func TestHealthITRawResponseSafety(t *testing.T) {
	const canary = "lumio-trailing-response-canary-3e7a"
	valid := []byte("HTTP/1.1 204 No Content\r\nCache-Control: no-store\r\n\r\n")
	if _, err := healthITParseRawResponse(http.MethodGet, valid); err != nil {
		t.Fatal("valid response fixture rejected")
	}

	cases := []struct {
		name   string
		method string
		head   string
	}{
		{name: "GET 204 trailing bytes", method: http.MethodGet, head: "HTTP/1.1 204 No Content\r\nCache-Control: no-store\r\n\r\n"},
		{name: "HEAD 404 trailing bytes", method: http.MethodHead, head: "HTTP/1.1 404 Not Found\r\nCache-Control: no-store\r\n\r\n"},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			raw := append([]byte(tc.head), []byte(canary)...)
			_, err := healthITParseRawResponse(tc.method, raw)
			if !errors.Is(err, errHealthITTrailingBytes) {
				t.Fatal("trailing bytes were not rejected")
			}
			if strings.Contains(err.Error(), canary) {
				t.Fatal("diagnostic echoed synthetic trailing bytes")
			}
		})
	}

	malformed := []byte("HTTP/1.1 204 No Content\r\nX-Canary: " + canary + "\r\n")
	_, err := healthITParseRawResponse(http.MethodGet, malformed)
	if !errors.Is(err, errHealthITHeaderTerminator) {
		t.Fatal("malformed response was not rejected")
	}
	if strings.Contains(err.Error(), canary) {
		t.Fatal("diagnostic echoed synthetic header value")
	}
}

type healthITProcess struct {
	cmd    *exec.Cmd
	done   chan error
	exited bool
}

func (p *healthITProcess) stop() {
	if p.exited {
		return
	}
	_ = p.cmd.Process.Kill()
	<-p.done
	p.exited = true
}

func (p *healthITProcess) waitWithin(t *testing.T, timeout time.Duration) error {
	t.Helper()
	select {
	case err := <-p.done:
		p.exited = true
		return err
	case <-time.After(timeout):
		return errors.New("wait timed out")
	}
}

// healthITTrap is a disposable loopback listener used as a synthetic
// dependency endpoint. Any child connection attempt is accepted, counted and
// closed; no service reads or writes data.
type healthITTrap struct {
	listener    *net.TCPListener
	connections atomic.Int32
	done        chan struct{}
}

func healthITNewDependencyTrap(t *testing.T) *healthITTrap {
	t.Helper()
	listener, err := net.ListenTCP("tcp4", &net.TCPAddr{IP: net.IPv4(127, 0, 0, 1)})
	if err != nil {
		t.Fatal("listen dependency trap failed")
	}
	trap := &healthITTrap{listener: listener, done: make(chan struct{})}
	go func() {
		defer close(trap.done)
		for {
			conn, err := listener.AcceptTCP()
			if err != nil {
				return
			}
			trap.connections.Add(1)
			_ = conn.Close()
		}
	}()
	return trap
}

func (trap *healthITTrap) addr() string {
	return trap.listener.Addr().String()
}

// Close gives the accept loop a bounded drain window so an attempt queued just
// before child exit is still observed. It is safe to call more than once.
func (trap *healthITTrap) Close() {
	_ = trap.listener.SetDeadline(time.Now().Add(50 * time.Millisecond))
	<-trap.done
	_ = trap.listener.Close()
}

func (trap *healthITTrap) assertNone(t *testing.T, phase string) {
	t.Helper()
	if got := trap.connections.Load(); got != 0 {
		t.Fatalf("synthetic dependency trap accepted %d connection(s) %s, want 0", got, phase)
	}
}

func healthITWaitForListener(t *testing.T, process *healthITProcess, addr string) {
	t.Helper()
	deadline := time.Now().Add(10 * time.Second)
	for {
		select {
		case <-process.done:
			process.exited = true
			t.Fatal("server exited before listening")
		default:
		}
		conn, err := net.DialTimeout("tcp", addr, 200*time.Millisecond)
		if err == nil {
			_ = conn.Close()
			return
		}
		if time.Now().After(deadline) {
			t.Fatal("server did not listen before deadline")
		}
		time.Sleep(20 * time.Millisecond)
	}
}

func healthITFreeLoopbackPort(t *testing.T) int {
	t.Helper()
	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal("reserve loopback port failed")
	}
	defer listener.Close()
	return listener.Addr().(*net.TCPAddr).Port
}

func healthITSeedWorkdir(t *testing.T) string {
	t.Helper()
	dir := t.TempDir()
	files := map[string]string{
		filepath.Join(dir, "public", "favicon.ico"):                     healthITAssetCanary,
		filepath.Join(dir, "public", "index.html"):                      "<html><body>" + healthITAssetCanary + "</body></html>",
		filepath.Join(dir, "public", "build", "app.js"):                 "console.log(" + strconv.Quote(healthITAssetCanary) + ")",
		filepath.Join(dir, "public", "build", ".vite", "manifest.json"): "{\"entry\":" + strconv.Quote(healthITAssetCanary) + "}",
	}
	for path, content := range files {
		if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
			t.Fatal("create asset directory failed")
		}
		if err := os.WriteFile(path, []byte(content), 0o644); err != nil {
			t.Fatal("seed asset failed")
		}
	}
	return dir
}

type healthITResponse struct {
	status int
	header http.Header
	body   []byte
}

func healthITRawRequest(t *testing.T, addr, method, target, body string) healthITResponse {
	t.Helper()
	conn, err := net.DialTimeout("tcp", addr, 2*time.Second)
	if err != nil {
		t.Fatal("dial failed")
	}
	defer conn.Close()
	if err := conn.SetDeadline(time.Now().Add(5 * time.Second)); err != nil {
		t.Fatal("set deadline failed")
	}

	var request strings.Builder
	fmt.Fprintf(&request, "%s %s HTTP/1.1\r\nHost: %s\r\nConnection: close\r\n", method, target, addr)
	fmt.Fprintf(&request, "X-Request-Id: %s\r\nX-Request-Id: %s\r\n", healthITForgedID, healthITCanary)
	fmt.Fprintf(&request, "X-Health-Canary: %s\r\nCookie: session=%s\r\n", healthITCanary, healthITCanary)
	if body != "" {
		fmt.Fprintf(&request, "Content-Length: %d\r\n", len(body))
	}
	request.WriteString("\r\n")
	request.WriteString(body)
	if _, err := io.WriteString(conn, request.String()); err != nil {
		t.Fatal("write request failed")
	}

	// Connection: close makes the server terminate after the response. Read a
	// bounded amount through EOF so extra bytes are visible before parsing.
	raw, err := io.ReadAll(io.LimitReader(conn, healthITMaxResponseBytes+1))
	if err != nil {
		t.Fatal("read response failed")
	}
	response, err := healthITParseRawResponse(method, raw)
	if err != nil {
		switch {
		case errors.Is(err, errHealthITResponseTooLarge):
			t.Fatal("response exceeded bound")
		case errors.Is(err, errHealthITHeaderTerminator):
			t.Fatal("response header terminator missing")
		case errors.Is(err, errHealthITTrailingBytes):
			t.Fatal("response contained bytes after header terminator")
		default:
			t.Fatal("response parse failed")
		}
	}
	return response
}

// healthITParseRawResponse validates the bounded raw bytes before net/http
// parses them. Empty responses, including HEAD and 204, must end at the header
// terminator; body or trailing bytes are rejected.
func healthITParseRawResponse(method string, raw []byte) (healthITResponse, error) {
	if len(raw) > healthITMaxResponseBytes {
		return healthITResponse{}, errHealthITResponseTooLarge
	}
	headerEnd := bytes.Index(raw, []byte("\r\n\r\n"))
	if headerEnd < 0 {
		return healthITResponse{}, errHealthITHeaderTerminator
	}
	if len(raw[headerEnd+4:]) != 0 {
		return healthITResponse{}, errHealthITTrailingBytes
	}
	parsed, err := http.ReadResponse(bufio.NewReader(bytes.NewReader(raw)), &http.Request{Method: method})
	if err != nil {
		return healthITResponse{}, errHealthITResponseParseFailed
	}
	defer parsed.Body.Close()
	data, err := io.ReadAll(parsed.Body)
	if err != nil || len(data) != 0 {
		return healthITResponse{}, errHealthITResponseParseFailed
	}
	return healthITResponse{status: parsed.StatusCode, header: parsed.Header, body: data}, nil
}

type healthITLogRecord struct {
	time      string
	level     string
	event     string
	status    int
	requestID string
}

func healthITParseRecords(t *testing.T, output []byte) []healthITLogRecord {
	t.Helper()
	if len(output) == 0 {
		return nil
	}
	if output[len(output)-1] != '\n' {
		t.Fatal("stderr does not end with a newline")
	}
	lines := strings.Split(strings.TrimSuffix(string(output), "\n"), "\n")
	records := make([]healthITLogRecord, 0, len(lines))
	for _, line := range lines {
		if line == "" {
			t.Fatal("stderr contains an empty record")
		}
		fields := healthITDecodeRecord(t, []byte(line))
		if len(fields) != 5 {
			t.Fatalf("record field count mismatch: got %d, want 5", len(fields))
		}
		for key := range fields {
			switch key {
			case "time", "level", "event", "status", "request_id":
			default:
				t.Fatal("record field set mismatch")
			}
		}
		var record healthITLogRecord
		healthITUnmarshalString(t, fields, "time", &record.time)
		healthITUnmarshalString(t, fields, "level", &record.level)
		healthITUnmarshalString(t, fields, "event", &record.event)
		healthITUnmarshalString(t, fields, "request_id", &record.requestID)
		if err := json.Unmarshal(fields["status"], &record.status); err != nil {
			t.Fatal("status field is not an integer")
		}
		if !healthITValidID(record.requestID) {
			t.Fatal("request ID format invalid")
		}
		if _, err := time.Parse(time.RFC3339Nano, record.time); err != nil {
			t.Fatal("time field is not RFC 3339")
		}
		records = append(records, record)
	}
	return records
}

func healthITDecodeRecord(t *testing.T, line []byte) map[string]json.RawMessage {
	t.Helper()
	decoder := json.NewDecoder(bytes.NewReader(line))
	token, err := decoder.Token()
	if err != nil {
		t.Fatal("decode record failed")
	}
	if delim, ok := token.(json.Delim); !ok || delim != '{' {
		t.Fatal("record is not a JSON object")
	}
	fields := make(map[string]json.RawMessage)
	for decoder.More() {
		token, err := decoder.Token()
		if err != nil {
			t.Fatal("decode record key failed")
		}
		key, ok := token.(string)
		if !ok {
			t.Fatal("record key is not a string")
		}
		if _, duplicate := fields[key]; duplicate {
			t.Fatal("duplicate record key")
		}
		var raw json.RawMessage
		if err := decoder.Decode(&raw); err != nil {
			t.Fatal("decode record value failed")
		}
		fields[key] = raw
	}
	if token, err = decoder.Token(); err != nil {
		t.Fatal("decode record end failed")
	} else if delim, ok := token.(json.Delim); !ok || delim != '}' {
		t.Fatal("record object is not closed")
	}
	if _, err = decoder.Token(); err != io.EOF {
		t.Fatal("trailing record data")
	}
	return fields
}

func healthITUnmarshalString(t *testing.T, fields map[string]json.RawMessage, key string, target *string) {
	t.Helper()
	if err := json.Unmarshal(fields[key], target); err != nil {
		t.Fatal("record field is not a string")
	}
}

func healthITValidID(value string) bool {
	if len(value) != 32 {
		return false
	}
	for i := 0; i < len(value); i++ {
		c := value[i]
		if (c < '0' || c > '9') && (c < 'a' || c > 'f') {
			return false
		}
	}
	return true
}
