# Lumio initial release requirements

Draft · 2026-12-12 · Latest owner decisions govern scope. Implementation details and tests remain proposals. See the [historical baseline](../LUMIO_PROJECT_CONTEXT.md).

## Confirmed direction

Lumio is a commercial video-on-demand platform for Latin America. **All registered users may submit videos. Creators can publish free titles or require an applicable grant for full playback. Paid titles may offer configurable previews.** We propose independent permissions so submitting a video requires no viewing purchase. Initial inventory is about 10,000 videos. Actual duration distribution is unknown, so retain [multiple scenarios](../11-budget/CAPACITY.md). These decisions resolve submission access and viewing eligibility in baseline §1.1.

## Journeys and acceptance criteria

| Requirement | User goal | Acceptance |
|---|---|---|
| REQ-05 Registration and submission | Register, sign in, submit footage and metadata | No staff invitation required. Show upload, processing, and review progress for the owner's submissions. Distinguish retry, edit, and support actions. |
| REQ-06 Revisions | Edit title, description, categories, tags, rights declaration, and returned submissions | Keep revision history. Replacing a source leaves the live version intact until approval. Withdrawn content stays inaccessible. |
| REQ-01 / REQ-02 Publication | Inspect processing, review, return, publish, or withdraw | Publish exactly the reviewed revision or one with a valid exemption. Audit actor, reason, and time. Retrying jobs cannot duplicate publication. |
| REQ-07 Discovery | Find videos through categories, tags, search, and details | Allow guests to see eligible public metadata. Exclude unpublished items from public lists. Stale search results cannot authorize withdrawn videos. |
| REQ-03 / REQ-08 Playback | Understand eligibility and play continuously while entitled | Distinguish sign-in, missing or expired rights, concurrency limits, unavailable titles, and service failures. Check direct URLs. After membership expiry, renew only if free access or another valid grant applies. |
| REQ-09 Personal library | Save, remove, and resume titles | Saving twice creates one record. Isolate accounts. History grants no rights. Hide playback after withdrawal. |
| REQ-10 Reports | Submit and resolve complaints | Trace tickets to video, revision, reason, decision, actor, and time. Restrict reporter identity. |
| REQ-04 / REQ-11 Operations | Monitor backlog, quality, cost, and entitlement anomalies | Separate attempts, starts, denial reasons, active viewers, processing count, oldest pending review, and cost estimates. Exclude raw credentials. |

## Commercial and moderation decisions

The owner confirmed these business models. Interaction details remain proposals.

- **Individual purchases are the primary model.** Support titles, collections, points, creator subscriptions, and platform membership tiers. Membership covers explicitly eligible content only.
- REQ-12 Online payment is in scope. Provider pending. Support ordering, payment pending, confirmation, status checks, and exceptions. Display payment and fulfillment separately. Avoid prompting a second purchase while processing.
- REQ-13 Show points balance and debits. Display cost and access scope before explicit confirmation. Support top-ups, grants, expiry, and tips. Refund and conversion rules remain open.
- REQ-14 Record sales and playback details only. Operations determines earnings and settles manually. Reconcile by creator, period, and source. Record payment outcomes and discrepancies. No automatic withdrawals or payouts planned.
- REQ-15 Trusted creators may skip manual pre-review. Others require approval before publication. Audit trust grants and removals. Always enforce media validation, account checks, publication restrictions, reporting, and emergency withdrawal.
- REQ-16 Each video can offer permanent, timed, or per-view access using points. Show cost and duration or count before charging.
- REQ-17 Each collection can include or exclude future additions. Disclose the rule before purchase and preserve it with the order.

## Viewing and creator experience

The owner confirmed the following product direction. Proposed controls and detailed interaction rules are in [discovery and continuous viewing](../07-frontend/PRODUCT_DIRECTION.md).

| ID | Release requirement | Open detail |
|---|---|---|
| REQ-18 | Support portrait and landscape videos, from short clips to long-form works, without a product duration cap. | Operational quotas and measured processing envelopes |
| REQ-19 | Creators can offer complete videos for free. | Guest controls for eligible free viewing |
| REQ-20 | Creators can configure previews of restricted content. | Length and placement. Eligible guests may watch previews. |
| REQ-21 | Support creator channels with customizable HTML pages. | HTML and restricted CSS only. No creator scripts. Review details pending. |
| REQ-22 | Include basic social interaction. | Proposed first set: follow, like, comment, share, and report. Include basic text and image posts. Private messaging and synchronized comments move to phase two. |
| REQ-23 | Landscape web opens a YouTube-style browsing catalog. Portrait phones open a PineDrama-style immersive feed. | Tablet and intermediate layout breakpoints |

## Screens and boundaries

- Prioritize web and mobile web. Home, categories, search, and title details show eligibility and next actions. Show existing grants first, then applicable offers only.
- Signed-in pages include library, rights, submission form, revisions, orders, purchases, subscription expiry, and points ledger. Propose scoped previews for authors of their own drafts. Show assessed amounts and settlement status to creators.
- Limit staff views by permission. Include moderation, reports, rights, job failures, users, audit, offers, creator trust, payment exceptions, assessment, and settlement. Require administrator MFA.
- Provide manual language switching and an extensible set of locales. Separate interface and content languages. Launch countries, operator, enabled categories, and moderation staffing remain open.
- Defer native apps, live streaming, commercial DRM, and complex recommendations. Keep creator channels and basic social features in scope.

## Additional release requirements

The [owner decision register](SCOPE.md) defines the complete scope, conditional items, and deferred features. See [policy design](../02-architecture/POLICIES.md) for proposed behavior.

| Requirement | Outcome | Decisions |
|---|---|---|
| REQ-24 Audience policy | Mandatory classification and country controls for a general video platform. Possible adult content remains conditional. | Q01–06 |
| REQ-25 Language and accounts | Manual multilingual UI, three sign-in options, configurable stream limits, and multiple channels | Q03, Q07–10 |
| REQ-26 Commerce | Multi-currency offers, platform price bounds, points wallet, tips, promotions, and provider-dependent renewal | Q11–16, Q19 |
| REQ-27 Media lifecycle | 1080p, independent expiring archives, multilingual subtitles, scheduling, visibility, and quotas | Q20–23, Q25–27 |
| REQ-28 Creator operations | Creator studio, scoped analytics, shared administration, restricted page styling, and basic posts | Q28–31, Q35 |

## Quality targets

Baseline §9 targets remain untested. For eligible attempts on available titles, measure click to first frame, success ≥99%, P95 ≤3 seconds. Count technical failures. Report expected refusals separately and review false denials. Target involuntary stalls below 1% of playing plus waiting time after startup. Separate pauses, seeks, and recovery. Report sample counts by country, ISP, and device.

Plan for 1,000 sustained average streams. Test a peak of 1,000 first and design for 5,000. Initial database targets are RPO ≤15 minutes and RTO ≤4 hours. Assess keys and media separately.

See [commerce rules](../03-domain/COMMERCE.md). Payment integration and creator settlement require new cost and schedule estimates.
