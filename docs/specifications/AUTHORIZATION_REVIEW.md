# Authorization review and API handoff

Draft · TASK-23 · 2026-12-12 · Review the [authorization model](../06-security/AUTHORIZATION.md) and [action matrix](../06-security/ACTIONS.csv) against the [domain review](DOMAIN_REVIEW.md) and [database design](../04-design/DATABASE_DESIGN.md). This task covers design and isolated evaluation only. No live users, provider operations, or production credentials.

## Evidence

TEST-38 passed on Python 3.14.6 using the [offline fixture](../../research/authorization/check.py). Run from the repository root with `python3 research/authorization/check.py`. The standard library runner reads the proposed matrix and uses synthetic values. Seven test methods exercised 69 distinct actions in six realms. The number of actions does not measure production coverage.

- Matrix-derived assertions check unique action names, known roles and predicates, target kinds, per-role outcomes, and denial or retry for false or missing predicates.
- Independently specified examples assert selected role boundaries, missing MFA, stale membership, financial separation, job binding, and revocation. Visibility and grant examples use synthetic times and pre-expanded sets of covered video IDs.
- The fixture assumes server-provided facts. It cannot establish whether a real handler computes them correctly. It does not implement actual authentication, case assignment, grant expansion, distributed cache invalidation, lease races, or payment handling. Missing real-world enforcement remains a release blocker.

## Integration scenarios

All rows below are pending. Use isolated identities and record policy version, actor, selected realm, resource, expected and observed scope, correlation ID, and evidence of unchanged state for denied commands. Exclude credentials and viewer identity from shared reports.

| Case | Design and requirements | Procedure and pass criteria |
|---|---|---|
| TEST-39 Object and field scope | DES-20, REQ-05, REQ-06, REQ-09, REQ-10, REQ-11 | Create two accounts and two channels. Check details, lists, counts, cursors, reports, and mixed bulk edits across scopes. No private fields, foreign totals, or partial edits may escape. |
| TEST-40 Delegation and moderation | DES-21, REQ-01, REQ-15, REQ-21, REQ-22, REQ-28 | Remove an editor after scheduling. Recheck before publication. A moderator cannot inspect revenue, a reviewer cannot approve their own submission, and trusted status cannot skip classification. Check revoked staff sessions and absent MFA. |
| TEST-41 Audience and playback | DES-22, REQ-03, REQ-07, REQ-08, REQ-16, REQ-17, REQ-19, REQ-20, REQ-23, REQ-24, REQ-25 | Test public, private, and unlisted variants with and without grants. Revoke one overlapping source, then withdraw the work. Validate guest previews, caption boundaries, concurrent starts, renewal, key decisions, and warm-cache behavior. Record last successful delivery separately from buffered playback. |
| TEST-42 Financial authority | DES-20 through DES-22, REQ-12, REQ-13, REQ-14, REQ-26 | Change price after confirmation, make a title free during checkout, replay an existing debit, and provide incomplete eligibility data. Reject unauthorized spending. Verify that the assessor cannot settle their own batch even with a second role. |
| TEST-43 Workload isolation | DES-23, REQ-02, REQ-04, REQ-18, REQ-27 | Reassign a media job and reject old credentials. Verify object and key scope, restricted origin access, equivalent fallback behavior, and hold-aware archive expiry. A payment notification cannot directly grant access. |
| TEST-50 Identity entry | REQ-05, REQ-25 | Reject swapped, expired and reused challenges. Compare recovery responses for unknown and known emails. Revoke all sessions on successful recovery. A guest cannot enter studio or checkout. |
| TEST-51 Upload provenance | REQ-01, REQ-05 | Verify object version, size and digest. Reject cross-submission sources, expired reservations and role changes. Retry completion without consuming quota twice. |
| TEST-52 Quote binding | REQ-12, REQ-13 | Reject mismatched buyer, expired terms, changed currency, price or tender. Recheck coverage and serialize duplicate confirmations. No payment on order preparation. |

## API design checklist

1. Map each route and background command to one action and canonical resource resolver. Add any missing actions through review. Default-deny unidentified operations, including exports and staff overrides.
2. Specify authentication source, membership lookup, query filters, permitted fields, failure response, and audit data. Distinguish lack of access from unavailable policy data.
3. Document the transaction recheck, expected generation, idempotency key, and revocation timing for writes. Include positive, negative, and revoked cases per route.
4. Resolve ADR-009 and ADR-010 before finalizing physical permissions storage or exceptional staff procedures. Revisit ADR-002, ADR-005, and ADR-007 before committing to delivery guarantees.
