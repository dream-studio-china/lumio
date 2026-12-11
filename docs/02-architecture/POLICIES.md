# Policy and lifecycle design

Draft · 2026-12-12 · Proposed implementation of [owner decisions](../00-project/SCOPE.md). These rules extend the [HLD](HLD.md). They do not establish a jurisdiction-specific rating scheme or approve restricted distribution.

## DES-12 Audience, visibility, and access

Keep classification, distribution country, publication state, visibility, price, and viewer eligibility separate. A free title can be private. A public listing can require payment. An unlisted link grants discoverability to its holder, without transferring payment or age eligibility.

| Visibility | Discovery | Direct link |
|---|---|---|
| Public | Eligible audience only | Evaluate audience and playback rules |
| Unlisted | Exclude from search, feed, recommendations, and public channel lists | Evaluate the same rules as public |
| Private | Exclude from public surfaces | Require explicit access before exposing title details or offers |

1. At submission, bind a rating to the revision. Missing or pending ratings prevent release. A trusted creator exemption covers ordinary manual review only. Recheck classification, approval, trust, country policy, and withdrawal at scheduled publication. Store the schedule as an instant with the original time zone for display. Repeated jobs publish once.
2. Before rendering discovery results or direct links, check publication, visibility, country, and rating. Apply the same audience rules to posters, previews, shared metadata, channel features, posts, notifications, and cached responses. Do not reveal restricted titles through counts or fallback images.
3. Offer eligible guests free viewing or a bounded preview with a scoped session. Require authentication for purchases. Check current eligibility before quoting, charging, creating or renewing a session, and issuing a key. Reuse the media authorization boundary in DES-03. Reclassification invalidates stale access under the agreed revocation window.
4. A language preference, payment, link, or membership never proves age or region. If required eligibility evidence is unavailable, withhold restricted material and offers. Never silently select a less restrictive market.

**Proposed launch posture:** keep adult distribution disabled by default. Before enabling a market, document operating entity, applicable classification and age checks, creator and participant age and consent records, rights, moderation staffing, reporting and removal procedures, and distribution and payment provider terms. Obtain market-specific review. Use synthetic metadata only for tests. A general-purpose rating system does not itself satisfy those conditions.

## DES-13 Locale, identity, and channels

Use locale identifiers independently of market, currency, content language, and subtitle choice. Show a language selector before sign-in. Prefer the explicit choice, then saved preference, browser preference, and platform fallback. Persist guest choice locally and account choice in the profile. Never switch language because a video or region changes. Confirm the available launch translations separately.

Use one internal account ID for email, Google, and Apple identities. Require proof of account control before linking sign-in methods. Count streams across channels and devices against the account limit. Define separate anonymous abuse controls.

Model channel membership independently from user accounts, creator subscription, and platform staff access. Each action checks the target channel and permission. Suggest separate permissions for publishing, design, moderation, analytics, financial reports, and membership administration. Inviting an editor must not grant earnings access. Record the acting user and channel. Revocation affects subsequent requests. Keep creator analytics scoped and show pending earnings until assessed.

The studio manages videos, subtitle tracks, schedules, HTML revisions, basic text/image posts, and analytics. Apply the channel isolation rules to restricted CSS and assets. Do not run creator JavaScript. Moderate posts and images separately from the creator's trusted video status.

## DES-14 Publication assets and retention

Ingest using account and tier quota reservations. Generate up to 1080p in the source orientation, one initial audio track, and language-tagged WebVTT tracks. Version subtitle files with the publication. Apply audience and preview boundaries to captions and omit cues outside preview time. Do not assume future 4K remastering is possible after deleting the source.

| Event | Proposed action |
|---|---|
| Archive confirmed | Verify checksum in independent private storage. Record source version, archive time, policy version, and deletion deadline. Proposed clock start is successful archive verification. |
| Deadline reached | Recheck the exact version, deadline, processing dependencies, recovery readiness, and any active hold. Queue automatic deletion only when eligible. |
| Blocked or missing policy | Mark pending review, alert operations, and retry after resolution. Never infer a zero-day lifetime. |
| Delete and reconcile | Delete the targeted archived original, reconcile versions and replicas, record evidence, and retry partial failures idempotently. Track backup expiry separately. Preserve release objects, captions, keys, entitlements, and audit history. |

The owner requires automatic expiry. The retention period, any exceptions, and the backup aging schedule require configuration before enabling deletion. Restoring a backup must not silently recreate expired originals. Re-encoding after expiry may require a new upload.

## DES-15 Commerce and future boundaries

See [commerce](../03-domain/COMMERCE.md) for monetary and points rules. Keep checkout independent of advertising, partnership commissions, and streaming protocols. Design reusable application operations for browser and future native clients. Keep one platform deployment as a planning assumption. Revisit tenant isolation before onboarding independent operators.
