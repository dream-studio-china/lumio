# Verification strategy

Proposed · 2026-12-12 · DES-28. The [implementation plan](../specifications/IMPLEMENTATION.md) identifies the first deliveries. Use the [review record](../specifications/ARCHITECTURE_REVIEW.md) for readiness. Maintain distinct evidence for models, actual adapters and end-to-end behavior.

## Evidence by change

| Change | Smallest useful check | Additional evidence before accepting the affected behavior |
|---|---|---|
| Contract or action | Validate schema, action, realm, resource, guard and positive and negative examples | Compare real status, headers, redaction and body with the exact operation. Test missing authority and cross-account access. |
| Domain rule | Table-driven boundary tests with a controlled clock, including the exact expiry instant | Repeat against persistence. Inject interruption between dependent effects. Verify state with a fresh connection. |
| Migration or transaction | Apply to an empty disposable database, rerun and upgrade a previous fixture | Exercise separate native PostgreSQL connections with controlled barriers and both commit orders. Validate rollback or forward repair and representative plans. |
| Job or event | Replay, reorder, omit and reject malformed input | Kill a worker after object writes and before completion. Reclaim, inspect digests, reject stale work and verify one visible effect after restart. |
| Viewer or delivery | Exercise eligible, denied, unknown and withdrawn states | Safari native HLS and hls.js across rotation, pause, seek, renewal, preview expiry and rendition switch. Compare cold and warm origin reads. Separate buffered playback from final authorized fetch. |
| Payments and settlement | Simulate duplicate and reversed events, partial failures and changed eligibility | Reconcile statements, funding, grant sources, point lots and manual batches. Use a provider sandbox before activating that adapter. |
| Infrastructure | Validate configuration and safe failure with no provider credentials | Isolated restore of database, media and key references. Reconcile prior withdrawals before enabling traffic. Exercise rollback and spend limits. |

## Checks available now

Run [frontend checks](../13-development/ENGINEERING.md#frontend-builds) from the repository root, separately from Core. Check each workspace's HTML entry, manifest and bundle in its own output tree. A successful build does not demonstrate staff authorization. The historical Vue navigation probe does not exercise these React clients.

Run the [Core build checks](../../apps/core/README.md#build-and-check) from `apps/core`. At TASK-28 step 3, check the effective framework inventory separately from the loopback HTTP surface. The kernel can answer HEAD internally; a HEAD success at the listener is a failure. The [process test](../../apps/core/health_integration_test.go) uses synthetic settings, seeded public files and a loopback connection counter for the supplied database, Redis and tracing endpoints. This is not a system-wide audit of network or filesystem access. Request error tests use in-memory recorders and manifest tests use isolated files. Do not count the research probes as application integration tests.

Run from the repository root. The [API review](../specifications/API_REVIEW.md) defines the disposable Python environment for the contract and replay checks. The planning and authorization checks require only the standard library.

```sh
python3 research/planning/check.py
python3 research/authorization/check.py
python3 research/contracts/check.py
python3 research/contracts/replay.py
```

Use the corresponding instructions for [database fixtures](../specifications/DATABASE_REVIEW.md), [Laravel Go publication and TEST-55 starter checks](../../research/laravel-go/README.md), [encrypted media](../../research/media/README.md) and [local playback](../../research/playback/README.md). A skipped native test remains pending. Keep disposable databases, synthetic footage, generated keys and dependency caches outside tracked files.

## Proposed automation after scaffolding

- On relevant changes, run the checks above, formatting, lint, type checks, unit tests, package dependency checks, static analysis, secret and dependency scans. In each active Go module run go vet and go test. Enable the race detector on a supported runner and run bounded fuzz tests for parsers, scope resolution, replay inputs and money conversion. Save minimized non-sensitive regressions.
- Run native integration tests against isolated PostgreSQL and Redis instances with pinned versions. Start from clean migrations. Use explicit process barriers instead of sleeps to reproduce lock ordering. Time out stalled tests and retain sanitized SQLSTATEs, affected-row counts, actor aliases, operation identities and expected balances.
- For UI changes use the selected frontend lockfile and its declared scripts. Verify keyboard navigation, responsive layouts, language switching and no duplicate network effects. Screenshots supplement behavioral assertions.
- Schedule longer media, browser, recovery and load runs separately. Use authorized environments and budgets. Do not run load or provider tests against production by default.

The [baseline targets](../LUMIO_PROJECT_CONTEXT.md#9-acceptance-targets-pending-validation-without-sla-commitments) include 95% or higher core business coverage. Report covered statements and the measured package list. Review each security-critical branch and failure path independently. Performance, recovery and coverage targets remain unverified until measured.

## Failure policy

A reproducible unauthorized read, duplicate charge, missing grant after a committed debit, revived withdrawal or exposed key blocks the affected release. Preserve evidence, stop affected writes or issuance when needed and reconcile authoritative state before retrying. Identify which tests failed, which were skipped and which passed. A healthy local model cannot override a failed integration check.
