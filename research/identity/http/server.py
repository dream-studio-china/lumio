"""Synthetic loopback HTTP transport probe for TASK-29 research.

This is an isolated, disposable research fixture using only the Python
standard library. It is not production Core, must never be imported by apps/,
and must not be reused as an authentication library.

It validates the browser transport boundary of the first scoped entry
operations from the draft client contract:

  POST /api/v1/identity/guests         guest.start
  POST /api/v1/identity/registrations  registration.start
  POST /api/v1/identity/exchanges      identity.exchange

Fixture-only browser probe route, explicitly NOT part of the API contract:

  GET /probe    HTML with synthetic context/CSRF meta tags. These tokens are
                synthetic loopback bootstrap stand-ins for research probes,
                not production token issuance. No external resources.

Out-of-band synthetic proofs are retained only in server/testing memory for
in-process lookup, and optionally appended to a mode-0600 proof file for
CLI/browser out-of-band delivery as canonical ASCII lines
`<challenge_id> <proof>\n`. Proofs never appear in HTTP responses, headers,
logs, stdout or stderr, and there is no HTTP proof route. Proof-file fsync is
a local fixture-only durability aid, not a production durability guarantee.

Limits and explicit non-claims:
- No browser, TLS, CORS/preflight, real CSRF cryptography, real UUID
  randomness for subjects, provider verification, database, or persistence.
- State is in-memory, per-server and protected by a process-local lock. The
  injectable clock defaults to wall time truncated to whole seconds; tests use
  an explicit synthetic clock for exclusive-deadline boundaries.
- Idempotency-Key is checked only as a canonical lowercase UUID. Command
  replay, conflict, digest and scope semantics are deliberately NOT modeled.
- Status mapping is synthetic within declared contract codes:
  400 invalid_request, 403 forbidden, 404 not_found, 409 state_conflict,
  422 invalid_input, 429 rate_limited, 503 temporarily_unavailable
  (unexpected failure only).
- The deterministic per-context abuse limit/window is a synthetic fixture
  guard, not a production distributed abuse control. Once request-bound
  header prechecks and JSON object parsing succeed, one attempt is recorded
  for the resolved context before operation-specific validation, challenge
  lookup, proof verification or identity conflict checks. Header/binding
  refusals and malformed JSON do not consume the context quota; an exhausted
  context returns 429 before semantic decisions.
- Synthetic credential/proof sequence values are never rewound or reused
  after a failed or ambiguous out-of-band delivery. A failed proof-file write
  returns a generic 503 with no challenge row, binding or effect. An orphan
  proof-file line from a partial or ambiguous write can never be bound or
  exchanged; every retry receives a fresh proof value.
- Logs contain only fixed operation, status, code and correlation_id fields.
  Cookies, bearer tokens, proofs, raw headers, paths, queries and bodies are
  never logged or echoed. Synthetic credentials come from an independent
  source that does not derive them from stored identifiers.
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import math
import os
import secrets
import signal
import stat
import sys
import threading
import time
import uuid
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import formatdate
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOST = "127.0.0.1"
DEFAULT_GUEST_LIFETIME = 300
MAX_GUEST_LIFETIME = 3600
CHALLENGE_LIFETIME = 600
SESSION_LIFETIME = 3600
MAX_BODY_BYTES = 65536
DEFAULT_SOCKET_TIMEOUT = 10.0
MAX_SOCKET_TIMEOUT = 300.0
DEFAULT_ABUSE_LIMIT = 100
DEFAULT_ABUSE_WINDOW = 60

GUEST_PATH = "/api/v1/identity/guests"
REGISTRATION_PATH = "/api/v1/identity/registrations"
EXCHANGE_PATH = "/api/v1/identity/exchanges"
PROBE_PATH = "/probe"

ROUTES = {
    ("POST", GUEST_PATH): "guest.start",
    ("POST", REGISTRATION_PATH): "registration.start",
    ("POST", EXCHANGE_PATH): "identity.exchange",
}
SECURITY_HEADERS = (
    "X-Lumio-Context",
    "X-CSRF-Token",
    "Authorization",
    "Origin",
)
PROBLEM_SPECS = {
    400: ("invalid_request", "invalid request"),
    403: ("forbidden", "forbidden"),
    404: ("not_found", "not found"),
    409: ("state_conflict", "state conflict"),
    422: ("invalid_input", "invalid input"),
    429: ("rate_limited", "rate limited"),
    503: ("temporarily_unavailable", "temporarily unavailable"),
}


def rfc3339(seconds: int) -> str:
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat().replace(
        "+00:00", "Z"
    )


def normalize_email(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError
    value = value.strip()
    if not 3 <= len(value) <= 254 or value.count("@") != 1:
        raise ValueError
    local, domain = value.split("@")
    if not local or not domain or any(character.isspace() for character in value):
        raise ValueError
    return value.casefold()


def valid_lowercase_uuid(value: object) -> bool:
    if not isinstance(value, str) or len(value) != 36:
        return False
    try:
        parsed = uuid.UUID(value)
    except ValueError:
        return False
    return str(parsed) == value


def valid_uuid_syntax(value: object) -> bool:
    if not isinstance(value, str):
        return False
    try:
        uuid.UUID(value)
    except ValueError:
        return False
    return True


def _parse_json_object(data: bytes | None) -> dict | None:
    if data is None:
        return None
    try:
        text = data.decode("utf-8")
        parsed = json.loads(
            text,
            parse_constant=lambda _value: (_ for _ in ()).throw(ValueError()),
        )
    except (UnicodeDecodeError, ValueError, TypeError):
        return None
    return parsed if type(parsed) is dict else None


def _header_values(headers, name: str) -> list[str]:
    values = headers.get_all(name)
    if values is None:
        return []
    return list(values)


def _parse_cookies(cookie_headers: list[str]) -> list[tuple[str, str]]:
    cookies: list[tuple[str, str]] = []
    for header in cookie_headers:
        for part in header.split(";"):
            part = part.strip()
            if not part:
                continue
            name, separator, value = part.partition("=")
            name = name.strip()
            if not name:
                continue
            cookies.append((name, value.strip() if separator else ""))
    return cookies


@dataclass(frozen=True)
class LogEntry:
    operation: str
    status: int
    code: str
    correlation_id: str


@dataclass
class GuestRecord:
    reference: str
    context_ref: str
    expires_at: int
    revoked: bool = False


@dataclass
class Challenge:
    id: str
    purpose: str
    context_ref: str
    method: str
    subject: str
    expires_at: int
    consumed_at: int | None = None


@dataclass
class Account:
    id: str
    status: str = "active"
    session_generation: int = 1


@dataclass
class Channel:
    id: str
    account_id: str
    state: str = "active"


@dataclass
class Membership:
    channel_id: str
    account_id: str
    role: str = "owner"


@dataclass
class AccountSession:
    id: str
    account_id: str
    expires_at: int
    generation: int = 1
    revoked_at: int | None = None


@dataclass(frozen=True)
class ServiceResult:
    status: int
    headers: tuple[tuple[str, str], ...]
    body: bytes
    code: str


class InvalidProof(Exception):
    pass


class ProofFileWriter:
    """Out-of-band proof file writer with safe path validation and append."""

    def __init__(self, path) -> None:
        try:
            raw = os.fspath(path)
        except TypeError:
            raise ValueError("unsafe proof file path") from None
        if not isinstance(raw, str) or not raw or "\x00" in raw:
            raise ValueError("unsafe proof file path")
        self._path = raw
        parent = os.path.dirname(os.path.abspath(raw)) or "."
        try:
            parent_stat = os.stat(parent)
        except OSError:
            raise ValueError("unsafe proof file path") from None
        if not stat.S_ISDIR(parent_stat.st_mode):
            raise ValueError("unsafe proof file path")
        try:
            existing = os.lstat(raw)
        except FileNotFoundError:
            existing = None
        except OSError:
            raise ValueError("unsafe proof file path") from None
        if existing is not None:
            if stat.S_ISLNK(existing.st_mode) or not stat.S_ISREG(
                existing.st_mode
            ):
                raise ValueError("unsafe proof file path")
            if existing.st_mode & 0o077:
                raise ValueError("unsafe proof file path")
        flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW
        try:
            fd = os.open(raw, flags, 0o600)
        except OSError:
            raise ValueError("unsafe proof file path") from None
        try:
            opened = os.fstat(fd)
            if not stat.S_ISREG(opened.st_mode) or opened.st_mode & 0o077:
                raise ValueError("unsafe proof file path")
            os.fchmod(fd, 0o600)
        except BaseException:
            os.close(fd)
            raise
        self._fd: int | None = fd

    def append(self, challenge_id: str, proof: str) -> None:
        if self._fd is None:
            raise OSError("proof file is closed")
        line = f"{challenge_id} {proof}\n"
        data = line.encode("ascii")
        total = 0
        while total < len(data):
            written = os.write(self._fd, data[total:])
            if written <= 0:
                raise OSError("short proof write")
            total += written
        os.fsync(self._fd)

    def close(self) -> None:
        fd = self._fd
        if fd is None:
            return
        self._fd = None
        try:
            os.close(fd)
        except OSError:
            pass


class SyntheticCredentials:
    """Independent opaque synthetic credential source, never derived from IDs."""

    def __init__(self) -> None:
        self._seed = secrets.token_bytes(32)
        self._sequence = 0

    @property
    def issued(self) -> int:
        return self._sequence

    def issue(self, kind: str) -> str:
        self._sequence += 1
        digest = hashlib.sha256(
            self._seed
            + b"|"
            + kind.encode("ascii")
            + b"|"
            + str(self._sequence).encode("ascii")
        ).hexdigest()
        return f"synthetic-{kind}-{digest}"


class SyntheticProofs:
    """Out-of-band synthetic proof adapter; proofs never enter logs/responses."""

    def __init__(self, credentials: SyntheticCredentials) -> None:
        self._credentials = credentials
        self._bound: dict[str, tuple[str, str]] = {}
        self._delivered: dict[str, str] = {}
        self.issued = 0

    def prepare(self) -> str:
        return self._credentials.issue("proof")

    def bind(self, challenge_id: str, subject: str, proof: str) -> None:
        self._bound[proof] = (challenge_id, subject)
        self._delivered[challenge_id] = proof
        self.issued += 1

    def issue(self, challenge_id: str, subject: str) -> str:
        proof = self.prepare()
        self.bind(challenge_id, subject, proof)
        return proof

    def proof_for(self, challenge_id: str) -> str | None:
        return self._delivered.get(challenge_id)

    def verify(self, challenge_id: str, proof: str) -> str:
        try:
            bound_challenge, subject = self._bound[proof]
        except (KeyError, TypeError):
            raise InvalidProof from None
        if bound_challenge != challenge_id:
            raise InvalidProof
        return subject


class ProbeService:
    """Serialized in-memory state and HTTP-independent request evaluation."""

    def __init__(
        self,
        *,
        clock,
        lifetime: int,
        proof_writer: ProofFileWriter | None = None,
        abuse_limit: int = DEFAULT_ABUSE_LIMIT,
        abuse_window: int = DEFAULT_ABUSE_WINDOW,
    ) -> None:
        self._clock = clock
        self._lifetime = lifetime
        self._proof_writer = proof_writer
        self._abuse_limit = abuse_limit
        self._abuse_window = abuse_window
        self._lock = threading.RLock()
        self._credentials = SyntheticCredentials()
        self._proofs = SyntheticProofs(self._credentials)
        self._contexts: dict[str, str] = {}
        self._csrf_tokens: dict[str, str] = {}
        self._guests: dict[str, GuestRecord] = {}
        self._guest_credentials: dict[str, str] = {}
        self._challenges: dict[str, Challenge] = {}
        self._accounts: dict[str, Account] = {}
        self._identities: dict[tuple[str, str], str] = {}
        self._channels: dict[str, Channel] = {}
        self._memberships: dict[tuple[str, str], Membership] = {}
        self._default_channels: dict[str, str] = {}
        self._sessions: dict[str, AccountSession] = {}
        self._access_tokens: dict[str, str] = {}
        self._abuse: dict[str, tuple[int, int]] = {}
        self._effects: Counter[str] = Counter()
        self._logs: list[LogEntry] = []
        self._sequence = 0
        self.origin: str | None = None

        self._context_token = self._credentials.issue("context-token")
        self._context_ref = "ctx-initiation-1"
        self._contexts[self._context_token] = self._context_ref
        self._csrf_token = self._credentials.issue("csrf-token")
        self._csrf_tokens[self._csrf_token] = self._context_ref

    @property
    def context_token(self) -> str:
        return self._context_token

    @property
    def context_ref(self) -> str:
        return self._context_ref

    @property
    def csrf_token(self) -> str:
        return self._csrf_token

    @property
    def logs(self) -> tuple[LogEntry, ...]:
        with self._lock:
            return tuple(self._logs)

    def _now(self) -> int:
        value = self._clock()
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise TypeError("clock must return epoch seconds")
        return int(value)

    def _next_id(self) -> str:
        self._sequence += 1
        return str(uuid.UUID(int=self._sequence))

    @staticmethod
    def _correlation_id() -> str:
        return str(uuid.uuid4())

    def _log(self, operation: str, result: ServiceResult, correlation_id: str) -> None:
        self._logs.append(
            LogEntry(operation, result.status, result.code, correlation_id)
        )

    @staticmethod
    def _success(
        status: int,
        body: dict[str, object],
        extra_headers: tuple[tuple[str, str], ...] = (),
    ) -> ServiceResult:
        encoded = json.dumps(
            body, separators=(",", ":"), ensure_ascii=True
        ).encode("ascii")
        return ServiceResult(
            status,
            (
                ("Cache-Control", "no-store"),
                ("Content-Type", "application/json"),
                *extra_headers,
            ),
            encoded,
            "ok",
        )

    @staticmethod
    def _problem(
        status: int,
        correlation_id: str,
        *,
        retry_after: int | None = None,
    ) -> ServiceResult:
        code, message = PROBLEM_SPECS[status]
        encoded = json.dumps(
            {
                "code": code,
                "message": message,
                "correlation_id": correlation_id,
            },
            separators=(",", ":"),
            ensure_ascii=True,
        ).encode("ascii")
        headers: list[tuple[str, str]] = [
            ("Cache-Control", "no-store"),
            ("Content-Type", "application/problem+json"),
        ]
        if status == 429:
            headers.append(
                ("Retry-After", str(max(1, int(retry_after or 1))))
            )
        return ServiceResult(
            status,
            tuple(headers),
            encoded,
            code,
        )

    def _abuse_denial_locked(
        self, context_ref: str, now: int, correlation_id: str
    ) -> ServiceResult | None:
        state = self._abuse.get(context_ref)
        if state is None:
            return None
        window_start, count = state
        if now >= window_start + self._abuse_window:
            return None
        if count >= self._abuse_limit:
            retry_after = max(1, window_start + self._abuse_window - now)
            return self._problem(
                429, correlation_id, retry_after=retry_after
            )
        return None

    def _record_abuse_locked(self, context_ref: str, now: int) -> None:
        state = self._abuse.get(context_ref)
        if state is None or now >= state[0] + self._abuse_window:
            self._abuse[context_ref] = (now, 1)
        else:
            self._abuse[context_ref] = (state[0], state[1] + 1)

    # ----- test-only setup and inspection hooks (never HTTP routes) -----

    def add_context_for_test(self) -> tuple[str, str, str]:
        with self._lock:
            existing_refs = set(self._contexts.values())
            index = len(existing_refs) + 1
            ref = f"ctx-initiation-{index}"
            while ref in existing_refs:
                index += 1
                ref = f"ctx-initiation-{index}"
            token = self._credentials.issue("context-token")
            csrf = self._credentials.issue("csrf-token")
            self._contexts[token] = ref
            self._csrf_tokens[csrf] = ref
            return token, ref, csrf

    def seed_challenge_for_test(
        self,
        *,
        purpose: str = "signin",
        context_ref: str | None = None,
        subject: str = "alice@example.test",
        method: str = "email",
    ) -> tuple[str, str]:
        with self._lock:
            normalized = normalize_email(subject)
            resolved_context = (
                self._context_ref if context_ref is None else context_ref
            )
            if resolved_context not in set(self._contexts.values()):
                raise ValueError("unknown context reference")
            challenge_id = self._next_id()
            self._challenges[challenge_id] = Challenge(
                challenge_id,
                purpose,
                resolved_context,
                method,
                normalized,
                self._now() + CHALLENGE_LIFETIME,
            )
            proof = self._proofs.issue(challenge_id, normalized)
            return challenge_id, proof

    def revoke_guest_for_test(self, cookie_value: str) -> bool:
        with self._lock:
            reference = self._guest_credentials.get(cookie_value)
            guest = self._guests.get(reference) if reference else None
            if guest is None:
                return False
            guest.revoked = True
            return True

    def proof_for_test(self, challenge_id: str) -> str | None:
        with self._lock:
            return self._proofs.proof_for(challenge_id)

    def snapshot(self) -> dict[str, object]:
        """Non-secret state inspection for tests; excludes logs and credentials."""
        with self._lock:
            return {
                "sequence": self._sequence,
                "credentials_issued": self._credentials.issued,
                "proofs_issued": self._proofs.issued,
                "contexts": tuple(sorted(set(self._contexts.values()))),
                "csrf_count": len(self._csrf_tokens),
                "guests": tuple(
                    sorted(
                        (g.reference, g.context_ref, g.expires_at, g.revoked)
                        for g in self._guests.values()
                    )
                ),
                "guest_credentials_count": len(self._guest_credentials),
                "challenges": tuple(
                    sorted(
                        (
                            c.id,
                            c.purpose,
                            c.context_ref,
                            c.method,
                            c.subject,
                            c.expires_at,
                            c.consumed_at,
                        )
                        for c in self._challenges.values()
                    )
                ),
                "accounts": tuple(
                    sorted(
                        (a.id, a.status, a.session_generation)
                        for a in self._accounts.values()
                    )
                ),
                "identities": tuple(
                    sorted(self._identities.items())
                ),
                "channels": tuple(
                    sorted(
                        (c.id, c.account_id, c.state)
                        for c in self._channels.values()
                    )
                ),
                "memberships": tuple(
                    sorted(
                        (key[0], key[1], member.role)
                        for key, member in self._memberships.items()
                    )
                ),
                "default_channels": tuple(
                    sorted(self._default_channels.items())
                ),
                "sessions": tuple(
                    sorted(
                        (
                            s.id,
                            s.account_id,
                            s.expires_at,
                            s.generation,
                            s.revoked_at,
                        )
                        for s in self._sessions.values()
                    )
                ),
                "access_tokens_count": len(self._access_tokens),
                "abuse": tuple(
                    sorted(
                        (context_ref, window_start, count)
                        for context_ref, (window_start, count)
                        in self._abuse.items()
                    )
                ),
                "effects": tuple(sorted(self._effects.items())),
            }

    # ----- HTTP request handling -----

    def handle_unmatched(self) -> ServiceResult:
        with self._lock:
            correlation_id = self._correlation_id()
            result = self._problem(404, correlation_id)
            self._log("unmatched", result, correlation_id)
            return result

    def handle_transport_error(self) -> ServiceResult:
        with self._lock:
            correlation_id = self._correlation_id()
            result = self._problem(400, correlation_id)
            self._log("unmatched", result, correlation_id)
            return result

    def handle_internal_failure(self) -> ServiceResult:
        with self._lock:
            correlation_id = self._correlation_id()
            result = self._problem(503, correlation_id)
            self._log("unmatched", result, correlation_id)
            return result

    def handle_probe(self) -> ServiceResult:
        with self._lock:
            correlation_id = self._correlation_id()
            document = (
                "<!doctype html>\n"
                '<html lang="en">\n'
                "<head>\n"
                '<meta charset="utf-8">\n'
                f'<meta name="lumio-context-token" '
                f'content="{html.escape(self._context_token, quote=True)}">\n'
                f'<meta name="lumio-csrf-token" '
                f'content="{html.escape(self._csrf_token, quote=True)}">\n'
                "<title>Lumio identity transport probe</title>\n"
                "</head>\n"
                "<body><p>Synthetic loopback probe fixture. Context and CSRF "
                "meta tokens are synthetic loopback bootstrap stand-ins, not "
                "production token issuance. Not a production page.</p></body>\n"
                "</html>\n"
            ).encode("utf-8")
            result = ServiceResult(
                200,
                (
                    ("Cache-Control", "no-store"),
                    ("Content-Type", "text/html; charset=utf-8"),
                ),
                document,
                "ok",
            )
            self._log("probe", result, correlation_id)
            return result

    def precheck_identity(
        self, operation: str, headers
    ) -> tuple[str, ServiceResult | None]:
        with self._lock:
            correlation_id = self._correlation_id()
            _context_ref, _now, error = self._precheck_headers_locked(
                headers, correlation_id
            )
            if error is not None:
                self._log(operation, error, correlation_id)
            return correlation_id, error

    def handle_identity(
        self,
        operation: str,
        headers,
        correlation_id: str,
        body_bytes: bytes | None,
        body_error: bool,
    ) -> ServiceResult:
        with self._lock:
            # Revalidate every header/authority/expiry guard under lock after
            # the bounded body read so no check can go stale before an effect.
            context_ref, now, error = self._precheck_headers_locked(
                headers, correlation_id
            )
            if error is not None:
                result = error
            elif body_error:
                result = self._problem(400, correlation_id)
            else:
                data = _parse_json_object(body_bytes)
                if data is None:
                    result = self._problem(400, correlation_id)
                else:
                    # Once a JSON object is admitted for this context, record
                    # one abuse attempt before any operation-specific
                    # validation, challenge lookup, proof verification,
                    # conflict check or effect. An exhausted context returns
                    # 429 before all semantic decisions.
                    denial = self._abuse_denial_locked(
                        context_ref, now, correlation_id
                    )
                    if denial is not None:
                        result = denial
                    else:
                        self._record_abuse_locked(context_ref, now)
                        if operation == "guest.start":
                            result = self._guest_start_locked(
                                data, context_ref, now, correlation_id
                            )
                        elif operation == "registration.start":
                            result = self._registration_start_locked(
                                data, context_ref, now, correlation_id
                            )
                        else:
                            result = self._identity_exchange_locked(
                                data, context_ref, now, correlation_id
                            )
            self._log(operation, result, correlation_id)
            return result

    def _precheck_headers_locked(
        self, headers, correlation_id: str
    ) -> tuple[str | None, int, ServiceResult | None]:
        # 1. Duplicate security headers or duplicate lumio_guest cookie.
        for name in SECURITY_HEADERS:
            if len(_header_values(headers, name)) > 1:
                return None, 0, self._problem(403, correlation_id)
        cookie_headers = _header_values(headers, "Cookie")
        cookies = _parse_cookies(cookie_headers)
        guest_values = [
            value for name, value in cookies if name == "lumio_guest"
        ]
        if len(guest_values) > 1:
            return None, 0, self._problem(403, correlation_id)

        # 2. Exact server origin.
        origin_values = _header_values(headers, "Origin")
        if (
            len(origin_values) != 1
            or self.origin is None
            or origin_values[0] != self.origin
        ):
            return None, 0, self._problem(403, correlation_id)

        # 3. Recognized initiation context.
        context_values = _header_values(headers, "X-Lumio-Context")
        context_token = context_values[0] if len(context_values) == 1 else None
        context_ref = (
            self._contexts.get(context_token) if context_token else None
        )
        if context_ref is None:
            return None, 0, self._problem(403, correlation_id)

        now = self._now()

        # 4. Any presented cookie requires a CSRF token bound to the context.
        if cookie_headers:
            csrf_values = _header_values(headers, "X-CSRF-Token")
            csrf_token = csrf_values[0] if len(csrf_values) == 1 else None
            if not csrf_token or self._csrf_tokens.get(csrf_token) != context_ref:
                return None, 0, self._problem(403, correlation_id)

        # 5. Presented lumio_guest cookie must be live and context-bound.
        if guest_values:
            reference = self._guest_credentials.get(guest_values[0])
            guest = self._guests.get(reference) if reference else None
            if (
                guest is None
                or guest.revoked
                or now >= guest.expires_at
                or guest.context_ref != context_ref
            ):
                return None, 0, self._problem(403, correlation_id)

        # 6. Idempotency-Key format only (replay/conflict semantics not modeled).
        idempotency_values = _header_values(headers, "Idempotency-Key")
        if len(idempotency_values) != 1 or not valid_lowercase_uuid(
            idempotency_values[0]
        ):
            return None, 0, self._problem(400, correlation_id)

        # 7. Content-Type application/json, optional parameters allowed.
        content_type_values = _header_values(headers, "Content-Type")
        if len(content_type_values) != 1:
            return None, 0, self._problem(400, correlation_id)
        media_type = content_type_values[0].split(";", 1)[0].strip().lower()
        if media_type != "application/json":
            return None, 0, self._problem(400, correlation_id)

        return context_ref, now, None

    def _guest_start_locked(
        self,
        data: dict,
        context_ref: str,
        now: int,
        correlation_id: str,
    ) -> ServiceResult:
        if data != {}:
            return self._problem(400, correlation_id)
        reference = self._next_id()
        value = self._credentials.issue("guest-cookie")
        expires_at = now + self._lifetime
        self._guests[reference] = GuestRecord(
            reference, context_ref, expires_at
        )
        self._guest_credentials[value] = reference
        self._effects["guest.start"] += 1
        cookie = (
            f"lumio_guest={value}; Max-Age={self._lifetime}; "
            f"Expires={formatdate(expires_at, usegmt=True)}; Path=/; "
            "Secure; HttpOnly; SameSite=Lax"
        )
        return self._success(
            201,
            {"expires_at": rfc3339(expires_at)},
            (("Set-Cookie", cookie),),
        )

    def _registration_start_locked(
        self,
        data: dict,
        context_ref: str,
        now: int,
        correlation_id: str,
    ) -> ServiceResult:
        method = data.get("method")
        if not isinstance(method, str):
            return self._problem(400, correlation_id)
        if method == "email":
            if set(data) != {"method", "email"}:
                return self._problem(400, correlation_id)
            email = data["email"]
            if not isinstance(email, str):
                return self._problem(400, correlation_id)
            try:
                subject = normalize_email(email)
            except ValueError:
                return self._problem(422, correlation_id)
        elif method in ("google", "apple"):
            if set(data) != {"method"}:
                return self._problem(400, correlation_id)
            return self._problem(403, correlation_id)
        else:
            return self._problem(422, correlation_id)

        next_sequence = self._sequence + 1
        challenge_id = str(uuid.UUID(int=next_sequence))
        expires_at = now + CHALLENGE_LIFETIME
        proof = self._proofs.prepare()
        if self._proof_writer is not None:
            try:
                self._proof_writer.append(challenge_id, proof)
            except OSError:
                # Never rewind the credential sequence: an ambiguous append
                # may have exposed this proof out of band.
                return self._problem(503, correlation_id)
        self._proofs.bind(challenge_id, subject, proof)
        self._sequence = next_sequence
        self._challenges[challenge_id] = Challenge(
            challenge_id,
            "registration",
            context_ref,
            "email",
            subject,
            expires_at,
        )
        self._effects["registration.start"] += 1
        return self._success(
            202,
            {
                "challenge_id": challenge_id,
                "expires_at": rfc3339(expires_at),
            },
        )

    def _identity_exchange_locked(
        self,
        data: dict,
        context_ref: str,
        now: int,
        correlation_id: str,
    ) -> ServiceResult:
        if set(data) != {"challenge_id", "proof"}:
            return self._problem(400, correlation_id)
        challenge_id = data["challenge_id"]
        proof = data["proof"]
        if not isinstance(challenge_id, str) or not isinstance(proof, str):
            return self._problem(400, correlation_id)
        if not valid_uuid_syntax(challenge_id):
            return self._problem(422, correlation_id)
        if not 1 <= len(proof) <= 2048:
            return self._problem(422, correlation_id)

        challenge = self._challenges.get(challenge_id)
        if (
            challenge is None
            or challenge.purpose != "registration"
            or challenge.context_ref != context_ref
            or challenge.method != "email"
            or challenge.consumed_at is not None
            or now >= challenge.expires_at
        ):
            return self._problem(403, correlation_id)
        try:
            subject = self._proofs.verify(challenge_id, proof)
        except InvalidProof:
            return self._problem(403, correlation_id)
        if subject != challenge.subject:
            return self._problem(403, correlation_id)
        identity_key = ("email", subject)
        if identity_key in self._identities:
            return self._problem(409, correlation_id)

        # All validations passed; commit the single account graph atomically
        # under the process-local lock.
        account_id = self._next_id()
        channel_id = self._next_id()
        session_id = self._next_id()
        session_expires = now + SESSION_LIFETIME
        access_token = self._credentials.issue("access-token")

        challenge.consumed_at = now
        self._accounts[account_id] = Account(account_id)
        self._identities[identity_key] = account_id
        self._channels[channel_id] = Channel(channel_id, account_id)
        self._memberships[(channel_id, account_id)] = Membership(
            channel_id, account_id
        )
        self._default_channels[account_id] = channel_id
        self._sessions[session_id] = AccountSession(
            session_id, account_id, session_expires
        )
        self._access_tokens[access_token] = session_id
        self._effects["identity.exchange"] += 1
        return self._success(
            201,
            {
                "account_id": account_id,
                "session_id": session_id,
                "access_token": access_token,
                "expires_at": rfc3339(session_expires),
            },
        )


class _ProbeHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, probe: "ProbeServer") -> None:
        self.probe = probe
        super().__init__(address, _ProbeRequestHandler)

    def handle_error(self, request, client_address) -> None:
        # Suppress default tracebacks that could include request details.
        return None


class _ProbeRequestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "LumioProbe/1"

    def setup(self) -> None:
        super().setup()
        try:
            self.connection.settimeout(self.server.probe.socket_timeout)
        except OSError:
            pass

    def version_string(self) -> str:
        return "LumioProbe/1"

    def log_message(self, format, *args) -> None:
        return None

    def log_error(self, format, *args) -> None:
        return None

    def __getattr__(self, name):
        if name.startswith("do_"):
            return self._handle
        raise AttributeError(name)

    def send_error(self, code, message=None, explain=None) -> None:
        try:
            result = self.server.probe._service.handle_transport_error()
            self._send_result(result)
        except Exception:
            self.close_connection = True

    def _read_bounded_body(self) -> tuple[bytes | None, bool]:
        timeout = self.server.probe.socket_timeout
        try:
            if _header_values(self.headers, "Transfer-Encoding"):
                return None, True
            length_values = _header_values(self.headers, "Content-Length")
            if not length_values:
                return b"", False
            if len(length_values) != 1:
                return None, True
            raw = length_values[0].strip()
            if not raw.isdigit():
                return None, True
            length = int(raw)
            if length > MAX_BODY_BYTES:
                return None, True
            if length == 0:
                return b"", False
            deadline = time.monotonic() + timeout
            remaining = length
            chunks: list[bytes] = []
            while remaining > 0:
                left = deadline - time.monotonic()
                if left <= 0:
                    return None, True
                self.connection.settimeout(left)
                chunk = self.rfile.read1(min(remaining, 4096))
                if not chunk:
                    return None, True
                chunks.append(chunk)
                remaining -= len(chunk)
            return b"".join(chunks), False
        except (OSError, ValueError):
            return None, True
        finally:
            try:
                self.connection.settimeout(timeout)
            except OSError:
                pass

    def _drain_available_body(self) -> None:
        """Drain already-sent body bytes with a short bounded deadline."""
        try:
            if _header_values(self.headers, "Transfer-Encoding"):
                return
            lengths = _header_values(self.headers, "Content-Length")
            if len(lengths) != 1:
                return
            raw = lengths[0].strip()
            if not raw.isdigit():
                return
            remaining = min(int(raw), MAX_BODY_BYTES)
            if remaining <= 0:
                return
            original = self.connection.gettimeout()
            deadline = time.monotonic() + min(
                0.05, self.server.probe.socket_timeout
            )
            try:
                while remaining > 0:
                    left = deadline - time.monotonic()
                    if left <= 0:
                        break
                    self.connection.settimeout(left)
                    try:
                        chunk = self.rfile.read1(min(remaining, 4096))
                    except OSError:
                        break
                    if not chunk:
                        break
                    remaining -= len(chunk)
            finally:
                self.connection.settimeout(original)
        except Exception:
            return

    def _route(self) -> str:
        path = self.path.split("?", 1)[0]
        action = ROUTES.get((self.command, path))
        if action is not None:
            return action
        if self.command == "GET" and path == PROBE_PATH:
            return "probe"
        return "unmatched"

    def _handle(self) -> None:
        try:
            probe = self.server.probe
            service = probe._service
            operation = self._route()
            if operation == "probe":
                result = service.handle_probe()
            elif operation == "unmatched":
                self._drain_available_body()
                result = service.handle_unmatched()
            else:
                correlation_id, early = service.precheck_identity(
                    operation, self.headers
                )
                if early is not None:
                    self._drain_available_body()
                    result = early
                else:
                    body_bytes, body_error = self._read_bounded_body()
                    if body_error:
                        self._drain_available_body()
                    result = service.handle_identity(
                        operation,
                        self.headers,
                        correlation_id,
                        body_bytes,
                        body_error,
                    )
            self._send_result(result)
        except Exception:
            try:
                result = self.server.probe._service.handle_internal_failure()
                self._send_result(result)
            except Exception:
                self.close_connection = True

    def _send_result(self, result: ServiceResult) -> None:
        try:
            self.connection.settimeout(self.server.probe.socket_timeout)
        except OSError:
            pass
        try:
            self.send_response(result.status)
            for name, value in result.headers:
                self.send_header(name, value)
            self.send_header("Content-Length", str(len(result.body)))
            self.send_header("Connection", "close")
            self.end_headers()
            if getattr(self, "command", None) != "HEAD":
                self.wfile.write(result.body)
                self.wfile.flush()
        except OSError:
            pass
        finally:
            self.close_connection = True


def _positive_bounded_lifetime(value: object) -> int:
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or not 0 < value <= MAX_GUEST_LIFETIME
    ):
        raise ValueError("guest lifetime must be a bounded positive integer")
    return value


def _positive_config_int(value: object, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{name} must be a positive integer")
    return value


def _bounded_socket_timeout(value: object) -> float:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or not 0 < value <= MAX_SOCKET_TIMEOUT
    ):
        raise ValueError("socket timeout must be a bounded positive number")
    return float(value)


class ProbeServer:
    """In-process loopback ProbeServer with isolated synthetic state."""

    host = HOST

    def __init__(
        self,
        *,
        clock=None,
        lifetime: int = DEFAULT_GUEST_LIFETIME,
        proof_file=None,
        proof_writer=None,
        socket_timeout: float = DEFAULT_SOCKET_TIMEOUT,
        abuse_limit: int = DEFAULT_ABUSE_LIMIT,
        abuse_window: int = DEFAULT_ABUSE_WINDOW,
    ) -> None:
        self._lifetime = _positive_bounded_lifetime(lifetime)
        if clock is None:
            clock = time.time
        if not callable(clock):
            raise TypeError("clock must be callable")
        self._socket_timeout = _bounded_socket_timeout(socket_timeout)
        self._abuse_limit = _positive_config_int(
            abuse_limit, "abuse limit"
        )
        self._abuse_window = _positive_config_int(
            abuse_window, "abuse window"
        )
        self._clock = clock
        if proof_file is not None and proof_writer is not None:
            raise ValueError(
                "proof_file and proof_writer are mutually exclusive"
            )
        if proof_writer is not None:
            if not callable(getattr(proof_writer, "append", None)) or not callable(
                getattr(proof_writer, "close", None)
            ):
                raise TypeError("proof_writer must provide append and close")
            self._proof_writer = proof_writer
        elif proof_file is not None:
            self._proof_writer = ProofFileWriter(proof_file)
        else:
            self._proof_writer = None
        try:
            self._service = ProbeService(
                clock=clock,
                lifetime=self._lifetime,
                proof_writer=self._proof_writer,
                abuse_limit=self._abuse_limit,
                abuse_window=self._abuse_window,
            )
        except BaseException:
            if self._proof_writer is not None:
                self._proof_writer.close()
            raise
        self._lifecycle_lock = threading.Lock()
        self._httpd: _ProbeHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._port: int | None = None
        self._origin: str | None = None

    @property
    def lifetime(self) -> int:
        return self._lifetime

    @property
    def socket_timeout(self) -> float:
        return self._socket_timeout

    @property
    def abuse_limit(self) -> int:
        return self._abuse_limit

    @property
    def abuse_window(self) -> int:
        return self._abuse_window

    @property
    def context_token(self) -> str:
        return self._service.context_token

    @property
    def context_ref(self) -> str:
        return self._service.context_ref

    @property
    def csrf_token(self) -> str:
        return self._service.csrf_token

    @property
    def origin(self) -> str | None:
        return self._origin

    @property
    def port(self) -> int | None:
        return self._port

    @property
    def bound_address(self) -> tuple[str, int] | None:
        httpd = self._httpd
        if httpd is None:
            return None
        address = httpd.server_address
        return str(address[0]), int(address[1])

    @property
    def logs(self) -> tuple[LogEntry, ...]:
        return self._service.logs

    def snapshot(self) -> dict[str, object]:
        return self._service.snapshot()

    def add_context_for_test(self) -> tuple[str, str, str]:
        return self._service.add_context_for_test()

    def seed_challenge_for_test(
        self,
        *,
        purpose: str = "signin",
        context_ref: str | None = None,
        subject: str = "alice@example.test",
        method: str = "email",
    ) -> tuple[str, str]:
        return self._service.seed_challenge_for_test(
            purpose=purpose,
            context_ref=context_ref,
            subject=subject,
            method=method,
        )

    def revoke_guest_for_test(self, cookie_value: str) -> bool:
        return self._service.revoke_guest_for_test(cookie_value)

    def proof_for_test(self, challenge_id: str) -> str | None:
        return self._service.proof_for_test(challenge_id)

    def is_running(self) -> bool:
        thread = self._thread
        return thread is not None and thread.is_alive()

    def start(self) -> "ProbeServer":
        with self._lifecycle_lock:
            if self._httpd is not None:
                return self
            httpd = _ProbeHTTPServer((HOST, 0), self)
            port = int(httpd.server_address[1])
            origin = f"http://{HOST}:{port}"
            self._service.origin = origin
            self._httpd = httpd
            self._port = port
            self._origin = origin
            thread = threading.Thread(
                target=httpd.serve_forever,
                kwargs={"poll_interval": 0.05},
                name="lumio-probe-http",
                daemon=True,
            )
            self._thread = thread
            thread.start()
            return self

    def stop(self) -> None:
        with self._lifecycle_lock:
            httpd = self._httpd
            thread = self._thread
            writer = self._proof_writer
            self._httpd = None
            self._thread = None
            self._proof_writer = None
        try:
            if httpd is not None:
                try:
                    httpd.shutdown()
                finally:
                    httpd.server_close()
                    if thread is not None:
                        thread.join(timeout=5.0)
        finally:
            if writer is not None:
                writer.close()

    def __enter__(self) -> "ProbeServer":
        return self.start()

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.stop()


def _parse_lifetime_argument(value: str) -> int:
    if not isinstance(value, str) or not value.isdigit():
        raise argparse.ArgumentTypeError(
            "lifetime must be a positive integer"
        )
    parsed = int(value)
    if not 0 < parsed <= MAX_GUEST_LIFETIME:
        raise argparse.ArgumentTypeError(
            f"lifetime must be between 1 and {MAX_GUEST_LIFETIME}"
        )
    return parsed


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Disposable loopback identity transport probe (research only)."
    )
    parser.add_argument("--port-file", required=True)
    parser.add_argument("--lifetime", required=True, type=_parse_lifetime_argument)
    parser.add_argument("--proof-file", default=None)
    args = parser.parse_args(argv)
    if not isinstance(args.port_file, str) or not args.port_file.strip():
        parser.error("--port-file must be non-empty")
    if args.proof_file is not None and (
        not isinstance(args.proof_file, str) or not args.proof_file.strip()
    ):
        parser.error("--proof-file must be non-empty")
    return args


def main(argv=None) -> int:
    args = parse_args(argv)
    try:
        probe = ProbeServer(
            lifetime=args.lifetime, proof_file=args.proof_file
        )
    except (TypeError, ValueError, OSError):
        print("invalid probe configuration", file=sys.stderr)
        return 2

    stop_event = threading.Event()

    def _request_stop(signum, frame) -> None:
        stop_event.set()

    old_term = signal.signal(signal.SIGTERM, _request_stop)
    old_int = signal.signal(signal.SIGINT, _request_stop)
    exit_code = 0
    try:
        try:
            probe.start()
        except OSError:
            print("unable to start probe server", file=sys.stderr)
            return 2
        try:
            with open(args.port_file, "w", encoding="ascii") as stream:
                stream.write(str(probe.port))
        except OSError:
            print("unable to write port file", file=sys.stderr)
            return 2
        try:
            while not stop_event.wait(0.1):
                if not probe.is_running():
                    break
        except KeyboardInterrupt:
            pass
    finally:
        probe.stop()
        signal.signal(signal.SIGTERM, old_term)
        signal.signal(signal.SIGINT, old_int)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
