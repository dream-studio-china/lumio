# Phase 1 · PostgreSQL 18.7 database and scope validation

2026-12-12 · [TASK-28](../../docs/specifications/IMPLEMENTATION.md#task-28--core-foundation) prerequisite · Isolated research only.

**Status: passed on a disposable containerized PostgreSQL 18.7; host-native [native.sh](native.sh) remains blocked and unverified.** The existing, unmodified probe suite completed two full `-count=10` invocations with 140 top-level passes, 540 subtest passes, no failures and no skips. This includes migration rollback and replay, native connection contention, crash recovery and the synthetic scope recorder. It is not production approval and does not close TEST-10, TEST-44, TEST-45 or TEST-55.

## Scope

This run exercises the existing root package in [this directory](.) against PostgreSQL 18.7 in a temporary Linux container. It does not start a Laravel Go application, create `apps/core`, use a live database, expose a business route or validate a real migration set. The Go test files and [go.mod](go.mod) were not edited.

## Environment

| Component | Observed value |
|---|---|
| Host | macOS 26.3.1 (25D771280a), arm64 |
| Docker | Docker Desktop 29.10.1; client and server 29.10.1; aarch64; cgroup v2 |
| PostgreSQL image | `postgres:18.7`; resolved index digest `sha256:64c8b0d31e4ab6ea665e8426ea406a94bf52de3c05b3a4a8bf713704eefa9328`; linux/arm64 manifest `sha256:a86f3436d25922261becd750696f3d8212ee14164b87793f408c85011cad3b5a`; local image ID `sha256:69e7693b7e20729cd21cdb936b66c8128533cfc143759aa5a8e450d575981d1c` |
| PostgreSQL server | `18.7 (Debian 18.7-1.pgdg13+5)`; `server_version_num` 180007; `PostgreSQL 18.7 ... aarch64-unknown-linux-gnu, compiled by gcc (Debian 14.2.0-19) 14.2.0, 64-bit` |
| Go | Official `go1.27.5.darwin-arm64.tar.gz` from `https://go.dev/dl/go1.27.5.darwin-arm64.tar.gz`; official JSON SHA-256 `fc3e42ad253316ca380b8c79650e5949a2070035240bcba14020400eef19d2b0`; downloaded archive matched exactly |
| Go binary | `go version go1.27.5 darwin/arm64`; `GOVERSION=go1.27.5`; `GOTOOLCHAIN=local`; `go/bin/go` SHA-256 `36596af896fb5cf4601a7a061e2df0df2a9367179692a0bf11a230908ffbf972` |
| Module | `lumio.local/probe`; `go.laravel.com v0.3.0`; `github.com/jackc/pgx/v5 v5.12.0`; `go 1.27.5` in [go.mod](go.mod) |
| Embedded runner | Not used; no Node, PGlite or Redis was started |

The Go archive was downloaded fresh into a temporary directory and checked against the checksum published by `go.dev` before extraction. The `go` command was not installed globally; no host Go existed on `PATH`.

## Isolation

The database was a fresh container with no volume and `--rm`, a random role, a random database and a 24-byte hexadecimal password generated with `openssl rand -hex 24`. The password was written to a mode-600 temporary env file; the DSN, which contains the password, was exported only to the test process environment. The two full-suite runs reported below used the earlier script and did not pass the generated password in `docker exec` arguments. A follow-up validation attempt used an explicit `PGPASSWORD=<value>` for two new positive TCP checks; the published reproduction replaces that with an exported `PGPASSWORD` and `-e PGPASSWORD` without a value. Neither the password nor the DSN was written to the repository or this record.

Docker published the server only on host loopback: `-p 127.0.0.1::5432`. `docker inspect` reported `{"5432/tcp":[{"HostIp":"127.0.0.1","HostPort":"<ephemeral>"}]}`, and `lsof` showed a single listener on `127.0.0.1:<ephemeral>`. No public port was opened. The container was the only container on the bridge during the run.

The final `pg_hba_file_rules` showed no host trust rule:

| Type | Address | Auth method |
|---|---|---|
| local | Unix socket | `trust` |
| host | `127.0.0.1/32` | `scram-sha-256` |
| host | `::1/128` | `scram-sha-256` |
| host | all | `scram-sha-256` |
| host replication | loopback | `scram-sha-256` |

A TCP connection from inside the container with a deliberately wrong password failed with `password authentication failed`; the same connection with the generated password succeeded. The container-local Unix socket retained the image default `trust`, was not published to the host, and was not used by the tests.

Readiness and authentication probes ran inside the container with `docker exec` against the container's TCP listener at `127.0.0.1:5432`; the Go suite ran on the host and connected through Docker's published host-loopback port. The temporary `initdb` server is reachable only through the container Unix socket, so the readiness loop explicitly targets TCP.

### Rejected first setup

The first container set only `POSTGRES_HOST_AUTH_METHOD=scram-sha-256`. The official image still initialized specific loopback host rules as `trust`; the later `host all all all scram-sha-256` rule did not override them. A wrong-password TCP connection succeeded, so that container was destroyed before any test ran. The run used a second container with `POSTGRES_INITDB_ARGS=--auth-host=scram-sha-256 --auth-local=trust`, which produced the all-SCRAM host rules above.

The PostgreSQL process listens on `0.0.0.0` and `::` inside its private container bridge. Host access was still restricted to Docker's `127.0.0.1` publish. The DSN used `sslmode=disable` over loopback; no TLS was configured. These are experiment boundaries, not a production network design.

## Results

The root package is `lumio.local/probe`. The suite was run as `.`, not `./...`, because untracked files described under [Worktree limitation](#worktree-limitation) appeared during the run. The pinned probe files themselves were unchanged.

| Check | Result |
|---|---|
| `go mod download` | Completed |
| `go mod verify` | **All modules verified** |
| `gofmt -l` on tracked Go files | No output |
| `go vet .` | Passed |
| `go test -list '^Test' .` | Seven tests listed |
| Focused `TestMigrationRollbackAndReplay`, `-count=1 -v` | **PASS** (0.11s); partial DDL rolled back, same migration replayed once and recorded once |
| Focused `TestPublication` and `TestNativeContention`, `-count=3 -v` | **PASS**; three passes each (0.775s package) |
| Focused scope tests, `-count=3 -v` | **PASS**; three passes each (1.282s package) |
| Full `go test -count=10 -v -timeout=90s .` | **PASS**; 70 top-level passes, 270 subtest passes, 0 failures, 0 skips; package 3.407s |
| Second full `-count=10` invocation | **PASS**; 70 top-level passes, 270 subtest passes, 0 failures, 0 skips; package 3.983s |

Aggregate over the two full invocations: 140 top-level passes and 540 subtest passes. No `TestNativeContention` skip occurred.

### Observed behavior

| Area | Evidence |
|---|---|
| Migration rollback and replay | The injected `partialDDL` error occurred after `migration_marker` and `video.published_at` were created. Both were absent afterwards, and no migration record existed. Replaying the same name applied once with one record; a third `Migrate` call applied zero. Passed in every invocation (20 times). |
| Native contention | Two independent database backends were used. A competing claim skipped the uncommitted row; two concurrent publishers produced one success and one denial; a fresh connection read version 2 and one outbox event. Passed in every invocation (20 times). |
| Publication recovery | Lease 1 expired, lease 2 reclaimed, the injected failure rolled back to version 1 with zero events, then retry and replay left version 2 with one event. Passed in every invocation (20 times). |
| Crash recovery | A child process wrote two synthetic objects and was killed before completion. The intact, missing and corrupt replacement cases each ran 20 times across the two full invocations; a late generation 1 completion was denied in every case. |
| Scope recorder | `TestScopeRecorder` passed 13 of 13 subtests, `TestScopePolicyDenialBranches` passed 11 of 11 and `TestScopeDiagnosticRedaction` passed 1 of 1 on every run. These are in-memory tests; they did not use the database. |

The tests dropped their random schemas. After the runs, the database had zero `probe_%` schemas and no remaining non-system tables.

## Worktree limitation

While the run was in progress, untracked `research/laravel-go/runtime-fixture/` and `research/laravel-go/runtime_probe.py` appeared in the worktree. They are not part of the pinned probe and were not modified. With them present, `go list ./...` failed under `-mod=readonly` with “updates to go.mod needed”, and `gofmt -l .` would include an unformatted file under the untracked fixture. The existing suite was therefore run as the root package `.`, and formatting was checked with `gofmt -l $(git ls-files '*.go')`. In a clean checkout containing only the pinned probe, `./...` should be equivalent.

## Reproduce

Run from the repository root on macOS arm64. The script runs in a subshell, so its trap and environment do not affect the calling shell. It uses temporary directories, does not set a container name, and removes the container by the ID returned from `docker run` on exit. It does not print the DSN. `POSTGRES_INITDB_ARGS` is intentionally passed through Docker's env file; do not source that file as a shell script because its value contains spaces.

The readiness loop uses `pg_isready -h 127.0.0.1` inside the container rather than the container-local Unix socket, so it does not accept the temporary `initdb` server. The run then requires an authenticated TCP connection with `server_version_num=180007` and the expected `current_user` and `current_database`. The wrong-password probe must fail with a real `password authentication failed` error; a successful login or any other failure aborts the run without printing the captured error text.

```sh
(
  set -eu
  repo=$PWD
  work=$(mktemp -d "${TMPDIR:-/tmp}/lumio-pg18.XXXXXXXX")
  cid=
  cleanup() {
    if [ -n "$cid" ]; then
      docker rm -f "$cid" >/dev/null 2>&1 || true
    fi
    chmod -R u+w "$work" 2>/dev/null || true
    rm -rf "$work"
  }
  trap cleanup EXIT
  chmod 700 "$work"

  curl -fL --retry 3 -o "$work/go.tar.gz" \
    https://go.dev/dl/go1.27.5.darwin-arm64.tar.gz
  printf '%s  %s\n' \
    'fc3e42ad253316ca380b8c79650e5949a2070035240bcba14020400eef19d2b0' \
    "$work/go.tar.gz" | shasum -a 256 -c -
  tar -xzf "$work/go.tar.gz" -C "$work"
  export GOROOT="$work/go"
  export PATH="$GOROOT/bin:$PATH"
  export GOPATH="$work/gopath"
  export GOMODCACHE="$GOPATH/pkg/mod"
  export GOCACHE="$work/gocache"
  export GOTOOLCHAIN=local GOFLAGS=-mod=readonly
  go version
  test "$(go env GOVERSION)" = go1.27.5

  role="lumio_$(openssl rand -hex 4)"
  db="lumio_$(openssl rand -hex 4)"
  pass=$(openssl rand -hex 24)
  umask 077
  {
    printf 'POSTGRES_USER=%s\n' "$role"
    printf 'POSTGRES_DB=%s\n' "$db"
    printf 'POSTGRES_PASSWORD=%s\n' "$pass"
    printf 'POSTGRES_HOST_AUTH_METHOD=scram-sha-256\n'
    printf 'POSTGRES_INITDB_ARGS=--auth-host=scram-sha-256 --auth-local=trust\n'
  } > "$work/pg.env"

  docker pull postgres:18.7
  cid=$(docker run -d --rm --env-file "$work/pg.env" \
    --shm-size=256m -p 127.0.0.1::5432 postgres:18.7)
  test -n "$cid"

  ready=0
  for i in $(seq 1 60); do
    if docker exec "$cid" pg_isready -h 127.0.0.1 -p 5432 \
      -U "$role" -d "$db" >/dev/null 2>&1; then
      ready=1
      break
    fi
    sleep 1
  done
  test "$ready" = 1 || { echo "PostgreSQL TCP listener did not become ready" >&2; exit 1; }

  host_err="$work/host.err"
  if host_trust=$(docker exec "$cid" psql -U "$role" -d "$db" -Atc \
    "select count(*) from pg_hba_file_rules where type='host' and auth_method='trust';" \
    2>"$host_err"); then
    :
  else
    echo "pg_hba check failed" >&2
    exit 1
  fi
  test "$host_trust" = 0 || { echo "host trust rule present" >&2; exit 1; }

  export PGPASSWORD="$pass"
  version_err="$work/version.err"
  if version_num=$(docker exec -e PGPASSWORD "$cid" psql -w \
    -h 127.0.0.1 -p 5432 -U "$role" -d "$db" -Atc \
    "show server_version_num" 2>"$version_err"); then
    :
  else
    echo "authenticated TCP version check failed" >&2
    exit 1
  fi
  test "$version_num" = 180007 || { echo "unexpected server_version_num" >&2; exit 1; }

  identity_err="$work/identity.err"
  if identity=$(docker exec -e PGPASSWORD "$cid" psql -w \
    -h 127.0.0.1 -p 5432 -U "$role" -d "$db" -Atc \
    "select current_user || '|' || current_database();" 2>"$identity_err"); then
    :
  else
    echo "authenticated TCP identity check failed" >&2
    exit 1
  fi
  test "$identity" = "$role|$db" || { echo "authenticated TCP identity mismatch" >&2; exit 1; }

  wrong_err="$work/wrong.err"
  if PGPASSWORD=wrong-password docker exec -e PGPASSWORD "$cid" psql -w \
    -h 127.0.0.1 -p 5432 -U "$role" -d "$db" -Atc 'select 1' \
    >/dev/null 2>"$wrong_err"; then
    echo "wrong password was accepted" >&2
    exit 1
  fi
  if grep -q 'password authentication failed' "$wrong_err"; then
    :
  else
    echo "wrong-password probe failed for a reason other than authentication" >&2
    exit 1
  fi
  unset PGPASSWORD

  port=$(docker port "$cid" 5432/tcp | awk -F: 'NR==1{print $NF}')
  test -n "$port" || { echo "no published TCP port" >&2; exit 1; }
  export LUMIO_POC_DSN="postgres://$role:$pass@127.0.0.1:$port/$db?sslmode=disable"
  unset LUMIO_PGLITE PROBE_MODE PROBE_SCHEMA

  cd "$repo/research/laravel-go"
  go mod download
  go mod verify
  test -z "$(gofmt -l $(git ls-files '*.go'))" || { echo "gofmt differences" >&2; exit 1; }
  go vet .
  go test -count=10 -v -timeout=90s .
  go test -count=10 -v -timeout=90s .
)
```

The trap removes the container and temporary tree; remove the pulled `postgres:18.7` image separately if it was not already present.

Both full `-count=10` iterations run inside the same subshell. A failure of the `pg_hba` check, the server-version check, the authenticated TCP identity check, or the wrong-password authentication check aborts the script without printing captured error text. Do not treat a trusted host rule as equivalent.

The two full-suite results above are from the earlier script, which used the container-local socket for the version and `pg_hba` checks and did not place the generated password in Docker argv. A follow-up validation attempt added the explicit positive TCP checks; that attempt used `docker exec -e PGPASSWORD=<value>`, placed the generated password in the Docker CLI process arguments, and did not complete the full suite. The published script instead exports `PGPASSWORD` inside the subshell and passes only `-e PGPASSWORD`; Docker copies the value from the client environment. That inherited form was checked against a disposable fixture for the positive TCP version and identity assertions. The full suite was not rerun after this change; the SQL assertions and the two reported full-suite results are unchanged.

## Cleanup and boundary

After the run, the temporary container, the pulled `postgres:18.7` image, the temporary Go tree, module/build caches and the env/DSN files were removed. No global Go installation, host PostgreSQL service, live database, volume or credential was left behind. No tracked file was edited except this record; concurrent untracked files were left untouched. No commit, push or deployment was made.

This verifies the reduced synthetic schema and the pure scope recorder on a containerized Debian aarch64 PostgreSQL 18.7. It does not verify macOS-native PostgreSQL, [native.sh](native.sh), a real Laravel Go application or migration set, production authorization, TLS, multi-node coordination, durable crash recovery or media processing. `native.sh` syntax checked, but the host had no `go`, `initdb`, `pg_ctl` or `postgres` on `PATH`; the earlier host 18.7 `initdb` shared-memory failure is not re-tested here.
