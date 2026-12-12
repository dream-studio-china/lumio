# Lumio project status · 2026-12-13

**Draft. Isolated experiments can proceed. Production development has not started.** The [planning baseline](LUMIO_PROJECT_CONTEXT.md) predates the application, approved designs, and accepted ADRs. The two original Word cost proposals have not been independently checked.

## Phase 1 · Foundation prerequisites

**TASK-28 is ready for a start instruction, not yet authorized.** On 2026-12-13 the owner chose [owner acceptance for TASK-28 only](specifications/ARCHITECTURE_REVIEW.md#task-28-first-change-review). Both external reviews were waived, not passed. Keep tests and AI cross-review. The [implementation sequence](specifications/IMPLEMENTATION.md#task-28--core-foundation) starts with a build-only scaffold once authorized. No application files have been created.

The owner [limited TASK-28 to the foundation](specifications/IMPLEMENTATION.md#task-28--core-foundation) and accepted the [PostgreSQL 18.7 container results](../research/laravel-go/phase1-postgres.md) for the database prerequisite. Business routes, generated clients and real credential integration remain deferred. The [first change review](specifications/ARCHITECTURE_REVIEW.md#task-28-first-change-review) lists the proposed boundaries, failure checks, rollback and pending decisions.

The [strict health entry point](../research/laravel-go/health-probe/README.md) limited tested requests to literal `GET /up`; registering only a health route was insufficient. A separate [five-field logging experiment](../research/laravel-go/log-policy/README.md) passed concurrent and race checks but demonstrated partial-record corruption on short writes. These two experiments have not been integrated.

The final [runtime probe](../research/laravel-go/phase1-runtime.md) passed 14 scenarios in three consecutive Linux arm64 runs. An independent run covered the earlier 12-scenario version. In each final run, ten denials and one authority outage prevented handler entry. Only the valid request completed; the injected error and panic were correlated with their responses. Both output streams were checked after shutdown. The default logger exposed synthetic error and panic text in the control. Filtering known markers in a test adapter does not establish safe production logging.

**Phase 0 · isolated foundation experiments. Production TASK-28 has not started.** The [pinned starter](../research/laravel-go/README.md#test-55--starter-and-vue-delivery) ships React. A disposable Vue 3 adaptation preserved the Go layout and changed the asset entry and template. [Headless Chrome](../research/laravel-go/phase0-browser.md) verified mounting, two Inertia visits without reloading, and detection of a missing component. This does not validate the viewer prototype, Safari or authenticated navigation.

| Boundary | Closing evidence | Remaining decision or test |
|---|---|---|
| Foundation | Clean Go build, invalid key rejection, loopback HTTP, Vue mounting and migration rollback, replay and contention on isolated PostgreSQL [16.14](../research/laravel-go/phase0-database.md) and [18.7](../research/laravel-go/phase1-postgres.md) | Review the logging policy before adopting the starter. Host-native [native.sh](../research/laravel-go/native.sh) remains unverified after a shared memory denial; it is not required for TASK-28. |
| Contracts and data | Planning, authorization, schema, event replay, database integrity and embedded publication checks passed again | Verify real handlers and adapters. Review the [open inventory](04-design/API_DESIGN.md#open-contract-inventory) and the physical design for the selected scope. |
| Media and playback | Encrypted ladder, missing-key and local HTTP playback tests passed again | Browser playback, real storage, isolated workers, distributed enforcement and operational readiness require separate evidence. |
| Governance | [Architecture review](specifications/ARCHITECTURE_REVIEW.md) and [decision proposals](adr/README.md) available | Record the owner's start instruction and later acceptance separately. Normal review requirements apply beyond TASK-28. All ten ADRs remain open. |

## Development plan

The [proposed sequence](specifications/IMPLEMENTATION.md) maps the current 28 requirements and 69 declared actions across 13 tasks. The [engineering guide](13-development/ENGINEERING.md) defines module boundaries. The [verification strategy](09-testing/STRATEGY.md) separates local evidence from integration and release checks. The planning check passed, including five negative examples. This records assignment only. No application scaffold or production approval exists.

Keep unresolved entry points disabled. Continue the isolated viewer prototype independently. A [temporary public Pages preview](../research/viewer-prototype/handoff/pages-preview.md) of that prototype records its deployment, checks and removal steps; it is research evidence, not an approved release.

## Architecture and security review

[The working review](specifications/ARCHITECTURE_REVIEW.md) proposes dispositions for ten open ADRs. Five offline catalog replay tests passed, including late publication after withdrawal. Client 0.2 adds the first identity, upload and order preparation paths. Physical candidates now cover these paths. Integration and review remain open. Independent review and owner approval remain pending.

## Playback experiment

[TEST-03](../research/playback/README.md) passed local HTTP playback and cache checks in five runs. Authorized viewers reused ciphertext. All 39 denied requests per run avoided cache and source reads. Withdrawal blocked subsequent requests in the single-node model. Browser renewal, multi-node coordination and measured revocation latency remain open.

## Media experiment

[TEST-02a and TEST-02b](../research/media/README.md) passed locally with synthetic inputs. Five TB has little headroom for 10,000 ten-minute titles at the observed high-motion rates. Keep source retention and backups separate.

## Publication experiment

[The Laravel Go probe](../research/laravel-go/README.md) passed sequential lease fencing, rollback and replay on PGlite. The [PostgreSQL 16.14 suite](../research/laravel-go/phase0-database.md) passed ten iterations including independent connection contention and 30 crash-recovery subtests on a reduced schema. Framework Redis driver and workflow tests passed separately. A matching Laravel Workflow recovery drill and maintenance comparison remain open for ADR-001. TEST-01 remains partial.

## API contract checkpoint

[DES-24 and DES-25](04-design/API_DESIGN.md) define three draft HTTP surfaces and five event types. [TASK-24](specifications/API_REVIEW.md) records offline contract validation. The 69 actions cover the current authorization matrix only. Native client, provider, and runtime behavior remain unverified.

Review the [new handoffs](04-design/API_DESIGN.md#cross-boundary-flows) and physical bindings for challenges, drafts and quotes. Keep [remaining entry points](04-design/API_DESIGN.md#open-contract-inventory) disabled until reviewed.

## Authorization checkpoint

The [Phase 0 HTTP recorder](../research/laravel-go/phase0-scope.md) exercises a synthetic `submission.edit` decision, denial before protected effects, authority failure and correlated error responses. After review, the fixture rejects missing identity pairs, revoked membership and suspended channels. A first independent invocation was stopped by the 120-second tool limit and is not evidence of a hang. Compiling separately and running the resulting binary passed all three scope test groups three times. The recorder does not run the starter middleware or prove runtime log redaction in Laravel Go.

[DES-20 through DES-23](06-security/AUTHORIZATION.md) define proposed action, resource, and scope checks for six authority realms. [TASK-23](specifications/AUTHORIZATION_REVIEW.md) records a passing offline fixture for the 69-action matrix. Integration, revocation timing, and independent review remain pending. No production controls have been installed.

Track unmodeled actions explicitly. Keep ADR-009 and ADR-010 open until reviewed.

## Database design checkpoint

[DES-26](04-design/PHYSICAL_HANDOFFS.md) proposes physical bindings for account challenges, sessions, submission drafts and quotes. [TASK-27](specifications/DATABASE_REVIEW.md#client-02-handoff-experiments) passed reduced integrity and plan checks twice. Native races and representative plans remain unverified.

[DES-18 and DES-19](04-design/DATABASE_DESIGN.md) propose PostgreSQL relationships, constraints, concurrency rules, and access paths. The [dictionary](04-design/DATA_DICTIONARY.md) covers candidate logical relations. [TASK-22](specifications/DATABASE_REVIEW.md) records the passing embedded integrity subset and pending native concurrency and plan tests. No application migration was applied.

Keep ADR-005 through ADR-008 open for review. Implementation remains gated.

## Domain design checkpoint

The [domain model](03-domain/DOMAIN_MODEL.md) and [state transitions](03-domain/TRANSITIONS.md) are ready for review. [TASK-21](specifications/DOMAIN_REVIEW.md) traces the 28 requirements and proposes five additional cross-module scenarios. No new runtime tests have passed at this checkpoint. Independent review remains pending.

Keep creator subscription scope, beneficiary attribution, pass recovery, and lease authority explicit until reviewed. See the [decision register](adr/README.md). Production development remains gated.

## Product scope update

The owner confirmed the product direction for REQ-18 through REQ-28 in the [PRD](00-project/PRD.md). Include free playback, preview assets, creator HTML isolation, social moderation, and both home experiences in the revised estimate. Guests may access eligible free videos and previews. See the [40 owner decisions](00-project/SCOPE.md) for scope and deferrals. The first social action set remains proposed alongside confirmed text and image posts. See [viewing experience](07-frontend/PRODUCT_DIRECTION.md).

## Milestones

1. Use a test video we own to demonstrate authorized import, isolated processing, review, publication, playback of the same version by two authorized users, and denial of new grants after withdrawal. Demonstrate recovery from a processing crash and denial on a warm cache. See [week one](specifications/WEEK_01.md).
2. Use simulated payments to demonstrate purchase, grant, playback, manual earnings assessment, settlement, and refund adjustment. Assess separately against the [business scenarios](specifications/BUSINESS.md).

Fixed accounts and staff imports apply only to the initial media experiment. The release includes submissions from all registered users, optional review exemptions for trusted creators, mandatory prior review for others, multiple rights with individual purchases as the primary model, online payments, sales and playback records, manual earnings assessment, and manual settlement. See the [PRD](00-project/PRD.md) and [commerce rules](03-domain/COMMERCE.md). Use synthetic identities and funds in experiments.

## Risks and decisions

The technical lead and full-stack engineer can each lead a workstream. A third contributor can own media testing. These assignments are proposals.

| Risk | Proposed owner | Next action and fallback |
|---|---|---|
| Missing grants, duplicate debits or payouts | Commerce lead | Test idempotency, reconciliation, and reversals. Exclude unassessed records from payout batches. |
| Submission backlog | Operations lead | Estimate volume, trusted share, review hours, and staffing. |
| Beta changes and duplicate publication, OQ-01 | Technical lead | Pin dependencies and test retries. If workflows fail, review a PostgreSQL state machine with an outbox while retaining Laravel Go. |
| Distribution eligibility and cost, OQ-02/03 | Project owner | Prepare written questions on day one. Separate active playback from online users. Defer price and volume commitments pending confirmation. |
| Warm-cache exposure and failed renewals, OQ-07/08 | Full-stack engineer | Test Safari and hls.js before choosing credential transport. Keep objects private on failure. |
| Storage and encoding overruns, OQ-05/06 | Media lead | Sample durations, four-rendition sizes, and throughput. Review hardware and processing windows before purchase. |
| Launch markets, rights, and recovery, OQ-04/10/11/12 | Project owner | Identify launch countries, operator, permitted categories, verification requirements, source retention duration, and maintenance duties during planning. Complete compliance review and recovery drills before rollout. |

## Review schedule

- Day 5: review [evidence](01-research/FEASIBILITY.md). Mark each item passed, failed, or blocked. Continue local design while tracking pending vendor replies.
- Week 2: refine requirements, HLD, trust boundaries, threats, and critical detailed designs. Prioritize publication transactions, playback credentials, and revocation windows. Record choices in ADRs. Require experiments, architecture and security review, and owner approval before implementation.
- The original 8–12 weeks and development budget exclude parts of the expanded transaction scope. Re-estimate payment integration, entitlement combinations, reconciliation, and operations staffing before committing. Later validate peaks of 1,000 and 5,000, regional networks, recovery, and at least seven days of rollout billing. First-week results cannot establish release readiness.
