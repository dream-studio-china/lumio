# API review and validation

Draft · TASK-24 · 2026-12-12 · DES-24 / DES-25. Check the [API design](../04-design/API_DESIGN.md) against the [authorization review](AUTHORIZATION_REVIEW.md), [data dictionary](../04-design/DATA_DICTIONARY.md), and [domain transitions](../03-domain/TRANSITIONS.md). No server, real payment, or provider account is required for contract validation.

## TEST-44 and TEST-45 · Offline evidence

Run the [validator](../../research/contracts/check.py) from the repository root. Use a disposable Python environment with the [pinned direct dependencies](../../research/contracts/requirements.txt). Installation requires package access. Validation uses local files only.

```sh
d=$(mktemp -d)
python3 -m venv "$d/env"
"$d/env/bin/python" -m pip install -r research/contracts/requirements.txt
"$d/env/bin/python" research/contracts/check.py
python3 research/authorization/check.py
```

- TEST-44 passed for the design files using Python 3.14.6 and openapi-spec-validator 0.7.2. Three OpenAPI 3.1.1 documents contain 45 client, 12 staff, and 12 internal operations. Check unique IDs, action coverage, realm, role boundary through the matrix, target, domain and relation names, test references, path parameters, explicit security schemes, mutation keys, error format, and no-store declarations.
- TEST-45 passed for 128 synthetic schema examples including valid and invalid data. Examples distinguish full from preview, signed reads from writes, pending versus zero earnings, integer money strings, reversal references, and five event variants. The validator tests the declared data shape. It cannot verify that a caller owns the referenced record or that a response is safe to disclose.

## Client 0.2 · TASK-26 · TEST-50 through TEST-52

The [entry, submission and order flows](../04-design/API_DESIGN.md#cross-boundary-flows) add 14 client operations. The offline run includes 72 additional request and response examples. Upgrade clients to read reservation_version independently from submission version and wait for revision.submit before using revision_id.

| Path | Offline evidence | Still requires integration |
|---|---|---|
| TEST-50 | Guest cookie declaration, three identity methods, proof shape, recovery response without account disclosure, sign-out and revocation | Delivery, context binding, one-time consumption, timing parity and dependent session invalidation |
| TEST-51 | Draft editing, reservation version, verifying versus verified response, source handoff, submission and processing projection | Object immutability, quotas, owner resolution, duplicate handling and durable job creation |
| TEST-52 | Offer to cash order to confirmation, separate points path, pending-only order creation, rejection of injected prices | Buyer, currency, expiry, coverage and consent checks under concurrent effects |

The [authorization checks](AUTHORIZATION_REVIEW.md) exercise role and fact boundaries separately. Passing JSON examples does not establish that a handler verifies the relationship between two valid IDs.

## TEST-49 · Offline catalog replay

Run `"$d/env/bin/python" research/contracts/replay.py` in the same environment as TEST-44. The [fixture](../../research/contracts/replay.py) uses Python 3.14.6, SQLite 3.53.3 and the actual event schema. Five tests passed on 2026-12-12.

- Deliver sequences 1, 3, 2, 3. Keep generation 3 withdrawn after the delayed publication and duplicate withdrawal. Record three inbox identities.
- Apply a publication after the authoritative withdrawal but before the withdrawal notification. The projection remains hidden.
- Interrupt after writing both the inbox and projection. Reopen the database, verify both were rolled back, replay the persisted outbox event twice and observe one effect.
- Quarantine an unknown version and an invalid payload without consuming the valid event identity.
- Roll back when authoritative generation trails the event. Leave the delivery eligible for retry.

This model reloads the current snapshot on every valid new event. It does not prove native isolation, real broker acknowledgements, authorization, or replay for financial facts. The integration case below remains pending.

## Pending integration cases

| Case | Dependencies | Expected evidence |
|---|---|---|
| TEST-46 Viewer and studio | TEST-39 through TEST-41, client surface | Enforce guest, private, and delegated scopes in handlers. Cross an HLS renewal boundary on Safari and hls.js. Verify binary lengths and no-store headers. Revoke a channel role during a pending write. |
| TEST-47 Commerce | TEST-34, TEST-42, selected provider sandbox | Retry confirmations, compare expected and actual quotes, deliver reversed and duplicate events, and check separate payment and fulfillment records. No extra charge, right, or payout. |
| TEST-48 Internal delivery | TEST-43, authenticated service environment | Deny untrusted ingress, mismatched service purposes, stale leases, and cross-job objects. Confirm only previously authorized cache misses reach origin resolution. |
| TEST-49 Event replay | Transactional outbox and inbox experiment | Replay a duplicate, introduce a sequence gap, deliver a late publication after withdrawal, and quarantine an unknown version. Inspect authoritative records, deduplication, retry outcomes, and sanitized logs. |

For the [owner-scoped TASK-28 foundation](IMPLEMENTATION.md#task-28--core-foundation), no business operation is enabled. All [open inventory](../04-design/API_DESIGN.md#open-contract-inventory) entries are deferred, not approved. Before implementing an affected operation, resolve its inventory items and review credential transport and physical schema. Validate actual request and response samples before enabling it. No live integration or client generation has been performed.
