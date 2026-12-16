# TASK-29 · Identity research

2026-12-14 · Isolated research for [REQ-05 and REQ-25](../../docs/00-project/PRD.md), not a reusable authentication library. See the [independent review handoff](../../docs/specifications/TASK_29_HANDOFF.md). The baseline is `fe842c0`. These tests neither start Core nor register routes.

## Offline model results · 2026-12-14–15

Python 3.14.6 on macOS arm64: 72 tests passed with warnings treated as errors. The registration suite also passed 30 consecutive runs. File hashes identify the tested fixtures independently of the accepted application baseline.

| Fixture | Tests | SHA-256 |
|---|---:|---|
| Guest | 10 | `498a9906c0b98bcd56dd196e979db3c10ae9606e232c1f77c337452271b2305f` |
| Registration | 17 | `4c1e5bfd33db13f3738bbcf3b6ec4885a64e494d8dd3cb93b419c195b8689e17` |
| Session | 13 | `df0109f738d357e0ed8e3a857c9b564caacccd4e54698e3dfc6508d21986956e` |
| Idempotency | 19 | `7993f79ac03a673b8b6d3ae748b9aa0637856dee7dac1de89a69dae921d6db65` |
| Transport | 13 | `4209513ea2c046772d24d3456faed43cbf0096d9c6df4ef5ff2e6aa96be711f0` |

Review exposed default-allow guest inputs, interchangeable same-subject proofs and a caller-selected logout policy. The revised models reject missing guest facts, cross-challenge proofs and action substitution. Registration rechecks the subject and deadline after acquiring the lock. A forced subject change or expiry during verification left the challenge unconsumed and created no account records. The [action substitution control](../../docs/specifications/TASK_29_HANDOFF.md#negative-control-action-substitution) was reproduced before and after correction.

The newer models were also corrected by review. Credentials were initially derived from stored record IDs and could be reconstructed from state; they now come from an opaque test-only source outside stored state and replay records. Request bodies and preconditions are frozen before digesting and execution, so an in-flight mutation cannot commit altered content under an earlier digest. Transport checks first validated CSRF against the supplied context header rather than the guest cookie's recorded context, accepted the first of duplicate security headers, and treated `True` as an integer lifetime; the revised fixture rejects each case without effects.

## Offline reproduction

From the repository root with Python 3.14.6, no credentials, database or network:

```sh
python3 -B -W error -m unittest discover -s research/identity -p '*_test.py' -v
shasum -a 256 research/identity/*_test.py
shasum -a 256 -c research/identity/evidence.sha256
```

The [evidence manifest](evidence.sha256) records the exact tested bytes for all research fixtures and the design, security and contract inputs they depend on, including the loopback HTTP/browser and PostgreSQL files referenced below.

The models use explicit test clocks. Durations are fixture values, not product policy. The guest and session models read the [action matrix](../../docs/06-security/ACTIONS.csv); they cannot independently validate its business rules.

| Model | Invariant to challenge | Not established |
|---|---|---|
| [Guest](guest_test.py) | No account authority; invalidate at the exact expiry instant. Missing authority must not permit effects. | Cookie issuance, origin checks, paid grants or distributed invalidation |
| [Registration](registration_test.py) | A challenge can complete once. One verified subject creates one account, default channel, owner membership and initial session. Inject a failure after each staged write and before publication. | Database constraints, isolation, durable commits, delivery or a production email policy |
| [Session](session_test.py) | Logout affects the current session; mass revocation requires recent authentication. Recovery invalidates prior generations and must not unlock suspended accounts. | Real provider verification, timing parity, bearer transport or playback rechecks |
| [Idempotency](idempotency_test.py) | Non-GET commands need a UUID key scoped to a recognized initiation context and action. One canonical request executes once; changed content conflicts; replays expose no reusable secret. | Native command-identity locking, real UUID randomness, retention policy or multi-node behavior. Exact credential replay response remains open. |
| [Transport](transport_test.py) | Entry mutations require a trusted origin, bound context, explicit guard facts and CSRF for presented guest cookies. The guest cookie is bounded, host-only and `Secure`/`HttpOnly`/`SameSite=Lax`; guest and bearer credentials never cross-accept. | Real browser, CORS, TLS, HTTP parser, cookie persistence, timing parity, actual CSRF cryptography or production status mapping |

The registration fixture serializes changes under a process-local lock and publishes a staged copy. Its barrier puts competing callers past verification before either can commit. This tests a model of the invariant, not PostgreSQL behavior. All five models are independent; they do not share a session store. A status number in a fixture is not a tested HTTP mapping. Account and challenge identifiers are synthetic. Do not use these fixtures to issue credentials.

See the [proposed transport](../../docs/04-design/API_DESIGN.md#identity-and-account-recovery) and [persistence rules](../../docs/04-design/PHYSICAL_HANDOFFS.md#identity-and-recovery) before comparing outcomes. Real abuse limits, browser-validated origin and CSRF enforcement, provider integration, locales and account-level stream limits remain unverified. This is partial TEST-50 research only.

## Real HTTP and browser transport

The disposable [loopback server](http/server.py) binds `127.0.0.1:0` and serves only the first three synthetic entry operations plus fixture-only `/probe` and `--proof-file` helpers. It is not production Core. Out-of-band proofs never use an HTTP route: registration writes `<challenge_id> <proof>` to a mode-`0600` file inside a private temporary directory; delivery failure never rewinds or reuses a synthetic proof value and orphan lines cannot bind or exchange. `/probe` exposes shared synthetic loopback bootstrap context and CSRF stand-ins for one disposable server, not production per-client issuance. The per-context abuse guard is a deterministic process-local fixture limit; `Idempotency-Key` is format-checked only, with replay and conflict covered by the other fixtures.

2026-12-15 · macOS arm64, Python 3.14.6, Node 22.23.1, Google Chrome 158.0.8127.109, `playwright-core` 1.66.0 from the already-installed ignored `research/viewer-prototype/node_modules`. No downloads or new dependencies. From the repository root:

```sh
python3 -B -W error research/identity/http/http_test.py -v
python3 -B -W error research/identity/http/browser_probe.py
shasum -a 256 research/identity/http/server.py research/identity/http/http_test.py research/identity/http/browser.mjs research/identity/http/browser_probe.py
```

Observed results:

- **29 raw HTTP tests passed** over real loopback sockets: exact contract headers and bodies, raw `Set-Cookie` attributes and no-`Domain` host-only cookie, exclusive clock-driven expiry, exact-origin and context-bound CSRF/cookie rejection, duplicate security headers, malformed and disabled inputs, challenge purpose and replay denials, conflict without linking, sentinel redaction from responses and logs, header prechecks before bounded body reads, slow incomplete request bounds, abuse limit consuming failed attempts before proof or conflict checks (exhausted contexts return indistinguishable 429 responses without effects), and ambiguous proof-delivery failure without credential reuse or orphan proof binding.
- **Browser probe passed twice consecutively** in headless Chrome: raw `guest.start` `Set-Cookie` attributes (`Secure`, `HttpOnly`, `SameSite=Lax`, `Path=/`, bounded `Max-Age` and UTC `Expires`, no `Domain`), `Cache-Control: no-store`, cookie hidden from `document.cookie`, cookie jar stability, missing-CSRF 403 with no state leak, registration and exchange response shapes, out-of-band mode-`0600` proof file, generic 404 for `/test/proof/...`, cross-origin browser attempt failing without proof-file or cookie change, body-only bearer token with empty web storage and unchanged URL, consumed-challenge denial of 403 with a fresh `Idempotency-Key`, real wall-clock cookie expiry, and no page/console/loopback request errors. The harness uses only fixed sanitized output and minimal child environment, strips Playwright debug variables, captures server/Node output privately and rejects proof or `synthetic-` leakage. SIGTERM during a run and during startup exited cleanly with no server, Node, Chrome profile or temporary directory remaining.

Limits: Chrome treats `127.0.0.1` loopback HTTP as a trustworthy context, so accepting a `Secure` cookie here does not validate public HTTP or TLS. No CORS preflight success path, cross-site navigation, real CSRF cryptography, provider verification, persistence, PostgreSQL or production route behavior was tested. The browser cross-origin check cannot by itself distinguish CORS rejection from application origin rejection; the raw HTTP tests separately assert the server's 403 origin enforcement. The browser check uses a fresh `Idempotency-Key` and proves consumed-challenge denial, not same-key command replay; replay semantics are covered by the offline and native fixtures. The fixture uses shared synthetic bootstrap tokens for one disposable server and does not model per-client context issuance, expiry or rotation, distributed abuse controls or fail-closed authority outage. Browser coverage is Chrome-only and depends on the existing local `playwright-core`; the fixture lifetime is 3 seconds so the pre-expiry browser flow must complete quickly.

| Tested file | SHA-256 |
|---|---|
| `http/server.py` | `08bc7dc386442e8e0c5b41be5197b0b77b0ce897a1e473c1e82d05ea3568efcc` |
| `http/http_test.py` | `c848ed7abcddfefb8f6a5630a98203e23dfea7ec8da7d9f0a02cb2008885f538` |
| `http/browser.mjs` | `46307f3ddd5fcd0cce2fbcee6cc31091f8185210f9f192f19660528d61ff1fdc` |
| `http/browser_probe.py` | `56ff49777f15b5f3c42fe7e1a03ddd85d2b35a520ba3da45ed2f833e18ef8124` |

## Native PostgreSQL experiments

The separate [PostgreSQL fixture](postgres/registration.sql) uses synthetic references and reduced tables, not the account schema or a deployable migration. Its [driver](postgres/races.py) covers three layers: a registration challenge exchange, a command-identity wrapper over `identity.exchange` using `initiation_context` and `command_identity`, and session/recovery generation transitions using `account_challenge` plus the existing account/session tables. The command fixture models committed successful outcomes only; denied, conflict and failed transactions roll back their pending claim except race losers, which commit returned replay or conflict outcomes for fresh validation. No retention TTL policy is modeled; no raw proof, credential or token is stored in the reduced schema.

2026-12-15 · macOS arm64, Docker 29.10.1, Python 3.14.6, PostgreSQL 18.7 (`180007`). From the repository root use the [runner](postgres/run.sh) with a trusted local Docker Unix socket and the following image already present. No pull, DSN, external provider or host database is needed.

```sh
docker image inspect --format '{{.Id}}' postgres@sha256:64c8b0d31e4ab6ea665e8426ea406a94bf52de3c05b3a4a8bf713704eefa9328
sh research/identity/postgres/run.sh
shasum -a 256 research/identity/postgres/registration.sql research/identity/postgres/run.sh research/identity/postgres/races.py
```

The first integration attempt on 2026-12-14 failed because the restricted role could not read `data_directory`. The disposable administrator now checks that setting before the driver starts. No additional role privileges were granted. Two consecutive runs on 2026-12-15 passed all twenty-two cases:

| Cases | Observations |
|---|---|
| Registration contract, unique subject, binding rechecks | One consistent account, identity, default channel, owner membership and session. Replay, duplicate registration and mismatched or expired challenges produced no extra records. Expired, suspended and stale-generation sessions did not count as active. |
| Same challenge, competing challenges for one subject, holder rollback | The committed winner matched the returned identifiers. A losing second challenge remained unconsumed. When the holder rolled back, the waiter succeeded. |
| Deadline during challenge lock or identity insertion | The waiter was blocked while still eligible. After expiry and holder rollback the waiter committed a denial, leaving no account or consumed challenge. |
| Registration fault injection and retry | Errors after each of seven write stages left the challenge available and no partial registration. Each retry succeeded. |
| Command contract and scope | Missing or malformed keys, digests and unrecognized, expired or revoked contexts left no command rows. The same key in a different context or action created independent rows. Completed rows held only opaque references and expiry, with matching replay and a digest conflict without disclosure. A seeded pending row returned a retryable status. |
| Concurrent command duplicate and conflict | A waiter blocked on the command-identity lock. After the holder committed, a matching digest replayed one outcome and a changed digest returned `idempotency_conflict`; both transactions committed the returned result. Fresh connections verified one account graph and one completed command row. |
| Command rollback release and authority changes | A rollback released the waiter, which completed once. Revocation during a commit wait and expiry during a rollback wait produced denials without outcome references or residual command rows. Completion rechecks the initiation context with fresh time; revocation or expiry during challenge-lock or provider-identity waits denied completion and the caller rolled back the whole transaction with no account graph, challenge consumption or command row committed. |
| Command failure retry and natural uniqueness | A fault after claim and a rollback before commit left no command or business rows; retry succeeded once. Deleting the command row to simulate retention expiry still produced a consumed-challenge denial and a `state_conflict` on a new challenge for the same subject, with no automatic linking. |
| Session resolution, logout and mass revocation | Valid sessions resolved; expired, revoked, suspended and stale-generation sessions denied. Suspended accounts returned `forbidden` with no change. `end_session` closed only its own session; repeated end denied. `revoke_all_sessions` rejected false recent authentication as forbidden and unavailable `NULL` evidence as retryable without change; true advanced the account generation, invalidated all account sessions while leaving other accounts and session rows untouched, and a fresh generation allowed a new session. |
| Recovery and stale-generation sign-in | Recovery rejected wrong purpose, context, subject, expiry, replay and suspended accounts without state change. Success consumed pending unexpired account challenges, left already-expired pending rows unconsumed, advanced the generation once, invalidated prior sessions and left other accounts untouched. Sign-in exchange succeeded before recovery, rejected a pending challenge bound to the old generation even when cleanup lagged, and succeeded with a fresh-generation challenge; suspended sign-in returned forbidden. |
| Concurrent recovery, revocation and lock deadlines | A recovery waiter blocked on the account lock behind another recovery or mass revocation; whichever transaction committed first advanced the generation once and the waiter denied. A session issuance holding the account lock made a recovery waiter block; expiring its challenge before release produced a deadline denial with unchanged generation, unconsumed challenge and a still-valid newly issued session. |

Both runs passed relation and key checks, reported zero residual user schemas, tables and relations, and verified container removal. The container used `network=none`, no TCP listener and a temporary memory-backed data directory. An uncatchable kill can interrupt cleanup; inspect the `lumio.research=identity-registration` label before removing any confirmed leftover. A local socket forwarding to another daemon is outside the trust model. No crash recovery, load, multi-node or production-schema claim is made. Command digests are computed by the synthetic driver; the database enforces canonical format, scope and comparison but does not derive HTTP-level request digests itself. Review also corrected suspended outcomes, distinguished unavailable recent-authentication evidence from denial, added the stale-generation sign-in exchange case, added completion-time authority rechecks after challenge/identity waits, and sanitized failure diagnostics; the final fixture and driver were rerun.

| Tested file | SHA-256 |
|---|---|
| `registration.sql` | `78fbe58f447d397423a5a6d5dae9b9625ec064f52ebbac0811bef4c1bab478de` |
| `run.sh` | `355f9df3e7210018c612497eb096eb3b4fa86863862a9acea069146bde80978f` |
| `races.py` | `fd348d4a469ea050d96588b0a3a5ce05e27516f6403fb6b71f8734916ad254e6` |

The [review criteria](../../docs/specifications/TASK_29_HANDOFF.md#registration-concurrency-evidence-required) require observing a lock wait, not inferring a race from elapsed time. The observer must identify the blocking backend before the holder is released. A rollback by the driver after a returned denial could erase evidence of unintended writes. Commit those returned outcomes and verify the result on a separate connection, except completion-time authority denials, which must roll back the whole transaction so no business writes or pending claim commit. For an injected SQL error, verify that the aborted transaction left no business rows or challenge consumption. Sequence numbers may have gaps; they are not evidence of orphaned accounts. Review also required rechecking authority after a rollback wait and including provider and subject in the canonical digest; both were corrected and rerun.
