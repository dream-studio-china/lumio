# Database validation and handoff

Draft · TASK-22 · DES-18 / DES-19 · 2026-12-12. Review [logical design](../04-design/DATABASE_DESIGN.md) and [dictionary](../04-design/DATA_DICTIONARY.md) against the [domain matrix](DOMAIN_REVIEW.md). Test isolated fixtures only. Use no application credentials or production data. Preserve the security and evidence requirements of TASK-21.

## TEST-35 · Single-connection integrity experiment

**Passed for the fixture subset.** Ran [constraints.sql](../../research/database/constraints.sql) twice in one isolated in-memory PGlite 0.3.14 instance reporting PostgreSQL 17.5. Both runs returned PASS. The [runner](../../research/database/run.mjs) verified the temporary videos relation was gone after each rollback. No permanent DDL or migration was applied.

Each run checks 16 expected rejections by SQLSTATE plus stale publication, rollback after grant failure, and conditional pass binding. An unexpected success or wrong error code fails the run. The fixture uses integer identities, simplified provider fields, and only the relevant columns.

| Related cases | What the fixture establishes | What remains open |
|---|---|---|
| TEST-01, TEST-32 | Reject cross-video pointers, asset and revision mismatch, duplicate revision number, and stale conditional update | Concurrent withdrawal, trust recheck, external sealing |
| TEST-14, TEST-34 | Retain two distinct receipts while rejecting duplicate funding, receipt identity, wrong order, and repeated fulfillment | Provider authenticity, partial reversals, reconciliation |
| TEST-15, TEST-27 | Reject negative balance, duplicate operation, and cross-account lot allocation. A failed grant rolls back debit and balance. | Actual parallel spending, lot expiration order, source kind validation |
| TEST-18, TEST-31 | Reject missing or repeated grant source and reused viewing identity. Conditional bind keeps the original viewing. | Cross-session races, compensation, slot failover |
| TEST-16, TEST-30 | Reject a second batch allocation for one assessment | External payment and adjustment reconciliation |

From the repository root, use a fresh temporary directory for the optional embedded dependency.

```sh
d=$(mktemp -d)
cp research/database/constraints.sql research/database/run.mjs "$d/"
(cd "$d" && npm install --ignore-scripts --no-audit --no-fund @electric-sql/pglite@0.3.14 && node run.mjs)
```

Alternatively, use a disposable native test database with a fresh connection and temporary object privileges.

```sh
psql -X -v ON_ERROR_STOP=1 -d "$LUMIO_TEST_DATABASE" -f research/database/constraints.sql
```

The native command has not been run. The local libpq installation exposes a psql 18.1 client outside PATH. A later PostgreSQL 18.7 initialization attempt failed at shared memory allocation. The Docker socket was inaccessible. The experiment does not verify the Laravel Go adapter or multi-connection behavior.

## Client 0.2 handoff experiments

TASK-27 · DES-26 · [Physical review](../04-design/PHYSICAL_HANDOFFS.md) · 2026-12-12. Ran [handoffs.sql](../../research/database/handoffs.sql) twice with [handoffs.mjs](../../research/database/handoffs.mjs) on Node 22.23.1 and PGlite 0.6.3 reporting PostgreSQL 19.0. The runner confirmed no temporary tables remained after each rollback. TEST-35 also passed twice on this engine. This is an embedded engine version, not a production version selection.

```sh
d=$(mktemp -d)
cp research/database/{handoffs.sql,handoffs.mjs,constraints.sql,run.mjs} "$d/"
(cd "$d" && npm install --ignore-scripts --no-audit --no-fund @electric-sql/pglite@0.6.3 && node run.mjs && node handoffs.mjs)
```

### TEST-53 · Conditional transitions and replay

Each run passed 22 expected SQLSTATE rejections plus conditional update and outcome assertions.

- A wrong purpose, wrong context, exact expiry or replay could not consume the recovery challenge. Advancing one account generation left the other account's session valid.
- Editing metadata preserved reservation validity. A wrong digest, wrong size, expired upload or duplicate completion returned no source. Cross-submission links, duplicate sources and duplicate draft submissions failed independently.
- Buyer, tender, confirmation uniqueness, cash currency, total and expiry guards rejected invalid commands. An already prepared order remained readable after quote expiry.
- A 30-point purchase against a 30-point balance aborted on a short lot or an injected failure after the final write. The restored balance and lot were both 30. No posting, allocation, grant, outbox entry or command result survived. The subsequent success and retries left a zero balance, one debit, one allocation, one grant, one event and two result keys. Both keys rejected reuse against another quote.

The SQL uses fixed account and object examples, simplified prices, one lot and direct function calls inside a transaction. SQLSTATE checks exercise subtransaction rollback. The fixture assumes trusted identity and object evidence. It omits actual proof verification, quotas, concurrent writers, multi-lot expiry, provider calls, cross-source entitlement expansion and service crashes.

### TEST-54 · Sample index plans

Added 10,000 generated rows per table to the functional fixtures, ran ANALYZE, inspected literal EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) plans, then counted matches without LIMIT. No planner override was used. Both runs produced these observations.

| Path | Predicate and distribution | Estimated scan rows | Total matches | Returned |
|---|---|---:|---:|---:|
| IX20 | Every tenth challenge unconsumed, due by second 3600 | 359 | 360 | 25 |
| IX21 | Account 2 has one base row plus every hundredth generated session, all unrevoked | 20 | 101 | 25 |
| IX22 | Every tenth reservation verifying, due by second 3600 | 359 | 360 | 25 |

All three plans used their named indexes. IX21 underestimates matches by about five times in this correlated sample. Recheck a large account and typical accounts with prepared plans before adding statistics or indexes. The runner checks row counts and reports plan selection. It does not require a particular plan on another engine. TEST-37 remains open.

## TEST-36 · Native concurrent transactions, pending

Use two independent native connections, a separate observer, bounded lock timeouts, and explicit synchronization barriers. Seed committed fixtures. Run both commit orders and a rollback variant. Record transaction isolation, waits, affected rows, SQLSTATE, and final authoritative values. Use separate sandbox data per run.

| Race | Interleaving | Required result |
|---|---|---|
| Recovery | Exchange an outstanding sign-in proof while recovery advances the account generation. | A session created first becomes stale. A proof from the previous generation cannot issue a new session after recovery. |
| Upload | Race reservation expiry with verified completion while metadata changes. | One quota transition, no foreign source, no duplicated revision. |
| Quote | Submit the same quote under two keys and use one key again for another quote. | One effect per quote. Each accepted key remains bound to its original request. |
| Last owner | A removes one owner while B removes the other. | At least one owner remains. |
| Publication | A prepares a release. B withdraws before A commits its pointer. | No stale publication becomes visible. |
| Spending | Two keys each attempt to spend the entire wallet. | Exactly one debit, one allocation set, one grant, and no negative balance. |
| Cross-source grant | Confirm a covered purchase while a points checkout waits for the same account. | If the grant commits first, the subsequent coverage check prevents a debit. |
| Provider reversal | Apply fulfillment while a matching reversal arrives. | A fully reversed funding source leaves no active grant. Unrelated grants survive. |
| Per-view binding | Race two viewing IDs for one pass and the final account slot. | One binding, at most one active slot, no stale renewal. |
| Settlement | Two frozen-batch candidates attempt to include the same assessment. | At most one payable allocation survives. |
| Archive | Insert a hold before the deletion claim commits. | An earlier committed hold prevents deletion. Record the opposite order for escalation. |

## TEST-37 · Access path validation, pending

After physical DDL review, load 10,000 titles plus representative revision, order, grant, and activity distributions. For IX01–IX22 capture EXPLAIN (ANALYZE, BUFFERS) on read queries against synthetic data, with both literal and prepared statements, warm and cold runs, and skewed channel sizes. Compare plans before and after candidate indexes. Check estimate error, rows visited, sorting, p95 latency, write cost, and storage. Keep sequential scans where justified. Record the selected server version and dataset before proposing latency budgets.

## Exit criteria

Review ADR-005 through ADR-008, reconcile every cross-module key with ownership, and choose explicit behavior for unknown provider and retention states. Require independent review and native evidence before accepting concurrency or performance claims. See the [authorization review](AUTHORIZATION_REVIEW.md) for the subsequent decision matrix and remaining integration work.
