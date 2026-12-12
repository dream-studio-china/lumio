# Lumio project status · 2026-12-12

**Draft. Isolated experiments can proceed. Production development has not started.** The [planning baseline](LUMIO_PROJECT_CONTEXT.md) predates the application, approved designs, and accepted ADRs. The two original Word cost proposals have not been independently checked.

## API contract checkpoint

[DES-24 and DES-25](04-design/API_DESIGN.md) define three draft HTTP surfaces and five event types. [TASK-24](specifications/API_REVIEW.md) records offline contract validation. The 55 actions cover the current authorization matrix only. Native client, provider, and runtime behavior remain unverified.

Next, close the [entry point gaps](04-design/API_DESIGN.md#open-contract-inventory) for identity, order preparation, and upload completion. Then review the end-to-end contracts before implementation.

## Authorization checkpoint

[DES-20 through DES-23](06-security/AUTHORIZATION.md) define proposed action, resource, and scope checks for five authority realms. [TASK-23](specifications/AUTHORIZATION_REVIEW.md) records a passing offline fixture for the 55-action matrix. Integration, revocation timing, and independent review remain pending. No production controls have been installed.

Track unmodeled actions explicitly. Keep ADR-009 and ADR-010 open until reviewed.

## Database design checkpoint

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
