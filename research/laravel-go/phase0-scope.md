# Phase 0 · isolated scope recorder

2026-12-12 · [TASK-28](../../docs/specifications/IMPLEMENTATION.md#task-28--core-foundation) authorization slice for [REQ-04 / REQ-11](../../docs/00-project/PRD.md) · Isolated research only.

**Status: passed after security review fixes.** A test-only Go HTTP recorder exercises one fixed action and realm with synthetic authority data. It does not start a listener, register a business route, contact a database or authorize production work. It addresses only TASK-28's test-only realm-selection and default-denial clause; it does not claim TEST-10, TEST-44, TEST-45 or TEST-55.

## Change

[scope_test.go](scope_test.go) adds `TestScopeRecorder`, its synthetic fixture, `TestScopePolicyDenialBranches` and `TestScopeDiagnosticRedaction`. The fixture uses `httptest.NewRequest` and `httptest.NewRecorder`; it never calls `httptest.NewServer`. Requests reach one test handler directly. No path is mounted in the starter, Laravel Go router or any application.

- The handler fixes `submission.edit` in the `channel` realm and the `synthetic-scope-v1` policy version. Request headers and query fields such as `X-Action`, `X-Realm`, `X-Role` and `X-Principal-ID` are ignored.
- The server resolves an opaque bearer token to an in-memory principal and session, then loads the canonical target, active channel and current principal membership. The membership role is server-resolved; it is not read from the session or request.
- Empty principal/author and empty channel ID pairs cannot match. The target must have a non-empty ID, author and channel; the session must have a non-empty target, principal and channel. The channel must exist and be active, and the current membership must match the principal and channel.
- A pure `scopeAuthorize` function receives explicit facts including server time. Only its explicit allow result calls the protected operation; the fixture operation appends to an effect list.
- Failures return `application/problem+json` with a stable code, a fixed message and a correlation ID. The same ID is sent in `X-Correlation-ID` and appears in the request-scoped structured logs. Protected responses carry `Cache-Control: no-store`; the temporary-unavailable response also carries `Retry-After: 1`.
- Correlation IDs come from a test-only monotonic sequence. Every call stores only its own log slice by ID; assertions reject duplicate IDs and inspect only that slice. The repeated out-of-scope case checks two distinct IDs and two isolated slices.
- Synthetic secrets are placed in the request, the injected authority error and the panic value. Assertions search the response body, headers and logs for those values. Failure diagnostics never print raw captured bodies or log lines; the few captured header values shown are passed through the redaction helper. `TestScopeDiagnosticRedaction` checks that helper against every synthetic secret.
- Raw authority errors and panic values are never logged.

The only protected operation is an in-memory append. No domain record, database row, session, outbox or audit store is written.

## Results

| Scenario | Response | Completed protected effects | Internal outcome |
|---|---|---|---|
| Valid principal, role, membership and active channel | 204 | 1 | `allow` |
| Missing principal | 401 `unauthenticated` | 0 | `session_missing` |
| Forged role header/query | 403 `forbidden` | 0 | `role_missing` |
| Wrong realm, even with a valid role and target | 403 `forbidden` | 0 | `realm_mismatch` |
| Existing but out-of-session target; unknown target | 404 `not_found`, same code and message | 0 | `target_out_of_scope` |
| Empty principal and author pair | 403 `forbidden` | 0 | `not_author` |
| Empty channel ID pair | 404 `not_found` | 0 | `channel_mismatch` |
| Session expired at server time | 401 `unauthenticated` | 0 | `session_inactive` |
| Session revoked after one success | First 204, then 401 | 1, unchanged | `allow`, then `session_inactive` |
| Membership revoked after one success | First 204, then 403 | 1, unchanged | `allow`, then `membership_revoked` |
| Suspended channel | 404 `not_found` | 0 | `channel_inactive` |
| Unavailable authority | 503 `authority_unavailable`, `Retry-After: 1` | 0; the same request then succeeded after recovery | `authority_unavailable`, then `allow` |
| Panic in an authorized protected operation | 500 `internal_error` | 0 completed; the operation was entered and panicked | `internal_error` |

`TestScopeRecorder` passed 13 of 13 subtests on each of three consecutive runs. `TestScopePolicyDenialBranches` passed 11 of 11 pure policy cases on each run: fixed action/realm guards, suspended session, revoked target, channel mismatch, suspended channel, foreign author, missing membership, revoked membership, membership out of scope and non-editable target. `TestScopeDiagnosticRedaction` passed 1 of 1. Observed package time for the final three-run invocation was 1.261 s; the result is 25 of 25 checks per run, not the duration. Every fresh authorization denial and the unavailable-authority response left the effect count at zero; the two post-success revocation cases left the earlier single effect unchanged. The panic case was authorized first and then entered the synthetic operation, so it proves recovery and sanitization, not zero entry or rollback. The unavailable-authority case proves a safe retry only because the failed request did not reach the protected operation.

## Environment

| Component | Observed value |
|---|---|
| Host | macOS 26.3.1 (25D771280a), arm64 |
| Go | Verified temporary `go1.27.5.darwin-arm64`; `go/bin/go` SHA-256 `36596af896fb5cf4601a7a061e2df0df2a9367179692a0bf11a230908ffbf972`. The review run reused a pre-extracted copy of the same verified toolchain read-only. Official archive SHA-256 is `fc3e42ad253316ca380b8c79650e5949a2070035240bcba14020400eef19d2b0`. |
| Module | `lumio.local/probe`, `go.laravel.com v0.3.0` per [go.mod](go.mod) |
| New dependencies | None; the test uses the Go standard library |
| Database, broker, browser | None |

`go mod verify` reported all modules verified. `gofmt -l scope_test.go` and `go vet ./...` produced no output. No full-suite run was attempted: the database tests require a disposable DSN and belong to a separate slice.

## Reproduce

Run from the repository root on macOS arm64. The official archive checksum is verified before extraction. The script removes its temporary Go tree and caches on exit and installs nothing globally.

```sh
set -eu
repo=$PWD
work=$(mktemp -d)
trap 'chmod -R u+w "$work" 2>/dev/null; rm -rf "$work"' EXIT

curl -fL -o "$work/go.tar.gz" https://go.dev/dl/go1.27.5.darwin-arm64.tar.gz
printf '%s  %s\n' \
  'fc3e42ad253316ca380b8c79650e5949a2070035240bcba14020400eef19d2b0' \
  "$work/go.tar.gz" | shasum -a 256 -c -
tar -xzf "$work/go.tar.gz" -C "$work"

export GOROOT="$work/go"
export PATH="$GOROOT/bin:$PATH"
export GOPATH="$work/gopath" GOMODCACHE="$work/gopath/pkg/mod" GOCACHE="$work/gocache"
export GOTOOLCHAIN=local GOFLAGS=-mod=readonly

cd "$repo/research/laravel-go"
go mod download
go mod verify
gofmt -l scope_test.go
go vet ./...
go test -run '^(TestScopeRecorder|TestScopePolicyDenialBranches|TestScopeDiagnosticRedaction)$' -count=3 -v -timeout=60s .
```

Observed final line of the three-run invocation:

```text
ok  	lumio.local/probe	1.261s
```

To reuse the already verified toolchain instead of downloading, set `GOROOT` to its root and `PATH="$GOROOT/bin:$PATH"` after checking that `$GOROOT/bin/go` has the SHA-256 above. The test needs no DSN, credential, port or external service.

## Boundary against the starter and database evidence

| Evidence | What it covers | What this recorder does not cover |
|---|---|---|
| [TEST-55 starter probe](README.md#test-55--starter-and-vue-delivery) | Pinned Laravel Go starter boot, invalid key rejection, loopback health/version/Inertia/404 and Vue asset delivery with memory stores | No Laravel Go kernel, router, middleware, session, cookie, CSRF, rate-limit, request-ID or default error-report path runs here. The test imports only the Go standard library, not Laravel Go HTTP types. |
| [Phase 0 database validation](phase0-database.md) | PostgreSQL 16.14 migration rollback, replay and contention; native 18.7 blocked at shared memory | No database, SQL, migration, transaction, lock, durable audit or revocation propagation. The authority, session, target, channel and membership tables are maps in the test process. |
| This recorder | One synthetic action/realm gate, explicit deny paths, server-resolved membership and channel state, correlated sanitized replies and panic recovery | Not the 69-action matrix, a real resource loader, MFA, service identity, audience coverage, policy version storage, idempotency or multi-node revocation timing. |

The actual starter evidence is the pinned `laravel/go` revision `c1de98e0c183109697b4be41db58730b1b06f450` with memory stores; no `apps/core` application exists. The actual database evidence is PostgreSQL 16.14 in a disposable container; native PostgreSQL 18.7 still fails at `initdb` because shared memory is denied.

The synthetic target, membership and channel checks are a reduced model of [DES-20 through DES-23](../../docs/06-security/AUTHORIZATION.md#des-20-decision-contract). They do not establish that a real adapter loads current membership and channel state transactionally, or that the real Laravel Go Kernel sanitizes request-time errors and panic reports. The starter evidence covers startup rejection only; real framework error logging and any redaction adapter still need a separate runtime test. Recovering a panic here proves only that the recorder can return a correlated 500. It does not prove rollback after a partial domain write; the synthetic operation panics before appending its effect. Membership revocation is an immediate in-memory mutation and does not establish propagation delay or distributed consistency.

Correlation IDs are generated by a test-only process-local sequence. Each request's log slice is captured separately, duplicate IDs are rejected, and assertions inspect only the current slice. Production must use a trusted request identifier independent of request fields and a reviewed log pipeline. This test also does not exercise streaming or the optional `http.ResponseWriter` interfaces; the recorder wraps only `Header`, `WriteHeader` and `Write`.

## Cleanup and ownership

The shared pre-extracted Go 1.27.5 toolchain was used read-only. Temporary module and build caches were removed. No global Go installation, database container, listener, browser, npm package or credential was left behind. Only [scope_test.go](scope_test.go) and this record were edited. Other files and concurrent work were left untouched. No commit, push or deployment was made.
