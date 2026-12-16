"""TEST-50 browser credential transport boundary model for TASK-29 research.

Synthetic, offline, standard-library-only fixture; never import into production.
It models only the first scoped entry operations from the client contract and
the TASK-29 handoff:

  POST /api/v1/identity/guests         guest.start        -> 201 GuestStarted
  POST /api/v1/identity/registrations  registration.start -> 202 ChallengeStarted
  POST /api/v1/identity/exchanges      identity.exchange  -> 201 AccountStarted

Requests and responses are plain data. Values minted by the fixture are
deterministic opaque strings and time comes from an explicit deterministic
clock. Entry guards are synthetic server-side observations and default-deny:
missing/non-boolean facts return 503 without state or effect changes; False
returns generic denial. Origin, server-recognized initiation-context binding,
cookie-dependent CSRF and the bounded host-only lumio_guest cookie are modeled
at the browser boundary. The account bearer exists only in the exchange success
body and resolves only from the modeled Authorization bearer header; the guest
cookie resolves only from the modeled lumio_guest cookie. On entry mutations a
presented lumio_guest cookie must be live (known, unexpired and unrevoked) and
its server-side context must match the resolved initiation context, including
when a valid CSRF token exists for a different context. Duplicate
security-sensitive headers/cookies fail closed.

Status mapping note: the contract fixes success statuses, exact success body
shapes, Cache-Control: no-store, and the generic application/problem+json
envelope {code, message, correlation_id}. It declares error statuses but does
not fix every transport-boundary refusal to a specific one. This fixture uses
only declared codes: 400 invalid_request and 422 invalid_input for malformed
input, 404 not_found for unmatched routes, 403 forbidden as the generic denial
for origin/CSRF/context/guard/challenge/proof refusals, and 503
temporarily_unavailable for missing/non-boolean guard facts or authority
outages. That mapping is synthetic, not a production contract decision.

Limits (README table-compatible):
- Invariant to challenge: Entry mutations require a trusted browser origin,
  server-recognized initiation context and explicit guard facts; cookie-
  dependent mutations require a CSRF token bound to the resolved context and
  any presented lumio_guest cookie must be live and bound to that same context;
  guest.start issues only a bounded host-only Secure/HttpOnly/SameSite=Lax
  lumio_guest cookie; duplicate security-sensitive headers/cookies fail closed;
  account bearer and guest cookie transports never cross-accept; refusals
  change no state or effect; credentials and proofs are absent from logs, error
  bodies, URLs and non-issuance response headers/bodies, appearing only at
  their designated issuance locations (guest.start Set-Cookie,
  identity.exchange success body access_token, and the synthetic out-of-band
  proof adapter).
- Not established: No real browser, CORS/preflight, TLS, HTTP parser, cookie
  persistence quirks, timing parity, real session storage, actual CSRF token
  cryptography, production idempotency replay, provider callbacks, database
  constraints or actual route behavior. Initiation-context and CSRF registries
  are synthetic server-side stand-ins. Max-Age/Expires are modeled as headers
  and server enforcement, not browser handling. Positive controls cover only
  this fixture's synthetic valid paths.
"""
from __future__ import annotations

import csv
import json
import unittest
import uuid
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import formatdate, parsedate_to_datetime
from pathlib import Path

MATRIX = Path(__file__).resolve().parents[2] / "docs/06-security/ACTIONS.csv"
with MATRIX.open(encoding="utf-8", newline="") as stream:
    RULES = {row["action"]: row for row in csv.DictReader(stream)}

T0 = 1_700_000_000
GUEST_LIFETIME = 300
MAX_GUEST_LIFETIME = 3600
CHALLENGE_LIFETIME = 600
SESSION_LIFETIME = 3600
TRUSTED_ORIGIN = "https://app.lumio.test"
GUEST_PATH = "/api/v1/identity/guests"
REGISTRATION_PATH = "/api/v1/identity/registrations"
EXCHANGE_PATH = "/api/v1/identity/exchanges"
ROUTES = {
    ("POST", GUEST_PATH): "guest.start",
    ("POST", REGISTRATION_PATH): "registration.start",
    ("POST", EXCHANGE_PATH): "identity.exchange",
}
CONTEXT_TOKEN = "synthetic-context-token-0001"
OTHER_CONTEXT_TOKEN = "synthetic-context-token-0002"
CONTEXT = "ctx-transport-1"
OTHER_CONTEXT = "ctx-transport-2"
IDEMPOTENCY_KEY = str(uuid.UUID(int=900))
ALICE = "Alice@Example.test"
ALICE_SUBJECT = "alice@example.test"
BOB = "bob@example.test"
CODES = {
    400: "invalid_request",
    403: "forbidden",
    404: "not_found",
    422: "invalid_input",
    503: "temporarily_unavailable",
}
MESSAGES = {
    400: "invalid request",
    403: "forbidden",
    404: "not found",
    422: "invalid input",
    503: "temporarily unavailable",
}
_UNSET = object()


def required_guards(action):
    row = RULES[action]
    if row["realm"] != "entry" or row["roles"] != "visitor":
        raise ValueError(f"unexpected entry row: {action}")
    return ("request_bound", "abuse_limits") + tuple(row["checks"].split())


GUARDS = {
    action: required_guards(action)
    for action in ("guest.start", "registration.start", "identity.exchange")
}


def pass_facts(action):
    return dict.fromkeys(GUARDS[action], True)


def rfc3339(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat().replace(
        "+00:00", "Z"
    )


def normalize_email(value):
    if not isinstance(value, str):
        raise ValueError
    value = value.strip()
    if not 3 <= len(value) <= 254 or value.count("@") != 1:
        raise ValueError
    local, domain = value.split("@")
    if not local or not domain or any(c.isspace() for c in value):
        raise ValueError
    return value.casefold()


def valid_uuid(value):
    if not isinstance(value, str):
        return False
    try:
        uuid.UUID(value)
    except ValueError:
        return False
    return True


class Clock:
    """Explicit deterministic clock measured in synthetic seconds."""

    def __init__(self, now=T0):
        self.now = now

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


@dataclass(frozen=True)
class Request:
    method: str
    path: str
    origin: str | None = None
    cookies: tuple[tuple[str, str], ...] = ()
    headers: tuple[tuple[str, str], ...] = ()
    body: str | None = None
    query: str = ""


@dataclass(frozen=True)
class Response:
    status: int
    body: dict[str, object]
    headers: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class Principal:
    kind: str
    reference: str
    account_id: str | None = None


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
class AccountSession:
    id: str
    account_id: str
    expires_at: int
    generation: int = 1
    revoked_at: int | None = None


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


@dataclass(frozen=True)
class LogEntry:
    operation: str
    status: int
    code: str
    correlation_id: str


class InvalidProof(Exception):
    pass


class EmailProofs:
    """Challenge-bound synthetic email proof adapter, delivered out of band."""

    provider = "email"

    def __init__(self):
        self._bound = {}
        self._delivered = {}
        self._sequence = 0

    def issue(self, challenge_id, subject):
        self._sequence += 1
        proof = f"synthetic-proof-{self._sequence:04d}"
        self._bound[proof] = (challenge_id, normalize_email(subject))
        self._delivered[challenge_id] = proof
        return proof

    def proof_for(self, challenge_id):
        return self._delivered[challenge_id]

    def verify(self, challenge_id, proof):
        try:
            bound_challenge, subject = self._bound[proof]
        except (KeyError, TypeError):
            raise InvalidProof from None
        if bound_challenge != challenge_id:
            raise InvalidProof
        return subject


def header_values(request, name):
    target = name.casefold()
    return [
        value for key, value in request.headers if key.casefold() == target
    ]


def header(request, name):
    values = header_values(request, name)
    return values[0] if values else None


def cookie_values(request, name):
    return [value for key, value in request.cookies if key == name]


def cookie_value(request, name):
    values = cookie_values(request, name)
    return values[0] if len(values) == 1 else None


def header_value(response, name):
    target = name.casefold()
    for key, value in response.headers:
        if key.casefold() == target:
            return value
    return None


def make_request(
    path,
    *,
    method="POST",
    origin=TRUSTED_ORIGIN,
    context=CONTEXT_TOKEN,
    csrf=None,
    cookies=(),
    body="{}",
    query="",
    extra_headers=(),
    idempotency_key=IDEMPOTENCY_KEY,
    content_type="application/json",
):
    headers = []
    if idempotency_key is not None:
        headers.append(("Idempotency-Key", idempotency_key))
    if content_type is not None:
        headers.append(("Content-Type", content_type))
    if context is not None:
        headers.append(("X-Lumio-Context", context))
    if csrf is not None:
        headers.append(("X-CSRF-Token", csrf))
    headers.extend(extra_headers)
    return Request(
        method=method,
        path=path,
        origin=origin,
        cookies=tuple(cookies),
        headers=tuple(headers),
        body=body,
        query=query,
    )


def parse_set_cookie(value):
    parts = [part.strip() for part in value.split(";") if part.strip()]
    name, separator, cookie = parts[0].partition("=")
    if not separator:
        raise AssertionError("malformed Set-Cookie")
    attrs = {}
    for part in parts[1:]:
        if "=" in part:
            key, attr_value = part.split("=", 1)
            attrs[key.lower()] = attr_value
        else:
            attrs[part.lower()] = True
    return name, cookie, attrs


class TransportService:
    """Deterministic browser entry boundary with synthetic in-memory state."""

    def __init__(
        self,
        clock,
        *,
        adapter=None,
        lifetime=GUEST_LIFETIME,
        trusted_origin=TRUSTED_ORIGIN,
    ):
        if (
            isinstance(lifetime, bool)
            or not isinstance(lifetime, int)
            or not 0 < lifetime <= MAX_GUEST_LIFETIME
        ):
            raise ValueError("guest lifetime must be a bounded positive integer")
        self.clock = clock
        self.adapter = adapter or EmailProofs()
        self.lifetime = lifetime
        self.trusted_origin = trusted_origin
        self.available = True
        self.contexts_available = True
        self.csrf_available = True
        self.contexts = {}
        self.csrf_tokens = {}
        self.guests = {}
        self.guest_credentials = {}
        self.challenges = {}
        self.accounts = {}
        self.identities = {}
        self.channels = {}
        self.memberships = {}
        self.sessions = {}
        self.access_tokens = {}
        self.effects = Counter()
        self.logs = []
        self._sequence = 0
        self._correlation_sequence = 0
        self._cookie_sequence = 0
        self._token_sequence = 0
        self._csrf_sequence = 0

    # Synthetic setup helpers, not HTTP paths.
    def recognize_context(self, token, context_ref):
        if not token or not context_ref:
            raise ValueError("context token and reference are required")
        if token in self.contexts:
            raise ValueError("duplicate synthetic context token")
        self.contexts[token] = context_ref

    def issue_csrf(self, context_ref):
        if context_ref not in self.contexts.values():
            raise ValueError("unknown context reference")
        self._csrf_sequence += 1
        token = f"synthetic-csrf-{self._csrf_sequence:04d}"
        self.csrf_tokens[token] = context_ref
        return token

    def seed_challenge_for_test(
        self, *, purpose, context_ref, subject=ALICE, method="email"
    ):
        """Seed a non-public challenge to test registration-only exchange."""
        normalized = normalize_email(subject)
        challenge_id = self._next_id()
        self.challenges[challenge_id] = Challenge(
            challenge_id,
            purpose,
            context_ref,
            method,
            normalized,
            self.clock() + CHALLENGE_LIFETIME,
        )
        return challenge_id, self.adapter.issue(challenge_id, normalized)

    def snapshot(self):
        """All request-mutable business state and counters; logs are separate."""
        return (
            self._sequence,
            self._cookie_sequence,
            self._token_sequence,
            len(self.guest_credentials),
            len(self.access_tokens),
            tuple(sorted(
                (r, g.context_ref, g.expires_at, g.revoked)
                for r, g in self.guests.items()
            )),
            tuple(sorted(
                (
                    c.id,
                    c.purpose,
                    c.context_ref,
                    c.method,
                    c.subject,
                    c.expires_at,
                    c.consumed_at,
                )
                for c in self.challenges.values()
            )),
            tuple(sorted(
                (a.id, a.status, a.session_generation)
                for a in self.accounts.values()
            )),
            tuple(sorted(self.identities.items())),
            tuple(sorted(
                (c.id, c.account_id, c.state)
                for c in self.channels.values()
            )),
            tuple(sorted(
                (m.channel_id, m.account_id, m.role)
                for m in self.memberships.values()
            )),
            tuple(sorted(
                (
                    s.id,
                    s.account_id,
                    s.expires_at,
                    s.generation,
                    s.revoked_at,
                )
                for s in self.sessions.values()
            )),
            tuple(sorted(self.effects.items())),
        )

    def _next_id(self):
        self._sequence += 1
        return str(uuid.UUID(int=self._sequence))

    def _next_correlation(self):
        self._correlation_sequence += 1
        return str(uuid.UUID(int=(1 << 127) + self._correlation_sequence))

    def _problem(self, status, correlation_id):
        if status not in CODES:
            raise ValueError(f"undeclared synthetic status: {status}")
        return Response(
            status,
            {
                "code": CODES[status],
                "message": MESSAGES[status],
                "correlation_id": correlation_id,
            },
            (("Cache-Control", "no-store"), ("Content-Type", "application/problem+json")),
        )

    @staticmethod
    def _ok(status, body, extra_headers=()):
        return Response(
            status,
            body,
            (("Cache-Control", "no-store"), ("Content-Type", "application/json"), *extra_headers),
        )

    @staticmethod
    def _parse_object(body):
        if not isinstance(body, str):
            return None
        try:
            parsed = json.loads(body)
        except (TypeError, ValueError):
            return None
        return parsed if isinstance(parsed, dict) else None

    def dispatch(self, request, facts=None):
        correlation_id = self._next_correlation()
        action = ROUTES.get((request.method, request.path))
        if action is None:
            response = self._problem(404, correlation_id)
            operation = "unmatched"
        else:
            operation = action
            response = self._handle(action, request, facts, correlation_id)
        code = str(response.body.get("code", "ok"))
        self.logs.append(LogEntry(operation, response.status, code, correlation_id))
        return response

    def _handle(self, action, request, facts, correlation_id):
        if not self.available:
            return self._problem(503, correlation_id)
        if any(
            len(header_values(request, name)) > 1
            for name in ("X-Lumio-Context", "X-CSRF-Token", "Authorization")
        ):
            return self._problem(403, correlation_id)
        guest_cookies = cookie_values(request, "lumio_guest")
        if len(guest_cookies) > 1:
            return self._problem(403, correlation_id)
        if request.origin != self.trusted_origin:
            return self._problem(403, correlation_id)
        if not self.contexts_available:
            return self._problem(503, correlation_id)
        context_token = header(request, "X-Lumio-Context")
        context_ref = self.contexts.get(context_token) if context_token else None
        if context_ref is None:
            return self._problem(403, correlation_id)
        if request.cookies:
            if not self.csrf_available:
                return self._problem(503, correlation_id)
            csrf_token = header(request, "X-CSRF-Token")
            if not csrf_token or self.csrf_tokens.get(csrf_token) != context_ref:
                return self._problem(403, correlation_id)
        if guest_cookies:
            guest = self._live_guest(guest_cookies[0])
            if guest is None or guest.context_ref != context_ref:
                return self._problem(403, correlation_id)
        observed = facts if isinstance(facts, dict) else {}
        for guard in GUARDS[action]:
            value = observed.get(guard)
            if value is False:
                return self._problem(403, correlation_id)
            if value is not True:
                return self._problem(503, correlation_id)
        if not valid_uuid(header(request, "Idempotency-Key")):
            return self._problem(400, correlation_id)
        content_type = header(request, "Content-Type")
        if (
            content_type is None
            or content_type.split(";", 1)[0].strip().lower() != "application/json"
        ):
            return self._problem(400, correlation_id)
        data = self._parse_object(request.body)
        if data is None:
            return self._problem(400, correlation_id)
        if action == "guest.start":
            return self._guest_start(data, context_ref, correlation_id)
        if action == "registration.start":
            return self._registration_start(data, context_ref, correlation_id)
        return self._identity_exchange(data, context_ref, correlation_id)

    def _guest_start(self, data, context_ref, correlation_id):
        if data != {}:
            return self._problem(400, correlation_id)
        now = self.clock()
        self._cookie_sequence += 1
        reference = f"guest-{self._cookie_sequence}"
        value = f"synthetic-guest-cookie-{self._cookie_sequence:04d}"
        expires_at = now + self.lifetime
        self.guests[reference] = GuestRecord(reference, context_ref, expires_at)
        self.guest_credentials[value] = reference
        self.effects["guest.start"] += 1
        cookie = (
            f"lumio_guest={value}; Max-Age={self.lifetime}; "
            f"Expires={formatdate(expires_at, usegmt=True)}; Path=/; "
            "Secure; HttpOnly; SameSite=Lax"
        )
        return self._ok(
            201, {"expires_at": rfc3339(expires_at)}, (("Set-Cookie", cookie),)
        )

    def _registration_start(self, data, context_ref, correlation_id):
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
        if method != self.adapter.provider:
            return self._problem(403, correlation_id)
        now = self.clock()
        challenge_id = self._next_id()
        expires_at = now + CHALLENGE_LIFETIME
        self.challenges[challenge_id] = Challenge(
            challenge_id, "registration", context_ref, method, subject, expires_at
        )
        self.adapter.issue(challenge_id, subject)
        self.effects["registration.start"] += 1
        return self._ok(
            202,
            {"challenge_id": challenge_id, "expires_at": rfc3339(expires_at)},
        )

    def _identity_exchange(self, data, context_ref, correlation_id):
        if set(data) != {"challenge_id", "proof"}:
            return self._problem(400, correlation_id)
        challenge_id, proof = data["challenge_id"], data["proof"]
        if not isinstance(challenge_id, str) or not isinstance(proof, str):
            return self._problem(400, correlation_id)
        if not valid_uuid(challenge_id):
            return self._problem(422, correlation_id)
        if not 1 <= len(proof) <= 2048:
            return self._problem(422, correlation_id)
        now = self.clock()
        challenge = self.challenges.get(challenge_id)
        if (
            challenge is None
            or challenge.purpose != "registration"
            or challenge.context_ref != context_ref
            or challenge.method != self.adapter.provider
            or challenge.consumed_at is not None
            or now >= challenge.expires_at
        ):
            return self._problem(403, correlation_id)
        try:
            subject = self.adapter.verify(challenge_id, proof)
        except InvalidProof:
            return self._problem(403, correlation_id)
        if subject != challenge.subject or subject in self.identities:
            return self._problem(403, correlation_id)
        challenge.consumed_at = now
        account_id = self._next_id()
        self.accounts[account_id] = Account(account_id)
        self.identities[subject] = account_id
        channel_id = self._next_id()
        self.channels[channel_id] = Channel(channel_id, account_id)
        self.memberships[(channel_id, account_id)] = Membership(
            channel_id, account_id
        )
        session_id = self._next_id()
        expires_at = now + SESSION_LIFETIME
        self.sessions[session_id] = AccountSession(
            session_id, account_id, expires_at
        )
        self._token_sequence += 1
        access_token = f"synthetic-access-token-{self._token_sequence:04d}"
        self.access_tokens[access_token] = session_id
        self.effects["identity.exchange"] += 1
        return self._ok(
            201,
            {
                "account_id": account_id,
                "session_id": session_id,
                "access_token": access_token,
                "expires_at": rfc3339(expires_at),
            },
        )

    # Synthetic principal resolution and coarse probes, not full authorization.
    def _live_guest(self, value):
        reference = self.guest_credentials.get(value) if value else None
        guest = self.guests.get(reference) if reference else None
        if (
            guest is None
            or guest.revoked
            or self.clock() >= guest.expires_at
        ):
            return None
        return guest

    def resolve_guest(self, request):
        if not self.available:
            return None
        value = cookie_value(request, "lumio_guest")
        guest = self._live_guest(value) if value else None
        return Principal("guest", guest.reference) if guest else None

    def resolve_bearer(self, request):
        if not self.available:
            return None
        authorizations = header_values(request, "Authorization")
        if len(authorizations) != 1:
            return None
        authorization = authorizations[0]
        if not authorization.startswith("Bearer "):
            return None
        token = authorization[len("Bearer "):]
        if not token or any(c.isspace() for c in token):
            return None
        session_id = self.access_tokens.get(token)
        session = self.sessions.get(session_id) if session_id else None
        if (
            session is None
            or session.revoked_at is not None
            or self.clock() >= session.expires_at
        ):
            return None
        account = self.accounts.get(session.account_id)
        if (
            account is None
            or account.status != "active"
            or session.generation != account.session_generation
        ):
            return None
        return Principal("account", account.id, account.id)

    @staticmethod
    def account_authority(principal, action):
        row = RULES.get(action)
        if (
            principal is None
            or principal.kind != "account"
            or principal.account_id is None
            or row is None
            or row["realm"] not in {"personal", "channel", "staff"}
        ):
            return False
        return "account" in row["roles"].split("|")

    @staticmethod
    def paid_access(principal, *, coverage_fact=False):
        return bool(
            principal is not None
            and principal.kind == "account"
            and principal.account_id is not None
            and coverage_fact is True
        )


class Fixture(unittest.TestCase):
    def make_service(self):
        clock = Clock(T0)
        service = TransportService(clock)
        service.recognize_context(CONTEXT_TOKEN, CONTEXT)
        service.recognize_context(OTHER_CONTEXT_TOKEN, OTHER_CONTEXT)
        return service, clock

    def setUp(self):
        self.service, self.clock = self.make_service()

    def post_guest(self, *, facts=_UNSET, **kwargs):
        if facts is _UNSET:
            facts = pass_facts("guest.start")
        return self.service.dispatch(make_request(GUEST_PATH, **kwargs), facts)

    def post_registration(self, *, body=_UNSET, facts=_UNSET, **kwargs):
        if body is _UNSET:
            body = json.dumps({"method": "email", "email": ALICE})
        if facts is _UNSET:
            facts = pass_facts("registration.start")
        return self.service.dispatch(
            make_request(REGISTRATION_PATH, body=body, **kwargs), facts
        )

    def post_exchange(
        self, challenge_id=None, proof=None, *, body=_UNSET, facts=_UNSET, **kwargs
    ):
        if body is _UNSET:
            body = json.dumps({"challenge_id": challenge_id, "proof": proof})
        if facts is _UNSET:
            facts = pass_facts("identity.exchange")
        return self.service.dispatch(
            make_request(EXCHANGE_PATH, body=body, **kwargs), facts
        )

    def assert_problem(self, response, status):
        self.assertEqual(response.status, status)
        self.assertEqual(
            response.headers,
            (
                ("Cache-Control", "no-store"),
                ("Content-Type", "application/problem+json"),
            ),
        )
        self.assertEqual(set(response.body), {"code", "message", "correlation_id"})
        self.assertEqual(response.body["code"], CODES[status])
        self.assertEqual(response.body["message"], MESSAGES[status])
        uuid.UUID(str(response.body["correlation_id"]))

    def assert_no_change(self, call, status, service=None):
        current = service or self.service
        before = current.snapshot()
        response = call()
        self.assert_problem(response, status)
        self.assertEqual(current.snapshot(), before)
        return response

    def guest_cookie(self, response):
        cookie_header = header_value(response, "Set-Cookie")
        self.assertIsNotNone(cookie_header)
        name, value, _ = parse_set_cookie(str(cookie_header))
        return ((name, value),)


class TransportContractTests(Fixture):
    def test_guest_start_contract_cookie_and_exclusive_expiry(self):
        for invalid in (
            0,
            -1,
            MAX_GUEST_LIFETIME + 1,
            True,
            False,
            "300",
            1.5,
            None,
        ):
            with self.subTest(lifetime=invalid):
                with self.assertRaises(ValueError):
                    TransportService(self.clock, lifetime=invalid)
        response = self.post_guest()
        self.assertEqual(response.status, 201)
        self.assertEqual(
            tuple(k for k, _ in response.headers),
            ("Cache-Control", "Content-Type", "Set-Cookie"),
        )
        self.assertEqual(
            dict(response.headers),
            {
                "Cache-Control": "no-store",
                "Content-Type": "application/json",
                "Set-Cookie": header_value(response, "Set-Cookie"),
            },
        )
        self.assertEqual(
            response.body, {"expires_at": rfc3339(T0 + GUEST_LIFETIME)}
        )
        self.assertEqual(self.service.effects["guest.start"], 1)
        cookie_header = str(header_value(response, "Set-Cookie"))
        self.assertLessEqual(len(cookie_header), 4096)
        name, value, attrs = parse_set_cookie(cookie_header)
        self.assertEqual(name, "lumio_guest")
        self.assertRegex(value, r"^synthetic-guest-cookie-\d{4}$")
        self.assertEqual(
            attrs,
            {
                "max-age": str(GUEST_LIFETIME),
                "expires": formatdate(T0 + GUEST_LIFETIME, usegmt=True),
                "path": "/",
                "secure": True,
                "httponly": True,
                "samesite": "Lax",
            },
        )
        self.assertNotIn("domain", attrs)
        expires = parsedate_to_datetime(str(attrs["expires"]))
        self.assertEqual(expires.tzinfo, timezone.utc)
        self.assertEqual(int(expires.timestamp()), T0 + GUEST_LIFETIME)
        self.assertEqual(
            self.service.guests["guest-1"].expires_at, T0 + GUEST_LIFETIME
        )
        self.assertNotIn(value, json.dumps(response.body))
        self.assertNotIn(value, repr(self.service.logs))
        cookie = ((name, value),)
        self.assertEqual(
            self.service.resolve_guest(make_request(GUEST_PATH, cookies=cookie)),
            Principal("guest", "guest-1"),
        )
        self.clock.advance(GUEST_LIFETIME - 1)
        self.assertIsNotNone(
            self.service.resolve_guest(make_request(GUEST_PATH, cookies=cookie))
        )
        self.clock.advance(1)
        self.assertIsNone(
            self.service.resolve_guest(make_request(GUEST_PATH, cookies=cookie))
        )

    def test_registration_start_contract_and_out_of_band_proof(self):
        response = self.post_registration()
        self.assertEqual(response.status, 202)
        self.assertEqual(
            response.headers,
            (
                ("Cache-Control", "no-store"),
                ("Content-Type", "application/json"),
            ),
        )
        self.assertEqual(set(response.body), {"challenge_id", "expires_at"})
        uuid.UUID(str(response.body["challenge_id"]))
        self.assertEqual(
            response.body["expires_at"], rfc3339(T0 + CHALLENGE_LIFETIME)
        )
        challenge = self.service.challenges[str(response.body["challenge_id"])]
        self.assertEqual(
            (
                challenge.purpose,
                challenge.context_ref,
                challenge.method,
                challenge.subject,
                challenge.expires_at,
                challenge.consumed_at,
            ),
            (
                "registration",
                CONTEXT,
                "email",
                ALICE_SUBJECT,
                T0 + CHALLENGE_LIFETIME,
                None,
            ),
        )
        proof = self.service.adapter.proof_for(challenge.id)
        self.assertNotIn(proof, json.dumps(response.body))
        self.assertNotIn(proof, repr(self.service.logs))
        self.assertEqual(self.service.effects["registration.start"], 1)

    def test_exchange_contract_and_guest_bearer_separation(self):
        started = self.post_registration()
        challenge_id = str(started.body["challenge_id"])
        proof = self.service.adapter.proof_for(challenge_id)
        exchanged = self.post_exchange(challenge_id, proof)
        self.assertEqual(exchanged.status, 201)
        self.assertEqual(
            exchanged.headers,
            (
                ("Cache-Control", "no-store"),
                ("Content-Type", "application/json"),
            ),
        )
        self.assertEqual(
            set(exchanged.body),
            {"account_id", "session_id", "access_token", "expires_at"},
        )
        uuid.UUID(str(exchanged.body["account_id"]))
        uuid.UUID(str(exchanged.body["session_id"]))
        access_token = str(exchanged.body["access_token"])
        self.assertTrue(1 <= len(access_token) <= 4096)
        self.assertEqual(
            exchanged.body["expires_at"], rfc3339(T0 + SESSION_LIFETIME)
        )
        self.assertEqual(self.service.challenges[challenge_id].consumed_at, T0)
        self.assertEqual(self.service.effects["identity.exchange"], 1)
        self.assertEqual(
            (
                len(self.service.accounts),
                len(self.service.identities),
                len(self.service.channels),
                len(self.service.memberships),
                len(self.service.sessions),
            ),
            (1, 1, 1, 1, 1),
        )
        account_id = str(exchanged.body["account_id"])
        self.assertEqual(self.service.identities[ALICE_SUBJECT], account_id)
        channel = next(iter(self.service.channels.values()))
        self.assertEqual(channel.account_id, account_id)
        self.assertEqual(
            self.service.memberships[(channel.id, account_id)].role, "owner"
        )
        self.assertEqual(
            self.service.sessions[str(exchanged.body["session_id"])].account_id,
            account_id,
        )
        self.assertNotIn(access_token, repr(exchanged.headers))
        self.assertNotIn(access_token, repr(self.service.logs))
        for header_name, _ in exchanged.headers:
            self.assertNotIn(
                header_name.casefold(), {"location", "content-location"}
            )
        bearer_request = make_request(
            EXCHANGE_PATH,
            extra_headers=(("Authorization", f"Bearer {access_token}"),),
        )
        account = self.service.resolve_bearer(bearer_request)
        self.assertEqual(account, Principal("account", account_id, account_id))
        self.assertTrue(self.service.account_authority(account, "library.read"))
        self.assertFalse(self.service.paid_access(account, coverage_fact=False))
        self.assertTrue(self.service.paid_access(account, coverage_fact=True))
        self.assertIsNone(self.service.resolve_guest(bearer_request))

        guest_cookie = self.guest_cookie(self.post_guest())
        cookie_secret = guest_cookie[0][1]
        self.assertNotEqual(cookie_secret, access_token)
        guest = self.service.resolve_guest(
            make_request(GUEST_PATH, cookies=guest_cookie)
        )
        self.assertEqual(guest, Principal("guest", "guest-1"))
        self.assertIsNone(guest.account_id)
        self.assertIsNone(
            self.service.resolve_bearer(
                make_request(
                    GUEST_PATH,
                    extra_headers=(("Authorization", f"Bearer {cookie_secret}"),),
                )
            )
        )
        self.assertIsNone(
            self.service.resolve_guest(
                make_request(GUEST_PATH, cookies=(("lumio_guest", access_token),))
            )
        )
        self.assertIsNone(
            self.service.resolve_bearer(
                make_request(GUEST_PATH, cookies=guest_cookie)
            )
        )
        self.assertIsNone(
            self.service.resolve_guest(
                make_request(
                    GUEST_PATH,
                    extra_headers=(("Authorization", f"Bearer {access_token}"),),
                )
            )
        )
        self.assertFalse(
            self.service.account_authority(guest, "library.read")
        )
        self.assertFalse(
            self.service.account_authority(guest, "checkout.confirm")
        )
        self.assertFalse(self.service.paid_access(guest, coverage_fact=True))

    def test_origin_rejects_missing_null_cross_site_scheme_and_subdomain(self):
        started = self.post_registration()
        challenge_id = str(started.body["challenge_id"])
        proof = self.service.adapter.proof_for(challenge_id)
        bad_origins = (
            None,
            "",
            "null",
            "https://evil.test",
            "http://app.lumio.test",
            "https://sub.app.lumio.test",
            "https://app.lumio.test.evil.test",
            "https://app.lumio.test:444",
        )
        for origin in bad_origins:
            with self.subTest(origin=origin, operation="guest.start"):
                self.assert_no_change(
                    lambda origin=origin: self.post_guest(origin=origin), 403
                )
            with self.subTest(origin=origin, operation="registration.start"):
                self.assert_no_change(
                    lambda origin=origin: self.post_registration(origin=origin), 403
                )
            with self.subTest(origin=origin, operation="identity.exchange"):
                self.assert_no_change(
                    lambda origin=origin: self.post_exchange(
                        challenge_id, proof, origin=origin
                    ),
                    403,
                )
        self.assertIsNone(self.service.challenges[challenge_id].consumed_at)

    def test_csrf_required_for_cookie_dependent_mutations_bound_to_context(self):
        csrf_a = self.service.issue_csrf(CONTEXT)
        csrf_b = self.service.issue_csrf(OTHER_CONTEXT)
        guest_cookie = self.guest_cookie(self.post_guest())
        with_cookie = self.post_registration(cookies=guest_cookie, csrf=csrf_a)
        self.assertEqual(with_cookie.status, 202)
        self.assertIsNone(header_value(with_cookie, "Set-Cookie"))
        challenge_id = str(with_cookie.body["challenge_id"])
        proof = self.service.adapter.proof_for(challenge_id)
        for csrf in (None, "SENTINEL-CSRF-UNKNOWN", csrf_b):
            with self.subTest(operation="registration.start", csrf=csrf):
                self.assert_no_change(
                    lambda csrf=csrf: self.post_registration(
                        cookies=guest_cookie, csrf=csrf
                    ),
                    403,
                )
        with self.subTest(
            operation="registration.start", case="cross-context-cookie"
        ):
            self.assert_no_change(
                lambda: self.post_registration(
                    cookies=guest_cookie,
                    context=OTHER_CONTEXT_TOKEN,
                    csrf=csrf_b,
                ),
                403,
            )
        for csrf, context in (
            (None, CONTEXT_TOKEN),
            ("SENTINEL-CSRF-UNKNOWN", CONTEXT_TOKEN),
            (csrf_b, CONTEXT_TOKEN),
            (csrf_a, OTHER_CONTEXT_TOKEN),
            (csrf_b, OTHER_CONTEXT_TOKEN),
        ):
            with self.subTest(operation="identity.exchange", csrf=csrf, context=context):
                self.assert_no_change(
                    lambda csrf=csrf, context=context: self.post_exchange(
                        challenge_id,
                        proof,
                        cookies=guest_cookie,
                        csrf=csrf,
                        context=context,
                    ),
                    403,
                )
                self.assertIsNone(self.service.challenges[challenge_id].consumed_at)
                self.assertFalse(self.service.accounts)
                self.assertFalse(self.service.sessions)
        self.service.csrf_available = False
        self.assert_no_change(
            lambda: self.post_registration(cookies=guest_cookie, csrf=csrf_a), 503
        )
        self.service.csrf_available = True
        no_cookie = self.post_registration(
            body=json.dumps({"method": "email", "email": BOB})
        )
        self.assertEqual(no_cookie.status, 202)
        exchanged = self.post_exchange(
            challenge_id, proof, cookies=guest_cookie, csrf=csrf_a
        )
        self.assertEqual(exchanged.status, 201)

    def test_guest_cookie_context_and_fail_closed_states(self):
        csrf_a = self.service.issue_csrf(CONTEXT)
        csrf_b = self.service.issue_csrf(OTHER_CONTEXT)
        guest_cookie = self.guest_cookie(self.post_guest())
        self.assert_no_change(
            lambda: self.post_registration(
                cookies=guest_cookie,
                context=OTHER_CONTEXT_TOKEN,
                csrf=csrf_b,
            ),
            403,
        )
        self.assert_no_change(
            lambda: self.post_registration(
                cookies=(("lumio_guest", "SENTINEL-UNKNOWN-GUEST"),),
                csrf=csrf_a,
            ),
            403,
        )
        self.service.guests["guest-1"].revoked = True
        self.assert_no_change(
            lambda: self.post_registration(
                cookies=guest_cookie, csrf=csrf_a
            ),
            403,
        )
        self.service.guests["guest-1"].revoked = False
        self.clock.advance(GUEST_LIFETIME)
        self.assert_no_change(
            lambda: self.post_registration(
                cookies=guest_cookie, csrf=csrf_a
            ),
            403,
        )
        self.assertEqual(self.service.effects["guest.start"], 1)
        self.assertEqual(self.service.effects["registration.start"], 0)

    def test_duplicate_security_credentials_are_rejected(self):
        csrf_a = self.service.issue_csrf(CONTEXT)
        csrf_b = self.service.issue_csrf(OTHER_CONTEXT)
        guest_cookie = self.guest_cookie(self.post_guest())
        started = self.post_registration()
        challenge_id = str(started.body["challenge_id"])
        proof = self.service.adapter.proof_for(challenge_id)
        duplicate_cases = (
            (
                "context-conflicting",
                {"extra_headers": (("X-Lumio-Context", OTHER_CONTEXT_TOKEN),)},
            ),
            (
                "context-same",
                {"extra_headers": (("X-Lumio-Context", CONTEXT_TOKEN),)},
            ),
            (
                "csrf-conflicting",
                {
                    "cookies": guest_cookie,
                    "csrf": csrf_a,
                    "extra_headers": (("X-CSRF-Token", csrf_b),),
                },
            ),
            (
                "csrf-same",
                {
                    "cookies": guest_cookie,
                    "csrf": csrf_a,
                    "extra_headers": (("X-CSRF-Token", csrf_a),),
                },
            ),
            (
                "authorization-conflicting",
                {
                    "extra_headers": (
                        ("Authorization", "Bearer synthetic-token-one"),
                        ("Authorization", "Bearer synthetic-token-two"),
                    )
                },
            ),
            (
                "authorization-same",
                {
                    "extra_headers": (
                        ("Authorization", "Bearer synthetic-token-one"),
                        ("Authorization", "Bearer synthetic-token-one"),
                    )
                },
            ),
            (
                "guest-cookie-conflicting",
                {
                    "cookies": (
                        guest_cookie[0],
                        ("lumio_guest", "SENTINEL-GUEST-OTHER"),
                    ),
                    "csrf": csrf_a,
                },
            ),
            (
                "guest-cookie-same",
                {"cookies": (guest_cookie[0], guest_cookie[0]), "csrf": csrf_a},
            ),
        )
        for case, kwargs in duplicate_cases:
            for operation in (
                "guest.start",
                "registration.start",
                "identity.exchange",
            ):
                with self.subTest(case=case, operation=operation):
                    if operation == "guest.start":
                        call = lambda kwargs=kwargs: self.post_guest(**kwargs)
                    elif operation == "registration.start":
                        call = lambda kwargs=kwargs: self.post_registration(
                            **kwargs
                        )
                    else:
                        call = lambda kwargs=kwargs: self.post_exchange(
                            challenge_id, proof, **kwargs
                        )
                    self.assert_no_change(call, 403)
        self.assertIsNone(self.service.challenges[challenge_id].consumed_at)
        positive = self.post_exchange(
            challenge_id, proof, cookies=guest_cookie, csrf=csrf_a
        )
        self.assertEqual(positive.status, 201)
        access_token = str(positive.body["access_token"])
        duplicate_bearer = make_request(
            EXCHANGE_PATH,
            extra_headers=(
                ("Authorization", f"Bearer {access_token}"),
                ("Authorization", f"Bearer {access_token}"),
            ),
        )
        self.assertIsNone(self.service.resolve_bearer(duplicate_bearer))

    def test_context_binding_and_registration_only_refusals(self):
        started = self.post_registration(
            body=json.dumps({"method": "email", "email": ALICE})
        )
        other = self.post_registration(
            body=json.dumps({"method": "email", "email": BOB}),
            context=OTHER_CONTEXT_TOKEN,
        )
        challenge_a = str(started.body["challenge_id"])
        proof_a = self.service.adapter.proof_for(challenge_a)
        challenge_b = str(other.body["challenge_id"])
        proof_b = self.service.adapter.proof_for(challenge_b)
        for context in (None, "SENTINEL-CONTEXT-UNKNOWN"):
            with self.subTest(context=context, operation="guest.start"):
                self.assert_no_change(
                    lambda context=context: self.post_guest(context=context), 403
                )
            with self.subTest(context=context, operation="registration.start"):
                self.assert_no_change(
                    lambda context=context: self.post_registration(context=context),
                    403,
                )
            with self.subTest(context=context, operation="identity.exchange"):
                self.assert_no_change(
                    lambda context=context: self.post_exchange(
                        challenge_a, proof_a, context=context
                    ),
                    403,
                )
        self.service.contexts_available = False
        calls = (
            ("guest.start", self.post_guest),
            ("registration.start", self.post_registration),
            ("identity.exchange", lambda: self.post_exchange(challenge_a, proof_a)),
        )
        for operation, call in calls:
            with self.subTest(operation=operation, outage="context"):
                self.assert_no_change(call, 503)
        self.service.contexts_available = True
        self.service.available = False
        for operation, call in calls:
            with self.subTest(operation=operation, outage="service"):
                self.assert_no_change(call, 503)
        self.service.available = True
        self.assert_no_change(
            lambda: self.post_exchange(
                challenge_a, proof_a, context=OTHER_CONTEXT_TOKEN
            ),
            403,
        )
        self.assert_no_change(
            lambda: self.post_exchange(challenge_a, proof_b), 403
        )
        self.assert_no_change(
            lambda: self.post_exchange(
                challenge_b, proof_a, context=OTHER_CONTEXT_TOKEN
            ),
            403,
        )
        self.assertIsNone(self.service.challenges[challenge_a].consumed_at)
        self.assertIsNone(self.service.challenges[challenge_b].consumed_at)
        signin_id, signin_proof = self.service.seed_challenge_for_test(
            purpose="signin", context_ref=CONTEXT
        )
        self.assert_no_change(
            lambda: self.post_exchange(signin_id, signin_proof), 403
        )
        self.assertIsNone(self.service.challenges[signin_id].consumed_at)
        self.assert_no_change(
            lambda: self.post_exchange(
                str(uuid.UUID(int=999)), "synthetic-proof-not-issued"
            ),
            403,
        )
        positive = self.post_exchange(challenge_a, proof_a)
        self.assertEqual(positive.status, 201)
        self.assertEqual(self.service.effects["identity.exchange"], 1)
        self.assertEqual(self.service.challenges[challenge_a].consumed_at, T0)
        self.assertIsNone(self.service.challenges[challenge_b].consumed_at)

    def test_exchange_expiry_is_exclusive_and_replay_has_no_effect(self):
        service, clock = self.make_service()
        started = service.dispatch(
            make_request(
                REGISTRATION_PATH,
                body=json.dumps({"method": "email", "email": ALICE}),
            ),
            pass_facts("registration.start"),
        )
        challenge_id = str(started.body["challenge_id"])
        proof = service.adapter.proof_for(challenge_id)
        clock.advance(CHALLENGE_LIFETIME - 1)
        body = json.dumps({"challenge_id": challenge_id, "proof": proof})
        accepted = service.dispatch(
            make_request(EXCHANGE_PATH, body=body),
            pass_facts("identity.exchange"),
        )
        self.assertEqual(accepted.status, 201)
        before = service.snapshot()
        replayed = service.dispatch(
            make_request(EXCHANGE_PATH, body=body),
            pass_facts("identity.exchange"),
        )
        self.assert_problem(replayed, 403)
        self.assertEqual(service.snapshot(), before)
        self.assertEqual(
            service.challenges[challenge_id].consumed_at,
            T0 + CHALLENGE_LIFETIME - 1,
        )
        self.assertEqual(service.effects["identity.exchange"], 1)

        expired_service, expired_clock = self.make_service()
        expired_started = expired_service.dispatch(
            make_request(
                REGISTRATION_PATH,
                body=json.dumps({"method": "email", "email": ALICE}),
            ),
            pass_facts("registration.start"),
        )
        expired_id = str(expired_started.body["challenge_id"])
        expired_proof = expired_service.adapter.proof_for(expired_id)
        expired_clock.advance(CHALLENGE_LIFETIME)
        before_expired = expired_service.snapshot()
        denied = expired_service.dispatch(
            make_request(
                EXCHANGE_PATH,
                body=json.dumps(
                    {"challenge_id": expired_id, "proof": expired_proof}
                ),
            ),
            pass_facts("identity.exchange"),
        )
        self.assert_problem(denied, 403)
        self.assertEqual(expired_service.snapshot(), before_expired)
        self.assertIsNone(expired_service.challenges[expired_id].consumed_at)
        self.assertFalse(expired_service.accounts)
        self.assertFalse(expired_service.sessions)

    def test_entry_guards_default_deny_without_state_change(self):
        exchange_id = str(uuid.UUID(int=77))
        callers = {
            "guest.start": lambda facts: self.post_guest(facts=facts),
            "registration.start": lambda facts: self.post_registration(facts=facts),
            "identity.exchange": lambda facts: self.post_exchange(
                exchange_id, "synthetic-proof-unused", facts=facts
            ),
        }
        for action, caller in callers.items():
            with self.subTest(action=action, case="all-missing"):
                self.assert_no_change(lambda: caller(None), 503)
            with self.subTest(action=action, case="empty"):
                self.assert_no_change(lambda: caller({}), 503)
            for guard in GUARDS[action]:
                missing = pass_facts(action)
                del missing[guard]
                for case, facts, status in (
                    ("missing", missing, 503),
                    ("none", {**pass_facts(action), guard: None}, 503),
                    ("non-bool", {**pass_facts(action), guard: "yes"}, 503),
                    ("false", {**pass_facts(action), guard: False}, 403),
                ):
                    with self.subTest(action=action, guard=guard, case=case):
                        self.assert_no_change(
                            lambda facts=facts: caller(facts), status
                        )

    def test_malformed_input_and_disabled_routes_change_nothing(self):
        dummy_id = str(uuid.UUID(int=501))
        cases = [
            ("guest-malformed-json", lambda: self.post_guest(body="{"), 400),
            (
                "guest-extra-property",
                lambda: self.post_guest(body=json.dumps({"extra": True})),
                400,
            ),
            (
                "guest-missing-idempotency",
                lambda: self.post_guest(idempotency_key=None),
                400,
            ),
            (
                "guest-invalid-idempotency",
                lambda: self.post_guest(idempotency_key="not-a-uuid"),
                400,
            ),
            (
                "guest-wrong-content-type",
                lambda: self.post_guest(content_type="text/plain"),
                400,
            ),
            (
                "registration-invalid-email",
                lambda: self.post_registration(
                    body=json.dumps({"method": "email", "email": "not-an-email"})
                ),
                422,
            ),
            (
                "registration-missing-email",
                lambda: self.post_registration(
                    body=json.dumps({"method": "email"})
                ),
                400,
            ),
            (
                "registration-extra-property",
                lambda: self.post_registration(
                    body=json.dumps(
                        {"method": "email", "email": ALICE, "admin": True}
                    )
                ),
                400,
            ),
            (
                "registration-unknown-method",
                lambda: self.post_registration(body=json.dumps({"method": "sms"})),
                422,
            ),
            (
                "registration-google-not-enabled",
                lambda: self.post_registration(
                    body=json.dumps({"method": "google"})
                ),
                403,
            ),
            (
                "registration-apple-not-enabled",
                lambda: self.post_registration(
                    body=json.dumps({"method": "apple"})
                ),
                403,
            ),
            (
                "exchange-non-object",
                lambda: self.post_exchange(body="[]"),
                400,
            ),
            (
                "exchange-missing-proof",
                lambda: self.post_exchange(
                    body=json.dumps({"challenge_id": dummy_id})
                ),
                400,
            ),
            (
                "exchange-extra-property",
                lambda: self.post_exchange(
                    body=json.dumps(
                        {"challenge_id": dummy_id, "proof": "x", "extra": True}
                    )
                ),
                400,
            ),
            (
                "exchange-bad-challenge-uuid",
                lambda: self.post_exchange(
                    body=json.dumps(
                        {"challenge_id": "not-a-uuid", "proof": "x"}
                    )
                ),
                422,
            ),
            (
                "exchange-empty-proof",
                lambda: self.post_exchange(
                    body=json.dumps({"challenge_id": dummy_id, "proof": ""})
                ),
                422,
            ),
            (
                "exchange-oversize-proof",
                lambda: self.post_exchange(
                    body=json.dumps(
                        {"challenge_id": dummy_id, "proof": "x" * 2049}
                    )
                ),
                422,
            ),
            (
                "unknown-method",
                lambda: self.service.dispatch(
                    make_request(GUEST_PATH, method="GET", body=None),
                    pass_facts("guest.start"),
                ),
                404,
            ),
            (
                "signin-route-disabled",
                lambda: self.service.dispatch(
                    make_request(
                        "/api/v1/identity/sign-ins",
                        body=json.dumps({"method": "email", "email": ALICE}),
                    ),
                    pass_facts("registration.start"),
                ),
                404,
            ),
            (
                "recovery-route-disabled",
                lambda: self.service.dispatch(
                    make_request(
                        "/api/v1/identity/recoveries",
                        body=json.dumps({"email": ALICE}),
                    ),
                    pass_facts("registration.start"),
                ),
                404,
            ),
        ]
        for label, call, status in cases:
            with self.subTest(case=label):
                self.assert_no_change(call, status)

    def test_secrets_are_redacted_from_logs_errors_and_urls(self):
        guest_cookie = self.guest_cookie(self.post_guest())
        cookie_secret = guest_cookie[0][1]
        started = self.post_registration()
        live_challenge = str(started.body["challenge_id"])
        live_proof = self.service.adapter.proof_for(live_challenge)
        exchanged = self.post_exchange(live_challenge, live_proof)
        access_token = str(exchanged.body["access_token"])
        self.assertIn(access_token, exchanged.body.values())
        for secret in (access_token, cookie_secret, live_proof):
            self.assertNotIn(secret, repr(exchanged.headers))
            self.assertNotIn(secret, repr(self.service.logs))
        pending = self.post_registration(
            body=json.dumps({"method": "email", "email": BOB})
        )
        pending_id = str(pending.body["challenge_id"])
        sentinels = {
            cookie_secret,
            live_proof,
            access_token,
            "SENTINEL-COOKIE-0001",
            "SENTINEL-TOKEN-0001",
            "SENTINEL-PROOF-0001",
            "SENTINEL-CSRF-0001",
            "SENTINEL-CONTEXT-0001",
            "SENTINEL-URL-0001",
            "SENTINEL-HEADER-0001",
            "SENTINEL-BODY-0001",
            "SENTINEL-ORIGIN-0001",
        }
        query = "?proof=SENTINEL-URL-0001"
        extra_headers = (
            ("X-Sentinel", "SENTINEL-HEADER-0001"),
            ("Authorization", f"Bearer {access_token}"),
        )

        def run(call, expected_status):
            before = self.service.snapshot()
            response = call()
            self.assert_problem(response, expected_status)
            self.assertEqual(self.service.snapshot(), before)
            rendered = (
                json.dumps(response.body),
                repr(response.headers),
                repr(response.body),
            )
            for sentinel in sentinels:
                for text in rendered:
                    self.assertNotIn(sentinel, text)
            for header_name, _ in response.headers:
                self.assertNotIn(
                    header_name.casefold(),
                    {"location", "content-location", "set-cookie"},
                )

        run(
            lambda: self.service.dispatch(
                make_request(
                    EXCHANGE_PATH,
                    body='{"challenge_id":"SENTINEL-BODY-0001",',
                    query=query,
                    extra_headers=extra_headers,
                ),
                pass_facts("identity.exchange"),
            ),
            400,
        )
        run(
            lambda: self.post_registration(
                body=json.dumps(
                    {"method": "email", "email": "SENTINEL-BODY-0001"}
                ),
                query=query,
                extra_headers=extra_headers,
            ),
            422,
        )
        run(
            lambda: self.post_exchange(
                pending_id,
                "SENTINEL-PROOF-0001",
                query=query,
                extra_headers=extra_headers,
            ),
            403,
        )
        self.assertIsNone(self.service.challenges[pending_id].consumed_at)
        run(
            lambda: self.post_exchange(
                pending_id,
                live_proof,
                origin="https://SENTINEL-ORIGIN-0001.test",
                cookies=(
                    ("lumio_guest", "SENTINEL-COOKIE-0001"),
                    ("lumio_guest_extra", "SENTINEL-TOKEN-0001"),
                ),
                query=query,
                extra_headers=extra_headers,
            ),
            403,
        )
        run(
            lambda: self.post_registration(
                cookies=(("lumio_guest", "SENTINEL-COOKIE-0001"),),
                csrf="SENTINEL-CSRF-0001",
                query=query,
                extra_headers=extra_headers,
            ),
            403,
        )
        run(
            lambda: self.post_guest(
                context="SENTINEL-CONTEXT-0001",
                query=query,
                extra_headers=extra_headers,
            ),
            403,
        )
        run(
            lambda: self.service.dispatch(
                make_request(
                    "/api/v1/SENTINEL-URL-0001",
                    query=query,
                    extra_headers=extra_headers,
                    body=json.dumps({"raw": "SENTINEL-BODY-0001"}),
                ),
                pass_facts("guest.start"),
            ),
            404,
        )
        run(
            lambda: self.post_guest(
                body=json.dumps({"token": "SENTINEL-BODY-0001"}),
                query=query,
                extra_headers=extra_headers,
            ),
            400,
        )
        run(
            lambda: self.post_exchange(
                pending_id,
                "SENTINEL-PROOF-0001",
                facts=None,
                query=query,
                extra_headers=extra_headers,
            ),
            503,
        )
        self.service.available = False
        try:
            for operation in (
                "guest.start",
                "registration.start",
                "identity.exchange",
            ):
                with self.subTest(operation=operation, outage="authority"):
                    if operation == "guest.start":
                        call = lambda: self.post_guest(
                            query=query,
                            cookies=(("lumio_guest", "SENTINEL-COOKIE-0001"),),
                            extra_headers=extra_headers,
                        )
                    elif operation == "registration.start":
                        call = lambda: self.post_registration(
                            query=query,
                            cookies=(("lumio_guest", "SENTINEL-COOKIE-0001"),),
                            extra_headers=extra_headers,
                        )
                    else:
                        call = lambda: self.post_exchange(
                            pending_id,
                            "SENTINEL-PROOF-0001",
                            query=query,
                            cookies=(("lumio_guest", "SENTINEL-COOKIE-0001"),),
                            extra_headers=extra_headers,
                        )
                    run(call, 503)
        finally:
            self.service.available = True
        for sentinel in sentinels:
            self.assertNotIn(sentinel, repr(self.service.logs))
        self.assertTrue(self.service.logs)
        allowed_operations = set(ROUTES.values()) | {"unmatched"}
        for entry in self.service.logs:
            self.assertIn(entry.operation, allowed_operations)

    def test_response_headers_never_reflect_raw_input(self):
        raw_header = "SENTINEL-RAW-HEADER-0001"
        raw_query = "SENTINEL-RAW-URL-0001"
        response = self.post_guest(
            query=f"?raw={raw_query}",
            extra_headers=(("X-Raw", raw_header),),
        )
        self.assertEqual(response.status, 201)
        self.assertEqual(
            tuple(k for k, _ in response.headers),
            ("Cache-Control", "Content-Type", "Set-Cookie"),
        )
        for value in (
            header_value(response, "Cache-Control"),
            header_value(response, "Content-Type"),
            header_value(response, "Set-Cookie"),
        ):
            self.assertIsNotNone(value)
            self.assertNotIn(raw_header, str(value))
            self.assertNotIn(raw_query, str(value))
        self.assertEqual(set(response.body), {"expires_at"})
        for text in (json.dumps(response.body), repr(self.service.logs)):
            self.assertNotIn(raw_header, text)
            self.assertNotIn(raw_query, text)
        before = self.service.snapshot()
        error = self.service.dispatch(
            make_request(
                f"/api/v1/{raw_header}",
                query=f"?id={raw_query}",
                extra_headers=(("X-Raw", raw_header),),
                body=json.dumps({"raw": raw_header}),
            ),
            pass_facts("guest.start"),
        )
        self.assert_problem(error, 404)
        self.assertEqual(self.service.snapshot(), before)
        for text in (
            json.dumps(error.body),
            repr(error.headers),
            repr(self.service.logs),
        ):
            self.assertNotIn(raw_header, text)
            self.assertNotIn(raw_query, text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
