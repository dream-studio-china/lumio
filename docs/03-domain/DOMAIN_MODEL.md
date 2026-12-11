# Lumio domain model

Draft · 2026-12-12 · DES-16. Review against the [PRD](../00-project/PRD.md), [owner decisions](../00-project/SCOPE.md), [policies](../02-architecture/POLICIES.md), and [commerce rules](COMMERCE.md). The business requirements are inputs. The aggregate boundaries, names, and consistency rules below are proposals.

## A running example

An editor for channel C publishes episode 4 of series S. A viewer buys a fixed collection containing episodes 1–5. The editor later moves episode 4 to position 2, re-encodes it, and adds episode 6. The viewer retains access to the same five works, resumes the same title, and receives fresh credentials for the new media. Neither the new ordering nor the new media grants episode 6. Withdrawing episode 4 stops playback authorization without erasing the sale.

Four identities make this possible. A **Video** identifies a work, a **Revision** identifies the material reviewed, a **Release** identifies a sealed set of deliverables, and a **Grant** records a specific source of viewing rights. Persist each identity separately.

## DES-16 Module ownership

These are logical modules of one Laravel Go application. Each owns its commands and writes. A module can contain several aggregates. An aggregate is the consistency boundary for a business change. The list does not prescribe a table, process, queue, or deployment per entry.

| Owner | Main records | Commands and invariants |
|---|---|---|
| Identity | Account, LoginIdentity, StaffRole, LocalePreference | Link a verified provider subject to one account. Suspend access across identities. Keep staff authority separate from channel roles. |
| Channels | Channel, ChannelMember, PageRevision | Delegate specific capabilities, revoke membership, publish or roll back a sanitized page. Record actor and target channel. |
| Submission | Submission, Revision, UploadReservation, SourceReference | Reserve quota, pin an immutable source, submit a revision. Replacing the source creates a new revision. |
| Media | ProcessingJob, StepAttempt, AssetSet, ArchiveEntry | Claim and fence work, verify outputs, and expire the exact archived object. Only verified immutable assets qualify for release. |
| Moderation | RatingDecision, ReviewDecision, TrustDecision, Report | Classify a revision, record approval or exemption, investigate reports. Trust never waives classification. |
| Catalog | Video, Release, PublicationSchedule, Series, Episode, Category, Tag | Manage public metadata, ordering, visibility, and the single current release. Suppress withdrawn works immediately at the authority. |
| Community | Follow, Reaction, Comment, Post | Manage social content and channel posts. Applying a moderation outcome cannot confer commercial access. |
| Library | SavedTitle, ViewingProgress | Save and resume by account and video. Keep preview progress distinct from full viewing. |
| Commerce | Collection, CollectionEdition, OfferVersion, Promotion, Order, OrderLine, Subscription | Price, snapshot, and fulfill purchases. Persist promised coverage, attribution, and currency per line. |
| Payments | PaymentAttempt, ProviderEvent, Receipt, Reversal | Verify external facts and reconcile receipts. A browser redirect cannot confirm payment. |
| Points | PointsAccount, CreditLot, LedgerEntry, Tip | Apply atomic postings, expiration, and reversals. Never represent cash as points or infer an author payout. |
| Entitlement | Grant, ViewingPass | Issue or reverse rights by source. Match current scope and validity. Bind each per-view pass to at most one viewing. |
| Playback | Viewing, PlaybackSession, StreamLease | Start or resume a viewing, coordinate concurrency, renew and revoke. A token refresh creates no financial event. |
| Earnings | SalesDetail, PlaybackDetail, Assessment, SettlementBatch, PaymentRecord | Project source facts, record manual assessments and external payments. A projection cannot alter a receipt. |
| Audit | AuditEntry | Record consequential actions with actor, scope, reason, time, and correlation ID. Exclude tokens, keys, and payment credentials. |

Studio and Admin are interfaces to these commands. Discovery, search, dashboards, and operational metrics are read models. A stale projection can suggest an item but cannot authorize it. Key Service owns secret material outside Core. GPU workers provide job results, Edge enforces scoped delivery, and payment providers supply external facts. None may change the published pointer or directly issue business grants.

## Identity, delegation, and attribution

```mermaid
erDiagram
    ACCOUNT ||--o{ LOGIN_IDENTITY : links
    ACCOUNT ||--o{ CHANNEL_MEMBER : holds
    CHANNEL ||--|{ CHANNEL_MEMBER : authorizes
    CHANNEL ||--o{ VIDEO : publishes
    ACCOUNT ||--o{ ORDER : places
    ACCOUNT ||--o{ GRANT : receives
```

A guest session can receive limited delivery credentials for eligible free titles and previews. Purchases, points, and durable library entries require an account. The account owns the playback limit across all its channels. The initial default is two simultaneous streams, configurable by tier. Channel roles do not increase it.

Propose one owner channel per video and at least one accountable owner per channel. A channel editor acts through an explicit membership. A staff intervention records the actual staff actor. Neither gains a viewer grant or becomes a beneficiary by editing. Preserve the sale-time association with each contributing channel and the separately approved payee reference on assessment. A later membership change cannot reassign past receipts.

**Open decision:** with several channels per creator, subscription scope might cover one channel or a creator-wide catalog. Store an explicit scope version on the offer. Until scope is agreed, never infer coverage from administrator overlap. Avoid conflating a channel with a tenant or a legal payee.

## Content, packaging, and sale

```mermaid
erDiagram
    VIDEO ||--o{ REVISION : evolves
    REVISION ||--o{ ASSET_SET : produces
    ASSET_SET ||--o{ RELEASE : supports
    VIDEO ||--o{ RELEASE : publishes
    SERIES ||--o{ EPISODE : orders
    VIDEO ||--o{ EPISODE : appears_as
    COLLECTION ||--o{ COLLECTION_EDITION : versions
    COLLECTION_EDITION ||--o{ EDITION_ITEM : includes
    VIDEO ||--o{ EDITION_ITEM : identifies
```

- A submission is the editable intake workflow for a new or existing video. Freeze each submitted revision with source, declared rights, and review-relevant metadata. A new source cannot inherit approval. Re-encoding an unchanged approved revision may produce a new asset set.
- A release identifies one video, one verified asset set, and its exact approved revision. Check that all three refer to the same work. Full and preview assets have disjoint delivery scopes. Record rendition, audio, and caption references. A release references a key ID only.
- A video has zero or one current release and may have older releases. A new candidate can fail while the previous release stays live. A schedule names its expected revision and prior publication version. It cannot publish whatever happens to be latest.
- An episode is a placement with stable identity and mutable order. Standalone videos require no series. A collection edition is an immutable set of video IDs. The same video can be sold through multiple collections, independent of series placement.
- Fixed purchases reference the edition at purchase. Future-inclusive purchases additionally reference the collection and its versioned inclusion policy. Reconstruct eligible additions from dated membership and publication facts. Treatment of later removals is proposed in [commerce](COMMERCE.md). Global withdrawal always wins.
- Deleting an expired archived original affects its storage reference only. Preserve the revision record, digest, review evidence, release, and commercial references. A replacement work receives a fresh video ID.

## Purchase, rights, and consumption

```mermaid
erDiagram
    ORDER ||--|{ ORDER_LINE : contains
    OFFER_VERSION ||--o{ ORDER_LINE : prices
    ORDER ||--o{ PAYMENT_ATTEMPT : initiates
    PAYMENT_ATTEMPT ||--o{ RECEIPT : records
    RECEIPT ||--o{ REVERSAL : offsets
    ORDER_LINE ||--o{ FULFILLMENT : requires
    FULFILLMENT ||--o{ GRANT : issues
    GRANT ||--o| VIEWING_PASS : limits
    VIEWING_PASS o|--o| VIEWING : binds
    VIEWING ||--o{ PLAYBACK_SESSION : resumes
```

The diagram shows the cash checkout path. A confirmed points spend can also issue a grant directly. A free viewing needs neither an order nor a durable grant. A top-up fulfills through a points credit. Tips never fulfill as grants.

| Concept | Lifetime and identity |
|---|---|
| OfferVersion | Immutable terms for a title, collection, creator plan, membership tier, or points pack. Capture discounts and final price at checkout. |
| OrderLine | One purchased promise. Separate its coverage, duration, and attribution from the route used to pay. Use one settlement currency per order as a proposal. |
| Fulfillment | One intended business effect per line and effect kind. A second receipt for the same obligation enters reconciliation. |
| Subscription | Ongoing billing agreement. A confirmed renewal funds one identified period. Canceling renewal and revoking paid coverage are distinct operations. |
| Grant | One account, source, target, validity interval, and revocation history. Use inclusive start and exclusive end. Permanent access has no scheduled end. |
| ViewingPass | A per-view grant gets one pass. A repeated start with the same viewing ID resumes it. A different viewing ID cannot reuse it. |
| Viewing | One logical watch attempt for a video and mode. Track first frame once. Switching from preview to full requires fresh authorization and separate measurement. |
| PlaybackSession | Short-lived delivery context for a viewing, release, and permitted asset scope. Reconnection can replace it without counting another purchase or play. |
| StreamLease | Expiring concurrency slot for a principal and viewing. Use a generation to reject stale renewal or release attempts. |

A grant can cover several videos. Several grants can cover one video. Evaluate current publication and audience first, then free access and effective rights, then preview or lock. Distinguish unavailable policy data from a genuine denial. A valid alternate grant can sustain renewal after a refund. Record the actual authorization source for each session without double-counting the viewing.

## Operations and state ownership

Read [state transitions and transaction boundaries](TRANSITIONS.md) before defining storage or commands. The [domain review matrix](../specifications/DOMAIN_REVIEW.md) maps requirements to tests and describes decisions needed for the database design. Do not derive generic CRUD updates for publication, debits, grant issuance, or settlement. Expose commands with explicit preconditions and replay behavior.
