#!/bin/sh
# Disposable PostgreSQL 18.7 for the TASK-29 registration race experiment.
#
# Starts the pinned image on a private "none" network with the data directory
# on tmpfs, lets the disposable admin create the fixed fixture role and the
# identity database, then runs the sibling races.py once. races.py receives
# only LUMIO_IDENTITY_CONTAINER (plus the host settings Docker needs) and is
# expected to use:
#
#   docker exec -i "$LUMIO_IDENTITY_CONTAINER" psql -X -qAt \
#     -v ON_ERROR_STOP=1 -U fixture -d identity -h /var/run/postgresql
#
# The runner accepts no arguments, DSN, host path or host credential. It
# publishes no port, creates no bind mount or volume, disables TCP, and keeps
# local trust limited to the container's private Unix socket. The exact image
# digest must already be present locally; this script never pulls an image.
set -eu

POSTGRES_IMAGE='postgres@sha256:64c8b0d31e4ab6ea665e8426ea406a94bf52de3c05b3a4a8bf713704eefa9328'
POSTGRES_VERSION_NUM='180007'
RESEARCH_LABEL='lumio.research=identity-registration'
RUN_LABEL_KEY='lumio.research.run'
STARTUP_ATTEMPTS=60
REQUIRED_PASS_MARKERS='PASS registration_contract
PASS unique_verified_subject
PASS binding_rechecks
PASS race_same_challenge
PASS race_two_challenges_same_subject
PASS race_deadline_after_lock
PASS race_deadline_identity_wait
PASS race_rollback_releases_contender
PASS injected_failure_retry
PASS command_contract
PASS race_command_duplicate
PASS race_command_conflict
PASS command_rollback_release
PASS command_injected_failure_retry
PASS command_authority_revocation
PASS command_natural_uniqueness
PASS session_resolution_and_end
PASS session_revoke_all_generation
PASS recovery_generation_invalidation
PASS race_recovery_challenges
PASS race_recovery_and_revoke_all
PASS recovery_deadline_after_lock
PASS relation and key checks
PASS cleanup: fixture schema absent'

cleanup_failed=0
work=
cid=
peer_pid=
peer_log=
run_id=
image_id=

fail() {
    printf 'identity-postgres: %s\n' "$*" >&2
    exit 1
}

valid_cid() {
    case "$1" in
        ''|*[!0-9a-f]*) return 1 ;;
    esac
    [ "${#1}" -eq 64 ]
}

remove_container() {
    container_id=$1
    docker rm -f --volumes "$container_id" >/dev/null 2>&1 || true
    if docker container inspect "$container_id" >/dev/null 2>&1; then
        printf 'identity-postgres: container remains after removal\n' >&2
        cleanup_failed=1
        return 1
    fi
    if docker info >/dev/null 2>&1; then
        return 0
    fi
    printf 'identity-postgres: cannot verify container removal; Docker daemon is unavailable\n' >&2
    cleanup_failed=1
    return 1
}

remove_run_containers() {
    [ -n "$run_id" ] || return 0
    if ! ids=$(docker ps -a --no-trunc -q \
        --filter "label=$RESEARCH_LABEL" \
        --filter "label=$RUN_LABEL_KEY=$run_id" 2>/dev/null); then
        printf 'identity-postgres: cannot list run containers\n' >&2
        cleanup_failed=1
        return 1
    fi
    for container_id in $ids; do
        if ! valid_cid "$container_id"; then
            printf 'identity-postgres: unexpected container identifier during cleanup\n' >&2
            cleanup_failed=1
            continue
        fi
        remove_container "$container_id" || :
    done
    if ! remaining=$(docker ps -a --no-trunc -q \
        --filter "label=$RESEARCH_LABEL" \
        --filter "label=$RUN_LABEL_KEY=$run_id" 2>/dev/null); then
        printf 'identity-postgres: cannot verify container removal\n' >&2
        cleanup_failed=1
        return 1
    fi
    if [ -n "$remaining" ]; then
        printf 'identity-postgres: a run container remains after cleanup\n' >&2
        cleanup_failed=1
        return 1
    fi
    return 0
}

remove_state() {
    if [ -n "$cid" ]; then
        if valid_cid "$cid"; then
            if remove_container "$cid"; then
                cid=
            else
                cleanup_failed=1
            fi
        else
            printf 'identity-postgres: unexpected container identifier at cleanup\n' >&2
            cleanup_failed=1
        fi
    fi
    if [ -n "$run_id" ]; then
        remove_run_containers || cleanup_failed=1
    fi
    if [ -n "$work" ]; then
        rm -f "$work/pg.env" 2>/dev/null || cleanup_failed=1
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

on_signal() {
    signal_status=$1
    if [ -n "$peer_pid" ]; then
        kill -TERM "$peer_pid" 2>/dev/null || true
        kill -KILL "$peer_pid" 2>/dev/null || true
        wait "$peer_pid" 2>/dev/null || true
        peer_pid=
    fi
    exit "$signal_status"
}

on_exit() {
    exit_status=$?
    remove_state
    if [ "$cleanup_failed" -ne 0 ]; then
        printf 'identity-postgres: cleanup failed; a container, volume or temporary file may remain\n' >&2
        if [ "$exit_status" -eq 0 ]; then
            exit_status=1
        fi
    fi
    exit "$exit_status"
}

admin_psql() {
    docker exec -i "$cid" psql -X -qAt -w -v ON_ERROR_STOP=1 \
        -U "$admin_role" -d postgres -h /var/run/postgresql "$@"
}

admin_identity_psql() {
    docker exec -i "$cid" psql -X -qAt -w -v ON_ERROR_STOP=1 \
        -U "$admin_role" -d identity -h /var/run/postgresql "$@"
}

fixture_psql() {
    docker exec -i "$cid" psql -X -qAt -v ON_ERROR_STOP=1 \
        -U fixture -d identity -h /var/run/postgresql "$@"
}

[ "$#" -eq 0 ] || fail 'this runner accepts no arguments'
if [ -n "${LUMIO_IDENTITY_DSN:-}${DATABASE_URL:-}${PGDSN:-}" ]; then
    fail 'refusing a caller-supplied DSN'
fi

command -v docker >/dev/null 2>&1 || fail 'docker is required'
command -v openssl >/dev/null 2>&1 || fail 'openssl is required'
command -v python3 >/dev/null 2>&1 || fail 'python3 is required'
[ -n "${HOME:-}" ] || fail 'HOME is required to retain Docker CLI access'
[ -n "${PATH:-}" ] || fail 'PATH is required to retain Docker CLI access'
[ -f "$0" ] || fail 'run this file directly, not sourced'
script_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P) \
    || fail 'could not resolve the script directory'
peer=$script_dir/races.py
[ ! -L "$peer" ] || fail 'refusing a symlinked sibling races.py'
[ -f "$peer" ] || fail 'sibling races.py is missing'
[ -r "$peer" ] || fail 'sibling races.py is not readable'
registration_sql=$script_dir/registration.sql
[ ! -L "$registration_sql" ] || fail 'refusing a symlinked sibling registration.sql'
[ -f "$registration_sql" ] || fail 'sibling registration.sql is missing'
[ -r "$registration_sql" ] || fail 'sibling registration.sql is not readable'

# DOCKER_HOST takes precedence over DOCKER_CONTEXT. Resolve the effective
# endpoint and pin it before any daemon connection. Contexts, config and TLS
# settings are then discarded; only a local absolute Unix socket is allowed.
if [ -n "${DOCKER_HOST:-}" ]; then
    pinned_docker_host=$DOCKER_HOST
else
    if [ -n "${DOCKER_CONTEXT:-}" ]; then
        docker_context=$DOCKER_CONTEXT
    else
        docker_context=$(unset DOCKER_HOST DOCKER_CONTEXT; docker context show 2>/dev/null) \
            || fail 'could not resolve the current Docker context'
    fi
    pinned_docker_host=$(unset DOCKER_HOST DOCKER_CONTEXT; \
        docker context inspect --format '{{.Endpoints.docker.Host}}' "$docker_context" 2>/dev/null) \
        || fail 'could not resolve the selected Docker context endpoint'
fi
case "$pinned_docker_host" in
    unix:///*) ;;
    *) fail 'refusing a non-local Docker endpoint' ;;
esac
docker_socket=${pinned_docker_host#unix://}
case "$docker_socket" in
    /?*) ;;
    *) fail 'refusing an invalid Docker Unix socket path' ;;
esac
case "$docker_socket" in
    *'//'*|*'/../'*|*'/./'*|*'/..'|*'/.'|*[[:space:]]*|*'%'*|*'?'*|*'#'*) \
        fail 'refusing an invalid Docker Unix socket path' ;;
esac
[ -S "$docker_socket" ] || fail 'the pinned Docker Unix socket is not available'
export DOCKER_HOST="$pinned_docker_host"
unset DOCKER_CONTEXT DOCKER_CONFIG DOCKER_CERT_PATH DOCKER_TLS_VERIFY

docker info >/dev/null 2>&1 || fail 'the Docker daemon is unavailable'

digest=${POSTGRES_IMAGE#*@}
docker image inspect "$POSTGRES_IMAGE" >/dev/null 2>&1 \
    || fail 'the pinned local PostgreSQL image is absent; pull it by digest before running'
image_id=$(docker image inspect --format '{{.Id}}' "$POSTGRES_IMAGE" 2>/dev/null) \
    || fail 'PostgreSQL image inspection failed'
repo_digests=$(docker image inspect --format '{{json .RepoDigests}}' "$POSTGRES_IMAGE" 2>/dev/null) \
    || fail 'PostgreSQL image digest inspection failed'
case "$repo_digests" in
    *"$digest"*) ;;
    *) fail 'the local PostgreSQL image does not carry the pinned digest' ;;
esac

trap on_exit 0
trap 'on_signal 130' INT
trap 'on_signal 143' TERM HUP

umask 077
work=$(mktemp -d "${TMPDIR:-/tmp}/lumio-identity-postgres.XXXXXXXX") \
    || fail 'could not create a temporary directory'
chmod 700 "$work" || fail 'could not restrict the temporary directory'

run_id=$(openssl rand -hex 8) || fail 'random run identifier generation failed'
admin_role="lumio_admin_$run_id"

{
    printf 'POSTGRES_USER=%s\n' "$admin_role"
    printf 'POSTGRES_PASSWORD='
    openssl rand -hex 24 || fail 'random admin password generation failed'
    printf 'POSTGRES_DB=postgres\n'
    printf 'POSTGRES_INITDB_ARGS=--auth-host=scram-sha-256 --auth-local=trust\n'
} >"$work/pg.env" || fail 'could not write the protected environment file'

{
    printf 'CREATE ROLE fixture LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;\n'
    printf 'CREATE DATABASE identity OWNER "%s";\n' "$admin_role"
} >"$work/setup.sql" || fail 'could not write the fixture setup SQL'

{
    printf 'REVOKE ALL ON DATABASE identity FROM PUBLIC;\n'
    printf 'GRANT CONNECT, CREATE ON DATABASE identity TO fixture;\n'
    printf 'GRANT USAGE ON SCHEMA public TO fixture;\n'
    printf 'REVOKE CREATE ON SCHEMA public FROM PUBLIC;\n'
} >"$work/grants.sql" || fail 'could not write the fixture grant SQL'

if ! cid=$(docker run -d --pull=never \
    --network none \
    --label "$RESEARCH_LABEL" \
    --label "$RUN_LABEL_KEY=$run_id" \
    --tmpfs '/var/lib/postgresql:rw,noexec,nosuid,nodev,size=256m' \
    --shm-size=256m \
    --env-file "$work/pg.env" \
    "$POSTGRES_IMAGE" postgres \
    -c 'listen_addresses=' \
    -c 'unix_socket_directories=/var/run/postgresql' \
    2>"$work/run.err"); then
    fail 'PostgreSQL container start failed'
fi
valid_cid "$cid" || fail 'unexpected PostgreSQL container identifier'
rm -f "$work/pg.env" || fail 'could not remove the temporary environment file'

label=$(docker inspect --format '{{index .Config.Labels "lumio.research"}}' "$cid" 2>/dev/null) \
    || fail 'container label inspection failed'
[ "$label" = identity-registration ] || fail 'container is missing the research label'
run_label=$(docker inspect --format '{{index .Config.Labels "lumio.research.run"}}' "$cid" 2>/dev/null) \
    || fail 'container run label inspection failed'
[ "$run_label" = "$run_id" ] || fail 'container run label mismatch'

[ "$(docker inspect --format '{{.HostConfig.NetworkMode}}' "$cid" 2>/dev/null)" = none ] \
    || fail 'container is not on the none network'
binds=$(docker inspect --format '{{json .HostConfig.Binds}}' "$cid" 2>/dev/null) \
    || fail 'container bind inspection failed'
case "$binds" in
    null|'[]') ;;
    *) fail 'container has a host bind mount' ;;
esac
port_bindings=$(docker inspect --format '{{json .HostConfig.PortBindings}}' "$cid" 2>/dev/null) \
    || fail 'container port inspection failed'
case "$port_bindings" in
    null|'{}') ;;
    *) fail 'container publishes a host port' ;;
esac
published=$(docker port "$cid" 2>/dev/null) || fail 'published port inspection failed'
[ -z "$published" ] || fail 'container publishes a host port'
mount_types=$(docker inspect --format '{{range .Mounts}}{{.Type}}|{{.Destination}};{{end}}' "$cid" 2>/dev/null) \
    || fail 'container mount inspection failed'
case "$mount_types" in
    *'volume|'*|*'bind|'*) fail 'container has a volume or host bind mount' ;;
esac
tmpfs=$(docker inspect --format '{{json .HostConfig.Tmpfs}}' "$cid" 2>/dev/null) \
    || fail 'container tmpfs inspection failed'
case "$tmpfs" in
    *'"/var/lib/postgresql"'*) ;;
    *) fail 'the database directory is not on tmpfs' ;;
esac
[ "$(docker inspect --format '{{.HostConfig.Privileged}}' "$cid" 2>/dev/null)" = false ] \
    || fail 'container is privileged'

attempt=0
ready=0
while [ "$attempt" -lt "$STARTUP_ATTEMPTS" ]; do
    running=$(docker inspect --format '{{.State.Running}}' "$cid" 2>/dev/null) \
        || fail 'container state inspection failed during startup'
    [ "$running" = true ] || fail 'PostgreSQL stopped during startup'
    # The entrypoint's transient init server is a child. PID 1 becomes
    # postgres only after the final server replaces the entrypoint.
    pid1=$(docker exec "$cid" cat /proc/1/comm 2>/dev/null || true)
    if [ "$pid1" = postgres ] && \
        docker exec "$cid" pg_isready -h /var/run/postgresql -p 5432 \
            -U "$admin_role" -d postgres >/dev/null 2>&1; then
        ready=1
        break
    fi
    attempt=$((attempt + 1))
    sleep 1
done
[ "$ready" -eq 1 ] || fail 'PostgreSQL did not become ready'

server_identity=$(admin_psql -c \
    "select current_user || '|' || current_database() || '|' || current_setting('server_version_num') || '|' || (current_setting('listen_addresses') = '');" \
    2>"$work/server.err") || fail 'final server query failed'
[ "$server_identity" = "$admin_role|postgres|$POSTGRES_VERSION_NUM|true" ] \
    || fail 'final server identity, version or TCP setting mismatch'

# Keep privileged setting inspection out of the restricted transaction driver.
data_on_tmpfs=$(admin_psql -c \
    "select starts_with(current_setting('data_directory'), '/var/lib/postgresql/');" \
    2>"$work/server.err") || fail 'data directory check failed'
[ "$data_on_tmpfs" = t ] || fail 'data directory outside the fixture tmpfs'

host_trust=$(admin_psql -c \
    "select count(*) from pg_hba_file_rules where type = 'host' and auth_method = 'trust';" \
    2>"$work/hba.err") || fail 'host trust check failed'
[ "$host_trust" = 0 ] || fail 'pg_hba contains a host trust rule'
host_weak=$(admin_psql -c \
    "select count(*) from pg_hba_file_rules where type = 'host' and auth_method <> 'scram-sha-256';" \
    2>"$work/hba.err") || fail 'host auth check failed'
[ "$host_weak" = 0 ] || fail 'pg_hba host authentication is not scram-sha-256'
local_other=$(admin_psql -c \
    "select count(*) from pg_hba_file_rules where type = 'local' and auth_method <> 'trust';" \
    2>"$work/hba.err") || fail 'local auth check failed'
[ "$local_other" = 0 ] || fail 'pg_hba local authentication is not trust-only'
local_trust=$(admin_psql -c \
    "select count(*) from pg_hba_file_rules where type = 'local' and auth_method = 'trust';" \
    2>"$work/hba.err") || fail 'local trust count failed'
case "$local_trust" in
    ''|*[!0-9]*) fail 'unexpected local trust rule count' ;;
esac
[ "$local_trust" -ge 1 ] || fail 'pg_hba has no local trust rule'
if docker exec "$cid" pg_isready -h 127.0.0.1 -p 5432 \
    -U "$admin_role" -d postgres -t 1 >/dev/null 2>&1; then
    fail 'PostgreSQL accepts TCP despite listen_addresses being empty'
fi

admin_psql <"$work/setup.sql" >/dev/null 2>"$work/setup.err" \
    || fail 'fixture role and database setup failed'
admin_identity_psql <"$work/grants.sql" >/dev/null 2>"$work/grants.err" \
    || fail 'fixture grant setup failed'

fixture_identity=$(fixture_psql -c \
    "select current_user || '|' || current_database() || '|' || current_setting('server_version_num');" \
    </dev/null 2>"$work/fixture.err") || fail 'fixture connection failed'
[ "$fixture_identity" = "fixture|identity|$POSTGRES_VERSION_NUM" ] \
    || fail 'fixture target identity or version mismatch'

role_attributes=$(admin_psql -c \
    "select rolcanlogin || '|' || rolsuper || '|' || rolcreatedb || '|' || rolcreaterole || '|' || rolreplication || '|' || rolbypassrls from pg_roles where rolname = 'fixture';" \
    2>"$work/role.err") || fail 'fixture role attribute check failed'
[ "$role_attributes" = 'true|false|false|false|false|false' ] \
    || fail "fixture role has unexpected attributes: $role_attributes"

privileges=$(admin_identity_psql -c \
    "select has_database_privilege('fixture', 'identity', 'CREATE') || '|' || has_database_privilege('fixture', 'identity', 'CONNECT') || '|' || has_schema_privilege('fixture', 'public', 'CREATE') || '|' || has_schema_privilege('fixture', 'public', 'USAGE');" \
    2>"$work/privilege.err") || fail 'fixture privilege check failed'
[ "$privileges" = 'true|true|false|true' ] \
    || fail "fixture privileges are not restricted: $privileges"

db_owner=$(admin_identity_psql -c \
    "select pg_get_userbyid(datdba) from pg_database where datname = 'identity';" \
    2>"$work/owner.err") || fail 'database owner check failed'
[ "$db_owner" = "$admin_role" ] || fail 'identity is not owned by the disposable admin'

user_schemas=$(admin_identity_psql -c \
    "select count(*) from pg_namespace where nspname not in ('public', 'pg_catalog', 'information_schema') and not starts_with(nspname, 'pg_toast') and not starts_with(nspname, 'pg_temp_');" \
    2>"$work/residual.err") || fail 'initial schema check failed'
user_tables=$(admin_identity_psql -c \
    "select count(*) from pg_class c join pg_namespace n on n.oid = c.relnamespace where c.relkind in ('r', 'p') and n.nspname not in ('pg_catalog', 'information_schema') and not starts_with(n.nspname, 'pg_toast') and not starts_with(n.nspname, 'pg_temp_');" \
    2>"$work/residual.err") || fail 'initial table check failed'
user_relations=$(admin_identity_psql -c \
    "select count(*) from pg_class c join pg_namespace n on n.oid = c.relnamespace where c.relkind in ('r', 'p', 'v', 'm', 'S', 'f') and n.nspname not in ('pg_catalog', 'information_schema') and not starts_with(n.nspname, 'pg_toast') and not starts_with(n.nspname, 'pg_temp_');" \
    2>"$work/residual.err") || fail 'initial relation check failed'
[ "$user_schemas" = 0 ] || fail 'fixture database has schemas before the test'
[ "$user_tables" = 0 ] || fail 'fixture database has tables before the test'
[ "$user_relations" = 0 ] || fail 'fixture database has relations before the test'

# Minimal environment for the peer. Docker access is the pinned local socket
# only; no context, config, TLS or SSH settings are inherited.
peer_log=$work/peer.log
: >"$peer_log" || fail 'could not create the protected peer log'
chmod 600 "$peer_log" || fail 'could not restrict the protected peer log'
set -- env -i "PATH=$PATH" "HOME=$HOME" "DOCKER_HOST=$DOCKER_HOST"
[ -z "${TMPDIR:-}" ] || set -- "$@" "TMPDIR=$TMPDIR"
set -- "$@" "LUMIO_IDENTITY_CONTAINER=$cid" python3 -B "$peer"
"$@" </dev/null >"$peer_log" 2>&1 &
peer_pid=$!
peer_status=0
wait "$peer_pid" || peer_status=$?
peer_pid=

[ "$peer_status" -eq 0 ] || fail "races.py exited $peer_status"

missing_markers=0
while IFS= read -r marker; do
    [ -n "$marker" ] || continue
    if ! grep -Fxq -- "$marker" "$peer_log"; then
        printf 'identity-postgres: missing or truncated PASS marker: %s\n' "$marker" >&2
        missing_markers=$((missing_markers + 1))
    fi
done <<EOF
$REQUIRED_PASS_MARKERS
EOF
[ "$missing_markers" -eq 0 ] || fail 'races.py did not report all required PASS markers'

user_schemas=$(admin_identity_psql -c \
    "select count(*) from pg_namespace where nspname not in ('public', 'pg_catalog', 'information_schema') and not starts_with(nspname, 'pg_toast') and not starts_with(nspname, 'pg_temp_');" \
    2>"$work/residual.err") || fail 'final schema check failed'
user_tables=$(admin_identity_psql -c \
    "select count(*) from pg_class c join pg_namespace n on n.oid = c.relnamespace where c.relkind in ('r', 'p') and n.nspname not in ('pg_catalog', 'information_schema') and not starts_with(n.nspname, 'pg_toast') and not starts_with(n.nspname, 'pg_temp_');" \
    2>"$work/residual.err") || fail 'final table check failed'
user_relations=$(admin_identity_psql -c \
    "select count(*) from pg_class c join pg_namespace n on n.oid = c.relnamespace where c.relkind in ('r', 'p', 'v', 'm', 'S', 'f') and n.nspname not in ('pg_catalog', 'information_schema') and not starts_with(n.nspname, 'pg_toast') and not starts_with(n.nspname, 'pg_temp_');" \
    2>"$work/residual.err") || fail 'final relation check failed'

[ "$user_schemas" = 0 ] || fail "races.py left user schemas: $user_schemas"
[ "$user_tables" = 0 ] || fail "races.py left user tables: $user_tables"
[ "$user_relations" = 0 ] || fail "races.py left user relations: $user_relations"

remove_state
if [ "$cleanup_failed" -ne 0 ]; then
    fail 'cleanup failed; a container, volume or temporary file may remain'
fi
[ -z "$work" ] || fail 'temporary directory removal was not verified'
trap - 0
trap - INT TERM HUP

printf 'identity-postgres: postgres=%s image=%s\n' "$POSTGRES_VERSION_NUM" "$image_id"
printf 'identity-postgres: network=none label=%s tmpfs=/var/lib/postgresql\n' "$RESEARCH_LABEL"
printf 'identity-postgres: hba host-trust=%s local-trust=%s local-non-trust=%s\n' \
    "$host_trust" "$local_trust" "$local_other"
printf 'identity-postgres: fixture role and database privileges verified\n'
while IFS= read -r marker; do
    [ -n "$marker" ] || continue
    printf 'identity-postgres: %s\n' "$marker"
done <<EOF
$REQUIRED_PASS_MARKERS
EOF
printf 'identity-postgres: residual user-schemas=%s user-tables=%s user-relations=%s\n' \
    "$user_schemas" "$user_tables" "$user_relations"
printf 'identity-postgres: container removal and absence verified\n'
printf 'identity-postgres: PASS\n'
