# Architecture and security review for implementation planning

2026-12-13 · TASK-25 · Working review. Only the [TASK-28 foundation](#task-28-first-change-review) is authorized for implementation. See [status](../STATUS.md), [architecture](../02-architecture/HLD.md), [threat model](../06-security/THREAT_MODEL.md) and [decision register](../adr/README.md).

## Recommendation

Retain the modular Laravel Go Core and isolated processing boundary for the next experiments. Keep PostgreSQL authoritative for publication and grant state. The current evidence supports continuing this design. It does not establish concurrency beyond the synthetic PostgreSQL fixtures, distributed revocation, payment integrity or release readiness.

Prioritize one creator submitting a revision and one eligible guest playing the resulting free title. Include an ordinary review, a failed attempt, withdrawal and a stale callback. This path exercises REQ-01/02/03/05 and REQ-19 without requiring a provider. Follow it with a signed-in buyer, a simulated payment and a reversal. Both paths remain required. The [API inventory](../04-design/API_DESIGN.md#open-contract-inventory) and implementation approval requirements still apply.

## Findings ordered by dependency

| Finding and evidence | Failure if ignored | Required follow-up and proposed owner |
|---|---|---|
| A. Identity and submission. Client 0.2 adds identity and submission actions. Proof delivery and object verification still lack integration evidence. | A prototype could mistake a successful upload for a publishable revision or trust a client-selected owner. | Identity and Media owners review challenge, session and source bindings in storage. Test cross-account completion, duplicate parts, expired reservations, revoked access and malformed digests. TEST-05/11/39/46. |
| B. Publication. [The worker drill](../../research/laravel-go/README.md) trusts a role string and synthetic files. Contention passed on disposable PostgreSQL [16.14](../../research/laravel-go/phase0-database.md) and [18.7](../../research/laravel-go/phase1-postgres.md) containers. | A stale worker, mutable output or revoked reviewer could alter a live release. | Media and Security review physical constraints and worker capabilities. Verify immutable output identity, attempt isolation, current review, rating, trust, actor and withdrawal under the committing transaction. Run TEST-01/06/07/36 on native PostgreSQL and isolated storage. |
| C. Delivery. [Playback](../../research/playback/README.md) uses one synthetic cookie, one slot and one process. Q09 defaults to two concurrent streams with tier overrides. | Multiple tabs may overwrite the same cookie. A cached response or stale grant may continue serving a withdrawn work. | Playback and Security test two distinct simultaneous viewings, denial of a third, guest limits, rotation, renewal, key reauthorization, clock skew and stale edge nodes. Agree an exposure window before claiming compliance. TEST-03/08/31/46/48. |
| D. Commerce. Client 0.2 adds quotes and order preparation. Durable confirmation binding and provider behavior remain unverified. | A stale offer could be confirmed, a retry could debit twice, or a reversed receipt could deliver rights. | Commerce specifies immutable terms, provider event mapping, receipt allocation, refund requests and replay outcomes. Test one covered and one uncovered purchase, reversed arrival order, partial reversals and retries. TEST-13/14/34/47. |
| E. Recovery and disclosure. Schema validation and a synthetic projection cover selected events only. | Restoring stale state could revive a withdrawal. Logs or backups could expose keys or capabilities. | Operations and Security restore an isolated database, key references and objects, reconcile current withdrawals and inspect sanitized traces. Exercise unknown schema, redelivery and outbox cleanup. TEST-09/10/49. |

## Decision proposals

These are reviewer recommendations for [ADR-001 through ADR-010](../adr/README.md). Each alternative remains available. An accepted record needs the approver, date, evidence, consequences and rollback plan.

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
| First production change | TASK-28 implementation only | Business operations, persistent schemas and credential integration remain excluded. Record acceptance separately. No implicit approval through passing tests. |
| Paid access and settlement | Pending | Resolve ADR-005 through ADR-008 and ADR-010 for affected flows. Review provider, permissions, refund, reconciliation and manual settlement evidence. |
| Public rollout | Pending | Confirm market rules, ratings, age controls, archival retention, distribution eligibility and budget. Measure real devices, recovery, regional load and revocation. |

Next, review physical storage and transactional guards for findings A and D against the [updated contracts](../04-design/API_DESIGN.md#cross-boundary-flows). The parallel viewer prototype can continue with synthetic fixtures. Keep route generation and real identity integration pending.

## TASK-28 first change review

**Owner decision · 2026-12-13 · TASK-28 only.** The owner waived the external architecture and security review prerequisites for the [local foundation](IMPLEMENTATION.md#task-28--core-foundation), replacing external sign-off with owner acceptance. Neither independent review was performed. Retain architecture and security analysis, fresh AI cross-review, tests and explicit owner acceptance. AI findings remain advisory.

This exception covers REQ-04 and REQ-11, DES-27 and DES-28 only. Use the [original checklists](TASK_28_HANDOFF.md) for evidence snapshot `a98cd78`, including the earlier `9021fa8` evidence. The exception does not accept an ADR or apply to TASK-29, a scope expansion or deployment. Restore the normal review requirements at that boundary.

| Review question | Proposed boundary and acceptance check |
|---|---|
| What can the application serve? | Preserve the pinned Go bootstrap in `apps/core`, not its sample registrations. Bind only to loopback. Allow local `GET /up` with no version, settings or dependency details. Inspect the full route inventory and probe `/`, `/api/version`, test paths and unsupported methods. No welcome page, API, channel, debug or test handler may be reachable. Verify Web and Admin assets as separate build artifacts, not public routes. |
| What can it change? | No business tables, seed data, schedules, jobs, external providers or live credentials. Boot and health must not mutate storage. Exercise migrations only in disposable test schemas: apply, replay, inject failure and verify no surviving changes from a fresh connection. See [PostgreSQL 18.7](../../research/laravel-go/phase1-postgres.md). |
| What happens on failure? | Reject invalid configuration before listening. Generate a fresh request ID at ingress; never trust a caller-supplied ID. Return a generic error and the same ID as the associated log record. Keep scoped authorization tests outside the application route table. Require zero protected entries for denial or authority outage. |
| What can leave the process? | Construct log records from time, severity, a fixed event code, validated status and the server-generated ID only. Drop raw messages, error values, stacks, arbitrary attributes and request data. This sacrifices diagnostic detail but avoids depending on known marker values. The [default logging control](../../research/laravel-go/phase1-runtime.md) exposed error and panic text. Do not copy its test filter into Core. |
| How will reviewers falsify these claims? | Use fresh synthetic canaries in invalid settings, headers, cookies, query strings, nested attributes, errors and panic values. Inspect responses and both output streams through shutdown, including startup and logging failure. Reject missing expected events, uncorrelated IDs, raw fallback output or any canary. This covers only the local portion of [TEST-10](../06-security/THREAT_MODEL.md); TEST-44/45 remain offline checks and [TEST-55](../../research/laravel-go/README.md#test-55--starter-and-vue-delivery) is starter evidence. |

Targeted checks from advisory review (not independent sign-off):

- Build one Core module without research imports or Node. Verify starter revision and checksum, strict TypeScript checks and separate React manifests for Web and Admin. Probe static paths too: no asset delivery, redirects or SPA fallback. Health must work without database or provider access.
- Parse every enabled output with duplicate-key detection. Enforce exact types and trusted field sources even when nested groups or inherited attributes supply reserved names. Include framework startup and HTTP server errors. Never emit source paths or enable debug output.
- Send concurrent requests with duplicate, malformed and reused IDs. Match each new ID across response header, error body and failure log. After an allowed test request, revoke membership or suspend the channel and retry with identical credentials. Assert no further handler entries, cache reads, key access or writes.

The [health experiment](../../research/laravel-go/health-probe/README.md) found four conflicts in the minimal starter: automatic HEAD, storage mounts, a public file and a debug-only reload stream. The strict variant removed the mounts, refused debug and non-loopback configurations, and checked the method and literal request target before framework dispatch. Only `GET /up` reached the framework in the tested cases. Encoded paths, queries and `OPTIONS *` were denied. Review whether an internal `GET|HEAD` registration is acceptable when all serving paths enforce the outer guard. A closed port after exit does not by itself exclude transient listening.

The [isolated log policy experiment](../../research/laravel-go/log-policy/README.md) constrained output to five fields. Under 96 concurrent requests it rejected caller IDs as a source of correlation. A failing sink did not trigger raw fallback output, but a short write left a partial record and subsequent writes corrupted the stream. Review how to detect loss and isolate a damaged sink before integration. This is not evidence for framework bootstrap, server errors or external log delivery.

Rollback: stop the local process, remove only its disposable test state and generated artifacts, revert the isolated foundation change and verify a clean rebuild. Never restore the unsafe default logger as a fallback. Reopen review before adding a route, persistent schema, credential transport, external sink or service.

| Decision | Record |
|---|---|
| External architecture review | Waived by owner on 2026-12-13 for TASK-28 only; not performed. |
| External security review | Waived by owner on 2026-12-13 for TASK-28 only; not performed. |
| Owner authorization to start coding | Granted 2026-12-13 for TASK-28 only. The owner explicitly instructed the team to commit the preparation changes (`c511554`) and start coding. |
| Owner acceptance of the implemented foundation | Accepted on 2026-12-14 through `fe842c0`. See the [local acceptance record](TASK_28_ACCEPTANCE.md) for scope, checks and limitations. |
| TASK-29 independent reviews | Both required by the owner on 2026-12-14. [Review handoff](TASK_29_HANDOFF.md); no implementation approval inferred. |

## Review evidence

The [authorization fixture](AUTHORIZATION_REVIEW.md) passed seven checks. [Contract validation](API_REVIEW.md) passed for 45 client, 12 staff and 12 internal operations, five event types and 128 example checks. [Catalog replay](API_REVIEW.md) passed five isolated cases. These observations cover declared contracts and synthetic state transitions. Independent verification is outstanding.
