# TASK-28 · Independent review handoff

Prepared 2026-12-13. **Historical handoff; retain the checklists, not the former approval workflow.** The [subsequent owner decision](ARCHITECTURE_REVIEW.md#task-28-first-change-review) waived external reviews for TASK-28 only. No independent sign-off was received. The original instructions and blank record below are retained for traceability.

**Evidence revision:** `a98cd782f72b5c6403c5a2ce6399a6877eb2b090`. This includes the earlier `9021fa8` runtime and database evidence, the `a34b1d3` criteria and both supplementary probes. This cover sheet was added afterwards. Review the evidence revision, not a moving branch.

## Instructions

1. Read the [owner scope](IMPLEMENTATION.md#task-28--core-foundation) and [first-change criteria and rollback](ARCHITECTURE_REVIEW.md#task-28-first-change-review). The proposed change is one local Core scaffold. Business routes, client generation, provider credentials, persistent business data and deployment are excluded.
2. Complete the relevant checklist below. Record evidence paths and distinguish inspection from tests personally run. Use **supported**, **blocked** or **unverified** for each item. A verified experiment is not proof of future application behavior.
3. Return one copy of the [review record](#review-record) per discipline. Identify what must change before coding versus what must be demonstrated in the first implementation. Do not return credentials or raw captures.

The local archive contains this sheet, the listed engineering documents and the Laravel Go research directory. It is not a full checkout. Follow references outside that subset in the repository at the evidence revision. Review scripts before execution. Use an isolated Linux arm64 Docker environment, synthetic inputs and no live services. The health build downloads dependencies; the logging runner requires the pinned local image. See each README for prerequisites.

## Architecture checklist

- [ ] **A1 — Effective entry point.** Compare the [health control and strict variant](../../research/laravel-go/health-probe/README.md). Decide whether retaining the internal `GET|HEAD` registration is acceptable when only literal `GET /up` reaches it. Identify every serving path that must apply the guard. Check storage mounts, static delivery, debug mode and listener configuration.
- [ ] **A2 — Module and build.** Check [engineering boundaries](../13-development/ENGINEERING.md) and the [revised client direction](../adr/011-frontend-boundaries.md). Require one backend-only Core module, no research imports, no active sample jobs or routes, and separate reproducible type-checked React builds without public delivery.
- [ ] **A3 — State and rollback.** Inspect [PostgreSQL 18.7 evidence](../../research/laravel-go/phase1-postgres.md). Verify that only test schemas are disposable, boot requires no database, and reverting the scaffold needs no business data migration. Host-native execution is not required for this scope.

## Security checklist

- [ ] **S1 — Fail closed.** Inspect the [strict entry point](../../research/laravel-go/health-probe/strict_main.go.tmpl). Evaluate debug, non-loopback binding, alternate CLI entry, encoded paths, queries, `HEAD` and `OPTIONS *`. Distinguish a post-exit closed port from an observed absence of transient listeners.
- [ ] **S2 — Log provenance and loss.** Compare the [framework control](../../research/laravel-go/phase1-runtime.md) with the [five-field experiment](../../research/laravel-go/log-policy/README.md). Check spoofed IDs, duplicate keys, nested attributes, startup failures and fallback streams. Specify how to detect loss and stop appending to a damaged sink after a partial write. The two probes are not integrated.
- [ ] **S3 — Authority.** Compare the [scope recorder](../../research/laravel-go/phase0-scope.md) and [authorization rules](../06-security/AUTHORIZATION.md). Confirm that missing or revoked authority prevents protected effects. Distinguish synthetic checks from real membership, credential and revocation behavior. Scope TEST-10 against the [threat model](../06-security/THREAT_MODEL.md).

Optional reproduction from the archive root:

```sh
sh research/laravel-go/health-probe/run.sh
sh research/laravel-go/log-policy/run.sh
```

The health runner should exit zero with `COMBINED control_exit=1 strict_exit=0 expected=ok`. The direct control must fail with four conflicts. The log runner should finish three normal runs and a race run. A missing prerequisite is not a pass.

## Review record

Copy this section separately for architecture and security. Leave the original blank.

| Field | Reviewer response |
|---|---|
| Discipline, reviewer, independence or conflicts, date | |
| Full evidence revision inspected | |
| Disposition: recommend proceeding / request changes / insufficient evidence | |
| Checks personally executed, environment, outcomes and skipped checks | |
| Residual risks and first-implementation acceptance conditions | |
| Reviewer confirmation and reference to the original review | |

| Check ID | Status | Evidence path and location | Finding and consequence | Blocking before coding? | Required action, owner and retest |
|---|---|---|---|---|---|
| | | | | | |

Use one row per check, plus additional rows for distinct findings. Return the records to the project owner. Record both decisions and the resolution of blockers in the [decision table](ARCHITECTURE_REVIEW.md#task-28-first-change-review) before requesting separate owner authorization. AI advisories are not independent sign-off.
