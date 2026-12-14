# TASK-29 · Offline identity models

2026-12-14 · Isolated research for [REQ-05 and REQ-25](../../docs/00-project/PRD.md), not a reusable authentication library. See the [independent review handoff](../../docs/specifications/TASK_29_HANDOFF.md). The baseline is `fe842c0`. These tests neither start Core nor register routes.

## Observed results · 2026-12-14

Python 3.14.6 on macOS arm64: 40 tests passed with warnings treated as errors. The registration suite also passed 30 consecutive runs. File hashes identify the tested fixtures independently of the accepted application baseline.

| Fixture | Tests | SHA-256 |
|---|---:|---|
| Guest | 10 | `498a9906c0b98bcd56dd196e979db3c10ae9606e232c1f77c337452271b2305f` |
| Registration | 17 | `4c1e5bfd33db13f3738bbcf3b6ec4885a64e494d8dd3cb93b419c195b8689e17` |
| Session | 13 | `df0109f738d357e0ed8e3a857c9b564caacccd4e54698e3dfc6508d21986956e` |

Review exposed default-allow guest inputs, interchangeable same-subject proofs and a caller-selected logout policy. The revised models reject missing guest facts, cross-challenge proofs and action substitution. Registration rechecks the subject and deadline after acquiring the lock. A forced subject change or expiry during verification left the challenge unconsumed and created no account records. The [action substitution control](../../docs/specifications/TASK_29_HANDOFF.md#negative-control-action-substitution) was reproduced before and after correction.

## Reproduction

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
