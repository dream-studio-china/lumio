# Laravel Go publication probe

2026-12-12 · Partial evidence for [REQ-01 / DES-01 / TASK-01 / TEST-01](../../docs/specifications/WEEK_01.md) and [ADR-001](../../docs/adr/README.md). Isolated research only.

For TASK-28, see the [database suite](phase0-database.md), [Chrome navigation probe](phase0-browser.md) and [synthetic authorization recorder](phase0-scope.md). These are separate experiments, not an integrated application.

Phase 1 adds the [PostgreSQL 18.7 rerun](phase1-postgres.md) and the [starter middleware and logging probe](phase1-runtime.md). The middleware uses synthetic authority data, not the PostgreSQL fixture. The default logging control intentionally exposes synthetic failure markers; never use real credentials or forward its captures to a log collector.

For the [first change review](../../docs/specifications/ARCHITECTURE_REVIEW.md#task-28-first-change-review), compare the [minimal and guarded health servers](health-probe/README.md) and inspect the separate [structured logging tests](log-policy/README.md). The strict server does not use the experimental log handler.

## Findings

On macOS arm64, Go 1.27.5 built the framework root, PostgreSQL driver, queue and workflow packages at [go.laravel.com v0.3.0](https://github.com/laravel/go-framework/tree/v0.3.0). The [module](go.mod) and [checksums](go.sum) pin this experiment. Module verification and go vet passed. No application was scaffolded.

| Check | Observed result | Boundary |
|---|---|---|
| [Publication probe](publication_test.go) | Nine passes across three final runs against PGlite 0.6.3 using Node 22.23.1 and pglite-socket 0.3.3 | One backend, synthetic role, review and completeness flags |
| Migration rollback and replay | On the PostgreSQL 16.14 fixture, a failed DDL migration rolled back with no record; the same migration replayed once and a third call applied zero migrations | Reduced synthetic schema; the embedded path skips the advisory lock and migration record |
| Framework queue driver | Four top-level tests and eight subtests passed on isolated Redis 7.4.7, including competing reservations, delay, release and stale ownership | No Lumio worker or Redis restart |
| Framework workflow | Five tests matched Workflow and passed, including journal replay and compensation | No external write or process death |
| Native contention | Ten passes on a disposable PostgreSQL 16.14 container; a competing claim was skipped, two concurrent publishers produced one success and one denial, and a fresh connection read version 2 and one event | Synthetic schema; container fixture, not PostgreSQL 18.7 or host-native [native.sh](native.sh) |
| [PostgreSQL 18.7 container](phase1-postgres.md) | Two ten-iteration root-package runs passed with no skips, including migration rollback, replay and contention | The host `initdb` attempt failed at `shmget`; [native.sh](native.sh) remains unverified |

The first lease received generation 1. Missing approval, missing outputs, a viewer role and forced expiry each left version 1 and zero events. Generation 2 reclaimed the job. Generation 1 could no longer publish. An injected error after updating the pointer and inserting the outbox row rolled both back. One successful retry and one rejected replay left version 2 and one event. This tests a single candidate. Actual media checks, authenticated permissions, event delivery and competing revisions remain open.

The migrator rejected a pool of one. With two sockets, the advisory lock transaction and migration on the multiplexed backend timed out after 25 seconds. The smoke path therefore runs the migration body directly in a transaction. A single socket slot also intermittently rejected reconnects between runs. Four socket slots allow teardown overlap without providing independent database backends.

## Worker crash drill

[The recovery test](recovery_test.go) killed a child process after it closed two synthetic files and before it entered the completion transaction. An immediate claim found no available job. The parent then forced lease expiry and started a separate process. That process claimed generation 2 and checked both files against expected SHA-256 digests. A fresh connection verified the job, pointer and outbox. A late generation 1 completion was denied in all cases.

| State before reclaim | Replacement result | Current version | Outbox rows | Job done |
|---|---|---:|---:|---|
| Both objects intact | Reused outputs and published | 2 | 1 | Yes |
| Second object missing | Refused publication | 1 | 0 | No |
| Second object changed without changing length | Refused publication | 1 | 0 | No |

All three cases passed three times on PGlite. The database stayed alive. This exercises a synthetic Core worker with a database state machine, local files and deterministic digests. It does not establish Laravel Workflow recovery, host crash durability, immutable object storage, repair of bad outputs or Redis redelivery.

## Reproduce

From this directory, use Go 1.27.5 and a free loopback port 58475. The smoke runner starts an ephemeral in-memory database with no credentials. Run on an isolated development host.

```sh
go mod verify
go vet ./...
tmp=$(mktemp -d)
cp smoke.mjs "$tmp/"
npm install --prefix "$tmp" --ignore-scripts --no-audit --no-fund \
  @electric-sql/pglite@0.6.3 @electric-sql/pglite-socket@0.3.3
node "$tmp/smoke.mjs"
```

Expect three passes each for TestPublication, TestMigrationRollbackAndReplay and TestCrashRecovery with nine passing subtests, and three explicit skips for TestNativeContention per invocation.

On a Unix host with native PostgreSQL tools and Go on PATH, run [native.sh](native.sh) as a non-root user from this directory. It creates a private temporary cluster, disables TCP, runs ten iterations and removes the cluster on shutdown. Its syntax passed here. The host denied shared memory during initialization, including a separate attempt with mmap settings. The script and its 18.7 assertions await verification. The equivalent native checks passed on a disposable PostgreSQL 16.14 container, documented in [phase 0 database](phase0-database.md), not through this script.

```sh
./native.sh
```

To use an existing disposable cluster instead, set LUMIO_POC_DSN privately to a disposable PostgreSQL URL with schema creation rights. Each fixture creates a random schema and drops it on cleanup. Use direct connections. On the PostgreSQL 16.14 fixture the native path produced one migration, zero on rerun, a skipped locked row, one successful publisher and one denial, then version 2 and one event on a fresh connection. See [phase 0 database](phase0-database.md) for isolation and results.

```sh
unset LUMIO_PGLITE
go test -count=10 -v -timeout=90s ./...
```

For upstream checks, set LARAVEL_TEST_REDIS_URL to a dedicated disposable Redis instance. The driver suite can delete queue data. Use a temporary module to keep framework test dependencies separate. A skipped Redis test gives no evidence.

```sh
test -n "${LARAVEL_TEST_REDIS_URL:-}" || exit 1
(
  cd "$(mktemp -d)" || exit 1
  go mod init lumio.local/upstream
  go mod edit -require=go.laravel.com@v0.3.0
  go build -mod=mod go.laravel.com go.laravel.com/db/postgres go.laravel.com/queue go.laravel.com/workflow
  go test -mod=mod -v -count=1 -run Workflow go.laravel.com
  go test -mod=mod -v -count=1 go.laravel.com/queue/redisqueue
)
```

## Decision still open

Keep the publication invariant in one database transaction while evaluating Workflow for orchestration. Run the same drill through a durable Workflow journal and compare retry behavior and operational complexity with the explicit state machine. Revisit ADR-001 after the Workflow recovery drill and maintenance review. The reduced schema omits production policy and provenance checks.

## TEST-55 · Starter and Vue delivery

2026-12-12 · TASK-28 prerequisite · macOS arm64, Go 1.27.5, Python 3.14.6 and Node 22.23.1. The [starter probe](starter.py) verifies the SHA-256 of a pinned [Laravel Go starter](https://github.com/laravel/go/tree/c1de98e0c183109697b4be41db58730b1b06f450) before extracting it to a disposable directory. Run from the repository root with Go and npm package access. Omit the final flag for the Go-only run.

```sh
(
  set -eu
  d=$(mktemp -d)
  trap 'rm -rf "$d"' EXIT
  rev=c1de98e0c183109697b4be41db58730b1b06f450
  curl -fsSL "https://codeload.github.com/laravel/go/tar.gz/$rev" -o "$d/starter.tar.gz"
  GOWORK=off GOTOOLCHAIN=local python3 research/laravel-go/starter.py "$d/starter.tar.gz" --vue
)
```

- The unchanged starter built with read-only module resolution. An invalid application key failed without echoing the test marker. A fresh ephemeral key allowed loopback startup. GET /up and /api/version returned 200. The latter reported 0.3.0. An Inertia request to / returned the Welcome component with the expected framework version. An unknown JSON route returned 404.
- The starter selects React. In a separate temporary copy the probe supplied a minimal Vue 3.5.47 page, Inertia Vue 3.8.0, Vite 8.4.2 and plugin-vue 6.1.1. The production asset build and Go rebuild passed. With the asset manifest present, the initial unversioned Inertia request returned 409. The final probe retrieves the HTML first, verifies 409 for a stale asset version and 200 for the current one, then compares the HTTP entry bundle byte for byte with the built file.
- This checks the HTTP and asset boundary. The separate [browser probe](phase0-browser.md) mounted the Vue build in system Chrome 158, followed Inertia links in one document and detected an unresolved component. Neither path tests Safari, Firefox, mobile browsers, SSR, hydration, type checking the viewer, the visual prototype or access policy. Direct npm dependencies are pinned for the experiment. Review and lock transitive dependencies for an eventual app. The probes use memory stores and no database traffic. They do not run the starter's database refresh or migrations.
