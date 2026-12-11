# Business acceptance and traceability

Proposed · 2026-12-12 · All tests pending. Sources include the [PRD](../00-project/PRD.md), [HLD](../02-architecture/HLD.md), [commerce rules](../03-domain/COMMERCE.md), and [threat model](../06-security/THREAT_MODEL.md). See [week one](WEEK_01.md) for REQ-01 through 04. Use simulated payments, synthetic accounts, and generated media. Validate the actual provider separately in its sandbox.

| Task | Requirements | Design | Tests |
|---|---|---|---|
| TASK-05 Submission and moderation | REQ-01 / REQ-02 / REQ-05 / REQ-06 / REQ-15 | DES-01/02 | TEST-05 / TEST-06 / TEST-07 / TEST-11 |
| TASK-06 Discovery, library, reports | REQ-07 / REQ-09 / REQ-10 | Catalog, Library, Moderation | TEST-12 |
| TASK-07 Entitlement matrix | REQ-03 / REQ-08 / REQ-16 / REQ-17 | DES-03/05 | TEST-03 / TEST-08 / TEST-13 / TEST-18 / TEST-19 |
| TASK-08 Online orders and points | REQ-12 / REQ-13 | DES-06 | TEST-14 / TEST-15 |
| TASK-09 Earnings and settlement | REQ-14 | DES-07 | TEST-16 |
| TASK-10 Operations and recovery | REQ-04 / REQ-11 | DES-04/06/07 | TEST-04 / TEST-09 / TEST-10 / TEST-17 |

## Submission and discovery

- TEST-11: Require prior approval for ordinary accounts. Trusted creators may skip review but still need complete outputs. Revoke trust, replace footage, and withdraw before publication. Stale jobs must respect current limits. Only authors edit their submissions. Audit privileged operations separately.
- TEST-12: Save titles and progress under two accounts and verify isolation. Block playback from stale results after withdrawal. Trace a report to its revision, handler, and outcome. Hide the reporter from the creator.

## Transaction lifecycle

Start TASK-07 with fixed grants. Integrate after TASK-08 accepts simulated payment events. TASK-09 requires reconcilable order lines. Apply SEC-03 / SEC-06 / SEC-08 / SEC-09 throughout. Authorize payments and settlements separately and redact payment credentials.

- TEST-13: Test missing rights, matching and mismatching tiers, creator subscriptions, individual purchases, collections, points-only access, and overlapping grants. Revoking one source preserves others. Never charge for existing coverage. Withdrawal always blocks access. Submission alone grants no viewer rights.
- TEST-14: A successful return page without provider confirmation issues no grant. Duplicate, reordered, and concurrent status checks fulfill once. Recover after interruption following receipt. Flag amount or currency mismatches. Late success after a refund cannot restore reversed access.
- TEST-15: With funds for one purchase, submit two different requests simultaneously. Balance stays nonnegative. Replaying confirmation creates one debit. Roll back failure between debit and grant. Seeks, switches, renewal, and retries incur no extra charge.
- TEST-16: Generate sales and views for two creators in one period. Never auto-allocate membership revenue. Count multi-creator receipts once. Keep earnings unset until assessed. Check creator isolation, source totals, and unique batches. Duplicate payment records cannot increase settled totals. Post-settlement refunds preserve batches and open manual review.
- TEST-17: Introduce discrepancies in provider, points, and settlement records. Locate sources, flag exceptions, and rerun reconciliation without duplicate payments. Block disputed charges and payouts until missing records are reconciled after restore.
- TEST-18: Permanent rights survive device changes. Test timed access before and at expiry without automatic recharging. Per-view confirmation retries, reconnects, and token refreshes debit once. A new explicit purchase creates another debit.
- TEST-19: Two buyers purchase the same collection under fixed and future-inclusive terms. Only the latter gains access to a new addition through this purchase. Subsequent policy changes preserve historical terms visible on both orders.

## Evidence boundaries

These tests do not establish provider certification, content compliance, security approval, or production readiness. Attach sanitized correlation IDs for provider events, orders, rights, playback, earnings, and settlements. Add provider-specific signature, retry-window, refund, and statement tests before integration.

## Viewing and creator experience

Pending review and execution. Use synthetic titles and isolated channel fixtures. See the [viewing direction](../07-frontend/PRODUCT_DIRECTION.md). The HTML and restricted CSS direction is confirmed. Detailed social actions and isolation controls remain proposed.

| Task | Requirement | Design | Acceptance |
|---|---|---|---|
| TASK-11 Media | REQ-18 | DES-08 | TEST-20: Play short and multi-hour samples in portrait and landscape, including rotated sources. Verify framing, resume, seeking near the end, and no truncation. |
| TASK-12 Access | REQ-19 / REQ-20 | DES-09 | TEST-21: An eligible nonbuyer plays a free title without a debit. A preview ending inside a segment exposes no later material, full keys, or full segments on cold or warm caches. Withdrawal blocks new grants for both. |
| TASK-13 Channels | REQ-21 | DES-10 | TEST-22: Publish and roll back allowed HTML. Verify isolation from account data, navigation, and checkout. Disabling a revision restores the standard channel. |
| TASK-14 Social | REQ-22 | DES-10 | TEST-23: Repeated follows and likes do not inflate counts or create subscriptions. Report and remove a comment. Shared links disclose no credentials and reassess viewer rights. |
| TASK-15 Home | REQ-23 | DES-11 | TEST-24: Open landscape catalog and portrait phone feed. Honor deep links. Rotate mid-play without duplicate playback, charges, or preview reset. Swiping stops the prior item and never purchases the next one. |

## Owner decision acceptance

Proposed and unexecuted. Use [owner decisions](../00-project/SCOPE.md) and [policy design](../02-architecture/POLICIES.md). No real financial transactions, restricted media, or production deletions.

| Task | Requirement | Design | Acceptance |
|---|---|---|---|
| TASK-16 Audience | REQ-24 | DES-12 | TEST-25: Block unrated publication even for trusted accounts. Allow a guest to play an eligible free title and preview. Apply a synthetic country or rating restriction and verify denial across thumbnails, captions, feeds, direct links, checkout, and renewal even for paying users. An unlisted link does not authorize private access. |
| TASK-17 Identity | REQ-25 | DES-13 | TEST-26: Persist a manual language choice across navigation without altering region or currency. Exercise all sign-in options. Across multiple channels, reject a third concurrent stream by default and honor a configured tier limit. |
| TASK-18 Commerce | REQ-26 | DES-15 | TEST-27: Reject an out-of-bounds price. Reconcile a discounted non-USD order against the original quote. Replay top-up, grant, expiry, and tip confirmations without duplication. No tip creates a viewing right or cash balance. Disable renewal where unsupported. |
| TASK-19 Media | REQ-27 | DES-12/14 | TEST-28: Verify quotas, scheduled publication, visibility, 1080p output, one audio track, and selectable WebVTT tracks. Advance a test clock before and after expiry. Protect held sources, retry partial deletion, and verify continued playback and intact release keys after deleting the archived source. |
| TASK-20 Studio | REQ-28 | DES-10/13 | TEST-29: An editor posts text and images but cannot view financial reports without permission. Revoke access and check the next request. Channel analytics remain isolated. Accept permitted styles and reject scripts. |
