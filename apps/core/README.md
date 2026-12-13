# Lumio Core

[TASK-28](../../docs/specifications/IMPLEMENTATION.md#step-3-ingress-contract), step 3: a local health check only. Builds and tests need no credentials. The executable exposes no business routes, static assets, migrations or framework CLI.

The scaffold follows [Laravel Go starter revision c1de98e](https://github.com/laravel/go/tree/c1de98e0c183109697b4be41db58730b1b06f450), archive SHA-256 `c73c3c70b243b4bd91997bdd4f6843f945fda2121398f9551c57a55c791e3f74`. It retains the Go bootstrap but omits sample registrations and frontend resources. [Web and Admin](../../docs/13-development/ENGINEERING.md#frontend-builds) are separate applications. See the [upstream notice](LICENSE) and [Lumio license](../../LICENSE).

## Startup checks

The binary rejects command-line arguments before reading configuration. With no arguments it checks the process environment only, not `.env` files.

| Setting | Accepted value |
|---|---|
| `APP_KEY` | Required `base64:` followed by canonical padded standard Base64 for 32 bytes, not all zero. The returned configuration contains no key. |
| `APP_DEBUG` | Unset or exactly `false`. |
| `SERVER_HOST` | Literal IPv4 or IPv6 loopback address without a zone. Default `127.0.0.1`. |
| `SERVER_PORT` | Decimal 1–65535 without signs or leading zeros. Default `8080`. |

Invalid arguments or settings produce `startup.invalid_arguments` or `startup.invalid_config` on stderr and exit 1. A failed startup diagnostic exits 2 without fallback. Use disposable test values only.

## Local health check

After building, run `bin/lumio` without arguments in an isolated environment with a temporary `APP_KEY`. Do not use real credentials. With the default address, send `GET /up` to `http://127.0.0.1:8080`. This checks the local framework, not database or dependency readiness.

The outer handler accepts only the literal request target. It sends a new request to the internal framework health check and discards the framework page and headers. Success returns an empty 204. Other methods or targets reaching the guard, including `HEAD /up`, `OPTIONS *`, `/%75p` and `/up?`, return an empty 404. The kernel's own GET/HEAD behavior must never be served directly.

## Diagnostic contract

`internal/safelog` constructs JSON lines from `time`, `level`, `event`, `status` and `request_id`. Startup records use status `0` because no HTTP response exists. Each ID is generated locally; it is not a credential or a value copied from a request. The API accepts no message text or arbitrary attributes.

The request boundary returns a generic 500 for operation errors or panics. The response header `X-Request-Id` matches the record and, for a 500, the body's `correlation_id`. If ID generation fails, the operation does not run and there is no substitute ID.

A failed, partial or panicking write permanently disables that logger. Check `Logger.Err()` for loss. Subsequent requests fail before work begins. The logger never retries or appends to the damaged stream. If a writer accepts a complete line but reports an error, the completed operation keeps its recorded 204. This does not guarantee durable delivery. An incomplete write can instead produce a 500 after successful work. Neither case implies rollback or safe retries for mutations.

## Build and check

Run from `apps/core` with Go 1.27.5. Core needs no Node installation or frontend artifacts. Initial dependency downloads require network access unless cached.

```sh
(
  set -eu
  export GOTOOLCHAIN=local GOWORK=off
  go mod download
  go mod verify
  go vet -mod=readonly ./...
  go test -mod=readonly ./...
  go test -mod=readonly -race -count=1 ./...
  go build -mod=readonly -trimpath -buildvcs=false -o bin/lumio .
)
```

## Isolation checks

Run `go test -mod=readonly -race -count=10 -run '^TestAuthorizationKernelFailsClosed$' ./bootstrap` to repeat the [test-only authorization checks](bootstrap/authorization_test.go). The separate kernel uses real bearer middleware but synthetic membership and submission state. Protected entries, cache operations, key accesses and writes are modeled locally. These checks do not use real accounts, issue credentials or validate cross-node revocation. The normal listener must reject `/_test/authorization`.

### Disposable PostgreSQL check

Ordinary Go tests skip the three database checks. From `apps/core`, run `sh scripts/check-postgres.sh` with Docker and OpenSSL on a trusted local machine. Do not supply a DSN. The [runner](scripts/check-postgres.sh) uses pinned Go 1.27.5 and PostgreSQL 18.7 images. Image and module downloads may need network access. The database has no host port; the test process shares its isolated network namespace. Temporary credentials are visible to the local Docker administrator.

Require explicit passes for DSN validation, target privileges, replay, rollback, recovery and contention. The [fixture](internal/dbcheck/migrations_test.go) checks the changed state before failure and verifies the baseline through a new connection. Expect zero residual test schemas and user tables. Treat cleanup errors as failures; never prune unrelated Docker volumes. These tests exercise synthetic migrations only.

## Shutdown and cleanup

Stop the local process with Ctrl+C or SIGTERM and discard its temporary key. A clean shutdown exits 0. If an active handler blocks on stderr, shutdown allows five seconds for draining. An incomplete shutdown forces connection closure and exits 2 without retrying the logger or waiting for framework cleanup. Always drain stderr; synchronous writes can still stall requests while running.

To reset the build, remove `bin/lumio` under this directory. No migration is needed.
