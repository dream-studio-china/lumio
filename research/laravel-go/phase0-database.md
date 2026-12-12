# Phase 0 · isolated database validation

2026-12-12 · [TASK-28](../../docs/specifications/IMPLEMENTATION.md#task-28--core-foundation) database slice · Isolated research only.

**Status: passed on an isolated disposable cluster.** The new migration test, native contention and the existing embedded suite pass. This is not production approval.

## Change

[publication_test.go](publication_test.go) adds `TestMigrationRollbackAndReplay` using the existing `db.Migrator`, `db.Migration`, `db.Transaction`, `db.Exec`, `db.SelectOne` and `db.From` APIs.

- The migrator path runs a migration that creates `migration_marker` and adds `video.published_at`, then returns the injected `partialDDL` error before the migration record is written. It asserts that the table and column are absent and that no record exists.
- It replays the **same** migration name, asserts one application and one record, then asserts a third `Migrate` call returns zero.
- With `LUMIO_PGLITE=1`, the test runs the same body through `db.Transaction` and logs that the advisory lock and migration record are skipped, matching the existing fixture limitation.

The earlier SQL-only workaround was removed. The native Go suite now covers the real transaction, replay and contention paths.

## Environment

| Component | Observed value |
|---|---|
| Host | macOS 26.3.1 (25D771280a), arm64 |
| Go | Official `go1.27.5.darwin-arm64.tar.gz`, SHA-256 `fc3e42ad253316ca380b8c79650e5949a2070035240bcba14020400eef19d2b0`, extracted fresh for the run; `go/bin/go` SHA-256 `36596af896fb5cf4601a7a061e2df0df2a9367179692a0bf11a230908ffbf972` |
| Module | `go.laravel.com v0.3.0`, `pgx v5.12.0`, Go 1.27.5 per [go.mod](go.mod) |
| PostgreSQL | `postgres:16`, server 16.14, image SHA-256 `33f923b05f64ca54ac4401c01126a6b92afe839a0aa0a52bc5aeb5cc958e5f20` |
| Node / PGlite | Node 22.23.1, npm 10.9.8, PGlite 0.6.3, pglite-socket 0.3.3 |
| Docker | 29.10.1, disposable container with an ephemeral loopback-only host port |

The Go archive was verified against the official full SHA-256 before extraction. The run used a fresh extraction, not a pre-extracted tree; its `go/bin/go` hash matched the discovered binary.

## Isolation

The database used a fresh random user, database and 24-byte hexadecimal password. The password and DSN were temporary and were present in the container and test-process environments respectively; neither was written to the repository or this record. Docker published the server on `127.0.0.1::5432`; `lsof` showed only `127.0.0.1:<ephemeral-port>` listening. No public port was opened and no host trust was used.

The image's default loopback `host ... trust` rules were replaced with `scram-sha-256`, and `pg_hba_file_rules` showed `scram-sha-256` for every host rule. A connection with a wrong password failed with `password authentication failed`; the same connection with the correct password succeeded. The container-local Unix socket retained the image default trust and was not exposed to the host. No live database or persistent credentials were used.

## Results

| Check | Result |
|---|---|
| `go mod download` / `go mod verify` | Modules downloaded; **all modules verified** |
| `gofmt -l .` | No output |
| `go vet ./...` | Passed |
| Focused `go test -run '^TestMigrationRollbackAndReplay$' -count=1 -v` | **PASS** (0.12s) |
| Native `go test -count=10 -v -timeout=90s ./...` | **PASS**; TestPublication 10×, TestMigrationRollbackAndReplay 10×, TestNativeContention 10×, TestCrashRecovery 10× with 30 passing subtests; package 3.303s |
| Embedded PGlite `node smoke.mjs` (`-count=3`) | **PASS**; TestPublication 3×, TestMigrationRollbackAndReplay 3×, TestCrashRecovery 3× with 9 passing subtests; TestNativeContention skipped 3×; package 14.375s |

The native run used the Go `db.Migrator` advisory lock and `db.Transaction` rollback, and `TestNativeContention` exercised independent connections. The embedded run used the documented PGlite fallback, so its migration record and advisory-lock portions are not asserted there.

## Reproduce

Prerequisites:

- Go 1.27.5 on `PATH` with `GOTOOLCHAIN=local`. Verify the official archive against the full SHA-256 in [Environment](#environment) before extraction; do not let Go auto-download another toolchain.
- A disposable PostgreSQL 16.14 instance with a random password and no production data. Keep it on an isolated container network and require `scram-sha-256` for every host rule in `pg_hba.conf`. Publish it only on `127.0.0.1` or an equivalently private interface; do not expose a public listener.
- Export `LUMIO_POC_DSN` privately in the test shell. Do not commit it, put it in command arguments, or record it here.
- For the embedded suite, install the pinned npm packages in a temporary prefix and run the runner from this directory as described in [README.md](README.md#reproduce).

Run the native checks from the repository root in a fail-fast subshell:

```sh
(
  set -eu
  cd research/laravel-go
  : "${LUMIO_POC_DSN:?export a private disposable LUMIO_POC_DSN first}"
  unset LUMIO_PGLITE
  export GOTOOLCHAIN=local GOFLAGS=-mod=readonly
  go version
  test "$(go env GOVERSION)" = go1.27.5
  go mod download
  go mod verify
  unformatted=$(gofmt -l .)
  test -z "$unformatted"
  go vet ./...
  go test -run '^TestMigrationRollbackAndReplay$' -count=1 -v ./...
  go test -count=10 -v -timeout=90s ./...
)
```

The embedded runner sets `LUMIO_PGLITE=1`; do not reuse the native shell for it. Tear down the disposable database and temporary npm/Go directories after the run.

## Cleanup and boundary

The container, temporary Go tree, module/build caches and npm directory were removed. No global installs, host services, live database or credentials were left behind. Only [publication_test.go](publication_test.go) and this record changed; concurrent changes elsewhere in the worktree were left untouched.

This verifies the reduced synthetic schema and the isolated Core database state machine on PostgreSQL 16.14 in a container. It does not verify PostgreSQL 18.7, host-native `native.sh`, a real Laravel Workflow journal, media processing, object storage or production authorization.
