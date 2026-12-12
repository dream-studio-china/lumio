# Phase 1 · constructed request-log policy probe

2026-12-12 · [TASK-28](../../../docs/specifications/IMPLEMENTATION.md#task-28--core-foundation) prerequisite for [REQ-04 / REQ-11](../../../docs/00-project/PRD.md) · Isolated research only.

**Status: experiment passed; the proposed policy remains unapproved.** This is a Go standard-library fixture prepared against review commit `a34b1d3` and the [TASK-28 first change review](../../../docs/specifications/ARCHITECTURE_REVIEW.md#task-28-first-change-review). It addresses only the local logging portion of that review. It does not reproduce the [phase1-runtime](../phase1-runtime.md) marker filter, exercise the Laravel Go starter or bootstrap, or authorize production work.

## Why this probe exists

The [runtime probe](../phase1-runtime.md) showed that the pinned default logger exposed synthetic error and panic text, and that filtering three known test markers does not establish safe production logging. The proposed boundary is narrower: construct each record from time, severity, a fixed event code, a validated status and the server-generated request ID only. Raw messages, error values, stacks, arbitrary attributes and request data must not enter the record.

This experiment implements that proposed shape in a disposable module. It does not edit or import the Laravel starter, `apps/core`, a database, a broker, a browser or a real listener. `httptest` is used in memory.

## Proposed output contract

The handler builds a Go struct and marshals it. It does not copy slog attributes into a map and remove known markers, and it has no string-replacement path.

| JSON key | Type | Allowed value |
|---|---|---|
| `time` | string | RFC 3339 (`RFC3339Nano`), UTC (`Z`) |
| `level` | string | `info` or `error` |
| `event` | string | `request.completed`, `request.failed` or `request.panic` |
| `status` | integer | Fixed event-specific allowlist below |
| `request_id` | string | 32 lowercase hexadecimal characters from `crypto/rand` |

| Event | Required level | Allowed status |
|---|---|---|
| `request.completed` | `info` | 200, 201, 204 |
| `request.failed` | `error` | 400, 401, 403, 404, 409, 413, 415, 422, 429, 500, 503 |
| `request.panic` | `error` | 500 only |

No other top-level key, nested object or array is accepted. The validator parses every enabled line with a token-level duplicate-key check. It rejects an unknown key, a missing key, a duplicate key at any depth, a non-string field, a non-integer status and an invalid event/level/status pairing. The event strings are also asserted independently of the exported constants.

The response boundary is intentionally small:

- A successful probe operation returns `204` with an empty body and an `X-Request-Id` header.
- An operation error or panic returns `500` with exactly two JSON fields, `{"error":"internal_error","correlation_id":"<id>"}`. The error and panic values are not inspected or logged.
- The `X-Request-Id` header, the error body `correlation_id` and the log `request_id` are the same server-generated value.
- An inbound `X-Request-Id` is ignored. Query, cookie, body and other headers cannot supply or preserve an ID.

## Construction, not marker replacement

The trusted values are passed through an unexported context key set by `LogRequest`. The handler ignores `slog.Record.Message`, `slog.Record.Attrs`, `slog.Record.PC` and every group or attribute inherited through `Logger.With` or `Logger.WithGroup`. The handler's `WithAttrs` and `WithGroup` deliberately return the same handler and retain nothing.

The sink is an `io.Writer`; the tests use in-memory, mutex-protected writers. A writer error, a short write or a nil sink is rejected. The handler returns `ErrSink` without copying the writer's error text, because that text could contain request data. It never calls `slog.Default`, `fmt.Fprint(os.Stderr, ...)` or another fallback.

The failing test writer accepts zero bytes, dropping the record. The short-write fixture persists a prefix before the handler returns `ErrSink`; `slog.Logger` discards that error. If the caller keeps logging, the next prefix is appended to the partial line and corrupts the stream. The handler does not truncate, retry or guarantee delivery. A subprocess test captures OS-level stdout/stderr, including a default logger bound to stderr before the scenario, for writer error, short write and a deliberate fallback control.

## Files

New files only:

- [logpolicy.go.tmpl](logpolicy.go.tmpl) is the fixture implementation. It imports only the Go standard library.
- [logpolicy_test.go.tmpl](logpolicy_test.go.tmpl) contains the tests, the strict JSON validator, fresh canary generation and the deliberate leak/duplicate-key controls.
- [run.sh](run.sh) copies the `.go.tmpl` files into a private temporary directory, creates a temporary `lumio.local/logpolicy` module and a Dockerfile, then builds and runs in a disposable Linux container.

The `.go.tmpl` suffix keeps the fixture out of normal Go package discovery. No `go.mod` or `.go` file is added to the repository for this experiment.

## Environment and versions

| Component | Observed value |
|---|---|
| Host | macOS 26.3.1 (25D2128), arm64 |
| Container engine | Docker 29.10.1 |
| Base image | Pinned by repository digest `golang@sha256:69a66737734b5ce5a8fd0d5f4a6f2cfa052d4c5771d9617947b0603680551deb` and image ID `sha256:9f5b3f30f3c4d793dd26cdc22e3aee85695add86e3ff47577b78378054f13b68`; the runner fails before building if either is missing or different |
| Go | `go version go1.27.5 linux/arm64`; `GOVERSION=go1.27.5`, `GOOS=linux`, `GOARCH=arm64`, `GOTOOLCHAIN=local` |
| Temporary module | `lumio.local/logpolicy`, Go directive `go 1.27.5` |
| Dependencies | None beyond the Go standard library |
| Network and ports | Build and run use `--network=none`; no published ports, no bind mounts, no external services |
| Sink | In-memory Go writers only, including a short-write fixture; subprocess stdout/stderr capture; no file, collector or network sink |

At the time of this run, the host did not have a `go` executable on `PATH`. All Go formatting, vet and test commands ran inside the container. The runner verifies `GOVERSION`, `GOOS`, formatting and `go vet` before running tests.

## Reproduce

From the repository root:

```sh
sh research/laravel-go/log-policy/run.sh
```

The runner performs these steps:

1. Resolves the pinned base image by repository digest and fails before any build if the image is absent or its image ID differs from the recorded value.
2. Creates a private temporary directory and copies the two `.go.tmpl` files after stripping the suffix.
3. Writes the temporary `go.mod` and a Dockerfile whose `FROM` uses the pinned digest.
4. Builds one untagged image with `docker build --pull=false --no-cache --network=none --iidfile ...`; the build checks `go version`, `GOVERSION=go1.27.5`, `GOOS=linux`, empty `gofmt -l`, `go vet ./...` and test compilation.
5. Runs `go test -count=1 -v ./...` three consecutive times by image ID with `--network=none`.
6. Runs one additional `go test -race -count=1 -v ./...` with `CGO_ENABLED=1` inside the container.
7. Removes the built image only when Docker reports zero repository tags for it, then removes the temporary directory. It never creates or deletes a PID-derived tag and will not remove a tagged image.

The base image must already exist locally. The runner does not pull it, install Go globally, publish a listener or use a repository mount.

Observed result on 2026-12-12:

```text
pinned-base sha256:9f5b3f30f3c4d793dd26cdc22e3aee85695add86e3ff47577b78378054f13b68
base check absent: exit 1
base check mismatched: exit 1
go version go1.27.5 linux/arm64
gofmt: clean
go vet ./...: passed
go test -run '^$' ./...: passed
run 1: PASS
run 2: PASS
run 3: PASS
race run: PASS
log-policy checks passed
```

Each normal run executed 11 top-level tests and 38 subtests. All tests and subtests passed in each of the three runs. The race run also passed.

## Verified behavior

| Area | Observed result |
|---|---|
| Exact schema | Every accepted line had exactly `time`, `level`, `event`, `status` and `request_id`; every field had the expected type; no duplicate key was present. |
| Levels and events | `request.completed` was accepted only at `info` with 200/201/204; `request.failed` only at `error` with the failure allowlist; `request.panic` only at `error` with 500. Invalid combinations wrote nothing. |
| Fresh canaries | Canary tests generated new 16-byte random values at runtime. They were injected into the slog message, error value, stack attribute, panic value, reserved top-level attributes, nested groups, inherited `With` attributes and HTTP header/query/cookie/body values. No canary appeared in a response, raw log output or decoded log value. |
| Arbitrary messages and stacks | A message containing canary text and JSON syntax was ignored. A `stack` attribute containing a real `debug.Stack()` plus a canary was ignored. The output contained no `source`, `stack` or `goroutine` key. |
| Spoofed fields | Reserved names supplied through top-level attributes, duplicate attributes, nested groups and inherited groups did not replace the trusted event, level, status or ID. A forged context value under a different key was ignored. |
| Invalid records | Missing context, zero time, empty/short/uppercase/non-hex IDs, unknown events, event/level and record/trusted level mismatches, disallowed statuses and a warn level were rejected with `ErrInvalidRecord` and no write. Debug records were disabled. |
| Server-created IDs | Each ingress call generated a new 32-character lowercase hex ID. Fresh valid-format 32-hex forged IDs, conflicting duplicate `X-Request-Id` headers, malformed IDs in headers/query/body and a forged cookie value were ignored. The server ID never equaled a forged or malformed input. |
| Correlation | For 204, the header and exactly one log record matched. For error and panic, the header, body correlation ID and exactly one log record matched. Error and panic responses carried only the two generic body fields. |
| Concurrency | 96 concurrent requests (32 completed, 32 error, 32 panic) reused one valid 32-hex forged ID plus a second conflicting valid 32-hex ID and a malformed ID in headers, query, cookie and body. All 96 server IDs were unique; each had exactly one matching log; event counts were 32/32/32; no forged or malformed value appeared in a response or log. The race detector passed this test. |
| Sink failure | A writer error returned `ErrSink`, persisted no bytes and did not copy the writer's error text into the returned error. The default logger fallback recorded zero calls. A request through `Ingress` with the failing sink still returned 204 with a server ID. `New(nil)` and `NewHandler(nil)` were rejected. |
| Subprocess stdio | A child process ran the real logger with a failing sink and with the short sink. The parent captured the child's actual stdout and stderr, including a text logger bound to stderr before the scenario; both streams were empty. A deliberate fallback control wrote to pre-bound stdout and stderr, and both markers were detected, proving the capture is not limited to later-bound `os.Stdout`/`os.Stderr` variables. |
| Short write | The short sink persisted `len(p)-1` bytes (dropping the newline) and returned a short count. The handler returned `ErrSink`. A second record appended its own prefix, leaving two JSON objects with two `request_id` fields and no line break; the strict validator rejected the buffer. There is no truncation, retry or delivery guarantee. |
| Message-leak control | A deliberately unsafe handler wrote the surprise message canary and an extra `message` field. The canary was present, and the validator rejected the line as having an unexpected key. |
| Duplicate-key control | A deliberately unsafe handler wrote two `request_id` keys. The token-level parser rejected the line with a duplicate-key error. |
| Malformed-line controls | Lines with a missing key, a string status, an extra object field and a mismatched event/status pairing were each rejected by the validator. |
| Positive control | The constructed good output passed the same validator, so the controls were not passing by making every output invalid. The hostile-input test separately checks that fresh canaries are absent. |

## Evidence hashes

```text
b200cfbf9515d02e9d516cf7276a4a11ef2c13104721e145b6eb0de3a207a5b2  logpolicy.go.tmpl
091c7de9cf003e9b1d67fa80fdfc7bd9814556c3e02f47562493a9969a54ce6e  logpolicy_test.go.tmpl
0788105ea3fdd31902834397d06679a7980b9d9265503f4630daf739e766be3d  run.sh
```

The hashes were taken from the files used by the final three container runs and the race run. This record is not included in its own hash table.

## Test inventory

| Test | Coverage |
|---|---|
| `TestFixedEventCodes` | Event literals are fixed independently of the implementation constants. |
| `TestValidRecordsUseExactSchema` | Five accepted event/level/status combinations, exact keys/types and timestamp range. |
| `TestHostileInputsAreDropped` | Fresh canaries in messages, error/stack/panic attributes, inherited attributes, nested groups, duplicate attributes and a forged context key. |
| `TestIngressCorrelationAndCanaryRejection` | Valid, error and panic responses; valid 32-hex forged IDs, conflicting duplicate headers, malformed IDs in header/query/body, forged cookie; exact generic error body; response/log correlation. |
| `TestConcurrentReusedForgedIDs` | 96 concurrent mixed requests reusing one valid 32-hex forged ID plus a conflicting valid ID and a malformed ID in headers, query, cookie and body; unique server IDs and one log per response. |
| `TestInvalidRecordsAreRejected` | Fifteen invalid record combinations plus missing context and a disabled debug level. |
| `TestSinkFailureHasNoUnsafeFallback` | Writer error, nil sink, ingress with a failing sink and no default-logger fallback. |
| `TestShortWritePersistsPrefixAndCorruptsStream` | The short sink persists a prefix; a second record appends another prefix and the strict validator rejects the corrupt stream. |
| `TestSubprocessStdioNoFallback` | Child process captures actual stdout/stderr for sink error and short write; a deliberate pre-bound fallback control is detected. |
| `TestEnabledLevels` | Debug is disabled; info and error are enabled. |
| `TestDetectorsCatchDeliberateControls` | Good output passes; message leak, duplicate-key and malformed-line controls are rejected. |

## Remaining gaps

- **Not Laravel Go integration.** No starter revision, `apps/core`, framework logger, middleware, configuration boot, routes, sessions, database, migrations or health endpoint is exercised. The runner does not copy the pinned starter and does not use `go.laravel.com`.
- **No real process startup or shutdown.** The experiment never starts a listener, binds a port, handles a signal or inspects framework startup output. `httptest` keeps requests in memory. The subprocess stdio test re-executes the test binary, not an application process.
- **No real sink.** There is no file writer, rotating writer, collector, network transport, queue, sampling or retention policy. The short-write fixture is a test double, not a durable writer.
- **No delivery guarantee.** The zero-byte failure and prefix-preserving short write are distinct test cases. An error alone does not establish how many bytes reached a real sink. The test documents corruption risk versus drop, not a recovery policy.
- **Caller trust.** `RequestRecord` and `LogRequest` are exported in the fixture. The handler cannot tell whether a caller built the record from server state or copied request data. A production adapter must keep construction behind an internal API and review every call site; this experiment proves only that the handler drops everything outside the trusted context value.
- **ID entropy failure is not exercised.** `NewRequestID` uses `crypto/rand`, but a failing reader is not injected. The ingress currently returns a plain `http.Error` 500 without a correlated log if ID generation fails. That path needs its own fail-closed review.
- **Time source.** The handler uses `slog.Record.Time`; clock skew, clock changes and timestamp validation beyond nonzero/UTC formatting are out of scope.
- **Status policy is fixture-defined.** The allowlists above are research choices, not an approved API contract. Status/event mapping for real routes remains pending.
- **Canary limits.** The validator detects the generated random canaries in raw and decoded output. It cannot prove the absence of every possible secret, binary payload or future writer path. The subprocess capture covers sink error, short write and a deliberate fallback control; it does not inspect OS-level stdout/stderr for normal records, framework startup or a real application process.
- **Panic scope.** Panics are recovered inside one in-memory request. A panic in the handler, a sink or the Go runtime, process crash recovery and supervisor behavior are not covered.
- **Single process.** Same-process concurrency was tested, not multiple processes, multiple nodes, log collectors or cross-process correlation.
- **Review status.** This is not an independent review and does not approve the proposed policy. The decision rows in the [TASK-28 review](../../../docs/specifications/ARCHITECTURE_REVIEW.md#task-28-first-change-review) remain pending.

## Cleanup and ownership

Only [logpolicy.go.tmpl](logpolicy.go.tmpl), [logpolicy_test.go.tmpl](logpolicy_test.go.tmpl), [run.sh](run.sh) and this record were added. Temporary directories and capture files were removed. The runner builds one untagged image via `--iidfile`, runs it by ID, and removes it only when Docker reports zero repository tags; it creates no PID-derived tag and will not remove a tagged image. The pinned base image remains available for reproduction; Docker's shared build cache was not inspected or pruned. No global Go installation, package, service, listener, mount, credential or source footage was left behind. No commit, push or deployment was made. Other files and concurrent work were not edited.
