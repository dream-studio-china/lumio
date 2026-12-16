"""Real loopback HTTP transport validation for TASK-29 research.

Standard-library-only unittest fixture driving the disposable synthetic
ProbeServer over real TCP/HTTP. HTTP assertions use http.client or raw
sockets; direct server calls are limited to test setup, injected clock,
in-process proof lookup, log inspection and non-secret state inspection.

Out-of-band proofs are delivered in-process via proof_for_test and optionally
appended to a mode-0600 proof file; no HTTP proof route exists. The fixture
GET /probe route exposes synthetic loopback bootstrap context/CSRF stand-ins,
not production token issuance.

Not established: browser behavior, TLS, CORS/preflight, cookie persistence
in browsers, real CSRF cryptography, provider verification, persistence or
production route behavior. Idempotency-Key is validated for format only;
command replay/conflict/scope semantics are explicitly not modeled. The
synthetic per-context abuse limit is not a production distributed control;
admitted JSON-object attempts consume quota before semantic checks, while
header/request-bound and malformed-JSON refusals do not.
"""
from __future__ import annotations

import http.client
import json
import re
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from datetime import datetime, timezone
from email.utils import formatdate, parsedate_to_datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import server as probe_server  # noqa: E402

T0 = 1_700_000_000
LIFETIME = 300
MAX_LIFETIME = 3600
CHALLENGE_LIFETIME = 600
SESSION_LIFETIME = 3600
ALICE = "Alice@Example.test"
ALICE_SUBJECT = "alice@example.test"
BOB = "bob@example.test"
GUEST_PATH = "/api/v1/identity/guests"
REGISTRATION_PATH = "/api/v1/identity/registrations"
EXCHANGE_PATH = "/api/v1/identity/exchanges"
PROBLEM_CODES = {
    400: "invalid_request",
    403: "forbidden",
    404: "not_found",
    409: "state_conflict",
    422: "invalid_input",
    429: "rate_limited",
    503: "temporarily_unavailable",
}
ALLOWED_OPERATIONS = {
    "guest.start",
    "registration.start",
    "identity.exchange",
    "unmatched",
    "probe",
}
IDEMPOTENCY_KEY = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
_DEFAULT = object()


class Clock:
    def __init__(self, now=T0):
        self.now = now

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


class HttpResponse:
    def __init__(self, status, headers, body):
        self.status = status
        self.headers = list(headers)
        self.body = body

    def header_values(self, name):
        target = name.casefold()
        return [
            value for key, value in self.headers if key.casefold() == target
        ]

    def header(self, name):
        values = self.header_values(name)
        if not values:
            return None
        if len(values) != 1:
            raise AssertionError(f"duplicate response header: {name}")
        return values[0]

    def json(self):
        return json.loads(self.body.decode("utf-8"))


def rfc3339(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat().replace(
        "+00:00", "Z"
    )


def encode_body(body):
    if isinstance(body, bytes):
        return body
    if body is None:
        return b""
    if isinstance(body, str):
        return body.encode("utf-8")
    return json.dumps(body, separators=(",", ":")).encode("utf-8")


class ProbeFixture(unittest.TestCase):
    def setUp(self):
        self.clock = Clock(T0)
        self.server = probe_server.ProbeServer(
            clock=self.clock, lifetime=LIFETIME
        ).start()
        self.addCleanup(self.server.stop)

    def make_server(self, *, clock=None, lifetime=LIFETIME, **kwargs):
        clock = Clock(T0) if clock is None else clock
        server = probe_server.ProbeServer(
            clock=clock, lifetime=lifetime, **kwargs
        ).start()
        self.addCleanup(server.stop)
        return server, clock

    def http_request(self, method, path, headers=None, body=None, port=None):
        connection = http.client.HTTPConnection(
            "127.0.0.1", port or self.server.port, timeout=5
        )
        try:
            connection.request(
                method, path, body=body, headers=headers or {}
            )
            response = connection.getresponse()
            data = response.read()
            result = HttpResponse(
                response.status, response.getheaders(), data
            )
            response.close()
            return result
        finally:
            connection.close()

    def build_headers(
        self,
        *,
        origin=_DEFAULT,
        context=_DEFAULT,
        csrf=_DEFAULT,
        cookie=_DEFAULT,
        idempotency=_DEFAULT,
        content_type=_DEFAULT,
        extra=None,
    ):
        headers = {}
        if origin is _DEFAULT:
            origin = self.server.origin
        if origin is not None:
            headers["Origin"] = origin
        if context is _DEFAULT:
            context = self.server.context_token
        if context is not None:
            headers["X-Lumio-Context"] = context
        if csrf is not _DEFAULT and csrf is not None:
            headers["X-CSRF-Token"] = csrf
        if cookie is not _DEFAULT and cookie is not None:
            headers["Cookie"] = cookie
        if idempotency is _DEFAULT:
            idempotency = IDEMPOTENCY_KEY
        if idempotency is not None:
            headers["Idempotency-Key"] = idempotency
        if content_type is _DEFAULT:
            content_type = "application/json"
        if content_type is not None:
            headers["Content-Type"] = content_type
        if extra:
            headers.update(extra)
        return headers

    def post(self, path, *, body=_DEFAULT, **kwargs):
        if body is _DEFAULT:
            body = {}
        raw_body = encode_body(body)
        headers = self.build_headers(**kwargs)
        return self.http_request("POST", path, headers, raw_body)

    def get(self, path):
        return self.http_request("GET", path)

    def start_guest(self, **kwargs):
        response = self.post(GUEST_PATH, body={}, **kwargs)
        self.assertEqual(response.status, 201)
        cookie_header = response.header("Set-Cookie")
        self.assertIsNotNone(cookie_header)
        name, value, _attrs = self.parse_set_cookie(cookie_header)
        self.assertEqual(name, "lumio_guest")
        return response, value

    def guest_cookie_header(self, value):
        return f"lumio_guest={value}"

    def parse_set_cookie(self, value):
        parts = [part.strip() for part in value.split(";") if part.strip()]
        name, separator, cookie = parts[0].partition("=")
        self.assertTrue(separator, "malformed Set-Cookie")
        attrs = {}
        for part in parts[1:]:
            if "=" in part:
                key, attr_value = part.split("=", 1)
                attrs[key.lower()] = attr_value
            else:
                attrs[part.lower()] = True
        return name, cookie, attrs

    def assert_identity_headers(
        self, response, content_type, *, has_cookie, extra_headers=()
    ):
        names = [name.casefold() for name, _value in response.headers]
        expected = {
            "server",
            "date",
            "cache-control",
            "content-type",
            "content-length",
            "connection",
        }
        if has_cookie:
            expected.add("set-cookie")
        expected.update(extra_headers)
        self.assertEqual(set(names), expected)
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(response.header("Cache-Control"), "no-store")
        self.assertEqual(response.header("Content-Type"), content_type)
        self.assertEqual(
            int(response.header("Content-Length")), len(response.body)
        )
        for forbidden in (
            "location",
            "content-location",
            "access-control-allow-origin",
        ):
            self.assertNotIn(forbidden, names)
        if not has_cookie:
            self.assertNotIn("set-cookie", names)

    def assert_problem(self, response, status, code=None, operation=None):
        expected_code = code or PROBLEM_CODES[status]
        self.assertEqual(response.status, status)
        self.assert_identity_headers(
            response,
            "application/problem+json",
            has_cookie=False,
            extra_headers=("retry-after",) if status == 429 else (),
        )
        if status == 429:
            retry_after = response.header("Retry-After")
            self.assertIsNotNone(retry_after)
            self.assertTrue(str(retry_after).isdigit())
            self.assertGreater(int(retry_after), 0)
        body = response.json()
        self.assertEqual(
            set(body), {"code", "message", "correlation_id"}
        )
        self.assertEqual(body["code"], expected_code)
        self.assertIsInstance(body["message"], str)
        self.assertTrue(1 <= len(body["message"]) <= 500)
        correlation_id = body["correlation_id"]
        self.assertEqual(str(uuid.UUID(str(correlation_id))), correlation_id)
        entries = self.server.logs
        self.assertTrue(entries)
        entry = entries[-1]
        self.assertEqual(
            set(entry.__dict__),
            {"operation", "status", "code", "correlation_id"},
        )
        self.assertEqual(entry.status, status)
        self.assertEqual(entry.code, expected_code)
        self.assertEqual(entry.correlation_id, correlation_id)
        if operation is not None:
            self.assertEqual(entry.operation, operation)
        else:
            self.assertIn(entry.operation, ALLOWED_OPERATIONS)
        return body

    def assert_no_change(self, call, status, code=None, operation=None):
        before = self.server.snapshot()
        response = call()
        self.assert_problem(response, status, code, operation)
        self.assertEqual(self.server.snapshot(), before)
        return response

    def assert_admitted_refusal(
        self, call, status, code=None, operation=None, *, context_ref=None
    ):
        """Refusal after JSON-object admission: only one abuse attempt added."""
        before = self.server.snapshot()
        response = call()
        self.assert_problem(response, status, code, operation)
        after = self.server.snapshot()
        self.assertEqual(
            {key: value for key, value in before.items() if key != "abuse"},
            {key: value for key, value in after.items() if key != "abuse"},
        )
        context = (
            self.server.context_ref if context_ref is None else context_ref
        )
        entries = {
            ref: (start, count)
            for ref, start, count in before["abuse"]
        }
        now = int(self.clock())
        window = self.server.abuse_window
        state = entries.get(context)
        if state is None or now >= state[0] + window:
            entries[context] = (now, 1)
        else:
            entries[context] = (state[0], state[1] + 1)
        expected_abuse = tuple(
            sorted(
                (ref, start, count)
                for ref, (start, count) in entries.items()
            )
        )
        self.assertEqual(after["abuse"], expected_abuse)
        return response

    def proof_for_registration(self, challenge_id):
        proof = self.server.proof_for_test(challenge_id)
        self.assertIsInstance(proof, str)
        self.assertTrue(1 <= len(proof) <= 2048)
        self.assertNotIn(proof, repr(self.server.logs))
        return proof

    def start_challenge(self, email=ALICE, **kwargs):
        response = self.post(
            REGISTRATION_PATH,
            body={"method": "email", "email": email},
            **kwargs,
        )
        self.assertEqual(response.status, 202)
        return response.json()["challenge_id"]


class TransportContractTests(ProbeFixture):
    def test_guest_start_contract_cookie_attributes_and_no_store(self):
        response = self.post(GUEST_PATH, body={})
        self.assertEqual(response.status, 201)
        self.assert_identity_headers(
            response, "application/json", has_cookie=True
        )
        self.assertEqual(
            response.json(), {"expires_at": rfc3339(T0 + LIFETIME)}
        )
        cookie_values = response.header_values("Set-Cookie")
        self.assertEqual(len(cookie_values), 1)
        cookie_header = cookie_values[0]
        self.assertLessEqual(len(cookie_header), 4096)
        name, value, attrs = self.parse_set_cookie(cookie_header)
        self.assertEqual(name, "lumio_guest")
        self.assertRegex(value, r"^[A-Za-z0-9_-]+$")
        self.assertNotIn(value, response.body.decode("utf-8"))
        expected_cookie = (
            f"lumio_guest={value}; Max-Age={LIFETIME}; "
            f"Expires={formatdate(T0 + LIFETIME, usegmt=True)}; "
            "Path=/; Secure; HttpOnly; SameSite=Lax"
        )
        self.assertEqual(cookie_header, expected_cookie)
        self.assertEqual(
            attrs,
            {
                "max-age": str(LIFETIME),
                "expires": formatdate(T0 + LIFETIME, usegmt=True),
                "path": "/",
                "secure": True,
                "httponly": True,
                "samesite": "Lax",
            },
        )
        self.assertNotIn("domain", attrs)
        expires = parsedate_to_datetime(str(attrs["expires"]))
        self.assertEqual(expires.tzinfo, timezone.utc)
        self.assertEqual(int(expires.timestamp()), T0 + LIFETIME)
        for header_name, header_value in response.headers:
            if header_name.casefold() != "set-cookie":
                self.assertNotIn(value, header_value)
        self.assertNotIn(value, repr(self.server.logs))
        snapshot = self.server.snapshot()
        self.assertEqual(len(snapshot["guests"]), 1)
        guest_reference, guest_context, guest_expires, revoked = snapshot[
            "guests"
        ][0]
        self.assertEqual(guest_context, self.server.context_ref)
        self.assertEqual(guest_expires, T0 + LIFETIME)
        self.assertFalse(revoked)
        self.assertEqual(snapshot["effects"], (("guest.start", 1),))
        entry = self.server.logs[-1]
        self.assertEqual(
            (entry.operation, entry.status, entry.code),
            ("guest.start", 201, "ok"),
        )
        uuid.UUID(entry.correlation_id)

    def test_guest_cookie_expiry_is_exclusive_at_deadline(self):
        _response, cookie = self.start_guest()
        cookie_header = self.guest_cookie_header(cookie)
        self.clock.advance(LIFETIME - 1)
        accepted = self.post(
            REGISTRATION_PATH,
            body={"method": "email", "email": ALICE},
            cookie=cookie_header,
            csrf=self.server.csrf_token,
        )
        self.assertEqual(accepted.status, 202)
        self.assert_identity_headers(
            accepted, "application/json", has_cookie=False
        )
        self.clock.advance(1)
        self.assert_no_change(
            lambda: self.post(
                REGISTRATION_PATH,
                body={"method": "email", "email": BOB},
                cookie=cookie_header,
                csrf=self.server.csrf_token,
            ),
            403,
            operation="registration.start",
        )
        self.assertEqual(
            len(self.server.snapshot()["challenges"]), 1
        )

    def test_probe_html_issues_synthetic_tokens_without_external_resources(self):
        before = self.server.snapshot()
        response = self.get("/probe")
        self.assertEqual(response.status, 200)
        self.assert_identity_headers(
            response, "text/html; charset=utf-8", has_cookie=False
        )
        html = response.body.decode("utf-8")
        for name, expected in (
            ("lumio-context-token", self.server.context_token),
            ("lumio-csrf-token", self.server.csrf_token),
        ):
            match = re.search(
                rf'<meta name="{re.escape(name)}" content="([^"]+)">', html
            )
            self.assertIsNotNone(match)
            self.assertEqual(match.group(1), expected)
        lowered = html.casefold()
        for forbidden in (
            "<script",
            "<link",
            "<img",
            "src=",
            "href=",
            "http://",
            "https://",
        ):
            self.assertNotIn(forbidden, lowered)
        self.assertEqual(self.server.snapshot(), before)
        logs = repr(self.server.logs)
        self.assertNotIn(self.server.context_token, logs)
        self.assertNotIn(self.server.csrf_token, logs)
        entry = self.server.logs[-1]
        self.assertEqual(
            (entry.operation, entry.status, entry.code),
            ("probe", 200, "ok"),
        )

    def test_registration_start_contract_and_out_of_band_proof(self):
        response = self.post(
            REGISTRATION_PATH, body={"method": "email", "email": ALICE}
        )
        self.assertEqual(response.status, 202)
        self.assert_identity_headers(
            response, "application/json", has_cookie=False
        )
        body = response.json()
        self.assertEqual(set(body), {"challenge_id", "expires_at"})
        challenge_id = body["challenge_id"]
        self.assertEqual(str(uuid.UUID(challenge_id)), challenge_id)
        self.assertEqual(
            body["expires_at"], rfc3339(T0 + CHALLENGE_LIFETIME)
        )
        self.assertNotIn(ALICE, response.body.decode("utf-8"))
        snapshot = self.server.snapshot()
        self.assertEqual(
            snapshot["challenges"],
            (
                (
                    challenge_id,
                    "registration",
                    self.server.context_ref,
                    "email",
                    ALICE_SUBJECT,
                    T0 + CHALLENGE_LIFETIME,
                    None,
                ),
            ),
        )
        self.assertEqual(
            snapshot["effects"], (("registration.start", 1),)
        )
        proof = self.proof_for_registration(challenge_id)
        self.assertNotIn(proof, response.body.decode("utf-8"))
        self.assertNotIn(proof, repr(response.headers))
        self.assertNotIn(proof, repr(self.server.logs))
        self.assertNotIn(proof, repr(snapshot))
        removed = self.assert_no_change(
            lambda: self.get(f"/test/proof/{challenge_id}"),
            404,
            operation="unmatched",
        )
        self.assertNotIn(proof, removed.body.decode("utf-8"))
        self.assertNotIn(proof, repr(removed.headers))
        self.assertNotIn(proof, repr(self.server.logs))

    def test_valid_full_flow_contract_and_single_account_graph(self):
        guest_response, cookie = self.start_guest()
        cookie_header = self.guest_cookie_header(cookie)
        registration = self.post(
            REGISTRATION_PATH,
            body={"method": "email", "email": ALICE},
            cookie=cookie_header,
            csrf=self.server.csrf_token,
        )
        self.assertEqual(registration.status, 202)
        self.assert_identity_headers(
            registration, "application/json", has_cookie=False
        )
        challenge_id = registration.json()["challenge_id"]
        proof = self.proof_for_registration(challenge_id)
        exchange = self.post(
            EXCHANGE_PATH,
            body={"challenge_id": challenge_id, "proof": proof},
            cookie=cookie_header,
            csrf=self.server.csrf_token,
        )
        self.assertEqual(exchange.status, 201)
        self.assert_identity_headers(
            exchange, "application/json", has_cookie=False
        )
        body = exchange.json()
        self.assertEqual(
            set(body),
            {"account_id", "session_id", "access_token", "expires_at"},
        )
        account_id = body["account_id"]
        session_id = body["session_id"]
        access_token = body["access_token"]
        self.assertEqual(str(uuid.UUID(account_id)), account_id)
        self.assertEqual(str(uuid.UUID(session_id)), session_id)
        self.assertIsInstance(access_token, str)
        self.assertTrue(1 <= len(access_token) <= 4096)
        self.assertEqual(
            body["expires_at"], rfc3339(T0 + SESSION_LIFETIME)
        )
        self.assertNotEqual(access_token, cookie)
        self.assertNotEqual(access_token, proof)
        self.assertNotIn(access_token, repr(exchange.headers))
        self.assertNotIn(access_token, repr(self.server.logs))
        self.assertNotIn(cookie, exchange.body.decode("utf-8"))
        self.assertNotIn(proof, exchange.body.decode("utf-8"))
        snapshot = self.server.snapshot()
        self.assertEqual(snapshot["accounts"], ((account_id, "active", 1),))
        self.assertEqual(
            snapshot["identities"],
            ((("email", ALICE_SUBJECT), account_id),),
        )
        self.assertEqual(len(snapshot["channels"]), 1)
        channel_id, channel_account_id, channel_state = snapshot[
            "channels"
        ][0]
        self.assertEqual(channel_account_id, account_id)
        self.assertEqual(channel_state, "active")
        self.assertEqual(
            snapshot["memberships"],
            ((channel_id, account_id, "owner"),),
        )
        self.assertEqual(
            snapshot["default_channels"], ((account_id, channel_id),)
        )
        self.assertEqual(
            snapshot["sessions"],
            ((session_id, account_id, T0 + SESSION_LIFETIME, 1, None),),
        )
        self.assertEqual(
            len(snapshot["accounts"]),
            len(snapshot["identities"]),
        )
        self.assertEqual(len(snapshot["accounts"]), 1)
        self.assertEqual(len(snapshot["channels"]), 1)
        self.assertEqual(len(snapshot["memberships"]), 1)
        self.assertEqual(len(snapshot["default_channels"]), 1)
        self.assertEqual(len(snapshot["sessions"]), 1)
        consumed = [
            row for row in snapshot["challenges"]
            if row[0] == challenge_id
        ]
        self.assertEqual(len(consumed), 1)
        self.assertEqual(consumed[0][6], T0)
        self.assertEqual(
            snapshot["effects"],
            (
                ("guest.start", 1),
                ("identity.exchange", 1),
                ("registration.start", 1),
            ),
        )
        self.assertNotIn(cookie, repr(snapshot))
        self.assertNotIn(access_token, repr(snapshot))
        self.assertNotIn(proof, repr(snapshot))
        stored_ids = {
            account_id,
            session_id,
            channel_id,
            challenge_id,
            snapshot["guests"][0][0],
        }
        for stored_id in stored_ids:
            self.assertNotIn(stored_id, access_token)
            self.assertNotIn(stored_id, cookie)
        self.assertNotIn(access_token, guest_response.body.decode())
        removed_after = self.assert_no_change(
            lambda: self.get(f"/test/proof/{challenge_id}"),
            404,
            operation="unmatched",
        )
        self.assertNotIn(proof, removed_after.body.decode())
        self.assert_admitted_refusal(
            lambda: self.post(
                EXCHANGE_PATH,
                body={"challenge_id": challenge_id, "proof": proof},
                cookie=cookie_header,
                csrf=self.server.csrf_token,
            ),
            403,
            operation="identity.exchange",
        )

    def test_exclusive_challenge_expiry_just_before_and_at_deadline(self):
        challenge_id = self.start_challenge(ALICE)
        proof = self.proof_for_registration(challenge_id)
        self.clock.advance(CHALLENGE_LIFETIME - 1)
        accepted = self.post(
            EXCHANGE_PATH,
            body={"challenge_id": challenge_id, "proof": proof},
        )
        self.assertEqual(accepted.status, 201)
        self.assert_identity_headers(
            accepted, "application/json", has_cookie=False
        )
        self.assertEqual(
            accepted.json()["expires_at"],
            rfc3339(T0 + CHALLENGE_LIFETIME - 1 + SESSION_LIFETIME),
        )
        self.assertEqual(
            self.server.snapshot()["challenges"][0][6],
            T0 + CHALLENGE_LIFETIME - 1,
        )

        expired_id = self.start_challenge(BOB)
        expired_proof = self.proof_for_registration(expired_id)
        self.clock.advance(CHALLENGE_LIFETIME)
        denied = self.assert_admitted_refusal(
            lambda: self.post(
                EXCHANGE_PATH,
                body={
                    "challenge_id": expired_id,
                    "proof": expired_proof,
                },
            ),
            403,
            operation="identity.exchange",
        )
        self.assertNotIn(expired_proof, denied.body.decode("utf-8"))
        rows = {
            row[0]: row for row in self.server.snapshot()["challenges"]
        }
        self.assertEqual(rows[challenge_id][6], T0 + CHALLENGE_LIFETIME - 1)
        self.assertIsNone(rows[expired_id][6])
        self.assertEqual(len(self.server.snapshot()["accounts"]), 1)
        self.assertEqual(len(self.server.snapshot()["sessions"]), 1)


class GuardTests(ProbeFixture):
    def test_origin_rejections_all_operations_without_effect(self):
        challenge_id = self.start_challenge(ALICE)
        proof = self.proof_for_registration(challenge_id)
        port = self.server.port
        wrong_port = port + 1 if port < 65535 else port - 1
        bad_origins = (
            None,
            "",
            "null",
            "https://evil.test",
            "https://127.0.0.1:" + str(port),
            f"http://localhost:{port}",
            f"http://sub.127.0.0.1:{port}",
            f"http://127.0.0.1:{wrong_port}",
            f"http://127.0.0.1:{port}.evil.test",
            f"http://127.0.0.1:{port}/",
            f"HTTP://127.0.0.1:{port}",
        )
        for origin in bad_origins:
            cases = (
                (
                    "guest.start",
                    lambda origin=origin: self.post(
                        GUEST_PATH, body={}, origin=origin
                    ),
                ),
                (
                    "registration.start",
                    lambda origin=origin: self.post(
                        REGISTRATION_PATH,
                        body={"method": "email", "email": BOB},
                        origin=origin,
                    ),
                ),
                (
                    "identity.exchange",
                    lambda origin=origin: self.post(
                        EXCHANGE_PATH,
                        body={
                            "challenge_id": challenge_id,
                            "proof": proof,
                        },
                        origin=origin,
                    ),
                ),
            )
            for operation, call in cases:
                with self.subTest(origin=origin, operation=operation):
                    self.assert_no_change(
                        call, 403, operation=operation
                    )
        self.assertEqual(
            self.server.snapshot()["challenges"][0][6], None
        )
        accepted = self.post(
            EXCHANGE_PATH,
            body={"challenge_id": challenge_id, "proof": proof},
        )
        self.assertEqual(accepted.status, 201)

    def test_csrf_required_for_any_cookie_and_bound_to_context(self):
        other_token, _other_ref, other_csrf = (
            self.server.add_context_for_test()
        )
        challenge_id = self.start_challenge(ALICE)
        proof = self.proof_for_registration(challenge_id)
        _guest_response, cookie = self.start_guest()
        cookie_header = self.guest_cookie_header(cookie)

        refusal_cases = (
            ("missing-csrf", dict(csrf=None), REGISTRATION_PATH, "registration.start"),
            (
                "wrong-csrf",
                dict(csrf="SENTINEL-CSRF-UNKNOWN"),
                REGISTRATION_PATH,
                "registration.start",
            ),
            (
                "cross-context-csrf",
                dict(csrf=other_csrf),
                REGISTRATION_PATH,
                "registration.start",
            ),
            (
                "other-context-primary-csrf",
                dict(
                    csrf=self.server.csrf_token,
                    context=other_token,
                ),
                REGISTRATION_PATH,
                "registration.start",
            ),
            (
                "other-context-other-csrf",
                dict(csrf=other_csrf, context=other_token),
                REGISTRATION_PATH,
                "registration.start",
            ),
        )
        for label, overrides, path, operation in refusal_cases:
            with self.subTest(case=label):
                self.assert_no_change(
                    lambda overrides=overrides, path=path: self.post(
                        path,
                        body={"method": "email", "email": BOB},
                        cookie=cookie_header,
                        **overrides,
                    ),
                    403,
                    operation=operation,
                )
        exchange_refusals = (
            dict(csrf=None),
            dict(csrf="SENTINEL-CSRF-UNKNOWN"),
            dict(csrf=other_csrf),
            dict(csrf=self.server.csrf_token, context=other_token),
            dict(csrf=other_csrf, context=other_token),
        )
        for overrides in exchange_refusals:
            with self.subTest(case="exchange", overrides=overrides):
                self.assert_no_change(
                    lambda overrides=overrides: self.post(
                        EXCHANGE_PATH,
                        body={
                            "challenge_id": challenge_id,
                            "proof": proof,
                        },
                        cookie=cookie_header,
                        **overrides,
                    ),
                    403,
                    operation="identity.exchange",
                )
        challenge_rows = self.server.snapshot()["challenges"]
        self.assertEqual(len(challenge_rows), 1)
        self.assertIsNone(challenge_rows[0][6])
        self.assertEqual(len(self.server.snapshot()["accounts"]), 0)

        self.assert_no_change(
            lambda: self.post(
                REGISTRATION_PATH,
                body={"method": "email", "email": BOB},
                cookie="tracking=SENTINEL-COOKIE",
            ),
            403,
            operation="registration.start",
        )
        non_guest_cookie = self.post(
            REGISTRATION_PATH,
            body={"method": "email", "email": BOB},
            cookie="tracking=SENTINEL-COOKIE",
            csrf=self.server.csrf_token,
        )
        self.assertEqual(non_guest_cookie.status, 202)
        self.assert_identity_headers(
            non_guest_cookie, "application/json", has_cookie=False
        )
        no_cookie = self.post(
            REGISTRATION_PATH,
            body={"method": "email", "email": "carol@example.test"},
        )
        self.assertEqual(no_cookie.status, 202)
        accepted = self.post(
            EXCHANGE_PATH,
            body={"challenge_id": challenge_id, "proof": proof},
        )
        self.assertEqual(accepted.status, 201)

    def test_guest_cookie_cross_context_unknown_expired_revoked(self):
        other_token, _other_ref, other_csrf = (
            self.server.add_context_for_test()
        )
        _response, cookie = self.start_guest()
        cookie_header = self.guest_cookie_header(cookie)
        self.assert_no_change(
            lambda: self.post(
                REGISTRATION_PATH,
                body={"method": "email", "email": ALICE},
                cookie="lumio_guest=SENTINEL-UNKNOWN-GUEST",
                csrf=self.server.csrf_token,
            ),
            403,
            operation="registration.start",
        )
        self.assert_no_change(
            lambda: self.post(
                REGISTRATION_PATH,
                body={"method": "email", "email": ALICE},
                context=other_token,
                cookie=cookie_header,
                csrf=other_csrf,
            ),
            403,
            operation="registration.start",
        )
        self.clock.advance(LIFETIME)
        self.assert_no_change(
            lambda: self.post(
                REGISTRATION_PATH,
                body={"method": "email", "email": ALICE},
                cookie=cookie_header,
                csrf=self.server.csrf_token,
            ),
            403,
            operation="registration.start",
        )
        _response2, cookie2 = self.start_guest()
        self.assertTrue(self.server.revoke_guest_for_test(cookie2))
        self.assert_no_change(
            lambda: self.post(
                REGISTRATION_PATH,
                body={"method": "email", "email": ALICE},
                cookie=self.guest_cookie_header(cookie2),
                csrf=self.server.csrf_token,
            ),
            403,
            operation="registration.start",
        )
        self.assertEqual(
            len(self.server.snapshot()["challenges"]), 0
        )

    def test_duplicate_security_headers_and_guest_cookie_raw_http(self):
        challenge_id = self.start_challenge(ALICE)
        proof = self.proof_for_registration(challenge_id)
        _guest_response, cookie = self.start_guest()
        cookie_header = self.guest_cookie_header(cookie)
        base_headers = [
            ("Origin", self.server.origin),
            ("X-Lumio-Context", self.server.context_token),
            ("Idempotency-Key", IDEMPOTENCY_KEY),
            ("Content-Type", "application/json"),
        ]
        sentinels = {
            "SENTINEL-CONTEXT-OTHER",
            "SENTINEL-CSRF-OTHER",
            "SENTINEL-TOKEN-ONE",
            "SENTINEL-TOKEN-TWO",
            "SENTINEL-GUEST-OTHER",
            "https://evil.test",
        }
        duplicate_cases = (
            (
                "context-same",
                [("X-Lumio-Context", self.server.context_token)],
            ),
            (
                "context-conflicting",
                [("X-Lumio-Context", "SENTINEL-CONTEXT-OTHER")],
            ),
            (
                "origin-same",
                [("Origin", self.server.origin)],
            ),
            (
                "origin-conflicting",
                [("Origin", "https://evil.test")],
            ),
            (
                "authorization-same",
                [
                    ("Authorization", "Bearer SENTINEL-TOKEN-ONE"),
                    ("Authorization", "Bearer SENTINEL-TOKEN-ONE"),
                ],
            ),
            (
                "authorization-conflicting",
                [
                    ("Authorization", "Bearer SENTINEL-TOKEN-ONE"),
                    ("Authorization", "Bearer SENTINEL-TOKEN-TWO"),
                ],
            ),
            (
                "csrf-same",
                [
                    ("Cookie", cookie_header),
                    ("X-CSRF-Token", self.server.csrf_token),
                    ("X-CSRF-Token", self.server.csrf_token),
                ],
            ),
            (
                "csrf-conflicting",
                [
                    ("Cookie", cookie_header),
                    ("X-CSRF-Token", self.server.csrf_token),
                    ("X-CSRF-Token", "SENTINEL-CSRF-OTHER"),
                ],
            ),
            (
                "guest-cookie-same-inline",
                [
                    (
                        "Cookie",
                        f"{cookie_header}; {cookie_header}",
                    ),
                    ("X-CSRF-Token", self.server.csrf_token),
                ],
            ),
            (
                "guest-cookie-conflicting-inline",
                [
                    (
                        "Cookie",
                        f"{cookie_header}; "
                        "lumio_guest=SENTINEL-GUEST-OTHER",
                    ),
                    ("X-CSRF-Token", self.server.csrf_token),
                ],
            ),
            (
                "guest-cookie-same-lines",
                [
                    ("Cookie", cookie_header),
                    ("Cookie", cookie_header),
                    ("X-CSRF-Token", self.server.csrf_token),
                ],
            ),
            (
                "guest-cookie-conflicting-lines",
                [
                    ("Cookie", cookie_header),
                    ("Cookie", "lumio_guest=SENTINEL-GUEST-OTHER"),
                    ("X-CSRF-Token", self.server.csrf_token),
                ],
            ),
        )
        operations = (
            (
                "guest.start",
                GUEST_PATH,
                b"{}",
            ),
            (
                "registration.start",
                REGISTRATION_PATH,
                encode_body({"method": "email", "email": BOB}),
            ),
            (
                "identity.exchange",
                EXCHANGE_PATH,
                encode_body(
                    {"challenge_id": challenge_id, "proof": proof}
                ),
            ),
        )
        for case, extra_lines in duplicate_cases:
            for operation, path, body in operations:
                with self.subTest(case=case, operation=operation):
                    before = self.server.snapshot()
                    raw_response = self.raw_post(
                        path, base_headers + extra_lines, body
                    )
                    self.assert_problem(
                        raw_response, 403, operation=operation
                    )
                    self.assertEqual(self.server.snapshot(), before)
                    rendered = (
                        raw_response.body.decode("utf-8")
                        + repr(raw_response.headers)
                    )
                    for sentinel in sentinels:
                        self.assertNotIn(sentinel, rendered)
        for sentinel in sentinels:
            self.assertNotIn(sentinel, repr(self.server.logs))
        self.assertNotIn(cookie, repr(self.server.logs))
        self.assertNotIn(proof, repr(self.server.logs))
        self.assertEqual(
            self.server.snapshot()["challenges"][0][6], None
        )
        accepted = self.post(
            EXCHANGE_PATH,
            body={"challenge_id": challenge_id, "proof": proof},
        )
        self.assertEqual(accepted.status, 201)

    def raw_post(self, path, header_lines, body):
        request = [
            f"POST {path} HTTP/1.1",
            "Host: 127.0.0.1",
            "Connection: close",
        ]
        request.extend(f"{name}: {value}" for name, value in header_lines)
        request.append(f"Content-Length: {len(body)}")
        request.extend(["", ""])
        payload = "\r\n".join(request).encode("iso-8859-1") + body
        with socket.create_connection(
            ("127.0.0.1", self.server.port), timeout=5
        ) as sock:
            sock.sendall(payload)
            chunks = []
            while True:
                chunk = sock.recv(65536)
                if not chunk:
                    break
                chunks.append(chunk)
        raw = b"".join(chunks)
        head, separator, response_body = raw.partition(b"\r\n\r\n")
        self.assertTrue(separator, "malformed raw response")
        lines = head.decode("iso-8859-1").split("\r\n")
        status = int(lines[0].split(" ", 2)[1])
        headers = []
        for line in lines[1:]:
            name, colon, value = line.partition(":")
            self.assertTrue(colon)
            headers.append((name.strip(), value.strip()))
        return HttpResponse(status, headers, response_body)


class ValidationTests(ProbeFixture):
    def test_idempotency_key_missing_and_malformed_rejections(self):
        upper = IDEMPOTENCY_KEY.upper()
        bad_keys = (
            None,
            "",
            "not-a-uuid",
            "1234",
            upper,
            "{" + IDEMPOTENCY_KEY + "}",
            IDEMPOTENCY_KEY.replace("-", ""),
            IDEMPOTENCY_KEY + "-",
            IDEMPOTENCY_KEY[:-1] + "z",
            "urn:uuid:" + IDEMPOTENCY_KEY,
        )
        operations = (
            ("guest.start", GUEST_PATH, {}),
            (
                "registration.start",
                REGISTRATION_PATH,
                {"method": "email", "email": ALICE},
            ),
            (
                "identity.exchange",
                EXCHANGE_PATH,
                {
                    "challenge_id": str(uuid.UUID(int=900)),
                    "proof": "synthetic-proof-not-issued",
                },
            ),
        )
        for bad_key in bad_keys:
            for operation, path, body in operations:
                with self.subTest(key=bad_key, operation=operation):
                    self.assert_no_change(
                        lambda bad_key=bad_key, path=path, body=body: self.post(
                            path, body=body, idempotency=bad_key
                        ),
                        400,
                        operation=operation,
                    )
        accepted = self.post(GUEST_PATH, body={})
        self.assertEqual(accepted.status, 201)

    def test_content_type_and_malformed_json_rejections(self):
        operations = (
            ("guest.start", GUEST_PATH, {}),
            (
                "registration.start",
                REGISTRATION_PATH,
                {"method": "email", "email": ALICE},
            ),
            (
                "identity.exchange",
                EXCHANGE_PATH,
                {
                    "challenge_id": str(uuid.UUID(int=900)),
                    "proof": "synthetic-proof-not-issued",
                },
            ),
        )
        for content_type in (
            None,
            "",
            "text/plain",
            "application/problem+json",
            "application/jsonx",
            "application/json-patch+json",
        ):
            for operation, path, body in operations:
                with self.subTest(
                    content_type=content_type, operation=operation
                ):
                    self.assert_no_change(
                        lambda content_type=content_type, path=path, body=body: self.post(
                            path,
                            body=body,
                            content_type=content_type,
                        ),
                        400,
                        operation=operation,
                    )
        malformed_json = (
            b"{",
            b"[]",
            b"null",
            b'"text"',
            b"",
            b"not json",
            b"\xff",
            b'{"x":NaN}',
        )
        for body in malformed_json:
            with self.subTest(body=body):
                self.assert_no_change(
                    lambda body=body: self.post(
                        GUEST_PATH, body=body
                    ),
                    400,
                    operation="guest.start",
                )
        for body in (b'{"extra":true}', b'{"expires_at":123}'):
            with self.subTest(body=body):
                self.assert_admitted_refusal(
                    lambda body=body: self.post(
                        GUEST_PATH, body=body
                    ),
                    400,
                    operation="guest.start",
                )
        self.assertEqual(
            self.server.snapshot()["abuse"],
            ((self.server.context_ref, T0, 2),),
        )
        accepted = self.post(
            GUEST_PATH,
            body={},
            content_type="application/json; charset=utf-8",
        )
        self.assertEqual(accepted.status, 201)
        self.assert_identity_headers(
            accepted, "application/json", has_cookie=True
        )

    def test_registration_input_and_disabled_methods(self):
        cases = (
            ("missing-method", {}, 400),
            ("null-method", {"method": None}, 400),
            ("int-method", {"method": 1}, 400),
            ("missing-email", {"method": "email"}, 400),
            (
                "wrong-email-type",
                {"method": "email", "email": 123},
                400,
            ),
            (
                "extra-property",
                {"method": "email", "email": ALICE, "admin": True},
                400,
            ),
            (
                "google-extra",
                {"method": "google", "email": ALICE},
                400,
            ),
            (
                "invalid-email",
                {"method": "email", "email": "not-an-email"},
                422,
            ),
            (
                "email-double-at",
                {"method": "email", "email": "a@@b"},
                422,
            ),
            (
                "email-whitespace",
                {"method": "email", "email": "a b@example.test"},
                422,
            ),
            ("unknown-method", {"method": "sms"}, 422),
            ("uppercase-method", {"method": "EMAIL"}, 422),
            ("google-disabled", {"method": "google"}, 403),
            ("apple-disabled", {"method": "apple"}, 403),
        )
        for label, body, status in cases:
            with self.subTest(case=label):
                self.assert_admitted_refusal(
                    lambda body=body: self.post(
                        REGISTRATION_PATH, body=body
                    ),
                    status,
                    operation="registration.start",
                )
        snapshot = self.server.snapshot()
        self.assertFalse(snapshot["challenges"])
        self.assertEqual(
            dict(snapshot["effects"]).get("registration.start", 0), 0
        )
        self.assertEqual(
            snapshot["abuse"],
            ((self.server.context_ref, T0, len(cases)),),
        )

    def test_exchange_validation_purpose_binding_and_replay(self):
        other_token, other_ref, _other_csrf = (
            self.server.add_context_for_test()
        )
        challenge_a = self.start_challenge(ALICE)
        proof_a = self.proof_for_registration(challenge_a)
        challenge_b = self.start_challenge(BOB)
        proof_b = self.proof_for_registration(challenge_b)
        signin_id, signin_proof = self.server.seed_challenge_for_test(
            purpose="signin"
        )
        recovery_id, recovery_proof = self.server.seed_challenge_for_test(
            purpose="recovery"
        )
        unknown_challenge = str(uuid.UUID(int=999))

        def exchange(challenge_id, proof, **kwargs):
            return self.post(
                EXCHANGE_PATH,
                body={"challenge_id": challenge_id, "proof": proof},
                **kwargs,
            )

        refusal_cases = (
            (
                "unknown-proof",
                lambda: exchange(challenge_a, "SENTINEL-PROOF-UNKNOWN"),
                None,
            ),
            (
                "swapped-a-uses-b",
                lambda: exchange(challenge_a, proof_b),
                None,
            ),
            (
                "swapped-b-uses-a",
                lambda: exchange(challenge_b, proof_a),
                None,
            ),
            (
                "unknown-challenge",
                lambda: exchange(unknown_challenge, proof_a),
                None,
            ),
            (
                "cross-context-challenge",
                lambda: exchange(
                    challenge_a, proof_a, context=other_token
                ),
                other_ref,
            ),
            (
                "signin-purpose",
                lambda: exchange(signin_id, signin_proof),
                None,
            ),
            (
                "recovery-purpose",
                lambda: exchange(recovery_id, recovery_proof),
                None,
            ),
        )
        for label, call, context_ref in refusal_cases:
            with self.subTest(case=label):
                self.assert_admitted_refusal(
                    call,
                    403,
                    operation="identity.exchange",
                    context_ref=context_ref,
                )
        self.assert_no_change(
            lambda: self.post(EXCHANGE_PATH, body="[]"),
            400,
            operation="identity.exchange",
        )
        malformed_cases = (
            (
                "missing-proof",
                json.dumps({"challenge_id": challenge_a}),
                400,
            ),
            (
                "extra-property",
                json.dumps(
                    {
                        "challenge_id": challenge_a,
                        "proof": proof_a,
                        "extra": True,
                    }
                ),
                400,
            ),
            (
                "wrong-type-challenge",
                json.dumps(
                    {"challenge_id": 123, "proof": proof_a}
                ),
                400,
            ),
            (
                "wrong-type-proof",
                json.dumps(
                    {"challenge_id": challenge_a, "proof": None}
                ),
                400,
            ),
            (
                "bad-challenge-uuid",
                json.dumps(
                    {"challenge_id": "not-a-uuid", "proof": proof_a}
                ),
                422,
            ),
            (
                "empty-proof",
                json.dumps(
                    {"challenge_id": challenge_a, "proof": ""}
                ),
                422,
            ),
            (
                "oversize-proof",
                json.dumps(
                    {
                        "challenge_id": challenge_a,
                        "proof": "x" * 2049,
                    }
                ),
                422,
            ),
        )
        for label, body, status in malformed_cases:
            with self.subTest(case=label):
                self.assert_admitted_refusal(
                    lambda body=body: self.post(
                        EXCHANGE_PATH, body=body
                    ),
                    status,
                    operation="identity.exchange",
                )
        for row in self.server.snapshot()["challenges"]:
            self.assertIsNone(row[6])
        accepted = exchange(challenge_a, proof_a)
        self.assertEqual(accepted.status, 201)
        self.assert_identity_headers(
            accepted, "application/json", has_cookie=False
        )
        self.assert_admitted_refusal(
            lambda: exchange(challenge_a, proof_a),
            403,
            operation="identity.exchange",
        )
        consumed = [
            row
            for row in self.server.snapshot()["challenges"]
            if row[0] == challenge_a
        ]
        self.assertEqual(consumed[0][6], T0)
        unconsumed_b = [
            row
            for row in self.server.snapshot()["challenges"]
            if row[0] == challenge_b
        ]
        self.assertIsNone(unconsumed_b[0][6])

    def test_duplicate_subject_conflict_no_link_or_consume(self):
        challenge_one = self.start_challenge(ALICE)
        proof_one = self.proof_for_registration(challenge_one)
        challenge_two = self.start_challenge("alice@example.test")
        proof_two = self.proof_for_registration(challenge_two)
        accepted = self.post(
            EXCHANGE_PATH,
            body={"challenge_id": challenge_one, "proof": proof_one},
        )
        self.assertEqual(accepted.status, 201)
        account_id = accepted.json()["account_id"]
        conflict = self.assert_admitted_refusal(
            lambda: self.post(
                EXCHANGE_PATH,
                body={
                    "challenge_id": challenge_two,
                    "proof": proof_two,
                },
            ),
            409,
            operation="identity.exchange",
        )
        snapshot = self.server.snapshot()
        self.assertEqual(snapshot["accounts"], ((account_id, "active", 1),))
        self.assertEqual(
            snapshot["identities"],
            ((("email", ALICE_SUBJECT), account_id),),
        )
        self.assertEqual(len(snapshot["channels"]), 1)
        self.assertEqual(len(snapshot["memberships"]), 1)
        self.assertEqual(len(snapshot["sessions"]), 1)
        row_two = [
            row
            for row in snapshot["challenges"]
            if row[0] == challenge_two
        ]
        self.assertIsNone(row_two[0][6])
        self.assertNotIn(ALICE_SUBJECT, conflict.body.decode("utf-8"))
        self.assertNotIn(proof_two, conflict.body.decode("utf-8"))
        self.assert_admitted_refusal(
            lambda: self.post(
                EXCHANGE_PATH,
                body={
                    "challenge_id": challenge_two,
                    "proof": proof_two,
                },
            ),
            409,
            operation="identity.exchange",
        )

    def test_routes_methods_queries_and_removed_proof_route(self):
        signin_id, _signin_proof = self.server.seed_challenge_for_test(
            purpose="signin"
        )
        sentinels = (
            "SENTINEL-URL-0001",
            "SENTINEL-BODY-0001",
            "SENTINEL-HEADER-0001",
        )
        query = "?proof=SENTINEL-URL-0001"
        cases = (
            (
                "get-identity",
                lambda: self.http_request("GET", GUEST_PATH),
                "unmatched",
            ),
            (
                "get-identity-query",
                lambda: self.http_request(
                    "GET", GUEST_PATH + query
                ),
                "unmatched",
            ),
            (
                "signin-disabled",
                lambda: self.post(
                    "/api/v1/identity/sign-ins",
                    body={"method": "email", "email": ALICE},
                ),
                "unmatched",
            ),
            (
                "recovery-disabled",
                lambda: self.post(
                    "/api/v1/identity/recoveries",
                    body={"email": ALICE},
                ),
                "unmatched",
            ),
            (
                "sentinel-path",
                lambda: self.http_request(
                    "POST",
                    "/api/v1/SENTINEL-URL-0001" + query,
                    {
                        "X-Sentinel": "SENTINEL-HEADER-0001",
                        "Content-Type": "application/json",
                    },
                    encode_body({"raw": "SENTINEL-BODY-0001"}),
                ),
                "unmatched",
            ),
            (
                "put-guest",
                lambda: self.http_request(
                    "PUT", GUEST_PATH, body=encode_body({})
                ),
                "unmatched",
            ),
            (
                "delete-guest",
                lambda: self.http_request("DELETE", GUEST_PATH),
                "unmatched",
            ),
            (
                "options-guest",
                lambda: self.http_request("OPTIONS", GUEST_PATH),
                "unmatched",
            ),
            (
                "post-probe",
                lambda: self.post("/probe", body={}),
                "unmatched",
            ),
            (
                "proof-invalid-shape",
                lambda: self.get("/test/proof/not-a-uuid"),
                "unmatched",
            ),
            (
                "proof-uppercase-shape",
                lambda: self.get(
                    "/test/proof/"
                    + str(
                        uuid.UUID("aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee")
                    ).upper()
                ),
                "unmatched",
            ),
            (
                "proof-extra-segment",
                lambda: self.get(
                    f"/test/proof/{str(uuid.UUID(int=7))}/extra"
                ),
                "unmatched",
            ),
            (
                "proof-unknown-uuid",
                lambda: self.get(
                    "/test/proof/" + str(uuid.UUID(int=7))
                ),
                "unmatched",
            ),
            (
                "proof-wrong-purpose",
                lambda: self.get(f"/test/proof/{signin_id}"),
                "unmatched",
            ),
        )
        for label, call, operation in cases:
            with self.subTest(case=label):
                response = self.assert_no_change(
                    call, 404, operation=operation
                )
                rendered = (
                    response.body.decode("utf-8")
                    + repr(response.headers)
                )
                for sentinel in sentinels:
                    self.assertNotIn(sentinel, rendered)
                self.assertNotIn(
                    "access-control-allow-origin",
                    [name.casefold() for name, _ in response.headers],
                )
        probe_query = self.get("/probe" + query)
        self.assertEqual(probe_query.status, 200)
        self.assertNotIn("SENTINEL-URL-0001", probe_query.body.decode())
        accepted = self.post(
            GUEST_PATH + query, body={}
        )
        self.assertEqual(accepted.status, 201)
        rendered = accepted.body.decode("utf-8") + repr(accepted.headers)
        for sentinel in sentinels:
            self.assertNotIn(sentinel, rendered)
        self.assertNotIn(
            "SENTINEL-URL-0001", repr(self.server.logs)
        )

    def test_sentinels_redacted_from_responses_headers_and_logs(self):
        _guest_response, cookie = self.start_guest()
        cookie_header = self.guest_cookie_header(cookie)
        registration = self.post(
            REGISTRATION_PATH,
            body={"method": "email", "email": ALICE},
            cookie=cookie_header,
            csrf=self.server.csrf_token,
        )
        challenge_id = registration.json()["challenge_id"]
        proof = self.proof_for_registration(challenge_id)
        exchange = self.post(
            EXCHANGE_PATH,
            body={"challenge_id": challenge_id, "proof": proof},
            cookie=cookie_header,
            csrf=self.server.csrf_token,
        )
        self.assertEqual(exchange.status, 201)
        access_token = exchange.json()["access_token"]
        pending_id = self.start_challenge(BOB)
        pending_proof = self.proof_for_registration(pending_id)

        sentinels = {
            cookie,
            proof,
            access_token,
            pending_proof,
            self.server.context_token,
            self.server.csrf_token,
            "SENTINEL-BODY-0001",
            "SENTINEL-PROOF-0001",
            "SENTINEL-HEADER-0001",
            "SENTINEL-URL-0001",
            "SENTINEL-ORIGIN-0001",
            "SENTINEL-COOKIE-0001",
            "SENTINEL-TOKEN-0001",
            "SENTINEL-CSRF-0001",
            "SENTINEL-CONTEXT-0001",
        }

        def error_call(call, status, operation, *, admitted=False):
            if admitted:
                response = self.assert_admitted_refusal(
                    call, status, operation=operation
                )
            else:
                response = self.assert_no_change(
                    call, status, operation=operation
                )
            rendered_body = response.body.decode("utf-8", "replace")
            rendered_headers = repr(response.headers)
            for sentinel in sentinels:
                self.assertNotIn(sentinel, rendered_body)
                self.assertNotIn(sentinel, rendered_headers)
            return response

        query = "?proof=SENTINEL-URL-0001"
        extra = {
            "X-Sentinel": "SENTINEL-HEADER-0001",
            "Authorization": "Bearer SENTINEL-TOKEN-0001",
        }
        error_call(
            lambda: self.http_request(
                "POST",
                EXCHANGE_PATH + query,
                self.build_headers(extra=extra),
                b'{"challenge_id":"SENTINEL-BODY-0001",',
            ),
            400,
            "identity.exchange",
        )
        error_call(
            lambda: self.post(
                REGISTRATION_PATH + query,
                body={
                    "method": "email",
                    "email": "SENTINEL-BODY-0001",
                },
                extra=extra,
            ),
            422,
            "registration.start",
            admitted=True,
        )
        error_call(
            lambda: self.post(
                EXCHANGE_PATH + query,
                body={
                    "challenge_id": pending_id,
                    "proof": "SENTINEL-PROOF-0001",
                },
                extra=extra,
            ),
            403,
            "identity.exchange",
            admitted=True,
        )
        error_call(
            lambda: self.post(
                REGISTRATION_PATH + query,
                body={"method": "email", "email": BOB},
                origin="https://SENTINEL-ORIGIN-0001.test",
                cookie="lumio_guest=SENTINEL-COOKIE-0001",
                csrf="SENTINEL-CSRF-0001",
                extra=extra,
            ),
            403,
            "registration.start",
        )
        error_call(
            lambda: self.post(
                REGISTRATION_PATH + query,
                body={"method": "email", "email": BOB},
                cookie="lumio_guest=SENTINEL-COOKIE-0001",
                csrf=self.server.csrf_token,
                extra=extra,
            ),
            403,
            "registration.start",
        )
        error_call(
            lambda: self.post(
                REGISTRATION_PATH + query,
                body={"method": "email", "email": BOB},
                cookie=cookie_header,
                csrf="SENTINEL-CSRF-0001",
                extra=extra,
            ),
            403,
            "registration.start",
        )
        error_call(
            lambda: self.post(
                REGISTRATION_PATH + query,
                body={"method": "email", "email": BOB},
                context="SENTINEL-CONTEXT-0001",
                extra=extra,
            ),
            403,
            "registration.start",
        )
        error_call(
            lambda: self.post(
                GUEST_PATH + query,
                body={"token": "SENTINEL-BODY-0001"},
                extra=extra,
            ),
            400,
            "guest.start",
            admitted=True,
        )
        error_call(
            lambda: self.http_request(
                "POST",
                "/api/v1/SENTINEL-URL-0001" + query,
                extra,
                encode_body({"raw": "SENTINEL-BODY-0001"}),
            ),
            404,
            "unmatched",
        )
        logs = self.server.logs
        logs_repr = repr(logs)
        for sentinel in sentinels:
            self.assertNotIn(sentinel, logs_repr)
        self.assertNotIn(cookie, logs_repr)
        self.assertNotIn(proof, logs_repr)
        self.assertNotIn(access_token, logs_repr)
        self.assertTrue(logs)
        for entry in logs:
            self.assertEqual(
                set(entry.__dict__),
                {"operation", "status", "code", "correlation_id"},
            )
            self.assertIn(entry.operation, ALLOWED_OPERATIONS)
            self.assertIsInstance(entry.status, int)
            self.assertIsInstance(entry.code, str)
            self.assertEqual(
                str(uuid.UUID(entry.correlation_id)),
                entry.correlation_id,
            )
        pending_row = [
            row
            for row in self.server.snapshot()["challenges"]
            if row[0] == pending_id
        ]
        self.assertIsNone(pending_row[0][6])
        self.assertNotIn(cookie, registration.body.decode())
        self.assertNotIn(cookie, exchange.body.decode())
        self.assertNotIn(proof, registration.body.decode())
        self.assertNotIn(proof, exchange.body.decode())
        self.assertNotIn(access_token, repr(exchange.headers))


class LifecycleTests(ProbeFixture):
    def test_probe_server_lifetime_validation_and_isolated_state(self):
        for invalid in (
            0,
            -1,
            MAX_LIFETIME + 1,
            True,
            False,
            "300",
            1.5,
            None,
        ):
            with self.subTest(lifetime=invalid):
                with self.assertRaises(ValueError):
                    probe_server.ProbeServer(
                        clock=self.clock, lifetime=invalid
                    )
        with self.assertRaises(TypeError):
            probe_server.ProbeServer(clock=object(), lifetime=10)
        for invalid_timeout in (
            0,
            -1,
            True,
            "0.3",
            float("inf"),
            float("nan"),
            301,
        ):
            with self.subTest(socket_timeout=invalid_timeout):
                with self.assertRaises(ValueError):
                    probe_server.ProbeServer(
                        clock=self.clock,
                        lifetime=LIFETIME,
                        socket_timeout=invalid_timeout,
                    )
        for name in ("abuse_limit", "abuse_window"):
            for invalid_value in (0, -1, True, "2", 1.5):
                with self.subTest(name=name, value=invalid_value):
                    with self.assertRaises(ValueError):
                        probe_server.ProbeServer(
                            clock=self.clock,
                            lifetime=LIFETIME,
                            **{name: invalid_value},
                        )
        for valid in (1, MAX_LIFETIME):
            instance = probe_server.ProbeServer(
                clock=Clock(), lifetime=valid
            )
            self.assertEqual(instance.lifetime, valid)
            self.assertIsNone(instance.origin)
            instance.stop()
        self.assertEqual(self.server.host, "127.0.0.1")
        self.assertEqual(
            self.server.bound_address,
            ("127.0.0.1", self.server.port),
        )
        self.assertEqual(
            self.server.origin,
            f"http://127.0.0.1:{self.server.port}",
        )
        other, _other_clock = self.make_server()
        self.assertEqual(
            other.bound_address, ("127.0.0.1", other.port)
        )
        self.assertNotEqual(self.server.port, other.port)
        self.assertNotEqual(
            self.server.context_token, other.context_token
        )
        self.assertNotEqual(self.server.csrf_token, other.csrf_token)
        other_before = other.snapshot()
        other_logs_before = other.logs
        accepted = self.post(GUEST_PATH, body={})
        self.assertEqual(accepted.status, 201)
        self.assertEqual(len(self.server.snapshot()["guests"]), 1)
        self.assertEqual(other.snapshot(), other_before)
        self.assertEqual(other.logs, other_logs_before)
        other.stop()
        other.stop()

    def test_proof_file_delivery_lookup_and_unsafe_path_rejection(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            proof_path = tmp_path / "proofs.txt"
            clock = Clock(T0)
            server = probe_server.ProbeServer(
                clock=clock, lifetime=LIFETIME, proof_file=proof_path
            ).start()
            self.addCleanup(server.stop)
            self.server = server
            self.clock = clock
            self.assertEqual(
                stat.S_IMODE(proof_path.stat().st_mode), 0o600
            )
            first = self.post(
                REGISTRATION_PATH,
                body={"method": "email", "email": ALICE},
            )
            self.assertEqual(first.status, 202)
            self.assert_identity_headers(
                first, "application/json", has_cookie=False
            )
            first_id = first.json()["challenge_id"]
            first_proof = self.proof_for_registration(first_id)
            second = self.post(
                REGISTRATION_PATH,
                body={"method": "email", "email": BOB},
            )
            self.assertEqual(second.status, 202)
            second_id = second.json()["challenge_id"]
            second_proof = self.proof_for_registration(second_id)
            self.assertEqual(
                stat.S_IMODE(proof_path.stat().st_mode), 0o600
            )
            expected = (
                f"{first_id} {first_proof}\n"
                f"{second_id} {second_proof}\n"
            )
            self.assertEqual(
                proof_path.read_text(encoding="ascii"), expected
            )
            for response, proof in (
                (first, first_proof),
                (second, second_proof),
            ):
                self.assertNotIn(proof, response.body.decode("utf-8"))
                self.assertNotIn(proof, repr(response.headers))
            logs_repr = repr(self.server.logs)
            self.assertNotIn(first_proof, logs_repr)
            self.assertNotIn(second_proof, logs_repr)
            removed = self.assert_no_change(
                lambda: self.get(f"/test/proof/{first_id}"),
                404,
                operation="unmatched",
            )
            self.assertNotIn(first_proof, removed.body.decode("utf-8"))
            self.assertNotIn(first_proof, repr(removed.headers))
            server.stop()

            target = tmp_path / "target.txt"
            target.write_text("unchanged", encoding="ascii")
            symlink = tmp_path / "link.txt"
            symlink.symlink_to(target)
            with self.assertRaises(ValueError):
                probe_server.ProbeServer(
                    clock=Clock(), lifetime=LIFETIME, proof_file=symlink
                )
            self.assertTrue(symlink.is_symlink())
            self.assertEqual(
                target.read_text(encoding="ascii"), "unchanged"
            )
            dangling = tmp_path / "dangling.txt"
            dangling.symlink_to(tmp_path / "missing.txt")
            with self.assertRaises(ValueError):
                probe_server.ProbeServer(
                    clock=Clock(), lifetime=LIFETIME, proof_file=dangling
                )
            self.assertFalse((tmp_path / "missing.txt").exists())
            with self.assertRaises(ValueError):
                probe_server.ProbeServer(
                    clock=Clock(), lifetime=LIFETIME, proof_file=tmp_path
                )
            broad = tmp_path / "broad.txt"
            broad.write_text("", encoding="ascii")
            broad.chmod(0o644)
            with self.assertRaises(ValueError):
                probe_server.ProbeServer(
                    clock=Clock(), lifetime=LIFETIME, proof_file=broad
                )
            self.assertEqual(broad.read_text(encoding="ascii"), "")
        self.assertFalse(tmp_path.exists())

    def test_failed_proof_delivery_never_reuses_proof_or_binds_orphan(self):
        class FailingProofWriter:
            def __init__(self, path, *, fail_after_write):
                self.path = Path(path)
                self.fail_after_write = fail_after_write
                self.failures_remaining = 1
                self.calls = []
                self.closed = False

            def append(self, challenge_id, proof):
                self.calls.append((challenge_id, proof))
                if self.failures_remaining > 0:
                    self.failures_remaining -= 1
                    if self.fail_after_write:
                        with self.path.open(
                            "a", encoding="ascii"
                        ) as stream:
                            stream.write(f"{challenge_id} {proof}\n")
                    raise OSError("injected proof writer failure")
                with self.path.open("a", encoding="ascii") as stream:
                    stream.write(f"{challenge_id} {proof}\n")

            def close(self):
                self.closed = True

        for fail_after_write in (True, False):
            with self.subTest(fail_after_write=fail_after_write):
                with tempfile.TemporaryDirectory() as tmp:
                    backing = Path(tmp) / "proofs.txt"
                    writer = FailingProofWriter(
                        backing, fail_after_write=fail_after_write
                    )
                    clock = Clock(T0)
                    server = probe_server.ProbeServer(
                        clock=clock,
                        lifetime=LIFETIME,
                        proof_writer=writer,
                    ).start()
                    self.addCleanup(server.stop)
                    self.server = server
                    self.clock = clock
                    before = server.snapshot()
                    failed_response = self.post(
                        REGISTRATION_PATH,
                        body={"method": "email", "email": ALICE},
                    )
                    self.assert_problem(
                        failed_response,
                        503,
                        operation="registration.start",
                    )
                    after_failure = server.snapshot()
                    self.assertEqual(len(writer.calls), 1)
                    failed_challenge_id, failed_proof = writer.calls[0]
                    self.assertEqual(
                        str(uuid.UUID(failed_challenge_id)),
                        failed_challenge_id,
                    )
                    self.assertRegex(
                        failed_proof,
                        r"^synthetic-proof-[0-9a-f]{64}$",
                    )
                    ignored = {"abuse", "credentials_issued"}
                    self.assertEqual(
                        {
                            key: value
                            for key, value in after_failure.items()
                            if key not in ignored
                        },
                        {
                            key: value
                            for key, value in before.items()
                            if key not in ignored
                        },
                    )
                    self.assertEqual(
                        after_failure["abuse"],
                        ((server.context_ref, T0, 1),),
                    )
                    self.assertEqual(
                        after_failure["credentials_issued"],
                        before["credentials_issued"] + 1,
                    )
                    self.assertFalse(after_failure["challenges"])
                    self.assertFalse(
                        dict(after_failure["effects"]).get(
                            "registration.start"
                        )
                    )
                    self.assertEqual(
                        after_failure["proofs_issued"],
                        before["proofs_issued"],
                    )
                    self.assertEqual(
                        after_failure["sequence"], before["sequence"]
                    )
                    self.assertIsNone(
                        server.proof_for_test(failed_challenge_id)
                    )
                    self.assertNotIn(
                        failed_proof, failed_response.body.decode("utf-8")
                    )
                    self.assertNotIn(
                        failed_proof, repr(failed_response.headers)
                    )
                    self.assertNotIn(
                        failed_challenge_id,
                        failed_response.body.decode("utf-8"),
                    )
                    self.assertNotIn(
                        failed_challenge_id,
                        repr(failed_response.headers),
                    )
                    self.assertNotIn(failed_proof, repr(server.logs))
                    if fail_after_write:
                        self.assertEqual(
                            backing.read_text(encoding="ascii"),
                            f"{failed_challenge_id} {failed_proof}\n",
                        )
                    else:
                        self.assertFalse(backing.exists())

                    retry_response = self.post(
                        REGISTRATION_PATH,
                        body={"method": "email", "email": ALICE},
                    )
                    self.assertEqual(retry_response.status, 202)
                    self.assert_identity_headers(
                        retry_response,
                        "application/json",
                        has_cookie=False,
                    )
                    retry_body = retry_response.json()
                    self.assertEqual(
                        set(retry_body), {"challenge_id", "expires_at"}
                    )
                    retry_challenge_id = retry_body["challenge_id"]
                    retry_proof = self.proof_for_registration(
                        retry_challenge_id
                    )
                    self.assertNotEqual(retry_proof, failed_proof)
                    self.assertEqual(len(writer.calls), 2)
                    self.assertEqual(
                        writer.calls[1],
                        (retry_challenge_id, retry_proof),
                    )
                    after_retry = server.snapshot()
                    self.assertEqual(
                        after_retry["credentials_issued"],
                        after_failure["credentials_issued"] + 1,
                    )
                    self.assertEqual(
                        len(after_retry["challenges"]), 1
                    )
                    self.assertEqual(
                        after_retry["challenges"][0][0],
                        retry_challenge_id,
                    )
                    self.assertEqual(after_retry["proofs_issued"], 1)
                    self.assertEqual(
                        after_retry["effects"],
                        (("registration.start", 1),),
                    )
                    self.assertEqual(
                        after_retry["abuse"],
                        ((server.context_ref, T0, 2),),
                    )
                    expected_file = (
                        f"{retry_challenge_id} {retry_proof}\n"
                    )
                    if fail_after_write:
                        expected_file = (
                            f"{failed_challenge_id} {failed_proof}\n"
                            + expected_file
                        )
                    self.assertEqual(
                        backing.read_text(encoding="ascii"),
                        expected_file,
                    )
                    self.assertNotIn(
                        retry_proof, retry_response.body.decode("utf-8")
                    )
                    self.assertNotIn(
                        retry_proof, repr(retry_response.headers)
                    )
                    self.assertNotIn(retry_proof, repr(server.logs))

                    failed_exchange = self.assert_admitted_refusal(
                        lambda: self.post(
                            EXCHANGE_PATH,
                            body={
                                "challenge_id": retry_challenge_id,
                                "proof": failed_proof,
                            },
                        ),
                        403,
                        operation="identity.exchange",
                    )
                    self.assertNotIn(
                        failed_proof,
                        failed_exchange.body.decode("utf-8"),
                    )
                    self.assertNotIn(
                        failed_proof, repr(failed_exchange.headers)
                    )
                    self.assertNotIn(failed_proof, repr(server.logs))
                    after_failed_exchange = server.snapshot()
                    self.assertIsNone(
                        after_failed_exchange["challenges"][0][6]
                    )
                    self.assertFalse(after_failed_exchange["accounts"])
                    self.assertFalse(after_failed_exchange["sessions"])
                    self.assertEqual(
                        after_failed_exchange["proofs_issued"], 1
                    )

                    accepted = self.post(
                        EXCHANGE_PATH,
                        body={
                            "challenge_id": retry_challenge_id,
                            "proof": retry_proof,
                        },
                    )
                    self.assertEqual(accepted.status, 201)
                    self.assert_identity_headers(
                        accepted,
                        "application/json",
                        has_cookie=False,
                    )
                    accepted_body = accepted.json()
                    self.assertEqual(
                        set(accepted_body),
                        {
                            "account_id",
                            "session_id",
                            "access_token",
                            "expires_at",
                        },
                    )
                    access_token = accepted_body["access_token"]
                    self.assertNotIn(
                        retry_proof, accepted.body.decode("utf-8")
                    )
                    self.assertNotIn(
                        retry_proof, repr(accepted.headers)
                    )
                    self.assertNotIn(retry_proof, repr(server.logs))
                    self.assertNotIn(access_token, repr(server.logs))
                    final = server.snapshot()
                    self.assertEqual(
                        final["credentials_issued"],
                        after_retry["credentials_issued"] + 1,
                    )
                    self.assertEqual(len(final["accounts"]), 1)
                    self.assertEqual(len(final["sessions"]), 1)
                    self.assertEqual(final["challenges"][0][6], T0)
                    self.assertEqual(
                        final["effects"],
                        (
                            ("identity.exchange", 1),
                            ("registration.start", 1),
                        ),
                    )
                    if fail_after_write:
                        self.assertEqual(
                            backing.read_text(encoding="ascii"),
                            expected_file,
                        )
                    else:
                        self.assertEqual(
                            backing.read_text(encoding="ascii"),
                            (
                                f"{retry_challenge_id} "
                                f"{retry_proof}\n"
                            ),
                        )
                    server.stop()
                    self.assertTrue(writer.closed)

    def test_cli_server_startup_request_sigterm_and_cleanup(self):
        server_path = Path(__file__).resolve().with_name("server.py")
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            port_file = tmp_path / "port"
            proof_file = tmp_path / "proofs.txt"
            process = subprocess.Popen(
                [
                    sys.executable,
                    "-B",
                    str(server_path),
                    "--port-file",
                    str(port_file),
                    "--lifetime",
                    "300",
                    "--proof-file",
                    str(proof_file),
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            try:
                deadline = time.monotonic() + 5
                port = None
                while time.monotonic() < deadline:
                    if process.poll() is not None:
                        out, err = process.communicate(timeout=1)
                        self.fail(
                            "server exited early "
                            f"rc={process.returncode} out={out!r} err={err!r}"
                        )
                    if port_file.exists():
                        text = port_file.read_text(encoding="ascii")
                        if text.strip():
                            self.assertTrue(text.strip().isdigit())
                            port = int(text.strip())
                            break
                    time.sleep(0.02)
                self.assertIsNotNone(port, "port file not written")
                self.assertTrue(1 <= port <= 65535)
                probe_response = self.http_request(
                    "GET", "/probe", port=port
                )
                self.assertEqual(probe_response.status, 200)
                probe_html = probe_response.body.decode("utf-8")
                context_token = re.search(
                    r'<meta name="lumio-context-token" content="([^"]+)">',
                    probe_html,
                ).group(1)
                csrf_token = re.search(
                    r'<meta name="lumio-csrf-token" content="([^"]+)">',
                    probe_html,
                ).group(1)
                before = time.time()
                start_response = self.http_request(
                    "POST",
                    GUEST_PATH,
                    {
                        "Origin": f"http://127.0.0.1:{port}",
                        "X-Lumio-Context": context_token,
                        "Idempotency-Key": IDEMPOTENCY_KEY,
                        "Content-Type": "application/json",
                    },
                    b"{}",
                    port=port,
                )
                self.assertEqual(start_response.status, 201)
                self.assert_identity_headers(
                    start_response, "application/json", has_cookie=True
                )
                expires = datetime.fromisoformat(
                    start_response.json()["expires_at"].replace(
                        "Z", "+00:00"
                    )
                )
                self.assertAlmostEqual(
                    expires.timestamp(), before + LIFETIME, delta=10
                )
                name, cookie_value, attrs = self.parse_set_cookie(
                    start_response.header("Set-Cookie")
                )
                self.assertEqual(name, "lumio_guest")
                self.assertEqual(attrs["max-age"], "300")
                self.assertEqual(attrs["path"], "/")
                self.assertNotIn("domain", attrs)
                registration_response = self.http_request(
                    "POST",
                    REGISTRATION_PATH,
                    {
                        "Origin": f"http://127.0.0.1:{port}",
                        "X-Lumio-Context": context_token,
                        "Idempotency-Key": (
                            "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeef"
                        ),
                        "Content-Type": "application/json",
                    },
                    encode_body(
                        {"method": "email", "email": ALICE}
                    ),
                    port=port,
                )
                self.assertEqual(registration_response.status, 202)
                self.assert_identity_headers(
                    registration_response,
                    "application/json",
                    has_cookie=False,
                )
                challenge_id = registration_response.json()["challenge_id"]
                self.assertEqual(str(uuid.UUID(challenge_id)), challenge_id)
                self.assertEqual(
                    stat.S_IMODE(proof_file.stat().st_mode), 0o600
                )
                proof_text = proof_file.read_text(encoding="ascii")
                match = re.fullmatch(
                    r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-"
                    r"[0-9a-f]{4}-[0-9a-f]{12}) "
                    r"(synthetic-proof-[0-9a-f]{64})\n",
                    proof_text,
                )
                self.assertIsNotNone(match)
                self.assertEqual(match.group(1), challenge_id)
                proof = match.group(2)
                self.assertEqual(
                    proof_text, f"{challenge_id} {proof}\n"
                )
                self.assertNotIn(
                    proof, registration_response.body.decode("utf-8")
                )
                self.assertNotIn(
                    proof, repr(registration_response.headers)
                )
                self.assertNotIn(proof, probe_response.body.decode("utf-8"))
                exchange_response = self.http_request(
                    "POST",
                    EXCHANGE_PATH,
                    {
                        "Origin": f"http://127.0.0.1:{port}",
                        "X-Lumio-Context": context_token,
                        "Idempotency-Key": (
                            "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeed"
                        ),
                        "Content-Type": "application/json",
                    },
                    encode_body(
                        {"challenge_id": challenge_id, "proof": proof}
                    ),
                    port=port,
                )
                self.assertEqual(exchange_response.status, 201)
                self.assert_identity_headers(
                    exchange_response,
                    "application/json",
                    has_cookie=False,
                )
                self.assertNotIn(
                    proof, exchange_response.body.decode("utf-8")
                )
                self.assertNotIn(proof, repr(exchange_response.headers))
                probe_after = self.http_request(
                    "GET", "/probe", port=port
                )
                self.assertEqual(probe_after.status, 200)
                self.assertNotIn(
                    proof, probe_after.body.decode("utf-8")
                )
                self.assertNotIn(proof, repr(probe_after.headers))
                removed = self.http_request(
                    "GET", f"/test/proof/{challenge_id}", port=port
                )
                self.assertEqual(removed.status, 404)
                self.assertEqual(
                    removed.header("Content-Type"),
                    "application/problem+json",
                )
                self.assertEqual(
                    removed.header("Cache-Control"), "no-store"
                )
                self.assertEqual(
                    removed.json()["code"], "not_found"
                )
                self.assertNotIn(
                    proof, removed.body.decode("utf-8")
                )
                self.assertNotIn(proof, repr(removed.headers))
                self.assertEqual(
                    proof_file.read_text(encoding="ascii"), proof_text
                )
                self.assertEqual(
                    sorted(path.name for path in tmp_path.iterdir()),
                    ["port", "proofs.txt"],
                )
                process.send_signal(signal.SIGTERM)
                out, err = process.communicate(timeout=5)
                self.assertEqual(process.returncode, 0)
                self.assertEqual(out, "")
                self.assertEqual(err, "")
                for token in (
                    context_token,
                    csrf_token,
                    cookie_value,
                    proof,
                ):
                    self.assertNotIn(token, out + err)
                with self.assertRaises(OSError):
                    with socket.create_connection(
                        ("127.0.0.1", port), timeout=0.5
                    ):
                        pass
            finally:
                if process.poll() is None:
                    process.kill()
                    process.communicate(timeout=5)
        self.assertFalse(tmp_path.exists())

    def test_cli_rejects_invalid_arguments_and_host_option(self):
        server_path = Path(__file__).resolve().with_name("server.py")
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            port_file = tmp_path / "port"
            target = tmp_path / "target.txt"
            target.write_text("unchanged", encoding="ascii")
            proof_link = tmp_path / "proof-link.txt"
            proof_link.symlink_to(target)
            cases = (
                ("zero", ["--port-file", str(port_file), "--lifetime", "0"]),
                (
                    "negative",
                    ["--port-file", str(port_file), "--lifetime", "-1"],
                ),
                (
                    "oversize",
                    [
                        "--port-file",
                        str(port_file),
                        "--lifetime",
                        str(MAX_LIFETIME + 1),
                    ],
                ),
                (
                    "non-integer",
                    ["--port-file", str(port_file), "--lifetime", "abc"],
                ),
                ("missing-lifetime", ["--port-file", str(port_file)]),
                ("missing-port-file", ["--lifetime", "300"]),
                (
                    "host-option",
                    [
                        "--port-file",
                        str(port_file),
                        "--lifetime",
                        "300",
                        "--host",
                        "0.0.0.0",
                    ],
                ),
                (
                    "empty-port-file",
                    ["--port-file", "", "--lifetime", "300"],
                ),
                (
                    "empty-proof-file",
                    [
                        "--port-file",
                        str(port_file),
                        "--lifetime",
                        "300",
                        "--proof-file",
                        "",
                    ],
                ),
                (
                    "proof-file-symlink",
                    [
                        "--port-file",
                        str(port_file),
                        "--lifetime",
                        "300",
                        "--proof-file",
                        str(proof_link),
                    ],
                ),
                (
                    "proof-file-directory",
                    [
                        "--port-file",
                        str(port_file),
                        "--lifetime",
                        "300",
                        "--proof-file",
                        str(tmp_path),
                    ],
                ),
            )
            for label, args in cases:
                with self.subTest(case=label):
                    result = subprocess.run(
                        [sys.executable, "-B", str(server_path), *args],
                        capture_output=True,
                        text=True,
                        timeout=5,
                    )
                    self.assertNotEqual(result.returncode, 0)
                    self.assertFalse(port_file.exists())
                    self.assertNotIn(
                        "synthetic-", result.stdout + result.stderr
                    )
                    self.assertEqual(
                        target.read_text(encoding="ascii"), "unchanged"
                    )
                    self.assertTrue(proof_link.is_symlink())


class AbuseGuardTests(ProbeFixture):
    def test_abuse_limit_rate_limited_without_effect_and_resets(self):
        clock = Clock(T0)
        server, _server_clock = self.make_server(
            clock=clock, abuse_limit=2, abuse_window=60
        )
        self.server = server
        self.clock = clock
        other_token, other_ref, _other_csrf = (
            server.add_context_for_test()
        )
        self.assertEqual(self.post(GUEST_PATH, body={}).status, 201)
        self.assertEqual(self.post(GUEST_PATH, body={}).status, 201)
        snapshot = server.snapshot()
        self.assertEqual(
            snapshot["abuse"], ((server.context_ref, T0, 2),)
        )
        limited = self.assert_no_change(
            lambda: self.post(GUEST_PATH, body={}),
            429,
            operation="guest.start",
        )
        self.assertEqual(limited.header("Retry-After"), "60")
        self.assert_no_change(
            lambda: self.post(
                REGISTRATION_PATH,
                body={"method": "email", "email": ALICE},
            ),
            429,
            operation="registration.start",
        )
        other_ok = self.post(
            GUEST_PATH, body={}, context=other_token
        )
        self.assertEqual(other_ok.status, 201)
        self.assertIn(
            (other_ref, T0, 1), server.snapshot()["abuse"]
        )
        self.clock.advance(59)
        before = server.snapshot()
        still_limited = self.post(GUEST_PATH, body={})
        self.assert_problem(
            still_limited, 429, operation="guest.start"
        )
        self.assertEqual(still_limited.header("Retry-After"), "1")
        self.assertEqual(server.snapshot(), before)
        self.clock.advance(1)
        reset_ok = self.post(GUEST_PATH, body={})
        self.assertEqual(reset_ok.status, 201)
        self.assert_identity_headers(
            reset_ok, "application/json", has_cookie=True
        )
        final = server.snapshot()
        self.assertIn((server.context_ref, T0 + 60, 1), final["abuse"])
        self.assertEqual(dict(final["effects"])["guest.start"], 4)

    def test_failed_attempts_consume_quota_and_exhausted_context_is_indistinguishable(
        self,
    ):
        clock = Clock(T0)
        server, _server_clock = self.make_server(
            clock=clock, abuse_limit=2, abuse_window=60
        )
        self.server = server
        self.clock = clock
        other_token, other_ref, _other_csrf = (
            server.add_context_for_test()
        )
        other_id, other_proof = server.seed_challenge_for_test(
            purpose="registration",
            context_ref=other_ref,
            subject=ALICE,
        )
        other_exchange = self.post(
            EXCHANGE_PATH,
            body={"challenge_id": other_id, "proof": other_proof},
            context=other_token,
        )
        self.assertEqual(other_exchange.status, 201)
        alice_account_id = other_exchange.json()["account_id"]
        bob_id, bob_proof = server.seed_challenge_for_test(
            purpose="registration", subject=BOB
        )
        alice_id, alice_proof = server.seed_challenge_for_test(
            purpose="registration", subject=ALICE
        )
        baseline = server.snapshot()
        self.assertEqual(len(baseline["accounts"]), 1)
        self.assertEqual(
            baseline["abuse"], ((other_ref, T0, 1),)
        )

        self.assert_admitted_refusal(
            lambda: self.post(
                EXCHANGE_PATH,
                body={
                    "challenge_id": bob_id,
                    "proof": "invalid-proof-1",
                },
            ),
            403,
            operation="identity.exchange",
        )
        self.assert_admitted_refusal(
            lambda: self.post(
                EXCHANGE_PATH,
                body={
                    "challenge_id": bob_id,
                    "proof": "invalid-proof-2",
                },
            ),
            403,
            operation="identity.exchange",
        )
        after_failures = server.snapshot()
        expected_exhausted_abuse = tuple(
            sorted(
                (
                    (server.context_ref, T0, 2),
                    (other_ref, T0, 1),
                )
            )
        )
        self.assertEqual(
            after_failures["abuse"], expected_exhausted_abuse
        )
        self.assertEqual(
            {
                key: value
                for key, value in after_failures.items()
                if key != "abuse"
            },
            {
                key: value
                for key, value in baseline.items()
                if key != "abuse"
            },
        )

        exhausted_cases = (
            (
                "invalid-proof",
                lambda: self.post(
                    EXCHANGE_PATH,
                    body={
                        "challenge_id": bob_id,
                        "proof": "invalid-proof-3",
                    },
                ),
            ),
            (
                "correct-proof",
                lambda: self.post(
                    EXCHANGE_PATH,
                    body={
                        "challenge_id": bob_id,
                        "proof": bob_proof,
                    },
                ),
            ),
            (
                "would-conflict",
                lambda: self.post(
                    EXCHANGE_PATH,
                    body={
                        "challenge_id": alice_id,
                        "proof": alice_proof,
                    },
                ),
            ),
        )
        exhausted_responses = []
        for label, call in exhausted_cases:
            with self.subTest(case=label):
                before = server.snapshot()
                response = call()
                self.assert_problem(
                    response, 429, operation="identity.exchange"
                )
                self.assertEqual(server.snapshot(), before)
                self.assertEqual(response.header("Retry-After"), "60")
                exhausted_responses.append(response)
        signatures = {
            (
                response.status,
                response.header("Cache-Control"),
                response.header("Content-Type"),
                response.header("Retry-After"),
                response.json()["code"],
                response.json()["message"],
            )
            for response in exhausted_responses
        }
        self.assertEqual(len(signatures), 1)
        for response in exhausted_responses:
            for secret in (bob_proof, alice_proof):
                self.assertNotIn(
                    secret, response.body.decode("utf-8")
                )
                self.assertNotIn(secret, repr(response.headers))
        exhausted_snapshot = server.snapshot()
        self.assertEqual(
            exhausted_snapshot["abuse"], expected_exhausted_abuse
        )
        self.assertEqual(
            {
                key: value
                for key, value in exhausted_snapshot.items()
                if key != "abuse"
            },
            {
                key: value
                for key, value in baseline.items()
                if key != "abuse"
            },
        )
        rows = {
            row[0]: row
            for row in exhausted_snapshot["challenges"]
        }
        self.assertIsNone(rows[bob_id][6])
        self.assertIsNone(rows[alice_id][6])

        self.clock.advance(60)
        accepted = self.post(
            EXCHANGE_PATH,
            body={
                "challenge_id": bob_id,
                "proof": bob_proof,
            },
        )
        self.assertEqual(accepted.status, 201)
        self.assert_identity_headers(
            accepted, "application/json", has_cookie=False
        )
        accepted_body = accepted.json()
        self.assertNotEqual(
            accepted_body["account_id"], alice_account_id
        )
        final = server.snapshot()
        self.assertIn((server.context_ref, T0 + 60, 1), final["abuse"])
        self.assertEqual(len(final["accounts"]), 2)
        self.assertEqual(len(final["sessions"]), 2)
        self.assertEqual(
            dict(final["effects"])["identity.exchange"], 2
        )
        rows = {row[0]: row for row in final["challenges"]}
        self.assertEqual(rows[bob_id][6], T0 + 60)
        self.assertIsNone(rows[alice_id][6])

        self.assert_admitted_refusal(
            lambda: self.post(
                EXCHANGE_PATH,
                body={
                    "challenge_id": bob_id,
                    "proof": bob_proof,
                },
            ),
            403,
            operation="identity.exchange",
        )
        after_replay = server.snapshot()
        self.assertEqual(
            after_replay["abuse"],
            tuple(
                sorted(
                    (
                        (server.context_ref, T0 + 60, 2),
                        (other_ref, T0, 1),
                    )
                )
            ),
        )
        self.assertEqual(len(after_replay["accounts"]), 2)
        self.assertEqual(len(after_replay["sessions"]), 2)


class RequestHandlingTests(ProbeFixture):
    def raw_headers(self, **kwargs):
        return list(self.build_headers(**kwargs).items())

    def raw_request_bytes(
        self, path, header_lines, body=b"", content_length=None
    ):
        length = len(body) if content_length is None else content_length
        lines = [
            f"POST {path} HTTP/1.1",
            "Host: 127.0.0.1",
            "Connection: close",
        ]
        lines.extend(f"{name}: {value}" for name, value in header_lines)
        lines.append(f"Content-Length: {length}")
        lines.extend(["", ""])
        return "\r\n".join(lines).encode("iso-8859-1") + body

    def raw_roundtrip(self, payload, timeout=3.0):
        with socket.create_connection(
            ("127.0.0.1", self.server.port), timeout=timeout
        ) as sock:
            sock.settimeout(timeout)
            sock.sendall(payload)
            chunks = []
            while True:
                chunk = sock.recv(65536)
                if not chunk:
                    break
                chunks.append(chunk)
        raw = b"".join(chunks)
        head, separator, body = raw.partition(b"\r\n\r\n")
        self.assertTrue(separator, "incomplete raw response")
        lines = head.decode("iso-8859-1").split("\r\n")
        status = int(lines[0].split(" ", 2)[1])
        headers = []
        for line in lines[1:]:
            name, colon, value = line.partition(":")
            self.assertTrue(colon)
            headers.append((name.strip(), value.strip()))
        return HttpResponse(status, headers, body)

    def test_header_prechecks_reject_before_incomplete_body_read(self):
        cases = (
            (
                "bad-origin",
                self.raw_headers(origin="https://evil.test"),
                403,
            ),
            (
                "missing-origin",
                self.raw_headers(origin=None),
                403,
            ),
            (
                "bad-idempotency",
                self.raw_headers(idempotency="not-a-uuid"),
                400,
            ),
            (
                "bad-content-type",
                self.raw_headers(content_type="text/plain"),
                400,
            ),
        )
        for label, headers, status in cases:
            with self.subTest(case=label):
                before = self.server.snapshot()
                payload = self.raw_request_bytes(
                    GUEST_PATH, headers, content_length=1_000_000
                )
                started = time.monotonic()
                response = self.raw_roundtrip(payload, timeout=2.0)
                elapsed = time.monotonic() - started
                self.assertLess(elapsed, 1.0)
                self.assert_problem(
                    response, status, operation="guest.start"
                )
                self.assertEqual(self.server.snapshot(), before)

    def test_unsupported_and_oversized_bodies_rejected_without_effect(self):
        before = self.server.snapshot()
        headers = self.raw_headers()
        oversized = self.raw_request_bytes(
            GUEST_PATH, headers, content_length=65537
        )
        started = time.monotonic()
        response = self.raw_roundtrip(oversized, timeout=2.0)
        self.assertLess(time.monotonic() - started, 1.0)
        self.assert_problem(response, 400, operation="guest.start")
        self.assertEqual(self.server.snapshot(), before)

        chunked_headers = headers + [
            ("Transfer-Encoding", "chunked")
        ]
        chunked = self.raw_request_bytes(
            GUEST_PATH, chunked_headers, content_length=0
        )
        started = time.monotonic()
        response = self.raw_roundtrip(chunked, timeout=2.0)
        self.assertLess(time.monotonic() - started, 1.0)
        self.assert_problem(response, 400, operation="guest.start")
        self.assertEqual(self.server.snapshot(), before)

    def test_slow_partial_body_times_out_and_server_continues(self):
        server, clock = self.make_server(socket_timeout=0.3)
        self.server = server
        self.clock = clock
        body = encode_body(
            {"method": "email", "email": ALICE}
        )
        headers = self.raw_headers()
        payload = self.raw_request_bytes(
            REGISTRATION_PATH,
            headers,
            body=body[:5],
            content_length=len(body),
        )
        before = server.snapshot()
        started = time.monotonic()
        response = self.raw_roundtrip(payload, timeout=3.0)
        elapsed = time.monotonic() - started
        self.assertGreaterEqual(elapsed, 0.2)
        self.assertLess(elapsed, 2.0)
        self.assert_problem(response, 400, operation="registration.start")
        self.assertEqual(server.snapshot(), before)
        accepted = self.post(GUEST_PATH, body={})
        self.assertEqual(accepted.status, 201)
        self.assert_identity_headers(
            accepted, "application/json", has_cookie=True
        )
        snapshot = server.snapshot()
        self.assertFalse(snapshot["challenges"])
        self.assertEqual(snapshot["effects"], (("guest.start", 1),))

    def test_normal_http_client_refusals_with_bodies_receive_responses(self):
        before = self.server.snapshot()
        large_body = encode_body(
            {
                "method": "email",
                "email": "a" * 2000 + "@example.test",
            }
        )
        cases = (
            (
                "malformed-json",
                lambda: self.post(
                    REGISTRATION_PATH, body=b'{"method":"email"'
                ),
                400,
                "registration.start",
            ),
            (
                "wrong-origin-with-body",
                lambda: self.post(
                    GUEST_PATH,
                    body={"extra": True},
                    origin="https://evil.test",
                ),
                403,
                "guest.start",
            ),
            (
                "wrong-content-type-with-body",
                lambda: self.post(
                    REGISTRATION_PATH,
                    body={"method": "email", "email": ALICE},
                    content_type="text/plain",
                ),
                400,
                "registration.start",
            ),
            (
                "large-wrong-content-type",
                lambda: self.post(
                    REGISTRATION_PATH,
                    body=large_body,
                    content_type="text/plain",
                ),
                400,
                "registration.start",
            ),
            (
                "missing-idempotency-with-body",
                lambda: self.post(
                    EXCHANGE_PATH,
                    body={
                        "challenge_id": str(uuid.UUID(int=4)),
                        "proof": "x",
                    },
                    idempotency=None,
                ),
                400,
                "identity.exchange",
            ),
        )
        for label, call, status, operation in cases:
            with self.subTest(case=label):
                response = call()
                self.assert_problem(response, status, operation=operation)
        self.assertEqual(self.server.snapshot(), before)

    def test_authority_guards_revalidated_after_body_read(self):
        class StepClock:
            def __init__(self, values):
                self.values = list(values)
                self.index = 0

            def __call__(self):
                value = self.values[
                    min(self.index, len(self.values) - 1)
                ]
                self.index += 1
                return value

        clock = StepClock([T0, T0, T0, T0 + 1])
        server, _server_clock = self.make_server(
            clock=clock, lifetime=1
        )
        self.server = server
        self.clock = clock
        guest_response = self.post(GUEST_PATH, body={})
        self.assertEqual(guest_response.status, 201)
        _name, cookie, _attrs = self.parse_set_cookie(
            guest_response.header("Set-Cookie")
        )
        self.assertEqual(clock.index, 2)
        self.assert_no_change(
            lambda: self.post(
                REGISTRATION_PATH,
                body={"method": "email", "email": ALICE},
                cookie=self.guest_cookie_header(cookie),
                csrf=self.server.csrf_token,
            ),
            403,
            operation="registration.start",
        )
        self.assertEqual(clock.index, 4)
        snapshot = server.snapshot()
        self.assertFalse(snapshot["challenges"])
        self.assertEqual(snapshot["effects"], (("guest.start", 1),))


if __name__ == "__main__":
    unittest.main()
