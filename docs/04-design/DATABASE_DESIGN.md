# PostgreSQL logical design

Draft · 2026-12-12 · DES-18 / DES-19 · [Data dictionary](DATA_DICTIONARY.md) · [Validation](../specifications/DATABASE_REVIEW.md)

Use one PostgreSQL database for durable application state in the modular monolith. Keep media bytes in object storage and cryptographic secrets in Key Service. The [domain model](../03-domain/DOMAIN_MODEL.md) assigns each writer. The [state transitions](../03-domain/TRANSITIONS.md) define command semantics. No physical migration, PostgreSQL release pin, or framework integration is approved.

## DES-18 Relationships and integrity

Diagrams show selected paths. The dictionary lists additional relations and types. Index names below are design identifiers. Use both ends of a composite reference when equality of ownership matters.

### Publication and revision integrity

```mermaid
erDiagram
    channels ||--o{ videos : publishes
    videos ||--o{ submissions : receives
    submissions ||--o{ revisions : freezes
    revisions ||--o{ asset_sets : produces
    revisions ||--o{ rating_decisions : classifies
    revisions ||--o{ review_decisions : reviews
    asset_sets ||--o{ releases : seals
    videos ||--o{ releases : retains
    videos o|--o| releases : selects_current
```

Insert a video without a current release, then revisions, assets, and the release. Switch the pointer last. The nullable composite FK uses ordinary MATCH SIMPLE so a null pointer is valid. The non-null pair must match the same video. This permits a withdrawn work to retain historical releases for audit. Never infer availability from pointer presence alone.

Use composite references for submission ownership, asset provenance, and rating and review evidence. Declare matching parent unique keys, including submissions(video_id, id), processing_jobs(revision_id, id), review_decisions(revision_id, id), and rating_decisions(revision_id, id). A matching revision does not establish an approval. Check the current decision, trust, and publication generation at commit. Never use a cross-table CHECK for a mutable business rule.

### Cash receipts and fulfillment

```mermaid
erDiagram
    orders ||--|{ order_lines : contains
    orders ||--o{ payment_attempts : retries
    payment_attempts ||--o{ receipts : observes
    receipts ||--o{ reversals : offsets
    orders ||--o| funding : selects
    receipts ||--o| funding : funds
    funding ||--o{ fulfillments : authorizes
    order_lines ||--o{ fulfillments : requires
    fulfillments ||--o| grants : issues
```

For ADR-008, start with one confirmed funding receipt per order. Every receipt is retained. Scope external keys by provider and merchant. Enforce that the attempt, receipt, funding row, and fulfilled line all reference the same order. Match amount and currency under the order lock. A duplicate notification, a separate receipt, and a second fulfillment are three different cases. A surplus receipt gets a reconciliation case and no grant. Keep funding immutable after a reversal. Repurchase uses a separate order.

A subscription renewal is a new obligation for one period. A top-up produces one ledger credit instead of a grant. A voucher may reduce a price. If a zero-cost checkout is later supported, specify a dedicated non-cash authorization source before enabling it. Never invent a provider receipt.

### Points, rights, and consumption

```mermaid
erDiagram
    points_accounts ||--o{ ledger_entries : records
    ledger_entries ||--o| credit_lots : creates
    credit_lots ||--o{ lot_allocations : supplies
    ledger_entries ||--o{ lot_allocations : consumes
    ledger_entries ||--o| grants : purchases
    grants ||--o| viewing_passes : limits
    viewing_passes o|--o| viewings : binds
    viewings ||--o{ playback_sessions : resumes
    releases ||--o{ playback_sessions : serves
```

An individual grant comes from exactly one fulfillment or one eligible debit. Both references are nullable and individually unique. Require exactly one non-null source. Validate source kind, account, and offer in the same transaction. A membership grant can cover many titles. Do not enforce uniqueness by account and video across independent sources. Reevaluate grant validity at an explicit instant using start ≤ instant and (end absent or instant < end), excluding revoked grants.

Keep fixed collection editions immutable. Future-inclusive coverage uses the purchased edition plus eligible later editions according to [commerce rules](../03-domain/COMMERCE.md). Reordering a series never changes an edition. Validate the video and audience again for every session. Guests use a scoped principal without a points wallet. Web and native clients must share the same principal for a signed-in account.

### Attribution and settlement

```mermaid
erDiagram
    order_lines ||--o{ line_channels : attributes
    channels ||--o{ line_channels : contributes
    channels ||--o{ assessments : reports
    assessments ||--o{ assessment_evidence : freezes
    assessments ||--o| settlement_items : allocated
    settlement_batches ||--o{ settlement_items : includes
    settlement_batches ||--o| payment_records : reconciles
```

Compute gross sales at line grain before joining contributor associations. Keep view and sales counts separate. Staff assess amounts manually against frozen evidence. Match batch payee, currency, and assessment period before inclusion. Require one confirmed external payment per batch under the initial full-payment assumption. Reversals after payout produce linked review items. Prior evidence and payments remain unchanged.

## DES-19 Transactions and concurrency

Start with READ COMMITTED and explicit serialization on an existing parent row for each contested invariant. A missing child row cannot be locked. Acquire parent locks before reading dependent state, then use a fresh statement to recheck conditions. Constrain writers to the same protocol, including staff commands, scheduled tasks, and repair jobs.

When multiple locks are needed, use this order: command identity, affected accounts or guest principals, channels, videos, offers and promotion counters, orders, receipts, points accounts and lots, grant or pass, viewing and lease, settlement batch and assessments. Sort equal-class IDs consistently. For independent jobs, lock the job before its attempts. Archive deletion locks the archive before holds. Avoid nesting job or archive locks inside checkout. Retry the entire local command after serialization failure or deadlock with a bounded budget and the same operation key. Never repeat a provider charge as a database retry.

| Operation | Serialization and guard | Failure outcome |
|---|---|---|
| Remove owner | Lock channel then recount active owners and validate acting membership. | Reject the removal that would orphan the channel. |
| Reserve upload | Lock quota. Increment reserved bytes only if used plus reserved plus requested fits the limit. Completion and expiry claim the same reservation once. | On excess actual size, reject or atomically extend quota before accepting. |
| Claim work | Use an ordered queue query with FOR UPDATE SKIP LOCKED in a short transaction. Increment the generation and commit before external processing. | Require current generation and unexpired lease at completion. Reclaim abandoned work. |
| Publish or withdraw | Lock channel and video, validate revision evidence, and update where generation equals the observed value. Write the outbox in the same transaction. | Zero affected rows means stale work. Reconcile unreferenced sealed assets. |
| Payment and reversal | Lock order then matched receipt. Deduplicate the event, allocate funding once, and persist pending effects. Recheck unresolved reversals before applying effects. | Hold unmatched reversals for reconciliation. Retain all verified receipts. |
| Points purchase | Lock account, target video and terms, then wallet and selected lots. Check active grants again after serialization. Post the debit, lot allocations, grant or tip, and result together. | Insufficient usable lots, expired quote, or failed grant rolls back all changes. |
| Issue rights from another source | Serialize grant creation and revocation on the same account as points purchases. | A concurrent committed grant visible at the spending decision prevents another charge for covered access. |
| Bind a pass | Lock principal and pass. Bind only where viewing_id is null. On zero rows compare stored viewing ID with requested ID. | Equal means resume. A different ID cannot reuse the pass. |
| Allocate a slot | Under the PostgreSQL option lock the principal, count active unexpired slots, then reuse one expired slot or allocate a free one. Increment generation. | A stale heartbeat must not renew a reassigned slot. External lease option follows DES-17. |
| Settle | Lock batch and assessments in order. Verify assessed, unallocated, matching payee and currency. Freeze before manual transfer. | A duplicate item fails uniqueness. A timeout leaves payment unresolved pending reconciliation. |
| Delete archived original | Lock archive, verify due date, holds, recovery, and dependencies. Persist a deletion claim for the specific version. Coordinate hold requests with that claim. | A hold arriving after irreversible deletion begins needs escalation. Reconcile unknown storage outcomes before retrying. |

Never hold a database transaction across an object operation, external payment, or GPU job. Deduplicate local retries by actor, operation, and key with the request digest. A conflicting payload under a reused key is an error. A lost response can be recovered from the recorded outcome. Use durable events and consumer-specific inbox deduplication. No claim of distributed exactly-once delivery.

See [DES-26](PHYSICAL_HANDOFFS.md) for client 0.2 lock ordering, provenance and replay rules.

## Candidate access paths

Use B-tree indexes unless indicated. Parent primary and unique keys already supply indexes. Verify child-side joins, actual selectivity, and write cost before adding more. Partial predicates use stored state, with current time supplied at query execution.

| ID | Relation and ordered keys | Predicate or workload |
|---|---|---|
| IX01 | channel_members(account_id, channel_id) | revoked_at IS NULL, studio channel switcher |
| IX02 | videos(channel_id, publication_state, id) | Channel inventory. Apply visibility and audience policy before returning results. |
| IX03 | releases(video_id, published_at DESC, id DESC) | History and cursor pagination |
| IX04 | publication_schedules(due_at, id) | state = 'pending' |
| IX05 | processing_jobs(ready_at, id) | state = 'queued' |
| IX06 | step_attempts(lease_until, id) | state IN ('leased','running') |
| IX07 | upload_reservations(expires_at, id) | state = 'reserved' |
| IX08 | archive_entries(delete_after, id) | state = 'verified' AND delete_after IS NOT NULL |
| IX09 | edition_items(video_id, edition_id) | Reverse lookup for collection coverage |
| IX10 | orders(account_id, created_at DESC, id DESC) | Buyer order history |
| IX11 | credit_lots(account_id, expires_at, id) | remaining > 0. Filter expired lots at read time. Lock selected lots in a consistent order. |
| IX12 | grants(account_id, offer_version_id, starts_at) | revoked_at IS NULL. Evaluate expiry and scoped membership at read time. |
| IX13 | playback_sessions(viewing_id, expires_at) | Session recovery and revocation |
| IX14 | viewings(principal_id, created_at DESC, id DESC) | Private history |
| IX15 | assessments(channel_id, currency, period_start, id) | Creator statements |
| IX16 | outbox(ready_at, id) | sent_at IS NULL |
| IX17 | reports(status, created_at, id) | Oldest open report first |
| IX18 | ledger_entries(account_id, created_at DESC, id DESC) | Reconcile account history and find account-specific credits |
| IX19 | receipts(order_id, received_at, id) | Detect surplus receipts and trace funding |
| IX20 | identity_challenges(expires_at, id) | consumed_at IS NULL, bounded expiry sweep |
| IX21 | account_sessions(account_id, generation, id) | revoked_at IS NULL, enumerate a generation for revocation work |
| IX22 | upload_reservations(expires_at, id) | state = 'verifying', reconcile stalled verification separately from IX07 |

For initial search, benchmark a derived catalog document per video and locale with a GIN text index against category and tag filters. Recheck visibility at read time. No initial time partitioning commitment. At 1,000 average active streams, a 30-second heartbeat implies 86.4 million heartbeats per 30 days. Coalesce progress and lease updates. Keep raw segment requests away from OLTP. Evaluate event retention and partitioning against actual ingest, vacuum, and recovery measurements.

## Evidence and review

See [database validation](../specifications/DATABASE_REVIEW.md) for what was tested. PostgreSQL 18 reference pages consulted 2026-12-12: [constraints](https://www.postgresql.org/docs/18/ddl-constraints.html), [isolation](https://www.postgresql.org/docs/18/transaction-iso.html), [locking](https://www.postgresql.org/docs/18/explicit-locking.html), [queue selection](https://www.postgresql.org/docs/18/sql-select.html), and [partial indexes](https://www.postgresql.org/docs/18/indexes-partial.html). The embedded probe uses a different major version. Rerun on the selected native server before accepting implementation decisions.
