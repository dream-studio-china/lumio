"""Offline specification checks. Never import this fixture into production."""
import csv
import unittest
from pathlib import Path

MATRIX = Path(__file__).resolve().parents[2] / 'docs/06-security/ACTIONS.csv'
ROLES = {
    'audience': {'guest', 'account'},
    'personal': {'account'},
    'channel': {'owner', 'editor', 'publisher', 'moderator', 'designer', 'finance', 'analyst'},
    'staff': {'reviewer', 'trust_admin', 'access_admin', 'payment_ops', 'assessor', 'settler', 'auditor'},
    'service': {'worker', 'publisher', 'edge', 'key_service', 'payment_adapter', 'fulfillment', 'archiver'},
}
BASE = {
    'audience': {'active'},
    'personal': {'active'},
    'channel': {'active', 'current_member', 'same_channel'},
    'staff': {'active', 'current_staff', 'mfa'},
    'service': {'authenticated_workload', 'purpose'},
}
CHECKS = set("""
public visible preview capacity coverage session current_scope key_scope self
eligible_offer confirmed uncovered recipient accessible reportable quota editable
draft_scope revision_current reason price_bounds delegable owner_retained sanitized
post_policy aggregate_only financial_projection assigned review_scope independent
evidence assessed frozen payment_proof restricted_fields queue_scope job_binding
manifest object_scope publication_ready delivery_scope verified_event funded
matching_effect due no_hold version_match
""".split())
with MATRIX.open(encoding='utf-8', newline='') as stream:
    ROWS = list(csv.DictReader(stream))
RULES = {row['action']: row for row in ROWS}


def decide(action, realm, role, resource, facts):
    """Each fact represents a server-side check result, never an HTTP input."""
    row = RULES.get(action)
    if not row or (realm, resource) != (row['realm'], row['resource']):
        return 'deny'
    if role not in row['roles'].split('|'):
        return 'deny'
    required = BASE[realm] | set(row['checks'].split())
    if any(facts.get(k) is False for k in required):
        return 'deny'
    if any(facts.get(k) is not True for k in required):
        return 'retry'
    return 'allow'


def audience(action, *, actor=None, visibility='public', invitations=(),
             live=True, market=True, rating=True, free=False, preview=False,
             grants=(), video='V1', now=10, used=0, limit=2):
    """A small reference model using pre-expanded title sets and synthetic times."""
    if visibility not in ('public', 'unlisted', 'private'):
        return 'deny'
    visible = live and market and rating and (
        visibility != 'private' or (actor is not None and actor in invitations))
    covered = free or (actor is not None and any(
        buyer == actor and video in titles and start <= now
        and (end is None or now < end) and not revoked
        for buyer, titles, start, end, revoked in grants))
    facts = dict(active=True, public=visibility == 'public', visible=visible,
                 preview=preview, coverage=covered, capacity=used < limit)
    return decide(action, 'audience', 'account' if actor else 'guest', 'video', facts)


class AuthorizationChecks(unittest.TestCase):
    def test_matrix_contract(self):
        self.assertEqual(len(ROWS), len(RULES))
        self.assertEqual({row['realm'] for row in ROWS}, set(ROLES))
        for row in ROWS:
            self.assertEqual(set(row), {'action', 'realm', 'roles', 'resource', 'checks'})
            self.assertTrue(all(row.values()))
            self.assertTrue(set(row['roles'].split('|')) <= ROLES[row['realm']])
            self.assertTrue(set(row['checks'].split()) <= CHECKS)

    def test_each_role_and_guard(self):
        for action, row in RULES.items():
            realm, target = row['realm'], row['resource']
            required = BASE[realm] | set(row['checks'].split())
            valid = dict.fromkeys(required, True)
            for role in ROLES[realm]:
                with self.subTest(action=action, role=role):
                    result = decide(action, realm, role, target, valid)
                    if role not in row['roles'].split('|'):
                        self.assertEqual(result, 'deny')
                        continue
                    self.assertEqual(result, 'allow')
                    self.assertEqual(decide(action, realm, role, 'other', valid), 'deny')
                    for guard in required:
                        self.assertEqual(decide(action, realm, role, target,
                                                {**valid, guard: False}), 'deny')
                        partial = valid.copy()
                        del partial[guard]
                        self.assertEqual(decide(action, realm, role, target, partial), 'retry')

    def test_independent_role_examples(self):
        all_true = dict.fromkeys(CHECKS.union(*BASE.values()), True)
        cases = [
            ('submission.preview', 'channel', 'editor', 'revision', 'allow'),
            ('earnings.read', 'channel', 'editor', 'channel', 'deny'),
            ('earnings.read', 'channel', 'finance', 'channel', 'allow'),
            ('member.manage', 'channel', 'publisher', 'channel', 'deny'),
            ('publication.schedule', 'channel', 'publisher', 'revision', 'allow'),
            ('release.commit', 'channel', 'publisher', 'revision', 'deny'),
            ('release.commit', 'service', 'publisher', 'revision', 'allow'),
            ('review.decide', 'channel', 'owner', 'revision', 'deny'),
            ('playback.full', 'staff', 'reviewer', 'video', 'deny'),
            ('settlement.record', 'staff', 'assessor', 'batch', 'deny'),
            ('source.read', 'service', 'worker', 'source', 'allow'),
            ('release.commit', 'service', 'worker', 'revision', 'deny'),
            ('key.issue', 'service', 'edge', 'key', 'deny'),
            ('grant.fulfill', 'service', 'payment_adapter', 'line', 'deny'),
            ('undefined.action', 'channel', 'owner', 'video', 'deny'),
        ]
        for action, realm, role, resource, result in cases:
            self.assertEqual(decide(action, realm, role, resource, all_true), result, action)

    def test_required_boundaries(self):
        for action, realm, role, resource, guard in [
            ('order.read', 'personal', 'account', 'order', 'self'),
            ('points.spend', 'personal', 'account', 'wallet', 'uncovered'),
            ('points.tip', 'personal', 'account', 'wallet', 'confirmed'),
            ('earnings.read', 'channel', 'owner', 'channel', 'same_channel'),
            ('page.publish', 'channel', 'designer', 'page', 'current_member'),
            ('review.decide', 'staff', 'reviewer', 'revision', 'mfa'),
            ('settlement.record', 'staff', 'settler', 'batch', 'independent'),
            ('playback.key', 'audience', 'account', 'key', 'current_scope'),
            ('playback.renew', 'audience', 'guest', 'session', 'session'),
            ('source.read', 'service', 'worker', 'source', 'job_binding'),
            ('archive.expire', 'service', 'archiver', 'archive', 'no_hold'),
        ]:
            facts = dict.fromkeys(CHECKS.union(*BASE.values()), True)
            facts[guard] = False
            self.assertEqual(decide(action, realm, role, resource, facts), 'deny', action)
            facts[guard] = None
            self.assertEqual(decide(action, realm, role, resource, facts), 'retry', action)

    def test_visibility_and_price_are_independent(self):
        for visibility in ('public', 'unlisted', 'private'):
            options = dict(visibility=visibility, free=True)
            self.assertEqual(audience('catalog.list', **options),
                             'allow' if visibility == 'public' else 'deny')
            self.assertEqual(audience('playback.full', **options),
                             'deny' if visibility == 'private' else 'allow')
        private = dict(actor='A', visibility='private', invitations={'A'}, preview=True)
        self.assertEqual(audience('playback.preview', **private), 'allow')
        self.assertEqual(audience('playback.full', **private), 'deny')
        self.assertEqual(audience('playback.preview', preview=True), 'allow')
        self.assertEqual(audience('playback.full', preview=True), 'deny')

    def test_grant_scope_and_revocation(self):
        paid = ('A', {'V1'}, 10, 20, False)
        revoked = ('A', {'V1'}, 0, None, True)
        for kwargs, result in [
            ({}, 'allow'), ({'now': 9}, 'deny'), ({'now': 20}, 'deny'),
            ({'video': 'V2'}, 'deny'), ({'actor': 'B'}, 'deny'),
            ({'actor': None}, 'deny'), ({'market': False}, 'deny'),
            ({'rating': False}, 'deny'), ({'live': False}, 'deny'),
            ({'visibility': 'private'}, 'deny'), ({'used': 2}, 'deny'),
            ({'used': 2, 'limit': 3}, 'allow'), ({'grants': [revoked]}, 'deny'),
            ({'grants': [revoked, paid]}, 'allow'),
        ]:
            opts = {'actor': 'A', 'grants': [paid], **kwargs}
            self.assertEqual(audience('playback.full', **opts), result, kwargs)


if __name__ == '__main__':
    print(f'{len(ROWS)} actions across {len(ROLES)} realms', flush=True)
    unittest.main(verbosity=2)
