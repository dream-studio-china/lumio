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

- TEST-44 passed for the design files using Python 3.14.6 and openapi-spec-validator 0.7.2. Three OpenAPI 3.1.1 documents contain 31 client, 12 staff, and 12 internal operations. Check unique IDs, action coverage, realm, role boundary through the matrix, target, domain and relation names, test references, path parameters, explicit security schemes, mutation keys, error format, and no-store declarations.
- TEST-45 passed for 56 synthetic schema examples including valid and invalid data. Examples distinguish full from preview, signed reads from writes, pending versus zero earnings, integer money strings, reversal references, and five event variants. The validator tests the declared data shape. It cannot verify that a caller owns the referenced record or that a response is safe to disclose.

## Pending integration cases

| Case | Dependencies | Expected evidence |
|---|---|---|
| TEST-46 Viewer and studio | TEST-39 through TEST-41, client surface | Enforce guest, private, and delegated scopes in handlers. Cross an HLS renewal boundary on Safari and hls.js. Verify binary lengths and no-store headers. Revoke a channel role during a pending write. |
| TEST-47 Commerce | TEST-34, TEST-42, selected provider sandbox | Retry confirmations, compare expected and actual quotes, deliver reversed and duplicate events, and check separate payment and fulfillment records. No extra charge, right, or payout. |
| TEST-48 Internal delivery | TEST-43, authenticated service environment | Deny untrusted ingress, mismatched service purposes, stale leases, and cross-job objects. Confirm only previously authorized cache misses reach origin resolution. |
| TEST-49 Event replay | Transactional outbox and inbox experiment | Replay a duplicate, introduce a sequence gap, deliver a late publication after withdrawal, and quarantine an unknown version. Inspect authoritative records, deduplication, retry outcomes, and sanitized logs. |

Before implementation approval, resolve the [open inventory](../04-design/API_DESIGN.md#open-contract-inventory), review the credential transports and physical schema, and validate actual request and response samples against the corresponding operation. No live integration or client generation has been performed.
