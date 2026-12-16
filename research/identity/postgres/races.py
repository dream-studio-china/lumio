#!/usr/bin/env python3
"""TASK-29 isolated native PostgreSQL identity, session and recovery checks.

Research only. The container id comes exclusively from
LUMIO_IDENTITY_CONTAINER and must be 64 lowercase hexadecimal characters. The
script uses a fixed Unix-socket psql command, creates one disposable schema,
and drops it afterwards. It never accepts a DSN, host database or command-line
container id.

The fixture models already-verified provider evidence, opaque command identity
references, account sessions, sign-in exchange and account recovery challenges.
It does not verify email proofs, issue tokens/cookies or transport credentials,
store secrets, deliver provider or recovery messages, model locales, use
multiple nodes, or run a business migration. Rejected, denied and conflict
exchanges in the driver roll back so no pending claim or denial row is
committed, except race losers which commit the returned outcome and are checked
on a fresh connection. Deletion of a command row simulates retention expiry;
no retention policy is modeled. Contention authority rechecks rely on separate
SQL statements in the volatile PL/pgSQL function taking fresh READ COMMITTED
snapshots after a wait; denied completion requires the caller to roll back the
entire transaction so no pending command, challenge consumption or business
graphs commit. Session, sign-in and recovery cases additionally cover
generation invalidation, single-session end, recent-authentication mass
revocation, challenge consumption and lock-wait deadline rechecks on the same
reduced fixture. Failure diagnostics are fixed text using only constant labels;
raw result keys/values, request material, proofs and process output are never
printed. See the registration.sql header and the returned experiment report for
limits.
"""
from __future__ import annotations

import hashlib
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
from datetime import datetime, timezone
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

IDENTITY_EXCHANGE = "identity.exchange"
REGISTRATION_START = "registration.start"
GUEST_START = "guest.start"
COMMAND_ACTIONS = frozenset(
    {GUEST_START, REGISTRATION_START, IDENTITY_EXCHANGE}
)
EXPIRED_CONTEXT = "ctx-command-expired"
REVOKED_CONTEXT = "ctx-command-revoked"
UNKNOWN_CONTEXT = "ctx-command-unknown"
WAIT_A_CONTEXT = "ctx-command-wait-a"
WAIT_B_CONTEXT = "ctx-command-wait-b"
RECOVERY_CONTEXT = "ctx-recovery-1"
OTHER_RECOVERY_CONTEXT = "ctx-recovery-other"
SIGNIN_CONTEXT = "ctx-signin-1"
OTHER_SIGNIN_CONTEXT = "ctx-signin-other"
ACCOUNT_CHALLENGE_COLUMNS = frozenset(
    {
        "id",
        "purpose",
        "method",
        "context_ref",
        "subject",
        "account_id",
        "observed_generation",
        "expires_at",
        "consumed_at",
    }
)
COMMAND_COLUMNS = frozenset(
    {
        "id",
        "context_ref",
        "action",
        "operation_key",
        "request_digest",
        "status",
        "outcome_account",
        "outcome_channel",
        "outcome_session",
        "outcome_expires_at",
        "created_at",
        "completed_at",
    }
)
SECRET_FIELD_WORDS = (
    "token",
    "cookie",
    "proof",
    "credential",
    "secret",
    "password",
)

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
    "account_challenge",
    "account_session",
    "channel",
    "channel_member",
    "command_identity",
    "default_channel",
    "initiation_context",
    "provider_identity",
    "registration_challenge",
)

SCHEMA_RE = re.compile(r"identity_reg_[0-9a-f]{12}\Z")
CID_RE = re.compile(r"[0-9a-f]{64}\Z")
KEY_RE = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\Z"
)
DIGEST_RE = re.compile(r"[0-9a-f]{64}\Z")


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


def sql_literal(value: str | None) -> str:
    if value is None:
        return "NULL"
    return sql_str(value)


def uuid_lit(value: uuid.UUID) -> str:
    return "'" + str(uuid.UUID(str(value))) + "'"


def canonical_digest(
    *,
    context: str,
    action: str,
    challenge_id: uuid.UUID,
    proof: str,
    provider: str,
    subject: str,
) -> str:
    """Return SHA-256 over canonical JSON of exchange request inputs."""
    if (
        not isinstance(context, str)
        or not isinstance(action, str)
        or not isinstance(provider, str)
        or not isinstance(subject, str)
    ):
        raise CheckFailure("canonical digest text input is invalid")
    if not isinstance(challenge_id, uuid.UUID):
        raise CheckFailure("canonical digest challenge is not a UUID")
    if not isinstance(proof, str) or any(ord(char) < 0x20 for char in proof):
        raise CheckFailure("synthetic proof string is invalid")
    payload = {
        "context": context,
        "action": action,
        "challenge_id": str(challenge_id),
        "proof": proof,
        "provider": provider,
        "subject": subject,
    }
    encoded = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("utf-8")
    digest = hashlib.sha256(encoded).hexdigest()
    if not DIGEST_RE.fullmatch(digest):
        raise CheckFailure("canonical digest format is unexpected")
    return digest


def normalize_timestamp(value: object, label: str = "timestamp") -> datetime:
    if not isinstance(value, str):
        raise CheckFailure(f"{label} is not a timestamp string")
    text = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise CheckFailure(f"{label} is not a valid timestamp") from None
    if parsed.tzinfo is None:
        raise CheckFailure(f"{label} has no timezone")
    return parsed.astimezone(timezone.utc)


def assert_no_secret_fields(value: object, label: str) -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            lowered = str(key).lower()
            if any(word in lowered for word in SECRET_FIELD_WORDS):
                raise CheckFailure(
                    f"{label} exposes a credential-like field"
                )
            assert_no_secret_fields(item, label)
    elif isinstance(value, (list, tuple)):
        for item in value:
            assert_no_secret_fields(item, label)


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
        raise CheckFailure("server version does not match expected")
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
        f"TRUNCATE {schema}.command_identity, {schema}.initiation_context, "
        f"{schema}.registration_challenge, {schema}.account_challenge "
        "RESTART IDENTITY;\n"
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
    raise CheckFailure("fixture counts mismatch")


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


def seed_context(
    cid: str, schema: str, ref: str, ttl_seconds: int = 3600
) -> None:
    if not -3600 <= int(ttl_seconds) <= 86400:
        raise CheckFailure("context TTL is out of range")
    sql = (
        f"SELECT {schema}.seed_context("
        f"{sql_str(ref)}, {int(ttl_seconds)});"
    )
    lines = run_psql_ok(cid, sql)
    if not lines:
        raise CheckFailure("context seed returned no value")


def revoke_context(cid: str, schema: str, ref: str) -> None:
    sql = f"SELECT {schema}.revoke_context({sql_str(ref)});"
    lines = run_psql_ok(cid, sql)
    if not lines:
        raise CheckFailure("context revoke returned no value")


def claim_sql(
    schema: str,
    context: str | None,
    action: str | None,
    key: str | None,
    digest: str | None,
) -> str:
    return (
        f"SELECT {schema}.claim_command("
        f"{sql_literal(context)}, {sql_literal(action)}, "
        f"{sql_literal(key)}, {sql_literal(digest)});"
    )


def complete_sql(
    schema: str,
    command_id: int,
    account_id: int,
    channel_id: int,
    session_id: int,
) -> str:
    values = (command_id, account_id, channel_id, session_id)
    for value in values:
        if (
            not isinstance(value, int)
            or isinstance(value, bool)
            or value <= 0
        ):
            raise CheckFailure("complete command identifier is invalid")
    return (
        f"SELECT {schema}.complete_command("
        f"{command_id}, {account_id}, {channel_id}, {session_id});"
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


def parse_json_object(lines: list[str], label: str) -> dict[str, object]:
    if not lines:
        raise CheckFailure(f"{label} returned no result")
    try:
        result = json.loads(lines[-1])
    except json.JSONDecodeError:
        raise CheckFailure(f"{label} did not return JSON") from None
    if not isinstance(result, dict):
        raise CheckFailure(f"{label} result is not an object")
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
        raise CheckFailure("expected created result")
    if set(result) != {"outcome", "account_id", "channel_id", "session_id"}:
        raise CheckFailure("created result has unexpected shape")
    for key in ("account_id", "channel_id", "session_id"):
        value = result.get(key)
        if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
            raise CheckFailure("created result has an invalid identifier")
    return int(result["account_id"])


def assert_denied(result: dict[str, object], reason: str) -> None:
    expected = {
        "outcome": "denied",
        "code": "authentication_required",
        "reason": reason,
    }
    if result != expected:
        raise CheckFailure("expected denied " + reason)


def assert_conflict(result: dict[str, object]) -> None:
    expected = {"outcome": "conflict", "code": "state_conflict"}
    if result != expected:
        raise CheckFailure("expected conflict result")


def assert_command_denied(result: dict[str, object], code: str) -> None:
    if result != {"outcome": "denied", "code": code}:
        raise CheckFailure("expected command denied " + code)


def assert_claimed(result: dict[str, object]) -> int:
    if set(result) != {"outcome", "command_id"}:
        raise CheckFailure("claimed result has unexpected shape")
    if result.get("outcome") != "claimed":
        raise CheckFailure("expected claimed result")
    command_id = result.get("command_id")
    if (
        not isinstance(command_id, int)
        or isinstance(command_id, bool)
        or command_id <= 0
    ):
        raise CheckFailure("claimed result has an invalid command_id")
    return command_id


def assert_completed(result: dict[str, object]) -> None:
    if result != {"outcome": "completed"}:
        raise CheckFailure("expected command completed")


def assert_invalid_state(result: dict[str, object]) -> None:
    if result != {"outcome": "invalid_state"}:
        raise CheckFailure("expected command invalid_state")


def assert_conflict_result(result: dict[str, object]) -> None:
    if result != {"outcome": "conflict", "code": "idempotency_conflict"}:
        raise CheckFailure("expected idempotency_conflict")


def assert_pending_result(result: dict[str, object]) -> None:
    if set(result) != {"outcome", "code", "retryable"}:
        raise CheckFailure("pending result has unexpected shape")
    if (
        result.get("outcome") != "pending"
        or result.get("code") != "temporarily_unavailable"
        or result.get("retryable") is not True
    ):
        raise CheckFailure("expected pending temporarily_unavailable")


def assert_replay_result(
    result: dict[str, object],
    account_id: int,
    channel_id: int,
    session_id: int,
) -> str:
    expected_keys = {
        "outcome",
        "outcome_account",
        "outcome_channel",
        "outcome_session",
        "expires_at",
    }
    if set(result) != expected_keys:
        raise CheckFailure("replayed result has unexpected shape")
    if result.get("outcome") != "replayed":
        raise CheckFailure("expected replayed result")
    for field, expected in (
        ("outcome_account", account_id),
        ("outcome_channel", channel_id),
        ("outcome_session", session_id),
    ):
        value = result.get(field)
        if (
            not isinstance(value, int)
            or isinstance(value, bool)
            or value != expected
        ):
            raise CheckFailure("replayed result has an invalid field")
    expires_at = result.get("expires_at")
    if not isinstance(expires_at, str):
        raise CheckFailure("replayed result has an invalid expires_at")
    return expires_at


def command_rows(cid: str, schema: str) -> list[dict[str, object]]:
    lines = run_psql_ok(
        cid,
        f"SELECT to_jsonb(c)::text FROM {schema}.command_identity c"
        " ORDER BY c.id;",
    )
    return [parse_json_object([line], "command row") for line in lines]


def command_key_count(cid: str, schema: str, key: str) -> int:
    lines = run_psql_ok(
        cid,
        f"SELECT count(*)::text FROM {schema}.command_identity"
        f" WHERE operation_key = {sql_str(key)};",
    )
    if not lines:
        raise CheckFailure("command key count returned no value")
    try:
        return int(lines[-1])
    except ValueError:
        raise CheckFailure("command key count is not an integer") from None


def command_row(
    cid: str, schema: str, command_id: int
) -> dict[str, object]:
    if (
        not isinstance(command_id, int)
        or isinstance(command_id, bool)
        or command_id <= 0
    ):
        raise CheckFailure("invalid command id for row lookup")
    lines = run_psql_ok(
        cid,
        f"SELECT to_jsonb(c)::text FROM {schema}.command_identity c"
        f" WHERE c.id = {command_id};",
    )
    if len(lines) != 1:
        raise CheckFailure("command row is missing or ambiguous")
    return parse_json_object(lines, "command row")


def insert_pending_command(
    cid: str,
    schema: str,
    *,
    context: str,
    action: str,
    key: str,
    digest: str,
) -> int:
    if (
        action not in COMMAND_ACTIONS
        or not KEY_RE.fullmatch(key)
        or not DIGEST_RE.fullmatch(digest)
    ):
        raise CheckFailure("invalid pending command fixture input")
    sql = (
        f"INSERT INTO {schema}.command_identity"
        " (context_ref, action, operation_key, request_digest, status,"
        " created_at) VALUES ("
        f"{sql_str(context)}, {sql_str(action)}, {sql_str(key)},"
        f" {sql_str(digest)}, 'pending', clock_timestamp())"
        " RETURNING id::text;"
    )
    lines = run_psql_ok(cid, sql)
    if not lines:
        raise CheckFailure("pending command seed returned no id")
    try:
        command_id = int(lines[-1])
    except ValueError:
        raise CheckFailure(
            "pending command id is not an integer"
        ) from None
    if command_id <= 0:
        raise CheckFailure("pending command id is invalid")
    return command_id


def assert_completed_command_row(
    cid: str,
    schema: str,
    command_id: int,
    *,
    context: str,
    action: str,
    key: str,
    digest: str,
    account_id: int,
    channel_id: int,
    session_id: int,
) -> dict[str, object]:
    row = command_row(cid, schema, command_id)
    if set(row) != set(COMMAND_COLUMNS):
        raise CheckFailure("command row columns are unexpected")
    assert_no_secret_fields(row, "command row")
    if row.get("id") != command_id:
        raise CheckFailure("command row id does not match")
    if (
        row.get("context_ref") != context
        or row.get("action") != action
        or row.get("operation_key") != key
        or row.get("request_digest") != digest
    ):
        raise CheckFailure("command row binding fields do not match")
    if row.get("status") != "completed":
        raise CheckFailure("command row is not completed")
    for field, expected in (
        ("outcome_account", account_id),
        ("outcome_channel", channel_id),
        ("outcome_session", session_id),
    ):
        value = row.get(field)
        if (
            not isinstance(value, int)
            or isinstance(value, bool)
            or value != expected
        ):
            raise CheckFailure("command row has an invalid outcome field")
    if not isinstance(row.get("outcome_expires_at"), str):
        raise CheckFailure("command row has an invalid outcome_expires_at")
    if not isinstance(row.get("created_at"), str) or not isinstance(
        row.get("completed_at"), str
    ):
        raise CheckFailure("command row timestamps are invalid")
    lines = run_psql_ok(
        cid,
        "SELECT CASE WHEN c.outcome_expires_at = s.expires_at"
        " THEN 't' ELSE 'f' END"
        f" FROM {schema}.command_identity c"
        f" JOIN {schema}.account_session s ON s.id = c.outcome_session"
        f" WHERE c.id = {command_id};",
    )
    if not lines or lines[-1] != "t":
        raise CheckFailure(
            "command outcome expiry does not match session expiry"
        )
    if normalize_timestamp(
        row["completed_at"], "completed_at"
    ) < normalize_timestamp(row["created_at"], "created_at"):
        raise CheckFailure("command completed_at precedes created_at")
    return row


def assert_pending_command_row(
    row: dict[str, object],
    *,
    context: str,
    action: str,
    key: str,
    digest: str,
) -> None:
    if set(row) != set(COMMAND_COLUMNS):
        raise CheckFailure("pending command row columns are unexpected")
    assert_no_secret_fields(row, "command row")
    if (
        row.get("context_ref") != context
        or row.get("action") != action
        or row.get("operation_key") != key
        or row.get("request_digest") != digest
    ):
        raise CheckFailure("pending command row binding fields do not match")
    if row.get("status") != "pending":
        raise CheckFailure("seeded command row is not pending")
    for field in (
        "outcome_account",
        "outcome_channel",
        "outcome_session",
        "outcome_expires_at",
        "completed_at",
    ):
        if row.get(field) is not None:
            raise CheckFailure("pending command row has outcome fields")
    if not isinstance(row.get("created_at"), str):
        raise CheckFailure("pending command row timestamp is invalid")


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
    raise CheckFailure("lock contention was not observed")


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


def commit_command_exchange(
    cid: str,
    schema: str,
    *,
    context: str,
    challenge_id: uuid.UUID,
    key: str,
    digest: str,
    action: str = IDENTITY_EXCHANGE,
    subject: str = ALICE,
    provider: str = PROVIDER,
) -> tuple[int, dict[str, object]]:
    session = PsqlSession(cid, f"lumio-{schema}")
    try:
        session.send("BEGIN")
        command_id = assert_claimed(
            session.json_query(
                claim_sql(schema, context, action, key, digest)
            )
        )
        created = session.json_query(
            exchange_sql(
                schema,
                challenge_id,
                context=context,
                provider=provider,
                subject=subject,
            )
        )
        account_id = assert_created(created)
        assert_completed(
            session.json_query(
                complete_sql(
                    schema,
                    command_id,
                    account_id,
                    int(created["channel_id"]),
                    int(created["session_id"]),
                )
            )
        )
        session.send("COMMIT")
        return command_id, created
    finally:
        session.close()


def require_positive_id(value: object, label: str) -> int:
    if (
        not isinstance(value, int)
        or isinstance(value, bool)
        or value <= 0
    ):
        raise CheckFailure(f"{label} is invalid")
    return value


def issue_session_sql(
    schema: str, account_id: int, ttl_seconds: int = 3600
) -> str:
    account_id = require_positive_id(account_id, "account id")
    if (
        not isinstance(ttl_seconds, int)
        or isinstance(ttl_seconds, bool)
        or not -3600 <= ttl_seconds <= 86400
    ):
        raise CheckFailure("session TTL is out of range")
    return (
        f"SELECT {schema}.issue_account_session("
        f"{account_id}, {ttl_seconds});"
    )


def resolve_session_sql(schema: str, session_id: int) -> str:
    session_id = require_positive_id(session_id, "session id")
    return f"SELECT {schema}.resolve_account_session({session_id});"


def end_session_sql(schema: str, session_id: int) -> str:
    session_id = require_positive_id(session_id, "session id")
    return f"SELECT {schema}.end_session({session_id});"


def revoke_all_sessions_sql(
    schema: str, session_id: int, recent_auth: bool | None
) -> str:
    session_id = require_positive_id(session_id, "session id")
    if recent_auth is None:
        recent_sql = "NULL"
    elif recent_auth is True:
        recent_sql = "TRUE"
    elif recent_auth is False:
        recent_sql = "FALSE"
    else:
        raise CheckFailure("recent authentication flag is invalid")
    return (
        f"SELECT {schema}.revoke_all_sessions("
        f"{session_id}, {recent_sql});"
    )


def finish_recovery_sql(
    schema: str,
    challenge_id: uuid.UUID,
    context: str | None,
    subject: str | None,
) -> str:
    return (
        f"SELECT {schema}.finish_recovery("
        f"{uuid_lit(challenge_id)}, {sql_literal(context)}, "
        f"{sql_literal(subject)});"
    )


def exchange_signin_sql(
    schema: str,
    challenge_id: uuid.UUID,
    context: str | None,
    subject: str | None,
) -> str:
    return (
        f"SELECT {schema}.exchange_signin("
        f"{uuid_lit(challenge_id)}, {sql_literal(context)}, "
        f"{sql_literal(subject)});"
    )


def seed_account_challenge(
    cid: str,
    schema: str,
    challenge_id: uuid.UUID,
    *,
    purpose: str = "recovery",
    context: str = RECOVERY_CONTEXT,
    subject: str = ALICE,
    account_id: int,
    observed_generation: int,
    ttl_seconds: int = 600,
) -> None:
    if purpose not in ("signin", "recovery"):
        raise CheckFailure("account challenge purpose is invalid")
    account_id = require_positive_id(account_id, "account id")
    observed_generation = require_positive_id(
        observed_generation, "observed generation"
    )
    if (
        not isinstance(ttl_seconds, int)
        or isinstance(ttl_seconds, bool)
        or not -3600 <= ttl_seconds <= 86400
    ):
        raise CheckFailure("account challenge TTL is out of range")
    lines = run_psql_ok(
        cid,
        f"SELECT {schema}.seed_account_challenge("
        f"{uuid_lit(challenge_id)}, {sql_str(purpose)}, "
        f"{sql_str(context)}, {sql_str(subject)}, "
        f"{account_id}, {observed_generation}, {ttl_seconds});",
    )
    if not lines:
        raise CheckFailure("account challenge seed returned no value")


def call_json(
    cid: str, sql: str, label: str = "function"
) -> dict[str, object]:
    return parse_json_object(run_psql_ok(cid, sql), label)


def assert_denied_generic(result: dict[str, object], label: str) -> None:
    assert_no_secret_fields(result, label)
    if result != {"outcome": "denied", "code": "authentication_required"}:
        raise CheckFailure(
            f"expected {label} denied authentication_required"
        )


def assert_denied_forbidden(result: dict[str, object], label: str) -> None:
    assert_no_secret_fields(result, label)
    if result != {"outcome": "denied", "code": "forbidden"}:
        raise CheckFailure(f"expected {label} denied forbidden")


def assert_unavailable(result: dict[str, object], label: str) -> None:
    assert_no_secret_fields(result, label)
    if result != {
        "outcome": "unavailable",
        "code": "temporarily_unavailable",
    }:
        raise CheckFailure(
            f"expected {label} unavailable temporarily_unavailable"
        )


def assert_issued(result: dict[str, object], generation: int) -> int:
    assert_no_secret_fields(result, "issued session")
    expected_keys = {
        "outcome",
        "session_id",
        "generation",
        "expires_at",
    }
    if set(result) != expected_keys or result.get("outcome") != "issued":
        raise CheckFailure("issued session result has unexpected shape")
    session_id = result.get("session_id")
    if (
        not isinstance(session_id, int)
        or isinstance(session_id, bool)
        or session_id <= 0
    ):
        raise CheckFailure("issued session identifier is invalid")
    actual_generation = result.get("generation")
    if (
        not isinstance(actual_generation, int)
        or isinstance(actual_generation, bool)
        or actual_generation != generation
    ):
        raise CheckFailure("issued session generation does not match")
    expires_at = result.get("expires_at")
    if not isinstance(expires_at, str):
        raise CheckFailure("issued session expiry is invalid")
    normalize_timestamp(expires_at, "issued expires_at")
    return session_id


def assert_authenticated(result: dict[str, object], generation: int) -> int:
    assert_no_secret_fields(result, "authenticated session")
    expected_keys = {
        "outcome",
        "session_id",
        "generation",
        "expires_at",
    }
    if set(result) != expected_keys or result.get("outcome") != "authenticated":
        raise CheckFailure(
            "authenticated session result has unexpected shape"
        )
    session_id = result.get("session_id")
    if (
        not isinstance(session_id, int)
        or isinstance(session_id, bool)
        or session_id <= 0
    ):
        raise CheckFailure("authenticated session identifier is invalid")
    actual_generation = result.get("generation")
    if (
        not isinstance(actual_generation, int)
        or isinstance(actual_generation, bool)
        or actual_generation != generation
    ):
        raise CheckFailure(
            "authenticated session generation does not match"
        )
    expires_at = result.get("expires_at")
    if not isinstance(expires_at, str):
        raise CheckFailure("authenticated session expiry is invalid")
    normalize_timestamp(expires_at, "authenticated expires_at")
    return session_id


def assert_allowed(
    result: dict[str, object], account_id: int, generation: int
) -> None:
    assert_no_secret_fields(result, "resolved session")
    if set(result) != {"outcome", "account_id", "generation"}:
        raise CheckFailure("resolved session result has unexpected shape")
    if result.get("outcome") != "allowed":
        raise CheckFailure("expected allowed session result")
    for field, expected in (
        ("account_id", account_id),
        ("generation", generation),
    ):
        value = result.get(field)
        if (
            not isinstance(value, int)
            or isinstance(value, bool)
            or value != expected
        ):
            raise CheckFailure("resolved session has an invalid field")


def assert_closed(result: dict[str, object], label: str) -> None:
    assert_no_secret_fields(result, label)
    if result != {"outcome": "closed"}:
        raise CheckFailure(f"expected {label} closed")


def assert_reauthenticate(result: dict[str, object]) -> None:
    assert_no_secret_fields(result, "recovery result")
    if result != {"outcome": "reauthenticate"}:
        raise CheckFailure("expected recovery reauthenticate")


def identity_snapshot(
    cid: str, schema: str
) -> tuple[list[str], list[str], list[str]]:
    accounts = run_psql_ok(
        cid,
        f"SELECT to_jsonb(a)::text FROM {schema}.account a ORDER BY a.id;",
    )
    sessions = run_psql_ok(
        cid,
        "SELECT to_jsonb(s)::text"
        f" FROM {schema}.account_session s ORDER BY s.id;",
    )
    challenges = run_psql_ok(
        cid,
        "SELECT to_jsonb(c)::text"
        f" FROM {schema}.account_challenge c ORDER BY c.id;",
    )
    return accounts, sessions, challenges


def assert_generic_denied_no_change(
    cid: str, schema: str, sql: str, label: str
) -> None:
    before = identity_snapshot(cid, schema)
    result = call_json(cid, sql, label)
    assert_denied_generic(result, label)
    if identity_snapshot(cid, schema) != before:
        raise CheckFailure(f"{label} denial changed fixture state")


def assert_forbidden_no_change(
    cid: str, schema: str, sql: str, label: str
) -> None:
    before = identity_snapshot(cid, schema)
    result = call_json(cid, sql, label)
    assert_denied_forbidden(result, label)
    if identity_snapshot(cid, schema) != before:
        raise CheckFailure(f"{label} denial changed fixture state")


def assert_unavailable_no_change(
    cid: str, schema: str, sql: str, label: str
) -> None:
    before = identity_snapshot(cid, schema)
    result = call_json(cid, sql, label)
    assert_unavailable(result, label)
    if identity_snapshot(cid, schema) != before:
        raise CheckFailure(f"{label} outage changed fixture state")


def account_row(
    cid: str, schema: str, account_id: int
) -> dict[str, object]:
    account_id = require_positive_id(account_id, "account id")
    lines = run_psql_ok(
        cid,
        "SELECT to_jsonb(a)::text"
        f" FROM {schema}.account a WHERE a.id = {account_id};",
    )
    if len(lines) != 1:
        raise CheckFailure("account row is missing or ambiguous")
    row = parse_json_object(lines, "account row")
    assert_no_secret_fields(row, "account row")
    return row


def session_row(
    cid: str, schema: str, session_id: int
) -> dict[str, object]:
    session_id = require_positive_id(session_id, "session id")
    lines = run_psql_ok(
        cid,
        "SELECT to_jsonb(s)::text"
        f" FROM {schema}.account_session s WHERE s.id = {session_id};",
    )
    if len(lines) != 1:
        raise CheckFailure("session row is missing or ambiguous")
    row = parse_json_object(lines, "session row")
    assert_no_secret_fields(row, "session row")
    return row


def account_challenge_row(
    cid: str, schema: str, challenge_id: uuid.UUID
) -> dict[str, object]:
    lines = run_psql_ok(
        cid,
        "SELECT to_jsonb(c)::text"
        f" FROM {schema}.account_challenge c"
        f" WHERE c.id = {uuid_lit(challenge_id)};",
    )
    if len(lines) != 1:
        raise CheckFailure("account challenge row is missing or ambiguous")
    row = parse_json_object(lines, "account challenge row")
    assert_no_secret_fields(row, "account challenge row")
    return row


def account_generation(cid: str, schema: str, account_id: int) -> int:
    value = account_row(cid, schema, account_id).get("session_generation")
    if (
        not isinstance(value, int)
        or isinstance(value, bool)
        or value <= 0
    ):
        raise CheckFailure("account session generation is invalid")
    return value


def account_challenge_consumed(
    cid: str, schema: str, challenge_id: uuid.UUID
) -> bool:
    lines = run_psql_ok(
        cid,
        "SELECT CASE WHEN consumed_at IS NOT NULL THEN 't' ELSE 'f' END"
        f" FROM {schema}.account_challenge"
        f" WHERE id = {uuid_lit(challenge_id)};",
    )
    if not lines:
        raise CheckFailure("account challenge row is missing")
    return lines[-1] == "t"


def account_challenge_consumed_before_expiry(
    cid: str, schema: str, challenge_id: uuid.UUID
) -> bool:
    lines = run_psql_ok(
        cid,
        "SELECT CASE WHEN consumed_at IS NOT NULL"
        " AND consumed_at < expires_at THEN 't' ELSE 'f' END"
        f" FROM {schema}.account_challenge"
        f" WHERE id = {uuid_lit(challenge_id)};",
    )
    if not lines:
        raise CheckFailure("account challenge row is missing")
    return lines[-1] == "t"


def active_session_count(
    cid: str, schema: str, account_id: int | None = None
) -> int:
    where = ""
    if account_id is not None:
        where = (
            " AND a.id = "
            + str(require_positive_id(account_id, "account id"))
        )
    lines = run_psql_ok(
        cid,
        f"""
SELECT count(*)::text
FROM {schema}.account_session s
JOIN {schema}.account a ON a.id = s.account_id
WHERE s.revoked_at IS NULL
  AND s.expires_at > clock_timestamp()
  AND a.status = 'active'
  AND s.generation = a.session_generation{where};
""",
    )
    if not lines:
        raise CheckFailure("active session count returned no value")
    try:
        return int(lines[-1])
    except ValueError:
        raise CheckFailure("active session count is not an integer") from None


def create_account_with_session(
    cid: str, schema: str, subject: str
) -> tuple[int, int]:
    challenge = uuid.uuid4()
    seed_challenge(cid, schema, challenge, subject=subject)
    created = exchange(cid, schema, challenge, subject=subject)
    account_id = assert_created(created)
    session_id = require_positive_id(
        int(created["session_id"]), "session id"
    )
    return account_id, session_id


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


def case_command_contract(cid: str, schema: str) -> None:
    probe_challenge = uuid.uuid4()
    proof_one = "synthetic-proof-0001"
    digest_one = canonical_digest(
        context=CONTEXT,
        action=IDENTITY_EXCHANGE,
        challenge_id=probe_challenge,
        proof=proof_one,
        provider=PROVIDER,
        subject=ALICE,
    )
    if not DIGEST_RE.fullmatch(digest_one):
        raise CheckFailure("canonical digest is not 64 lowercase hex")
    for label, changed_kwargs in (
        ("proof", {"proof": "synthetic-proof-0002"}),
        ("action", {"action": REGISTRATION_START}),
        ("context", {"context": OTHER_CONTEXT}),
        ("provider", {"provider": "google"}),
        ("subject", {"subject": BOB}),
        (
            "challenge",
            {"challenge_id": uuid.uuid4()},
        ),
    ):
        changed = canonical_digest(
            context=changed_kwargs.get("context", CONTEXT),
            action=changed_kwargs.get("action", IDENTITY_EXCHANGE),
            challenge_id=changed_kwargs.get(
                "challenge_id", probe_challenge
            ),
            proof=changed_kwargs.get("proof", proof_one),
            provider=changed_kwargs.get("provider", PROVIDER),
            subject=changed_kwargs.get("subject", ALICE),
        )
        if changed == digest_one:
            raise CheckFailure(
                f"canonical digest ignores changed {label}"
            )

    app = f"lumio-{schema}"
    seed_context(cid, schema, CONTEXT)
    seed_context(cid, schema, EXPIRED_CONTEXT, ttl_seconds=-1)
    seed_context(cid, schema, REVOKED_CONTEXT)
    revoke_context(cid, schema, REVOKED_CONTEXT)

    key_valid = str(uuid.uuid4())
    malformed = (
        (CONTEXT, IDENTITY_EXCHANGE, "not-a-uuid", digest_one),
        (
            CONTEXT,
            IDENTITY_EXCHANGE,
            "AAAAAAAA-AAAA-4AAA-8AAA-AAAAAAAAAAAA",
            digest_one,
        ),
        (CONTEXT, IDENTITY_EXCHANGE, None, digest_one),
        (CONTEXT, "session.end", key_valid, digest_one),
        (CONTEXT, None, key_valid, digest_one),
        (CONTEXT, IDENTITY_EXCHANGE, key_valid, "A" * 64),
        (CONTEXT, IDENTITY_EXCHANGE, key_valid, "0" * 63),
        (CONTEXT, IDENTITY_EXCHANGE, key_valid, None),
    )
    session = PsqlSession(cid, app)
    try:
        session.send("BEGIN")
        for context, action, key, digest in malformed:
            result = session.json_query(
                claim_sql(schema, context, action, key, digest)
            )
            assert_command_denied(result, "invalid_request")
            assert_no_secret_fields(result, "malformed claim")
        if (
            session.scalar(
                f"SELECT count(*)::text FROM {schema}.command_identity;"
            )
            != "0"
        ):
            raise CheckFailure("malformed claims left command rows")
        session.send("ROLLBACK")
    finally:
        session.close()
    if command_rows(cid, schema):
        raise CheckFailure("malformed claims committed command rows")

    session = PsqlSession(cid, app)
    try:
        session.send("BEGIN")
        for context in (UNKNOWN_CONTEXT, EXPIRED_CONTEXT, REVOKED_CONTEXT):
            result = session.json_query(
                claim_sql(
                    schema,
                    context,
                    IDENTITY_EXCHANGE,
                    str(uuid.uuid4()),
                    digest_one,
                )
            )
            assert_command_denied(result, "authentication_required")
            assert_no_secret_fields(result, "context denial")
        if (
            session.scalar(
                f"SELECT count(*)::text FROM {schema}.command_identity;"
            )
            != "0"
        ):
            raise CheckFailure("context denials left command rows")
        session.send("ROLLBACK")
    finally:
        session.close()
    if command_rows(cid, schema):
        raise CheckFailure("context denials committed command rows")
    assert_counts(
        cid, schema, expected_counts(challenges=0, consumed=0, account=False)
    )

    seed_context(cid, schema, OTHER_CONTEXT)
    scope_key = str(uuid.uuid4())
    scope_challenge = uuid.uuid4()
    scope_claims = (
        (
            CONTEXT,
            IDENTITY_EXCHANGE,
            canonical_digest(
                context=CONTEXT,
                action=IDENTITY_EXCHANGE,
                challenge_id=scope_challenge,
                proof="synthetic-proof-scope-a",
                provider=PROVIDER,
                subject=ALICE,
            ),
        ),
        (
            OTHER_CONTEXT,
            IDENTITY_EXCHANGE,
            canonical_digest(
                context=OTHER_CONTEXT,
                action=IDENTITY_EXCHANGE,
                challenge_id=scope_challenge,
                proof="synthetic-proof-scope-b",
                provider=PROVIDER,
                subject=ALICE,
            ),
        ),
        (
            CONTEXT,
            REGISTRATION_START,
            canonical_digest(
                context=CONTEXT,
                action=REGISTRATION_START,
                challenge_id=scope_challenge,
                proof="synthetic-proof-scope-c",
                provider=PROVIDER,
                subject=ALICE,
            ),
        ),
    )
    session = PsqlSession(cid, app)
    try:
        session.send("BEGIN")
        scope_ids = set()
        for context, action, digest in scope_claims:
            command_id = assert_claimed(
                session.json_query(
                    claim_sql(schema, context, action, scope_key, digest)
                )
            )
            if command_id in scope_ids:
                raise CheckFailure(
                    "independent command scopes reused a command id"
                )
            scope_ids.add(command_id)
        scope_lines = session.send(
            f"SELECT to_jsonb(c)::text FROM {schema}.command_identity c"
            " ORDER BY c.id;"
        )
        scope_rows = [
            parse_json_object([line], "scope command row")
            for line in scope_lines
        ]
        if len(scope_rows) != len(scope_claims):
            raise CheckFailure("scope claims did not create distinct rows")
        expected_triples = {
            (context, action, scope_key)
            for context, action, _ in scope_claims
        }
        actual_triples = {
            (
                str(row.get("context_ref")),
                str(row.get("action")),
                str(row.get("operation_key")),
            )
            for row in scope_rows
        }
        if actual_triples != expected_triples:
            raise CheckFailure("scope command rows do not match bindings")
        for row in scope_rows:
            if row.get("status") != "pending":
                raise CheckFailure("scope claim row is not pending")
            for field in (
                "outcome_account",
                "outcome_channel",
                "outcome_session",
                "outcome_expires_at",
                "completed_at",
            ):
                if row.get(field) is not None:
                    raise CheckFailure(
                        "scope claim row has outcome fields"
                    )
        session.send("ROLLBACK")
    finally:
        session.close()
    if command_rows(cid, schema):
        raise CheckFailure("scope setup was not rolled back")
    assert_counts(
        cid, schema, expected_counts(challenges=0, consumed=0, account=False)
    )

    main_challenge = uuid.uuid4()
    seed_challenge(
        cid, schema, main_challenge, context=CONTEXT, subject=ALICE
    )
    main_key = str(uuid.uuid4())
    proof_main = "synthetic-proof-0001"
    proof_changed = "synthetic-proof-0002"
    digest_main = canonical_digest(
        context=CONTEXT,
        action=IDENTITY_EXCHANGE,
        challenge_id=main_challenge,
        proof=proof_main,
        provider=PROVIDER,
        subject=ALICE,
    )
    digest_changed = canonical_digest(
        context=CONTEXT,
        action=IDENTITY_EXCHANGE,
        challenge_id=main_challenge,
        proof=proof_changed,
        provider=PROVIDER,
        subject=ALICE,
    )
    if digest_main == digest_changed:
        raise CheckFailure("changed proof did not change canonical digest")

    session = PsqlSession(cid, app)
    try:
        session.send("BEGIN")
        main_command_id = assert_claimed(
            session.json_query(
                claim_sql(
                    schema,
                    CONTEXT,
                    IDENTITY_EXCHANGE,
                    main_key,
                    digest_main,
                )
            )
        )
        created = session.json_query(
            exchange_sql(
                schema, main_challenge, context=CONTEXT, subject=ALICE
            )
        )
        account_id = assert_created(created)
        channel_id = int(created["channel_id"])
        session_id = int(created["session_id"])
        bogus = 1_000_000
        for bad_account, bad_channel, bad_session in (
            (account_id + bogus, channel_id, session_id),
            (account_id, channel_id + bogus, session_id),
            (account_id, channel_id, session_id + bogus),
        ):
            assert_invalid_state(
                session.json_query(
                    complete_sql(
                        schema,
                        main_command_id,
                        bad_account,
                        bad_channel,
                        bad_session,
                    )
                )
            )
            pending_row = parse_json_object(
                session.send(
                    f"SELECT to_jsonb(c)::text FROM {schema}.command_identity"
                    f" c WHERE c.id = {main_command_id};"
                ),
                "pending command row",
            )
            if pending_row.get("status") != "pending":
                raise CheckFailure(
                    "invalid complete_command changed status"
                )
            for field in (
                "outcome_account",
                "outcome_channel",
                "outcome_session",
                "outcome_expires_at",
                "completed_at",
            ):
                if pending_row.get(field) is not None:
                    raise CheckFailure(
                        "invalid complete_command partially updated"
                    )
        assert_completed(
            session.json_query(
                complete_sql(
                    schema,
                    main_command_id,
                    account_id,
                    channel_id,
                    session_id,
                )
            )
        )
        assert_invalid_state(
            session.json_query(
                complete_sql(
                    schema,
                    main_command_id,
                    account_id,
                    channel_id,
                    session_id,
                )
            )
        )
        session.send("COMMIT")
    finally:
        session.close()

    assert_committed_graph(cid, schema, created)
    assert_counts(
        cid, schema, expected_counts(challenges=1, consumed=1, account=True)
    )
    if not challenge_consumed(cid, schema, main_challenge):
        raise CheckFailure("command exchange did not consume the challenge")
    if not challenge_consumed_before_expiry(
        cid, schema, main_challenge
    ):
        raise CheckFailure("challenge consumption is not before expiry")
    main_row = assert_completed_command_row(
        cid,
        schema,
        main_command_id,
        context=CONTEXT,
        action=IDENTITY_EXCHANGE,
        key=main_key,
        digest=digest_main,
        account_id=account_id,
        channel_id=channel_id,
        session_id=session_id,
    )
    if len(command_rows(cid, schema)) != 1:
        raise CheckFailure("first command did not leave one command row")

    session = PsqlSession(cid, app)
    try:
        session.send("BEGIN")
        replay = session.json_query(
            claim_sql(
                schema,
                CONTEXT,
                IDENTITY_EXCHANGE,
                main_key,
                digest_main,
            )
        )
        assert_no_secret_fields(replay, "replayed result")
        replay_expiry = assert_replay_result(
            replay, account_id, channel_id, session_id
        )
        if normalize_timestamp(
            replay_expiry, "replayed expires_at"
        ) != normalize_timestamp(
            main_row["outcome_expires_at"], "command expiry"
        ):
            raise CheckFailure(
                "replayed expiry does not match completed command"
            )
        session.send("COMMIT")
    finally:
        session.close()
    assert_counts(
        cid, schema, expected_counts(challenges=1, consumed=1, account=True)
    )
    if not challenge_consumed(cid, schema, main_challenge):
        raise CheckFailure("replay changed challenge consumption")
    if command_row(cid, schema, main_command_id) != main_row:
        raise CheckFailure("replay changed the command row")
    if len(command_rows(cid, schema)) != 1:
        raise CheckFailure("replay created another command row")

    session = PsqlSession(cid, app)
    try:
        session.send("BEGIN")
        conflict = session.json_query(
            claim_sql(
                schema,
                CONTEXT,
                IDENTITY_EXCHANGE,
                main_key,
                digest_changed,
            )
        )
        assert_conflict_result(conflict)
        assert_no_secret_fields(conflict, "command conflict")
        if (
            session.scalar(
                f"SELECT count(*)::text FROM {schema}.command_identity;"
            )
            != "1"
        ):
            raise CheckFailure("command conflict changed command rows")
        session.send("ROLLBACK")
    finally:
        session.close()
    assert_counts(
        cid, schema, expected_counts(challenges=1, consumed=1, account=True)
    )
    if command_row(cid, schema, main_command_id) != main_row:
        raise CheckFailure("command conflict changed the completed row")
    if len(command_rows(cid, schema)) != 1:
        raise CheckFailure("command conflict created another row")

    pending_challenge = uuid.uuid4()
    pending_key = str(uuid.uuid4())
    pending_digest = canonical_digest(
        context=CONTEXT,
        action=IDENTITY_EXCHANGE,
        challenge_id=pending_challenge,
        proof="synthetic-proof-pending",
        provider=PROVIDER,
        subject=ALICE,
    )
    pending_digest_changed = canonical_digest(
        context=CONTEXT,
        action=IDENTITY_EXCHANGE,
        challenge_id=pending_challenge,
        proof="synthetic-proof-pending-changed",
        provider=PROVIDER,
        subject=ALICE,
    )
    if pending_digest == pending_digest_changed:
        raise CheckFailure("pending digest did not change with proof")
    pending_id = insert_pending_command(
        cid,
        schema,
        context=CONTEXT,
        action=IDENTITY_EXCHANGE,
        key=pending_key,
        digest=pending_digest,
    )
    session = PsqlSession(cid, app)
    try:
        session.send("BEGIN")
        pending_result = session.json_query(
            claim_sql(
                schema,
                CONTEXT,
                IDENTITY_EXCHANGE,
                pending_key,
                pending_digest,
            )
        )
        assert_pending_result(pending_result)
        assert_no_secret_fields(pending_result, "pending result")
        pending_conflict = session.json_query(
            claim_sql(
                schema,
                CONTEXT,
                IDENTITY_EXCHANGE,
                pending_key,
                pending_digest_changed,
            )
        )
        assert_conflict_result(pending_conflict)
        if (
            session.scalar(
                f"SELECT count(*)::text FROM {schema}.command_identity;"
            )
            != "2"
        ):
            raise CheckFailure("pending claim changed command rows")
        session.send("ROLLBACK")
    finally:
        session.close()

    assert_counts(
        cid, schema, expected_counts(challenges=1, consumed=1, account=True)
    )
    if not challenge_consumed(cid, schema, main_challenge):
        raise CheckFailure("pending check changed challenge state")
    if command_row(cid, schema, main_command_id) != main_row:
        raise CheckFailure("pending check changed completed row")
    rows = command_rows(cid, schema)
    if len(rows) != 2:
        raise CheckFailure("pending check changed command row count")
    assert_pending_command_row(
        command_row(cid, schema, pending_id),
        context=CONTEXT,
        action=IDENTITY_EXCHANGE,
        key=pending_key,
        digest=pending_digest,
    )
    for row in rows:
        assert_no_secret_fields(row, "command row")


def case_race_command_duplicate(cid: str, schema: str) -> None:
    seed_context(cid, schema, CONTEXT)
    challenge = uuid.uuid4()
    seed_challenge(cid, schema, challenge, context=CONTEXT, subject=ALICE)
    key = str(uuid.uuid4())
    digest = canonical_digest(
        context=CONTEXT,
        action=IDENTITY_EXCHANGE,
        challenge_id=challenge,
        proof="synthetic-proof-race-duplicate",
        provider=PROVIDER,
        subject=ALICE,
    )
    app = f"lumio-{schema}"
    first = PsqlSession(cid, app)
    second = PsqlSession(cid, app)
    try:
        first.send("BEGIN")
        first_pid = int(first.scalar("SELECT pg_backend_pid();"))
        command_id = assert_claimed(
            first.json_query(
                claim_sql(
                    schema, CONTEXT, IDENTITY_EXCHANGE, key, digest
                )
            )
        )
        created = first.json_query(
            exchange_sql(
                schema, challenge, context=CONTEXT, subject=ALICE
            )
        )
        account_id = assert_created(created)
        channel_id = int(created["channel_id"])
        session_id = int(created["session_id"])
        assert_completed(
            first.json_query(
                complete_sql(
                    schema,
                    command_id,
                    account_id,
                    channel_id,
                    session_id,
                )
            )
        )

        second.send("BEGIN")
        second_pid = int(second.scalar("SELECT pg_backend_pid();"))
        marker = second.send_async(
            claim_sql(schema, CONTEXT, IDENTITY_EXCHANGE, key, digest)
        )
        wait_blocked(cid, second_pid, first_pid)

        first.send("COMMIT")
        replay = second.await_json(marker)
        assert_no_secret_fields(replay, "duplicate race replay")
        replay_expiry = assert_replay_result(
            replay, account_id, channel_id, session_id
        )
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
    rows = command_rows(cid, schema)
    if len(rows) != 1:
        raise CheckFailure("duplicate race left unexpected command rows")
    row = assert_completed_command_row(
        cid,
        schema,
        command_id,
        context=CONTEXT,
        action=IDENTITY_EXCHANGE,
        key=key,
        digest=digest,
        account_id=account_id,
        channel_id=channel_id,
        session_id=session_id,
    )
    if normalize_timestamp(
        replay_expiry, "replayed expires_at"
    ) != normalize_timestamp(
        row["outcome_expires_at"], "command expiry"
    ):
        raise CheckFailure("race replay expiry does not match row")


def case_race_command_conflict(cid: str, schema: str) -> None:
    seed_context(cid, schema, CONTEXT)
    challenge = uuid.uuid4()
    seed_challenge(cid, schema, challenge, context=CONTEXT, subject=ALICE)
    key = str(uuid.uuid4())
    digest_a = canonical_digest(
        context=CONTEXT,
        action=IDENTITY_EXCHANGE,
        challenge_id=challenge,
        proof="synthetic-proof-race-conflict-a",
        provider=PROVIDER,
        subject=ALICE,
    )
    digest_b = canonical_digest(
        context=CONTEXT,
        action=IDENTITY_EXCHANGE,
        challenge_id=challenge,
        proof="synthetic-proof-race-conflict-b",
        provider=PROVIDER,
        subject=ALICE,
    )
    if digest_a == digest_b:
        raise CheckFailure("changed proof did not change digest")
    app = f"lumio-{schema}"
    first = PsqlSession(cid, app)
    second = PsqlSession(cid, app)
    try:
        first.send("BEGIN")
        first_pid = int(first.scalar("SELECT pg_backend_pid();"))
        command_id = assert_claimed(
            first.json_query(
                claim_sql(
                    schema,
                    CONTEXT,
                    IDENTITY_EXCHANGE,
                    key,
                    digest_a,
                )
            )
        )
        created = first.json_query(
            exchange_sql(
                schema, challenge, context=CONTEXT, subject=ALICE
            )
        )
        account_id = assert_created(created)
        channel_id = int(created["channel_id"])
        session_id = int(created["session_id"])
        assert_completed(
            first.json_query(
                complete_sql(
                    schema,
                    command_id,
                    account_id,
                    channel_id,
                    session_id,
                )
            )
        )

        second.send("BEGIN")
        second_pid = int(second.scalar("SELECT pg_backend_pid();"))
        marker = second.send_async(
            claim_sql(
                schema,
                CONTEXT,
                IDENTITY_EXCHANGE,
                key,
                digest_b,
            )
        )
        wait_blocked(cid, second_pid, first_pid)

        first.send("COMMIT")
        conflict = second.await_json(marker)
        assert_conflict_result(conflict)
        assert_no_secret_fields(conflict, "conflict race result")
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
    rows = command_rows(cid, schema)
    if len(rows) != 1:
        raise CheckFailure("conflict race changed command rows")
    assert_completed_command_row(
        cid,
        schema,
        command_id,
        context=CONTEXT,
        action=IDENTITY_EXCHANGE,
        key=key,
        digest=digest_a,
        account_id=account_id,
        channel_id=channel_id,
        session_id=session_id,
    )


def case_command_rollback_release(cid: str, schema: str) -> None:
    seed_context(cid, schema, CONTEXT)
    challenge = uuid.uuid4()
    seed_challenge(cid, schema, challenge, context=CONTEXT, subject=ALICE)
    key = str(uuid.uuid4())
    digest = canonical_digest(
        context=CONTEXT,
        action=IDENTITY_EXCHANGE,
        challenge_id=challenge,
        proof="synthetic-proof-rollback-release",
        provider=PROVIDER,
        subject=ALICE,
    )
    app = f"lumio-{schema}"
    first = PsqlSession(cid, app)
    second = PsqlSession(cid, app)
    try:
        first.send("BEGIN")
        first_pid = int(first.scalar("SELECT pg_backend_pid();"))
        assert_claimed(
            first.json_query(
                claim_sql(
                    schema, CONTEXT, IDENTITY_EXCHANGE, key, digest
                )
            )
        )
        abandoned = first.json_query(
            exchange_sql(
                schema, challenge, context=CONTEXT, subject=ALICE
            )
        )
        abandoned_account = assert_created(abandoned)

        second.send("BEGIN")
        second_pid = int(second.scalar("SELECT pg_backend_pid();"))
        marker = second.send_async(
            claim_sql(schema, CONTEXT, IDENTITY_EXCHANGE, key, digest)
        )
        wait_blocked(cid, second_pid, first_pid)

        first.send("ROLLBACK")
        claimed_b = second.await_json(marker)
        command_b = assert_claimed(claimed_b)
        created_b = second.json_query(
            exchange_sql(
                schema, challenge, context=CONTEXT, subject=ALICE
            )
        )
        account_b = assert_created(created_b)
        channel_b = int(created_b["channel_id"])
        session_b = int(created_b["session_id"])
        assert_completed(
            second.json_query(
                complete_sql(
                    schema, command_b, account_b, channel_b, session_b
                )
            )
        )
        second.send("COMMIT")
    finally:
        first.close()
        second.close()

    assert_counts(
        cid, schema, expected_counts(challenges=1, consumed=1, account=True)
    )
    assert_committed_graph(cid, schema, created_b)
    if not challenge_consumed(cid, schema, challenge):
        raise CheckFailure("rollback contender did not consume challenge")
    if account_exists(cid, schema, abandoned_account):
        raise CheckFailure("rolled-back account left a residual row")
    if identity_account(cid, schema, ALICE) != account_b:
        raise CheckFailure("identity points to the wrong account")
    rows = command_rows(cid, schema)
    if len(rows) != 1:
        raise CheckFailure("rollback release left extra command rows")
    assert_completed_command_row(
        cid,
        schema,
        command_b,
        context=CONTEXT,
        action=IDENTITY_EXCHANGE,
        key=key,
        digest=digest,
        account_id=account_b,
        channel_id=channel_b,
        session_id=session_b,
    )


def case_command_injected_failure_retry(cid: str, schema: str) -> None:
    seed_context(cid, schema, CONTEXT)
    challenge = uuid.uuid4()
    seed_challenge(cid, schema, challenge, context=CONTEXT, subject=ALICE)
    key = str(uuid.uuid4())
    digest = canonical_digest(
        context=CONTEXT,
        action=IDENTITY_EXCHANGE,
        challenge_id=challenge,
        proof="synthetic-proof-injected-retry",
        provider=PROVIDER,
        subject=ALICE,
    )
    app = f"lumio-{schema}"

    fault_script = (
        "BEGIN;\n"
        "DO $do$\n"
        "DECLARE v_result jsonb;\n"
        "BEGIN\n"
        f"    v_result := {schema}.claim_command("
        f"{sql_str(CONTEXT)}, {sql_str(IDENTITY_EXCHANGE)}, "
        f"{sql_str(key)}, {sql_str(digest)});\n"
        "    IF v_result->>'outcome' IS DISTINCT FROM 'claimed' THEN\n"
        "        RAISE EXCEPTION 'command claim failed before injected fault';\n"
        "    END IF;\n"
        f"    PERFORM {schema}.exchange_registration("
        f"{uuid_lit(challenge)}, {sql_str(CONTEXT)}, "
        f"{sql_str(PROVIDER)}, {sql_str(ALICE)}, {sql_str('account')});\n"
        "END\n"
        "$do$;\n"
        "ROLLBACK;"
    )
    process = run_psql(cid, fault_script, check=False)
    if process.returncode == 0:
        raise CheckFailure("fault stage account did not abort transaction")
    if "injected failure after account" not in (
        process.stderr + process.stdout
    ):
        raise CheckFailure(
            "fault stage account did not report its message"
        )
    assert_counts(
        cid, schema, expected_counts(challenges=1, consumed=0, account=False)
    )
    if challenge_consumed(cid, schema, challenge):
        raise CheckFailure("fault injection consumed the challenge")
    if command_rows(cid, schema):
        raise CheckFailure("fault injection left a command row")

    session = PsqlSession(cid, app)
    try:
        session.send("BEGIN")
        command_id = assert_claimed(
            session.json_query(
                claim_sql(
                    schema, CONTEXT, IDENTITY_EXCHANGE, key, digest
                )
            )
        )
        created = session.json_query(
            exchange_sql(
                schema, challenge, context=CONTEXT, subject=ALICE
            )
        )
        account_id = assert_created(created)
        assert_completed(
            session.json_query(
                complete_sql(
                    schema,
                    command_id,
                    account_id,
                    int(created["channel_id"]),
                    int(created["session_id"]),
                )
            )
        )
        uncommitted = parse_json_object(
            session.send(
                f"SELECT to_jsonb(c)::text FROM {schema}.command_identity"
                f" c WHERE c.id = {command_id};"
            ),
            "uncommitted command row",
        )
        if uncommitted.get("status") != "completed":
            raise CheckFailure(
                "command was not completed before explicit rollback"
            )
        session.send("ROLLBACK")
    finally:
        session.close()
    assert_counts(
        cid, schema, expected_counts(challenges=1, consumed=0, account=False)
    )
    if challenge_consumed(cid, schema, challenge):
        raise CheckFailure("explicit rollback consumed the challenge")
    if command_rows(cid, schema):
        raise CheckFailure("explicit rollback left a command row")

    retry_command_id, created = commit_command_exchange(
        cid,
        schema,
        context=CONTEXT,
        challenge_id=challenge,
        key=key,
        digest=digest,
    )
    account_id = assert_created(created)
    channel_id = int(created["channel_id"])
    session_id = int(created["session_id"])
    assert_counts(
        cid, schema, expected_counts(challenges=1, consumed=1, account=True)
    )
    assert_committed_graph(cid, schema, created)
    if not challenge_consumed(cid, schema, challenge):
        raise CheckFailure("retry did not consume the challenge once")
    rows = command_rows(cid, schema)
    if len(rows) != 1 or rows[0].get("id") != retry_command_id:
        raise CheckFailure("retry did not leave exactly one command row")
    assert_completed_command_row(
        cid,
        schema,
        retry_command_id,
        context=CONTEXT,
        action=IDENTITY_EXCHANGE,
        key=key,
        digest=digest,
        account_id=account_id,
        channel_id=channel_id,
        session_id=session_id,
    )


def case_command_authority_revocation(cid: str, schema: str) -> None:
    seed_context(cid, schema, CONTEXT)
    challenge = uuid.uuid4()
    seed_challenge(cid, schema, challenge, context=CONTEXT, subject=ALICE)
    key = str(uuid.uuid4())
    digest = canonical_digest(
        context=CONTEXT,
        action=IDENTITY_EXCHANGE,
        challenge_id=challenge,
        proof="synthetic-proof-authority-revocation",
        provider=PROVIDER,
        subject=ALICE,
    )
    command_id, created = commit_command_exchange(
        cid,
        schema,
        context=CONTEXT,
        challenge_id=challenge,
        key=key,
        digest=digest,
    )
    account_id = assert_created(created)
    channel_id = int(created["channel_id"])
    session_id = int(created["session_id"])
    row_before = assert_completed_command_row(
        cid,
        schema,
        command_id,
        context=CONTEXT,
        action=IDENTITY_EXCHANGE,
        key=key,
        digest=digest,
        account_id=account_id,
        channel_id=channel_id,
        session_id=session_id,
    )

    revoke_context(cid, schema, CONTEXT)
    app = f"lumio-{schema}"
    session = PsqlSession(cid, app)
    try:
        session.send("BEGIN")
        denied = session.json_query(
            claim_sql(
                schema,
                CONTEXT,
                IDENTITY_EXCHANGE,
                key,
                digest,
            )
        )
        assert_command_denied(denied, "authentication_required")
        assert_no_secret_fields(denied, "revoked replay")
        if (
            session.scalar(
                f"SELECT count(*)::text FROM {schema}.command_identity;"
            )
            != "1"
        ):
            raise CheckFailure("revoked replay changed command rows")
        session.send("ROLLBACK")
    finally:
        session.close()

    seed_context(cid, schema, EXPIRED_CONTEXT, ttl_seconds=-1)
    expired_key = str(uuid.uuid4())
    expired_digest = canonical_digest(
        context=EXPIRED_CONTEXT,
        action=IDENTITY_EXCHANGE,
        challenge_id=uuid.uuid4(),
        proof="synthetic-proof-expired-context",
        provider=PROVIDER,
        subject=ALICE,
    )
    session = PsqlSession(cid, app)
    try:
        session.send("BEGIN")
        denied = session.json_query(
            claim_sql(
                schema,
                EXPIRED_CONTEXT,
                IDENTITY_EXCHANGE,
                expired_key,
                expired_digest,
            )
        )
        assert_command_denied(denied, "authentication_required")
        assert_no_secret_fields(denied, "expired context claim")
        if (
            session.scalar(
                f"SELECT count(*)::text FROM {schema}.command_identity;"
            )
            != "1"
        ):
            raise CheckFailure(
                "expired context command left a command row"
            )
        session.send("ROLLBACK")
    finally:
        session.close()

    row_after = command_row(cid, schema, command_id)
    if row_after != row_before:
        raise CheckFailure("authority revocation changed command row")
    if len(command_rows(cid, schema)) != 1:
        raise CheckFailure("authority revocation changed row count")
    assert_counts(
        cid, schema, expected_counts(challenges=1, consumed=1, account=True)
    )
    assert_committed_graph(cid, schema, created)
    if not challenge_consumed(cid, schema, challenge):
        raise CheckFailure("authority revocation changed the challenge")

    # Commit-wait recheck: B waits on A's uncommitted command identity while
    # a third connection commits revocation, then A commits. B must deny
    # without replaying A's outcome and must commit that returned denial.
    reset_tables(cid, schema)
    seed_context(cid, schema, CONTEXT)
    wait_challenge = uuid.uuid4()
    seed_challenge(
        cid, schema, wait_challenge, context=CONTEXT, subject=ALICE
    )
    wait_key = str(uuid.uuid4())
    wait_digest = canonical_digest(
        context=CONTEXT,
        action=IDENTITY_EXCHANGE,
        challenge_id=wait_challenge,
        proof="synthetic-proof-authority-commit-wait",
        provider=PROVIDER,
        subject=ALICE,
    )
    first = PsqlSession(cid, app)
    second = PsqlSession(cid, app)
    try:
        first.send("BEGIN")
        first_pid = int(first.scalar("SELECT pg_backend_pid();"))
        wait_command_id = assert_claimed(
            first.json_query(
                claim_sql(
                    schema,
                    CONTEXT,
                    IDENTITY_EXCHANGE,
                    wait_key,
                    wait_digest,
                )
            )
        )
        wait_created = first.json_query(
            exchange_sql(
                schema, wait_challenge, context=CONTEXT, subject=ALICE
            )
        )
        wait_account = assert_created(wait_created)
        wait_channel = int(wait_created["channel_id"])
        wait_session = int(wait_created["session_id"])
        assert_completed(
            first.json_query(
                complete_sql(
                    schema,
                    wait_command_id,
                    wait_account,
                    wait_channel,
                    wait_session,
                )
            )
        )
        second.send("BEGIN")
        second_pid = int(second.scalar("SELECT pg_backend_pid();"))
        marker = second.send_async(
            claim_sql(
                schema,
                CONTEXT,
                IDENTITY_EXCHANGE,
                wait_key,
                wait_digest,
            )
        )
        wait_blocked(cid, second_pid, first_pid)
        # Third connection commits revocation while B is waiting.
        revoke_context(cid, schema, CONTEXT)
        first.send("COMMIT")
        denied = second.await_json(marker)
        assert_command_denied(denied, "authentication_required")
        assert_no_secret_fields(denied, "commit-wait denial")
        second.send("COMMIT")
    finally:
        first.close()
        second.close()

    assert_counts(
        cid, schema, expected_counts(challenges=1, consumed=1, account=True)
    )
    assert_committed_graph(cid, schema, wait_created)
    if not challenge_consumed(cid, schema, wait_challenge):
        raise CheckFailure("commit-wait holder did not consume challenge")
    rows = command_rows(cid, schema)
    if len(rows) != 1:
        raise CheckFailure("commit-wait denial changed command rows")
    assert_completed_command_row(
        cid,
        schema,
        wait_command_id,
        context=CONTEXT,
        action=IDENTITY_EXCHANGE,
        key=wait_key,
        digest=wait_digest,
        account_id=wait_account,
        channel_id=wait_channel,
        session_id=wait_session,
    )

    # Rollback-wait recheck: a third connection commits expiry while B waits
    # on A's pending claim; A rolls back, so B's INSERT succeeds but the
    # post-insert authority recheck must deny and remove its pending row.
    reset_tables(cid, schema)
    seed_context(cid, schema, CONTEXT)
    rollback_challenge = uuid.uuid4()
    seed_challenge(
        cid, schema, rollback_challenge, context=CONTEXT, subject=ALICE
    )
    rollback_key = str(uuid.uuid4())
    rollback_digest = canonical_digest(
        context=CONTEXT,
        action=IDENTITY_EXCHANGE,
        challenge_id=rollback_challenge,
        proof="synthetic-proof-authority-rollback-wait-expiry",
        provider=PROVIDER,
        subject=ALICE,
    )
    first = PsqlSession(cid, app)
    second = PsqlSession(cid, app)
    try:
        first.send("BEGIN")
        first_pid = int(first.scalar("SELECT pg_backend_pid();"))
        assert_claimed(
            first.json_query(
                claim_sql(
                    schema,
                    CONTEXT,
                    IDENTITY_EXCHANGE,
                    rollback_key,
                    rollback_digest,
                )
            )
        )
        abandoned = first.json_query(
            exchange_sql(
                schema, rollback_challenge, context=CONTEXT, subject=ALICE
            )
        )
        abandoned_account = assert_created(abandoned)
        second.send("BEGIN")
        second_pid = int(second.scalar("SELECT pg_backend_pid();"))
        marker = second.send_async(
            claim_sql(
                schema,
                CONTEXT,
                IDENTITY_EXCHANGE,
                rollback_key,
                rollback_digest,
            )
        )
        wait_blocked(cid, second_pid, first_pid)
        # Third connection commits expiry while B is waiting.
        lines = run_psql_ok(
            cid,
            f"UPDATE {schema}.initiation_context"
            " SET expires_at = clock_timestamp() - interval '1 second'"
            f" WHERE ref = {sql_str(CONTEXT)} RETURNING ref;",
        )
        if lines != [CONTEXT]:
            raise CheckFailure("expiry update did not commit")
        first.send("ROLLBACK")
        denied = second.await_json(marker)
        assert_command_denied(denied, "authentication_required")
        assert_no_secret_fields(denied, "rollback-wait denial")
        second.send("COMMIT")
    finally:
        first.close()
        second.close()

    assert_counts(
        cid, schema, expected_counts(challenges=1, consumed=0, account=False)
    )
    if challenge_consumed(cid, schema, rollback_challenge):
        raise CheckFailure("rollback-wait denial consumed the challenge")
    if command_rows(cid, schema):
        raise CheckFailure("rollback-wait denial left command rows")
    key_rows = run_psql_ok(
        cid,
        f"SELECT count(*)::text FROM {schema}.command_identity"
        f" WHERE operation_key = {sql_str(rollback_key)};",
    )
    if not key_rows or key_rows[-1] != "0":
        raise CheckFailure("rollback-wait denial left a row for the key")
    if account_exists(cid, schema, abandoned_account):
        raise CheckFailure("rollback-wait holder left an account")

    # Atomic denial 1: challenge-lock wait. B claims under WAIT_A and builds
    # the account graph after waiting on A's challenge lock, but a third
    # connection revokes WAIT_A before completion. complete_command must deny
    # and B must roll back the entire transaction.
    reset_tables(cid, schema)
    seed_context(cid, schema, WAIT_A_CONTEXT)
    wait_a_challenge = uuid.uuid4()
    seed_challenge(
        cid,
        schema,
        wait_a_challenge,
        context=WAIT_A_CONTEXT,
        subject=ALICE,
    )
    wait_a_key = str(uuid.uuid4())
    wait_a_digest = canonical_digest(
        context=WAIT_A_CONTEXT,
        action=IDENTITY_EXCHANGE,
        challenge_id=wait_a_challenge,
        proof="synthetic-proof-atomic-denial-challenge-wait",
        provider=PROVIDER,
        subject=ALICE,
    )
    holder = PsqlSession(cid, app)
    waiter = PsqlSession(cid, app)
    try:
        holder.send("BEGIN")
        holder_pid = int(holder.scalar("SELECT pg_backend_pid();"))
        held = holder.send(
            f"SELECT id::text FROM {schema}.registration_challenge"
            f" WHERE id = {uuid_lit(wait_a_challenge)} FOR UPDATE;"
        )
        if held != [str(wait_a_challenge)]:
            raise CheckFailure("challenge lock holder did not lock the row")

        waiter.send("BEGIN")
        waiter_pid = int(waiter.scalar("SELECT pg_backend_pid();"))
        wait_a_command_id = assert_claimed(
            waiter.json_query(
                claim_sql(
                    schema,
                    WAIT_A_CONTEXT,
                    IDENTITY_EXCHANGE,
                    wait_a_key,
                    wait_a_digest,
                )
            )
        )
        marker = waiter.send_async(
            exchange_sql(
                schema,
                wait_a_challenge,
                context=WAIT_A_CONTEXT,
                subject=ALICE,
            )
        )
        wait_blocked(cid, waiter_pid, holder_pid)

        lines = run_psql_ok(
            cid,
            f"UPDATE {schema}.initiation_context"
            " SET revoked_at = clock_timestamp()"
            f" WHERE ref = {sql_str(WAIT_A_CONTEXT)} RETURNING ref;",
        )
        if lines != [WAIT_A_CONTEXT]:
            raise CheckFailure("context revocation update did not commit")
        holder.send("ROLLBACK")
        created = waiter.await_json(marker)
        account_id = assert_created(created)
        channel_id = int(created["channel_id"])
        session_id = int(created["session_id"])
        denied = waiter.json_query(
            complete_sql(
                schema,
                wait_a_command_id,
                account_id,
                channel_id,
                session_id,
            )
        )
        assert_command_denied(denied, "authentication_required")
        assert_no_secret_fields(denied, "atomic completion denial")
        pending_row = waiter.json_query(
            "SELECT to_jsonb(c)::text"
            f" FROM {schema}.command_identity c"
            f" WHERE c.id = {wait_a_command_id};"
        )
        assert_pending_command_row(
            pending_row,
            context=WAIT_A_CONTEXT,
            action=IDENTITY_EXCHANGE,
            key=wait_a_key,
            digest=wait_a_digest,
        )
        waiter.send("ROLLBACK")
    finally:
        holder.close()
        waiter.close()

    assert_counts(
        cid, schema, expected_counts(challenges=1, consumed=0, account=False)
    )
    if challenge_consumed(cid, schema, wait_a_challenge):
        raise CheckFailure("challenge-wait denial consumed the challenge")
    if account_exists(cid, schema, account_id):
        raise CheckFailure("challenge-wait denial left an account")
    if command_rows(cid, schema):
        raise CheckFailure("challenge-wait denial left command rows")
    if command_key_count(cid, schema, wait_a_key) != 0:
        raise CheckFailure("challenge-wait denial left a key command row")

    # Atomic denial 2: provider-identity wait expiry. B claims under WAIT_B,
    # consumes its challenge and waits on A's uncommitted verified identity;
    # a third connection expires WAIT_B before completion. complete_command
    # must deny and B must roll back the entire transaction.
    reset_tables(cid, schema)
    seed_context(cid, schema, WAIT_B_CONTEXT)
    wait_b_challenge = uuid.uuid4()
    seed_challenge(
        cid,
        schema,
        wait_b_challenge,
        context=WAIT_B_CONTEXT,
        subject=BOB,
    )
    wait_b_key = str(uuid.uuid4())
    wait_b_digest = canonical_digest(
        context=WAIT_B_CONTEXT,
        action=IDENTITY_EXCHANGE,
        challenge_id=wait_b_challenge,
        proof="synthetic-proof-atomic-denial-identity-wait",
        provider=PROVIDER,
        subject=BOB,
    )
    holder = PsqlSession(cid, app)
    waiter = PsqlSession(cid, app)
    try:
        holder.send("BEGIN")
        holder_pid = int(holder.scalar("SELECT pg_backend_pid();"))
        holder_account = int(
            holder.scalar(
                f"INSERT INTO {schema}.account DEFAULT VALUES"
                " RETURNING id::text;"
            )
        )
        if holder_account <= 0:
            raise CheckFailure("identity holder account id is invalid")
        holder.send(
            f"INSERT INTO {schema}.provider_identity"
            " (provider, subject, account_id, verified_at) VALUES ("
            f"{sql_str(PROVIDER)}, {sql_str(BOB)}, "
            f"{holder_account}, clock_timestamp());"
        )

        waiter.send("BEGIN")
        waiter_pid = int(waiter.scalar("SELECT pg_backend_pid();"))
        wait_b_command_id = assert_claimed(
            waiter.json_query(
                claim_sql(
                    schema,
                    WAIT_B_CONTEXT,
                    IDENTITY_EXCHANGE,
                    wait_b_key,
                    wait_b_digest,
                )
            )
        )
        marker = waiter.send_async(
            exchange_sql(
                schema,
                wait_b_challenge,
                context=WAIT_B_CONTEXT,
                subject=BOB,
            )
        )
        wait_blocked(cid, waiter_pid, holder_pid)
        valid = run_psql_ok(
            cid,
            "SELECT CASE WHEN revoked_at IS NULL"
            " AND clock_timestamp() < expires_at THEN 't' ELSE 'f' END"
            f" FROM {schema}.initiation_context"
            f" WHERE ref = {sql_str(WAIT_B_CONTEXT)};",
        )
        if valid != ["t"]:
            raise CheckFailure(
                "context expired before identity contention was observed"
            )

        lines = run_psql_ok(
            cid,
            f"UPDATE {schema}.initiation_context"
            " SET expires_at = clock_timestamp() - interval '1 second'"
            f" WHERE ref = {sql_str(WAIT_B_CONTEXT)} RETURNING ref;",
        )
        if lines != [WAIT_B_CONTEXT]:
            raise CheckFailure("context expiry update did not commit")
        holder.send("ROLLBACK")
        created = waiter.await_json(marker)
        account_id = assert_created(created)
        channel_id = int(created["channel_id"])
        session_id = int(created["session_id"])
        denied = waiter.json_query(
            complete_sql(
                schema,
                wait_b_command_id,
                account_id,
                channel_id,
                session_id,
            )
        )
        assert_command_denied(denied, "authentication_required")
        assert_no_secret_fields(denied, "identity-wait completion denial")
        pending_row = waiter.json_query(
            "SELECT to_jsonb(c)::text"
            f" FROM {schema}.command_identity c"
            f" WHERE c.id = {wait_b_command_id};"
        )
        assert_pending_command_row(
            pending_row,
            context=WAIT_B_CONTEXT,
            action=IDENTITY_EXCHANGE,
            key=wait_b_key,
            digest=wait_b_digest,
        )
        waiter.send("ROLLBACK")
    finally:
        holder.close()
        waiter.close()

    assert_counts(
        cid, schema, expected_counts(challenges=1, consumed=0, account=False)
    )
    if challenge_consumed(cid, schema, wait_b_challenge):
        raise CheckFailure("identity-wait denial consumed the challenge")
    if account_exists(cid, schema, holder_account):
        raise CheckFailure("identity-wait holder left an account")
    if account_exists(cid, schema, account_id):
        raise CheckFailure("identity-wait denial left an account")
    identity_rows = run_psql_ok(
        cid,
        f"SELECT count(*)::text FROM {schema}.provider_identity"
        f" WHERE provider = {sql_str(PROVIDER)}"
        f" AND subject = {sql_str(BOB)};",
    )
    if identity_rows != ["0"]:
        raise CheckFailure("identity-wait denial left a provider identity")
    if command_rows(cid, schema):
        raise CheckFailure("identity-wait denial left command rows")
    if command_key_count(cid, schema, wait_b_key) != 0:
        raise CheckFailure("identity-wait denial left a key command row")


def case_command_natural_uniqueness(cid: str, schema: str) -> None:
    seed_context(cid, schema, CONTEXT)
    first_challenge = uuid.uuid4()
    seed_challenge(
        cid, schema, first_challenge, context=CONTEXT, subject=ALICE
    )
    key = str(uuid.uuid4())
    digest = canonical_digest(
        context=CONTEXT,
        action=IDENTITY_EXCHANGE,
        challenge_id=first_challenge,
        proof="synthetic-proof-natural-uniqueness",
        provider=PROVIDER,
        subject=ALICE,
    )
    command_id, created = commit_command_exchange(
        cid,
        schema,
        context=CONTEXT,
        challenge_id=first_challenge,
        key=key,
        digest=digest,
    )
    account_id = assert_created(created)
    channel_id = int(created["channel_id"])
    session_id = int(created["session_id"])
    assert_completed_command_row(
        cid,
        schema,
        command_id,
        context=CONTEXT,
        action=IDENTITY_EXCHANGE,
        key=key,
        digest=digest,
        account_id=account_id,
        channel_id=channel_id,
        session_id=session_id,
    )

    lines = run_psql_ok(
        cid,
        "WITH removed AS ("
        f" DELETE FROM {schema}.command_identity WHERE id = {command_id}"
        " RETURNING 1"
        ") SELECT count(*)::text FROM removed;",
    )
    if not lines or lines[-1] != "1":
        raise CheckFailure("command row deletion did not remove one row")
    if command_rows(cid, schema):
        raise CheckFailure("command row removal left rows")

    app = f"lumio-{schema}"
    session = PsqlSession(cid, app)
    try:
        session.send("BEGIN")
        assert_claimed(
            session.json_query(
                claim_sql(
                    schema, CONTEXT, IDENTITY_EXCHANGE, key, digest
                )
            )
        )
        denied = session.json_query(
            exchange_sql(
                schema, first_challenge, context=CONTEXT, subject=ALICE
            )
        )
        assert_denied(denied, "consumed")
        if (
            session.scalar(
                f"SELECT count(*)::text FROM {schema}.command_identity;"
            )
            != "1"
        ):
            raise CheckFailure(
                "retained re-claim did not create a tentative row"
            )
        session.send("ROLLBACK")
    finally:
        session.close()
    if command_rows(cid, schema):
        raise CheckFailure(
            "consumed retry rollback left a pending command row"
        )
    assert_counts(
        cid, schema, expected_counts(challenges=1, consumed=1, account=True)
    )
    assert_committed_graph(cid, schema, created)

    second_challenge = uuid.uuid4()
    seed_challenge(
        cid, schema, second_challenge, context=CONTEXT, subject=ALICE
    )
    key_two = str(uuid.uuid4())
    digest_two = canonical_digest(
        context=CONTEXT,
        action=IDENTITY_EXCHANGE,
        challenge_id=second_challenge,
        proof="synthetic-proof-natural-uniqueness-two",
        provider=PROVIDER,
        subject=ALICE,
    )
    session = PsqlSession(cid, app)
    try:
        session.send("BEGIN")
        assert_claimed(
            session.json_query(
                claim_sql(
                    schema,
                    CONTEXT,
                    IDENTITY_EXCHANGE,
                    key_two,
                    digest_two,
                )
            )
        )
        conflict = session.json_query(
            exchange_sql(
                schema, second_challenge, context=CONTEXT, subject=ALICE
            )
        )
        assert_conflict(conflict)
        session.send("ROLLBACK")
    finally:
        session.close()

    assert_counts(
        cid, schema, expected_counts(challenges=2, consumed=1, account=True)
    )
    assert_committed_graph(cid, schema, created)
    if not challenge_consumed(cid, schema, first_challenge):
        raise CheckFailure("original challenge is not consumed")
    if challenge_consumed(cid, schema, second_challenge):
        raise CheckFailure("colliding challenge was consumed")
    if identity_account(cid, schema, ALICE) != account_id:
        raise CheckFailure("colliding subject was relinked")
    if command_rows(cid, schema):
        raise CheckFailure(
            "failed natural-uniqueness attempts left command rows"
        )


def case_session_resolution_and_end(cid: str, schema: str) -> None:
    alice_id, alice_first = create_account_with_session(cid, schema, ALICE)
    bob_id, bob_session = create_account_with_session(cid, schema, BOB)

    assert_generic_denied_no_change(
        cid,
        schema,
        issue_session_sql(schema, 999999),
        "issue unknown account",
    )
    second = assert_issued(
        call_json(
            cid,
            issue_session_sql(schema, alice_id),
            "issue second session",
        ),
        1,
    )
    expired = assert_issued(
        call_json(
            cid,
            issue_session_sql(schema, alice_id, -1),
            "issue expired session",
        ),
        1,
    )
    assert_allowed(
        call_json(
            cid,
            resolve_session_sql(schema, alice_first),
            "resolve initial session",
        ),
        alice_id,
        1,
    )
    assert_allowed(
        call_json(
            cid,
            resolve_session_sql(schema, second),
            "resolve second session",
        ),
        alice_id,
        1,
    )
    assert_allowed(
        call_json(
            cid,
            resolve_session_sql(schema, bob_session),
            "resolve Bob session",
        ),
        bob_id,
        1,
    )
    assert_generic_denied_no_change(
        cid,
        schema,
        resolve_session_sql(schema, expired),
        "resolve expired session",
    )

    alice_first_row = session_row(cid, schema, alice_first)
    second_row_before = session_row(cid, schema, second)
    bob_row_before = session_row(cid, schema, bob_session)
    assert_closed(
        call_json(
            cid,
            end_session_sql(schema, second),
            "end second session",
        ),
        "end second session",
    )
    second_row_after = session_row(cid, schema, second)
    if second_row_after.get("revoked_at") is None:
        raise CheckFailure("ended session was not revoked")
    for field in (
        "id",
        "account_id",
        "generation",
        "expires_at",
        "created_at",
    ):
        if second_row_after.get(field) != second_row_before.get(field):
            raise CheckFailure("end session changed unrelated row fields")
    if session_row(cid, schema, alice_first) != alice_first_row:
        raise CheckFailure("end session changed another Alice session")
    if session_row(cid, schema, bob_session) != bob_row_before:
        raise CheckFailure("end session changed another account session")
    assert_generic_denied_no_change(
        cid,
        schema,
        resolve_session_sql(schema, second),
        "resolve revoked session",
    )
    assert_allowed(
        call_json(
            cid,
            resolve_session_sql(schema, alice_first),
            "resolve other Alice session",
        ),
        alice_id,
        1,
    )
    assert_allowed(
        call_json(
            cid,
            resolve_session_sql(schema, bob_session),
            "resolve Bob after end",
        ),
        bob_id,
        1,
    )
    assert_generic_denied_no_change(
        cid,
        schema,
        end_session_sql(schema, second),
        "end revoked session again",
    )
    assert_generic_denied_no_change(
        cid,
        schema,
        end_session_sql(schema, expired),
        "end expired session",
    )

    run_psql_ok(
        cid,
        f"UPDATE {schema}.account SET status = 'suspended'"
        f" WHERE id = {bob_id};",
    )
    assert_forbidden_no_change(
        cid,
        schema,
        resolve_session_sql(schema, bob_session),
        "resolve suspended session",
    )
    assert_forbidden_no_change(
        cid,
        schema,
        end_session_sql(schema, bob_session),
        "end suspended session",
    )
    assert_forbidden_no_change(
        cid,
        schema,
        revoke_all_sessions_sql(schema, bob_session, True),
        "revoke-all suspended session",
    )
    assert_forbidden_no_change(
        cid,
        schema,
        issue_session_sql(schema, bob_id),
        "issue suspended session",
    )
    bob_row = account_row(cid, schema, bob_id)
    if (
        bob_row.get("status") != "suspended"
        or bob_row.get("session_generation") != 1
    ):
        raise CheckFailure("suspended account state changed")
    if session_row(cid, schema, bob_session) != bob_row_before:
        raise CheckFailure("suspended denials changed Bob session row")
    run_psql_ok(
        cid,
        f"UPDATE {schema}.account SET status = 'active'"
        f" WHERE id = {bob_id};",
    )
    assert_allowed(
        call_json(
            cid,
            resolve_session_sql(schema, bob_session),
            "resolve reactivated Bob session",
        ),
        bob_id,
        1,
    )

    run_psql_ok(
        cid,
        f"UPDATE {schema}.account"
        " SET session_generation = session_generation + 1"
        f" WHERE id = {alice_id};",
    )
    assert_generic_denied_no_change(
        cid,
        schema,
        resolve_session_sql(schema, alice_first),
        "resolve stale session",
    )
    assert_generic_denied_no_change(
        cid,
        schema,
        end_session_sql(schema, alice_first),
        "end stale session",
    )
    assert_generic_denied_no_change(
        cid,
        schema,
        revoke_all_sessions_sql(schema, alice_first, True),
        "revoke-all stale session",
    )
    if account_generation(cid, schema, alice_id) != 2:
        raise CheckFailure("stale denials changed Alice generation")
    if session_row(cid, schema, alice_first) != alice_first_row:
        raise CheckFailure("stale denials changed Alice session row")
    assert_allowed(
        call_json(
            cid,
            resolve_session_sql(schema, bob_session),
            "resolve Bob after stale checks",
        ),
        bob_id,
        1,
    )


def case_session_revoke_all_generation(cid: str, schema: str) -> None:
    alice_id, alice_first = create_account_with_session(cid, schema, ALICE)
    alice_second = assert_issued(
        call_json(
            cid,
            issue_session_sql(schema, alice_id),
            "issue second Alice session",
        ),
        1,
    )
    bob_id, bob_session = create_account_with_session(cid, schema, BOB)

    initial_counts = counts(cid, schema)
    if (
        initial_counts["accounts"] != 2
        or initial_counts["sessions"] != 3
        or initial_counts["active_sessions"] != 3
    ):
        raise CheckFailure("initial revoke-all counts are unexpected")
    if (
        active_session_count(cid, schema, alice_id) != 2
        or active_session_count(cid, schema, bob_id) != 1
    ):
        raise CheckFailure("initial per-account active counts are unexpected")

    rows_before = (
        session_row(cid, schema, alice_first),
        session_row(cid, schema, alice_second),
        session_row(cid, schema, bob_session),
    )
    assert_forbidden_no_change(
        cid,
        schema,
        revoke_all_sessions_sql(schema, alice_first, False),
        "revoke-all recent_auth false",
    )
    assert_unavailable_no_change(
        cid,
        schema,
        revoke_all_sessions_sql(schema, alice_first, None),
        "revoke-all recent_auth null",
    )
    if (
        account_generation(cid, schema, alice_id) != 1
        or account_generation(cid, schema, bob_id) != 1
    ):
        raise CheckFailure("forbidden or outage revoke-all changed generation")
    if counts(cid, schema) != initial_counts:
        raise CheckFailure("forbidden or outage revoke-all changed counts")

    assert_closed(
        call_json(
            cid,
            revoke_all_sessions_sql(schema, alice_first, True),
            "revoke-all Alice",
        ),
        "revoke-all Alice",
    )
    if account_generation(cid, schema, alice_id) != 2:
        raise CheckFailure(
            "revoke-all did not advance Alice to generation 2"
        )
    if account_generation(cid, schema, bob_id) != 1:
        raise CheckFailure("revoke-all changed Bob generation")
    rows_after = (
        session_row(cid, schema, alice_first),
        session_row(cid, schema, alice_second),
        session_row(cid, schema, bob_session),
    )
    if rows_after != rows_before:
        raise CheckFailure("revoke-all altered session rows")
    for row in rows_after:
        if row.get("revoked_at") is not None:
            raise CheckFailure("revoke-all wrote a session revocation")
    for session_id in (alice_first, alice_second):
        assert_generic_denied_no_change(
            cid,
            schema,
            resolve_session_sql(schema, session_id),
            "resolve Alice stale session",
        )
    assert_allowed(
        call_json(
            cid,
            resolve_session_sql(schema, bob_session),
            "resolve Bob after Alice revoke-all",
        ),
        bob_id,
        1,
    )
    after_revoke_counts = counts(cid, schema)
    if (
        after_revoke_counts["sessions"] != 3
        or after_revoke_counts["active_sessions"] != 1
    ):
        raise CheckFailure("revoke-all active session counts are unexpected")
    if (
        active_session_count(cid, schema, alice_id) != 0
        or active_session_count(cid, schema, bob_id) != 1
    ):
        raise CheckFailure("revoke-all per-account counts are unexpected")

    alice_third = assert_issued(
        call_json(
            cid,
            issue_session_sql(schema, alice_id),
            "issue Alice generation-2 session",
        ),
        2,
    )
    assert_allowed(
        call_json(
            cid,
            resolve_session_sql(schema, alice_third),
            "resolve Alice generation-2 session",
        ),
        alice_id,
        2,
    )
    if active_session_count(cid, schema, alice_id) != 1:
        raise CheckFailure("fresh Alice session is not active")
    if counts(cid, schema)["active_sessions"] != 2:
        raise CheckFailure("fresh Alice active count is unexpected")

    for old_session in (alice_first, alice_second):
        assert_generic_denied_no_change(
            cid,
            schema,
            revoke_all_sessions_sql(schema, old_session, True),
            "revoke-all old generation session",
        )
    if account_generation(cid, schema, alice_id) != 2:
        raise CheckFailure("old session revoke-all advanced generation")

    rows_before_gen3 = (
        session_row(cid, schema, alice_first),
        session_row(cid, schema, alice_second),
        session_row(cid, schema, alice_third),
        session_row(cid, schema, bob_session),
    )
    assert_closed(
        call_json(
            cid,
            revoke_all_sessions_sql(schema, alice_third, True),
            "revoke-all Alice generation 3",
        ),
        "revoke-all Alice generation 3",
    )
    if account_generation(cid, schema, alice_id) != 3:
        raise CheckFailure(
            "fresh session revoke-all did not advance to generation 3"
        )
    if account_generation(cid, schema, bob_id) != 1:
        raise CheckFailure("generation-3 revoke-all changed Bob")
    rows_after_gen3 = (
        session_row(cid, schema, alice_first),
        session_row(cid, schema, alice_second),
        session_row(cid, schema, alice_third),
        session_row(cid, schema, bob_session),
    )
    if rows_after_gen3 != rows_before_gen3:
        raise CheckFailure(
            "generation-3 revoke-all altered session rows"
        )
    for row in rows_after_gen3:
        if row.get("revoked_at") is not None:
            raise CheckFailure(
                "generation-3 revoke-all revoked a session row"
            )
    for session_id in (alice_first, alice_second, alice_third):
        assert_generic_denied_no_change(
            cid,
            schema,
            resolve_session_sql(schema, session_id),
            "resolve Alice generation-3 stale session",
        )
    assert_allowed(
        call_json(
            cid,
            resolve_session_sql(schema, bob_session),
            "resolve Bob after generation-3 revoke-all",
        ),
        bob_id,
        1,
    )
    final_counts = counts(cid, schema)
    if (
        final_counts["sessions"] != 4
        or final_counts["active_sessions"] != 1
    ):
        raise CheckFailure(
            "generation-3 active session counts are unexpected"
        )
    if (
        active_session_count(cid, schema, alice_id) != 0
        or active_session_count(cid, schema, bob_id) != 1
    ):
        raise CheckFailure(
            "generation-3 per-account counts are unexpected"
        )


def case_recovery_generation_invalidation(cid: str, schema: str) -> None:
    alice_id, alice_first = create_account_with_session(cid, schema, ALICE)
    alice_second = assert_issued(
        call_json(
            cid,
            issue_session_sql(schema, alice_id),
            "issue second Alice session",
        ),
        1,
    )
    bob_id, bob_session = create_account_with_session(cid, schema, BOB)

    alice_recovery = uuid.uuid4()
    alice_signin = uuid.uuid4()
    alice_expired = uuid.uuid4()
    alice_login_signin = uuid.uuid4()
    signin_bad_binding = uuid.uuid4()
    signin_expired = uuid.uuid4()
    bob_recovery = uuid.uuid4()
    bob_signin = uuid.uuid4()
    seed_account_challenge(
        cid,
        schema,
        alice_recovery,
        purpose="recovery",
        context=RECOVERY_CONTEXT,
        subject=ALICE,
        account_id=alice_id,
        observed_generation=1,
    )
    seed_account_challenge(
        cid,
        schema,
        alice_signin,
        purpose="signin",
        context=SIGNIN_CONTEXT,
        subject=ALICE,
        account_id=alice_id,
        observed_generation=1,
    )
    seed_account_challenge(
        cid,
        schema,
        alice_expired,
        purpose="recovery",
        context=RECOVERY_CONTEXT,
        subject=ALICE,
        account_id=alice_id,
        observed_generation=1,
        ttl_seconds=-1,
    )
    seed_account_challenge(
        cid,
        schema,
        alice_login_signin,
        purpose="signin",
        context=SIGNIN_CONTEXT,
        subject=ALICE,
        account_id=alice_id,
        observed_generation=1,
    )
    seed_account_challenge(
        cid,
        schema,
        signin_bad_binding,
        purpose="signin",
        context=SIGNIN_CONTEXT,
        subject=ALICE,
        account_id=alice_id,
        observed_generation=1,
    )
    seed_account_challenge(
        cid,
        schema,
        signin_expired,
        purpose="signin",
        context=SIGNIN_CONTEXT,
        subject=ALICE,
        account_id=alice_id,
        observed_generation=1,
        ttl_seconds=-1,
    )
    seed_account_challenge(
        cid,
        schema,
        bob_recovery,
        purpose="recovery",
        context=RECOVERY_CONTEXT,
        subject=BOB,
        account_id=bob_id,
        observed_generation=1,
    )
    seed_account_challenge(
        cid,
        schema,
        bob_signin,
        purpose="signin",
        context=SIGNIN_CONTEXT,
        subject=BOB,
        account_id=bob_id,
        observed_generation=1,
    )

    denial_cases = (
        (
            "recovery wrong context",
            finish_recovery_sql(
                schema, alice_recovery, OTHER_RECOVERY_CONTEXT, ALICE
            ),
        ),
        (
            "recovery null context",
            finish_recovery_sql(schema, alice_recovery, None, ALICE),
        ),
        (
            "recovery wrong subject",
            finish_recovery_sql(
                schema, alice_recovery, RECOVERY_CONTEXT, BOB
            ),
        ),
        (
            "recovery null subject",
            finish_recovery_sql(
                schema, alice_recovery, RECOVERY_CONTEXT, None
            ),
        ),
        (
            "recovery unknown challenge",
            finish_recovery_sql(
                schema, uuid.uuid4(), RECOVERY_CONTEXT, ALICE
            ),
        ),
        (
            "recovery wrong purpose",
            finish_recovery_sql(
                schema, alice_signin, SIGNIN_CONTEXT, ALICE
            ),
        ),
        (
            "recovery expired challenge",
            finish_recovery_sql(
                schema, alice_expired, RECOVERY_CONTEXT, ALICE
            ),
        ),
    )
    for label, sql in denial_cases:
        assert_generic_denied_no_change(cid, schema, sql, label)
    for challenge_id in (
        alice_recovery,
        alice_signin,
        alice_expired,
        alice_login_signin,
        signin_bad_binding,
        signin_expired,
        bob_recovery,
        bob_signin,
    ):
        if account_challenge_consumed(cid, schema, challenge_id):
            raise CheckFailure("recovery denial consumed a challenge")
    if (
        account_generation(cid, schema, alice_id) != 1
        or account_generation(cid, schema, bob_id) != 1
    ):
        raise CheckFailure("recovery denials changed account generation")

    signin_denial_cases = (
        (
            "signin wrong purpose",
            exchange_signin_sql(
                schema, alice_recovery, RECOVERY_CONTEXT, ALICE
            ),
        ),
        (
            "signin wrong context",
            exchange_signin_sql(
                schema, signin_bad_binding, OTHER_SIGNIN_CONTEXT, ALICE
            ),
        ),
        (
            "signin null context",
            exchange_signin_sql(
                schema, signin_bad_binding, None, ALICE
            ),
        ),
        (
            "signin wrong subject",
            exchange_signin_sql(
                schema, signin_bad_binding, SIGNIN_CONTEXT, BOB
            ),
        ),
        (
            "signin null subject",
            exchange_signin_sql(
                schema, signin_bad_binding, SIGNIN_CONTEXT, None
            ),
        ),
        (
            "signin expired challenge",
            exchange_signin_sql(
                schema, signin_expired, SIGNIN_CONTEXT, ALICE
            ),
        ),
    )
    for label, sql in signin_denial_cases:
        assert_generic_denied_no_change(cid, schema, sql, label)
    for challenge_id in (
        alice_recovery,
        signin_bad_binding,
        signin_expired,
        alice_login_signin,
    ):
        if account_challenge_consumed(cid, schema, challenge_id):
            raise CheckFailure("signin denial consumed a challenge")

    sessions_before_signin = len(identity_snapshot(cid, schema)[1])
    alice_signin_session = assert_authenticated(
        call_json(
            cid,
            exchange_signin_sql(
                schema, alice_login_signin, SIGNIN_CONTEXT, ALICE
            ),
            "signin exchange before recovery",
        ),
        1,
    )
    if len(identity_snapshot(cid, schema)[1]) != sessions_before_signin + 1:
        raise CheckFailure("signin exchange did not create one session")
    if not account_challenge_consumed_before_expiry(
        cid, schema, alice_login_signin
    ):
        raise CheckFailure("signin exchange did not consume its challenge")
    if session_row(cid, schema, alice_signin_session).get("generation") != 1:
        raise CheckFailure(
            "signin exchange created a wrong-generation session"
        )
    for challenge_id in (
        alice_recovery,
        alice_signin,
        signin_bad_binding,
        bob_recovery,
        bob_signin,
    ):
        if account_challenge_consumed(cid, schema, challenge_id):
            raise CheckFailure("signin exchange consumed another challenge")
    assert_allowed(
        call_json(
            cid,
            resolve_session_sql(schema, alice_signin_session),
            "resolve signin session before recovery",
        ),
        alice_id,
        1,
    )
    if account_generation(cid, schema, alice_id) != 1:
        raise CheckFailure("signin exchange changed Alice generation")

    assert_generic_denied_no_change(
        cid,
        schema,
        exchange_signin_sql(
            schema, alice_login_signin, SIGNIN_CONTEXT, ALICE
        ),
        "consumed signin challenge",
    )
    if account_generation(cid, schema, alice_id) != 1:
        raise CheckFailure("consumed signin denial changed Alice generation")

    alice_rows_before = (
        session_row(cid, schema, alice_first),
        session_row(cid, schema, alice_second),
        session_row(cid, schema, alice_signin_session),
    )
    bob_session_before = session_row(cid, schema, bob_session)
    bob_recovery_before = account_challenge_row(cid, schema, bob_recovery)
    bob_signin_before = account_challenge_row(cid, schema, bob_signin)

    assert_reauthenticate(
        call_json(
            cid,
            finish_recovery_sql(
                schema, alice_recovery, RECOVERY_CONTEXT, ALICE
            ),
            "valid Alice recovery",
        )
    )
    if account_generation(cid, schema, alice_id) != 2:
        raise CheckFailure("valid recovery did not advance Alice to 2")
    if account_generation(cid, schema, bob_id) != 1:
        raise CheckFailure("valid recovery changed Bob generation")
    if not account_challenge_consumed_before_expiry(
        cid, schema, alice_recovery
    ):
        raise CheckFailure(
            "recovery challenge was not consumed before expiry"
        )
    if not account_challenge_consumed_before_expiry(
        cid, schema, alice_signin
    ):
        raise CheckFailure("pending signin challenge was not consumed")
    if not account_challenge_consumed_before_expiry(
        cid, schema, signin_bad_binding
    ):
        raise CheckFailure(
            "pending signin binding challenge was not consumed"
        )
    if not account_challenge_consumed_before_expiry(
        cid, schema, alice_login_signin
    ):
        raise CheckFailure("consumed signin challenge was altered")
    if account_challenge_consumed(cid, schema, alice_expired):
        raise CheckFailure("expired pending challenge was consumed")
    if account_challenge_consumed(cid, schema, signin_expired):
        raise CheckFailure("expired signin challenge was consumed")

    for index, session_id in enumerate(
        (alice_first, alice_second, alice_signin_session)
    ):
        assert_generic_denied_no_change(
            cid,
            schema,
            resolve_session_sql(schema, session_id),
            "resolve old Alice session",
        )
        if session_row(cid, schema, session_id) != alice_rows_before[index]:
            raise CheckFailure("recovery changed an old Alice session row")
    if any(
        row.get("revoked_at") is not None for row in alice_rows_before
    ):
        raise CheckFailure("old Alice session was unexpectedly revoked")

    if session_row(cid, schema, bob_session) != bob_session_before:
        raise CheckFailure("Alice recovery changed Bob session row")
    if (
        account_challenge_row(cid, schema, bob_recovery)
        != bob_recovery_before
    ):
        raise CheckFailure("Alice recovery changed Bob recovery challenge")
    if (
        account_challenge_row(cid, schema, bob_signin)
        != bob_signin_before
    ):
        raise CheckFailure("Alice recovery changed Bob signin challenge")
    if account_challenge_consumed(cid, schema, bob_recovery):
        raise CheckFailure("Alice recovery consumed Bob recovery challenge")
    if account_challenge_consumed(cid, schema, bob_signin):
        raise CheckFailure("Alice recovery consumed Bob signin challenge")
    assert_allowed(
        call_json(
            cid,
            resolve_session_sql(schema, bob_session),
            "resolve Bob session after Alice recovery",
        ),
        bob_id,
        1,
    )

    alice_fresh = assert_issued(
        call_json(
            cid,
            issue_session_sql(schema, alice_id),
            "issue Alice generation-2 session",
        ),
        2,
    )
    assert_allowed(
        call_json(
            cid,
            resolve_session_sql(schema, alice_fresh),
            "resolve fresh Alice generation-2 session",
        ),
        alice_id,
        2,
    )

    assert_generic_denied_no_change(
        cid,
        schema,
        finish_recovery_sql(
            schema, alice_recovery, RECOVERY_CONTEXT, ALICE
        ),
        "recovery replay",
    )
    if account_generation(cid, schema, alice_id) != 2:
        raise CheckFailure("recovery replay changed Alice generation")
    assert_allowed(
        call_json(
            cid,
            resolve_session_sql(schema, alice_fresh),
            "resolve fresh Alice after replay",
        ),
        alice_id,
        2,
    )

    stale_recovery = uuid.uuid4()
    seed_account_challenge(
        cid,
        schema,
        stale_recovery,
        purpose="recovery",
        context=RECOVERY_CONTEXT,
        subject=ALICE,
        account_id=alice_id,
        observed_generation=1,
    )
    assert_generic_denied_no_change(
        cid,
        schema,
        finish_recovery_sql(
            schema, stale_recovery, RECOVERY_CONTEXT, ALICE
        ),
        "stale recovery challenge",
    )
    if account_challenge_consumed(cid, schema, stale_recovery):
        raise CheckFailure(
            "stale recovery denial consumed its challenge"
        )
    if account_generation(cid, schema, alice_id) != 2:
        raise CheckFailure(
            "stale recovery denial changed Alice generation"
        )

    stale_signin = uuid.uuid4()
    seed_account_challenge(
        cid,
        schema,
        stale_signin,
        purpose="signin",
        context=SIGNIN_CONTEXT,
        subject=ALICE,
        account_id=alice_id,
        observed_generation=1,
    )
    sessions_before_stale = len(identity_snapshot(cid, schema)[1])
    assert_generic_denied_no_change(
        cid,
        schema,
        exchange_signin_sql(
            schema, stale_signin, SIGNIN_CONTEXT, ALICE
        ),
        "stale signin challenge",
    )
    if account_challenge_consumed(cid, schema, stale_signin):
        raise CheckFailure("stale signin denial consumed its challenge")
    if len(identity_snapshot(cid, schema)[1]) != sessions_before_stale:
        raise CheckFailure("stale signin denial created a session")
    if account_generation(cid, schema, alice_id) != 2:
        raise CheckFailure("stale signin denial changed Alice generation")

    fresh_signin = uuid.uuid4()
    seed_account_challenge(
        cid,
        schema,
        fresh_signin,
        purpose="signin",
        context=SIGNIN_CONTEXT,
        subject=ALICE,
        account_id=alice_id,
        observed_generation=2,
    )
    sessions_before_fresh = len(identity_snapshot(cid, schema)[1])
    alice_signin_fresh = assert_authenticated(
        call_json(
            cid,
            exchange_signin_sql(
                schema, fresh_signin, SIGNIN_CONTEXT, ALICE
            ),
            "fresh signin exchange after recovery",
        ),
        2,
    )
    if len(identity_snapshot(cid, schema)[1]) != sessions_before_fresh + 1:
        raise CheckFailure(
            "fresh signin exchange did not create one session"
        )
    if not account_challenge_consumed_before_expiry(
        cid, schema, fresh_signin
    ):
        raise CheckFailure("fresh signin challenge was not consumed")
    if account_challenge_consumed(cid, schema, stale_signin):
        raise CheckFailure("fresh signin exchange consumed stale challenge")
    assert_allowed(
        call_json(
            cid,
            resolve_session_sql(schema, alice_signin_fresh),
            "resolve fresh signin generation-2 session",
        ),
        alice_id,
        2,
    )
    assert_allowed(
        call_json(
            cid,
            resolve_session_sql(schema, alice_fresh),
            "resolve issued Alice generation-2 session",
        ),
        alice_id,
        2,
    )
    if account_generation(cid, schema, alice_id) != 2:
        raise CheckFailure("fresh signin exchange changed Alice generation")

    run_psql_ok(
        cid,
        f"UPDATE {schema}.account SET status = 'suspended'"
        f" WHERE id = {bob_id};",
    )
    assert_forbidden_no_change(
        cid,
        schema,
        finish_recovery_sql(
            schema, bob_recovery, RECOVERY_CONTEXT, BOB
        ),
        "suspended Bob recovery",
    )
    assert_forbidden_no_change(
        cid,
        schema,
        exchange_signin_sql(schema, bob_signin, SIGNIN_CONTEXT, BOB),
        "suspended Bob signin",
    )
    bob_account = account_row(cid, schema, bob_id)
    if bob_account.get("status") != "suspended":
        raise CheckFailure("suspended denial unlocked Bob")
    if bob_account.get("session_generation") != 1:
        raise CheckFailure("suspended denial changed Bob generation")
    if account_challenge_consumed(cid, schema, bob_recovery):
        raise CheckFailure(
            "suspended denial consumed Bob recovery challenge"
        )
    if account_challenge_consumed(cid, schema, bob_signin):
        raise CheckFailure("suspended denial consumed Bob signin challenge")
    if account_challenge_row(cid, schema, bob_recovery) != bob_recovery_before:
        raise CheckFailure("suspended denial changed Bob recovery row")
    if account_challenge_row(cid, schema, bob_signin) != bob_signin_before:
        raise CheckFailure("suspended denial changed Bob signin row")
    if session_row(cid, schema, bob_session) != bob_session_before:
        raise CheckFailure("suspended denial changed Bob session row")


def case_race_recovery_challenges(cid: str, schema: str) -> None:
    alice_id, old_session = create_account_with_session(cid, schema, ALICE)
    old_session_row = session_row(cid, schema, old_session)
    challenge_a = uuid.uuid4()
    challenge_b = uuid.uuid4()
    seed_account_challenge(
        cid,
        schema,
        challenge_a,
        purpose="recovery",
        context=RECOVERY_CONTEXT,
        subject=ALICE,
        account_id=alice_id,
        observed_generation=1,
    )
    seed_account_challenge(
        cid,
        schema,
        challenge_b,
        purpose="recovery",
        context=RECOVERY_CONTEXT,
        subject=ALICE,
        account_id=alice_id,
        observed_generation=1,
    )
    app = f"lumio-{schema}"
    first = PsqlSession(cid, app)
    second = PsqlSession(cid, app)
    try:
        first.send("BEGIN")
        first_pid = int(first.scalar("SELECT pg_backend_pid();"))
        assert_reauthenticate(
            first.json_query(
                finish_recovery_sql(
                    schema, challenge_a, RECOVERY_CONTEXT, ALICE
                )
            )
        )

        second.send("BEGIN")
        second_pid = int(second.scalar("SELECT pg_backend_pid();"))
        marker = second.send_async(
            finish_recovery_sql(
                schema, challenge_b, RECOVERY_CONTEXT, ALICE
            )
        )
        wait_blocked(cid, second_pid, first_pid)

        first.send("COMMIT")
        holder_snapshot = identity_snapshot(cid, schema)
        denied = second.await_json(marker)
        assert_denied_generic(denied, "recovery race waiter")
        second.send("COMMIT")
        if identity_snapshot(cid, schema) != holder_snapshot:
            raise CheckFailure(
                "recovery race waiter changed committed state"
            )
    finally:
        first.close()
        second.close()

    if account_generation(cid, schema, alice_id) != 2:
        raise CheckFailure("recovery race did not advance Alice to 2")
    if not account_challenge_consumed_before_expiry(
        cid, schema, challenge_a
    ):
        raise CheckFailure(
            "recovery race winner challenge not consumed"
        )
    if not account_challenge_consumed_before_expiry(
        cid, schema, challenge_b
    ):
        raise CheckFailure(
            "recovery race second challenge not consumed"
        )
    row_a = account_challenge_row(cid, schema, challenge_a)
    row_b = account_challenge_row(cid, schema, challenge_b)
    consumed_a = row_a.get("consumed_at")
    consumed_b = row_b.get("consumed_at")
    if not isinstance(consumed_a, str) or not isinstance(consumed_b, str):
        raise CheckFailure("recovery race consumption is invalid")
    if normalize_timestamp(
        consumed_a, "challenge A consumption"
    ) != normalize_timestamp(consumed_b, "challenge B consumption"):
        raise CheckFailure(
            "recovery race challenges were not consumed together"
        )
    if session_row(cid, schema, old_session) != old_session_row:
        raise CheckFailure("recovery race changed old session row")
    assert_generic_denied_no_change(
        cid,
        schema,
        resolve_session_sql(schema, old_session),
        "resolve old session after recovery race",
    )
    race_counts = counts(cid, schema)
    if (
        race_counts["accounts"] != 1
        or race_counts["sessions"] != 1
        or race_counts["active_sessions"] != 0
    ):
        raise CheckFailure(
            "recovery race left account or session effects"
        )
    if len(identity_snapshot(cid, schema)[2]) != 2:
        raise CheckFailure(
            "recovery race left unexpected challenge rows"
        )

    fresh = assert_issued(
        call_json(
            cid,
            issue_session_sql(schema, alice_id),
            "issue fresh Alice session after race",
        ),
        2,
    )
    assert_allowed(
        call_json(
            cid,
            resolve_session_sql(schema, fresh),
            "resolve fresh Alice session after race",
        ),
        alice_id,
        2,
    )
    after_counts = counts(cid, schema)
    if (
        after_counts["sessions"] != 2
        or after_counts["active_sessions"] != 1
    ):
        raise CheckFailure("fresh race session counts are unexpected")
    for challenge_id, label in (
        (challenge_a, "recovery race replay A"),
        (challenge_b, "recovery race replay B"),
    ):
        assert_generic_denied_no_change(
            cid,
            schema,
            finish_recovery_sql(
                schema, challenge_id, RECOVERY_CONTEXT, ALICE
            ),
            label,
        )
    if account_generation(cid, schema, alice_id) != 2:
        raise CheckFailure(
            "recovery race replay changed Alice generation"
        )


def case_race_recovery_and_revoke_all(
    cid: str, schema: str
) -> None:
    alice_id, alice_session = create_account_with_session(
        cid, schema, ALICE
    )
    bob_id, bob_session = create_account_with_session(cid, schema, BOB)
    alice_session_before = session_row(cid, schema, alice_session)
    bob_session_before = session_row(cid, schema, bob_session)
    alice_recovery = uuid.uuid4()
    bob_recovery = uuid.uuid4()
    seed_account_challenge(
        cid,
        schema,
        alice_recovery,
        purpose="recovery",
        context=RECOVERY_CONTEXT,
        subject=ALICE,
        account_id=alice_id,
        observed_generation=1,
    )
    seed_account_challenge(
        cid,
        schema,
        bob_recovery,
        purpose="recovery",
        context=RECOVERY_CONTEXT,
        subject=BOB,
        account_id=bob_id,
        observed_generation=1,
    )
    bob_challenge_before = account_challenge_row(
        cid, schema, bob_recovery
    )
    app = f"lumio-{schema}"

    # Scenario (a): Alice recovery holds the account lock; revoke-all waits.
    a_holder = PsqlSession(cid, app)
    a_waiter = PsqlSession(cid, app)
    try:
        a_holder.send("BEGIN")
        a_holder_pid = int(
            a_holder.scalar("SELECT pg_backend_pid();")
        )
        assert_reauthenticate(
            a_holder.json_query(
                finish_recovery_sql(
                    schema, alice_recovery, RECOVERY_CONTEXT, ALICE
                )
            )
        )
        a_waiter.send("BEGIN")
        a_waiter_pid = int(
            a_waiter.scalar("SELECT pg_backend_pid();")
        )
        marker = a_waiter.send_async(
            revoke_all_sessions_sql(schema, alice_session, True)
        )
        wait_blocked(cid, a_waiter_pid, a_holder_pid)

        a_holder.send("COMMIT")
        holder_snapshot = identity_snapshot(cid, schema)
        denied = a_waiter.await_json(marker)
        assert_denied_generic(denied, "revoke-all recovery waiter")
        a_waiter.send("COMMIT")
        if identity_snapshot(cid, schema) != holder_snapshot:
            raise CheckFailure("revoke-all waiter changed Alice state")
    finally:
        a_holder.close()
        a_waiter.close()

    if account_generation(cid, schema, alice_id) != 2:
        raise CheckFailure(
            "Alice recovery race did not end at generation 2"
        )
    if account_generation(cid, schema, bob_id) != 1:
        raise CheckFailure(
            "Alice recovery race changed Bob generation"
        )
    if not account_challenge_consumed_before_expiry(
        cid, schema, alice_recovery
    ):
        raise CheckFailure("Alice recovery challenge was not consumed")
    assert_generic_denied_no_change(
        cid,
        schema,
        resolve_session_sql(schema, alice_session),
        "resolve Alice session after recovery race",
    )
    if session_row(cid, schema, alice_session) != alice_session_before:
        raise CheckFailure("Alice recovery race changed session row")
    if session_row(cid, schema, bob_session) != bob_session_before:
        raise CheckFailure("Alice recovery race changed Bob session row")
    if (
        account_challenge_row(cid, schema, bob_recovery)
        != bob_challenge_before
    ):
        raise CheckFailure("Alice recovery race changed Bob challenge")
    assert_allowed(
        call_json(
            cid,
            resolve_session_sql(schema, bob_session),
            "resolve Bob session after Alice race",
        ),
        bob_id,
        1,
    )

    # Scenario (b): Bob revoke-all holds the account lock; recovery waits.
    b_holder = PsqlSession(cid, app)
    b_waiter = PsqlSession(cid, app)
    try:
        b_holder.send("BEGIN")
        b_holder_pid = int(
            b_holder.scalar("SELECT pg_backend_pid();")
        )
        assert_closed(
            b_holder.json_query(
                revoke_all_sessions_sql(schema, bob_session, True)
            ),
            "Bob revoke-all holder",
        )
        b_waiter.send("BEGIN")
        b_waiter_pid = int(
            b_waiter.scalar("SELECT pg_backend_pid();")
        )
        marker = b_waiter.send_async(
            finish_recovery_sql(
                schema, bob_recovery, RECOVERY_CONTEXT, BOB
            )
        )
        wait_blocked(cid, b_waiter_pid, b_holder_pid)

        b_holder.send("COMMIT")
        holder_snapshot = identity_snapshot(cid, schema)
        denied = b_waiter.await_json(marker)
        assert_denied_generic(denied, "recovery revoke-all waiter")
        b_waiter.send("COMMIT")
        if identity_snapshot(cid, schema) != holder_snapshot:
            raise CheckFailure("recovery waiter changed Bob state")
    finally:
        b_holder.close()
        b_waiter.close()

    if account_generation(cid, schema, bob_id) != 2:
        raise CheckFailure(
            "Bob revoke-all race did not end at generation 2"
        )
    if account_generation(cid, schema, alice_id) != 2:
        raise CheckFailure(
            "Bob revoke-all race changed Alice generation"
        )
    if account_challenge_consumed(cid, schema, bob_recovery):
        raise CheckFailure(
            "Bob revoke-all race consumed recovery challenge"
        )
    if (
        account_challenge_row(cid, schema, bob_recovery)
        != bob_challenge_before
    ):
        raise CheckFailure("Bob revoke-all race changed Bob challenge row")
    if session_row(cid, schema, bob_session) != bob_session_before:
        raise CheckFailure("Bob revoke-all race changed session row")
    assert_generic_denied_no_change(
        cid,
        schema,
        resolve_session_sql(schema, bob_session),
        "resolve Bob stale session after revoke-all race",
    )
    fresh_bob = assert_issued(
        call_json(
            cid,
            issue_session_sql(schema, bob_id),
            "issue Bob generation-2 session",
        ),
        2,
    )
    assert_allowed(
        call_json(
            cid,
            resolve_session_sql(schema, fresh_bob),
            "resolve fresh Bob generation-2 session",
        ),
        bob_id,
        2,
    )
    if account_challenge_consumed(cid, schema, bob_recovery):
        raise CheckFailure(
            "fresh Bob session consumed recovery challenge"
        )
    if (
        account_challenge_row(cid, schema, bob_recovery)
        != bob_challenge_before
    ):
        raise CheckFailure(
            "fresh Bob session changed challenge row"
        )


def case_recovery_deadline_after_lock(cid: str, schema: str) -> None:
    alice_id, old_session = create_account_with_session(cid, schema, ALICE)
    old_session_row = session_row(cid, schema, old_session)
    challenge = uuid.uuid4()
    seed_account_challenge(
        cid,
        schema,
        challenge,
        purpose="recovery",
        context=RECOVERY_CONTEXT,
        subject=ALICE,
        account_id=alice_id,
        observed_generation=1,
    )
    app = f"lumio-{schema}"
    holder = PsqlSession(cid, app)
    waiter = PsqlSession(cid, app)
    try:
        holder.send("BEGIN")
        holder_pid = int(holder.scalar("SELECT pg_backend_pid();"))
        new_session = assert_issued(
            holder.json_query(issue_session_sql(schema, alice_id)),
            1,
        )

        waiter.send("BEGIN")
        waiter_pid = int(waiter.scalar("SELECT pg_backend_pid();"))
        marker = waiter.send_async(
            finish_recovery_sql(
                schema, challenge, RECOVERY_CONTEXT, ALICE
            )
        )
        wait_blocked(cid, waiter_pid, holder_pid)

        lines = run_psql_ok(
            cid,
            f"UPDATE {schema}.account_challenge"
            " SET expires_at = clock_timestamp() - interval '1 second'"
            f" WHERE id = {uuid_lit(challenge)} RETURNING id::text;",
        )
        if lines != [str(challenge)]:
            raise CheckFailure("challenge expiry update did not commit")

        holder.send("COMMIT")
        holder_snapshot = identity_snapshot(cid, schema)
        denied = waiter.await_json(marker)
        assert_denied_generic(denied, "deadline recovery waiter")
        waiter.send("COMMIT")
        if identity_snapshot(cid, schema) != holder_snapshot:
            raise CheckFailure(
                "deadline waiter changed committed state"
            )
    finally:
        holder.close()
        waiter.close()

    if account_generation(cid, schema, alice_id) != 1:
        raise CheckFailure("deadline recovery changed Alice generation")
    if account_challenge_consumed(cid, schema, challenge):
        raise CheckFailure("deadline recovery consumed the challenge")
    if session_row(cid, schema, old_session) != old_session_row:
        raise CheckFailure("deadline recovery changed old session row")
    assert_allowed(
        call_json(
            cid,
            resolve_session_sql(schema, new_session),
            "resolve new session after deadline recovery",
        ),
        alice_id,
        1,
    )
    assert_allowed(
        call_json(
            cid,
            resolve_session_sql(schema, old_session),
            "resolve old session after deadline recovery",
        ),
        alice_id,
        1,
    )
    final_counts = counts(cid, schema)
    if (
        final_counts["accounts"] != 1
        or final_counts["sessions"] != 2
        or final_counts["active_sessions"] != 2
    ):
        raise CheckFailure(
            "deadline recovery left session or account effects"
        )
    if len(identity_snapshot(cid, schema)[2]) != 1:
        raise CheckFailure(
            "deadline recovery left unexpected challenge rows"
        )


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
        "account_challenge|p|id",
        "provider_identity|p|provider,subject",
        "registration_challenge|p|id",
        "channel|p|id",
        "channel|u|handle",
        "default_channel|p|account_id",
        "default_channel|u|channel_id",
        "channel_member|p|channel_id,account_id",
        "account_session|p|id",
        "initiation_context|p|ref",
        "command_identity|p|id",
        "command_identity|u|context_ref,action,operation_key",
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

    lines = run_psql_ok(
        cid,
        "SELECT column_name FROM information_schema.columns"
        f" WHERE table_schema = {sql_str(schema)}"
        " AND table_name = 'command_identity'"
        " ORDER BY column_name;",
    )
    if set(lines) != set(COMMAND_COLUMNS):
        raise CheckFailure("command identity columns are unexpected")
    lines = run_psql_ok(
        cid,
        "SELECT column_name FROM information_schema.columns"
        f" WHERE table_schema = {sql_str(schema)}"
        " AND table_name = 'account_challenge'"
        " ORDER BY column_name;",
    )
    if set(lines) != set(ACCOUNT_CHALLENGE_COLUMNS):
        raise CheckFailure("account challenge columns are unexpected")
    lines = run_psql_ok(
        cid,
        "SELECT count(*)::text FROM information_schema.columns"
        f" WHERE table_schema = {sql_str(schema)}"
        " AND table_name IN ('command_identity', 'account_challenge')"
        " AND (lower(column_name) LIKE '%token%'"
        " OR lower(column_name) LIKE '%cookie%'"
        " OR lower(column_name) LIKE '%proof%'"
        " OR lower(column_name) LIKE '%credential%'"
        " OR lower(column_name) LIKE '%secret%'"
        " OR lower(column_name) LIKE '%password%');",
    )
    if not lines or lines[-1] != "0":
        raise CheckFailure(
            "fixture tables have credential-like columns"
        )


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
            ("command_contract", case_command_contract),
            ("race_command_duplicate", case_race_command_duplicate),
            ("race_command_conflict", case_race_command_conflict),
            ("command_rollback_release", case_command_rollback_release),
            (
                "command_injected_failure_retry",
                case_command_injected_failure_retry,
            ),
            (
                "command_authority_revocation",
                case_command_authority_revocation,
            ),
            (
                "command_natural_uniqueness",
                case_command_natural_uniqueness,
            ),
            (
                "session_resolution_and_end",
                case_session_resolution_and_end,
            ),
            (
                "session_revoke_all_generation",
                case_session_revoke_all_generation,
            ),
            (
                "recovery_generation_invalidation",
                case_recovery_generation_invalidation,
            ),
            ("race_recovery_challenges", case_race_recovery_challenges),
            (
                "race_recovery_and_revoke_all",
                case_race_recovery_and_revoke_all,
            ),
            (
                "recovery_deadline_after_lock",
                case_recovery_deadline_after_lock,
            ),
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
