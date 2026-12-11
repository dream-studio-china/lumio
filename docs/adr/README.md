# Architecture decision register

2026-12-12 · Pending review. See the [PRD](../00-project/PRD.md) for product decisions. Record experimental results separately from engineering decisions.

| Pending decision | Options | Evidence |
|---|---|---|
| ADR-001 Job recovery | Laravel Go Workflow or a PostgreSQL state machine with outbox | TEST-01 restart, duplicate callbacks, transaction boundaries, maintenance |
| ADR-002 Playback credentials | Restricted same-site cookies or short-lived signed URLs | TEST-03 device renewal, redaction, cache reuse, revocation latency |
| ADR-003 Review capacity | Review previews before full encoding or run encoding and review concurrently | Submission volume, acceptance rate, latency, cost, samples |
| ADR-004 Publication sealing | Storage-side copy into a separate bucket or equivalent immutable version references | TEST-06 write isolation, recovery, storage and request costs |
| ADR-005 Subscription scope | Channel-specific catalog or explicitly versioned creator-wide scope | Owner decision, TEST-33, and treatment of channel transfers |
| ADR-006 Creator attribution | Sale-time channel associations with separately assessed payee or versioned beneficiary agreements | TEST-16, TEST-30, and TEST-33 across management changes |
| ADR-007 Viewing pass recovery | Durable binding with external stream leases or a single PostgreSQL coordination boundary | TEST-03 and TEST-31, reconnect grace, failed-start remedy, and measured contention |
| ADR-008 Receipt allocation | One funding receipt per obligation or explicit split allocation | TEST-14 and TEST-34, provider settlement and partial reversal semantics |

Record the date, approver, evidence, choice, rejected alternatives, consequences, and rollback plan. No ADR has been accepted.
