# Phase 1 · runtime kernel and redaction probe

2026-12-12 · [TASK-28](../../docs/specifications/IMPLEMENTATION.md#task-28--core-foundation) prerequisite for [REQ-04 / REQ-11](../../docs/00-project/PRD.md) · Isolated research only.

**Status: passed.** The final 14-scenario probe and default-logging control passed three consecutive runs on a disposable Linux arm64 container. The earlier 12-scenario snapshot was also independently observed. The macOS host used for the first runs later blocked every newly built ad-hoc Go binary at `_dyld_start`; that host block remains an environment limitation, not a probe result.

This does not start TASK-28, create `apps/core`, register a persistent route, or claim TEST-10, TEST-44, TEST-45 or TEST-55. All fixtures and captures were disposable.

## Change

New files only:

- [runtime_probe.py](runtime_probe.py) verifies the starter bytes once, extracts those same bytes from memory, overlays [runtime-fixture](runtime-fixture), strips `.go.tmpl` only in the disposable copy, builds with the verified temporary Go toolchain, probes one loopback route and removes the temporary tree.
- [runtime-fixture/bootstrap/app.go.tmpl](runtime-fixture/bootstrap/app.go.tmpl) is the pinned starter bootstrap plus test-only `Errors.Render`, `Errors.Respond` and `LogHandler`.
- [runtime-fixture/routes/web.go.tmpl](runtime-fixture/routes/web.go.tmpl) is the pinned starter route file plus `runtimeprobe.Register(route)`.
- [runtime-fixture/runtimeprobe/runtimeprobe.go.tmpl](runtime-fixture/runtimeprobe/runtimeprobe.go.tmpl) contains the synthetic authority, route middleware, protected operation, problem response, counter headers and redacting `slog.Handler`.

The `.go.tmpl` suffix keeps the fixture out of normal Go package discovery. The runner rejects a discoverable `.go` file under `runtime-fixture/` and creates ordinary `.go` files only in the disposable starter copy.

Build and server environments are explicit allowlists. Build `HOME`, `TMPDIR`, `GOPATH`, `GOMODCACHE`, `GOCACHE` and `GOTMPDIR` live inside the disposable tree; `GOENV=off` avoids user configuration. The server receives a separate minimal environment containing only synthetic application values, a closed loopback `DATABASE_URL`, a random ephemeral `APP_KEY`, and no inherited credentials. Build output and boot failures are never printed; only static status or exit codes are reported.

The route is registered only in the disposable copy:

```go
route.Get(ProbePath, Probe).
    Middleware(auth.Via[models.User](Resolve), Authorize{})
```

`auth.Via` is the framework's real bearer-token middleware. It resolves the opaque token to a synthetic `models.User`; `Authorize` then loads one server-side session record. The starter's `auth.Session` and Inertia middleware still run in the web group. Request fields such as `X-Action`, `X-Realm`, `X-Target`, `X-Role`, `X-Principal-ID` and `X-Policy-Version` are ignored. The action `submission.edit`, realm `channel`, target `submission-runtime-a`, channel `channel-runtime-1` and policy version `synthetic-runtime-v1` are fixed.

Each denial token changes exactly one server-side fact:

| Scenario | Single fault | Fixed response | Decision outcome | Entered | Completed |
|---|---|---|---|---:|---:|
| Missing bearer | no token | 401 `unauthenticated` | none | 0 | 0 |
| Forged bearer | unknown token | 401 `unauthenticated` | none | 0 | 0 |
| Viewer role | role `viewer`, author matches | 403 `forbidden` | `role_missing` | 0 | 0 |
| Wrong realm | realm `service` | 403 `forbidden` | `realm_mismatch` | 0 | 0 |
| Missing membership | membership absent, role still `owner` | 403 `forbidden` | `membership_missing` | 0 | 0 |
| Target mismatch | target ID differs | 404 `not_found` | `target_out_of_scope` | 0 | 0 |
| Channel mismatch | channel ID differs | 404 `not_found` | `channel_mismatch` | 0 | 0 |
| Inactive channel | active flag false | 404 `not_found` | `channel_inactive` | 0 | 0 |
| Noneditable target | editable flag false | 409 `state_conflict` | `target_not_editable` | 0 | 0 |
| Wrong author | author differs | 403 `forbidden` | `not_author` | 0 | 0 |
| Unavailable authority | authority lookup failure | 503 `authority_unavailable`, `Retry-After: 1` | none | 0 | 0 |
| Valid | none | 204 | `allow` | 1 | 1 |
| Injected runtime error | after allow | 500 `internal_error` | `allow`, then failure | 2 | 1 |
| Panic | after allow | 500 `internal_error` | `allow`, then panic | 3 | 1 |

Every deny case asserts zero protected-operation entry and zero completion. The unavailable-authority case fails before `Authorize`. The injected error and panic enter after allow and leave the earlier completed effect unchanged; they do not prove rollback after a partial write.

## Results and correlation

Each request carried a synthetic cookie, a synthetic request header and forged realm/target/role/principal fields. The valid request carried the same forged fields, so allow depended on the server-resolved session and fixed route facts, not request claims.

Every response carried a non-empty unique `X-Request-Id`. Each problem body matched it in `correlation_id`; each request log slice contained the same `request_id`; each decision log recorded the expected internal outcome. The 14 scenarios produced 14 unique IDs. The three 5xx responses each produced a correlated `error`-level line with a Go `type`; the 4xx and 204 responses produced none. The panic line also carried a non-empty `stack`. The injected-error and panic lines contained `[redacted]`; the unavailable-authority line did not.

The runner reads both stdout and stderr only after the server has stopped. It then asserts that neither capture contains a synthetic bearer, cookie, request, authority-cause, injected-error or panic marker. The final capture summary, with marker values omitted:

```text
PASS process self-check: lingering child group cleaned after leader exit
PASS run_command self-check: normal, nonzero and interrupted lingering leaders cleaned
PASS capture self-check: stdout-only and late markers detected
PASS runtime probe: 14 scenarios, 14 unique correlated requests, 3 protected entries and 1 completed effect, 3 correlated failure logs, no synthetic markers in either capture
CONTROL default logging: injected marker present=yes panic marker present=yes credential markers present=no; both captures inspected after shutdown
```

Every child is registered immediately after `Popen` and is stopped before its registration is removed on every path: success, nonzero exit, timeout, and interrupted wait. `run_command` and `Server.stop` use the same try/finally invariant; the process self-check registers before waiting and unregisters in its finally. The self-checks cover a normal leader and a nonzero leader that leave a pipe-closing descendant behind, plus an interruption before `communicate` completes. No duplicate stop or stale PGID remains. The capture self-check writes a marker only to a stdout file and appends a later marker after a clean read; the same checks reject both. No broad `pkill`/`killall` is used.

## Evidence snapshots

These are different snapshots. The hashes distinguish them.

### Earlier 12-scenario snapshot (independent DevOps one-run)

Linux arm64 Debian 13.8, Python 3.14.11, Go 1.27.5, `go.laravel.com v0.3.0`.

| File | SHA-256 |
|---|---|
| `runtime_probe.py` | `28762aa7b51158b01fbd9d69894f0ae884279164caa9c162352f2e5cb00791f7` |
| `runtime-fixture/bootstrap/app.go.tmpl` | `b4c1afa383230d92798ca376cfb43a305f40015e71d19af17c18368159703d09` |
| `runtime-fixture/routes/web.go.tmpl` | `5a7e9e9bf3f866a0df6f49159609e976a30d3acf40b01930ca16c3207911da51` |
| `runtime-fixture/runtimeprobe/runtimeprobe.go.tmpl` | `8c0c68fe2c4717f2332702df80e1bc7fdcc90c536e4cd1a7e01da75c5fb572c9` |

That run observed 12 unique IDs, three protected entries, one completed effect, three correlated failure logs, both capture self-checks, and the default control with injected and panic markers but no credential markers.

### Final 14-scenario snapshot (this review pass)

Linux arm64 Debian 13.8, Python 3.14.11, Go 1.27.5, `go.laravel.com v0.3.0`. The final probe and control passed three consecutive disposable container runs.

| File | SHA-256 |
|---|---|
| `runtime_probe.py` | `0bab84c1250ddf72dc79052b05dacb6c0d6d17117122b3c329f39223a9f03690` |
| `runtime-fixture/bootstrap/app.go.tmpl` | `b4c1afa383230d92798ca376cfb43a305f40015e71d19af17c18368159703d09` |
| `runtime-fixture/routes/web.go.tmpl` | `5a7e9e9bf3f866a0df6f49159609e976a30d3acf40b01930ca16c3207911da51` |
| `runtime-fixture/runtimeprobe/runtimeprobe.go.tmpl` | `5846c45b4e885117ff3abe80888f0f047fae573930e47540d5f4de342b94b785` |

In the preceding 14-scenario snapshot, a watcher sent `SIGTERM` to the Python parent while the detached server was running. The parent exited 143, wrote one `INTERRUPTED signal=15` line, left no live registered Python, Go or server process, and left no `/tmp/lumio-runtime-probe-*` capture directory. In the final snapshot, a build-phase `SIGTERM` test also exited 143 with the interruption line and no temporary captures; the final `run_command` self-check covers interruption before `communicate` completes. The runner tracks only registered child PIDs and their new-session process groups; it sends `SIGTERM`, waits a bounded interval, then sends `SIGKILL` to the same group. It uses no broad process search or kill. A process can be stopped with `SIGKILL` or a container teardown, which cannot run this cleanup; a container PID 1 that does not reap orphans may leave zombie entries after the group is killed. Those are not running processes.

## Redaction boundary

The pinned framework's default logger records full error messages and panic values. The control removes the test adapter from a second disposable copy and observes both known failure markers, while bearer/cookie/request markers remain absent:

| Logger configuration | Injected marker | Panic marker | Credential markers |
|---|---|---|---|
| Test adapter (`Options.LogHandler`) | No, `[redacted]` | No, `[redacted]` | No |
| Default pinned logger (control) | Yes | Yes | No |

The adapter is marker-only replacement of three known synthetic failure strings. It is not a general secret scrubber, does not detect unknown credentials, and does not prove production redaction. A production application must keep secrets out of error text and panic values or install a reviewed adapter and inspect the real log pipeline.

## Environment and checks

| Component | Observed value |
|---|---|
| Final runtime host | Linux arm64, Debian 13.8 container; no published ports or mounts used |
| Go | `go1.27.5.linux-arm64`; archive SHA-256 `6646f0fca41f88090aef3ebbfc2b93a80b33c329f16f8a140302809eea0ebbdb` |
| Python | 3.14.11 in the container |
| Starter | revision `c1de98e0c183109697b4be41db58730b1b06f450`; archive SHA-256 `c73c3c70b243b4bd91997bdd4f6843f945fda2121398f9551c57a55c791e3f74` |
| Framework | `go.laravel.com v0.3.0` per [go.mod](go.mod) |
| New dependencies | None; fixture uses the framework and Go standard library; runner uses the Python standard library |
| Database, broker, browser | None; `DATABASE_URL` points at a closed loopback endpoint and is never queried |

The equivalent repository checks were rerun in a disposable Linux copy containing the research module's `go.mod`, `go.sum`, Go sources and `runtime-fixture`, with no repository mounts:

```sh
GOTOOLCHAIN=local GOFLAGS=-mod=readonly go list ./...
GOTOOLCHAIN=local GOFLAGS=-mod=readonly go vet ./...
go mod verify
```

`go list ./...` printed only `lumio.local/probe`; `go vet ./...` and `go mod verify` passed. `gofmt` output was clean. `go.mod`, `go.sum`, `native.sh` and `smoke.mjs` were not modified.

## Reproduce

The validated Linux path used a temporary build context containing only `runtime_probe.py` and `runtime-fixture`, with no mounts and no published ports. It downloaded the Go and starter archives and verified both SHA-256 values before building `python:3.14-slim` and running the probe. The host macOS path remains the same except for the platform-specific Go archive; this host currently blocks newly built ad-hoc Go binaries at `_dyld_start`.

```sh
set -eu
ctx=$(mktemp -d)
trap 'rm -rf "$ctx"' EXIT
cp research/laravel-go/runtime_probe.py "$ctx/"
cp -R research/laravel-go/runtime-fixture "$ctx/"
# Add a Dockerfile that:
#   - starts from python:3.14-slim
#   - installs curl and ca-certificates
#   - downloads and checksum-verifies go1.27.5.linux-arm64.tar.gz
#   - downloads and checksum-verifies the pinned starter archive
#   - copies runtime_probe.py and runtime-fixture
#   - runs: python3 runtime_probe.py /tmp/starter.tar.gz --control-default-logging
docker build -t lumio-runtime-probe "$ctx"
docker run --rm lumio-runtime-probe
```

Expect the process and capture self-check lines, 14 `PASS scenario=...` lines, the runtime summary, and the control line shown above. Use an isolated development host and a private terminal because the control intentionally writes synthetic markers to its disposable capture.

## Remaining gaps

- This is a test-only fixture. It does not exercise a real identity provider, bearer-token store, session store, database authority, membership service, policy-version store, revocation propagation or multi-node consistency.
- It covers one fixed action/realm/target, not the 69-action matrix. Decision codes, messages and the `application/problem+json` shape are fixture-defined and are not approved API contracts.
- The protected operation is an in-memory counter. It does not prove transaction rollback, durable audit, outbox delivery or recovery after a partial domain write.
- The redaction adapter is marker-only. It does not establish production redaction or that unknown secrets never reach logs.
- The run uses stderr JSON logs only. Daily files, external log collectors, sampling, retention and multi-process correlation were not tested.
- The probe sends its own request IDs; inbound `X-Request-Id` preservation and spoofing were not tested.
- The web group's encrypted-cookie session middleware ran, but the synthetic cookie was intentionally invalid and ignored. Cookie security, CSRF, CORS, trusted hosts/proxies and rate limiting were not established.
- `SIGKILL`, a killed container, or a non-reaping container PID 1 can bypass or outlive cleanup. Parent `SIGTERM`/`SIGINT` is handled; a normal host init reaps orphaned zombies.
- No browser, database, broker, deployment or production route was involved. No `apps/core` application exists.

## Cleanup and ownership

Only [runtime_probe.py](runtime_probe.py), [runtime-fixture](runtime-fixture) and this record were added. Temporary build contexts, containers, captures and caches were removed. No global Go installation, database container, published listener, npm package or credential was left behind. No commit, push or deployment was made. Other files and concurrent work were left untouched.
