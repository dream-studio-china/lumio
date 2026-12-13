# Architecture decision register

2026-12-13 · Pending review. See the [PRD](../00-project/PRD.md) for product decisions. Record experimental results separately from engineering decisions.

| Pending decision | Options | Evidence |
|---|---|---|
| ADR-001 Job recovery | Laravel Go Workflow or a PostgreSQL state machine with outbox | [TEST-01 state machine crash drill](../../research/laravel-go/README.md#worker-crash-drill) and contention on isolated PostgreSQL [16.14](../../research/laravel-go/phase0-database.md) and [18.7](../../research/laravel-go/phase1-postgres.md); pending Workflow recovery comparison and maintenance review |
| ADR-002 Playback credentials | Restricted same-site cookies or short-lived signed URLs | [TEST-03 local cache reuse and denial](../../research/playback/README.md), pending device renewal, redaction review and revocation latency |
| ADR-003 Review capacity | Review previews before full encoding or run encoding and review concurrently | Submission volume, acceptance rate, latency, cost, samples |
| ADR-004 Publication sealing | Storage-side copy into a separate bucket or equivalent immutable version references | TEST-06 write isolation, recovery, storage and request costs |
| ADR-005 Subscription scope | Channel-specific catalog or explicitly versioned creator-wide scope | Owner decision, TEST-33, and treatment of channel transfers |
| ADR-006 Creator attribution | Sale-time channel associations with separately assessed payee or versioned beneficiary agreements | TEST-16, TEST-30, and TEST-33 across management changes |
| ADR-007 Viewing pass recovery | Durable binding with external stream leases or a single PostgreSQL coordination boundary | TEST-03 and TEST-31, reconnect grace, failed-start remedy, and measured contention |
| ADR-008 Receipt allocation | One funding receipt per obligation or explicit split allocation | TEST-14 and TEST-34, provider settlement and partial reversal semantics |
| ADR-009 Channel delegation | One role per channel member with fixed profiles or explicit combinations of roles | TEST-29, TEST-33, TEST-40, and studio staffing needs |
| ADR-010 Staff separation | Distinct assessment and settlement operators or a documented compensating review process | TEST-16, TEST-42, staffing coverage, and audit requirements |

See the [decision proposals](../specifications/ARCHITECTURE_REVIEW.md#decision-proposals) for ADR-001 through ADR-010. The separate [ADR-011 frontend proposal](011-frontend-boundaries.md) records the owner's 2026-12-13 React direction and the consequences for Core, Web and Admin.

Record the date, approver, evidence, choice, rejected alternatives, consequences, and rollback plan. No ADR has been accepted.
