# TASK-29 · Identity research

2026-12-14 · Isolated research for [REQ-05 and REQ-25](../../docs/00-project/PRD.md), not a reusable authentication library. See the [independent review handoff](../../docs/specifications/TASK_29_HANDOFF.md). The baseline is `fe842c0`. These tests neither start Core nor register routes.

## Offline model results · 2026-12-14

Python 3.14.6 on macOS arm64: 40 tests passed with warnings treated as errors. The registration suite also passed 30 consecutive runs. File hashes identify the tested fixtures independently of the accepted application baseline.

| Fixture | Tests | SHA-256 |
|---|---:|---|
| Guest | 10 | `498a9906c0b98bcd56dd196e979db3c10ae9606e232c1f77c337452271b2305f` |
| Registration | 17 | `4c1e5bfd33db13f3738bbcf3b6ec4885a64e494d8dd3cb93b419c195b8689e17` |
| Session | 13 | `df0109f738d357e0ed8e3a857c9b564caacccd4e54698e3dfc6508d21986956e` |

Review exposed default-allow guest inputs, interchangeable same-subject proofs and a caller-selected logout policy. The revised models reject missing guest facts, cross-challenge proofs and action substitution. Registration rechecks the subject and deadline after acquiring the lock. A forced subject change or expiry during verification left the challenge unconsumed and created no account records. The [action substitution control](../../docs/specifications/TASK_29_HANDOFF.md#negative-control-action-substitution) was reproduced before and after correction.

## Offline reproduction

From the repository root with Python 3.14.6, no credentials, database or network:

```sh
python3 -B -W error -m unittest discover -s research/identity -p '*_test.py' -v
shasum -a 256 research/identity/*_test.py
```

The models use explicit test clocks. Durations are fixture values, not product policy. The guest and session models read the [action matrix](../../docs/06-security/ACTIONS.csv); they cannot independently validate its business rules.

| Model | Invariant to challenge | Not established |
|---|---|---|
| [Guest](guest_test.py) | No account authority; invalidate at the exact expiry instant. Missing authority must not permit effects. | Cookie issuance, origin checks, paid grants or distributed invalidation |
| [Registration](registration_test.py) | A challenge can complete once. One verified subject creates one account, default channel, owner membership and initial session. Inject a failure after each staged write and before publication. | Database constraints, isolation, durable commits, delivery or a production email policy |
| [Session](session_test.py) | Logout affects the current session; mass revocation requires recent authentication. Recovery invalidates prior generations and must not unlock suspended accounts. | Real provider verification, timing parity, bearer transport or playback rechecks |

The registration fixture serializes changes under a process-local lock and publishes a staged copy. Its barrier puts competing callers past verification before either can commit. This tests a model of the invariant, not PostgreSQL behavior. All three models are independent; they do not share a session store. A status number in a fixture is not a tested HTTP mapping. Account and challenge identifiers are synthetic. Do not use these fixtures to issue credentials.

See the [proposed transport](../../docs/04-design/API_DESIGN.md#identity-and-account-recovery) and [persistence rules](../../docs/04-design/PHYSICAL_HANDOFFS.md#identity-and-recovery) before comparing outcomes. Idempotent command replay, real abuse limits, CSRF, credential redaction, provider integration, locales and account-level stream limits remain unverified. This is partial TEST-50 research only.

## Native registration experiment

The separate [PostgreSQL fixture](postgres/registration.sql) starts **after** a simulated provider has verified a subject. It uses synthetic references and reduced tables, not the account schema or a deployable migration. Its [driver](postgres/races.py) tests a second attempt to exchange a challenge, not a retry of a command. There is no idempotency-key store here.

2026-12-14 · macOS arm64, Docker 29.10.1, Python 3.14.6, PostgreSQL 18.7 (`180007`). From the repository root use the [runner](postgres/run.sh) with a trusted local Docker Unix socket and the following image already present. No pull, DSN, external provider or host database is needed.

```sh
docker image inspect --format '{{.Id}}' postgres@sha256:64c8b0d31e4ab6ea665e8426ea406a94bf52de3c05b3a4a8bf713704eefa9328
sh research/identity/postgres/run.sh
shasum -a 256 research/identity/postgres/registration.sql research/identity/postgres/run.sh research/identity/postgres/races.py
```

The first integration attempt failed because the restricted role could not read `data_directory`. The disposable administrator now checks that setting before the driver starts. No additional role privileges were granted. Two consecutive runs of the corrected runner passed all nine cases:

| Cases | Observations |
|---|---|
| Registration contract, unique subject, binding rechecks | One consistent account, identity, default channel, owner membership and session. Replay, duplicate registration and mismatched or expired challenges produced no extra records. Expired, suspended and stale-generation sessions did not count as active. |
| Same challenge, competing challenges for one subject, holder rollback | The committed winner matched the returned identifiers. A losing second challenge remained unconsumed. When the holder rolled back, the waiter succeeded. |
| Deadline during challenge lock or identity insertion | The waiter was blocked while still eligible. After expiry and holder rollback the waiter committed a denial, leaving no account or consumed challenge. |
| Fault injection and retry | Errors after each of seven write stages left the challenge available and no partial registration. Each retry succeeded. |

Both runs passed relation and key checks, reported zero residual user schemas, tables and relations, and verified container removal. The container used `network=none`, no TCP listener and a temporary memory-backed data directory. An uncatchable kill can interrupt cleanup; inspect the `lumio.research=identity-registration` label before removing any confirmed leftover. A local socket forwarding to another daemon is outside the trust model. No crash recovery, load, multi-node or production-schema claim is made.

| Tested file | SHA-256 |
|---|---|
| `registration.sql` | `41514e0712dfac215ebfeecebc6e89e7d5c311048eec56e49c2e6340103c1cc1` |
| `run.sh` | `46e38ab46fe23cd60d98e32d0cb05978fb9287953567c96406c18429dfa5d80d` |
| `races.py` | `6d8ddc357a1bf097fedf7046699dd0c0bb90de2a9bbbc4830986881a3731f26b` |

The [review criteria](../../docs/specifications/TASK_29_HANDOFF.md#registration-concurrency-evidence-required) require observing a lock wait, not inferring a race from elapsed time. The observer must identify the blocking backend before the holder is released. A rollback by the driver after a returned denial could erase evidence of unintended writes. Commit those returned outcomes and verify the result on a separate connection. For an injected SQL error, verify that the aborted transaction left no business rows or challenge consumption. Sequence numbers may have gaps; they are not evidence of orphaned accounts.
