package main

import (
	"context"
	"errors"
	"io"
	"log"
	"net"
	"net/http"
	"net/url"
	"os"
	"os/signal"
	"time"

	"app/bootstrap"
	"app/internal/safelog"
)

const (
	guardedHealthPath = "/up"

	readHeaderTimeout = 5 * time.Second
	readTimeout       = 10 * time.Second
	writeTimeout      = 10 * time.Second
	idleTimeout       = 60 * time.Second
	shutdownTimeout   = 5 * time.Second
	maxHeaderBytes    = 1 << 20
)

var (
	errHealthUnavailable = errors.New("health application unavailable")
	errHealthStatus      = errors.New("health check did not return 200")
)

// shutdownTimedOut is a private serve result, not a startup event. It forces
// exit 2 without another logger call or an application close: an incomplete
// shutdown may leave an active handler holding the logger mutex or blocking
// resource cleanup.
const shutdownTimedOut safelog.StartupEvent = 255

// application is the ready health application. The framework App satisfies it;
// tests provide a fake through the same interface.
type application interface {
	http.Handler
	Close() error
}

func main() {
	ignoreSIGPIPE()
	os.Exit(run(os.Args[1:], os.LookupEnv, os.Stderr))
}

// run returns the process status so tests can inject a failing diagnostic
// sink. A recovered panic writes one fixed runtime-failure record and exits 1;
// if that record cannot be written, it exits 2. No raw fallback is used.
func run(args []string, lookup func(string) (string, bool), diagnostics io.Writer) (code int) {
	logger := safelog.New(diagnostics)
	completed := false
	defer func() {
		if !completed {
			_ = recover()
			if logger.Startup(safelog.RuntimeFailure) != nil {
				code = 2
			} else {
				code = 1
			}
		}
	}()

	code = runInner(args, lookup, logger)
	completed = true
	return code
}

func runInner(args []string, lookup func(string) (string, bool), logger *safelog.Logger) (code int) {
	fail := func(event safelog.StartupEvent) int {
		if err := logger.Startup(event); err != nil {
			return 2
		}
		return 1
	}

	if len(args) != 0 {
		return fail(safelog.InvalidArguments)
	}
	if lookup == nil {
		return fail(safelog.InvalidConfig)
	}
	key, ok := lookup("APP_KEY")
	if !ok || key == "" {
		return fail(safelog.InvalidConfig)
	}
	cfg, err := bootstrap.LoadConfig(func(name string) (string, bool) {
		if name == "APP_KEY" {
			return key, true
		}
		return lookup(name)
	})
	if err != nil {
		return fail(safelog.InvalidConfig)
	}

	app, err := newHealth(key)
	if err != nil {
		return fail(safelog.FrameworkFailure)
	}
	abandonApp := false
	defer func() {
		if abandonApp {
			return
		}
		if err := closeHealth(app); err != nil && code == 0 {
			code = fail(safelog.ShutdownFailure)
		}
	}()

	event := serve(cfg, app, logger)
	if event == shutdownTimedOut {
		// An incomplete shutdown may leave a handler blocked on the logger.
		// Returning here lets main exit without touching the mutex or waiting
		// for application cleanup.
		abandonApp = true
		return 2
	}
	if event != 0 {
		return fail(event)
	}
	return 0
}

// serve opens the validated loopback listener, serves only the guarded health
// ingress, and shuts down on SIGTERM or interrupt. It returns a fixed startup
// event instead of a raw error so callers cannot print framework, listener or
// path text.
func serve(cfg bootstrap.Config, app application, logger *safelog.Logger) safelog.StartupEvent {
	listener, err := net.Listen("tcp", cfg.Addr())
	if err != nil {
		return safelog.ListenFailure
	}
	defer listener.Close()

	if !boundLoopback(listener.Addr(), cfg) {
		return safelog.ListenFailure
	}

	server := newServer(guard(logger, app))
	ctx, stop := signal.NotifyContext(context.Background(), terminationSignals()...)
	defer stop()

	served := make(chan error, 1)
	go func() { served <- server.Serve(listener) }()

	select {
	case <-served:
		// Serve only returns before shutdown when the listener failed.
		return safelog.ServeFailure
	case <-ctx.Done():
	}

	shutdownCtx, cancel := context.WithTimeout(context.Background(), shutdownTimeout)
	defer cancel()
	if err := server.Shutdown(shutdownCtx); err != nil {
		_ = server.Close()
		// Do not log or close the application here: a request that kept
		// Shutdown from finishing may still hold the logger mutex.
		return shutdownTimedOut
	}
	if err := <-served; err != nil && !errors.Is(err, http.ErrServerClosed) {
		return safelog.ServeFailure
	}
	return 0
}

// newHealth converts framework construction failures and panics into one
// static error. The returned application owns its resources and must be
// closed.
func newHealth(key string) (app application, err error) {
	completed := false
	defer func() {
		if !completed {
			_ = recover()
			app = nil
			err = errHealthUnavailable
		}
	}()

	built, buildErr := bootstrap.NewHealth(key)
	if buildErr != nil || built == nil {
		return nil, errHealthUnavailable
	}
	completed = true
	return built, nil
}

// closeHealth converts close failures and panics into one static error.
func closeHealth(app application) (err error) {
	if app == nil {
		return errHealthUnavailable
	}
	completed := false
	defer func() {
		if !completed {
			_ = recover()
			err = errHealthUnavailable
		}
	}()

	if app.Close() != nil {
		completed = true
		return errHealthUnavailable
	}
	completed = true
	return nil
}

// guard permits only a GET whose exact raw target is /up. Decoded paths are
// insufficient: /%75p and /up?x=1 do not match. Every other method and target,
// including OPTIONS *, receives an empty 404 with no redirect or Allow header.
// The caller disables the server's general OPTIONS handler so OPTIONS * reaches
// this guard.
func guard(logger *safelog.Logger, next http.Handler) http.Handler {
	boundary := safelog.NewBoundary(logger, healthOperation(next))
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r != nil && r.Method == http.MethodGet && r.RequestURI == guardedHealthPath {
			boundary.ServeHTTP(w, r)
			return
		}
		boundary.Reject(w)
	})
}

// healthOperation invokes the real framework App with a fresh synthetic GET
// /up. No caller headers, query, body, cookies or identifiers are copied. The
// framework response is discarded and only its exact 200 status is trusted.
func healthOperation(next http.Handler) safelog.Operation {
	return func(ctx context.Context) error {
		if next == nil {
			return errHealthUnavailable
		}
		rec := newDiscardRecorder()
		next.ServeHTTP(rec, syntheticHealthRequest(ctx))
		if rec.status != http.StatusOK {
			return errHealthStatus
		}
		return nil
	}
}

func syntheticHealthRequest(ctx context.Context) *http.Request {
	req := &http.Request{
		Method:     http.MethodGet,
		URL:        &url.URL{Path: guardedHealthPath},
		Proto:      "HTTP/1.1",
		ProtoMajor: 1,
		ProtoMinor: 1,
		Header:     make(http.Header),
		Body:       http.NoBody,
		Host:       "localhost",
		RequestURI: guardedHealthPath,
		RemoteAddr: "127.0.0.1:0",
	}
	return req.WithContext(ctx)
}

// discardRecorder captures only the framework status and discards its headers
// and body. The local health response never reaches the caller.
type discardRecorder struct {
	header      http.Header
	status      int
	wroteHeader bool
}

func newDiscardRecorder() *discardRecorder {
	return &discardRecorder{header: make(http.Header)}
}

func (d *discardRecorder) Header() http.Header { return d.header }

func (d *discardRecorder) WriteHeader(status int) {
	if d.wroteHeader {
		return
	}
	d.status = status
	d.wroteHeader = true
}

func (d *discardRecorder) Write(p []byte) (int, error) {
	if !d.wroteHeader {
		d.WriteHeader(http.StatusOK)
	}
	return len(p), nil
}

func (d *discardRecorder) Flush() {}

func (d *discardRecorder) FlushError() error { return nil }

// newServer hardens the explicit standard-library server. The error log is
// discarded because net/http error text can contain request or connection
// data; all trusted records come from the guard instead.
func newServer(handler http.Handler) *http.Server {
	return &http.Server{
		Handler:                      handler,
		ReadHeaderTimeout:            readHeaderTimeout,
		ReadTimeout:                  readTimeout,
		WriteTimeout:                 writeTimeout,
		IdleTimeout:                  idleTimeout,
		MaxHeaderBytes:               maxHeaderBytes,
		DisableGeneralOptionsHandler: true,
		ErrorLog:                     log.New(io.Discard, "", 0),
	}
}

// boundLoopback proves the listener landed on the validated loopback address
// and port rather than an inherited wildcard or proxy target.
func boundLoopback(addr net.Addr, cfg bootstrap.Config) bool {
	tcp, ok := addr.(*net.TCPAddr)
	if !ok || tcp.IP == nil || !tcp.IP.IsLoopback() {
		return false
	}
	want := net.ParseIP(cfg.Host)
	if want == nil || !tcp.IP.Equal(want) {
		return false
	}
	return tcp.Port == int(cfg.Port)
}
