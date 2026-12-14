#!/usr/bin/env python3
"""TASK-29 isolated native PostgreSQL registration race checks.

Research only. The container id comes exclusively from
LUMIO_IDENTITY_CONTAINER and must be 64 lowercase hexadecimal characters. The
script uses a fixed Unix-socket psql command, creates one disposable schema,
and drops it afterwards. It never accepts a DSN, host database or command-line
container id.

The fixture models already-verified provider evidence. It does not verify email
proofs, issue tokens, replay commands, or run a business migration. See the
registration.sql header and the returned experiment report for limits.
"""
from __future__ import annotations

import json
import os
import queue
import re
import secrets
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

EXPECTED_SERVER_VERSION_NUM = "180007"
IMAGE_CONTRACT = (
    "postgres@sha256:"
    "64c8b0d31e4ab6ea665e8426ea406a94bf52de3c05b3a4a8bf713704eefa9328"
)
LABEL_KEY = "lumio.research"
LABEL_VALUE = "identity-registration"

PSQL = (
    "psql",
    "-X",
    "-qAt",
    "-v",
    "ON_ERROR_STOP=1",
    "-U",
    "fixture",
    "-d",
    "identity",
    "-h",
    "/var/run/postgresql",
)

PROVIDER = "email"
METHOD = "email"
PURPOSE = "registration"
CONTEXT = "ctx-registration-race"
OTHER_CONTEXT = "ctx-registration-other"
ALICE = "alice@example.test"
BOB = "bob@example.test"

FAULT_STAGES = (
    "claim",
    "account",
    "identity",
    "channel",
    "default_channel",
    "membership",
    "session",
)
TABLES = (
    "account",
    "account_session",
    "channel",
    "channel_member",
    "default_channel",
    "provider_identity",
    "registration_challenge",
)

SCHEMA_RE = re.compile(r"identity_reg_[0-9a-f]{12}\Z")
CID_RE = re.compile(r"[0-9a-f]{64}\Z")


class CheckFailure(Exception):
    """A failed guard or assertion with a concise, non-secret message."""


def require_cid() -> str:
    raw = os.environ.get("LUMIO_IDENTITY_CONTAINER")
    if raw is None:
        raise CheckFailure("LUMIO_IDENTITY_CONTAINER is not set")
    if not CID_RE.fullmatch(raw):
        raise CheckFailure(
            "LUMIO_IDENTITY_CONTAINER must be exactly 64 lowercase hex characters"
        )
    return raw


def psql_argv(cid: str) -> list[str]:
    return ["docker", "exec", "-i", cid, *PSQL]


def sql_str(value: str) -> str:
    if not isinstance(value, str) or any(ord(char) < 0x20 for char in value):
        raise CheckFailure("invalid SQL string input")
    if len(value) > 512:
        raise CheckFailure("SQL string input is too long")
    return "'" + value.replace("'", "''") + "'"


def uuid_lit(value: uuid.UUID) -> str:
    return "'" + str(uuid.UUID(str(value))) + "'"


def schema_name() -> str:
    candidate = "identity_reg_" + secrets.token_hex(6)
    if not SCHEMA_RE.fullmatch(candidate):
        raise CheckFailure("generated schema name is invalid")
    return candidate


def run_psql(
    cid: str, sql: str, *, timeout: float = 25.0, check: bool = True
) -> subprocess.CompletedProcess[str]:
    try:
        process = subprocess.run(
            psql_argv(cid),
            input=sql if sql.endswith("\n") else sql + "\n",
            text=True,
            encoding="utf-8",
            capture_output=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        raise CheckFailure("psql command timed out") from None
    except OSError:
        raise CheckFailure("could not start docker/psql") from None
    if check and process.returncode != 0:
        raise CheckFailure(f"psql exited {process.returncode}")
    return process


def output_lines(process: subprocess.CompletedProcess[str]) -> list[str]:
    return [line for line in process.stdout.splitlines() if line != ""]


def run_psql_ok(
    cid: str, sql: str, *, timeout: float = 25.0
) -> list[str]:
    return output_lines(run_psql(cid, sql, timeout=timeout, check=True))


def inspect_container(cid: str) -> None:
    process = subprocess.run(
        ["docker", "inspect", "--format", "{{json .}}", cid],
        text=True,
        encoding="utf-8",
        capture_output=True,
        timeout=20,
    )
    if process.returncode != 0:
        raise CheckFailure("docker inspect failed")
    try:
        data = json.loads(process.stdout)
    except json.JSONDecodeError:
        raise CheckFailure("docker inspect did not return JSON") from None

    if not (data.get("State") or {}).get("Running"):
        raise CheckFailure("container is not running")

    image_process = subprocess.run(
        ["docker", "image", "inspect", "--format", "{{.Id}}", IMAGE_CONTRACT],
        text=True,
        encoding="utf-8",
        capture_output=True,
        timeout=20,
    )
    if image_process.returncode != 0:
        raise CheckFailure("contracted image is not available locally")
    if (
        not image_process.stdout.strip()
        or (data.get("Image") or "") != image_process.stdout.strip()
    ):
        raise CheckFailure("container image ID does not match the contracted image")

    config = data.get("Config") or {}
    labels = config.get("Labels") or {}
    if labels.get(LABEL_KEY) != LABEL_VALUE:
        raise CheckFailure(
            f"container label {LABEL_KEY} is not {LABEL_VALUE}"
        )

    host = data.get("HostConfig") or {}
    if host.get("NetworkMode") != "none":
        raise CheckFailure("container network mode is not none")
    if host.get("PublishAllPorts"):
        raise CheckFailure("container publishes ports")
    for bindings in (host.get("PortBindings") or {}).values():
        if bindings:
            raise CheckFailure("container has host port bindings")

    for mount in data.get("Mounts") or []:
        if mount.get("Type") != "tmpfs":
            raise CheckFailure("container has a host mount")
    if host.get("Binds"):
        raise CheckFailure("container has host bind mounts")
    if host.get("VolumesFrom"):
        raise CheckFailure("container inherits host volumes")
    for mount in host.get("Mounts") or []:
        if mount.get("Type") != "tmpfs":
            raise CheckFailure("container has a configured host mount")

    tmpfs_paths = {
        (str(path).rstrip("/") or "/")
        for path in (host.get("Tmpfs") or {})
    }
    for mount in data.get("Mounts") or []:
        if mount.get("Type") == "tmpfs" and mount.get("Destination"):
            tmpfs_paths.add(
                str(mount["Destination"]).rstrip("/") or "/"
            )
    for mount in host.get("Mounts") or []:
        if mount.get("Type") == "tmpfs":
            target = mount.get("Target") or mount.get("Destination")
            if target:
                tmpfs_paths.add(str(target).rstrip("/") or "/")
    if "/var/lib/postgresql" not in tmpfs_paths:
        raise CheckFailure("container data is not on tmpfs")

    networks = (data.get("NetworkSettings") or {}).get("Networks") or {}
    for name, endpoint in networks.items():
        if name != "none":
            raise CheckFailure("container is attached to a network")
        if endpoint and (
            endpoint.get("IPAddress")
            or endpoint.get("GlobalIPv6Address")
            or endpoint.get("Gateway")
        ):
            raise CheckFailure("container has a network address")
    ports = (data.get("NetworkSettings") or {}).get("Ports") or {}
    for bindings in ports.values():
        if bindings:
            raise CheckFailure("container has a published port")


def verify_server(cid: str) -> None:
    sql = """
SELECT concat_ws('|',
    current_database(),
    current_user,
    current_setting('server_version_num'),
    CASE WHEN inet_server_addr() IS NULL THEN 't' ELSE 'f' END,
    CASE WHEN has_database_privilege(
        current_user, current_database(), 'CREATE') THEN 't' ELSE 'f' END,
    CASE WHEN has_schema_privilege('public', 'CREATE') THEN 't' ELSE 'f' END,
    current_setting('is_superuser'),
    CASE WHEN current_setting('listen_addresses') = ''
        THEN 'none' ELSE current_setting('listen_addresses') END,
    (SELECT count(*)::text FROM pg_stat_activity
        WHERE client_addr IS NOT NULL)
);
"""
    lines = run_psql_ok(cid, sql)
    if not lines:
        raise CheckFailure("server guard returned no value")
    fields = lines[-1].split("|")
    if len(fields) != 9:
        raise CheckFailure("server guard returned an unexpected shape")
    (
        database,
        user,
        version,
        unix_socket,
        create,
        public_create,
        superuser,
        listen_addresses,
        tcp_clients,
    ) = fields
    if database != "identity":
        raise CheckFailure("connection database is not identity")
    if user != "fixture":
        raise CheckFailure("connection user is not fixture")
    if version != EXPECTED_SERVER_VERSION_NUM:
        raise CheckFailure(
            f"server_version_num is {version}, expected {EXPECTED_SERVER_VERSION_NUM}"
        )
    if unix_socket != "t":
        raise CheckFailure("connection is not using a Unix socket")
    if create != "t":
        raise CheckFailure("fixture role lacks CREATE on the identity database")
    if public_create != "f":
        raise CheckFailure("fixture role has CREATE on the public schema")
    if superuser != "off":
        raise CheckFailure("fixture role is a superuser")
    if listen_addresses != "none":
        raise CheckFailure("server listens on TCP")
    if tcp_clients != "0":
        raise CheckFailure("server has a TCP client connection")


def assert_schema_absent(cid: str, schema: str) -> None:
    if not SCHEMA_RE.fullmatch(schema):
        raise CheckFailure("refusing an invalid schema identifier")
    lines = run_psql_ok(
        cid,
        f"SELECT CASE WHEN to_regnamespace({sql_str(schema)}) IS NULL"
        " THEN 't' ELSE 'f' END;",
    )
    if not lines or lines[-1] != "t":
        raise CheckFailure("generated fixture schema already exists")


def apply_fixture(cid: str, schema: str) -> None:
    if not SCHEMA_RE.fullmatch(schema):
        raise CheckFailure("refusing an invalid schema identifier")
    path = Path(__file__).with_name("registration.sql")
    try:
        template = path.read_text(encoding="utf-8")
    except OSError:
        raise CheckFailure("could not read the SQL fixture") from None
    if "__SCHEMA__" not in template:
        raise CheckFailure("SQL fixture has no schema placeholder")
    sql = template.replace("__SCHEMA__", schema)
    if "__SCHEMA__" in sql:
        raise CheckFailure("SQL fixture still contains a schema placeholder")
    run_psql(cid, sql, timeout=40.0, check=True)
    lines = run_psql_ok(
        cid,
        f"SELECT CASE WHEN to_regnamespace({sql_str(schema)}) IS NOT NULL"
        f" AND to_regclass({sql_str(schema + '.registration_counts')}) IS NOT NULL"
        " THEN 't' ELSE 'f' END;",
    )
    if not lines or lines[-1] != "t":
        raise CheckFailure("fixture schema was not confirmed")


def reset_tables(cid: str, schema: str) -> None:
    sql = (
        f"TRUNCATE {schema}.registration_challenge;\n"
        f"TRUNCATE {schema}.account RESTART IDENTITY CASCADE;"
    )
    run_psql_ok(cid, sql)


def expected_counts(
    *, challenges: int, consumed: int, account: bool
) -> dict[str, int]:
    one = 1 if account else 0
    return {
        "accounts": one,
        "identities": one,
        "challenges": challenges,
        "consumed_challenges": consumed,
        "channels": one,
        "default_channels": one,
        "memberships": one,
        "active_owner_memberships": one,
        "sessions": one,
        "active_sessions": one,
    }


def counts(cid: str, schema: str) -> dict[str, int]:
    lines = run_psql_ok(
        cid, f"SELECT rel, n FROM {schema}.registration_counts;"
    )
    result: dict[str, int] = {}
    for line in lines:
        key, separator, value = line.partition("|")
        if separator != "|":
            raise CheckFailure("registration_counts returned an unexpected row")
        try:
            result[key] = int(value)
        except ValueError:
            raise CheckFailure("registration_counts returned a non-integer") from None
    return result


def assert_counts(
    cid: str, schema: str, expected: dict[str, int]
) -> None:
    actual = counts(cid, schema)
    if actual == expected:
        return
    keys = sorted(set(actual) | set(expected))
    differences = [
        f"{key}={actual.get(key)!r} expected {expected.get(key)!r}"
        for key in keys
        if actual.get(key) != expected.get(key)
    ]
    raise CheckFailure("counts mismatch: " + ", ".join(differences))


def challenge_consumed(cid: str, schema: str, challenge_id: uuid.UUID) -> bool:
    lines = run_psql_ok(
        cid,
        "SELECT CASE WHEN consumed_at IS NOT NULL THEN 't' ELSE 'f' END"
        f" FROM {schema}.registration_challenge"
        f" WHERE id = {uuid_lit(challenge_id)};",
    )
    if not lines:
        raise CheckFailure("challenge row is missing")
    return lines[-1] == "t"


def challenge_consumed_before_expiry(
    cid: str, schema: str, challenge_id: uuid.UUID
) -> bool:
    lines = run_psql_ok(
        cid,
        "SELECT CASE WHEN consumed_at IS NOT NULL"
        " AND consumed_at < expires_at THEN 't' ELSE 'f' END"
        f" FROM {schema}.registration_challenge"
        f" WHERE id = {uuid_lit(challenge_id)};",
    )
    if not lines:
        raise CheckFailure("challenge row is missing")
    return lines[-1] == "t"


def challenge_unexpired(
    cid: str, schema: str, challenge_id: uuid.UUID
) -> bool:
    lines = run_psql_ok(
        cid,
        "SELECT CASE WHEN clock_timestamp() < expires_at"
        " THEN 't' ELSE 'f' END"
        f" FROM {schema}.registration_challenge"
        f" WHERE id = {uuid_lit(challenge_id)};",
    )
    if not lines:
        raise CheckFailure("challenge row is missing")
    return lines[-1] == "t"


def identity_account(cid: str, schema: str, subject: str) -> int:
    lines = run_psql_ok(
        cid,
        f"SELECT account_id::text FROM {schema}.provider_identity"
        f" WHERE provider = {sql_str(PROVIDER)}"
        f" AND subject = {sql_str(subject)};",
    )
    if not lines:
        raise CheckFailure("provider identity row is missing")
    try:
        return int(lines[-1])
    except ValueError:
        raise CheckFailure("provider identity account is not an integer") from None


def account_exists(cid: str, schema: str, account_id: int) -> bool:
    lines = run_psql_ok(
        cid,
        "SELECT CASE WHEN count(*) > 0 THEN 't' ELSE 'f' END"
        f" FROM {schema}.account WHERE id = {int(account_id)};",
    )
    if not lines:
        raise CheckFailure("account existence query returned no value")
    return lines[-1] == "t"


def coherent_account(
    cid: str, schema: str, account_id: int, subject: str
) -> int:
    sql = f"""
SELECT count(*)::text
FROM {schema}.account a
JOIN {schema}.provider_identity i ON i.account_id = a.id
JOIN {schema}.default_channel d ON d.account_id = a.id
JOIN {schema}.channel c
  ON c.id = d.channel_id AND c.account_id = a.id
JOIN {schema}.channel_member m
  ON m.channel_id = c.id AND m.account_id = a.id
JOIN {schema}.account_session s ON s.account_id = a.id
WHERE a.id = {int(account_id)}
  AND a.status = 'active'
  AND a.session_generation = 1
  AND i.provider = {sql_str(PROVIDER)}
  AND i.subject = {sql_str(subject)}
  AND c.state = 'active'
  AND m.role = 'owner'
  AND m.revoked_at IS NULL
  AND s.generation = a.session_generation
  AND s.revoked_at IS NULL
  AND s.expires_at > clock_timestamp();
"""
    lines = run_psql_ok(cid, sql)
    if not lines:
        raise CheckFailure("coherent account query returned no value")
    try:
        return int(lines[-1])
    except ValueError:
        raise CheckFailure("coherent account count is not an integer") from None


def assert_committed_graph(
    cid: str,
    schema: str,
    result: dict[str, object],
    subject: str = ALICE,
) -> int:
    """Check coherent_account plus exact returned IDs in committed rows."""
    account_id = assert_created(result)
    if coherent_account(cid, schema, account_id, subject) != 1:
        raise CheckFailure("account aggregate is not coherent")
    channel_id = int(result["channel_id"])
    session_id = int(result["session_id"])
    sql = f"""
SELECT count(*)::text
FROM {schema}.account a
JOIN {schema}.provider_identity i ON i.account_id = a.id
JOIN {schema}.channel c
  ON c.id = {channel_id} AND c.account_id = a.id AND c.state = 'active'
JOIN {schema}.default_channel d
  ON d.account_id = a.id AND d.channel_id = c.id
JOIN {schema}.channel_member m
  ON m.channel_id = c.id AND m.account_id = a.id
 AND m.role = 'owner' AND m.revoked_at IS NULL
JOIN {schema}.account_session s
  ON s.id = {session_id} AND s.account_id = a.id
 AND s.generation = a.session_generation
 AND s.revoked_at IS NULL
 AND s.expires_at > clock_timestamp()
WHERE a.id = {account_id}
  AND a.status = 'active'
  AND a.session_generation = 1
  AND i.provider = {sql_str(PROVIDER)}
  AND i.subject = {sql_str(subject)};
"""
    lines = run_psql_ok(cid, sql)
    if not lines or lines[-1] != "1":
        raise CheckFailure("returned identifiers are not in the committed graph")
    return account_id


def seed_challenge(
    cid: str,
    schema: str,
    challenge_id: uuid.UUID,
    *,
    purpose: str = PURPOSE,
    method: str = METHOD,
    context: str = CONTEXT,
    subject: str = ALICE,
    ttl_seconds: int = 600,
) -> None:
    if not -3600 <= int(ttl_seconds) <= 86400:
        raise CheckFailure("challenge TTL is out of range")
    sql = (
        f"SELECT {schema}.seed_challenge("
        f"{uuid_lit(challenge_id)}, {sql_str(purpose)}, {sql_str(method)}, "
        f"{sql_str(context)}, {sql_str(subject)}, {int(ttl_seconds)});"
    )
    lines = run_psql_ok(cid, sql)
    if not lines:
        raise CheckFailure("challenge seed returned no value")


def exchange_sql(
    schema: str,
    challenge_id: uuid.UUID,
    *,
    context: str = CONTEXT,
    provider: str = PROVIDER,
    subject: str = ALICE,
    fault: str | None = None,
) -> str:
    if fault is not None and fault not in FAULT_STAGES:
        raise CheckFailure("unknown fault stage")
    fault_sql = "NULL" if fault is None else sql_str(fault)
    return (
        f"SELECT {schema}.exchange_registration("
        f"{uuid_lit(challenge_id)}, {sql_str(context)}, "
        f"{sql_str(provider)}, {sql_str(subject)}, {fault_sql});"
    )


def parse_result(lines: list[str]) -> dict[str, object]:
    if not lines:
        raise CheckFailure("exchange returned no result")
    try:
        result = json.loads(lines[-1])
    except json.JSONDecodeError:
        raise CheckFailure("exchange did not return JSON") from None
    if not isinstance(result, dict):
        raise CheckFailure("exchange result is not an object")
    return result


def exchange(
    cid: str,
    schema: str,
    challenge_id: uuid.UUID,
    *,
    context: str = CONTEXT,
    provider: str = PROVIDER,
    subject: str = ALICE,
) -> dict[str, object]:
    sql = (
        "BEGIN;\n"
        + exchange_sql(
            schema,
            challenge_id,
            context=context,
            provider=provider,
            subject=subject,
        )
        + "\nCOMMIT;"
    )
    return parse_result(run_psql_ok(cid, sql))


def exchange_expect_error(
    cid: str,
    schema: str,
    challenge_id: uuid.UUID,
    stage: str,
) -> None:
    sql = (
        "BEGIN;\n"
        + exchange_sql(schema, challenge_id, fault=stage)
        + "\nROLLBACK;"
    )
    process = run_psql(cid, sql, check=False)
    if process.returncode == 0:
        raise CheckFailure(f"fault stage {stage} did not abort the transaction")
    needle = "injected failure after " + stage
    if needle not in (process.stderr + process.stdout):
        raise CheckFailure(f"fault stage {stage} did not report its message")


def assert_created(result: dict[str, object]) -> int:
    if result.get("outcome") != "created":
        raise CheckFailure(f"expected created, got {result.get('outcome')!r}")
    if set(result) != {"outcome", "account_id", "channel_id", "session_id"}:
        raise CheckFailure("created result has unexpected fields")
    for key in ("account_id", "channel_id", "session_id"):
        value = result.get(key)
        if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
            raise CheckFailure(f"created result has an invalid {key}")
    return int(result["account_id"])


def assert_denied(result: dict[str, object], reason: str) -> None:
    expected = {
        "outcome": "denied",
        "code": "authentication_required",
        "reason": reason,
    }
    if result != expected:
        raise CheckFailure(
            "expected denied " + reason + ", got "
            + ", ".join(
                f"{key}={result.get(key)!r}" for key in sorted(result)
            )
        )


def assert_conflict(result: dict[str, object]) -> None:
    expected = {"outcome": "conflict", "code": "state_conflict"}
    if result != expected:
        raise CheckFailure(
            "expected conflict, got "
            + ", ".join(
                f"{key}={result.get(key)!r}" for key in sorted(result)
            )
        )


class PsqlSession:
    """One bounded interactive psql session used to hold a transaction open."""

    def __init__(self, cid: str, application_name: str) -> None:
        self._process = subprocess.Popen(
            psql_argv(cid),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            bufsize=1,
        )
        self._out: queue.Queue = queue.Queue()
        self._closed = False
        self._counter = 0
        self._token = secrets.token_hex(4)
        assert self._process.stdout is not None
        assert self._process.stderr is not None
        threading.Thread(
            target=self._pump_out, args=(self._process.stdout,), daemon=True
        ).start()
        threading.Thread(
            target=self._pump_err, args=(self._process.stderr,), daemon=True
        ).start()
        try:
            self.send("SET application_name = " + sql_str(application_name))
        except Exception:
            self.close(force=True)
            raise

    def _pump_out(self, stream) -> None:
        try:
            for line in stream:
                self._out.put(line.rstrip("\n"))
        except (OSError, ValueError):
            pass
        finally:
            self._out.put(None)

    def _pump_err(self, stream) -> None:
        try:
            for _ in stream:
                pass
        except (OSError, ValueError):
            pass

    def _next_marker(self) -> str:
        self._counter += 1
        return f"__LUMIO_{self._token}_{self._counter:04d}__"

    def _write(self, sql: str, marker: str) -> None:
        if self._process.stdin is None:
            raise CheckFailure("psql session has no stdin")
        payload = sql.rstrip()
        if not payload.endswith(";"):
            payload += ";"
        try:
            self._process.stdin.write(
                payload + "\n\\echo " + marker + "\n"
            )
            self._process.stdin.flush()
        except (BrokenPipeError, OSError):
            raise CheckFailure("psql session is no longer writable") from None

    def _read_until(self, marker: str, timeout: float) -> list[str]:
        deadline = time.monotonic() + timeout
        lines: list[str] = []
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise CheckFailure("psql session timed out")
            try:
                line = self._out.get(timeout=remaining)
            except queue.Empty:
                raise CheckFailure("psql session timed out") from None
            if line is None:
                raise CheckFailure("psql session ended unexpectedly")
            if line == marker:
                return [item for item in lines if item != ""]
            lines.append(line)

    def send(self, sql: str, *, timeout: float = 20.0) -> list[str]:
        marker = self._next_marker()
        self._write(sql, marker)
        return self._read_until(marker, timeout)

    def send_async(self, sql: str) -> str:
        marker = self._next_marker()
        self._write(sql, marker)
        return marker

    def await_marker(self, marker: str, *, timeout: float = 20.0) -> list[str]:
        return self._read_until(marker, timeout)

    def scalar(self, sql: str, *, timeout: float = 20.0) -> str:
        lines = self.send(sql, timeout=timeout)
        if not lines:
            raise CheckFailure("psql session returned no value")
        return lines[-1]

    def json_query(self, sql: str, *, timeout: float = 20.0) -> dict[str, object]:
        return parse_result(self.send(sql, timeout=timeout))

    def await_json(
        self, marker: str, *, timeout: float = 20.0
    ) -> dict[str, object]:
        return parse_result(self.await_marker(marker, timeout=timeout))

    def close(self, *, force: bool = False) -> None:
        if self._closed:
            return
        self._closed = True
        if self._process.poll() is None and not force:
            if self._process.stdin is not None:
                try:
                    self._process.stdin.write("\\q\n")
                    self._process.stdin.flush()
                except (BrokenPipeError, OSError):
                    pass
            try:
                self._process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                force = True
        if self._process.poll() is None:
            self._process.terminate()
            try:
                self._process.wait(timeout=1)
            except subprocess.TimeoutExpired:
                self._process.kill()
                self._process.wait(timeout=1)
        for stream in (
            self._process.stdin,
            self._process.stdout,
            self._process.stderr,
        ):
            if stream is not None:
                try:
                    stream.close()
                except (OSError, ValueError):
                    pass


def wait_blocked(
    cid: str,
    blocked_pid: int,
    blocker_pid: int,
    *,
    timeout: float = 10.0,
) -> None:
    deadline = time.monotonic() + timeout
    last = "unobserved"
    while time.monotonic() < deadline:
        sql = (
            "SELECT coalesce(array_to_string(pg_blocking_pids("
            f"{int(blocked_pid)}), ','), '') || '|' || coalesce(("
            "SELECT wait_event_type FROM pg_stat_activity WHERE pid = "
            f"{int(blocked_pid)}), '');"
        )
        lines = run_psql_ok(cid, sql, timeout=5.0)
        if lines:
            last = lines[-1]
        if lines:
            blockers, _, wait_type = last.partition("|")
            pids = {int(value) for value in blockers.split(",") if value}
            if int(blocker_pid) in pids and wait_type == "Lock":
                return
        time.sleep(0.05)
    raise CheckFailure(f"lock contention was not observed (last={last!r})")


def wait_expired(
    cid: str, schema: str, challenge_id: uuid.UUID, *, timeout: float = 16.0
) -> None:
    sql = (
        "SELECT CASE WHEN clock_timestamp() >= expires_at"
        " THEN 't' ELSE 'f' END"
        f" FROM {schema}.registration_challenge"
        f" WHERE id = {uuid_lit(challenge_id)};"
    )
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        lines = run_psql_ok(cid, sql, timeout=5.0)
        if lines and lines[-1] == "t":
            return
        time.sleep(0.1)
    raise CheckFailure("challenge did not reach its deadline")


def case_registration_contract(cid: str, schema: str) -> None:
    challenge = uuid.uuid4()
    seed_challenge(cid, schema, challenge)
    created = exchange(cid, schema, challenge)
    account_id = assert_committed_graph(cid, schema, created)

    assert_counts(
        cid, schema, expected_counts(challenges=1, consumed=1, account=True)
    )
    if not challenge_consumed(cid, schema, challenge):
        raise CheckFailure("challenge was not consumed")
    if not challenge_consumed_before_expiry(cid, schema, challenge):
        raise CheckFailure("challenge consumption is not before its deadline")
    if identity_account(cid, schema, ALICE) != account_id:
        raise CheckFailure("provider identity does not point to the account")

    replay = exchange(cid, schema, challenge)
    assert_denied(replay, "consumed")
    base = expected_counts(challenges=1, consumed=1, account=True)
    assert_counts(cid, schema, base)
    inactive = dict(base)
    inactive["active_sessions"] = 0

    run_psql_ok(
        cid,
        f"UPDATE {schema}.account_session"
        " SET expires_at = clock_timestamp() - interval '1 second'"
        f" WHERE account_id = {account_id};",
    )
    assert_counts(cid, schema, inactive)
    run_psql_ok(
        cid,
        f"UPDATE {schema}.account_session"
        " SET expires_at = clock_timestamp() + interval '1 hour'"
        f" WHERE account_id = {account_id};",
    )

    run_psql_ok(
        cid,
        f"UPDATE {schema}.account SET status = 'suspended'"
        f" WHERE id = {account_id};",
    )
    assert_counts(cid, schema, inactive)
    run_psql_ok(
        cid,
        f"UPDATE {schema}.account SET status = 'active'"
        f" WHERE id = {account_id};",
    )

    run_psql_ok(
        cid,
        f"UPDATE {schema}.account"
        " SET session_generation = session_generation + 1"
        f" WHERE id = {account_id};",
    )
    assert_counts(cid, schema, inactive)
    run_psql_ok(
        cid,
        f"UPDATE {schema}.account SET session_generation = 1"
        f" WHERE id = {account_id};",
    )
    assert_counts(cid, schema, base)


def case_unique_subject(cid: str, schema: str) -> None:
    first = uuid.uuid4()
    second = uuid.uuid4()
    seed_challenge(cid, schema, first)
    created = exchange(cid, schema, first)
    account_id = assert_committed_graph(cid, schema, created)

    seed_challenge(cid, schema, second)
    conflict = exchange(cid, schema, second)
    assert_conflict(conflict)

    assert_counts(
        cid, schema, expected_counts(challenges=2, consumed=1, account=True)
    )
    if challenge_consumed(cid, schema, second):
        raise CheckFailure("collision consumed the second challenge")
    if identity_account(cid, schema, ALICE) != account_id:
        raise CheckFailure("collision changed the provider identity")
    if not account_exists(cid, schema, account_id):
        raise CheckFailure("winning account is missing")
    if counts(cid, schema)["accounts"] != 1:
        raise CheckFailure("collision linked or created another account")


def case_binding_rechecks(cid: str, schema: str) -> None:
    cases = (
        (
            "context",
            uuid.uuid4(),
            {"context": CONTEXT},
            {"context": OTHER_CONTEXT},
        ),
        (
            "subject",
            uuid.uuid4(),
            {"subject": ALICE},
            {"subject": BOB},
        ),
        (
            "method",
            uuid.uuid4(),
            {"method": "google"},
            {"provider": PROVIDER},
        ),
        (
            "purpose",
            uuid.uuid4(),
            {"purpose": "signin"},
            {},
        ),
        (
            "expired",
            uuid.uuid4(),
            {"ttl_seconds": -1},
            {},
        ),
    )
    for expected_reason, challenge, seed_kwargs, exchange_kwargs in cases:
        seed_challenge(cid, schema, challenge, **seed_kwargs)
        denied = exchange(cid, schema, challenge, **exchange_kwargs)
        assert_denied(denied, expected_reason)
        if challenge_consumed(cid, schema, challenge):
            raise CheckFailure(f"{expected_reason} denial consumed the challenge")

    assert_counts(
        cid, schema, expected_counts(challenges=len(cases), consumed=0, account=False)
    )


def case_race_same_challenge(cid: str, schema: str) -> None:
    challenge = uuid.uuid4()
    seed_challenge(cid, schema, challenge)
    application = f"lumio-{schema}"
    first = PsqlSession(cid, application)
    second = PsqlSession(cid, application)
    try:
        first.send("BEGIN")
        first_pid = int(first.scalar("SELECT pg_backend_pid();"))
        created = first.json_query(exchange_sql(schema, challenge))
        assert_created(created)

        second.send("BEGIN")
        second_pid = int(second.scalar("SELECT pg_backend_pid();"))
        marker = second.send_async(exchange_sql(schema, challenge))
        wait_blocked(cid, second_pid, first_pid)

        first.send("COMMIT")
        denied = second.await_json(marker)
        assert_denied(denied, "consumed")
        second.send("COMMIT")
    finally:
        first.close()
        second.close()

    assert_counts(
        cid, schema, expected_counts(challenges=1, consumed=1, account=True)
    )
    assert_committed_graph(cid, schema, created)
    if not challenge_consumed(cid, schema, challenge):
        raise CheckFailure("race winner did not consume the challenge")


def case_race_two_challenges(cid: str, schema: str) -> None:
    first_challenge = uuid.uuid4()
    second_challenge = uuid.uuid4()
    seed_challenge(cid, schema, first_challenge)
    seed_challenge(cid, schema, second_challenge)
    application = f"lumio-{schema}"
    first = PsqlSession(cid, application)
    second = PsqlSession(cid, application)
    try:
        first.send("BEGIN")
        first_pid = int(first.scalar("SELECT pg_backend_pid();"))
        created = first.json_query(exchange_sql(schema, first_challenge))
        assert_created(created)

        second.send("BEGIN")
        second_pid = int(second.scalar("SELECT pg_backend_pid();"))
        marker = second.send_async(exchange_sql(schema, second_challenge))
        wait_blocked(cid, second_pid, first_pid)

        first.send("COMMIT")
        conflict = second.await_json(marker)
        assert_conflict(conflict)
        second.send("COMMIT")
    finally:
        first.close()
        second.close()

    assert_counts(
        cid, schema, expected_counts(challenges=2, consumed=1, account=True)
    )
    account_id = assert_committed_graph(cid, schema, created)
    if not challenge_consumed(cid, schema, first_challenge):
        raise CheckFailure("winner challenge was not consumed")
    if challenge_consumed(cid, schema, second_challenge):
        raise CheckFailure("loser challenge was consumed")
    if identity_account(cid, schema, ALICE) != account_id:
        raise CheckFailure("race linked the identity to another account")


def deadline_race(cid: str, schema: str, *, identity_wait: bool) -> None:
    holder_challenge = uuid.uuid4()
    waiter_challenge = uuid.uuid4() if identity_wait else holder_challenge
    application = f"lumio-{schema}"
    first = PsqlSession(cid, application)
    second = PsqlSession(cid, application)
    try:
        seed_challenge(cid, schema, holder_challenge, ttl_seconds=5)
        if identity_wait:
            seed_challenge(cid, schema, waiter_challenge, ttl_seconds=5)

        first.send("BEGIN")
        first_pid = int(first.scalar("SELECT pg_backend_pid();"))
        created = first.json_query(
            exchange_sql(schema, holder_challenge)
        )
        assert_created(created)

        second.send("BEGIN")
        second_pid = int(second.scalar("SELECT pg_backend_pid();"))
        marker = second.send_async(
            exchange_sql(schema, waiter_challenge)
        )
        wait_blocked(cid, second_pid, first_pid)
        if not challenge_unexpired(cid, schema, waiter_challenge):
            raise CheckFailure("challenge expired before contention was observed")
        wait_expired(cid, schema, waiter_challenge)

        first.send("ROLLBACK")
        denied = second.await_json(marker)
        assert_denied(denied, "expired")
        second.send("COMMIT")
    finally:
        first.close()
        second.close()

    assert_counts(
        cid,
        schema,
        expected_counts(
            challenges=2 if identity_wait else 1,
            consumed=0,
            account=False,
        ),
    )
    if challenge_consumed(cid, schema, holder_challenge):
        raise CheckFailure("holder rollback left a consumed challenge")
    if identity_wait and challenge_consumed(cid, schema, waiter_challenge):
        raise CheckFailure("P2902 denial left a consumed challenge")


def case_race_deadline(cid: str, schema: str) -> None:
    deadline_race(cid, schema, identity_wait=False)


def case_race_deadline_identity_wait(cid: str, schema: str) -> None:
    # The waiter blocks on the identity key, so reaching the expired result
    # requires the post-collision P2902 guard after the holder rolls back.
    deadline_race(cid, schema, identity_wait=True)


def case_race_rollback(cid: str, schema: str) -> None:
    challenge = uuid.uuid4()
    seed_challenge(cid, schema, challenge)
    application = f"lumio-{schema}"
    first = PsqlSession(cid, application)
    second = PsqlSession(cid, application)
    try:
        first.send("BEGIN")
        first_pid = int(first.scalar("SELECT pg_backend_pid();"))
        abandoned = first.json_query(exchange_sql(schema, challenge))
        abandoned_account = assert_created(abandoned)

        second.send("BEGIN")
        second_pid = int(second.scalar("SELECT pg_backend_pid();"))
        marker = second.send_async(exchange_sql(schema, challenge))
        wait_blocked(cid, second_pid, first_pid)

        first.send("ROLLBACK")
        created = second.await_json(marker)
        winner_account = assert_created(created)
        second.send("COMMIT")
    finally:
        first.close()
        second.close()

    assert_counts(
        cid, schema, expected_counts(challenges=1, consumed=1, account=True)
    )
    assert_committed_graph(cid, schema, created)
    if account_exists(cid, schema, abandoned_account):
        raise CheckFailure("rolled-back account left a residual row")
    if not account_exists(cid, schema, winner_account):
        raise CheckFailure("contender did not create the account")
    if identity_account(cid, schema, ALICE) != winner_account:
        raise CheckFailure("contender identity points to the wrong account")


def case_injected_failure(cid: str, schema: str) -> None:
    for stage in FAULT_STAGES:
        reset_tables(cid, schema)
        challenge = uuid.uuid4()
        seed_challenge(cid, schema, challenge)

        exchange_expect_error(cid, schema, challenge, stage)
        assert_counts(
            cid, schema, expected_counts(challenges=1, consumed=0, account=False)
        )
        if challenge_consumed(cid, schema, challenge):
            raise CheckFailure(f"fault {stage} left the challenge consumed")

        created = exchange(cid, schema, challenge)
        assert_counts(
            cid, schema, expected_counts(challenges=1, consumed=1, account=True)
        )
        assert_committed_graph(cid, schema, created)
    reset_tables(cid, schema)


def check_relations(cid: str, schema: str) -> None:
    lines = run_psql_ok(
        cid,
        "SELECT c.relname FROM pg_class c"
        " JOIN pg_namespace n ON n.oid = c.relnamespace"
        f" WHERE n.nspname = {sql_str(schema)} AND c.relkind = 'r'"
        " ORDER BY c.relname;",
    )
    if lines != sorted(TABLES):
        raise CheckFailure("fixture relation inventory is unexpected")

    lines = run_psql_ok(
        cid,
        "SELECT CASE WHEN to_regclass("
        f"{sql_str(schema + '.registration_counts')}) IS NOT NULL"
        " THEN 't' ELSE 'f' END;",
    )
    if not lines or lines[-1] != "t":
        raise CheckFailure("registration_counts view is missing")

    lines = run_psql_ok(
        cid,
        "SELECT t.relname || '|' || c.contype::text || '|' ||"
        " string_agg(a.attname, ',' ORDER BY a.attnum)"
        " FROM pg_constraint c"
        " JOIN pg_class t ON t.oid = c.conrelid"
        " JOIN pg_namespace n ON n.oid = t.relnamespace"
        " JOIN pg_attribute a ON a.attrelid = t.oid"
        " AND a.attnum = ANY(c.conkey)"
        f" WHERE n.nspname = {sql_str(schema)} AND c.contype IN ('p', 'u')"
        " GROUP BY t.relname, c.contype, c.oid"
        " ORDER BY t.relname, c.contype;",
    )
    found = {line for line in lines if line}
    expected = {
        "account|p|id",
        "provider_identity|p|provider,subject",
        "registration_challenge|p|id",
        "channel|p|id",
        "channel|u|handle",
        "default_channel|p|account_id",
        "default_channel|u|channel_id",
        "channel_member|p|channel_id,account_id",
        "account_session|p|id",
    }
    if found != expected:
        raise CheckFailure("fixture key inventory is unexpected")

    lines = run_psql_ok(
        cid,
        "SELECT count(*)::text FROM pg_index i"
        " JOIN pg_class t ON t.oid = i.indrelid"
        " JOIN pg_namespace n ON n.oid = t.relnamespace"
        f" WHERE n.nspname = {sql_str(schema)} AND t.relname = 'channel_member'"
        " AND i.indisunique AND i.indpred IS NOT NULL;",
    )
    if not lines or lines[-1] != "1":
        raise CheckFailure("active-owner unique index is missing")


def terminate_marked(cid: str, application_name: str) -> None:
    sql = (
        "SELECT pg_terminate_backend(pid) FROM pg_stat_activity"
        f" WHERE application_name = {sql_str(application_name)}"
        " AND pid <> pg_backend_pid();"
    )
    run_psql(cid, sql, check=False)
    deadline = time.monotonic() + 5.0
    count_sql = (
        "SELECT count(*)::text FROM pg_stat_activity"
        f" WHERE application_name = {sql_str(application_name)}"
        " AND pid <> pg_backend_pid();"
    )
    while time.monotonic() < deadline:
        lines = run_psql_ok(cid, count_sql, timeout=5.0)
        if lines and lines[-1] == "0":
            return
        time.sleep(0.05)
    raise CheckFailure("interactive sessions did not terminate")


def cleanup(cid: str, schema: str, application_name: str) -> None:
    terminate_marked(cid, application_name)
    process = run_psql(
        cid, f"DROP SCHEMA IF EXISTS {schema} CASCADE;", check=False
    )
    if process.returncode != 0:
        raise CheckFailure("schema drop failed")
    lines = run_psql_ok(
        cid,
        "SELECT CASE WHEN to_regnamespace("
        f"{sql_str(schema)}) IS NULL THEN 't' ELSE 'f' END;",
    )
    if not lines or lines[-1] != "t":
        raise CheckFailure("fixture schema still exists after cleanup")
    lines = run_psql_ok(
        cid,
        "SELECT count(*)::text FROM pg_class c"
        " JOIN pg_namespace n ON n.oid = c.relnamespace"
        f" WHERE n.nspname = {sql_str(schema)};",
    )
    if not lines or lines[-1] != "0":
        raise CheckFailure("fixture relations remain after cleanup")


def run_case(cid: str, schema: str, name: str, case) -> None:
    reset_tables(cid, schema)
    try:
        case(cid, schema)
    except CheckFailure as exc:
        raise CheckFailure(f"{name}: {exc}") from None
    print(f"PASS {name}")


def main() -> int:
    if len(sys.argv) > 1:
        print(
            "FAIL no arguments are accepted; use LUMIO_IDENTITY_CONTAINER",
            file=sys.stderr,
        )
        return 2

    exit_code = 0
    schema: str | None = None
    application = ""
    created = False
    try:
        cid = require_cid()
        inspect_container(cid)
        print("PASS container guard")
        verify_server(cid)
        print(
            "PASS server guard: PostgreSQL 18.7, Unix socket, "
            "no TCP listener, restricted fixture role"
        )

        schema = schema_name()
        application = f"lumio-{schema}"
        assert_schema_absent(cid, schema)
        apply_fixture(cid, schema)
        created = True
        print(f"PASS fixture schema {schema}")

        cases = (
            ("registration_contract", case_registration_contract),
            ("unique_verified_subject", case_unique_subject),
            ("binding_rechecks", case_binding_rechecks),
            ("race_same_challenge", case_race_same_challenge),
            ("race_two_challenges_same_subject", case_race_two_challenges),
            ("race_deadline_after_lock", case_race_deadline),
            (
                "race_deadline_identity_wait",
                case_race_deadline_identity_wait,
            ),
            ("race_rollback_releases_contender", case_race_rollback),
            ("injected_failure_retry", case_injected_failure),
        )
        for name, case in cases:
            run_case(cid, schema, name, case)

        check_relations(cid, schema)
        print("PASS relation and key checks")
    except CheckFailure as exc:
        print(f"FAIL {exc}", file=sys.stderr)
        exit_code = 1
    except Exception as exc:  # Keep unexpected details short and non-secret.
        print(f"FAIL unexpected {type(exc).__name__}", file=sys.stderr)
        exit_code = 1
    finally:
        if created and schema is not None:
            try:
                cleanup(cid, schema, application)
                print("PASS cleanup: fixture schema absent")
            except CheckFailure as exc:
                print(f"FAIL cleanup: {exc}", file=sys.stderr)
                exit_code = 1
            except Exception as exc:
                print(
                    f"FAIL cleanup unexpected {type(exc).__name__}",
                    file=sys.stderr,
                )
                exit_code = 1
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
