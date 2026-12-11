# State transitions and transaction boundaries

Draft · 2026-12-12 · DES-17. Companion to the [domain model](DOMAIN_MODEL.md). These are logical commands and facts. Transport, framework APIs, locking primitives, and schemas remain open.

## Independent lifecycles

| Owner and record | Normal path | Rejection, recovery, and terminal behavior |
|---|---|---|
| Submission revision | Draft → Submitted → Frozen | Return or reject with reason. Corrections create a successor. Keep the prior decision. |
| Media attempt | Queued → Leased → Running → Verified | Timeout or retryable failure creates another attempt with a higher lease generation. Stop after the retry budget. Never accept a stale completion. |
| Review | Pending → Approved or Exempt | Returned, rejected, or revoked decisions do not permit publication. Classification is required on both successful paths. |
| Publication | Unpublished → Live → Withdrawn | A replacement switches Live to Live with a new pointer. Reinstatement requires a fresh authorized command. Failed candidates leave the pointer intact. |
| Schedule | Pending → Executed | Superseded, canceled, or blocked schedules cannot publish. An old scheduled event cannot undo withdrawal. |
| Archived source | Verified → Due → Deleting → Deleted | Holds or unresolved dependencies defer deletion. Reconcile partial results using the exact source version. Retain a deletion record. |
| Payment attempt | Created → Pending → Confirmed | A failed or canceled attempt may be followed by a new attempt. An unknown outcome requires provider reconciliation. Track reversals separately. |
| Fulfillment | Pending → Applied | Retry transient failure. Quarantine discrepancies. Record compensation as a linked effect instead of rewriting the original. |
| Viewing pass | Issued → Bound → Closed | Reconnect only to the bound viewing during the allowed window. Revocation stops reuse. Startup compensation requires reconciliation. |
| Stream lease | Reserved → Active → Released | Expiry frees abandoned capacity. Renewal replaces the deadline only for the current generation. |
| Assessment | Pending → Assessed → Included in batch | An unset amount differs from an assessed zero. Freeze the evidence cutoff. Later corrections reference the original. |
| Settlement batch | Draft → Frozen → Payment pending → Paid | An uncertain external payment stays pending until reconciled. Never send it again based only on a timeout. |

Keep processing, approval, scheduling, and availability independent. A verified encoding does not imply approval. A confirmed receipt does not imply delivery. Grant validity is derived from current time, source, and revocation rather than a scheduled status update.

## Local guarantees and external work

Every consequential command has an actor, target, correlation ID, and stable operation identity. Scope idempotency to the actor and operation. Repeated identical requests return the prior outcome. Reject reuse with conflicting terms. Record successful changes and required audit evidence in the same local transaction. Never hold a database transaction open during network or media operations.

| Command | Preconditions and atomic local effect | External work and replay |
|---|---|---|
| ReserveUpload | Check account and channel permission, reserve remaining quota once, bind expected object and deadline. | Issue scoped upload access. Expiry and completion compete for the same reservation. Account for actual bytes before acceptance. |
| PublishRevision | Recheck current actor permission, revision, rating, review or trust, expected pointer, schedule, withdrawal generation, and verified sealed assets. Commit release pointer and durable event together. | Seal before commit. Reconcile orphans after failed commit. Search applies only newer publication generations. |
| WithdrawVideo | Bump publication generation, disable delivery and pending schedules, record cause and durable notice. | Deny new grants, renewals, and keys. Propagate to Edge and lists. Measure residual token lifetime. |
| ConfirmReceipt | Deduplicate provider event and receipt independently. Check order, currency, amount, earlier reversals, and outstanding obligation. Record receipt and create fulfillment work once. | Query ambiguous outcomes outside the transaction. Extra receipts remain visible for reconciliation. |
| ApplyFulfillment | For each line and effect, recheck reversals and issue the intended grant or credit exactly once with completion. | If delivery fails, retry the same effect. Never ask the customer to pay again for a pending delivery. |
| SpendPoints | Serialize account spending, recheck current access, quote, eligible lots and balance. Commit allocations, debit, and grant or tip together. | Return the same result after a lost response. A tip has no viewing effect. |
| ReverseReceipt | Record the unique reversal and match the funding receipt and suppress pending delivery or revoke only affected grants. Reversing a surplus receipt leaves the funded grant intact. Preserve overlapping rights. | Unmatched reversals block late fulfillment until resolved. Route partial refunds and spent credits to review pending policy. |
| RecordSettlement | Verify operator permission, frozen batch, amount, currency, and external payment reference. Record manual payment once. | External transfer is manual. Reconcile uncertain transfers. Late refunds create review items only. |

Use an outbox or equivalent durable delivery for post-commit work. Proposed facts include VideoPublished, VideoWithdrawn, ReceiptConfirmed, GrantRevoked, and AssessmentFrozen. Include event ID, aggregate ID, aggregate version, occurred time, schema version, and correlation ID. Exclude keys, raw credentials, and payment instrument details. Consumers deduplicate by event ID. For ordered projections, reject older snapshots and reload authoritative state on gaps in incremental events. Never discard a distinct receipt because its timestamp is older.

## Starting a per-view session

1. Validate audience and release, then resolve a free or existing right. A missing right can produce a quote. A playback request cannot silently spend points.
2. After explicit confirmation, debit and issue the unbound pass in one local transaction. If the client loses the response, replay the confirmation to retrieve that pass.
3. Reserve a short-lived slot for the account and viewing. A full account leaves the pass unbound. Return the concurrency error without another debit.
4. Recheck eligibility and conditionally bind the pass to one viewing in durable storage. A competing viewing loses and releases its own slot. If a process exits between reservation and binding, expire the unused reservation.
5. Activate the matching lease before issuing credentials. If activation or issuance fails after binding, retry the same viewing and reacquire capacity as necessary. Never issue credentials when slot ownership is uncertain. Reconcile abandoned passes under the pending compensation policy.
6. Heartbeats, seeks, layout changes, and renewal carry the viewing ID. Reject old lease generations. On expiry or withdrawal, stop new issuance and release capacity. A successful first frame is counted once.

These steps avoid a distributed transaction between a proposed lease store and PostgreSQL. The lease backend, reconnect window, and failed-start remedy remain open.

## Worked example: fixed collection and a refund

| Step | Durable evidence | Viewer outcome |
|---|---|---|
| Buy edition E1 containing V1–V5 | Line L1 snapshots E1. Receipt R1 funds effect F1 and grant G1. | Access covers eligible V1–V5 only. |
| Repeat the provider callback | Same provider receipt and fulfillment identity | No second sale or grant. |
| Publish V6, reorder V4, re-encode V4 | E2 adds V6. V4 points to a new release. | Resume V4 by video ID. E1 excludes V6. |
| Subscribe separately to a plan covering V4 | Grant G2 has its own source and period. | View V4 once even with overlapping coverage. |
| Assess and pay the creator manually | Frozen evidence, operator amount, and payment record | Playback does not generate automatic payouts. |
| Reverse R1 in full | Revoke G1, retain G2, create adjustment review. | V4 remains covered by G2. No access to V1 through G1. |
| Withdraw V4 | New publication generation and withdrawal reason | Deny renewal even with G2. Keep order, assessment, and payment history. |

The example assumes the subscription is independently purchased and all other audience conditions hold. It is a design walkthrough, not a test run.
