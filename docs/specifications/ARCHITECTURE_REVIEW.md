# Architecture and security review for implementation planning

2026-12-12 · TASK-25 · Working review, pending independent review and owner approval. No production work authorized. See [status](../STATUS.md), [architecture](../02-architecture/HLD.md), [threat model](../06-security/THREAT_MODEL.md) and [decision register](../adr/README.md).

## Recommendation

Retain the modular Laravel Go Core and isolated processing boundary for the next experiments. Keep PostgreSQL authoritative for publication and grant state. The current evidence supports continuing this design. It does not establish concurrency beyond the synthetic PostgreSQL 16.14 fixture, distributed revocation, payment integrity or release readiness.

Prioritize one creator submitting a revision and one eligible guest playing the resulting free title. Include an ordinary review, a failed attempt, withdrawal and a stale callback. This path exercises REQ-01/02/03/05 and REQ-19 without requiring a provider. Follow it with a signed-in buyer, a simulated payment and a reversal. Both paths remain required. The [API inventory](../04-design/API_DESIGN.md#open-contract-inventory) and implementation approval requirements still apply.

## Findings ordered by dependency

| Finding and evidence | Failure if ignored | Required follow-up and proposed owner |
|---|---|---|
| A. Identity and submission. Client 0.2 adds identity and submission actions. Proof delivery and object verification still lack integration evidence. | A prototype could mistake a successful upload for a publishable revision or trust a client-selected owner. | Identity and Media owners review challenge, session and source bindings in storage. Test cross-account completion, duplicate parts, expired reservations, revoked access and malformed digests. TEST-05/11/39/46. |
| B. Publication. [The worker drill](../../research/laravel-go/README.md) trusts a role string and synthetic files. [Native contention](../../research/laravel-go/phase0-database.md) passed on a disposable PostgreSQL 16.14 fixture; 18.7 and host-native `native.sh` remain unverified. | A stale worker, mutable output or revoked reviewer could alter a live release. | Media and Security review physical constraints and worker capabilities. Verify immutable output identity, attempt isolation, current review, rating, trust, actor and withdrawal under the committing transaction. Run TEST-01/06/07/36 on native PostgreSQL and isolated storage. |
| C. Delivery. [Playback](../../research/playback/README.md) uses one synthetic cookie, one slot and one process. Q09 defaults to two concurrent streams with tier overrides. | Multiple tabs may overwrite the same cookie. A cached response or stale grant may continue serving a withdrawn work. | Playback and Security test two distinct simultaneous viewings, denial of a third, guest limits, rotation, renewal, key reauthorization, clock skew and stale edge nodes. Agree an exposure window before claiming compliance. TEST-03/08/31/46/48. |
| D. Commerce. Client 0.2 adds quotes and order preparation. Durable confirmation binding and provider behavior remain unverified. | A stale offer could be confirmed, a retry could debit twice, or a reversed receipt could deliver rights. | Commerce specifies immutable terms, provider event mapping, receipt allocation, refund requests and replay outcomes. Test one covered and one uncovered purchase, reversed arrival order, partial reversals and retries. TEST-13/14/34/47. |
| E. Recovery and disclosure. Schema validation and a synthetic projection cover selected events only. | Restoring stale state could revive a withdrawal. Logs or backups could expose keys or capabilities. | Operations and Security restore an isolated database, key references and objects, reconcile current withdrawals and inspect sanitized traces. Exercise unknown schema, redelivery and outbox cleanup. TEST-09/10/49. |

## Decision proposals

These are reviewer recommendations for the [ten open ADRs](../adr/README.md). Each alternative remains available. An accepted record needs the approver, date, evidence, consequences and rollback plan.

| ADR | Proposed starting point and trade-off | What would change the choice or require recovery |
|---|---|---|
| 001 | Use a PostgreSQL job state machine with transactional outbox as the comparison baseline. It exposes lease and commit boundaries but adds retry bookkeeping. | Run the same crash drill through a durable Workflow journal. Prefer Workflow if its recovery and maintenance evidence is stronger. Drain jobs by version before switching executors. |
| 002 | Test scoped same-site cookies first to minimize URL exposure. Prove independent sessions across tabs and explicit key routing. | Compare signed URLs if native playback fails. Test redaction, expiry and cache isolation first. Expire the prior credential generation on change. |
| 003 | For ordinary submissions, review a restricted preview before full encoding to limit wasted compute. This adds queue latency. | Compare measured delay and rejected encode minutes with parallel processing. Change scheduling for new jobs only. Neither path bypasses final review checks. |
| 004 | Copy verified objects into a release location outside worker write authority. Extra copies add cost. | Accept immutable references only after proving overwrite, deletion and retention isolation. Preserve the last valid pointer during failed sealing. |
| 005 | Ask the owner whether one creator subscription covers a named channel or multiple channels. Propose a named channel with explicit sale-time coverage. | Model transfers, removed works and new channels in TEST-33. Preserve sold terms when changing future offers. Do not assume following is a subscription. |
| 006 | Preserve sale-time channel attribution and record a separately reviewed beneficiary for manual assessment. This adds operator work. | Confirm how transfers and disputes affect beneficiaries. Hold ambiguous assessments, version future agreements and correct frozen history through adjustments. |
| 007 | Compare one PostgreSQL transaction for pass binding and slot ownership against external leases. The former reduces compensation paths but increases contention. | Measure TEST-31 under concurrency and interrupted issuance. Resolve reconnect grace and failed-start remedy. Drain outstanding leases before changing authority. |
| 008 | Propose one funding receipt per obligation with surplus reconciliation. This limits split tender and still requires partial reversal handling. | Confirm provider settlement and currency behavior. If splits are required, introduce versioned allocations before accepting them. Never replay fulfillment to migrate receipts. |
| 009 | Start with one fixed channel role per active membership, matching the current authorization draft. It may constrain delegated teams. | Test real staffing needs and revocation during pending writes. Expand through explicit profiles and revalidate outstanding delegations. |
| 010 | Separate assessment from settlement recording. Manual review adds staffing overhead. | Verify two-person coverage. If unavailable, require review of a compensating process before payout. Hold affected batches and retain evidence. |

## Implementation decision

| Boundary | Current disposition | Evidence needed |
|---|---|---|
| Independent UI prototype and isolated research | Continue | Keep synthetic identities, media and funds. Treat UI state as untrusted. |
| First production change | Pending | Resolve or explicitly scope the API inventory with reviewers, validate operation-specific samples, review physical schema and credential transport, complete relevant experiments, and record architecture, security and owner decisions. No implicit approval through passing tests. |
| Paid access and settlement | Pending | Resolve ADR-005 through ADR-008 and ADR-010 for affected flows. Review provider, permissions, refund, reconciliation and manual settlement evidence. |
| Public rollout | Pending | Confirm market rules, ratings, age controls, archival retention, distribution eligibility and budget. Measure real devices, recovery, regional load and revocation. |

Next, review physical storage and transactional guards for findings A and D against the [updated contracts](../04-design/API_DESIGN.md#cross-boundary-flows). The parallel viewer prototype can continue with synthetic fixtures. Keep route generation and real identity integration pending.

## Review evidence

The [authorization fixture](AUTHORIZATION_REVIEW.md) passed seven checks. [Contract validation](API_REVIEW.md) passed for 45 client, 12 staff and 12 internal operations, five event types and 128 example checks. [Catalog replay](API_REVIEW.md) passed five isolated cases. These observations cover declared contracts and synthetic state transitions. Independent verification is outstanding.
