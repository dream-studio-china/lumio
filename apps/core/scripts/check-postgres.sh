#!/bin/sh
# Disposable PostgreSQL 18.7 migration check for apps/core.
#
# The runner creates its own random role, database and schema, keeps the
# database on a private "none" network, runs the test binary in the database's
# network namespace, and removes every container and temporary credential on
# exit. It never accepts or uses a caller-supplied DSN, publishes no host port,
# mounts no host path, and stages only the three allowlisted test/build files.
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd -P)

GO_IMAGE="golang@sha256:69a66737734b5ce5a8fd0d5f4a6f2cfa052d4c5771d9617947b0603680551deb"
POSTGRES_IMAGE="postgres@sha256:64c8b0d31e4ab6ea665e8426ea406a94bf52de3c05b3a4a8bf713704eefa9328"
GO_VERSION="go1.27.5"
POSTGRES_VERSION_NUM="180007"
TEST_TIMEOUT=120

cleanup_failed=0
work=
probe_cid=
db_cid=
build_cid=
test_cid=
db_volume=
volume_verified=0

fail() {
    printf 'check-postgres: %s\n' "$*" >&2
    exit 1
}

remove_container() {
    container_id=$1
    [ -n "$container_id" ] || return 0
    # The PostgreSQL image declares an anonymous data volume.
    if docker rm -f --volumes "$container_id" >/dev/null 2>&1; then
        return 0
    fi
    cleanup_failed=1
    return 1
}

# Returns 0 when the exact volume name is absent, 1 when it is still listed,
# and 2 when the inventory command itself failed. A failed probe is never
# treated as evidence of absence, and no unrelated volume is modified.
db_volume_absent() {
    volume_name=$1
    volume_inventory=$(docker volume ls -q 2>/dev/null) || return 2
    if printf '%s\n' "$volume_inventory" | grep -Fxq -- "$volume_name"; then
        return 1
    fi
    return 0
}

remove_state() {
    if [ -n "$probe_cid" ] && remove_container "$probe_cid"; then
        probe_cid=
    fi
    if [ -n "$test_cid" ] && remove_container "$test_cid"; then
        test_cid=
    fi
    if [ -n "$build_cid" ] && remove_container "$build_cid"; then
        build_cid=
    fi
    if [ -n "$db_cid" ] && remove_container "$db_cid"; then
        db_cid=
    fi
    if [ -n "$db_volume" ]; then
        volume_status=0
        db_volume_absent "$db_volume" || volume_status=$?
        case "$volume_status" in
            0)
                db_volume=
                volume_verified=1
                ;;
            1)
                printf 'check-postgres: runner-owned database volume remains\n' >&2
                cleanup_failed=1
                ;;
            *)
                printf 'check-postgres: Docker volume inventory is unavailable\n' >&2
                cleanup_failed=1
                ;;
        esac
    fi
    if [ -n "$work" ]; then
        chmod -R u+w "$work" 2>/dev/null || true
        if rm -rf "$work"; then
            work=
        else
            cleanup_failed=1
        fi
        if [ -n "$work" ] && [ -e "$work" ]; then
            cleanup_failed=1
        fi
    fi
}

on_exit() {
    rc=$?
    remove_state
    if [ "$cleanup_failed" -ne 0 ]; then
        printf 'check-postgres: cleanup failed; containers, volumes or temporary state may remain\n' >&2
        if [ "$rc" -eq 0 ]; then
            rc=1
        fi
    fi
    exit "$rc"
}
trap on_exit EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP

if [ -n "${LUMIO_DBCHECK_DSN:-}" ]; then
    fail "refusing a caller-supplied LUMIO_DBCHECK_DSN"
fi

command -v docker >/dev/null 2>&1 || fail "docker is required"
command -v openssl >/dev/null 2>&1 || fail "openssl is required"
docker info >/dev/null 2>&1 || fail "the Docker daemon is unavailable"

work=$(mktemp -d "${TMPDIR:-/tmp}/lumio-dbcheck.XXXXXXXX") || fail "could not create temporary directory"
chmod 700 "$work" || fail "could not restrict temporary directory"

ensure_image() {
    ref=$1
    if ! docker image inspect "$ref" >/dev/null 2>&1; then
        printf 'check-postgres: pulling pinned image %s\n' "$ref" >&2
        docker pull "$ref" >/dev/null 2>&1 || fail "pinned image pull failed"
    fi
    digest=${ref#*@}
    repositories=$(docker image inspect --format '{{json .RepoDigests}}' "$ref" 2>/dev/null) || fail "image inspection failed"
    case "$repositories" in
        *"$digest"*) ;;
        *) fail "local image does not carry the pinned digest" ;;
    esac
    docker image inspect --format '{{.Id}}' "$ref" 2>/dev/null || fail "image inspection failed"
}

go_id=$(ensure_image "$GO_IMAGE")
postgres_id=$(ensure_image "$POSTGRES_IMAGE")

probe_cid=$(docker create --network none --entrypoint /usr/local/go/bin/go "$GO_IMAGE" version 2>/dev/null) || fail "Go toolchain probe create failed"
[ -n "$probe_cid" ] || fail "Go toolchain probe container was not created"
docker start "$probe_cid" >/dev/null 2>&1 || fail "Go toolchain probe start failed"
probe_status=$(docker wait "$probe_cid") || fail "Go toolchain probe wait failed"
go_version=$(docker logs "$probe_cid" 2>/dev/null) || fail "Go toolchain probe log failed"
[ "$probe_status" = "0" ] || fail "Go toolchain probe exited $probe_status"
case "$go_version" in
    "go version $GO_VERSION "*) ;;
    *) fail "unexpected Go toolchain" ;;
esac
remove_container "$probe_cid" || fail "Go toolchain probe cleanup failed"
probe_cid=

suffix=$(openssl rand -hex 8) || fail "random role suffix failed"
admin_role="lumio_admin_$suffix"
owner_role="lumio_owner_$suffix"
app_role="lumio_app_$suffix"
database="lumio_$suffix"
admin_password=$(openssl rand -hex 24) || fail "admin password generation failed"
app_password=$(openssl rand -hex 24) || fail "app password generation failed"

umask 077
{
    printf 'POSTGRES_USER=%s\n' "$admin_role"
    printf 'POSTGRES_PASSWORD=%s\n' "$admin_password"
    printf 'POSTGRES_DB=postgres\n'
    printf 'POSTGRES_INITDB_ARGS=--auth-host=scram-sha-256 --auth-local=scram-sha-256\n'
} >"$work/pg.env"

db_cid=$(docker create --network none --shm-size=256m \
    --env-file "$work/pg.env" "$POSTGRES_IMAGE" 2>/dev/null) || fail "database container create failed"
[ -n "$db_cid" ] || fail "database container was not created"
db_mount=$(docker inspect --format \
    '{{range .Mounts}}{{if eq .Destination "/var/lib/postgresql"}}{{.Type}}|{{.Name}}{{end}}{{end}}' \
    "$db_cid" 2>/dev/null) || fail "database volume inspection failed"
case "$db_mount" in
    'volume|'?*) db_volume=${db_mount#'volume|'} ;;
    *) fail "database container has no anonymous data volume" ;;
esac
case "$db_volume" in
    *[!A-Za-z0-9_.-]*) fail "unexpected database data volume name" ;;
esac
docker start "$db_cid" >/dev/null 2>&1 || fail "database container start failed"

ready=0
attempt=0
while [ "$attempt" -lt 60 ]; do
    if docker exec "$db_cid" pg_isready -h 127.0.0.1 -p 5432 \
        -U "$admin_role" -d postgres >/dev/null 2>&1; then
        ready=1
        break
    fi
    attempt=$((attempt + 1))
    sleep 1
done
[ "$ready" -eq 1 ] || fail "PostgreSQL did not become ready"

export PGPASSWORD="$admin_password"

admin_psql() {
    docker exec -e PGPASSWORD "$db_cid" psql -w -h 127.0.0.1 \
        -U "$admin_role" -d postgres -v ON_ERROR_STOP=1 -At "$@" \
        2>"$work/admin.err"
}

admin_psql_database() {
    docker exec -e PGPASSWORD "$db_cid" psql -w -h 127.0.0.1 \
        -U "$admin_role" -d "$database" -v ON_ERROR_STOP=1 -At "$@" \
        2>"$work/admin.err"
}

trust_rules=$(admin_psql -c "select count(*) from pg_hba_file_rules where auth_method='trust';") || fail "pg_hba check failed"
[ "$trust_rules" = "0" ] || fail "pg_hba contains a trust rule"

server_version=$(admin_psql -c "show server_version_num") || fail "server version check failed"
[ "$server_version" = "$POSTGRES_VERSION_NUM" ] || fail "unexpected server_version_num: $server_version"

export LUMIO_DBCHECK_APP_PASSWORD="$app_password"
{
    printf '\\getenv app_password LUMIO_DBCHECK_APP_PASSWORD\n'
    printf 'create role %s nologin;\n' "$owner_role"
    printf 'create role %s login password :'"'"'app_password'"'"' nosuperuser nocreatedb nocreaterole noinherit;\n' "$app_role"
    printf 'create database %s owner %s;\n' "$database" "$owner_role"
    printf 'revoke all on database %s from public;\n' "$database"
    printf 'grant connect, create on database %s to %s;\n' "$database" "$app_role"
    printf 'revoke all on database postgres from public;\n'
    printf 'revoke all on database template1 from public;\n'
} >"$work/setup.sql"

docker exec -i -e PGPASSWORD -e LUMIO_DBCHECK_APP_PASSWORD "$db_cid" \
    psql -q -w -h 127.0.0.1 -U "$admin_role" -d postgres \
    -v ON_ERROR_STOP=1 <"$work/setup.sql" >/dev/null 2>"$work/setup.err" \
    || fail "database role setup failed"
unset LUMIO_DBCHECK_APP_PASSWORD

{
    printf 'revoke all on schema public from public;\n'
    printf 'alter schema public owner to %s;\n' "$owner_role"
} >"$work/schema.sql"
docker exec -i -e PGPASSWORD "$db_cid" \
    psql -q -w -h 127.0.0.1 -U "$admin_role" -d "$database" \
    -v ON_ERROR_STOP=1 <"$work/schema.sql" >/dev/null 2>"$work/schema.err" \
    || fail "database schema setup failed"

role_attributes=$(admin_psql -c \
    "select rolsuper || '|' || rolcreaterole || '|' || rolcreatedb from pg_roles where rolname='$app_role';") \
    || fail "role attribute check failed"
[ "$role_attributes" = "false|false|false" ] || fail "disposable role has elevated attributes: $role_attributes"

privileges=$(admin_psql_database -c \
    "select has_database_privilege('$app_role', '$database', 'CREATE') || '|' || has_database_privilege('$app_role', '$database', 'CONNECT') || '|' || has_database_privilege('$app_role', 'postgres', 'CONNECT') || '|' || has_schema_privilege('$app_role', 'public', 'CREATE');") \
    || fail "privilege check failed"
[ "$privileges" = "true|true|false|false" ] || fail "disposable role privileges are not restricted: $privileges"

identity=$(PGPASSWORD="$app_password" docker exec -e PGPASSWORD "$db_cid" \
    psql -q -w -h 127.0.0.1 -U "$app_role" -d "$database" -Atc \
    "select current_user || '|' || current_database() || '|' || current_setting('server_version_num');" \
    2>"$work/identity.err") || fail "authenticated target check failed"
[ "$identity" = "$app_role|$database|$POSTGRES_VERSION_NUM" ] || fail "authenticated target identity mismatch"

{
    printf 'LUMIO_DBCHECK=1\n'
    printf 'LUMIO_DBCHECK_DSN=postgres://%s:%s@127.0.0.1:5432/%s?sslmode=disable\n' \
        "$app_role" "$app_password" "$database"
    printf 'LUMIO_DBCHECK_ROLE=%s\n' "$app_role"
    printf 'LUMIO_DBCHECK_DATABASE=%s\n' "$database"
    printf 'TMPDIR=/tmp\n'
} >"$work/test.env"
unset app_password

for source_path in \
    "$ROOT/go.mod" \
    "$ROOT/go.sum" \
    "$ROOT/internal" \
    "$ROOT/internal/dbcheck" \
    "$ROOT/internal/dbcheck/migrations_test.go"; do
    if [ -L "$source_path" ]; then
        fail "refusing symlink: $source_path"
    fi
done
[ -f "$ROOT/go.mod" ] || fail "go.mod is missing"
[ -f "$ROOT/go.sum" ] || fail "go.sum is missing"
[ -d "$ROOT/internal/dbcheck" ] || fail "internal/dbcheck is missing"
[ -f "$ROOT/internal/dbcheck/migrations_test.go" ] || fail "migrations_test.go is missing"

mkdir -p "$work/src/internal/dbcheck" || fail "source staging failed"
cp "$ROOT/go.mod" "$work/src/go.mod" || fail "go.mod staging failed"
cp "$ROOT/go.sum" "$work/src/go.sum" || fail "go.sum staging failed"
cp "$ROOT/internal/dbcheck/migrations_test.go" "$work/src/internal/dbcheck/migrations_test.go" \
    || fail "test source staging failed"

build_cid=$(docker create --network bridge -w /src \
    -e GOTOOLCHAIN=local \
    -e GOWORK=off \
    -e GOFLAGS=-mod=readonly \
    -e CGO_ENABLED=0 \
    --entrypoint /bin/sh "$GO_IMAGE" -c '
        set -eu
        go version
        go mod download
        go mod verify
        test -z "$(gofmt -l internal/dbcheck)"
        go vet ./internal/dbcheck
        go test -mod=readonly -v ./internal/dbcheck >/tmp/dbcheck-skip.log 2>&1
        grep -Fq -- "--- SKIP: TestDSNValidation" /tmp/dbcheck-skip.log
        grep -Fq -- "--- SKIP: TestDisposableMigrations" /tmp/dbcheck-skip.log
        grep -Fq -- "--- SKIP: TestTargetAndRole" /tmp/dbcheck-skip.log
        printf "dbcheck: opt-in absent; expected skips observed\n"
        mkdir -p /test
        go test -mod=readonly -c -trimpath -o /test/dbcheck.test ./internal/dbcheck
    ' 2>/dev/null) || fail "test build container create failed"
[ -n "$build_cid" ] || fail "test build container was not created"
docker cp "$work/src/." "$build_cid:/src" >/dev/null 2>&1 || fail "source copy failed"
docker start "$build_cid" >/dev/null 2>&1 || fail "test build start failed"
build_status=$(docker wait "$build_cid") || fail "test build wait failed"
[ "$build_status" = "0" ] || fail "test binary build failed"
docker cp "$build_cid:/test/dbcheck.test" "$work/dbcheck.test" >/dev/null 2>&1 \
    || fail "test binary copy failed"
chmod 0555 "$work/dbcheck.test" || fail "test binary permissions failed"

test_cid=$(docker create \
    --network "container:$db_cid" \
    --env-file "$work/test.env" \
    --entrypoint /dbcheck.test \
    --tmpfs /tmp:rw,noexec,nosuid,size=16m \
    --cap-drop ALL \
    --security-opt no-new-privileges \
    --user 65534:65534 \
    "$GO_IMAGE" -test.v -test.count=1 -test.timeout="${TEST_TIMEOUT}s" 2>/dev/null) \
    || fail "test container create failed"
[ -n "$test_cid" ] || fail "test container was not created"

printf '%s\n' 'lumio-dbcheck-container-v1' >"$work/guard"
chmod 0444 "$work/guard"
docker cp "$work/dbcheck.test" "$test_cid:/dbcheck.test" >/dev/null 2>&1 \
    || fail "test binary container copy failed"

# Negative guard probe: without the container-only guard, TestMain must stop
# before opening a connection even though the opt-in and DSN are present.
docker start "$test_cid" >/dev/null 2>&1 || fail "guard probe start failed"
guard_status=$(docker wait "$test_cid") || fail "guard probe wait failed"
docker logs "$test_cid" >"$work/guard.log" 2>&1 || true
[ "$guard_status" = "2" ] || fail "guard probe exit $guard_status, want 2"
grep -Fq -- 'refusing to run: container guard is missing' "$work/guard.log" \
    || fail "guard refusal message missing"

docker cp "$work/guard" "$test_cid:/run/lumio-dbcheck.guard" >/dev/null 2>&1 \
    || fail "guard container copy failed"

network_mode=$(docker inspect --format '{{.HostConfig.NetworkMode}}' "$test_cid" 2>/dev/null) \
    || fail "test network inspection failed"
[ "$network_mode" = "container:$db_cid" ] || fail "test container does not share the database network namespace"
db_network=$(docker inspect --format '{{.HostConfig.NetworkMode}}' "$db_cid" 2>/dev/null) \
    || fail "database network inspection failed"
[ "$db_network" = "none" ] || fail "database container is not on the none network"
published=$(docker port "$db_cid" 2>/dev/null) || fail "database port inspection failed"
[ -z "$published" ] || fail "database container publishes a host port"
for container_id in "$db_cid" "$test_cid"; do
    binds=$(docker inspect --format '{{json .HostConfig.Binds}}' "$container_id" 2>/dev/null) \
        || fail "mount inspection failed"
    case "$binds" in
        null|'[]') ;;
        *) fail "container has a host bind mount" ;;
    esac
done

docker start "$test_cid" >/dev/null 2>&1 || fail "dbcheck test start failed"
test_status=$(docker wait "$test_cid") || fail "dbcheck test wait failed"
docker logs "$test_cid" >"$work/test.log" 2>&1 || true

residual_schemas=$(admin_psql_database -c \
    "select count(*) from pg_namespace where starts_with(nspname, 'dbcheck_');") \
    || fail "residual schema check failed"
residual_tables=$(admin_psql_database -c \
    "select count(*) from pg_class c join pg_namespace n on n.oid = c.relnamespace where c.relkind in ('r', 'p') and n.nspname not in ('pg_catalog', 'information_schema') and n.nspname not like 'pg_toast%';") \
    || fail "residual table check failed"

[ "$test_status" = "0" ] || fail "dbcheck test process exited $test_status"
grep -Fq -- '--- PASS: TestDSNValidation ' "$work/test.log" \
    || fail "missing PASS for TestDSNValidation"
grep -Fq -- '--- PASS: TestDisposableMigrations ' "$work/test.log" \
    || fail "missing PASS for TestDisposableMigrations"
grep -Fq -- '--- PASS: TestDisposableMigrations/apply_replay_rollback_and_recovery ' "$work/test.log" \
    || fail "missing PASS for the apply/replay/rollback subtest"
grep -Fq -- '--- PASS: TestDisposableMigrations/concurrent_migrate_applies_once ' "$work/test.log" \
    || fail "missing PASS for the concurrent migration subtest"
grep -Fq -- '--- PASS: TestTargetAndRole ' "$work/test.log" \
    || fail "missing PASS for TestTargetAndRole"
grep -Fxq -- 'PASS' "$work/test.log" || fail "missing final PASS"
if grep -Eq -- '^[[:space:]]*--- SKIP:' "$work/test.log"; then
    fail "dbcheck reported a skipped test"
fi
[ "$residual_schemas" = "0" ] || fail "dbcheck schemas survived cleanup"
[ "$residual_tables" = "0" ] || fail "user tables survived cleanup"

unset PGPASSWORD
remove_state
if [ "$cleanup_failed" -ne 0 ]; then
    fail "cleanup failed; containers, volumes or temporary state may remain"
fi
[ "$volume_verified" -eq 1 ] || fail "database volume removal was not verified"
trap - 0

printf 'check-postgres: guard refusal exit 2\n'
printf 'check-postgres: residual schemas=%s user-tables=%s\n' "$residual_schemas" "$residual_tables"
printf 'check-postgres: runner-owned database volume removed\n'
printf 'check-postgres: PASS TestDSNValidation\n'
printf 'check-postgres: PASS TestDisposableMigrations\n'
printf 'check-postgres: PASS TestDisposableMigrations/apply_replay_rollback_and_recovery\n'
printf 'check-postgres: PASS TestDisposableMigrations/concurrent_migrate_applies_once\n'
printf 'check-postgres: PASS TestTargetAndRole\n'
printf 'check-postgres: ok; postgres=%s go=%s go-image=%s postgres-image=%s\n' \
    "$POSTGRES_VERSION_NUM" "$GO_VERSION" "$go_id" "$postgres_id"
printf 'check-postgres: migrations applied, replayed, rolled back and recovered; contention serialized; no residual schemas or user tables\n'
