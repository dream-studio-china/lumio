# TASK-28 health-probe experiment

2026-12-12 · External-review preparation for the [TASK-28 foundation review](../../../docs/specifications/ARCHITECTURE_REVIEW.md#task-28-first-change-review) and [TASK-28 scope](../../../docs/specifications/IMPLEMENTATION.md#task-28--core-foundation), read at review revision `a34b1d3`. Isolated research only. This is not production code, an architecture or security approval, or independent review.

## Purpose

The probe starts the pinned Laravel Go starter with one application route, `Health: "/up"`, and no sample registrations. It records the **effective** route inventory and HTTP behavior instead of changing the framework until the result matches the review wording. The starter's default local-disk mounts, public directory, and debug reload stream are therefore visible as findings.

A second, strict variant uses the same pin and framework health implementation. It tests whether actual ingress can be limited to `GET /up`: framework configuration removes servable local-disk mounts, an outermost in-process guard rejects every other method and path, and startup refuses debug or non-loopback configuration. The control runtime remains unchanged and still exits 1.

The experiment checks:

- `GET /up` response body and headers, including whether version, settings, or dependency details leak.
- Health with no database driver, no database URL, no Redis/queue connection, and no runtime network.
- `HEAD`, `OPTIONS`, `POST`, and `PUT` on `/up`.
- `/`, `/api/version`, `/probe`, an unknown path, and JSON error negotiation.
- The seeded `public/favicon.ico`, a missing build asset, and paths under `/build`.
- Unknown paths, trailing slashes, unclean paths, redirects, and SPA/fallback behavior.
- The debug-only `/_laravel/reload` stream and debug-mode error pages.
- No inherited process secret appears in a response or in either output stream.
- The strict variant's internal inventory versus actual reachability, and its fail-closed startup checks.

## Versions and pinning

| Item | Value |
|---|---|
| Host | macOS 26.3.1 arm64 |
| Container runtime | Docker 29.10.1, server linux/arm64 |
| Image reference | `golang@sha256:69a66737734b5ce5a8fd0d5f4a6f2cfa052d4c5771d9617947b0603680551deb` (pinned; used by `run.sh`) |
| Local tag | `golang:1.27.5` |
| Image ID | `sha256:9f5b3f30f3c4d793dd26cdc22e3aee85695add86e3ff47577b78378054f13b68` |
| Go | `go1.27.5 linux/arm64` |
| Python in the image | 3.13.5 |
| Starter revision | `c1de98e0c183109697b4be41db58730b1b06f450` |
| Starter archive SHA-256 | `c73c3c70b243b4bd91997bdd4f6843f945fda2121398f9551c57a55c791e3f74` |
| Framework | `go.laravel.com v0.3.0` |
| Seeded favicon | 15,086 bytes, SHA-256 `612b32ed90c476596b365ac6494aa26432e7ec2d37eac4729cf431c43c0af90b` |

The starter revision and archive hash match the pin used by the existing [starter probe](../starter.py). This experiment duplicates those constants instead of importing the larger browser/database harness.

## Isolation and changes

The build stage downloads the pinned archive with `curl`, verifies the SHA-256 before extraction, runs `go mod verify`, and builds with `-mod=readonly -trimpath` and `CGO_ENABLED=0`. It copies [bootstrap_app.go.tmpl](bootstrap_app.go.tmpl) over `bootstrap/app.go` in a disposable copy and builds the control binary. It then copies [strict_main.go.tmpl](strict_main.go.tmpl) over `main.go` and builds the strict binary. No other starter source is edited. The control template does not register the starter's web, API, channel, sample, command, job, listener, schedule, seeder, migration, service, or database-driver code. `go list -deps .` links only `app/bootstrap` from the application in the control build, and no `go.laravel.com/db/postgres` driver in either build.

The strict binary keeps the framework `Health: "/up"` implementation but:

- Clears every servable local-disk mount through `Options.Configure`; a dummy unmounted disk keeps the framework storage service valid. This removes the two storage routes from the internal inventory.
- Wraps the whole `App` in an outermost `http.Handler` guard. Only a request whose method is GET and whose exact raw `RequestURI` is `/up` reaches `App.ServeHTTP`, which invokes the framework health path. Decoded paths are not enough: `/%75p` decodes to `/up`, and `/up?x=1` has a query target. Both are rejected.
- Sets `DisableGeneralOptionsHandler` so `OPTIONS *` reaches the guard instead of the server's general OPTIONS response. Other methods and targets receive an empty 404 with `Cache-Control: no-store` and `X-Content-Type-Options: nosniff`.
- Rejects any command-line arguments, `APP_DEBUG=true`, and a non-loopback `SERVER_HOST` by source order before `net.Listen`. It checks the actual bound listener address as well.
- Prints only fixed startup failure codes (`strict: refused: arguments`, `debug`, `non-loopback`, or a generic failure) and a fixed `strict server listening` line. No raw framework error, host value, or port is echoed at startup.
- Supports an inventory-only diagnostic through `PROBE_INVENTORY=1`; that path runs `route:list` and exits without opening a listener. It is not an HTTP-serving bypass.

The runtime stage:

- Uses the same Linux arm64 image with `--network none`, so only its own loopback exists.
- Does not publish a port. There is no `-p`/`--publish` argument and no host listener.
- Binds the application to `127.0.0.1` on a free port inside the container.
- Runs as UID/GID `65534`, with a read-only root filesystem, `--tmpfs /tmp`, `--cap-drop=ALL`, `--security-opt=no-new-privileges`, and a process limit.
- Receives no host environment. The child application environment is constructed from scratch by `probe.py`; it contains no `DATABASE_URL`, Redis URL, credential, or host variable.
- Uses a fresh valid `APP_KEY`, an `APP_NAME` canary, and a synthetic key canary. Every response body and output stream is checked for both canaries.

The framework root package still compiles generic `db`, `redis`, `queue`, and `workflow` packages. That is not a live dependency: no database driver, URL, queue connection, or network route is configured or reachable.

## Exact reproduction

Prerequisite: the pinned `golang@sha256:69a667...` image is already present for linux/arm64 (the local `golang:1.27.5` tag identifies it here). The script fails rather than pulling it, installing host packages, or building an image. The build stage needs outbound access to `codeload.github.com` and the Go module proxy. The runtime stage has no network.

From the repository root:

```sh
cd research/laravel-go/health-probe
./run.sh
```

`run.sh` resolves the pinned digest, prints the Docker and image versions, builds the disposable starter copy, and runs the control and strict probes in one no-network runtime container. The temporary directory and containers are removed on exit or interrupt. No volume, image, port, or module cache is left on the host.

A direct control run still exits 1. The combined script treats that as the expected negative control: it exits 0 only when the control output contains exactly one `RESULT observation_failures=0 boundary_conflicts=4`, the control process exits 1, the strict process exits 0, and the strict output contains exactly one `RESULT strict_observation_failures=0 residual_internal=4`. Any other control or strict exit, missing result line, duplicate result line, or crash propagates as a nonzero combined exit.

Expected final line on the pinned versions: `COMBINED control_exit=1 strict_exit=0 expected=ok`, exit 0.

## Effective route inventory

`route:list --json` from the minimal application:

| Methods | URI | Name | Handler |
|---|---|---|---|
| `GET\|HEAD` | `/up` | — | `health check` |
| `GET\|HEAD\|PUT` | `/storage/private/local/{path...}` | `storage.local` | `go.laravel.com.mountedDisk.serve` |
| `GET\|HEAD\|PUT` | `/storage/{path...}` | `storage.public` | `go.laravel.com.mountedDisk.serve` |

The application route function registers only `/up`. The two storage routes are added by the framework's default local-disk mounts, not by the template. They are the first boundary conflict. `route:list` does not list `/`, `/api/version`, sample handlers, channels, `/_laravel/reload`, or the public directory. The public directory is served outside the route table.

## HTTP observations

All requests used the loopback listener inside the `--network none` container. `rid=ok` below means a 32-hex `X-Request-Id` header was present.

| Request | Status | Body length | Notes |
|---|---:|---:|---|
| `GET /up` | 200 | 212 | exact health page; `text/html; charset=utf-8` |
| `HEAD /up` | 200 | 0 | `Content-Length: 212`; no body |
| `OPTIONS /up` | 404 | 4,085 | no `Allow` header |
| `POST /up` | 404 | 4,085 | no `Allow` header |
| `PUT /up` | 404 | 4,085 | no `Allow` header |
| `GET /up/` | 404 | 4,085 | no redirect |
| `GET //up` | 404 | 4,085 | no redirect |
| `GET /` | 404 | 4,085 | no Welcome component or page |
| `GET /api/version` | 404 | 4,085 | no framework version |
| `GET /api/version` + `Accept: application/json` | 404 | 23 | `{"message":"Not Found"}` |
| `GET /probe` | 404 | 4,085 | no starter/browser probe page |
| `GET /_laravel/reload` (`APP_DEBUG=false`) | 404 | 4,085 | debug stream disabled |
| `GET /favicon.ico` | 200 | 15,086 | exact seeded asset |
| `HEAD /favicon.ico` | 200 | 0 | `Content-Length: 15086`; no body |
| `GET /favicon.ico/` | 200 | 15,086 | trailing slash silently served, no redirect |
| `GET /favicon.ico/.` | 404 | 4,085 | no redirect |
| `GET /a/../favicon.ico` | 404 | 4,085 | no redirect/cleanup fallback |
| `GET /build/probe.js` | 404 | 4,085 | no Vue build asset |
| `GET /build/.vite/manifest.json` | 404 | 4,085 | no manifest |
| `GET /.env` | 404 | 4,085 | no environment file exposure |
| `GET /go.mod` | 404 | 4,085 | no source disclosure |
| `GET /missing` | 404 | 4,085 | generic HTML 404; no SPA fallback |
| `GET /missing` + `Accept: application/json` | 404 | 23 | `{"message":"Not Found"}` |
| `GET /missing/` | 404 | 4,085 | no redirect |
| `GET /storage` | 404 | 4,085 | mount route exists but the base path is not served |
| `GET /storage/` | 404 | 4,085 | no redirect |
| `GET /storage/missing.txt` | 404 | 4,085 | public disk has no such file |
| `GET /storage/private/local/missing.txt` | 404 | 4,085 | unsigned private access denied |
| `PUT /storage/private/local/probe.txt` | 404 | 4,085 | unsigned upload denied; no write |

No primary response in the run carried a `Location` header. `/up/` is not redirected to `/up`; `/favicon.ico/` is not redirected but is served because the kernel trims the trailing slash before static lookup. This asymmetry is a framework default, not a probe change.

### `/up` response

Body, 212 bytes:

```html
<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>Application up</title>
<style>html{min-height:100%;background:linear-gradient(oklch(84.5% 0.143 164.978),#fff)}</style></head><body></body></html>
```

SHA-256: `800a990a8f30f7398bc24bed6173c4b60f449560936579b16790960562e3ca35`.

Headers: `Content-Length: 212`, `Content-Type: text/html; charset=utf-8`, a 32-hex `X-Request-Id`, and `Date`. There is no `Server`, `X-Powered-By`, framework version, app name, database setting, route detail, or dependency list in the body or headers. The body contains only the title and inline style. The synthetic `APP_NAME` and `APP_KEY` canaries did not appear in any response body or output stream.

The health response also has **no** `X-Frame-Options`, `X-Content-Type-Options`, or `Content-Security-Policy`. It is answered by the kernel before routing and middleware, whereas the 404 pages do carry `X-Frame-Options: SAMEORIGIN` and `X-Content-Type-Options: nosniff`. This is a framework default; the probe did not disable security middleware.

### Static and fallback behavior

- The starter's real `public/favicon.ico` is served with `Content-Type: image/vnd.microsoft.icon`, `Accept-Ranges: bytes`, and the exact expected SHA-256. This proves the public static layer is active even though no asset route is registered. It is the third boundary conflict against a literal "only `/up`" boundary.
- No Vue build was supplied. `/build/probe.js` and `/build/.vite/manifest.json` are 404; the experiment therefore does not test a built Vue manifest or browser mounting.
- Unknown paths are 404 for HTML and JSON. There is no SPA fallback, no API fallback without API routes, and no redirect on unclean or double-slash paths.
- `.env` and `go.mod` are not under the public directory and remain 404.

### Debug mode

A second disposable server ran with `APP_DEBUG=true` only:

- `/` remains 404 without the Welcome component.
- `/up` returns the same exact 212-byte body and headers as the non-debug run.
- `/missing` remains a generic 404; no stack, source path, request data, `APP_KEY`, or `APP_NAME` canary appeared.
- `/missing` with `Accept: application/json` remains `{"message":"Not Found"}`.
- `/up/` remains 404.
- `GET /_laravel/reload` returns `200 OK`, `Content-Type: text/event-stream`, and the first event:

```text
event: version
data: <process-hex>-<view-mtime-nanos>
```

The probe closes the stream after the first event. The server logs the client-aborted request as status 499 during shutdown. This debug endpoint is the fourth boundary conflict; it is disabled when `APP_DEBUG=false` and must remain so outside disposable tests. No 5xx route exists in the minimal application, so debug stack rendering for a server error was not exercised.

### Process and logs

Both control server runs exited 0 on SIGTERM with empty stdout. The startup line went to stderr. Neither run configured a database, Redis, queue, provider, or background job; no `panic`, `level=ERROR`, `connection refused`, `dial tcp`, `postgres://`, `redis://`, or `DATABASE_URL` marker appeared. The `LOG_LEVEL=debug` request log included the expected methods and statuses; the debug run's aborted stream produced the expected 499 line. No connection error or startup delay appeared.

## Strict variant: GET /up ingress

The strict binary uses the same starter revision, framework release, image, health body, and runtime isolation. It first asks whether the framework can express the boundary through configuration. It cannot make the kernel health check GET-only: `web.Kernel.isHealthCheck` accepts GET and HEAD, and the health path runs before routing and middleware. The framework also has no option to disable the public static directory or the debug reload path. The strict variant therefore uses framework configuration where available (removing servable disks) and an outermost in-process guard for the remaining reachability. The guard compares the exact raw `RequestURI`, not a decoded path, and `DisableGeneralOptionsHandler` makes `OPTIONS *` reach the guard.

### Internal inventory versus reachability

After `Options.Configure` replaces the default disks with one unmounted disk, `route:list --json` shows only the framework health entry:

| Methods | URI | Name | Handler |
|---|---|---|---|
| `GET\|HEAD` | `/up` | — | `health check` |

The storage mount routes are gone from the internal inventory. The starter's `public/favicon.ico` is still present on disk with the same SHA-256, and the framework's HEAD health and debug reload code remain in the binary. Those internal features are not reachable through the strict listener:

| Request | Strict result | Notes |
|---|---:|---|
| `GET /up` | 200 | exact 212-byte framework health body and SHA-256; 32-hex `X-Request-Id` |
| `HEAD /up` | 404 | empty body; the control's 200 HEAD path is closed |
| `OPTIONS /up` | 404 | empty body; no `Allow` |
| `OPTIONS *` | 404 | empty body; general OPTIONS handler disabled |
| `POST /up` | 404 | empty body; no `Allow` |
| `PUT /up` | 404 | empty body; no `Allow` |
| `GET /up/` | 404 | empty body; no redirect |
| `GET //up` | 404 | empty body; no redirect |
| `GET /%75p` | 404 | empty body; decodes to `/up` but raw target is not exact |
| `GET /up?probe=1` | 404 | empty body; query target is not exact |
| `GET /up?` | 404 | empty body; empty-query target is not exact |
| `GET /` | 404 | empty body; no Welcome page |
| `GET /api/version` | 404 | empty body; no version |
| `GET /probe` | 404 | empty body; no probe page |
| `GET /_laravel/reload` | 404 | empty body; no event stream |
| `GET /favicon.ico` | 404 | empty body despite the seeded file being present |
| `GET /favicon.ico/` | 404 | empty body; no redirect |
| `GET /build/probe.js` | 404 | empty body; no build asset |
| `GET /.env` | 404 | empty body; no environment file |
| `GET /go.mod` | 404 | empty body; no source file |
| `GET /missing` | 404 | empty body; no SPA fallback |
| `GET /missing/` | 404 | empty body; no redirect |
| `GET /storage` | 404 | empty body; internal mount route already removed |
| `GET /storage/` | 404 | empty body; no redirect |
| `GET /storage/missing.txt` | 404 | empty body |
| `GET /storage/private/local/missing.txt` | 404 | empty body; unsigned access denied |
| `PUT /storage/private/local/probe.txt` | 404 | empty body; no write |

Every rejection had no `Location` and no `Allow` header and a zero-length body. The guard set `Cache-Control: no-store` and `X-Content-Type-Options: nosniff` on every rejection. No canary or key appeared in any strict response body or output stream. The strict server exited 0 after SIGTERM and logged no dependency or error marker.

### Fail-closed startup checks

The strict probe starts the binary with failing configuration, observes a nonzero exit, and checks that the port is closed **after the process has exited**:

| Case | Result |
|---|---|
| `APP_DEBUG=true` | exit 1: `strict: refused: debug`; port closed after exit |
| `SERVER_HOST=0.0.0.0` | exit 1: `strict: refused: non-loopback`; port closed after exit |
| arguments `serve --host 0.0.0.0` | exit 1: `strict: refused: arguments`; port closed after exit |

The post-exit port check cannot by itself exclude a transient bind between process start and exit, and the probe does not claim it does. Refusal before `net.Listen` is established by source order in [strict_main.go.tmpl](strict_main.go.tmpl): the argument check precedes application construction, and the debug and host checks precede `net.Listen`; the inventory path returns before `net.Listen`. The same distinction applies to the inventory-only `PROBE_INVENTORY=1` run: its port was closed after exit, and source order shows it does not listen.

Startup output is fixed. The normal line is `strict server listening` with no address, and failures print only fixed codes; no raw framework error or host value is echoed. There is no CLI flag or command that selects a serving path without the guard.

### Residual internal features

The strict variant limits actual ingress but does not remove every framework feature internally:

- `public/favicon.ico` remains on disk; only the guard makes it unreachable.
- The health route still advertises `GET|HEAD`; only the guard closes HEAD.
- The framework debug reload code remains in the binary; startup refuses `APP_DEBUG=true` before `net.Listen` (source order) and the guard rejects the path when debug is false.
- The framework has no configuration switch for the public directory or debug reload, so the outermost guard is required. No framework fork was made.

## Boundary conflicts and failures

The control variant does not satisfy the strict review wording, and the probe records that instead of removing defaults or relaxing checks. It exits 1 with four boundary conflicts:

1. **Effective route inventory.** Framework local-disk mounts add `GET|HEAD|PUT /storage/private/local/{path...}` and `GET|HEAD|PUT /storage/{path...}`. The application only registers `/up`.
2. **HEAD /up is allowed.** The framework health check answers `GET|HEAD`, so `HEAD /up` returns 200 with the same headers and no body. A literal GET-only boundary is not met. This is an explicit GET-only conflict.
3. **Public static directory.** The starter's `public/favicon.ico` is reachable at `/favicon.ico` even though no route registers it. If the "no asset delivery" boundary is literal, this fails; if seeded public files are acceptable, treat this as an observation. No Vue build or SPA fallback exists in this run.
4. **Debug reload endpoint.** `APP_DEBUG=true` exposes `/_laravel/reload` as an event stream. `APP_DEBUG=false` returns 404, so this is conditional on a test-only mode.

The strict variant resolves the reachability part of all four on its own listener: storage routes are removed by framework configuration, and the guard closes HEAD, public static delivery, and debug. It does not remove the internal features; see the residual list above. Framework configuration alone is insufficient because the health method check, public directory, and debug reload path have no application option.

Additional control defaults recorded without weakening the probe:

- The health endpoint is outside the router and middleware. Unsupported methods to `/up` are 404, not 405, and carry no `Allow`. They are denied, but the usual router method contract does not apply. The strict guard likewise returns empty 404s, not 405s.
- `/up/` is 404 while `/favicon.ico/` is 200 because trailing-slash trimming happens before router/static handling but not before the original-path health match. The strict guard rejects both with an empty 404.
- The health page lacks the global security headers that 404 pages receive.
- The storage mount routes are listed but their base paths (`/storage`, `/storage/`) are 404; only path-suffixed unsigned requests reach the 404 denial.

None of these is a production configuration. They are evidence for the first-change review; the experiment does not authorize a route, static policy, debug setting, or production change. The strict guard is an in-process research control, not an approved production design.

## Limits

- Only loopback HTTP inside a disposable Linux arm64 container. No host listener, proxy, TLS, Unix socket, or real network namespace beyond `none`.
- The strict variant uses a custom `http.Server` with an outermost guard instead of the framework `serve` command. It exercises the framework health handler and app, but not framework serve ticks, proxy handling, or the full CLI lifecycle.
- The exact `RequestURI` rule means queries and encoded path forms are rejected; only the literal request target `/up` is allowed. `OPTIONS *` is covered only because the strict server disables the general OPTIONS handler.
- The strict inventory diagnostic (`PROBE_INVENTORY=1`) returns before `net.Listen` in source order and is not a serving path; the probe observes its port closed after exit. No command-line argument or alternate command bypasses the guard.
- The strict variant removes only servable local-disk mounts through framework configuration. The public file, health HEAD method, and debug reload code remain internally; the guard and debug refusal are what close reachability. No framework fork was made.
- Fail-closed port checks observe closure after each process exits. They do not exclude a transient bind; refusal before `net.Listen` is source-order evidence in `strict_main.go.tmpl`, not a runtime observation.
- The combined script exits 0 only for the exact expected negative control plus strict success. A direct control run still exits 1; unexpected exits, crashes, missing result lines, or duplicate result lines are nonzero.
- No browser, Vue/npm build, manifest, SSR, or asset hashing. The favicon is the only seeded static asset tested.
- No database, Redis, queue, provider, or storage service. The no-database path is proved by absence of a driver and URL, not by a configured-but-down database pool.
- No 5xx handler or panic path exists in either minimal bootstrap, so debug error-detail rendering and stack redaction are untested. The existing [runtime probe](../phase1-runtime.md) covers those synthetic failure paths with a different fixture.
- No request-ID injection, duplicate/reused IDs, concurrency, slow requests, or shutdown-drain test.
- No logging redaction review. This probe only checks that its canaries do not appear in the tested response bodies and streams.
- The build stage uses network access for the pinned archive and Go modules. That is build-time supply, not an application runtime dependency.
- The `Last-Modified` value of the favicon depends on extraction time and is not an assertion.
- The pinned route table and request behavior are specific to `go.laravel.com v0.3.0` and revision `c1de98e0...`; re-pin and re-review before using another version.

## Files

- [run.sh](run.sh) — host launcher, pinned-digest check, private temp and cidfile cleanup, build and no-network runtime container; runs both probes and checks expected results.
- [build.sh](build.sh) — checksum verification, extraction, template copy, module verification, control and strict builds, linked-package checks.
- [bootstrap_app.go.tmpl](bootstrap_app.go.tmpl) — minimal control bootstrap copied to `bootstrap/app.go` in the disposable copy; not a discoverable Go source in this directory.
- [strict_main.go.tmpl](strict_main.go.tmpl) — strict entry point copied to `main.go`: framework health, configured disk removal, exact-`RequestURI` GET /up guard, fail-closed startup, fixed startup output.
- [probe.py](probe.py) — control route inventory, loopback HTTP requests, debug stream, canary checks, and report.
- [strict_probe.py](strict_probe.py) — strict inventory, exact-target and rejection checks, fail-closed observations, and residual checks.

## Cleanup and rollback

`run.sh` creates a private `0700` temporary directory and passes `--cidfile` to both containers. Cleanup reads only the 64-hex container IDs Docker wrote to those cidfiles and removes those exact IDs; it does not use PID-derived names, name patterns, or `docker ps` filters. It then removes the temporary directory. Containers also run with `--rm`, and the build does not create an image, volume, published port, or host module cache. A SIGKILL bypasses the trap; the cidfiles and IDs are then the only cleanup handles. No repository file outside this directory is changed by this probe, and nothing is committed.
