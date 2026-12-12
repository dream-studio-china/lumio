# Domain review and database handoff

Draft · 2026-12-12 · TASK-21 · DES-16 / DES-17. Review the [domain model](../03-domain/DOMAIN_MODEL.md) and [state transitions](../03-domain/TRANSITIONS.md) before physical schema decisions. Scope covers ownership, invariants, replay, and failure handling. Exclude production code, vendor activation, and real payments.

## Traceability

The [PRD](../00-project/PRD.md) defines requirements. The [week-one experiments](WEEK_01.md) and [business scenarios](BUSINESS.md) define the linked cases. Each row identifies the principal review area. Cross-module tests can appear more than once.

| Review area | Requirements | Existing tasks | Evidence required |
|---|---|---|---|
| Submission, verification, moderation, publication | REQ-01, REQ-02, REQ-05, REQ-06, REQ-15 | TASK-01, TASK-02, TASK-05 | TEST-01, TEST-02a, TEST-02b, TEST-05, TEST-06, TEST-07, TEST-11 |
| Playback and concurrency | REQ-03, REQ-08, REQ-16, REQ-17 | TASK-03, TASK-07 | TEST-03, TEST-08, TEST-13, TEST-18, TEST-19 |
| Distribution, audit, and recovery | REQ-04, REQ-11 | TASK-04, TASK-10 | TEST-04, TEST-09, TEST-10, TEST-17 |
| Discovery, library, and reports | REQ-07, REQ-09, REQ-10 | TASK-06 | TEST-12 |
| Orders, points, assessment, settlement | REQ-12, REQ-13, REQ-14, REQ-26 | TASK-08, TASK-09, TASK-18 | TEST-14, TEST-15, TEST-16, TEST-27 |
| Media, free access, preview, and layout | REQ-18, REQ-19, REQ-20, REQ-23, REQ-27 | TASK-11, TASK-12, TASK-15, TASK-19 | TEST-20, TEST-21, TEST-24, TEST-28 |
| Channel, social, and studio | REQ-21, REQ-22, REQ-28 | TASK-13, TASK-14, TASK-20 | TEST-22, TEST-23, TEST-29 |
| Audience and identity | REQ-24, REQ-25 | TASK-16, TASK-17 | TEST-25, TEST-26 |

## Cross-module scenarios

Use synthetic identities, test media, a controllable clock, and a simulated payment provider. Tests are specified only. Capture sanitized identifiers and before/after state. Apply SEC-01 through SEC-11 from the [baseline](../LUMIO_PROJECT_CONTEXT.md) and the [threat model](../06-security/THREAT_MODEL.md).

- TEST-30: Replay the fixed collection example in DES-17. Query orders, grants, viewings, and paid batches after every step. A full refund removes only its own coverage and leaves one manual review item.
- TEST-31: Race two viewing IDs for one pass. Simulate interruption after slot reservation and after binding. Verify one bound viewing, no leaked slot beyond expiry, no duplicate debit, and no credentials without an active lease.
- TEST-32: Withdraw a scheduled title while a replacement is sealing. Deliver the old publication event after withdrawal. The catalog, search, playback, and key service must respect the newer withdrawal. Preserve the old sale and reconcile orphaned assets.
- TEST-33: Give one editor access to two channels. Revoke one membership, change its managers, and replay a pending command. Verify isolation of edit rights, scoped subscriptions, and historical attribution.
- TEST-34: Send two distinct verified receipts for one obligation and retry both events. Retain both receipts for reconciliation but fulfill the obligation once. Reverse the surplus receipt without revoking the grant funded by the original receipt.

## Database design inputs

The [logical design](../04-design/DATABASE_DESIGN.md) develops these candidates. See [TASK-22](DATABASE_REVIEW.md) for evidence and remaining validation.

| Area | Candidate constraint or query to prove |
|---|---|
| Accounts and channels | Unique provider and subject pair. Active membership by channel and account. Prevent removal of the last owner under concurrency. |
| Content | Unique revision number within a video. Current release belongs to the same video. Compare publication generations on updates. |
| Media | Unique attempt generation per step. Query expired leases, outstanding reservations, and due archives without scanning all videos. |
| Commercial scope | Immutable offer and edition versions. Unique edition and video pair. Retain inclusion dates for later additions. |
| Payments | Distinct provider event and receipt keys scoped to merchant. One applied effect per obligation, line, and kind. Track which receipt funded the effect. |
| Points and rights | Unique account and operation key. Allocate credit lots atomically. Query overlapping valid grants at a specified time. Enforce one binding per pass. |
| Viewing | One first frame per viewing. Keep active slot uniqueness separate from viewing history. Save progress per account, video, and mode. |
| Settlement | Preserve source-line attribution separately from amounts. Prevent one assessment from entering two payable batches. Reconcile external references and adjustments. |

Review is complete when each command has a write owner, required preconditions, recovery behavior, and a test, and the open choices in the [ADR register](../adr/README.md) have dispositions or explicit blockers. The matrix establishes coverage of references only. It does not establish passing behavior or independent approval.
