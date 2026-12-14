# TASK-29 · Identity and sessions review

2026-12-14 · Independent architecture review **pending**. Independent security review **pending**. On 2026-12-14 the owner accepted [TASK-28](TASK_28_ACCEPTANCE.md#owner-decision) at `fe842c0` and retained both reviews for TASK-29. The previous exception does not apply. No production change is authorized by this handoff.

## Proposed first change

Review the [TASK-29 scope](IMPLEMENTATION.md#task-29--identity-and-sessions) against REQ-05 and REQ-25, the [client contract](../04-design/contracts/client.openapi.yaml), [identity flow](../04-design/API_DESIGN.md#identity-and-account-recovery), [authorization matrix](../06-security/ACTIONS.csv) and [transaction rules](../04-design/PHYSICAL_HANDOFFS.md#identity-and-recovery).

Start with `guest.start`, `registration.start` and the registration branch of `identity.exchange`. Use a test-only verified-email adapter. Keep the current health listener unchanged until a separate ingress decision. Defer sign-in, real providers, recovery delivery, session transport, UI integration and client generation. Session invalidation models constrain later work; they do not authorize those routes.

## Questions for the architecture reviewer

1. Can Identity own the outer transaction and call the channel owner with the same transaction context? Require one account, one unique verified provider identity, one default channel, one active owner membership and one initial session, or no changes including challenge consumption.
2. Specify the uniqueness constraints, lock order, conflict response and retry behavior. Test a concurrent completion of one challenge and two challenges for one verified subject on disposable PostgreSQL. Never link accounts on collision. The TASK-28 migration test covered a different schema.
3. Define how a verified initiation context scopes an idempotency key and request digest before login. Distinguish an actual replay from a fresh exchange. Do not replay a stored credential or create a second account after a lost response.

## Questions for the security reviewer

1. Require explicit request binding, browser origin and CSRF checks, server-side abuse decisions and a bounded host-only `lumio_guest` cookie with `Secure`, `HttpOnly`, `SameSite=Lax` and `no-store`. Verify actual headers and expiry in the intended transport before enabling it. A guest cannot prove ownership or obtain paid access.
2. Bind proof to one challenge, method, subject, purpose and initiating context. Recheck the exclusive deadline and consumption under lock. Require a denial with no effect for stale, swapped or already consumed evidence. Verify redaction of challenge material, cookies and session values on every output path.
3. Review suspension, recovery and logout against generation changes. Require recent authentication for mass revocation. Define outage behavior, enumeration resistance, session renewal and dependent playback rechecks. No reliance on UI or cached authorization.

## Registration concurrency: evidence required

Run competing exchanges in different PostgreSQL sessions. Identify the holder and waiter by backend PID, observe the wait in PostgreSQL before releasing the holder and inspect committed state from a new connection. A timing delay or two sequential successes do not establish contention.

| Case | Required observation |
|---|---|
| Same challenge, first transaction commits | One consumption and one linked account graph. The waiter cannot issue another session. |
| Different challenges, same verified provider subject | Only one identity survives. The losing transaction leaves no orphan account, membership, channel or session and does not consume its challenge. No automatic linking. |
| Holder rolls back before expiry | The waiter can complete; the surviving identity and returned channel and session belong to the waiter. |
| Challenge row or provider identity blocked across expiry | Observe the wait while the challenge is valid. After expiry roll back the holder, commit the waiter's denial and verify neither participant left registration effects. |
| Failure after writes | A new connection sees the original unconsumed challenge and no registration effects. A retry can create exactly one account graph. |

These are tests of transaction invariants, not [command replay](../04-design/API_DESIGN.md#commands-and-errors). A rejected second exchange must not be mistaken for the handling of a transport retry with the same idempotency key. Review the two contracts separately.

**2026-12-14 evidence:** the [native registration experiment](../../research/identity/README.md#native-registration-experiment) met the observations above twice on PostgreSQL 18.7. Reviewers should compare the reduced fixture with the proposed transaction across Identity and Channels. No production migration or service integration was tested.

### Negative control: action substitution

On 2026-12-14 the initial offline session model accepted `session.end` as the policy for a mass revocation request. With two active synthetic sessions and no recent-authentication fact, the operation returned 200 and both sessions subsequently resolved to 401. This was a fixture defect, not an exposed Core endpoint. Require each operation to select its own policy. Test mismatched actions from the same realm, not just unknown or foreign actions. Reject without modifying the generation, either session or effect counts.

**Retest:** the corrected fixture returned 403 for the same input. The state snapshot was unchanged and both sessions remained valid. The positive control with the fixed action and recent authentication invalidated both sessions. These results apply only to the in-memory model.

## Evidence and return

Run the [offline fixtures](../../research/identity/README.md) and record the exact revision or file hashes inspected. TEST-50 offline models do not establish HTTP, provider, persistence or browser behavior. TEST-26, TEST-38 and TEST-53 remain open. Record missing evidence and conditions separately from completed checks.

| Decision | Reviewer, independence and date | Evidence and disposition |
|---|---|---|
| Architecture | Pending | Pending |
| Security | Pending | Pending |
| Owner approval for scoped implementation | Pending | Pending |

Return findings with affected paths, severity, reproduction, required corrections and retest evidence. Record each review separately. AI feedback is advisory only. Until blockers are resolved, continue research only; do not change the production route inventory, database or credentials.
