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

**2026-12-14–15 evidence:** the [native PostgreSQL experiments](../../research/identity/README.md#native-postgresql-experiments) met the observations above twice on PostgreSQL 18.7. Reviewers should compare the reduced fixture with the proposed transaction across Identity and Channels. No production migration or service integration was tested.

### Negative control: action substitution

On 2026-12-14 the initial offline session model accepted `session.end` as the policy for a mass revocation request. With two active synthetic sessions and no recent-authentication fact, the operation returned 200 and both sessions subsequently resolved to 401. This was a fixture defect, not an exposed Core endpoint. Require each operation to select its own policy. Test mismatched actions from the same realm, not just unknown or foreign actions. Reject without modifying the generation, either session or effect counts.

**Retest:** the corrected fixture returned 403 for the same input. The state snapshot was unchanged and both sessions remained valid. The positive control with the fixed action and recent authentication invalidated both sessions. These results apply only to the in-memory model.

## Command replay and transport: evidence required

[Command identity](../04-design/API_DESIGN.md#commands-and-errors) is separate from a repeated challenge exchange. Before login the server must bind the key to a recognized initiation context and action. Reviewers should require observations for each row below. A stored outcome reference must never be a reusable credential.

| Case | Required observation |
|---|---|
| Missing or malformed `Idempotency-Key` | Reject without state or effect changes. |
| Same key in a different context or action | Independent command identity with no shared anonymous namespace. |
| Same key and canonical request | One effect; the duplicate resolves the recorded outcome or is retryable. |
| Same key with changed content | Conflict without an effect or disclosure of the earlier result. |
| Authority withdrawn before replay | Deny without disclosing the prior outcome. |
| Credential-bearing success replayed | Neither the replay record nor the response exposes the cookie or session credential. The exact response needs an architecture decision. |
| Command record expired | Natural uniqueness still prevents duplicate accounts, sessions or challenge reuse. |

For [browser transport](../04-design/API_DESIGN.md#identity-and-account-recovery), require an actual HTTP check of the issued headers: host-only `lumio_guest` with `Secure`, `HttpOnly`, `SameSite=Lax`, a bounded lifetime matching the server deadline, `Cache-Control: no-store`, trusted-origin and CSRF rejection, and absence of cookie, token and proof values from logs, URLs and errors. Only the designated issuance locations may carry them: the `guest.start` cookie header and the `identity.exchange` success field. Offline models can only constrain these rules.

**2026-12-15 offline evidence:** the [idempotency and transport fixtures](../../research/identity/README.md) cover the rows above only as synthetic plain data. Review corrections rejected cross-context guest cookies, duplicate security credentials, false integer lifetimes, reconstructible synthetic credentials and digest/body mismatches under in-flight mutation. The exact replay response for a credential-bearing command remains an open architecture question; the fixture asserts only that no reusable secret is returned and no second effect occurs.

**2026-12-15 native evidence:** seven command-identity cases in the [native PostgreSQL experiments](../../research/identity/README.md#native-postgresql-experiments) passed twice on a reduced schema. Observations included real command-identity lock waits, committed replay and conflict outcomes checked from fresh connections, rollback release, mid-wait revocation and expiry, injected failure retry and natural uniqueness after deleting the command row. Completion rechecks the initiation context with a fresh clock after challenge or provider-identity waits; revocation or expiry there denied completion and the caller rolled back the entire transaction with no committed graph, challenge consumption or command row. Assertion failure diagnostics are sanitized rather than serializing unexpected values. The fixture enforces canonical digest format and comparison but does not derive HTTP-level digests. It models only committed successful command outcomes; rejected transactions roll back their pending claims, and no retention policy or production schema was tested.

**2026-12-15 real transport evidence:** the [loopback HTTP and browser experiment](../../research/identity/README.md#real-http-and-browser-transport) ran 29 raw HTTP tests and two consecutive headless Chrome runs against a disposable synthetic server. Raw checks covered issued headers, host-only cookie attributes and exclusive expiry, exact-origin and context-bound CSRF/cookie rejection, duplicate headers, bounded body reads, sentinel redaction, abuse-limit ordering and ambiguous proof-delivery failure without credential reuse or orphan binding. Browser checks covered raw `Set-Cookie`, cookie jar and `document.cookie`, missing-CSRF and cross-origin attempts without state change, body-only bearer token, out-of-band mode-`0600` proof file, consumed-challenge denial with a fresh `Idempotency-Key` (not same-key command replay) and real expiry removal, with sanitized output and signal-safe cleanup. Review required header prechecks before body reads, removing an HTTP proof route, counting failed attempts before proof/conflict decisions, strict output/environment sanitation, no credential reuse after delivery failure, exact status assertions and browser raw-header/cross-origin checks; all were corrected and rerun. The fixture uses shared synthetic bootstrap context/CSRF tokens per disposable server and does not model per-client context isolation, expiry/rotation, distributed abuse controls or fail-closed authority outage. This does not establish public HTTP/TLS, CORS preflight, cross-site navigation, production route behavior or real provider/credential handling; the same loopback server and entry scope still require validation after implementation.

**2026-12-15 native session evidence:** six session and recovery-generation cases in the [native PostgreSQL experiments](../../research/identity/README.md#native-postgresql-experiments) passed twice on a reduced schema. Observations covered active, expired, revoked, suspended and stale-generation sessions; `forbidden` for suspended accounts; unavailable `NULL` recent-authentication evidence as retryable rather than forbidden; single-session logout; mass revocation advancing the account generation; recovery consuming pending unexpired account challenges and advancing the generation once; stale-generation sign-in rejection even with a lagging pending challenge; account-first lock serialization between recovery and mass revocation; and deadline recheck after an account-lock wait. Review corrected suspended outcomes, separated unavailable recent-authentication evidence from denial, and added sign-in exchange coverage for stale generations. The fixture stores no raw proof or credential and does not validate real provider delivery, token transport, locale, multi-node behavior, throughput or a production migration.

## Review candidate

The review candidate is identified by the exact file hashes in [evidence.sha256](../../research/identity/evidence.sha256); a branch name or working-tree state is not the candidate. The [research index](../../research/identity/README.md) records the reproduction commands and per-suite limits. From the repository root:

```sh
shasum -a 256 -c research/identity/evidence.sha256
python3 -B -W error -m unittest discover -s research/identity -p '*_test.py' -v
python3 -B -W error research/identity/http/http_test.py -v
python3 -B -W error research/identity/http/browser_probe.py
sh research/identity/postgres/run.sh
```

The browser probe requires Node, system Chrome and the existing ignored `research/viewer-prototype/node_modules/playwright-core` (or `LUMIO_PLAYWRIGHT_CORE`); the PostgreSQL runner requires Linux arm64 Docker and the pinned local PostgreSQL 18.7 image; run it twice for consecutive native evidence. No external provider, database or network service is contacted.

| Evidence | Observed result | Scope not established |
|---|---|---|
| Offline identity models | 72 tests passed on Python 3.14.6 | Synthetic in-memory state, no HTTP, provider or database constraints |
| Loopback raw HTTP | 29 tests passed on Python 3.14.6 | Loopback probe server only; no TLS, CORS preflight or production routing |
| Headless Chrome probe | 11 PASS checks, two consecutive runs on Chrome 158 | Loopback synthetic fixture; no production cookie issuance, public HTTP/TLS or broader browser matrix |
| Native PostgreSQL 18.7 | 22 cases, two consecutive runs | Reduced synthetic schema; no production migration, throughput, crash recovery or multi-node behavior |

Coverage against the [TASK-29 task matrix](IMPLEMENTATION.md#task-29--identity-and-sessions): TEST-50 has partial offline, loopback HTTP/browser and reduced native evidence; TEST-53 has reduced native evidence for registration, command identity and session/recovery generation transitions; TEST-38 retains the offline matrix check and transport realm checks; TEST-26 remains open because provider methods, locale and account-level stream limits are not implemented.

Open decisions requiring review before production code:

- Identity/Channels transaction ownership and the channel handler contract, the authority linearization point across claim and completion checks, final uniqueness constraints, lock ordering, indexes and conflict mapping. The reduced fixture's permanent membership primary key conflicts with preserving revoked membership history or re-joining, and `DATA_DICTIONARY.md` does not yet define the default-channel mapping; resolve both in the production schema.
- Exact lost-response and replay outcomes for credential-bearing guest and exchange commands while sign-in remains disabled; replay results must stay credential-free. Command-identity storage, retention and multi-node coordination remain open.
- Production transport choices: cookie/bearer boundary, per-client context and CSRF bootstrap with expiration and rotation, trusted-origin configuration, TLS/public host and proxy redaction, CORS, distributed abuse limiting and fail-closed authority outage behavior.
- Recent-authentication source and lifetime for mass revocation, recovery-start timing and enumeration resistance, session renewal, dependent playback rechecks, revocation before cache or key access, multi-node invalidation and provider-only recovery or email delivery.
- Provider adapter isolation and verification, production schema, migration, cleanup/retention policy, performance validation and full REQ-25 provider/locale/stream-limit scope.

**Advisory pre-review · 2026-12-15 (not independent sign-off).** Fresh-context architecture and security advisory reviews of the candidate prompted the completion-time authority rechecks, proof-delivery no-reuse correction, exact 403 and fresh-key/CORS wording, sanitized assertion diagnostics, and dependency pinning in the evidence manifest. Their remaining points are the open decisions above. Advisory findings do not fulfill the retained independent reviews or authorize implementation.

## Evidence and return

Run the [evidence manifest and fixtures](../../research/identity/README.md) and record the exact file hashes inspected. TEST-50 fixture and loopback evidence does not establish production HTTP, provider, persistence or browser behavior. TEST-26, TEST-38 and TEST-53 remain open. Record missing evidence and conditions separately from completed checks.

| Decision | Reviewer, independence and date | Evidence and disposition |
|---|---|---|
| Architecture | Pending | Pending |
| Security | Pending | Pending |
| Owner approval for scoped implementation | Pending | Pending |

Return findings with affected paths, severity, reproduction, required corrections and retest evidence. Record each review separately. AI feedback is advisory only. Until blockers are resolved, continue research only; do not change the production route inventory, database or credentials.
