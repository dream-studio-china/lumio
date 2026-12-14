# TASK-28 · Local foundation acceptance

**Accepted by the project owner on 2026-12-14.** This record covers the [five foundation steps](IMPLEMENTATION.md#task-28--core-foundation), not deployment or TASK-29. The [review exception](ARCHITECTURE_REVIEW.md#task-28-first-change-review) waived two external reviews for this task only. AI findings are advisory. Retain the [original checklist](TASK_28_HANDOFF.md) as history.

## Candidate and reproduction

The baseline is `c5115545ea07eec94613449a371c51857d71748f`, not the candidate. The uncommitted candidate tested on 2026-12-13 has 36 application inputs with digest `616600f67fc095282b5f60174a8b0b760af41637676d5d6614f636368ce42930`. Recompute from the repository root with no local source additions. The digest includes the Core README, both workspaces, test scripts and lockfiles, not generated files or this report.

```sh
git ls-files -co --exclude-standard -- apps scripts/frontend package.json package-lock.json |
  LC_ALL=C sort | xargs shasum -a 256 | shasum -a 256
```

Use synthetic inputs only. Run the [Core commands](../../apps/core/README.md#build-and-check) with Go 1.27.5 on Linux arm64. The verification image is `golang@sha256:69a66737734b5ce5a8fd0d5f4a6f2cfa052d4c5771d9617947b0603680551deb`. Download and verify modules before disabling external networking. Use read-only sources and an executable temporary filesystem for subprocess tests. Run the [frontend commands](../13-development/ENGINEERING.md#frontend-builds) on macOS arm64 with Node 22.23.1 and npm 10.9.8. Cold caches require network access.

```sh
# Additional checks from the repository root
(cd apps/core && GODEBUG=panicnil=1 go test -mod=readonly -race -count=1 ./internal/safelog)
sh apps/core/scripts/check-postgres.sh
python3 research/planning/check.py
python3 research/authorization/check.py
```

The [PostgreSQL runner](../../apps/core/scripts/check-postgres.sh) pins PostgreSQL 18.7, generates its own short-lived credentials and uses a private loopback network. Ordinary Go tests skip the three database tests; require the separate runner's explicit pass lines and cleanup result.

## Results

| Check | Evidence and interpretation |
|---|---|
| Core | Module verification, formatting, vet, tests, race detection and the alternate nil-panic mode passed. No research, pgx, database test or PostgreSQL driver package was found in the executable dependency list. Two builds with distinct empty caches, trimmed paths and VCS stamping disabled gave SHA-256 `f0105afa271a1e8c077df93d355c431f733634556de72005c40ac0e875ec9010` on Linux arm64. |
| Client builds | Two clean offline installs and builds after restoring the client patch produced identical output hashes. All 58 artifact tests passed in both runs. Earlier runs with 48 cases predate review fixes. |
| Authorization | The test-only kernel models `submission.edit`, including same-token revocation and authority outages. Seven offline matrix checks passed across 69 actions. The listener rejects the fixture path. |
| Database | The reconstructed runner rejected a missing guard with exit 2. All five named checks passed, including identity validation, fresh-connection rollback, replay, lock contention and role restrictions. Zero residual schemas or user tables. The runner verified removal of its own data volume. |
| Planning and contracts | The planning check covered 13 tasks, 28 requirements, 69 actions and five invalid plans. [Offline contract checks](API_REVIEW.md#test-44-and-test-45--offline-evidence) passed on Python 3.14.6 for 45 client, 12 staff and 12 internal operations, five events and 128 examples. No operation was activated. |

## Rollback drill

In a disposable local clone at the baseline, stage the scoped files and save `git diff --cached --binary` outside the clone. After stopping the test processes and removing generated artifacts, reverse that patch with `git apply --index -R`. Verify a clean working tree and compare `git write-tree` to the baseline tree `9a7de6dd3bf94199e4a5157263544a3a52856606`. The baseline predates the applications, so it has no Core binary to rebuild. Reapply the patch, compare the candidate tree, then repeat the builds and isolated tests. Never run the reverse operation on the owner's working tree.

The reverse and forward tree comparisons passed. After reconstruction, all 58 client tests, Go vet, standard and race suites, and the separate PostgreSQL runner passed. The Core binary and both clients' artifact hashes matched the earlier builds. A whitespace check flagged the upstream license's final blank line; the original notice was retained byte-for-byte. All other files passed that check.

An earlier whole-host volume comparison failed during overlapping disposable runs. This was not evidence of a specific leak or proof of cleanup. The final check records and verifies the exact anonymous volume attached to the database container. No unrelated volumes were removed.

## Review and remaining limits

Final AI review identified an unexercised source rollback, ambiguous HTML and mixed bundle checks, and incomplete validation of runner-generated identities. The client checks now require one manifest member and one generated script, rejecting comments and extra script forms. The database tests require matching lowercase hexadecimal identity suffixes and the generated password format before checking the DSN. The earlier [step evidence](../STATUS.md#phase-1--core-foundation) also records the blocked logging sink and the scope of the authorization evidence.

- An internal framework HEAD registration remains behind the sole guard. Never expose the kernel directly. Process probes do not audit every possible network call or filesystem read.
- Synchronous diagnostics can stall requests. Forced shutdown abandons in-process cleanup; a complete log write does not prove durable storage.
- Authentication, authority, protected effects and migration data are fixtures. No real identity provider, multi-node revocation, production schema or recovery of business data was tested.
- The two browser shells are not authenticated products. Chromium smoke tests do not establish Safari compatibility, mobile support or staff authorization. The artifact checker targets controlled build output, not arbitrary hostile HTML.

## Owner decision

On 2026-12-14 the owner explicitly accepted the local foundation through `fe842c0d2df99531fa01ff05f093a98078b48cb4`. Its 36 application inputs matched the tested digest above. Acceptance does not approve an ADR, release, new route, provider credential, business migration or subsequent task. The owner retained both independent reviews for [TASK-29](TASK_29_HANDOFF.md).
