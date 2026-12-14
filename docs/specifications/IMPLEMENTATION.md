# Implementation sequence and acceptance

2026-12-14 · TASK-28 [accepted](TASK_28_ACCEPTANCE.md); TASK-29 research in progress. Use the [engineering guide](../13-development/ENGINEERING.md), [verification strategy](../09-testing/STRATEGY.md) and [architecture review](ARCHITECTURE_REVIEW.md). The first milestone demonstrates an eligible guest playing one reviewed free title and then losing access after withdrawal. A second milestone adds an explicitly purchased title and a reversal.

## Before the first production change

- Review the proposed scope with the owner and independent architecture and security reviewers, subject only to the [TASK-28 owner exception](ARCHITECTURE_REVIEW.md#task-28-first-change-review). Record approval and unresolved dependencies against the [decision register](../adr/README.md). The pending state of a task below is never an approval.
- Complete the necessary experiments for the selected change. The [pinned starter probe](../../research/laravel-go/README.md#test-55--starter-and-vue-delivery) covers startup and basic HTTP behavior. The [PostgreSQL 18.7 fixture](../../research/laravel-go/phase1-postgres.md) covers native migration, replay, transaction rollback and contention on a reduced schema. The [runtime experiment](../../research/laravel-go/phase1-runtime.md) covers scoped access and correlated errors with synthetic authority. Review a logging policy that excludes raw error and panic values rather than relying on known-marker substitution.
- Disposition the [open API inventory](../04-design/API_DESIGN.md#open-contract-inventory) with reviewers. Bind the applicable credentials and physical schema. Leave incomplete routes disabled. Verify contract samples against real handlers as they become available.

## Task map

Each row owns delivery of its listed actions. Domain write ownership remains with the [domain modules](../03-domain/DOMAIN_MODEL.md). Dependencies are direct predecessors in a proposed integration order. Isolated experiments may proceed in parallel. A dash means no predecessor or no HTTP action. The table covers the current contracts. Full release scope also depends on the open inventory.

| Task | Depends on | Requirements | Designs | Tests | Actions |
|---|---|---|---|---|---|
| TASK-28 | - | REQ-04 REQ-11 | DES-27 DES-28 | TEST-10 TEST-44 TEST-45 TEST-55 | - |
| TASK-29 | TASK-28 | REQ-05 REQ-25 | DES-13 DES-20 DES-26 | TEST-26 TEST-38 TEST-50 TEST-53 | guest.start registration.start signin.start identity.exchange recovery.start recovery.finish session.end session.revoke_all |
| TASK-30 | TASK-29 | REQ-05 REQ-06 REQ-28 | DES-01 DES-21 DES-26 | TEST-05 TEST-39 TEST-51 TEST-53 | submission.create submission.edit upload.complete upload.status revision.submit processing.status |
| TASK-31 | TASK-29 | REQ-01 REQ-15 REQ-24 REQ-28 | DES-12 DES-21 | TEST-07 TEST-11 TEST-25 TEST-40 | staff.assign member.manage review.inspect review.decide rating.decide trust.change audit.read |
| TASK-32 | TASK-30 | REQ-02 REQ-18 REQ-27 | DES-02 DES-08 DES-23 | TEST-02a TEST-02b TEST-06 TEST-20 TEST-43 | job.claim job.heartbeat job.complete source.read candidate.write job.key submission.preview |
| TASK-33 | TASK-31 TASK-32 | REQ-01 REQ-07 REQ-15 REQ-27 | DES-01 DES-19 DES-25 | TEST-01 TEST-07 TEST-11 TEST-36 TEST-49 | publication.schedule release.commit publication.withdraw publication.suspend catalog.list catalog.open |
| TASK-34 | TASK-33 | REQ-03 REQ-08 REQ-19 REQ-20 REQ-23 | DES-03 DES-09 DES-11 | TEST-03 TEST-08 TEST-21 TEST-24 TEST-46 TEST-48 | playback.preview playback.full playback.renew playback.key delivery.read key.issue |
| TASK-35 | TASK-29 TASK-31 | REQ-12 REQ-17 REQ-26 | DES-05 DES-06 DES-26 | TEST-13 TEST-27 TEST-42 TEST-52 TEST-53 | offer.edit quote.create order.create order.read checkout.confirm |
| TASK-36 | TASK-34 TASK-35 | REQ-12 REQ-16 REQ-17 REQ-26 | DES-05 DES-06 DES-17 | TEST-14 TEST-30 TEST-34 TEST-47 | payment.ingest payment.reconcile grant.fulfill subscription.cancel |
| TASK-37 | TASK-36 | REQ-13 REQ-16 REQ-26 | DES-06 DES-19 DES-26 | TEST-15 TEST-31 TEST-36 TEST-52 TEST-53 | wallet.read points.spend points.tip |
| TASK-38 | TASK-36 TASK-37 | REQ-14 REQ-28 | DES-07 DES-15 | TEST-16 TEST-30 TEST-42 | earnings.read assessment.record settlement.freeze settlement.record analytics.read |
| TASK-39 | TASK-34 | REQ-09 REQ-10 REQ-21 REQ-22 | DES-10 DES-11 DES-21 | TEST-12 TEST-22 TEST-23 TEST-29 | library.read library.write channel.follow video.like comment.create comment.remove_own report.create page.publish post.publish comment.hide report.resolve |
| TASK-40 | TASK-34 | REQ-02 REQ-04 REQ-11 REQ-27 | DES-04 DES-14 DES-23 | TEST-04 TEST-09 TEST-10 TEST-28 TEST-43 | archive.expire |

## First delivery

### TASK-28 · Core foundation

**Owner scope decision · 2026-12-12.** Restrict the first change to the foundation, local health checks and test-only handlers. Defer all business routes, client generation and real credential integration to the relevant task reviews. The [open API inventory](../04-design/API_DESIGN.md#open-contract-inventory) stays disabled. The owner accepts the isolated PostgreSQL 18.7 container results for the database prerequisite; the unverified macOS `native.sh` path is not a blocker. This scope decision does not accept any ADR or replace independent review and approval of the first production change.

**2026-12-13 update:** The [owner exception](ARCHITECTURE_REVIEW.md#task-28-first-change-review) supersedes the external review requirement for this task only. The owner subsequently authorized implementation of the scoped foundation, starting with step 1. This is not acceptance or authorization to deploy.

Implementation order after authorization:

1. **Build without serving.** Verify the [starter revision and checksum](../../research/laravel-go/README.md#test-55--starter-and-vue-delivery). Keep one backend-only `apps/core` Go module without research imports. Disable sample routes, migrations and background work. Per the [owner's revised frontend direction](../adr/011-frontend-boundaries.md), pin, type-check and verify independent React builds for `apps/web` and `apps/admin` without serving assets.
2. **Validate configuration and errors before opening a listener.** Reject invalid keys, debug mode and non-loopback settings. Construct five-field logs from trusted sources. Test forged IDs, malformed records, panic recovery and partial writes. Detect loss and stop appending to a damaged sink without raw fallback output.
3. **Expose only literal local `GET /up`.** Enforce the guard before framework dispatch. Check the route inventory and direct requests, including `HEAD`, `OPTIONS *`, encoded paths, queries and seeded static files. Health must not contact a database or provider.
4. **Prove isolation.** Use test-only handlers for scoped access, revocation and authority failure. Exercise repeatable migrations and forced rollback in disposable PostgreSQL 18.7 schemas. Verify zero surviving writes through a fresh connection.
5. **Hand back for owner acceptance.** Rebuild from clean state, exercise teardown and rollback, and provide exact versions, commands, failures and fresh code and security review findings. Do not enable business operations or advance automatically to TASK-29.

#### Step 3 ingress contract

Keep the framework's internal `GET|HEAD /up` registration only behind a single guarded listener. A literal `GET /up` invokes the framework with a fresh internal request, not the caller's headers, body or host. Translate internal health success to an empty 204; never forward framework content or headers. All other methods and request targets reaching the guard get an empty 404, including `HEAD /up`, `OPTIONS *` and `/up?`. Parser failures before dispatch are not application responses.

Check the internal inventory and the listening process separately. A framework upgrade that adds a route or serving path requires renewed review. Do not expose a second listener, a framework CLI or a static mount to work around the guard. See the [failure cases](ARCHITECTURE_REVIEW.md#task-28-first-change-review).

#### Step 4 isolation contract

Use a separate test kernel, not the health application, for the [channel authorization checks](../06-security/AUTHORIZATION.md#des-20-decision-contract). For `submission.edit`, vary one server-side fact at a time, including membership, realm, channel, role, authorship and editability. Reuse the same credential across revocation, suspension and authority outages. Compare protected effect counts before and after each request; a denial must produce zero change even after a successful request. These synthetic checks are not evidence of distributed revocation.

For persistence, use disposable PostgreSQL 18.7 test state only. Distinguish a successful replay from a migration that silently failed to run. Observe both schema and row changes inside the failing transaction, then verify the committed baseline and migration history through a new connection. A skipped database test is not a pass.

### TASK-29 · Identity and sessions

**Owner decision · 2026-12-14.** Retain [independent architecture and security review](TASK_29_HANDOFF.md) before production implementation. The TASK-28 exception ended with its acceptance. Start with isolated research, not changes to `apps/`.

Implement Identity and the default-channel creation boundary. Begin with guest bootstrap and one verified test adapter for the account journey. Keep unverified methods disabled. Test challenge purpose, account suspension, concurrent registration, one default membership and recovery invalidating the prior generation. Include an expired guest and a revoked session. Provider and locale support remain required for full REQ-25 acceptance.

### TASK-30 · Submission and verification

One registered creator reserves quota, edits metadata, uploads privately and submits one verified source. The revision ID appears only on submission. Race verification against expiry, replace the object after reservation and try a foreign source. Expect at most one quota transition, one current revision for the submitted draft version and one processing intent. Preserve the live pointer on failure.

### TASK-31 · Moderation and delegated authority

Build policy and staff review against fixtures while intake proceeds. Require an assigned reviewer, MFA, actor separation, mandatory classification and current membership. Withdrawing trust after scheduling must invalidate an exemption. Integrate with persisted submissions and preview evidence before TASK-33. Resolve ADR-003 and ADR-009 for the affected workflows.

### TASK-32 · Isolated media attempt

Coordinate jobs in Core and run one synthetic input through an isolated worker. Use the [media fixtures](../../research/media/README.md) as reference. Verify scoped credentials, output checksums, independent preview assets and generation fencing. Kill the worker before completion, reclaim the job and reject a stale callback. Deny worker access to release writes and Core persistence. Review ADR-001 and ADR-004.

### TASK-33 · Publication and withdrawal

Publish only the exact approved or exempt, rated, sealed revision. Race publication against withdrawal and revalidate the actor. Commit one pointer change and one event. A late publish event must not revive a withdrawn title. List only eligible titles and deny disclosure through stale details. Demonstrate failure without touching the previous release.

### TASK-34 · Guest playback

Connect one desktop and one phone flow to the same free release. Reproduce cold and warm ciphertext reuse with independent key authorization. Verify paid access without a grant is refused, a preview stops on time and automatic actions never spend points. Withdraw during playback and record the last authorized fetch and denial of new sessions and renewals. Exercise native Safari and hls.js. Review ADR-002 and ADR-007. This completes the first demonstration only after the preceding checks pass.

## Follow-on work

- **TASK-35** can develop against fixed offers after authority is available. Quote a title, reject a changed amount, prepare one pending cash order and show that preparation cannot charge. Review ADR-005 and ADR-006 before selling subscriptions or freezing attribution.
- **TASK-36** connects the simulated receipt to fulfillment. A browser return grants nothing. Duplicate or surplus receipts cannot double fulfillment. Reverse the original funding and retain unrelated coverage. Review ADR-008. Provider activation requires separate integration evidence.
- **TASK-37** exercises permanent, timed and per-view purchases. Race the last balance and last slot. A failed grant leaves no debit. A tip never grants playback.
- **TASK-38** exposes scoped details and manual assessment. Separate pending from zero, block self-settlement and reconcile an external transfer. Review ADR-010.
- **TASK-39** preserves private history, isolates creator HTML, distinguishes free follows from subscriptions and supports moderation. Review missing read and progress operations before enabling the affected screens.
- **TASK-40** proves independent archival retention, hold enforcement, restore and distribution readiness. Begin operational research earlier. Exercise the deletion race with a synthetic original and retain the published release.

## Parallel ownership and checks

For two contributors, keep one responsible for Core migrations, contracts and authority. The other can prepare media and playback fixtures, then integrate worker and delivery changes. A third contributor can own browser and failure tests. Keep prototype changes separate from production integration. Assign a single writer for each shared file before starting parallel changes.

Run `python3 research/planning/check.py` from the repository root. The check validates the mapping and dependencies against the current [requirements](../00-project/PRD.md), [permissions](../06-security/ACTIONS.csv) and test references. It does not assert that a task passes its acceptance criteria.
