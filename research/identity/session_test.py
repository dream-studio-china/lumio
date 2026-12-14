"""TEST-50 TASK-29 account-session and recovery model. Synthetic and offline.

Follows docs/04-design/API_DESIGN.md, the client identity routes,
docs/06-security/ACTIONS.csv and docs/04-design/PHYSICAL_HANDOFFS.md. Only the
Identity domain writes accounts, sessions and challenges. Session mutations bind
one fixed action before guards; unknown, foreign or mismatched actions deny by
default. A denial changes no record and increments no effect counter. Synthetic
proofs are challenge-bound and delivered out of band to the test. Suspension is
an account state. Revocation is a session state or an old generation. No bearer
token, cookie, provider call, network access, timing, idempotency cache or
persistence is modeled. Challenge consumption is the replay guard. Error bodies,
dependent playback rechecks, session transport and production concurrency are
not modeled. This research fixture does not enable any production route.
"""
from __future__ import annotations

import copy
import csv
import unittest
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

MATRIX = Path(__file__).resolve().parents[2] / "docs/06-security/ACTIONS.csv"
with MATRIX.open(encoding="utf-8", newline="") as stream:
    RULES = {row["action"]: row for row in csv.DictReader(stream)}

T0 = 1_700_000_000
CONTEXT = "ctx-session-1"
CHALLENGE_LIFETIME = 600
SESSION_LIFETIME = 3600
CACHE_CONTROL = "no-store"
ALICE = "alice@example.test"
BOB = "bob@example.test"
CAROL = "carol@example.test"
ACTION_END = "session.end"
ACTION_REVOKE_ALL = "session.revoke_all"


def normalize_email(value: str) -> str:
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


class EmailProofs:
    """Verified-email test double with challenge-bound synthetic proofs.

    Proofs are delivered out of band to the test and never stored in service
    state. A proof is valid for one challenge and subject only; it is not a real
    credential.
    """

    provider = "email"

    def __init__(self) -> None:
        self._bound: dict[str, tuple[str, str]] = {}
        self._delivered: dict[str, str] = {}
        self._sequence = 0

    def issue(self, challenge_id: str, subject: str) -> str:
        self._sequence += 1
        proof = f"synthetic-proof-{self._sequence:04d}"
        self._bound[proof] = (challenge_id, normalize_email(subject))
        self._delivered[challenge_id] = proof
        return proof

    def proof_for(self, challenge_id: str) -> str:
        """Return the synthetic proof delivered out of band for a test."""
        return self._delivered[challenge_id]

    def verify(self, challenge_id: str, proof: str) -> str:
        try:
            bound_challenge, subject = self._bound[proof]
        except (KeyError, TypeError):
            raise InvalidProof from None
        if bound_challenge != challenge_id:
            raise InvalidProof
        return subject


class Clock:
    def __init__(self, now: int) -> None:
        self.now = now

    def __call__(self) -> int:
        return self.now

    def advance(self, seconds: int) -> None:
        self.now += seconds


@dataclass
class Account:
    id: str
    status: str
    generation: int


@dataclass
class AccountSession:
    id: str
    account_id: str
    generation: int
    expires_at: int
    revoked_at: int | None = None


@dataclass
class Challenge:
    id: str
    purpose: str
    context_ref: str
    method: str
    subject: str
    account_id: str | None
    generation: int | None
    expires_at: int
    consumed_at: int | None = None


@dataclass
class Store:
    accounts: dict[str, Account] = field(default_factory=dict)
    identities: dict[str, str] = field(default_factory=dict)
    sessions: dict[str, AccountSession] = field(default_factory=dict)
    challenges: dict[str, Challenge] = field(default_factory=dict)


@dataclass(frozen=True)
class Outcome:
    state: str
    status: int
    body: dict[str, object] | None = None
    cache_control: str = CACHE_CONTROL

    @property
    def allowed(self) -> bool:
        return self.state == "allowed"


class SessionService:
    """Small fail-closed identity boundary for synthetic account sessions."""

    def __init__(self, clock: Clock, adapter: EmailProofs) -> None:
        self.clock = clock
        self.adapter = adapter
        self.store = Store()
        self.effects: Counter[str] = Counter()
        self.available = True
        self._sequence: Counter[str] = Counter()

    def snapshot(self) -> tuple[object, dict[str, int]]:
        """Everything a request could change; a denial must leave it equal."""
        return copy.deepcopy(self.store), dict(self.effects)

    def _id(self, kind: str) -> str:
        self._sequence[kind] += 1
        return f"{kind}-{self._sequence[kind]}"

    def _unauthorized(self) -> Outcome:
        return Outcome("unauthenticated", 401)

    def seed_account(
        self, *, email: str, status: str = "active", sessions: int = 1
    ) -> tuple[str, tuple[str, ...]]:
        """Create deterministic preconditions; this is not a registration path."""
        subject = normalize_email(email)
        if subject in self.store.identities:
            raise ValueError("duplicate synthetic subject")
        account = Account(self._id("account"), status, 1)
        self.store.accounts[account.id] = account
        self.store.identities[subject] = account.id
        return account.id, tuple(self._issue(account) for _ in range(sessions))

    def _issue(self, account: Account) -> str:
        session_id = self._id("session")
        self.store.sessions[session_id] = AccountSession(
            session_id,
            account.id,
            account.generation,
            self.clock() + SESSION_LIFETIME,
        )
        return session_id

    def start(
        self,
        purpose: str,
        *,
        email: str,
        context_ref: str = CONTEXT,
        method: str = "email",
    ) -> Outcome:
        """Mint a challenge without disclosing whether the account exists."""
        if purpose not in ("signin", "recovery"):
            raise ValueError(f"unsupported purpose: {purpose}")
        if not context_ref:
            raise ValueError("context_ref is required")
        if not self.available:
            return Outcome("unavailable", 503)
        if method != self.adapter.provider:
            return Outcome("denied", 403)
        try:
            subject = normalize_email(email)
        except ValueError:
            return Outcome("invalid", 422)

        account_id = self.store.identities.get(subject)
        account = self.store.accounts.get(account_id) if account_id else None
        now = self.clock()
        challenge_id = self._id("challenge")
        self.store.challenges[challenge_id] = Challenge(
            challenge_id,
            purpose,
            context_ref,
            method,
            subject,
            account.id if account else None,
            account.generation if account else None,
            now + CHALLENGE_LIFETIME,
        )
        self.adapter.issue(challenge_id, subject)
        self.effects[f"{purpose}.start"] += 1
        return Outcome(
            "allowed",
            202,
            {
                "challenge_id": challenge_id,
                "expires_at": now + CHALLENGE_LIFETIME,
            },
        )

    def _stale(
        self, challenge: Challenge | None, purpose: str, context_ref: str
    ) -> bool:
        return (
            challenge is None
            or challenge.purpose != purpose
            or challenge.context_ref != context_ref
            or challenge.method != self.adapter.provider
            or challenge.consumed_at is not None
            or self.clock() >= challenge.expires_at
        )

    def _verified(self, challenge: Challenge, proof: str) -> bool:
        try:
            return (
                self.adapter.verify(challenge.id, proof) == challenge.subject
            )
        except InvalidProof:
            return False

    def exchange(
        self, *, challenge_id: str, proof: str, context_ref: str = CONTEXT
    ) -> Outcome:
        """Consume sign-in evidence and issue one session."""
        if not self.available:
            return Outcome("unavailable", 503)
        challenge = self.store.challenges.get(challenge_id)
        if self._stale(challenge, "signin", context_ref):
            return self._unauthorized()
        if not self._verified(challenge, proof):
            return self._unauthorized()
        account = (
            self.store.accounts.get(challenge.account_id)
            if challenge.account_id
            else None
        )
        if account is None:
            return self._unauthorized()
        if account.status != "active":
            return Outcome("denied", 403)
        if challenge.generation != account.generation:
            return self._unauthorized()

        challenge.consumed_at = self.clock()
        session_id = self._issue(account)
        self.effects["identity.exchange"] += 1
        return Outcome(
            "allowed",
            201,
            {
                "account_id": account.id,
                "session_id": session_id,
                "expires_at": self.clock() + SESSION_LIFETIME,
            },
        )

    def finish_recovery(
        self, *, challenge_id: str, proof: str, context_ref: str = CONTEXT
    ) -> Outcome:
        """Advance the generation, invalidate proofs and require fresh sign-in."""
        if not self.available:
            return Outcome("unavailable", 503)
        challenge = self.store.challenges.get(challenge_id)
        if self._stale(challenge, "recovery", context_ref):
            return self._unauthorized()
        if not self._verified(challenge, proof):
            return self._unauthorized()
        account = (
            self.store.accounts.get(challenge.account_id)
            if challenge.account_id
            else None
        )
        if account is None:
            return self._unauthorized()
        if account.status != "active":
            return Outcome("denied", 403)
        if challenge.generation != account.generation:
            return self._unauthorized()

        now = self.clock()
        challenge.consumed_at = now
        account.generation += 1
        for pending in self.store.challenges.values():
            if pending.account_id == account.id and pending.consumed_at is None:
                pending.consumed_at = now
        self.effects["recovery.finish"] += 1
        return Outcome("allowed", 200, {"state": "reauthenticate"})

    def resolve(self, session_id: str) -> Outcome:
        if not self.available:
            return Outcome("unavailable", 503)
        session = self.store.sessions.get(session_id)
        if (
            session is None
            or session.revoked_at is not None
            or self.clock() >= session.expires_at
        ):
            return self._unauthorized()
        account = self.store.accounts.get(session.account_id)
        if account is None:
            return self._unauthorized()
        if account.status != "active":
            return Outcome("denied", 403)
        if session.generation != account.generation:
            return self._unauthorized()
        return Outcome("allowed", 200)

    def _guard(
        self,
        session_id: str,
        action: str,
        facts: dict[str, bool | None] | None = None,
    ) -> Outcome:
        if not self.available:
            return Outcome("unavailable", 503)
        row = RULES.get(action)
        if (
            row is None
            or row["realm"] != "personal"
            or "account" not in row["roles"].split("|")
        ):
            return Outcome("denied", 403)
        resolved = self.resolve(session_id)
        if not resolved.allowed:
            return resolved
        facts = facts or {}
        for check in row["checks"].split():
            if check == "self":
                continue
            if facts.get(check) is False:
                return Outcome("denied", 403)
            if facts.get(check) is not True:
                return Outcome("unavailable", 503)
        return resolved

    def _bound_guard(
        self,
        session_id: str,
        expected_action: str,
        action: str,
        facts: dict[str, bool | None] | None,
    ) -> Outcome:
        """Require the operation's fixed action before any guard lookup."""
        if action != expected_action:
            return Outcome("denied", 403)
        return self._guard(session_id, expected_action, facts)

    def end(
        self,
        session_id: str,
        *,
        action: str = ACTION_END,
        facts: dict[str, bool | None] | None = None,
    ) -> Outcome:
        guard = self._bound_guard(session_id, ACTION_END, action, facts)
        if not guard.allowed:
            return guard
        self.store.sessions[session_id].revoked_at = self.clock()
        self.effects[ACTION_END] += 1
        return Outcome("allowed", 200, {"state": "closed"})

    def revoke_all(
        self,
        session_id: str,
        *,
        action: str = ACTION_REVOKE_ALL,
        facts: dict[str, bool | None] | None = None,
    ) -> Outcome:
        guard = self._bound_guard(
            session_id, ACTION_REVOKE_ALL, action, facts
        )
        if not guard.allowed:
            return guard
        session = self.store.sessions[session_id]
        self.store.accounts[session.account_id].generation += 1
        self.effects[ACTION_REVOKE_ALL] += 1
        return Outcome("allowed", 200, {"state": "closed"})


class Fixture(unittest.TestCase):
    def make(self) -> tuple[SessionService, Clock]:
        clock = Clock(T0)
        return SessionService(clock, EmailProofs()), clock

    @staticmethod
    def delivered_proof(service: SessionService, started: Outcome) -> str:
        challenge_id = str(started.body["challenge_id"])
        return service.adapter.proof_for(challenge_id)

    def sign_in(self, service: SessionService, email: str = ALICE) -> Outcome:
        started = service.start("signin", email=email)
        self.assertEqual(started.status, 202)
        return service.exchange(
            challenge_id=str(started.body["challenge_id"]),
            proof=self.delivered_proof(service, started),
        )

    def recover(self, service: SessionService, email: str = ALICE) -> Outcome:
        started = service.start("recovery", email=email)
        self.assertEqual(started.status, 202)
        return service.finish_recovery(
            challenge_id=str(started.body["challenge_id"]),
            proof=self.delivered_proof(service, started),
        )

    def no_change(
        self,
        service: SessionService,
        request,
        state: str,
        status: int | None = None,
    ) -> Outcome:
        before = service.snapshot()
        result = request()
        self.assertEqual(result.state, state)
        if status is not None:
            self.assertEqual(result.status, status)
        self.assertFalse(result.allowed)
        self.assertEqual(service.snapshot(), before)
        return result


class SessionContractTests(Fixture):
    def test_signin_shape_generation_and_no_credentials(self) -> None:
        service, _ = self.make()
        account_id, _ = service.seed_account(email=ALICE, sessions=0)
        self.no_change(
            service,
            lambda: service.start("signin", email=ALICE, method="google"),
            "denied",
            403,
        )
        started = service.start("signin", email=ALICE)
        self.assertEqual(
            (started.status, started.cache_control), (202, CACHE_CONTROL)
        )
        self.assertEqual(set(started.body), {"challenge_id", "expires_at"})
        self.assertEqual(started.body["expires_at"], T0 + CHALLENGE_LIFETIME)
        challenge_id = str(started.body["challenge_id"])
        proof = service.adapter.proof_for(challenge_id)
        self.no_change(
            service,
            lambda: service.exchange(
                challenge_id=challenge_id,
                proof=proof,
                context_ref="ctx-other",
            ),
            "unauthenticated",
            401,
        )

        response = service.exchange(challenge_id=challenge_id, proof=proof)
        self.assertEqual(
            (response.status, response.cache_control), (201, CACHE_CONTROL)
        )
        self.assertEqual(
            set(response.body), {"account_id", "session_id", "expires_at"}
        )
        self.assertEqual(response.body["account_id"], account_id)
        self.assertEqual(response.body["expires_at"], T0 + SESSION_LIFETIME)
        session = service.store.sessions[str(response.body["session_id"])]
        self.assertEqual((session.generation, session.revoked_at), (1, None))
        self.assertEqual(
            service.store.challenges[challenge_id].consumed_at, T0
        )
        self.assertEqual(service.effects["identity.exchange"], 1)
        self.assertNotIn(proof, repr(service.store))
        self.assertNotIn("token", repr(service.store).casefold())

    def test_unknown_suspended_expired_and_replayed_challenges_deny(self) -> None:
        suspended, _ = self.make()
        suspended.seed_account(email=ALICE, status="suspended")
        started = suspended.start("signin", email=ALICE)
        challenge_id = str(started.body["challenge_id"])
        self.no_change(
            suspended,
            lambda: suspended.exchange(
                challenge_id=challenge_id,
                proof=suspended.adapter.proof_for(challenge_id),
            ),
            "denied",
            403,
        )
        self.assertIsNone(
            suspended.store.challenges[challenge_id].consumed_at
        )

        unknown, _ = self.make()
        started = unknown.start("signin", email=CAROL)
        challenge_id = str(started.body["challenge_id"])
        self.no_change(
            unknown,
            lambda: unknown.exchange(
                challenge_id=challenge_id,
                proof=unknown.adapter.proof_for(challenge_id),
            ),
            "unauthenticated",
            401,
        )
        self.assertEqual((unknown.store.accounts, unknown.store.sessions), ({}, {}))

        expired, clock = self.make()
        expired.seed_account(email=ALICE, sessions=0)
        started = expired.start("signin", email=ALICE)
        challenge_id = str(started.body["challenge_id"])
        clock.advance(CHALLENGE_LIFETIME)
        self.no_change(
            expired,
            lambda: expired.exchange(
                challenge_id=challenge_id,
                proof=expired.adapter.proof_for(challenge_id),
            ),
            "unauthenticated",
            401,
        )

        replayed, _ = self.make()
        replayed.seed_account(email=ALICE, sessions=0)
        response = self.sign_in(replayed)
        self.assertEqual(response.status, 201)
        challenge_id = next(
            challenge.id
            for challenge in replayed.store.challenges.values()
            if challenge.purpose == "signin"
        )
        self.no_change(
            replayed,
            lambda: replayed.exchange(
                challenge_id=challenge_id,
                proof=replayed.adapter.proof_for(challenge_id),
            ),
            "unauthenticated",
            401,
        )
        self.assertEqual(replayed.effects["identity.exchange"], 1)


class SessionLifecycleTests(Fixture):
    def test_session_end_and_revoke_all(self) -> None:
        service, _ = self.make()
        alice_id, alice_sessions = service.seed_account(email=ALICE, sessions=2)
        _, bob_sessions = service.seed_account(email=BOB)

        ended = service.end(alice_sessions[0])
        self.assertEqual(
            (ended.status, ended.body), (200, {"state": "closed"})
        )
        self.assertEqual(service.resolve(alice_sessions[0]).status, 401)
        self.assertTrue(service.resolve(alice_sessions[1]).allowed)
        self.assertTrue(service.resolve(bob_sessions[0]).allowed)
        self.no_change(
            service,
            lambda: service.end(alice_sessions[0]),
            "unauthenticated",
            401,
        )
        self.assertEqual(service.effects["session.end"], 1)

        for facts, state, status in (
            ({"recent_auth": False}, "denied", 403),
            ({}, "unavailable", 503),
            ({"recent_auth": None}, "unavailable", 503),
        ):
            with self.subTest(facts=facts):
                self.no_change(
                    service,
                    lambda facts=facts: service.revoke_all(
                        alice_sessions[1], facts=facts
                    ),
                    state,
                    status,
                )

        revoked = service.revoke_all(
            alice_sessions[1], facts={"recent_auth": True}
        )
        self.assertEqual(
            (revoked.status, revoked.body), (200, {"state": "closed"})
        )
        self.assertEqual(service.store.accounts[alice_id].generation, 2)
        for session_id in alice_sessions:
            self.assertEqual(service.resolve(session_id).status, 401)
        self.assertEqual(service.store.sessions[alice_sessions[0]].revoked_at, T0)
        self.assertIsNone(service.store.sessions[alice_sessions[1]].revoked_at)
        self.assertTrue(service.resolve(bob_sessions[0]).allowed)
        self.no_change(
            service,
            lambda: service.revoke_all(
                alice_sessions[1], facts={"recent_auth": True}
            ),
            "unauthenticated",
            401,
        )
        self.assertEqual(service.effects["session.revoke_all"], 1)

    def test_suspended_and_expired_sessions_deny_without_change(self) -> None:
        suspended, _ = self.make()
        _, sessions = suspended.seed_account(email=ALICE, status="suspended")
        for request, state, status in (
            (lambda: suspended.resolve(sessions[0]), "denied", 403),
            (lambda: suspended.end(sessions[0]), "denied", 403),
            (
                lambda: suspended.revoke_all(
                    sessions[0], facts={"recent_auth": True}
                ),
                "denied",
                403,
            ),
        ):
            self.no_change(suspended, request, state, status)
        self.assertFalse(suspended.effects)

        expired, clock = self.make()
        _, sessions = expired.seed_account(email=ALICE)
        clock.advance(SESSION_LIFETIME - 1)
        self.assertTrue(expired.resolve(sessions[0]).allowed)
        clock.advance(1)
        self.no_change(
            expired,
            lambda: expired.resolve(sessions[0]),
            "unauthenticated",
            401,
        )
        self.no_change(
            expired,
            lambda: expired.end(sessions[0]),
            "unauthenticated",
            401,
        )

    def test_outage_blocks_mutations_and_retries_without_change(self) -> None:
        service, _ = self.make()
        _, sessions = service.seed_account(email=ALICE)
        signin = service.start("signin", email=ALICE)
        recovery = service.start("recovery", email=ALICE)
        signin_id = str(signin.body["challenge_id"])
        signin_proof = service.adapter.proof_for(signin_id)
        recovery_id = str(recovery.body["challenge_id"])
        recovery_proof = service.adapter.proof_for(recovery_id)
        before = service.snapshot()
        service.available = False

        for request in (
            lambda: service.resolve(sessions[0]),
            lambda: service.exchange(
                challenge_id=signin_id,
                proof=signin_proof,
            ),
            lambda: service.finish_recovery(
                challenge_id=recovery_id,
                proof=recovery_proof,
            ),
            lambda: service.end(sessions[0]),
            lambda: service.revoke_all(
                sessions[0], facts={"recent_auth": True}
            ),
            lambda: service.start("signin", email=ALICE),
        ):
            self.no_change(service, request, "unavailable", 503)
        self.assertEqual(service.snapshot(), before)

        service.available = True
        response = service.exchange(
            challenge_id=signin_id,
            proof=signin_proof,
        )
        self.assertEqual(response.status, 201)
        self.assertTrue(service.resolve(str(response.body["session_id"])).allowed)

    def test_unknown_and_foreign_actions_default_to_deny(self) -> None:
        service, _ = self.make()
        account_id, sessions = service.seed_account(email=ALICE)
        for action in ("undefined.action", "identity.exchange", "signin.start"):
            with self.subTest(action=action):
                self.no_change(
                    service,
                    lambda action=action: service.end(
                        sessions[0], action=action
                    ),
                    "denied",
                    403,
                )
                self.no_change(
                    service,
                    lambda action=action: service.revoke_all(
                        sessions[0],
                        action=action,
                        facts={"recent_auth": True},
                    ),
                    "denied",
                    403,
                )
        self.assertEqual(service.store.accounts[account_id].generation, 1)
        self.assertFalse(service.effects)

    def test_fixed_actions_reject_mismatches_before_guards(self) -> None:
        service, _ = self.make()
        account_id, sessions = service.seed_account(email=ALICE, sessions=2)
        before = service.snapshot()
        # Reproduce the lead's revoke_all bypass and the reverse direction.
        for request in (
            lambda: service.revoke_all(sessions[0], action=ACTION_END),
            lambda: service.revoke_all(sessions[0], action="wallet.read"),
            lambda: service.end(
                sessions[0],
                action=ACTION_REVOKE_ALL,
                facts={"recent_auth": True},
            ),
            lambda: service.end(sessions[0], action="wallet.read"),
        ):
            self.no_change(service, request, "denied", 403)
        self.assertEqual(service.store.accounts[account_id].generation, 1)
        for session in sessions:
            self.assertTrue(service.resolve(session).allowed)
        self.assertEqual(service.snapshot(), before)

        self.no_change(
            service,
            lambda: service.revoke_all(sessions[0]),
            "unavailable",
            503,
        )
        ended = service.end(sessions[0])
        self.assertEqual(
            (ended.status, ended.body), (200, {"state": "closed"})
        )
        self.assertEqual(service.effects[ACTION_END], 1)
        revoked = service.revoke_all(
            sessions[1], facts={"recent_auth": True}
        )
        self.assertEqual(
            (revoked.status, revoked.body), (200, {"state": "closed"})
        )
        self.assertEqual(service.store.accounts[account_id].generation, 2)
        self.assertEqual(service.effects[ACTION_REVOKE_ALL], 1)
        for session in sessions:
            self.assertEqual(service.resolve(session).status, 401)


class RecoveryTests(Fixture):
    def test_recovery_start_does_not_disclose_membership(self) -> None:
        service, _ = self.make()
        account_id, _ = service.seed_account(email=ALICE)
        known = service.start("recovery", email=ALICE)
        unknown = service.start("recovery", email=CAROL)
        self.assertEqual((known.status, known.cache_control), (202, CACHE_CONTROL))
        self.assertEqual(set(known.body), set(unknown.body))
        self.assertEqual(known.body["expires_at"], unknown.body["expires_at"])
        self.assertEqual(unknown.status, 202)
        known_challenge = service.store.challenges[str(known.body["challenge_id"])]
        unknown_challenge = service.store.challenges[
            str(unknown.body["challenge_id"])
        ]
        self.assertEqual(
            (known_challenge.account_id, known_challenge.generation),
            (account_id, 1),
        )
        self.assertEqual(
            (unknown_challenge.account_id, unknown_challenge.generation),
            (None, None),
        )
        self.assertEqual(len(service.store.accounts), 1)
        self.assertEqual(service.effects["recovery.start"], 2)

    def test_recovery_rejects_wrong_purpose_context_and_unknown_account(self) -> None:
        service, _ = self.make()
        account_id, _ = service.seed_account(email=ALICE, sessions=0)
        signin = service.start("signin", email=ALICE)
        signin_id = str(signin.body["challenge_id"])
        signin_proof = service.adapter.proof_for(signin_id)
        self.no_change(
            service,
            lambda: service.finish_recovery(
                challenge_id=signin_id,
                proof=signin_proof,
            ),
            "unauthenticated",
            401,
        )
        self.assertEqual(service.store.accounts[account_id].generation, 1)
        self.assertIsNone(service.store.challenges[signin_id].consumed_at)
        self.assertEqual(
            service.exchange(
                challenge_id=signin_id,
                proof=signin_proof,
            ).status,
            201,
        )

        recovery = service.start("recovery", email=ALICE)
        recovery_id = str(recovery.body["challenge_id"])
        recovery_proof = service.adapter.proof_for(recovery_id)
        self.no_change(
            service,
            lambda: service.exchange(
                challenge_id=recovery_id,
                proof=recovery_proof,
            ),
            "unauthenticated",
            401,
        )
        self.no_change(
            service,
            lambda: service.finish_recovery(
                challenge_id=recovery_id,
                proof=recovery_proof,
                context_ref="ctx-other",
            ),
            "unauthenticated",
            401,
        )
        self.assertEqual(
            service.finish_recovery(
                challenge_id=recovery_id,
                proof=recovery_proof,
            ).status,
            200,
        )

        unknown, _ = self.make()
        started = unknown.start("recovery", email=CAROL)
        started_id = str(started.body["challenge_id"])
        self.no_change(
            unknown,
            lambda: unknown.finish_recovery(
                challenge_id=started_id,
                proof=unknown.adapter.proof_for(started_id),
            ),
            "unauthenticated",
            401,
        )
        self.assertEqual((unknown.store.accounts, unknown.store.sessions), ({}, {}))

    def test_recovery_invalidates_all_old_generations_and_pending_proofs(self) -> None:
        service, _ = self.make()
        alice_id, alice_sessions = service.seed_account(email=ALICE, sessions=2)
        bob_id, bob_sessions = service.seed_account(email=BOB)
        old_signin = service.start("signin", email=ALICE)
        old_signin_id = str(old_signin.body["challenge_id"])
        old_signin_proof = service.adapter.proof_for(old_signin_id)
        first = self.recover(service)
        self.assertEqual(
            (first.status, first.body), (200, {"state": "reauthenticate"})
        )
        self.assertEqual(service.store.accounts[alice_id].generation, 2)
        self.assertEqual(service.store.accounts[bob_id].generation, 1)
        for session_id in alice_sessions:
            self.assertEqual(service.resolve(session_id).status, 401)
            self.assertIsNone(service.store.sessions[session_id].revoked_at)
        self.assertTrue(service.resolve(bob_sessions[0]).allowed)
        self.assertEqual(
            service.store.challenges[old_signin_id].consumed_at,
            T0,
        )
        self.no_change(
            service,
            lambda: service.exchange(
                challenge_id=old_signin_id,
                proof=old_signin_proof,
            ),
            "unauthenticated",
            401,
        )
        self.assertEqual(service.effects["recovery.finish"], 1)

        fresh = self.sign_in(service)
        self.assertEqual(fresh.status, 201)
        fresh_id = str(fresh.body["session_id"])
        self.assertEqual(service.store.sessions[fresh_id].generation, 2)
        self.assertTrue(service.resolve(fresh_id).allowed)
        self.assertEqual(self.recover(service).status, 200)
        self.assertEqual(service.store.accounts[alice_id].generation, 3)
        self.assertEqual(service.resolve(fresh_id).status, 401)
        self.assertTrue(service.resolve(bob_sessions[0]).allowed)
        self.assertEqual(service.effects["recovery.finish"], 2)

    def test_recovery_never_unlocks_a_suspended_account(self) -> None:
        service, _ = self.make()
        account_id, sessions = service.seed_account(
            email=ALICE, status="suspended"
        )
        started = service.start("recovery", email=ALICE)
        challenge_id = str(started.body["challenge_id"])
        self.no_change(
            service,
            lambda: service.finish_recovery(
                challenge_id=challenge_id,
                proof=service.adapter.proof_for(challenge_id),
            ),
            "denied",
            403,
        )
        self.assertEqual(service.store.accounts[account_id].generation, 1)
        self.assertEqual(service.resolve(sessions[0]).status, 403)
        self.assertEqual(service.effects["recovery.finish"], 0)


class ProofBindingTests(Fixture):
    def test_proof_is_bound_to_one_challenge(self) -> None:
        service, _ = self.make()
        service.seed_account(email=ALICE, sessions=0)
        first = service.start("signin", email=ALICE)
        second = service.start("signin", email=ALICE)
        first_id = str(first.body["challenge_id"])
        second_id = str(second.body["challenge_id"])
        first_proof = service.adapter.proof_for(first_id)
        second_proof = service.adapter.proof_for(second_id)
        self.assertNotEqual(first_proof, second_proof)

        for challenge_id, proof in (
            (second_id, first_proof),
            (first_id, second_proof),
        ):
            with self.subTest(challenge_id=challenge_id, proof=proof):
                self.no_change(
                    service,
                    lambda challenge_id=challenge_id, proof=proof: (
                        service.exchange(
                            challenge_id=challenge_id, proof=proof
                        )
                    ),
                    "unauthenticated",
                    401,
                )

        self.assertEqual(
            service.exchange(
                challenge_id=second_id, proof=second_proof
            ).status,
            201,
        )
        self.assertIsNone(service.store.challenges[first_id].consumed_at)
        self.assertEqual(
            service.exchange(
                challenge_id=first_id, proof=first_proof
            ).status,
            201,
        )
        self.assertEqual(service.effects["identity.exchange"], 2)
        self.assertNotIn(first_proof, repr(service.store))

    def test_proof_does_not_cross_signin_and_recovery(self) -> None:
        service, _ = self.make()
        account_id, sessions = service.seed_account(email=ALICE)
        signin = service.start("signin", email=ALICE)
        recovery = service.start("recovery", email=ALICE)
        signin_id = str(signin.body["challenge_id"])
        recovery_id = str(recovery.body["challenge_id"])
        signin_proof = service.adapter.proof_for(signin_id)
        recovery_proof = service.adapter.proof_for(recovery_id)

        self.no_change(
            service,
            lambda: service.finish_recovery(
                challenge_id=signin_id, proof=recovery_proof
            ),
            "unauthenticated",
            401,
        )
        self.no_change(
            service,
            lambda: service.exchange(
                challenge_id=recovery_id, proof=signin_proof
            ),
            "unauthenticated",
            401,
        )

        self.assertEqual(
            service.exchange(
                challenge_id=signin_id, proof=signin_proof
            ).status,
            201,
        )
        self.assertEqual(
            service.finish_recovery(
                challenge_id=recovery_id, proof=recovery_proof
            ).status,
            200,
        )
        self.assertEqual(service.store.accounts[account_id].generation, 2)
        self.assertEqual(service.effects["identity.exchange"], 1)
        self.assertEqual(service.effects["recovery.finish"], 1)
        self.assertEqual(service.resolve(sessions[0]).status, 401)
        self.assertNotIn(signin_proof, repr(service.store))
        self.assertNotIn(recovery_proof, repr(service.store))


if __name__ == "__main__":
    unittest.main(verbosity=2)
