package bootstrap

import (
	"bytes"
	"context"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"

	laravel "go.laravel.com"
	"go.laravel.com/config"
	"go.laravel.com/console"
)

func healthKey(seed byte) string {
	raw := make([]byte, 32)
	for i := range raw {
		raw[i] = seed + byte(i)
	}
	return "base64:" + base64.StdEncoding.EncodeToString(raw)
}

func TestNewHealthRejectsInvalidKeys(t *testing.T) {
	key := healthKey(1)
	encoded := strings.TrimPrefix(key, "base64:")

	cases := []struct {
		name string
		key  string
	}{
		{name: "missing"},
		{name: "prefix only", key: "base64:"},
		{name: "31 bytes", key: "base64:" + base64.StdEncoding.EncodeToString(make([]byte, 31))},
		{name: "unpadded", key: "base64:" + base64.RawStdEncoding.EncodeToString(make([]byte, 32))},
		{name: "all zero", key: "base64:" + base64.StdEncoding.EncodeToString(make([]byte, 32))},
		{name: "trailing newline", key: key + "\n"},
		{name: "embedded space", key: "base64:" + encoded[:10] + " " + encoded[10:]},
		{name: "invalid alphabet", key: "base64:" + strings.Repeat("!", 44)},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			app, err := NewHealth(tc.key)
			if app != nil {
				_ = app.Close()
				t.Fatal("NewHealth() returned an application for an invalid key")
			}
			if !errors.Is(err, ErrInvalidConfig) {
				t.Fatalf("NewHealth() error = %v, want ErrInvalidConfig", err)
			}
			if tc.key != "" && strings.Contains(err.Error(), tc.key) {
				t.Fatal("NewHealth() error echoed the supplied key")
			}
		})
	}
}

func TestNewHealthRejectsUnexpectedInventory(t *testing.T) {
	app, err := newHealth(healthKey(2), func(*laravel.App) bool { return false })
	if app != nil {
		_ = app.Close()
		t.Fatal("newHealth() returned an application with unexpected inventory")
	}
	if !errors.Is(err, errUnexpectedHealthInventory) {
		t.Fatalf("newHealth() error = %v, want errUnexpectedHealthInventory", err)
	}
}

func TestNewHealthServesOnlyHealthInventory(t *testing.T) {
	key := healthKey(3)
	hostileKey := healthKey(4)
	dir := t.TempDir()

	writeTestFile(t, filepath.Join(dir, "go.mod"), "module hostile.example/test\n")
	writeTestFile(t, filepath.Join(dir, ".env"), strings.Join([]string{
		"APP_KEY=" + hostileKey,
		"APP_DEBUG=true",
		"APP_ENV=local",
		"APP_BASE_PATH=" + dir,
		"DATABASE_URL=postgres://lumio-canary@127.0.0.1:1/canary",
		"REDIS_URL=redis://lumio-canary@127.0.0.1:1/0",
		"LOG_CHANNEL=stderr",
		"LOG_LEVEL=debug",
		"OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:1/otel-canary/v1/traces",
		"RESEND_API_KEY=resend-canary",
	}, "\n")+"\n")
	if err := os.MkdirAll(filepath.Join(dir, "public"), 0o755); err != nil {
		t.Fatalf("create hostile public directory: %v", err)
	}
	writeTestFile(t, filepath.Join(dir, "public", "favicon.ico"), "favicon-canary")

	t.Chdir(dir)
	for name, value := range map[string]string{
		"APP_KEY":                     hostileKey,
		"APP_DEBUG":                   "true",
		"APP_ENV":                     "local",
		"APP_BASE_PATH":               dir,
		"DATABASE_URL":                "postgres://lumio-canary@127.0.0.1:1/canary",
		"REDIS_URL":                   "redis://lumio-canary@127.0.0.1:1/0",
		"CACHE_STORE":                 "redis",
		"SESSION_DRIVER":              "file",
		"QUEUE_CONNECTION":            "redis",
		"SEARCH_ENGINE":               "meilisearch",
		"WORKFLOW_STORE":              "database",
		"BROADCAST_CONNECTION":        "reverb",
		"FILESYSTEM_DISK":             "public",
		"LOG_CHANNEL":                 "stderr",
		"LOG_LEVEL":                   "debug",
		"OTEL_EXPORTER_OTLP_ENDPOINT": "http://127.0.0.1:1/otel-canary/v1/traces",
		"MAIL_MAILER":                 "resend",
		"RESEND_API_KEY":              "resend-canary",
		"AWS_BUCKET":                  "aws-canary",
	} {
		t.Setenv(name, value)
	}

	app, err := NewHealth(key)
	if err != nil {
		t.Fatal("health application initialization failed")
	}
	t.Cleanup(func() {
		if err := app.Close(); err != nil {
			t.Error("health application close failed")
		}
	})

	cfg := app.Config()
	if cfg.App.Key != key {
		t.Fatal("application did not use the supplied key")
	}
	if cfg.App.Name != healthAppName {
		t.Fatalf("App.Name = %q, want %q", cfg.App.Name, healthAppName)
	}
	if cfg.App.Env != config.Production {
		t.Fatalf("App.Env = %q, want production", cfg.App.Env)
	}
	if cfg.App.Debug {
		t.Fatal("App.Debug = true, want false")
	}
	if cfg.App.Cloud {
		t.Fatal("App.Cloud = true, want false")
	}
	if cfg.App.BasePath != os.DevNull {
		t.Fatalf("App.BasePath = %q, want %q", cfg.App.BasePath, os.DevNull)
	}
	if cfg.Database.URL != "" || len(cfg.Database.Connections) != 0 {
		t.Fatal("application retained database configuration")
	}
	if len(cfg.Redis.Connections) != 0 {
		t.Fatal("application retained Redis configuration")
	}
	if cfg.Cache.Store != "memory" {
		t.Fatalf("Cache.Store = %q, want memory", cfg.Cache.Store)
	}
	if cfg.Session.Driver != "memory" {
		t.Fatalf("Session.Driver = %q, want memory", cfg.Session.Driver)
	}
	if cfg.Features.Store != "memory" {
		t.Fatalf("Features.Store = %q, want memory", cfg.Features.Store)
	}
	if cfg.Workflow.Store != "memory" {
		t.Fatalf("Workflow.Store = %q, want memory", cfg.Workflow.Store)
	}
	if cfg.Search.Engine != "discard" {
		t.Fatalf("Search.Engine = %q, want discard", cfg.Search.Engine)
	}
	if cfg.Broadcasting.Connection != "discard" || len(cfg.Broadcasting.Connections) != 1 || cfg.Broadcasting.Connections["discard"].Driver != "discard" {
		t.Fatal("Broadcasting must use only the discard connection")
	}
	if cfg.Queue.Default != "discard" || len(cfg.Queue.Connections) != 1 || cfg.Queue.Connections["discard"].Driver != "discard" {
		t.Fatal("expected only the discard queue")
	}
	if cfg.Tracing.Endpoint != "" {
		t.Fatal("unexpected tracing endpoint")
	}
	if len(cfg.Log.Channels) != 0 {
		t.Fatal("unexpected log channels")
	}
	if cfg.Mail.Mailer != "log" {
		t.Fatalf("Mail.Mailer = %q, want log", cfg.Mail.Mailer)
	}
	if cfg.Mail.Resend.Key != "" {
		t.Fatal("Mail.Resend.Key is set, want none")
	}
	if cfg.Mail.SES != (config.SES{}) {
		t.Fatal("Mail.SES is configured, want none")
	}
	if cfg.Cloud.Socket != "" {
		t.Fatal("unexpected cloud socket")
	}
	if cfg.Filesystems.Default != "local" || len(cfg.Filesystems.Disks) != 1 {
		t.Fatal("expected one disabled disk")
	}
	local, ok := cfg.Filesystems.Disks["local"].(config.LocalDisk)
	if !ok || local.Mount != "" || local.Root != os.DevNull {
		t.Fatal("expected an unmounted null-device disk")
	}
	if routes := app.Routes(); len(routes) != 0 {
		t.Fatalf("application registered %d unexpected routes", len(routes))
	}
	assertEffectiveHealthInventory(t, app)

	canaries := []string{
		key,
		hostileKey,
		"favicon-canary",
		"postgres://lumio-canary",
		"redis://lumio-canary",
		"resend-canary",
		"otel-canary",
	}

	rec := serve(t, app, http.MethodGet, "/up", "")
	if rec.Code != http.StatusOK {
		t.Fatalf("GET /up status = %d, want 200", rec.Code)
	}
	if body := rec.Body.String(); !strings.Contains(body, "<title>Application up</title>") {
		t.Fatal("expected the framework health page")
	}
	if got := rec.Header().Get("Content-Type"); got != "text/html; charset=utf-8" {
		t.Fatal("unexpected framework health content type")
	}
	if id := rec.Header().Get("X-Request-Id"); !validRequestID(id) {
		t.Fatal("invalid framework request ID")
	}
	assertNoCanary(t, rec, canaries)

	cases := []struct {
		name   string
		method string
		target string
		accept string
		status int
	}{
		{name: "head health", method: http.MethodHead, target: "/up", status: http.StatusOK},
		{name: "post health", method: http.MethodPost, target: "/up", status: http.StatusNotFound},
		{name: "put health", method: http.MethodPut, target: "/up", status: http.StatusNotFound},
		{name: "options health", method: http.MethodOptions, target: "/up", status: http.StatusNotFound},
		{name: "root", method: http.MethodGet, target: "/", status: http.StatusNotFound},
		{name: "api version", method: http.MethodGet, target: "/api/version", status: http.StatusNotFound},
		{name: "api version json", method: http.MethodGet, target: "/api/version", accept: "application/json", status: http.StatusNotFound},
		{name: "reload stream", method: http.MethodGet, target: "/_laravel/reload", status: http.StatusNotFound},
		{name: "static canary", method: http.MethodGet, target: "/favicon.ico", status: http.StatusNotFound},
		{name: "public storage", method: http.MethodGet, target: "/storage/lumio-canary", status: http.StatusNotFound},
		{name: "private storage", method: http.MethodGet, target: "/storage/private/local/lumio-canary", status: http.StatusNotFound},
		{name: "dotenv", method: http.MethodGet, target: "/.env", status: http.StatusNotFound},
		{name: "go mod", method: http.MethodGet, target: "/go.mod", status: http.StatusNotFound},
		{name: "build asset", method: http.MethodGet, target: "/build/lumio-canary.js", status: http.StatusNotFound},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			rec := serve(t, app, tc.method, tc.target, tc.accept)
			if rec.Code != tc.status {
				t.Fatalf("%s %s status = %d, want %d", tc.method, tc.target, rec.Code, tc.status)
			}
			if location := rec.Header().Get("Location"); location != "" {
				t.Fatal("unexpected redirect")
			}
			assertNoCanary(t, rec, canaries)
		})
	}

	if _, err := os.Stat(filepath.Join(dir, "storage")); !errors.Is(err, os.ErrNotExist) {
		t.Fatalf("application created storage state: %v", err)
	}
}

func serve(t *testing.T, app *laravel.App, method, target, accept string) *httptest.ResponseRecorder {
	t.Helper()
	req := httptest.NewRequest(method, target, nil)
	// The application's APP_URL is localhost; the trusted-host middleware runs
	// on non-health routes, and this keeps its answer a 404 rather than a 400.
	req.Host = "localhost"
	if accept != "" {
		req.Header.Set("Accept", accept)
	}
	rec := httptest.NewRecorder()
	app.ServeHTTP(rec, req)
	return rec
}

// assertEffectiveHealthInventory inspects the same route list the framework
// exposes through route:list, which includes the kernel health route that
// app.Routes does not.
func assertEffectiveHealthInventory(t *testing.T, app *laravel.App) {
	t.Helper()
	var stdout, stderr bytes.Buffer
	if err := app.Call(context.Background(), console.New(nil, &stdout, &stderr), "route:list", "--json"); err != nil {
		t.Fatal("route inventory failed")
	}
	if stderr.Len() != 0 {
		t.Fatalf("unexpected inventory stderr: %d bytes", stderr.Len())
	}

	var rows []struct {
		Methods []string `json:"methods"`
		URI     string   `json:"uri"`
	}
	if err := json.Unmarshal(bytes.TrimSpace(stdout.Bytes()), &rows); err != nil {
		t.Fatal("invalid route inventory JSON")
	}
	if len(rows) != 1 {
		t.Fatalf("effective route inventory has %d rows, want 1", len(rows))
	}
	if rows[0].URI != healthPath || strings.Join(rows[0].Methods, "|") != "GET|HEAD" {
		t.Fatal("expected only GET|HEAD /up")
	}
}

func validRequestID(id string) bool {
	if len(id) != 32 {
		return false
	}
	_, err := hex.DecodeString(id)
	return err == nil
}

func assertNoCanary(t *testing.T, rec *httptest.ResponseRecorder, canaries []string) {
	t.Helper()
	var output strings.Builder
	output.WriteString(rec.Body.String())
	for name, values := range rec.Header() {
		output.WriteString(name)
		for _, value := range values {
			output.WriteString(value)
		}
	}
	for i, canary := range canaries {
		if strings.Contains(output.String(), canary) {
			t.Fatalf("response leaked canary %d", i)
		}
	}
}

func writeTestFile(t *testing.T, path, content string) {
	t.Helper()
	if err := os.WriteFile(path, []byte(content), 0o600); err != nil {
		t.Fatalf("write %s: %v", path, err)
	}
}
