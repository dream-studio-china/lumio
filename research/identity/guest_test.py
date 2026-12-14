"""TEST-50 guest lifecycle model. Synthetic, offline, and never used in production.

This covers the TASK-29 guest boundary in docs/04-design/API_DESIGN.md and the
entry/audience guards in docs/06-security/ACTIONS.csv. Integer ticks drive an
explicit test clock; successful expiry is rendered as UTC RFC 3339 like
registration_test.py. Expiry is an exclusive deadline per
docs/04-design/PHYSICAL_HANDOFFS.md.

Transport is deliberately absent. No real cookie or token value is created or
asserted. Set-Cookie, Secure, HttpOnly, SameSite, CSRF, origin, redaction,
provider, network, randomness, and persistence behavior remain unmodeled.
"""
import csv
import unittest
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

MATRIX = Path(__file__).resolve().parents[2] / 'docs/06-security/ACTIONS.csv'
with MATRIX.open(encoding='utf-8', newline='') as stream:
    RULES = {row['action']: row for row in csv.DictReader(stream)}

GUEST = 'guest'
ACCOUNT_REALMS = frozenset({'personal', 'channel', 'staff'})
GUEST_ACTIONS = frozenset(
    action for action, row in RULES.items() if GUEST in row['roles'].split('|'))
ENTRY_GUARDS = ('request_bound', 'abuse_limits', 'guest_policy')
PASS_ENTRY = dict.fromkeys(ENTRY_GUARDS, True)
T0 = 1_700_000_000  # synthetic UTC clock, matching registration_test.py
GUEST_LIFETIME = 300  # fixture value, not product policy


def rfc3339(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat().replace(
        '+00:00', 'Z')


class Clock:
    """Explicit deterministic clock measured in synthetic seconds."""

    def __init__(self, now=0):
        self.now = now

    def advance(self, seconds):
        self.now += seconds


class Principal:
    """Resolved identity. A guest has no account or channel authority."""

    def __init__(self, kind, reference, account_id=None, channel_roles=()):
        self.kind = kind
        self.reference = reference
        self.account_id = account_id
        self.channel_roles = tuple(channel_roles)


class Result:
    """Outcome of one synthetic request."""

    def __init__(self, state, status, body=None, handle=None, principal=None):
        self.state = state
        self.status = status
        self.body = body
        self.handle = handle
        self.principal = principal

    @property
    def allowed(self):
        return self.state == 'allowed'


class Guest:
    """Synthetic server-side guest record; reference is not a cookie or token."""

    def __init__(self, reference, expires_at):
        self.reference = reference
        self.expires_at = expires_at
        self.revoked = False


class GuestLifecycle:
    """Small fail-closed model of guest start, resolution, and audience checks."""

    def __init__(self, clock, lifetime=GUEST_LIFETIME):
        if lifetime <= 0:
            raise ValueError('guest lifetime must be positive')
        self.clock = clock
        self.lifetime = lifetime
        self.available = True
        self.effects = Counter()
        self.guests = {}
        self._next = 0

    def snapshot(self):
        """Everything a request could change; a denial must leave it equal."""
        guests = tuple(sorted(
            (reference, guest.expires_at, guest.revoked)
            for reference, guest in self.guests.items()))
        return self._next, guests, tuple(sorted(self.effects.items()))

    def start(self, facts=None):
        """Entry allows a bounded guest session and discloses only its expiry.

        Entry facts are explicit server-side observations. A missing or
        non-boolean fact means the authority could not be evaluated.
        """
        if not self.available:
            return Result('unavailable', 503)
        facts = facts or {}
        for guard in ENTRY_GUARDS:
            observed = facts.get(guard)
            if observed is False:
                return Result('denied', 403)
            if observed is not True:
                return Result('unavailable', 503)
        self._next += 1
        reference = f'guest-{self._next}'
        expires_at = self.clock.now + self.lifetime
        self.guests[reference] = Guest(reference, expires_at)
        self.effects['guest.start'] += 1
        return Result(
            'allowed', 201, {'expires_at': rfc3339(expires_at)}, reference)

    def resolve(self, reference):
        if not self.available:
            return Result('unavailable', 503)
        guest = self.guests.get(reference) if reference else None
        if guest is None or not self._live(guest):
            return Result('unauthenticated', 401)
        return Result(
            'allowed', 200,
            principal=Principal('guest', guest.reference))

    def revoke(self, reference):
        """Test-only server-side invalidation; no endpoint is modeled."""
        guest = self.guests.get(reference)
        if guest is not None:
            guest.revoked = True

    def _live(self, guest):
        # Canonical exclusive deadline: valid only while now < expires_at.
        return not guest.revoked and self.clock.now < guest.expires_at

    def authorize(self, reference, action, facts=None):
        """Resolve the guest, then apply the matrix row's role and guards.

        Facts are server-resolved check results, never client input. For a
        guest, coverage can only represent eligible free access; paid grants
        and account privileges are outside this fixture.
        """
        resolved = self.resolve(reference)
        if not resolved.allowed:
            return resolved
        row = RULES.get(action)
        if row is None:
            return Result('denied', 403)
        if row['realm'] != 'audience':
            if row['realm'] in ACCOUNT_REALMS:
                return Result('unauthenticated', 401)
            return Result('denied', 403)
        if GUEST not in row['roles'].split('|'):
            return Result('denied', 403)
        facts = facts or {}
        for guard in row['checks'].split():
            if facts.get(guard) is False:
                return Result('denied', 403)
            if facts.get(guard) is not True:
                return Result('unavailable', 503)
        return Result('allowed', 200, principal=resolved.principal)

    def attempt(self, reference, action, facts=None):
        """Apply a synthetic local effect only after an explicit allow."""
        result = self.authorize(reference, action, facts)
        if result.allowed:
            self.effects[action] += 1
        return result


class GuestLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock(T0)
        self.identity = GuestLifecycle(self.clock)

    def issue(self):
        started = self.identity.start(PASS_ENTRY)
        self.assertEqual((started.state, started.status), ('allowed', 201))
        self.assertIsNotNone(started.handle)
        return started.handle

    @staticmethod
    def guards(action):
        return dict.fromkeys(RULES[action]['checks'].split(), True)

    def assert_no_change(self, request, state, status=None):
        before = self.identity.snapshot()
        result = request()
        self.assertEqual(result.state, state)
        if status is not None:
            self.assertEqual(result.status, status)
        self.assertFalse(result.allowed)
        self.assertEqual(self.identity.snapshot(), before)
        return result

    def test_start_is_bounded_and_credential_free(self):
        with self.assertRaises(ValueError):
            GuestLifecycle(self.clock, lifetime=0)
        started = self.identity.start(PASS_ENTRY)
        self.assertEqual((started.state, started.status), ('allowed', 201))
        self.assertEqual(
            started.body,
            {'expires_at': rfc3339(T0 + GUEST_LIFETIME)})
        self.assertRegex(started.handle, r'^guest-\d+$')
        principal = self.identity.resolve(started.handle).principal
        self.assertEqual(principal.kind, GUEST)
        self.assertIsNone(principal.account_id)
        self.assertEqual(principal.channel_roles, ())
        self.assertEqual(self.identity.effects['guest.start'], 1)

    def test_start_requires_explicit_entry_facts(self):
        for guard in ENTRY_GUARDS:
            facts = dict(PASS_ENTRY)
            del facts[guard]
            with self.subTest(guard=guard, omitted=True):
                self.assert_no_change(
                    lambda facts=facts: self.identity.start(facts),
                    'unavailable', 503)
            with self.subTest(guard=guard, denied=True):
                self.assert_no_change(
                    lambda guard=guard: self.identity.start(
                        {**PASS_ENTRY, guard: False}),
                    'denied')
        self.assert_no_change(self.identity.start, 'unavailable', 503)
        self.assertEqual(self.issue(), 'guest-1')
        self.assertEqual(self.identity.effects['guest.start'], 1)

    def test_exclusive_expiry_boundary(self):
        handle = self.issue()
        facts = self.guards('playback.renew')
        self.clock.advance(299)
        self.assertTrue(self.identity.attempt(handle, 'playback.renew', facts).allowed)
        self.clock.advance(1)
        self.assertEqual(self.identity.resolve(handle).state, 'unauthenticated')
        self.assert_no_change(
            lambda: self.identity.attempt(handle, 'playback.renew', facts),
            'unauthenticated', 401)
        self.clock.advance(1)
        self.assert_no_change(
            lambda: self.identity.attempt(handle, 'playback.renew', facts),
            'unauthenticated', 401)
        self.assertEqual(self.identity.effects['playback.renew'], 1)

    def test_missing_and_revoked_sessions_are_indistinguishable(self):
        facts = self.guards('catalog.list')
        missing = self.assert_no_change(
            lambda: self.identity.attempt(None, 'catalog.list', facts),
            'unauthenticated', 401)
        unknown = self.assert_no_change(
            lambda: self.identity.attempt('guest-404', 'catalog.list', facts),
            'unauthenticated', 401)
        handle = self.issue()
        self.assertTrue(self.identity.attempt(handle, 'catalog.list', facts).allowed)
        self.identity.revoke(handle)
        revoked = self.identity.resolve(handle)
        self.assertEqual((revoked.state, revoked.status), ('unauthenticated', 401))
        self.assertEqual(
            (missing.state, missing.status, missing.body, missing.principal),
            (unknown.state, unknown.status, unknown.body, unknown.principal))
        self.assertEqual(
            (missing.state, missing.status, missing.body, missing.principal),
            (revoked.state, revoked.status, revoked.body, revoked.principal))
        self.assert_no_change(
            lambda: self.identity.attempt(handle, 'catalog.list', facts),
            'unauthenticated', 401)
        self.assertEqual(self.identity.effects['catalog.list'], 1)

    def test_authority_outage_is_retryable_without_change(self):
        handle = self.issue()
        facts = self.guards('playback.preview')
        before = self.identity.snapshot()
        self.identity.available = False
        self.assert_no_change(
            lambda: self.identity.attempt(handle, 'playback.preview', facts),
            'unavailable', 503)
        self.assert_no_change(self.identity.start, 'unavailable', 503)
        self.assertEqual(self.identity.snapshot(), before)
        self.identity.available = True
        self.assertTrue(self.identity.attempt(handle, 'playback.preview', facts).allowed)

    def test_missing_authority_fact_retries_without_change(self):
        handle = self.issue()
        facts = self.guards('playback.key')
        del facts['key_scope']
        self.assert_no_change(
            lambda: self.identity.attempt(handle, 'playback.key', facts),
            'unavailable', 503)

    def test_guest_can_use_permitted_audience_actions(self):
        handle = self.issue()
        for action in sorted(GUEST_ACTIONS):
            with self.subTest(action=action):
                result = self.identity.attempt(handle, action, self.guards(action))
                self.assertEqual((result.state, result.status), ('allowed', 200))
                self.assertEqual(result.principal.kind, GUEST)
                self.assertEqual(self.identity.effects[action], 1)

    def test_guest_has_no_account_realm_authority(self):
        handle = self.issue()
        guest_rows = [row for row in RULES.values() if GUEST in row['roles'].split('|')]
        self.assertTrue(guest_rows)
        self.assertEqual({row['realm'] for row in guest_rows}, {'audience'})
        account_rows = [row for row in RULES.values() if row['realm'] in ACCOUNT_REALMS]
        self.assertTrue(account_rows)
        self.assertFalse(any(
            GUEST in row['roles'].split('|') for row in account_rows))
        # All matrix facts true cannot grant a guest an account-realm action,
        # including TEST-50's studio (submission.create) and checkout.
        all_facts = {guard: True for row in RULES.values()
                     for guard in row['checks'].split()}
        for row in account_rows:
            with self.subTest(action=row['action']):
                self.assert_no_change(
                    lambda action=row['action']: self.identity.attempt(
                        handle, action, all_facts),
                    'unauthenticated', 401)

    def test_unknown_action_defaults_to_deny(self):
        handle = self.issue()
        self.assert_no_change(
            lambda: self.identity.attempt(handle, 'undefined.action', {}),
            'denied')

    def test_denial_after_success_leaves_effects_unchanged(self):
        handle = self.issue()
        facts = self.guards('catalog.list')
        self.assertTrue(self.identity.attempt(handle, 'catalog.list', facts).allowed)
        self.assertEqual(self.identity.effects['catalog.list'], 1)
        self.assert_no_change(
            lambda: self.identity.attempt(
                handle, 'catalog.list', {**facts, 'visible': False}),
            'denied')
        self.assertEqual(self.identity.effects['catalog.list'], 1)
        self.assert_no_change(
            lambda: self.identity.attempt(handle, 'checkout.confirm', {}),
            'unauthenticated', 401)
        self.assertEqual(self.identity.effects['catalog.list'], 1)


if __name__ == '__main__':
    print(f'{len(GUEST_ACTIONS)} guest audience actions; '
          f'{len(RULES)} matrix actions', flush=True)
    unittest.main(verbosity=2)
