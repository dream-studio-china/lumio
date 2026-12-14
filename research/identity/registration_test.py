"""Synthetic registration model for TASK-29 research. Never import into production.

The fixture uses only the Python standard library and in-memory records. It makes
no provider calls and uses no real credentials or schema. The fake adapter retains
synthetic proof keys; the service transaction state does not. It models one
challenge-bound email adapter, required entry guards, atomic default-channel
creation and failure rollback. Transactions are serialized by a lock; this is not
evidence of PostgreSQL uniqueness, locking, isolation or rollback behavior.
"""
from __future__ import annotations

import copy
import threading
import unittest
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone

CHALLENGE_LIFETIME = 600
SESSION_LIFETIME = 3600
REGISTRATION = "registration"
SUPPORTED_METHOD = "email"
CACHE_CONTROL = "no-store"
STAGES = (
    "claim",
    "account",
    "identity",
    "channel",
    "membership",
    "session",
    "commit",
)
PROBLEM_CODES = {
    401: {"authentication_required"},
    403: {"forbidden", "playback_locked"},
    409: {
        "state_conflict",
        "quote_changed",
        "idempotency_conflict",
        "stream_limit",
        "insufficient_points",
        "stale_lease",
    },
    422: {"invalid_input"},
    429: {"rate_limited"},
    503: {"temporarily_unavailable"},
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


class InvalidProof(Exception):
    pass


@dataclass(frozen=True)
class VerifiedEvidence:
    challenge_id: str
    subject: str


class VerifiedEmailAdapter:
    """Test double that issues and verifies one challenge-bound proof.

    The fake retains its synthetic proof keys and challenge bindings in memory.
    They are not real credentials, and the service transaction state never stores
    them. Proofs leave the API through this fake delivery channel, not in a
    response body.
    """

    provider = SUPPORTED_METHOD

    def __init__(self) -> None:
        # Synthetic keys retained only by this test double, never service state.
        self._keys: dict[str, VerifiedEvidence] = {}
        self._delivered: dict[str, str] = {}
        self._sequence = 0

    def issue(self, challenge_id: str, subject: str) -> str:
        self._sequence += 1
        proof = f"synthetic-proof-{self._sequence:04d}"
        self._keys[proof] = VerifiedEvidence(
            challenge_id=challenge_id, subject=subject
        )
        self._delivered[challenge_id] = proof
        return proof

    def proof_for(self, challenge_id: str) -> str:
        """Return the synthetic proof delivered out of band for a test."""
        return self._delivered[challenge_id]

    def verify(self, challenge_id: str, proof: str) -> VerifiedEvidence:
        try:
            evidence = self._keys[proof]
        except KeyError:
            raise InvalidProof from None
        if evidence.challenge_id != challenge_id:
            raise InvalidProof
        return evidence


class InjectedFailure(RuntimeError):
    pass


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
    body: dict[str, str]
    cache_control: str = CACHE_CONTROL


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
class Store:
    accounts: dict[str, Account] = field(default_factory=dict)
    identities: dict[tuple[str, str], LoginIdentity] = field(default_factory=dict)
    challenges: dict[str, Challenge] = field(default_factory=dict)
    channels: dict[str, Channel] = field(default_factory=dict)
    memberships: dict[tuple[str, str], ChannelMember] = field(default_factory=dict)
    default_channels: dict[str, str] = field(default_factory=dict)
    sessions: dict[str, AccountSession] = field(default_factory=dict)

    def counts(self) -> dict[str, int]:
        return {
            "accounts": len(self.accounts),
            "identities": len(self.identities),
            "challenges": len(self.challenges),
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


@dataclass(frozen=True)
class EntryFacts:
    """Server-side entry observations, never request-supplied fields.

    True means the guard passed; False means denied; None means the guard could
    not be evaluated. The registration entry requires both guards explicitly.
    """

    request_bound: bool | None
    abuse_limits: bool | None


PASS_ENTRY = EntryFacts(request_bound=True, abuse_limits=True)


class RegistrationService:
    """A small synthetic identity boundary with swappable clock and adapter."""

    def __init__(self, clock: Clock, adapter: VerifiedEmailAdapter) -> None:
        self._clock = clock
        self._adapter = adapter
        self._state = Store()
        self._lock = threading.RLock()
        self._sequence = 0

    @property
    def state(self) -> Store:
        """Read-only view for assertions. Tests must not mutate it."""
        return self._state

    def _next_id(self) -> str:
        self._sequence += 1
        return str(uuid.UUID(int=self._sequence))

    def _problem(self, status: int, code: str, message: str) -> Problem:
        with self._lock:
            return Problem(status, code, message, self._next_id())

    def start(
        self,
        *,
        method: str,
        email: str | None = None,
        context_ref: str,
        entry: EntryFacts,
    ) -> Response:
        self._require_entry(entry, context_ref)
        if method != SUPPORTED_METHOD:
            raise self._problem(403, "forbidden", "method not enabled")
        return self._mint(
            method=method,
            email=email,
            context_ref=context_ref,
            purpose=REGISTRATION,
        )

    def _require_entry(self, entry: EntryFacts, context_ref: str) -> None:
        if entry.request_bound is False or not context_ref:
            raise self._problem(
                401, "authentication_required", "request not bound"
            )
        if entry.request_bound is not True:
            raise self._problem(
                503, "temporarily_unavailable", "request binding unavailable"
            )
        if entry.abuse_limits is False:
            raise self._problem(429, "rate_limited", "rate limited")
        if entry.abuse_limits is not True:
            raise self._problem(
                503, "temporarily_unavailable", "abuse limits unavailable"
            )

    def _mint(
        self,
        *,
        method: str,
        email: str | None,
        context_ref: str,
        purpose: str,
        lifetime: int = CHALLENGE_LIFETIME,
    ) -> Response:
        """Internal challenge creation after entry guards.

        Purpose is a server-side choice. Tests call this directly only to seed
        another purpose or method; the public start path always checks entry.
        """
        try:
            subject = normalize_email(email or "")
        except ValueError:
            raise self._problem(422, "invalid_input", "invalid input") from None
        if not context_ref:
            raise ValueError("context_ref is required")
        with self._lock:
            now = self._clock()
            challenge_id = self._next_id()
            self._state.challenges[challenge_id] = Challenge(
                id=challenge_id,
                purpose=purpose,
                context_ref=context_ref,
                method=method,
                subject=subject,
                expires_at=now + lifetime,
            )
            self._adapter.issue(challenge_id=challenge_id, subject=subject)
            return Response(
                202,
                {
                    "challenge_id": challenge_id,
                    "expires_at": rfc3339(now + lifetime),
                },
            )

    def _require_pending(
        self, challenge: Challenge | None, context_ref: str, now: int
    ) -> None:
        if (
            challenge is None
            or challenge.purpose != REGISTRATION
            or challenge.context_ref != context_ref
            or challenge.method != self._adapter.provider
            or challenge.consumed_at is not None
            or now >= challenge.expires_at
        ):
            raise self._problem(
                401, "authentication_required", "authentication required"
            )

    @staticmethod
    def _checkpoint(stage: str, fault_after: str | None) -> None:
        if stage == fault_after:
            raise InjectedFailure(f"injected failure after {stage}")

    def _replace_challenge_subject_for_test(
        self, challenge_id: str, subject: str
    ) -> None:
        """Test-only simulation of an authoritative subject change.

        The change is committed outside an exchange transaction so the locked
        recheck can observe it after preverification.
        """
        with self._lock:
            current = self._state.challenges[challenge_id]
            self._state.challenges[challenge_id] = replace(
                current, subject=normalize_email(subject)
            )

    def exchange(
        self,
        *,
        challenge_id: str,
        proof: str,
        context_ref: str,
        fault_after: str | None = None,
        before_commit: Callable[[], None] | None = None,
    ) -> Response:
        if fault_after is not None and fault_after not in STAGES:
            raise ValueError(f"unknown fault stage: {fault_after}")
        now = self._clock()
        challenge = self._state.challenges.get(challenge_id)
        self._require_pending(challenge, context_ref, now)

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
        verified_subject = evidence.subject

        if before_commit is not None:
            before_commit()

        with self._lock:
            now = self._clock()
            draft = copy.deepcopy(self._state)
            current = draft.challenges.get(challenge_id)
            self._require_pending(current, context_ref, now)
            # Recheck protected evidence against the locked challenge record.
            if evidence.subject != current.subject:
                raise self._problem(
                    401, "authentication_required", "authentication required"
                )
            draft.challenges[challenge_id] = replace(current, consumed_at=now)
            self._checkpoint("claim", fault_after)

            account_id = self._next_id()
            draft.accounts[account_id] = Account(
                id=account_id, status="active", session_generation=1
            )
            self._checkpoint("account", fault_after)

            identity_key = (self._adapter.provider, verified_subject)
            if identity_key in draft.identities:
                raise self._problem(409, "state_conflict", "registration conflict")
            draft.identities[identity_key] = LoginIdentity(
                account_id=account_id,
                provider=self._adapter.provider,
                subject=verified_subject,
                verified_at=now,
            )
            self._checkpoint("identity", fault_after)

            channel_id = self._next_id()
            draft.channels[channel_id] = Channel(
                id=channel_id,
                account_id=account_id,
                handle=f"channel-{channel_id}",
                state="active",
            )
            draft.default_channels[account_id] = channel_id
            self._checkpoint("channel", fault_after)

            draft.memberships[(channel_id, account_id)] = ChannelMember(
                channel_id=channel_id, account_id=account_id, role="owner"
            )
            self._checkpoint("membership", fault_after)

            session_id = self._next_id()
            session_expires = now + SESSION_LIFETIME
            draft.sessions[session_id] = AccountSession(
                id=session_id,
                account_id=account_id,
                generation=1,
                expires_at=session_expires,
            )
            self._checkpoint("session", fault_after)
            self._checkpoint("commit", fault_after)

            self._state = draft
            return Response(
                201,
                {
                    "account_id": account_id,
                    "session_id": session_id,
                    "access_token": f"synthetic-token-{session_id}",
                    "expires_at": rfc3339(session_expires),
                },
            )


T0 = 1_700_000_000
CONTEXT = "ctx-registration-1"
ALICE = "Alice@Example.test"
BOB = "bob@example.test"
SUCCESS_COUNTS = {
    "accounts": 1,
    "identities": 1,
    "challenges": 1,
    "channels": 1,
    "memberships": 1,
    "default_channels": 1,
    "sessions": 1,
}
EMPTY_COUNTS = {
    "accounts": 0,
    "identities": 0,
    "challenges": 0,
    "channels": 0,
    "memberships": 0,
    "default_channels": 0,
    "sessions": 0,
}


def start(
    service: RegistrationService,
    email: str = ALICE,
    entry: EntryFacts = PASS_ENTRY,
) -> Response:
    return service.start(
        method="email", email=email, context_ref=CONTEXT, entry=entry
    )


def proof_for(service: RegistrationService, challenge_id: str) -> str:
    return service._adapter.proof_for(challenge_id)


def complete(service: RegistrationService) -> Response:
    started = start(service)
    challenge_id = started.body["challenge_id"]
    return service.exchange(
        challenge_id=challenge_id,
        proof=proof_for(service, challenge_id),
        context_ref=CONTEXT,
    )


class Fixture(unittest.TestCase):
    def setUp(self) -> None:
        """Reset the synthetic adapter and store for every test method."""
        self.service, self.clock = self.make_service()

    def make_service(self) -> tuple[RegistrationService, Clock]:
        clock = Clock(T0)
        return RegistrationService(clock, VerifiedEmailAdapter()), clock

    def assert_problem(
        self,
        call: Callable[[], object],
        status: int,
        code: str,
        *,
        secret: str | None = None,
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
        if secret is not None:
            self.assertNotIn(secret, str(problem))
            self.assertNotIn(secret, repr(problem))
            self.assertNotIn(secret, repr(problem.body))
        return problem

    def assert_no_effects(self, service: RegistrationService) -> None:
        self.assertEqual(service.state.counts(), EMPTY_COUNTS)

    def assert_no_account_effects(self, service: RegistrationService) -> None:
        counts = service.state.counts()
        for key in (
            "accounts",
            "identities",
            "channels",
            "memberships",
            "default_channels",
            "sessions",
        ):
            self.assertEqual(counts[key], 0, key)


class RegistrationContractTests(Fixture):
    def test_start_shape_binds_challenge_and_exclusive_deadline(self) -> None:
        service = self.service
        response = start(service)
        self.assertEqual(response.status, 202)
        self.assertEqual(response.cache_control, CACHE_CONTROL)
        self.assertEqual(set(response.body), {"challenge_id", "expires_at"})
        uuid.UUID(response.body["challenge_id"])
        self.assertEqual(
            response.body["expires_at"], rfc3339(T0 + CHALLENGE_LIFETIME)
        )

        challenge = service.state.challenges[response.body["challenge_id"]]
        self.assertEqual(challenge.purpose, REGISTRATION)
        self.assertEqual(challenge.context_ref, CONTEXT)
        self.assertEqual(challenge.method, "email")
        self.assertEqual(challenge.subject, "alice@example.test")
        self.assertEqual(challenge.expires_at, T0 + CHALLENGE_LIFETIME)
        self.assertIsNone(challenge.consumed_at)

    def test_unverified_methods_and_malformed_email_are_rejected(self) -> None:
        for method, email, status, code in (
            ("google", None, 403, "forbidden"),
            ("apple", None, 403, "forbidden"),
            ("email", "not-an-email", 422, "invalid_input"),
        ):
            with self.subTest(method=method, email=email):
                service, _ = self.make_service()
                self.assert_problem(
                    lambda: service.start(
                        method=method,
                        email=email,
                        context_ref=CONTEXT,
                        entry=PASS_ENTRY,
                    ),
                    status,
                    code,
                )
                self.assert_no_effects(service)

    def test_registration_entry_guards_fail_without_effects(self) -> None:
        cases = (
            ("missing-context", PASS_ENTRY, "", 401, "authentication_required"),
            (
                "unbound",
                EntryFacts(False, True),
                CONTEXT,
                401,
                "authentication_required",
            ),
            (
                "binding-unavailable",
                EntryFacts(None, True),
                CONTEXT,
                503,
                "temporarily_unavailable",
            ),
            (
                "abuse-denied",
                EntryFacts(True, False),
                CONTEXT,
                429,
                "rate_limited",
            ),
            (
                "abuse-unavailable",
                EntryFacts(True, None),
                CONTEXT,
                503,
                "temporarily_unavailable",
            ),
        )
        for label, entry, context, status, code in cases:
            with self.subTest(case=label):
                service, _ = self.make_service()
                self.assert_problem(
                    lambda: service.start(
                        method="email",
                        email=ALICE,
                        context_ref=context,
                        entry=entry,
                    ),
                    status,
                    code,
                )
                self.assert_no_effects(service)

    def test_registration_entry_facts_cannot_be_omitted(self) -> None:
        with self.assertRaises(TypeError):
            self.service.start(
                method="email", email=ALICE, context_ref=CONTEXT
            )
        self.assert_no_effects(self.service)

    def test_registration_creates_one_default_channel_and_owner(self) -> None:
        service = self.service
        response = complete(service)
        self.assertEqual(response.status, 201)
        self.assertEqual(response.cache_control, CACHE_CONTROL)
        self.assertEqual(
            set(response.body),
            {"account_id", "session_id", "access_token", "expires_at"},
        )
        self.assertTrue(0 < len(response.body["access_token"]) <= 4096)
        self.assertEqual(
            response.body["expires_at"], rfc3339(T0 + SESSION_LIFETIME)
        )
        self.assertEqual(service.state.counts(), SUCCESS_COUNTS)

        account_id = response.body["account_id"]
        account = service.state.accounts[account_id]
        self.assertEqual(account.status, "active")
        self.assertEqual(account.session_generation, 1)

        channel = next(iter(service.state.channels.values()))
        self.assertEqual(channel.account_id, account_id)
        self.assertEqual(service.state.default_channels, {account_id: channel.id})
        membership = service.state.memberships[(channel.id, account_id)]
        self.assertEqual(membership.role, "owner")
        self.assertIsNone(membership.revoked_at)

        identity = service.state.identities[("email", "alice@example.test")]
        self.assertEqual(identity.account_id, account_id)
        self.assertEqual(identity.verified_at, T0)
        session = service.state.sessions[response.body["session_id"]]
        self.assertEqual(session.account_id, account_id)
        self.assertEqual(session.generation, account.session_generation)
        self.assertEqual(session.expires_at, T0 + SESSION_LIFETIME)
        self.assertIsNone(session.revoked_at)

        challenge = next(iter(service.state.challenges.values()))
        self.assertEqual(challenge.consumed_at, T0)
        proof = proof_for(service, challenge.id)
        self.assertNotIn(proof, repr(service.state))
        self.assertNotIn("synthetic-proof-", repr(service.state))
        self.assertNotIn(response.body["access_token"], repr(service.state))

    def test_two_accounts_get_independent_default_channels(self) -> None:
        service = self.service
        first = complete(service)
        started = start(service, BOB)
        challenge_id = started.body["challenge_id"]
        second = service.exchange(
            challenge_id=challenge_id,
            proof=proof_for(service, challenge_id),
            context_ref=CONTEXT,
        )
        self.assertNotEqual(first.body["account_id"], second.body["account_id"])
        self.assertEqual(len(service.state.accounts), 2)
        self.assertEqual(len(service.state.identities), 2)
        self.assertEqual(len(service.state.channels), 2)
        self.assertEqual(len(service.state.memberships), 2)
        self.assertEqual(len(service.state.sessions), 2)
        self.assertEqual(
            set(service.state.default_channels),
            {first.body["account_id"], second.body["account_id"]},
        )
        self.assertEqual(len(set(service.state.default_channels.values())), 2)

    def test_single_use_replay_has_no_further_effect(self) -> None:
        service = self.service
        complete(service)
        challenge = next(iter(service.state.challenges.values()))
        proof = proof_for(service, challenge.id)
        before = service.state.counts()
        self.assert_problem(
            lambda: service.exchange(
                challenge_id=challenge.id,
                proof=proof,
                context_ref=CONTEXT,
            ),
            401,
            "authentication_required",
            secret=proof,
        )
        self.assertEqual(service.state.counts(), before)
        self.assertEqual(challenge.consumed_at, T0)

    def test_purpose_context_method_and_unknown_proof_are_bound(self) -> None:
        for case in ("purpose", "context", "method", "proof"):
            with self.subTest(case=case):
                service, _ = self.make_service()
                if case == "purpose":
                    minted = service._mint(
                        method="email",
                        email=ALICE,
                        context_ref=CONTEXT,
                        purpose="signin",
                    )
                elif case == "context":
                    minted = start(service)
                elif case == "method":
                    # The challenge method is checked independently of proof.
                    minted = service._mint(
                        method="google",
                        email=ALICE,
                        context_ref=CONTEXT,
                        purpose=REGISTRATION,
                    )
                else:
                    minted = start(service)

                challenge_id = minted.body["challenge_id"]
                if case == "proof":
                    proof = "synthetic-proof-not-issued"
                else:
                    proof = proof_for(service, challenge_id)
                exchange_context = (
                    "ctx-other" if case == "context" else CONTEXT
                )
                if case == "method":
                    evidence = service._adapter.verify(challenge_id, proof)
                    self.assertEqual(evidence.subject, "alice@example.test")
                self.assert_problem(
                    lambda: service.exchange(
                        challenge_id=challenge_id,
                        proof=proof,
                        context_ref=exchange_context,
                    ),
                    401,
                    "authentication_required",
                    secret=proof,
                )
                self.assert_no_account_effects(service)
                self.assertNotIn(proof, repr(service.state))
                challenge = service.state.challenges[challenge_id]
                self.assertIsNone(challenge.consumed_at)
                if case == "method":
                    self.assertEqual(challenge.method, "google")

    def test_proof_is_bound_to_its_own_challenge(self) -> None:
        for target_index in (0, 1):
            with self.subTest(target=target_index):
                service, _ = self.make_service()
                first = start(service)
                second = start(service)
                challenge_ids = [
                    first.body["challenge_id"],
                    second.body["challenge_id"],
                ]
                proofs = [
                    proof_for(service, challenge_id)
                    for challenge_id in challenge_ids
                ]
                first_challenge = service.state.challenges[challenge_ids[0]]
                second_challenge = service.state.challenges[challenge_ids[1]]
                self.assertEqual(
                    (
                        first_challenge.purpose,
                        first_challenge.context_ref,
                        first_challenge.method,
                        first_challenge.subject,
                        first_challenge.expires_at,
                    ),
                    (
                        second_challenge.purpose,
                        second_challenge.context_ref,
                        second_challenge.method,
                        second_challenge.subject,
                        second_challenge.expires_at,
                    ),
                )
                self.assertNotEqual(proofs[0], proofs[1])
                target = challenge_ids[target_index]
                wrong_proof = proofs[1 - target_index]
                self.assert_problem(
                    lambda: service.exchange(
                        challenge_id=target,
                        proof=wrong_proof,
                        context_ref=CONTEXT,
                    ),
                    401,
                    "authentication_required",
                    secret=wrong_proof,
                )
                self.assert_no_account_effects(service)
                for proof in proofs:
                    self.assertNotIn(proof, repr(service.state))
                for challenge_id in challenge_ids:
                    self.assertIsNone(
                        service.state.challenges[challenge_id].consumed_at
                    )
                response = service.exchange(
                    challenge_id=target,
                    proof=proofs[target_index],
                    context_ref=CONTEXT,
                )
                self.assertEqual(response.status, 201)
                for proof in proofs:
                    self.assertNotIn(proof, repr(service.state))

    def test_verified_subject_mismatch_has_no_effects(self) -> None:
        service = self.service
        started = start(service)
        challenge_id = started.body["challenge_id"]
        # Valid challenge ID, but the adapter verifies a different subject.
        wrong_proof = service._adapter.issue(challenge_id, BOB)
        evidence = service._adapter.verify(challenge_id, wrong_proof)
        self.assertEqual(evidence.challenge_id, challenge_id)
        self.assertEqual(evidence.subject, "bob@example.test")
        self.assert_problem(
            lambda: service.exchange(
                challenge_id=challenge_id,
                proof=wrong_proof,
                context_ref=CONTEXT,
            ),
            401,
            "authentication_required",
            secret=wrong_proof,
        )
        self.assert_no_account_effects(service)
        self.assertEqual(
            service.state.counts(), {**EMPTY_COUNTS, "challenges": 1}
        )
        self.assertNotIn(wrong_proof, repr(service.state))
        challenge = service.state.challenges[challenge_id]
        self.assertEqual(challenge.subject, "alice@example.test")
        self.assertIsNone(challenge.consumed_at)

    def test_subject_change_before_lock_is_rejected(self) -> None:
        service = self.service
        started = start(service)
        challenge_id = started.body["challenge_id"]
        proof = proof_for(service, challenge_id)
        changed = []

        def change_subject() -> None:
            # Runs after proof preverification and before the locked recheck.
            service._replace_challenge_subject_for_test(challenge_id, BOB)
            changed.append(True)

        self.assert_problem(
            lambda: service.exchange(
                challenge_id=challenge_id,
                proof=proof,
                context_ref=CONTEXT,
                before_commit=change_subject,
            ),
            401,
            "authentication_required",
            secret=proof,
        )
        self.assertEqual(changed, [True])
        self.assert_no_account_effects(service)
        self.assertEqual(
            service.state.counts(), {**EMPTY_COUNTS, "challenges": 1}
        )
        challenge = service.state.challenges[challenge_id]
        self.assertEqual(challenge.subject, "bob@example.test")
        self.assertIsNone(challenge.consumed_at)
        self.assertNotIn(proof, repr(service.state))

    def test_unknown_challenge_is_rejected(self) -> None:
        service = self.service
        proof = "synthetic-proof-not-issued"
        self.assert_problem(
            lambda: service.exchange(
                challenge_id=str(uuid.UUID(int=999)),
                proof=proof,
                context_ref=CONTEXT,
            ),
            401,
            "authentication_required",
            secret=proof,
        )
        self.assert_no_effects(service)

    def test_expiry_is_exclusive_at_the_exact_instant(self) -> None:
        service, clock = self.make_service()
        started = start(service)
        challenge_id = started.body["challenge_id"]
        clock.advance(CHALLENGE_LIFETIME - 1)
        response = service.exchange(
            challenge_id=challenge_id,
            proof=proof_for(service, challenge_id),
            context_ref=CONTEXT,
        )
        self.assertEqual(response.status, 201)

        expired_service, expired_clock = self.make_service()
        expired = start(expired_service)
        expired_id = expired.body["challenge_id"]
        expired_proof = proof_for(expired_service, expired_id)
        expired_clock.advance(CHALLENGE_LIFETIME)
        self.assert_problem(
            lambda: expired_service.exchange(
                challenge_id=expired_id,
                proof=expired_proof,
                context_ref=CONTEXT,
            ),
            401,
            "authentication_required",
            secret=expired_proof,
        )
        self.assert_no_account_effects(expired_service)
        challenge = expired_service.state.challenges[expired_id]
        self.assertIsNone(challenge.consumed_at)

    def test_expiry_crossed_between_preverification_and_commit(self) -> None:
        service, clock = self.make_service()
        started = start(service)
        challenge_id = started.body["challenge_id"]
        proof = proof_for(service, challenge_id)
        crossed = []

        def cross_deadline() -> None:
            # Runs after proof preverification and before the locked recheck.
            clock.advance(CHALLENGE_LIFETIME)
            crossed.append(True)

        self.assert_problem(
            lambda: service.exchange(
                challenge_id=challenge_id,
                proof=proof,
                context_ref=CONTEXT,
                before_commit=cross_deadline,
            ),
            401,
            "authentication_required",
            secret=proof,
        )
        self.assertEqual(crossed, [True])
        self.assertEqual(clock.now, T0 + CHALLENGE_LIFETIME)
        self.assert_no_account_effects(service)
        self.assertNotIn(proof, repr(service.state))
        self.assertIsNone(service.state.challenges[challenge_id].consumed_at)

    def test_each_injected_partial_failure_rolls_back_all_effects(self) -> None:
        for stage in STAGES:
            with self.subTest(stage=stage):
                service, _ = self.make_service()
                started = start(service)
                challenge_id = started.body["challenge_id"]
                proof = proof_for(service, challenge_id)
                before = service.state.counts()
                with self.assertRaises(InjectedFailure) as caught:
                    service.exchange(
                        challenge_id=challenge_id,
                        proof=proof,
                        context_ref=CONTEXT,
                        fault_after=stage,
                    )
                self.assertNotIn(proof, str(caught.exception))
                self.assertEqual(service.state.counts(), before)
                self.assert_no_account_effects(service)
                self.assertNotIn(proof, repr(service.state))
                self.assertIsNone(
                    service.state.challenges[challenge_id].consumed_at
                )

                response = service.exchange(
                    challenge_id=challenge_id,
                    proof=proof,
                    context_ref=CONTEXT,
                )
                self.assertEqual(response.status, 201)
                self.assertEqual(service.state.counts(), SUCCESS_COUNTS)


class CompetingRegistrationTests(Fixture):
    def race(
        self,
        service: RegistrationService,
        attempts: list[tuple[str, str]],
    ) -> list[Response | Problem]:
        barrier = threading.Barrier(len(attempts))

        def exchange_one(challenge_id: str, proof: str) -> Response | Problem:
            try:
                return service.exchange(
                    challenge_id=challenge_id,
                    proof=proof,
                    context_ref=CONTEXT,
                    before_commit=lambda: barrier.wait(timeout=5),
                )
            except Problem as problem:
                return problem

        with ThreadPoolExecutor(max_workers=len(attempts)) as pool:
            futures = [
                pool.submit(exchange_one, challenge_id, proof)
                for challenge_id, proof in attempts
            ]
            return [future.result(timeout=10) for future in futures]

    def split(
        self, outcomes: list[Response | Problem]
    ) -> tuple[Response, Problem]:
        responses = [item for item in outcomes if isinstance(item, Response)]
        problems = [item for item in outcomes if isinstance(item, Problem)]
        self.assertEqual(len(responses), 1)
        self.assertEqual(len(problems), 1)
        return responses[0], problems[0]

    def test_barrier_same_challenge_has_one_winner(self) -> None:
        service = self.service
        started = start(service)
        challenge_id = started.body["challenge_id"]
        proof = proof_for(service, challenge_id)
        outcomes = self.race(
            service,
            [(challenge_id, proof), (challenge_id, proof)],
        )
        response, problem = self.split(outcomes)
        self.assertEqual(response.status, 201)
        self.assertEqual(
            (problem.status, problem.code),
            (401, "authentication_required"),
        )
        self.assertNotIn(proof, str(problem))
        self.assertEqual(service.state.counts(), SUCCESS_COUNTS)
        challenge = service.state.challenges[challenge_id]
        self.assertEqual(challenge.consumed_at, T0)

    def test_barrier_same_subject_has_one_account_and_no_linking(self) -> None:
        service = self.service
        first = start(service)
        second = start(service)
        challenge_ids = [
            first.body["challenge_id"],
            second.body["challenge_id"],
        ]
        proofs = [
            proof_for(service, challenge_id) for challenge_id in challenge_ids
        ]
        self.assertNotEqual(proofs[0], proofs[1])
        outcomes = self.race(
            service,
            [
                (challenge_ids[0], proofs[0]),
                (challenge_ids[1], proofs[1]),
            ],
        )
        response, problem = self.split(outcomes)
        self.assertEqual(response.status, 201)
        self.assertEqual(
            (problem.status, problem.code), (409, "state_conflict")
        )
        self.assertNotIn("alice@example.test", problem.body["message"])
        for proof in proofs:
            self.assertNotIn(proof, str(problem))
        self.assertEqual(
            service.state.counts(),
            {
                "accounts": 1,
                "identities": 1,
                "challenges": 2,
                "channels": 1,
                "memberships": 1,
                "default_channels": 1,
                "sessions": 1,
            },
        )
        self.assertEqual(
            service.state.identities[("email", "alice@example.test")].account_id,
            response.body["account_id"],
        )
        self.assertEqual(
            sum(
                1
                for challenge in service.state.challenges.values()
                if challenge.consumed_at is not None
            ),
            1,
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
