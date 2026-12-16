"""Synthetic command identity and replay model for TASK-29 research.

Never import into production. The fixture uses only the Python standard
library, in-memory serialized records and deterministic synthetic identifiers.
It models Idempotency-Key validation, scope by server-recognized initiation
context and action, canonical request digests, completed/pending duplicate
handling, current-authority rechecks and natural registration uniqueness for
guest.start, registration.start and identity.exchange before login. Mutable
request body and precondition inputs are deep-copied before validation,
digesting and side effects. Synthetic credentials are opaque deterministic
values from a test-only source that is not stored in service state, replay
records or snapshots and does not derive from stored identifiers.

Open design question: TASK_29_HANDOFF architecture question 3 leaves the exact
replay response for credential-bearing entry commands (guest.start cookie and
identity.exchange access_token) unspecified. This fixture asserts only that a
same-key replay returns no reusable secret and creates no second effect. The
placeholder replay status and body are intentionally not a contract.

Limits: this is an in-memory serialized store, not evidence of PostgreSQL
command-identity locks, lock order, isolation, rollback or native contention.
No real UUID randomness is used: keys and identifiers are synthetic. No HTTP
headers, cookie syntax, bearer transport, CSRF/origin checks, provider calls,
network, servers, real credentials, Redis or TTL production policy are modeled.
Record eviction is an explicit test hook. Concurrency uses process-local events
and conditions; there is no timing, throughput, multi-process or multi-node
evidence. Natural uniqueness is modeled as consumed challenges plus one
verified provider subject, matching the existing registration_test.py fixture,
not database constraints. Status numbers model the contract vocabulary and are
not tested HTTP mappings.
"""
from __future__ import annotations

import copy
import hashlib
import json
import threading
import time
import unittest
import uuid
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import Any

T0 = 1_700_000_000
CONTEXT_LIFETIME = 3600
GUEST_LIFETIME = 300
CHALLENGE_LIFETIME = 600
SESSION_LIFETIME = 3600
CONTEXT = "ctx-initiation-1"
OTHER_CONTEXT = "ctx-initiation-2"
ALICE = "Alice@Example.test"
BOB = "bob@example.test"

GUEST_START = "guest.start"
REGISTRATION_START = "registration.start"
IDENTITY_EXCHANGE = "identity.exchange"
ACTIONS = frozenset({GUEST_START, REGISTRATION_START, IDENTITY_EXCHANGE})

# Placeholder only; the exact credential-bearing replay response is open.
PLACEHOLDER_REPLAY_STATUS = 200
OPEN_REPLAY_RESPONSE_QUESTION = (
    "Open design question (TASK_29_HANDOFF architecture question 3): the "
    "exact replay response for credential-bearing guest.start and "
    "identity.exchange commands is not specified. The model asserts only "
    "that a same-key replay returns no reusable secret and executes no "
    "second effect; the placeholder status and body are not a contract."
)

PROBLEM_CODES = {
    400: {"invalid_request"},
    401: {"authentication_required"},
    403: {"forbidden"},
    409: {"state_conflict", "idempotency_conflict"},
    422: {"invalid_input"},
    429: {"rate_limited"},
    503: {"temporarily_unavailable"},
}

EMPTY_COUNTS = {
    "guests": 0,
    "challenges": 0,
    "accounts": 0,
    "identities": 0,
    "channels": 0,
    "memberships": 0,
    "default_channels": 0,
    "sessions": 0,
}
SUCCESS_COUNTS = {
    **EMPTY_COUNTS,
    "challenges": 1,
    "accounts": 1,
    "identities": 1,
    "channels": 1,
    "memberships": 1,
    "default_channels": 1,
    "sessions": 1,
}


def rfc3339(seconds: int) -> str:
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat().replace(
        "+00:00", "Z"
    )


def normalize_email(value: str) -> str:
    """Return a synthetic normalized subject or raise ValueError."""
    if not isinstance(value, str):
        raise ValueError
    value = value.strip()
    if not 3 <= len(value) <= 254 or value.count("@") != 1:
        raise ValueError
    local, domain = value.split("@")
    if not local or not domain or any(character.isspace() for character in value):
        raise ValueError
    return value.casefold()


def synthetic_key(number: int) -> str:
    """Deterministic synthetic Idempotency-Key UUID; not randomness."""
    return str(uuid.UUID(int=0x1000 + number))


def canonical_key(value: object) -> str:
    """Validate a canonical hyphenated UUID string and normalize case."""
    if not isinstance(value, str) or len(value) != 36:
        raise ValueError("invalid idempotency key")
    parsed = uuid.UUID(value)
    if str(parsed) != value.lower():
        raise ValueError("invalid idempotency key")
    return str(parsed)


class InvalidProof(Exception):
    pass


@dataclass(frozen=True)
class VerifiedEvidence:
    challenge_id: str
    subject: str


class SyntheticCredentialSource:
    """Test-only opaque credential source outside state and replay records.

    Values are deterministic synthetic strings derived from a per-fixture seed
    and an issue sequence. Neither the seed, sequence nor credential value is
    stored in DomainState, CommandRecord or snapshots.
    """

    def __init__(self, seed: str = "idempotency-fixture") -> None:
        self._seed = seed
        self._sequence = 0

    def issue(self, kind: str) -> str:
        self._sequence += 1
        digest = hashlib.sha256(
            (
                f"TASK-29-synthetic-credential|{self._seed}|"
                f"{kind}|{self._sequence}"
            ).encode("utf-8")
        ).hexdigest()
        return f"synthetic-{kind}-{digest}"


class VerifiedEmailAdapter:
    """Test double retaining synthetic proofs only in the adapter."""

    provider = "email"

    def __init__(self) -> None:
        self._keys: dict[str, VerifiedEvidence] = {}
        self._delivered: dict[str, str] = {}
        self._sequence = 0

    @property
    def proof_count(self) -> int:
        return self._sequence

    def issue(self, challenge_id: str, subject: str) -> str:
        self._sequence += 1
        proof = f"synthetic-proof-{self._sequence:04d}"
        self._keys[proof] = VerifiedEvidence(
            challenge_id=challenge_id, subject=subject
        )
        self._delivered[challenge_id] = proof
        return proof

    def proof_for(self, challenge_id: str) -> str:
        return self._delivered[challenge_id]

    def verify(self, challenge_id: str, proof: str) -> VerifiedEvidence:
        try:
            evidence = self._keys[proof]
        except KeyError:
            raise InvalidProof from None
        if evidence.challenge_id != challenge_id:
            raise InvalidProof
        return evidence


class Problem(Exception):
    def __init__(
        self, status: int, code: str, message: str, correlation_id: str
    ) -> None:
        if code not in PROBLEM_CODES.get(status, ()):
            raise ValueError(f"undeclared problem code: {status} {code}")
        super().__init__(message)
        self.status = status
        self.code = code
        self.correlation_id = correlation_id
        self.body = {
            "code": code,
            "message": message,
            "correlation_id": correlation_id,
        }


@dataclass(frozen=True)
class Response:
    status: int
    body: dict[str, object] = field(default_factory=dict)
    # Abstract synthetic credential, not a header or cookie serialization.
    credential: str | None = None
    replayed: bool = False
    credential_withheld: bool = False
    replay_contract_open: bool = False


@dataclass(frozen=True)
class Command:
    action: str
    context_ref: str
    idempotency_key: object
    body: dict[str, Any] = field(default_factory=dict)
    target: str = ""
    preconditions: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class OutcomeRef:
    """Opaque replay outcome reference; never stores a cookie or token."""

    kind: str
    status: int
    ref: str
    secondary_ref: str | None
    expires_at: int


@dataclass(frozen=True)
class CommandRecord:
    context_ref: str
    action: str
    key: str
    digest: str
    status: str
    outcome: OutcomeRef | None = None


@dataclass(frozen=True)
class Context:
    ref: str
    expires_at: int
    revoked_at: int | None = None
    authority: str | None = "allow"


@dataclass(frozen=True)
class Guest:
    id: str
    expires_at: int
    revoked_at: int | None = None


@dataclass(frozen=True)
class Challenge:
    id: str
    purpose: str
    context_ref: str
    method: str
    subject: str
    expires_at: int
    consumed_at: int | None = None


@dataclass(frozen=True)
class Account:
    id: str
    status: str
    session_generation: int


@dataclass(frozen=True)
class LoginIdentity:
    account_id: str
    provider: str
    subject: str
    verified_at: int


@dataclass(frozen=True)
class Channel:
    id: str
    account_id: str
    handle: str
    state: str


@dataclass(frozen=True)
class ChannelMember:
    channel_id: str
    account_id: str
    role: str
    revoked_at: int | None = None


@dataclass(frozen=True)
class AccountSession:
    id: str
    account_id: str
    generation: int
    expires_at: int
    revoked_at: int | None = None


@dataclass
class DomainState:
    guests: dict[str, Guest] = field(default_factory=dict)
    challenges: dict[str, Challenge] = field(default_factory=dict)
    accounts: dict[str, Account] = field(default_factory=dict)
    identities: dict[tuple[str, str], LoginIdentity] = field(default_factory=dict)
    channels: dict[str, Channel] = field(default_factory=dict)
    memberships: dict[tuple[str, str], ChannelMember] = field(default_factory=dict)
    default_channels: dict[str, str] = field(default_factory=dict)
    sessions: dict[str, AccountSession] = field(default_factory=dict)

    def counts(self) -> dict[str, int]:
        return {
            "guests": len(self.guests),
            "challenges": len(self.challenges),
            "accounts": len(self.accounts),
            "identities": len(self.identities),
            "channels": len(self.channels),
            "memberships": len(self.memberships),
            "default_channels": len(self.default_channels),
            "sessions": len(self.sessions),
        }


class Clock:
    def __init__(self, now: int) -> None:
        self.now = now

    def __call__(self) -> int:
        return self.now

    def advance(self, seconds: int) -> None:
        self.now += seconds


def canonical_digest(command: Command) -> str:
    payload = {
        "target": command.target,
        "body": command.body,
        "preconditions": command.preconditions,
    }
    encoded = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def freeze_command(command: Command) -> Command:
    """Deep-copy mutable request inputs before digesting or executing."""
    return Command(
        action=command.action,
        context_ref=command.context_ref,
        idempotency_key=command.idempotency_key,
        body=copy.deepcopy(command.body),
        target=command.target,
        preconditions=copy.deepcopy(command.preconditions),
    )


class CommandService:
    """Small serialized entry-command model with explicit authority facts."""

    def __init__(
        self,
        clock: Clock,
        adapter: VerifiedEmailAdapter,
        credentials: SyntheticCredentialSource | None = None,
    ) -> None:
        self._clock = clock
        self._adapter = adapter
        # Test-only source; not part of DomainState, CommandRecord or snapshot.
        self._credentials = credentials or SyntheticCredentialSource()
        self._condition = threading.Condition(threading.RLock())
        self._effect_lock = threading.Lock()
        self._contexts: dict[str, Context] = {}
        self._state = DomainState()
        self._records: dict[tuple[str, str, str], CommandRecord] = {}
        self._committed: Counter[str] = Counter()
        self._stats: Counter[str] = Counter()
        self._sequence = 0

    @property
    def state(self) -> DomainState:
        """Read-only view for single-threaded assertions."""
        return self._state

    def register_context(
        self,
        ref: str,
        *,
        expires_at: int | None = None,
        authority: str | None = "allow",
    ) -> None:
        if not ref:
            raise ValueError("context_ref is required")
        with self._condition:
            self._contexts[ref] = Context(
                ref=ref,
                expires_at=T0 + CONTEXT_LIFETIME
                if expires_at is None
                else expires_at,
                revoked_at=None,
                authority=authority,
            )

    def revoke_context(self, ref: str) -> None:
        with self._condition:
            self._contexts[ref] = replace(
                self._contexts[ref], revoked_at=self._clock()
            )

    def set_context_authority(self, ref: str, authority: str | None) -> None:
        with self._condition:
            self._contexts[ref] = replace(
                self._contexts[ref], authority=authority
            )

    def _next_id(self) -> str:
        with self._condition:
            self._sequence += 1
            return str(uuid.UUID(int=self._sequence))

    def _problem(self, status: int, code: str, message: str) -> Problem:
        return Problem(status, code, message, self._next_id())

    def _require_context(self, context_ref: str) -> Context:
        context = (
            self._contexts.get(context_ref)
            if isinstance(context_ref, str)
            else None
        )
        if context is None:
            raise self._problem(
                401, "authentication_required", "request not bound"
            )
        now = self._clock()
        if context.revoked_at is not None or now >= context.expires_at:
            raise self._problem(
                401, "authentication_required", "request not bound"
            )
        if context.authority == "deny":
            raise self._problem(403, "forbidden", "authority denied")
        if context.authority != "allow":
            raise self._problem(
                503, "temporarily_unavailable", "authority unavailable"
            )
        return context

    def _validate_key(self, value: object) -> str:
        try:
            return canonical_key(value)
        except (ValueError, AttributeError):
            raise self._problem(
                400, "invalid_request", "invalid idempotency key"
            ) from None

    def counts(self) -> dict[str, int]:
        with self._condition:
            return self._state.counts()

    def proof_for(self, challenge_id: str) -> str:
        return self._adapter.proof_for(challenge_id)

    def snapshot(self) -> dict[str, object]:
        """Non-secret snapshot of effects, records and authority facts."""
        with self._condition:
            state = self._state
            return {
                "contexts": tuple(
                    sorted(
                        (
                            (c.ref, c.expires_at, c.revoked_at, c.authority)
                            for c in self._contexts.values()
                        ),
                        key=lambda item: item[0],
                    )
                ),
                "guests": tuple(
                    sorted(
                        (
                            (g.id, g.expires_at, g.revoked_at)
                            for g in state.guests.values()
                        ),
                        key=lambda item: item[0],
                    )
                ),
                "challenges": tuple(
                    sorted(
                        (
                            (
                                c.id,
                                c.purpose,
                                c.context_ref,
                                c.method,
                                c.subject,
                                c.expires_at,
                                c.consumed_at,
                            )
                            for c in state.challenges.values()
                        ),
                        key=lambda item: item[0],
                    )
                ),
                "accounts": tuple(
                    sorted(
                        (
                            (a.id, a.status, a.session_generation)
                            for a in state.accounts.values()
                        ),
                        key=lambda item: item[0],
                    )
                ),
                "identities": tuple(
                    sorted(
                        (
                            (
                                provider,
                                subject,
                                identity.account_id,
                                identity.verified_at,
                            )
                            for (provider, subject), identity in state.identities.items()
                        ),
                        key=lambda item: (item[0], item[1]),
                    )
                ),
                "channels": tuple(
                    sorted(
                        (
                            (c.id, c.account_id, c.handle, c.state)
                            for c in state.channels.values()
                        ),
                        key=lambda item: item[0],
                    )
                ),
                "memberships": tuple(
                    sorted(
                        (
                            (
                                key[0],
                                key[1],
                                member.role,
                                member.revoked_at,
                            )
                            for key, member in state.memberships.items()
                        ),
                        key=lambda item: (item[0], item[1]),
                    )
                ),
                "default_channels": tuple(
                    sorted(state.default_channels.items())
                ),
                "sessions": tuple(
                    sorted(
                        (
                            (
                                s.id,
                                s.account_id,
                                s.generation,
                                s.expires_at,
                                s.revoked_at,
                            )
                            for s in state.sessions.values()
                        ),
                        key=lambda item: item[0],
                    )
                ),
                "records": tuple(
                    sorted(
                        (
                            (
                                rec.context_ref,
                                rec.action,
                                rec.key,
                                rec.digest,
                                rec.status,
                                rec.outcome,
                            )
                            for rec in self._records.values()
                        ),
                        key=lambda item: item[:3],
                    )
                ),
                "committed": tuple(sorted(self._committed.items())),
                "proofs_issued": self._adapter.proof_count,
            }

    def stats(self) -> dict[str, object]:
        with self._condition:
            return {
                "committed": dict(self._committed),
                "pending_waits": self._stats["pending_waits"],
                "pending_retries": self._stats["pending_retries"],
                "replays": self._stats["replays"],
            }

    def has_record(self, context_ref: str, action: str, key: object) -> bool:
        normalized = canonical_key(key)
        with self._condition:
            return (context_ref, action, normalized) in self._records

    def evict_command_record(
        self, context_ref: str, action: str, key: object
    ) -> None:
        """Explicit test hook simulating loss of a command record, not a TTL."""
        normalized = canonical_key(key)
        with self._condition:
            self._records.pop((context_ref, action, normalized), None)
            self._condition.notify_all()

    def wait_for_stat(
        self, name: str, value: int, timeout: float = 5.0
    ) -> None:
        """Synchronization guard for tests; not timing evidence."""
        deadline = time.monotonic() + timeout
        with self._condition:
            while self._stats[name] < value:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise AssertionError(
                        f"timed out waiting for statistic {name}>={value}"
                    )
                self._condition.wait(remaining)

    def handle(
        self,
        command: Command,
        *,
        during_effect: Callable[[], None] | None = None,
        wait_if_pending: bool = True,
    ) -> Response:
        frozen = freeze_command(command)
        key = self._validate_key(frozen.idempotency_key)
        if frozen.action not in ACTIONS:
            raise self._problem(400, "invalid_request", "unknown command")
        digest = canonical_digest(frozen)
        scope = (frozen.context_ref, frozen.action, key)
        counted_wait = False
        with self._condition:
            while True:
                self._require_context(frozen.context_ref)
                record = self._records.get(scope)
                if record is None:
                    self._records[scope] = CommandRecord(
                        context_ref=frozen.context_ref,
                        action=frozen.action,
                        key=key,
                        digest=digest,
                        status="pending",
                    )
                    break
                if record.digest != digest:
                    raise self._problem(
                        409,
                        "idempotency_conflict",
                        "idempotency key conflict",
                    )
                if record.status == "pending":
                    if not wait_if_pending:
                        self._stats["pending_retries"] += 1
                        raise self._problem(
                            503,
                            "temporarily_unavailable",
                            "command pending",
                        )
                    if not counted_wait:
                        self._stats["pending_waits"] += 1
                        self._condition.notify_all()
                        counted_wait = True
                    self._condition.wait(timeout=5)
                    continue
                return self._replay(record.outcome)
        return self._execute(frozen, scope, digest, during_effect)

    def _execute(
        self,
        command: Command,
        scope: tuple[str, str, str],
        digest: str,
        during_effect: Callable[[], None] | None,
    ) -> Response:
        try:
            with self._effect_lock:
                with self._condition:
                    self._require_context(command.context_ref)
                if during_effect is not None:
                    during_effect()
                with self._condition:
                    self._require_context(command.context_ref)
                    now = self._clock()
                    draft = copy.deepcopy(self._state)
                response, outcome = self._apply(command, draft, now)
                with self._condition:
                    self._require_context(command.context_ref)
                    record = self._records.get(scope)
                    if (
                        record is None
                        or record.status != "pending"
                        or record.digest != digest
                    ):
                        raise RuntimeError("command claim lost")
                    self._state = draft
                    self._records[scope] = replace(
                        record, status="completed", outcome=outcome
                    )
                    self._committed[command.action] += 1
                    self._condition.notify_all()
                return response
        except BaseException:
            with self._condition:
                record = self._records.get(scope)
                if (
                    record is not None
                    and record.status == "pending"
                    and record.digest == digest
                ):
                    del self._records[scope]
                self._condition.notify_all()
            raise

    def _apply(
        self, command: Command, draft: DomainState, now: int
    ) -> tuple[Response, OutcomeRef]:
        if command.action == GUEST_START:
            return self._apply_guest(command, draft, now)
        if command.action == REGISTRATION_START:
            return self._apply_registration_start(command, draft, now)
        return self._apply_exchange(command, draft, now)

    def _apply_guest(
        self, command: Command, draft: DomainState, now: int
    ) -> tuple[Response, OutcomeRef]:
        if command.target != "guest" or command.body:
            raise self._problem(400, "invalid_request", "invalid request")
        guest_id = self._next_id()
        expires = now + GUEST_LIFETIME
        draft.guests[guest_id] = Guest(id=guest_id, expires_at=expires)
        secret = self._credentials.issue("guest-cookie")
        outcome = OutcomeRef(
            kind="guest_started",
            status=201,
            ref=guest_id,
            secondary_ref=None,
            expires_at=expires,
        )
        return (
            Response(
                201,
                {"expires_at": rfc3339(expires)},
                credential=secret,
            ),
            outcome,
        )

    def _apply_registration_start(
        self, command: Command, draft: DomainState, now: int
    ) -> tuple[Response, OutcomeRef]:
        if command.target != "challenge" or not isinstance(command.body, dict):
            raise self._problem(400, "invalid_request", "invalid request")
        if set(command.body) - {"method", "email"}:
            raise self._problem(400, "invalid_request", "invalid request")
        if command.body.get("method") != "email":
            raise self._problem(403, "forbidden", "method not enabled")
        try:
            subject = normalize_email(command.body.get("email") or "")
        except ValueError:
            raise self._problem(422, "invalid_input", "invalid input") from None
        challenge_id = self._next_id()
        expires = now + CHALLENGE_LIFETIME
        draft.challenges[challenge_id] = Challenge(
            id=challenge_id,
            purpose="registration",
            context_ref=command.context_ref,
            method="email",
            subject=subject,
            expires_at=expires,
        )
        self._adapter.issue(challenge_id=challenge_id, subject=subject)
        outcome = OutcomeRef(
            kind="challenge_started",
            status=202,
            ref=challenge_id,
            secondary_ref=None,
            expires_at=expires,
        )
        return (
            Response(
                202,
                {
                    "challenge_id": challenge_id,
                    "expires_at": rfc3339(expires),
                },
            ),
            outcome,
        )

    def _apply_exchange(
        self, command: Command, draft: DomainState, now: int
    ) -> tuple[Response, OutcomeRef]:
        if not isinstance(command.body, dict) or set(command.body) != {
            "challenge_id",
            "proof",
        }:
            raise self._problem(400, "invalid_request", "invalid request")
        challenge_id = command.body.get("challenge_id")
        proof = command.body.get("proof")
        if command.target != challenge_id:
            raise self._problem(400, "invalid_request", "invalid request")
        if (
            not isinstance(challenge_id, str)
            or not isinstance(proof, str)
            or not proof
        ):
            raise self._problem(422, "invalid_input", "invalid input")
        challenge = draft.challenges.get(challenge_id)
        if (
            challenge is None
            or challenge.purpose != "registration"
            or challenge.context_ref != command.context_ref
            or challenge.method != "email"
            or challenge.consumed_at is not None
            or now >= challenge.expires_at
        ):
            raise self._problem(
                401, "authentication_required", "authentication required"
            )
        try:
            evidence = self._adapter.verify(challenge_id, proof)
        except InvalidProof:
            raise self._problem(
                401, "authentication_required", "authentication required"
            ) from None
        if (
            evidence.challenge_id != challenge_id
            or evidence.subject != challenge.subject
        ):
            raise self._problem(
                401, "authentication_required", "authentication required"
            )
        identity_key = ("email", evidence.subject)
        if identity_key in draft.identities:
            raise self._problem(
                409, "state_conflict", "registration conflict"
            )
        draft.challenges[challenge_id] = replace(challenge, consumed_at=now)

        account_id = self._next_id()
        draft.accounts[account_id] = Account(
            id=account_id, status="active", session_generation=1
        )
        draft.identities[identity_key] = LoginIdentity(
            account_id=account_id,
            provider="email",
            subject=evidence.subject,
            verified_at=now,
        )
        channel_id = self._next_id()
        draft.channels[channel_id] = Channel(
            id=channel_id,
            account_id=account_id,
            handle=f"channel-{channel_id}",
            state="active",
        )
        draft.default_channels[account_id] = channel_id
        draft.memberships[(channel_id, account_id)] = ChannelMember(
            channel_id=channel_id,
            account_id=account_id,
            role="owner",
        )
        session_id = self._next_id()
        session_expires = now + SESSION_LIFETIME
        draft.sessions[session_id] = AccountSession(
            id=session_id,
            account_id=account_id,
            generation=1,
            expires_at=session_expires,
        )
        token = self._credentials.issue("access-token")
        outcome = OutcomeRef(
            kind="account_started",
            status=201,
            ref=account_id,
            secondary_ref=session_id,
            expires_at=session_expires,
        )
        return (
            Response(
                201,
                {
                    "account_id": account_id,
                    "session_id": session_id,
                    "access_token": token,
                    "expires_at": rfc3339(session_expires),
                },
                credential=token,
            ),
            outcome,
        )

    def _replay(self, outcome: OutcomeRef | None) -> Response:
        if outcome is None:
            raise RuntimeError("completed record has no outcome reference")
        with self._condition:
            self._stats["replays"] += 1
        if outcome.kind == "challenge_started":
            return Response(
                202,
                {
                    "challenge_id": outcome.ref,
                    "expires_at": rfc3339(outcome.expires_at),
                },
                replayed=True,
            )
        if outcome.kind in {"guest_started", "account_started"}:
            # Open design question: exact replay response is unspecified.
            # This placeholder withholds the reusable credential.
            return Response(
                PLACEHOLDER_REPLAY_STATUS,
                {},
                credential=None,
                replayed=True,
                credential_withheld=True,
                replay_contract_open=True,
            )
        raise RuntimeError(f"unknown outcome kind: {outcome.kind}")


def guest_command(
    key_value: object,
    *,
    context: str = CONTEXT,
    target: str = "guest",
    body: dict[str, Any] | None = None,
    preconditions: dict[str, Any] | None = None,
) -> Command:
    return Command(
        action=GUEST_START,
        context_ref=context,
        idempotency_key=key_value,
        body={} if body is None else body,
        target=target,
        preconditions={} if preconditions is None else preconditions,
    )


def registration_command(
    key_value: object,
    *,
    context: str = CONTEXT,
    email: str = ALICE,
    target: str = "challenge",
    body: dict[str, Any] | None = None,
    preconditions: dict[str, Any] | None = None,
) -> Command:
    return Command(
        action=REGISTRATION_START,
        context_ref=context,
        idempotency_key=key_value,
        body={"method": "email", "email": email} if body is None else body,
        target=target,
        preconditions={} if preconditions is None else preconditions,
    )


def exchange_command(
    key_value: object,
    challenge_id: str,
    proof: str,
    *,
    context: str = CONTEXT,
    target: str | None = None,
    body: dict[str, Any] | None = None,
    preconditions: dict[str, Any] | None = None,
) -> Command:
    return Command(
        action=IDENTITY_EXCHANGE,
        context_ref=context,
        idempotency_key=key_value,
        body={
            "challenge_id": challenge_id,
            "proof": proof,
        }
        if body is None
        else body,
        target=challenge_id if target is None else target,
        preconditions={
            "purpose": "registration"
        }
        if preconditions is None
        else preconditions,
    )


class Fixture(unittest.TestCase):
    def setUp(self) -> None:
        self.service, self.clock = self.make_service()

    def make_service(
        self, *, credential_seed: str = "fixture-default"
    ) -> tuple[CommandService, Clock]:
        clock = Clock(T0)
        service = CommandService(
            clock,
            VerifiedEmailAdapter(),
            SyntheticCredentialSource(credential_seed),
        )
        service.register_context(CONTEXT)
        service.register_context(OTHER_CONTEXT)
        return service, clock

    def stored_identifiers(self, service: CommandService) -> set[str]:
        state = service.state
        values: set[object] = set()
        values.update(state.guests.keys())
        values.update(state.challenges.keys())
        values.update(state.accounts.keys())
        values.update(state.channels.keys())
        values.update(state.sessions.keys())
        values.update(state.default_channels.values())
        for channel_id, account_id in state.memberships:
            values.add(channel_id)
            values.add(account_id)
        for record in service.snapshot()["records"]:
            outcome = record[5]
            if outcome is not None:
                values.add(outcome.ref)
                if outcome.secondary_ref is not None:
                    values.add(outcome.secondary_ref)
        return {
            value
            for value in values
            if isinstance(value, str) and value
        }

    def assert_credential_not_derivable(
        self, service: CommandService, credential: str
    ) -> None:
        self.assertTrue(credential)
        self.assertNotIn(credential, repr(service.snapshot()))
        for identifier in self.stored_identifiers(service):
            self.assertNotIn(identifier, credential)
            for prefix in (
                "synthetic-guest-cookie",
                "synthetic-access-token",
                "guest-cookie",
                "access-token",
            ):
                for separator in ("", "-", "_", ":"):
                    self.assertNotEqual(
                        credential,
                        f"{prefix}{separator}{identifier}",
                    )

    def start_challenge(
        self,
        service: CommandService,
        key_value: object,
        *,
        email: str = ALICE,
        context: str = CONTEXT,
    ) -> tuple[Response, str, str]:
        started = service.handle(
            registration_command(
                key_value, context=context, email=email
            )
        )
        challenge_id = str(started.body["challenge_id"])
        proof = service.proof_for(challenge_id)
        return started, challenge_id, proof

    def assert_problem(
        self,
        call: Callable[[], object],
        status: int,
        code: str,
        *,
        hidden: tuple[str, ...] = (),
    ) -> Problem:
        with self.assertRaises(Problem) as caught:
            call()
        problem = caught.exception
        self.assertEqual(problem.status, status)
        self.assertEqual(problem.code, code)
        self.assertIn(problem.code, PROBLEM_CODES[status])
        self.assertEqual(
            set(problem.body), {"code", "message", "correlation_id"}
        )
        uuid.UUID(problem.correlation_id)
        for value in hidden:
            self.assertTrue(value)
            self.assertNotIn(value, str(problem))
            self.assertNotIn(value, repr(problem))
            self.assertNotIn(value, repr(problem.body))
            self.assertNotIn(value, str(problem.body))
        return problem

    def assert_replay_no_secret(
        self, replay: Response, *secrets: str
    ) -> None:
        self.assertTrue(replay.replayed)
        self.assertIsNone(replay.credential)
        self.assertTrue(replay.credential_withheld)
        self.assertTrue(replay.replay_contract_open)
        self.assertNotIn("access_token", replay.body)
        for secret in secrets:
            self.assertNotIn(secret, repr(replay))
            self.assertNotIn(secret, repr(replay.body))
            for value in replay.body.values():
                self.assertNotIn(secret, str(value))


class IdempotencyValidationTests(Fixture):
    def test_missing_or_malformed_key_is_rejected_without_effects(self) -> None:
        service = self.service
        valid = synthetic_key(1)
        malformed = (
            None,
            "",
            "not-a-uuid",
            valid[:-1],
            "{" + valid + "}",
            " " + valid,
            1234,
        )
        before = service.snapshot()
        for bad_key in malformed:
            commands = (
                guest_command(bad_key),
                registration_command(bad_key),
                exchange_command(
                    bad_key, synthetic_key(2), "synthetic-proof-0001"
                ),
            )
            for command in commands:
                with self.subTest(key=bad_key, action=command.action):
                    self.assert_problem(
                        lambda command=command: service.handle(command),
                        400,
                        "invalid_request",
                    )
                    self.assertEqual(service.snapshot(), before)
                    self.assertEqual(service.counts(), EMPTY_COUNTS)
        positive = service.handle(guest_command(valid))
        self.assertEqual(positive.status, 201)

    def test_unrecognized_context_is_rejected_without_key_state(self) -> None:
        service = self.service
        forged = "ctx-forged"
        key_value = synthetic_key(3)
        before = service.snapshot()
        commands = (
            guest_command(key_value, context=forged),
            registration_command(key_value, context=forged),
            exchange_command(
                key_value,
                synthetic_key(4),
                "synthetic-proof-0001",
                context=forged,
            ),
        )
        for command in commands:
            with self.subTest(action=command.action):
                self.assert_problem(
                    lambda command=command: service.handle(command),
                    401,
                    "authentication_required",
                )
                self.assertEqual(service.snapshot(), before)
                self.assertEqual(service.counts(), EMPTY_COUNTS)
                self.assertFalse(
                    service.has_record(forged, command.action, key_value)
                )
        accepted = service.handle(
            guest_command(key_value, context=CONTEXT)
        )
        self.assertEqual(accepted.status, 201)
        self.assertFalse(
            service.has_record(forged, GUEST_START, key_value)
        )
        self.assertTrue(
            service.has_record(CONTEXT, GUEST_START, key_value)
        )

    def test_same_key_is_independent_across_context_and_action(self) -> None:
        service = self.service
        key_value = synthetic_key(10)
        first = service.handle(
            registration_command(key_value, context=CONTEXT, email=ALICE)
        )
        second = service.handle(
            registration_command(
                key_value, context=OTHER_CONTEXT, email=ALICE
            )
        )
        self.assertEqual(first.status, 202)
        self.assertEqual(second.status, 202)
        self.assertNotEqual(
            first.body["challenge_id"], second.body["challenge_id"]
        )
        self.assertEqual(service.counts()["challenges"], 2)
        self.assertEqual(service.stats()["committed"][REGISTRATION_START], 2)
        self.assertEqual(service.snapshot()["proofs_issued"], 2)
        replay_first = service.handle(
            registration_command(key_value, context=CONTEXT, email=ALICE)
        )
        replay_second = service.handle(
            registration_command(
                key_value, context=OTHER_CONTEXT, email=ALICE
            )
        )
        self.assertTrue(replay_first.replayed)
        self.assertEqual(
            replay_first.body["challenge_id"], first.body["challenge_id"]
        )
        self.assertTrue(replay_second.replayed)
        self.assertEqual(
            replay_second.body["challenge_id"],
            second.body["challenge_id"],
        )
        self.assertEqual(service.counts()["challenges"], 2)
        self.assertEqual(service.snapshot()["proofs_issued"], 2)

        action_key = synthetic_key(11)
        guest = service.handle(
            guest_command(action_key, context=CONTEXT)
        )
        registration = service.handle(
            registration_command(
                action_key, context=CONTEXT, email=BOB
            )
        )
        self.assertEqual(guest.status, 201)
        self.assertEqual(registration.status, 202)
        self.assertEqual(service.counts()["guests"], 1)
        self.assertEqual(service.counts()["challenges"], 3)
        self.assertEqual(service.snapshot()["proofs_issued"], 3)
        guest_replay = service.handle(
            guest_command(action_key, context=CONTEXT)
        )
        self.assert_replay_no_secret(
            guest_replay, str(guest.credential)
        )
        registration_replay = service.handle(
            registration_command(
                action_key, context=CONTEXT, email=BOB
            )
        )
        self.assertTrue(registration_replay.replayed)
        self.assertEqual(
            registration_replay.body["challenge_id"],
            registration.body["challenge_id"],
        )
        self.assertEqual(service.counts()["challenges"], 3)
        self.assertEqual(service.snapshot()["proofs_issued"], 3)

        shared_key = synthetic_key(12)
        _, challenge_id, proof = self.start_challenge(
            service, shared_key, email="carol@example.test"
        )
        exchange = service.handle(
            exchange_command(shared_key, challenge_id, proof)
        )
        self.assertEqual(exchange.status, 201)
        self.assertEqual(service.counts()["accounts"], 1)
        self.assertEqual(service.counts()["sessions"], 1)
        stored = service.handle(
            registration_command(
                shared_key, context=CONTEXT, email="carol@example.test"
            )
        )
        self.assertTrue(stored.replayed)
        self.assertEqual(stored.body["challenge_id"], challenge_id)


class ReplayAndSecretTests(Fixture):
    def test_guest_start_replay_withholds_cookie_and_executes_once(self) -> None:
        service = self.service
        key_value = synthetic_key(20)
        first = service.handle(guest_command(key_value))
        self.assertEqual(first.status, 201)
        self.assertEqual(
            first.body,
            {"expires_at": rfc3339(T0 + GUEST_LIFETIME)},
        )
        self.assertIsNotNone(first.credential)
        secret = str(first.credential)
        self.assertTrue(secret.startswith("synthetic-guest-cookie-"))
        self.assertNotIn(secret, repr(first.body))
        self.assert_credential_not_derivable(service, secret)
        self.assertEqual(service.counts()["guests"], 1)
        self.assertEqual(service.stats()["committed"][GUEST_START], 1)
        after_first = service.snapshot()
        self.assertNotIn(secret, repr(after_first))
        replay = service.handle(guest_command(key_value))
        self.assert_replay_no_secret(replay, secret)
        self.assertEqual(service.counts()["guests"], 1)
        self.assertEqual(service.stats()["committed"][GUEST_START], 1)
        self.assertEqual(service.snapshot(), after_first)
        self.assertNotIn(secret, repr(service.snapshot()))

    def test_registration_start_replay_returns_stored_challenge_once(self) -> None:
        service = self.service
        key_value = synthetic_key(21)
        first = service.handle(registration_command(key_value))
        self.assertEqual(first.status, 202)
        self.assertEqual(
            set(first.body), {"challenge_id", "expires_at"}
        )
        self.assertEqual(
            first.body["expires_at"],
            rfc3339(T0 + CHALLENGE_LIFETIME),
        )
        challenge_id = str(first.body["challenge_id"])
        proof = service.proof_for(challenge_id)
        self.assertEqual(service.counts()["challenges"], 1)
        self.assertEqual(service.snapshot()["proofs_issued"], 1)
        after_first = service.snapshot()
        self.assertNotIn(proof, repr(after_first))
        replay = service.handle(registration_command(key_value))
        self.assertTrue(replay.replayed)
        self.assertEqual(replay.status, 202)
        self.assertIsNone(replay.credential)
        self.assertFalse(replay.credential_withheld)
        self.assertFalse(replay.replay_contract_open)
        self.assertEqual(replay.body, first.body)
        self.assertEqual(service.proof_for(challenge_id), proof)
        self.assertEqual(service.counts()["challenges"], 1)
        self.assertEqual(service.snapshot()["proofs_issued"], 1)
        self.assertEqual(service.stats()["committed"][REGISTRATION_START], 1)
        self.assertEqual(service.snapshot(), after_first)
        self.assertNotIn(proof, repr(service.snapshot()))

    def test_identity_exchange_replay_withholds_token_and_executes_once(self) -> None:
        service = self.service
        start_key = synthetic_key(22)
        exchange_key = synthetic_key(23)
        _, challenge_id, proof = self.start_challenge(service, start_key)
        first = service.handle(
            exchange_command(exchange_key, challenge_id, proof)
        )
        self.assertEqual(first.status, 201)
        self.assertEqual(
            set(first.body),
            {"account_id", "session_id", "access_token", "expires_at"},
        )
        token = str(first.body["access_token"])
        self.assertEqual(first.credential, token)
        self.assert_credential_not_derivable(service, token)
        self.assertEqual(service.counts(), SUCCESS_COUNTS)
        self.assertEqual(
            service.stats()["committed"][IDENTITY_EXCHANGE], 1
        )
        after_first = service.snapshot()
        self.assertNotIn(token, repr(after_first))
        self.assertNotIn(proof, repr(after_first))
        replay = service.handle(
            exchange_command(exchange_key, challenge_id, proof)
        )
        self.assert_replay_no_secret(replay, token, proof)
        self.assertEqual(service.counts(), SUCCESS_COUNTS)
        self.assertEqual(
            service.stats()["committed"][IDENTITY_EXCHANGE], 1
        )
        self.assertEqual(service.snapshot(), after_first)
        self.assertEqual(
            service.state.challenges[challenge_id].consumed_at, T0
        )

    def test_credential_replay_response_is_marked_open_design_question(self) -> None:
        self.assertIn("guest.start", OPEN_REPLAY_RESPONSE_QUESTION)
        self.assertIn("identity.exchange", OPEN_REPLAY_RESPONSE_QUESTION)
        self.assertIn(
            "open design question", OPEN_REPLAY_RESPONSE_QUESTION.lower()
        )
        service = self.service
        guest_key = synthetic_key(24)
        guest = service.handle(guest_command(guest_key))
        guest_replay = service.handle(guest_command(guest_key))
        self.assertTrue(guest_replay.replay_contract_open)
        self.assertTrue(guest_replay.credential_withheld)
        self.assertIsNone(guest_replay.credential)
        self.assertNotIn(str(guest.credential), repr(guest_replay))

        start_key = synthetic_key(25)
        exchange_key = synthetic_key(26)
        _, challenge_id, proof = self.start_challenge(service, start_key)
        exchange = service.handle(
            exchange_command(exchange_key, challenge_id, proof)
        )
        exchange_replay = service.handle(
            exchange_command(exchange_key, challenge_id, proof)
        )
        self.assertTrue(exchange_replay.replay_contract_open)
        self.assertTrue(exchange_replay.credential_withheld)
        self.assertIsNone(exchange_replay.credential)
        self.assertNotIn(
            str(exchange.body["access_token"]), repr(exchange_replay)
        )

    def test_credentials_are_opaque_and_independent_of_stored_ids(self) -> None:
        service_a, _ = self.make_service(credential_seed="fixture-a")
        service_b, _ = self.make_service(credential_seed="fixture-b")
        guest_key = synthetic_key(27)
        guest_a = service_a.handle(guest_command(guest_key))
        guest_b = service_b.handle(guest_command(guest_key))
        guest_ids_a = tuple(service_a.state.guests)
        guest_ids_b = tuple(service_b.state.guests)
        self.assertEqual(guest_ids_a, guest_ids_b)
        self.assertNotEqual(guest_a.credential, guest_b.credential)
        for service, response in (
            (service_a, guest_a),
            (service_b, guest_b),
        ):
            secret = str(response.credential)
            self.assertNotEqual(
                secret, f"synthetic-guest-cookie-{guest_ids_a[0]}"
            )
            self.assert_credential_not_derivable(service, secret)

        start_key = synthetic_key(28)
        exchange_key = synthetic_key(29)
        _, challenge_a, proof_a = self.start_challenge(
            service_a, start_key
        )
        _, challenge_b, proof_b = self.start_challenge(
            service_b, start_key
        )
        self.assertEqual(challenge_a, challenge_b)
        exchange_a = service_a.handle(
            exchange_command(exchange_key, challenge_a, proof_a)
        )
        exchange_b = service_b.handle(
            exchange_command(exchange_key, challenge_b, proof_b)
        )
        self.assertEqual(
            tuple(service_a.state.accounts),
            tuple(service_b.state.accounts),
        )
        session_ids = tuple(service_a.state.sessions)
        self.assertEqual(session_ids, tuple(service_b.state.sessions))
        token_a = str(exchange_a.body["access_token"])
        token_b = str(exchange_b.body["access_token"])
        self.assertNotEqual(token_a, token_b)
        for service, token in (
            (service_a, token_a),
            (service_b, token_b),
        ):
            self.assertNotEqual(
                token, f"synthetic-access-token-{session_ids[0]}"
            )
            self.assert_credential_not_derivable(service, token)


class DigestConflictTests(Fixture):
    def test_digest_binds_target_body_and_preconditions(self) -> None:
        for action in (GUEST_START, REGISTRATION_START, IDENTITY_EXCHANGE):
            with self.subTest(action=action):
                service, _ = self.make_service()
                key_value = synthetic_key(30)
                if action == GUEST_START:
                    first = service.handle(guest_command(key_value))
                    baseline = guest_command(key_value)
                    variations = (
                        guest_command(key_value, body={"unexpected": True}),
                        guest_command(key_value, target="other"),
                        guest_command(
                            key_value, preconditions={"note": "changed"}
                        ),
                    )
                    hidden = (str(first.credential),)
                    secrets = (str(first.credential),)
                    challenge_id = None
                elif action == REGISTRATION_START:
                    first = service.handle(
                        registration_command(key_value)
                    )
                    challenge_id = str(first.body["challenge_id"])
                    proof = service.proof_for(challenge_id)
                    baseline = registration_command(key_value)
                    variations = (
                        registration_command(key_value, email=BOB),
                        registration_command(key_value, target="other"),
                        registration_command(
                            key_value, preconditions={"note": "changed"}
                        ),
                    )
                    hidden = (challenge_id, proof)
                    secrets = ()
                else:
                    start_key = synthetic_key(31)
                    _, challenge_id, proof = self.start_challenge(
                        service, start_key
                    )
                    first = service.handle(
                        exchange_command(key_value, challenge_id, proof)
                    )
                    baseline = exchange_command(
                        key_value, challenge_id, proof
                    )
                    variations = (
                        exchange_command(
                            key_value,
                            challenge_id,
                            "synthetic-proof-different",
                        ),
                        exchange_command(
                            key_value, challenge_id, proof, target="other"
                        ),
                        exchange_command(
                            key_value,
                            challenge_id,
                            proof,
                            preconditions={"purpose": "signin"},
                        ),
                    )
                    hidden = (
                        str(first.body["access_token"]),
                        str(first.body["account_id"]),
                        str(first.body["session_id"]),
                        proof,
                    )
                    secrets = (
                        str(first.body["access_token"]),
                        proof,
                    )
                after_first = service.snapshot()
                counts_after_first = service.counts()
                for index, variation in enumerate(variations):
                    with self.subTest(action=action, variation=index):
                        self.assert_problem(
                            lambda variation=variation: service.handle(
                                variation
                            ),
                            409,
                            "idempotency_conflict",
                            hidden=hidden,
                        )
                        self.assertEqual(
                            service.snapshot(), after_first
                        )
                        self.assertEqual(
                            service.counts(), counts_after_first
                        )
                replay = service.handle(baseline)
                self.assertTrue(replay.replayed)
                if secrets:
                    self.assert_replay_no_secret(replay, *secrets)
                else:
                    self.assertEqual(
                        replay.body["challenge_id"], challenge_id
                    )
                self.assertEqual(service.snapshot(), after_first)
                self.assertEqual(service.counts(), counts_after_first)


class AuthorityTests(Fixture):
    def test_revoked_expired_or_denied_authority_hides_prior_result(self) -> None:
        for mode, status, code in (
            ("revoked", 401, "authentication_required"),
            ("expired", 401, "authentication_required"),
            ("denied", 403, "forbidden"),
        ):
            with self.subTest(mode=mode):
                service, clock = self.make_service()
                key_value = synthetic_key(40)
                _, challenge_id, proof = self.start_challenge(
                    service, key_value
                )
                if mode == "revoked":
                    service.revoke_context(CONTEXT)
                elif mode == "expired":
                    clock.advance(CONTEXT_LIFETIME)
                else:
                    service.set_context_authority(CONTEXT, "deny")
                before = service.snapshot()
                hidden = (challenge_id, proof)
                self.assert_problem(
                    lambda: service.handle(
                        registration_command(key_value)
                    ),
                    status,
                    code,
                    hidden=hidden,
                )
                self.assertEqual(service.snapshot(), before)
                self.assert_problem(
                    lambda: service.handle(
                        registration_command(key_value, email=BOB)
                    ),
                    status,
                    code,
                    hidden=hidden,
                )
                self.assertEqual(service.snapshot(), before)
                if mode == "denied":
                    service.set_context_authority(CONTEXT, "allow")
                    restored = service.handle(
                        registration_command(key_value)
                    )
                    self.assertTrue(restored.replayed)
                    self.assertEqual(
                        restored.body["challenge_id"], challenge_id
                    )
                    self.assertEqual(
                        service.counts()["challenges"], 1
                    )
                    self.assertEqual(
                        service.stats()["committed"][
                            REGISTRATION_START
                        ],
                        1,
                    )
                if mode == "expired":
                    self.assert_problem(
                        lambda: service.handle(
                            registration_command(synthetic_key(41))
                        ),
                        401,
                        "authentication_required",
                    )

    def test_authority_outage_returns_503_without_effect_or_key_state(self) -> None:
        for outage in ("unavailable", None):
            with self.subTest(outage=outage):
                service, _ = self.make_service()
                key_value = synthetic_key(42)
                _, challenge_id, proof = self.start_challenge(
                    service, key_value
                )
                service.set_context_authority(CONTEXT, outage)
                before = service.snapshot()
                hidden = (challenge_id, proof)
                self.assert_problem(
                    lambda: service.handle(
                        registration_command(key_value)
                    ),
                    503,
                    "temporarily_unavailable",
                    hidden=hidden,
                )
                self.assertEqual(service.snapshot(), before)
                new_key = synthetic_key(43)
                self.assert_problem(
                    lambda: service.handle(
                        registration_command(new_key, email=BOB)
                    ),
                    503,
                    "temporarily_unavailable",
                    hidden=hidden,
                )
                self.assertEqual(service.snapshot(), before)
                self.assertFalse(
                    service.has_record(
                        CONTEXT, REGISTRATION_START, new_key
                    )
                )
                service.set_context_authority(CONTEXT, "allow")
                old_replay = service.handle(
                    registration_command(key_value)
                )
                self.assertTrue(old_replay.replayed)
                self.assertEqual(
                    old_replay.body["challenge_id"], challenge_id
                )
                fresh = service.handle(
                    registration_command(new_key, email=BOB)
                )
                self.assertEqual(fresh.status, 202)
                self.assertFalse(fresh.replayed)
                self.assertEqual(
                    service.counts()["challenges"], 2
                )
                self.assertEqual(
                    service.snapshot()["proofs_issued"], 2
                )
                self.assertEqual(
                    service.stats()["committed"][REGISTRATION_START],
                    2,
                )


class ConcurrencyTests(Fixture):
    def test_concurrent_duplicate_waits_for_one_registration_effect(self) -> None:
        service = self.service
        command = registration_command(synthetic_key(50))
        entered = threading.Event()
        release = threading.Event()

        def hold() -> None:
            entered.set()
            self.assertTrue(release.wait(timeout=5))

        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(
                service.handle, command, during_effect=hold
            )
            self.assertTrue(entered.wait(timeout=5))
            second = pool.submit(service.handle, command)
            service.wait_for_stat("pending_waits", 1)
            release.set()
            first_response = first.result(timeout=10)
            second_response = second.result(timeout=10)
        self.assertEqual(first_response.status, 202)
        self.assertFalse(first_response.replayed)
        self.assertTrue(second_response.replayed)
        self.assertEqual(second_response.status, 202)
        self.assertEqual(second_response.body, first_response.body)
        self.assertIsNone(second_response.credential)
        self.assertEqual(service.counts()["challenges"], 1)
        self.assertEqual(service.snapshot()["proofs_issued"], 1)
        self.assertEqual(
            service.stats()["committed"][REGISTRATION_START], 1
        )
        self.assertEqual(service.stats()["pending_waits"], 1)

    def test_concurrent_identity_exchange_duplicate_creates_one_account(self) -> None:
        service = self.service
        start_key = synthetic_key(51)
        exchange_key = synthetic_key(52)
        _, challenge_id, proof = self.start_challenge(service, start_key)
        command = exchange_command(exchange_key, challenge_id, proof)
        entered = threading.Event()
        release = threading.Event()

        def hold() -> None:
            entered.set()
            self.assertTrue(release.wait(timeout=5))

        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(
                service.handle, command, during_effect=hold
            )
            self.assertTrue(entered.wait(timeout=5))
            second = pool.submit(service.handle, command)
            service.wait_for_stat("pending_waits", 1)
            release.set()
            first_response = first.result(timeout=10)
            second_response = second.result(timeout=10)
        self.assertEqual(first_response.status, 201)
        token = str(first_response.body["access_token"])
        self.assert_replay_no_secret(second_response, token, proof)
        self.assertEqual(service.counts(), SUCCESS_COUNTS)
        self.assertEqual(service.snapshot()["proofs_issued"], 1)
        self.assertEqual(
            service.stats()["committed"][IDENTITY_EXCHANGE], 1
        )
        self.assertEqual(
            service.stats()["committed"][REGISTRATION_START], 1
        )
        self.assertEqual(service.stats()["pending_waits"], 1)
        self.assertEqual(
            service.state.challenges[challenge_id].consumed_at, T0
        )
        self.assertNotIn(token, repr(service.snapshot()))

    def test_pending_duplicate_can_receive_retryable_status_without_effect(self) -> None:
        service = self.service
        key_value = synthetic_key(53)
        command = registration_command(key_value)
        entered = threading.Event()
        release = threading.Event()

        def hold() -> None:
            entered.set()
            self.assertTrue(release.wait(timeout=5))

        with ThreadPoolExecutor(max_workers=1) as pool:
            first = pool.submit(
                service.handle, command, during_effect=hold
            )
            self.assertTrue(entered.wait(timeout=5))
            pending_snapshot = service.snapshot()
            self.assert_problem(
                lambda: service.handle(command, wait_if_pending=False),
                503,
                "temporarily_unavailable",
            )
            self.assertEqual(service.snapshot(), pending_snapshot)
            self.assertEqual(service.stats()["pending_retries"], 1)
            self.assert_problem(
                lambda: service.handle(
                    registration_command(key_value, email=BOB),
                    wait_if_pending=False,
                ),
                409,
                "idempotency_conflict",
            )
            self.assertEqual(service.snapshot(), pending_snapshot)
            release.set()
            completed = first.result(timeout=10)
        self.assertEqual(completed.status, 202)
        replay = service.handle(command)
        self.assertTrue(replay.replayed)
        self.assertEqual(replay.body, completed.body)
        self.assertEqual(service.counts()["challenges"], 1)
        self.assertEqual(service.snapshot()["proofs_issued"], 1)
        self.assertEqual(
            service.stats()["committed"][REGISTRATION_START], 1
        )
        self.assertEqual(service.stats()["pending_retries"], 1)


class NaturalUniquenessTests(Fixture):
    def test_lost_response_retry_and_fresh_challenge_respect_uniqueness(self) -> None:
        service = self.service
        start_key = synthetic_key(60)
        exchange_key = synthetic_key(61)
        _, challenge_id, proof = self.start_challenge(service, start_key)
        first = service.handle(
            exchange_command(exchange_key, challenge_id, proof)
        )
        self.assertEqual(first.status, 201)
        account_id = str(first.body["account_id"])
        session_id = str(first.body["session_id"])
        token = str(first.body["access_token"])
        self.assertEqual(service.counts(), SUCCESS_COUNTS)

        replay = service.handle(
            exchange_command(exchange_key, challenge_id, proof)
        )
        self.assert_replay_no_secret(replay, token, proof)
        self.assertEqual(service.counts(), SUCCESS_COUNTS)
        self.assertEqual(
            service.stats()["committed"][IDENTITY_EXCHANGE], 1
        )

        before = service.snapshot()
        self.assert_problem(
            lambda: service.handle(
                exchange_command(
                    synthetic_key(62), challenge_id, proof
                )
            ),
            401,
            "authentication_required",
            hidden=(proof, token, account_id, session_id),
        )
        self.assertEqual(service.snapshot(), before)

        fresh_start_key = synthetic_key(63)
        fresh_exchange_key = synthetic_key(64)
        _, fresh_challenge, fresh_proof = self.start_challenge(
            service, fresh_start_key, email=ALICE
        )
        self.assertNotEqual(fresh_challenge, challenge_id)
        before_conflict = service.snapshot()
        self.assert_problem(
            lambda: service.handle(
                exchange_command(
                    fresh_exchange_key, fresh_challenge, fresh_proof
                )
            ),
            409,
            "state_conflict",
            hidden=(
                proof,
                fresh_proof,
                token,
                account_id,
                session_id,
                "alice@example.test",
            ),
        )
        self.assertEqual(service.snapshot(), before_conflict)
        self.assertIsNone(
            service.state.challenges[fresh_challenge].consumed_at
        )
        self.assertEqual(
            service.state.identities[("email", "alice@example.test")].account_id,
            account_id,
        )
        self.assertEqual(len(service.state.identities), 1)
        self.assertEqual(len(service.state.accounts), 1)
        self.assertEqual(len(service.state.sessions), 1)

        _, bob_challenge, bob_proof = self.start_challenge(
            service, synthetic_key(65), email=BOB
        )
        bob = service.handle(
            exchange_command(
                synthetic_key(66), bob_challenge, bob_proof
            )
        )
        self.assertEqual(bob.status, 201)
        self.assertNotEqual(bob.body["account_id"], account_id)
        self.assertEqual(
            service.counts(),
            {
                **SUCCESS_COUNTS,
                "challenges": 3,
                "accounts": 2,
                "identities": 2,
                "channels": 2,
                "memberships": 2,
                "default_channels": 2,
                "sessions": 2,
            },
        )

    def test_natural_uniqueness_survives_command_record_eviction(self) -> None:
        service = self.service
        start_key = synthetic_key(70)
        exchange_key = synthetic_key(71)
        _, challenge_id, proof = self.start_challenge(service, start_key)
        first = service.handle(
            exchange_command(exchange_key, challenge_id, proof)
        )
        self.assertEqual(first.status, 201)
        account_id = str(first.body["account_id"])
        token = str(first.body["access_token"])
        self.assertEqual(service.counts(), SUCCESS_COUNTS)
        service.evict_command_record(
            CONTEXT, IDENTITY_EXCHANGE, exchange_key
        )
        self.assertFalse(
            service.has_record(
                CONTEXT, IDENTITY_EXCHANGE, exchange_key
            )
        )
        self.assertTrue(
            service.has_record(CONTEXT, REGISTRATION_START, start_key)
        )
        after_evict = service.snapshot()
        self.assert_problem(
            lambda: service.handle(
                exchange_command(
                    exchange_key, challenge_id, proof
                )
            ),
            401,
            "authentication_required",
            hidden=(proof, token, account_id),
        )
        self.assertEqual(service.snapshot(), after_evict)
        self.assertEqual(service.counts(), SUCCESS_COUNTS)
        self.assertFalse(
            service.has_record(
                CONTEXT, IDENTITY_EXCHANGE, exchange_key
            )
        )

        _, fresh_challenge, fresh_proof = self.start_challenge(
            service, synthetic_key(72), email=ALICE
        )
        before = service.snapshot()
        self.assert_problem(
            lambda: service.handle(
                exchange_command(
                    exchange_key, fresh_challenge, fresh_proof
                )
            ),
            409,
            "state_conflict",
            hidden=(
                proof,
                fresh_proof,
                token,
                account_id,
                "alice@example.test",
            ),
        )
        self.assertEqual(service.snapshot(), before)
        self.assertIsNone(
            service.state.challenges[fresh_challenge].consumed_at
        )
        self.assertEqual(
            service.state.identities[("email", "alice@example.test")].account_id,
            account_id,
        )
        self.assertEqual(len(service.state.accounts), 1)
        self.assertEqual(len(service.state.sessions), 1)
        self.assertFalse(
            service.has_record(
                CONTEXT, IDENTITY_EXCHANGE, exchange_key
            )
        )


class DenialSnapshotTests(Fixture):
    def test_denials_and_conflicts_leave_unrelated_key_state_unchanged(self) -> None:
        service = self.service
        registration_key = synthetic_key(80)
        guest_key = synthetic_key(81)
        _, challenge_id, proof = self.start_challenge(
            service, registration_key
        )
        guest = service.handle(guest_command(guest_key))
        guest_secret = str(guest.credential)
        base = service.snapshot()
        counts = service.counts()
        self.assertEqual(counts["guests"], 1)
        self.assertEqual(counts["challenges"], 1)
        self.assertEqual(counts["accounts"], 0)

        cases: tuple[
            tuple[str, Callable[[], object], int, str, tuple[str, ...]], ...
        ] = (
            (
                "invalid key",
                lambda: service.handle(
                    guest_command("not-a-uuid")
                ),
                400,
                "invalid_request",
                (guest_secret,),
            ),
            (
                "unknown context",
                lambda: service.handle(
                    guest_command(
                        synthetic_key(82), context="ctx-forged"
                    )
                ),
                401,
                "authentication_required",
                (guest_secret,),
            ),
            (
                "idempotency conflict",
                lambda: service.handle(
                    registration_command(registration_key, email=BOB)
                ),
                409,
                "idempotency_conflict",
                (challenge_id, proof, guest_secret),
            ),
            (
                "wrong proof",
                lambda: service.handle(
                    exchange_command(
                        synthetic_key(83),
                        challenge_id,
                        "synthetic-proof-wrong",
                    )
                ),
                401,
                "authentication_required",
                (
                    "synthetic-proof-wrong",
                    proof,
                    guest_secret,
                ),
            ),
            (
                "invalid email",
                lambda: service.handle(
                    registration_command(
                        synthetic_key(84), email="not-an-email"
                    )
                ),
                422,
                "invalid_input",
                (guest_secret,),
            ),
        )
        for label, call, status, code, hidden in cases:
            with self.subTest(case=label):
                self.assert_problem(call, status, code, hidden=hidden)
                self.assertEqual(service.snapshot(), base)
                self.assertEqual(service.counts(), counts)
                self.assertEqual(
                    service.stats()["committed"][REGISTRATION_START], 1
                )
                self.assertEqual(
                    service.stats()["committed"][GUEST_START], 1
                )

        replay_registration = service.handle(
            registration_command(registration_key)
        )
        self.assertTrue(replay_registration.replayed)
        self.assertEqual(
            replay_registration.body["challenge_id"], challenge_id
        )
        replay_guest = service.handle(guest_command(guest_key))
        self.assert_replay_no_secret(replay_guest, guest_secret)
        self.assertEqual(service.counts()["guests"], 1)
        self.assertEqual(service.counts()["challenges"], 1)
        self.assertEqual(service.snapshot()["proofs_issued"], 1)


class FrozenRequestTests(Fixture):
    def test_body_mutation_during_effect_keeps_frozen_request(self) -> None:
        service = self.service
        key_value = synthetic_key(90)
        body = {"method": "email", "email": ALICE}
        request = registration_command(key_value, body=body)
        mutated = []

        def mutate_body() -> None:
            body["email"] = BOB
            mutated.append(dict(body))

        response = service.handle(request, during_effect=mutate_body)
        self.assertEqual(
            mutated, [{"method": "email", "email": BOB}]
        )
        self.assertEqual(response.status, 202)
        challenge_id = str(response.body["challenge_id"])
        proof = service.proof_for(challenge_id)
        challenge = service.state.challenges[challenge_id]
        self.assertEqual(challenge.subject, "alice@example.test")
        self.assertEqual(
            service._adapter.verify(challenge_id, proof).subject,
            "alice@example.test",
        )
        after_effect = service.snapshot()
        mutated_request = registration_command(
            key_value, body={"method": "email", "email": BOB}
        )
        self.assert_problem(
            lambda: service.handle(mutated_request),
            409,
            "idempotency_conflict",
            hidden=(challenge_id, proof),
        )
        self.assertEqual(service.snapshot(), after_effect)
        retry = registration_command(
            key_value, body={"method": "email", "email": ALICE}
        )
        replay = service.handle(retry)
        self.assertTrue(replay.replayed)
        self.assertEqual(replay.body["challenge_id"], challenge_id)
        self.assertEqual(service.counts()["challenges"], 1)
        self.assertEqual(service.snapshot()["proofs_issued"], 1)
        self.assertEqual(
            service.state.challenges[challenge_id].subject,
            "alice@example.test",
        )

    def test_precondition_mutation_during_effect_keeps_frozen_digest(self) -> None:
        service = self.service
        key_value = synthetic_key(91)
        preconditions = {"note": "original"}
        request = Command(
            action=GUEST_START,
            context_ref=CONTEXT,
            idempotency_key=key_value,
            body={},
            target="guest",
            preconditions=preconditions,
        )

        def mutate_preconditions() -> None:
            preconditions["note"] = "mutated"

        response = service.handle(
            request, during_effect=mutate_preconditions
        )
        self.assertEqual(response.status, 201)
        secret = str(response.credential)
        mutated = Command(
            action=GUEST_START,
            context_ref=CONTEXT,
            idempotency_key=key_value,
            body={},
            target="guest",
            preconditions={"note": "mutated"},
        )
        self.assert_problem(
            lambda: service.handle(mutated),
            409,
            "idempotency_conflict",
            hidden=(secret,),
        )
        retry = Command(
            action=GUEST_START,
            context_ref=CONTEXT,
            idempotency_key=key_value,
            body={},
            target="guest",
            preconditions={"note": "original"},
        )
        replay = service.handle(retry)
        self.assert_replay_no_secret(replay, secret)
        self.assertEqual(service.counts()["guests"], 1)
        self.assertEqual(service.stats()["committed"][GUEST_START], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
