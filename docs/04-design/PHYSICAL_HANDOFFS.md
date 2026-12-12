# Physical design review for client 0.2

Draft · DES-26 · TASK-27 · 2026-12-12. Companion to [DES-18 and DES-19](DATABASE_DESIGN.md), the [dictionary](DATA_DICTIONARY.md) and the [client handoffs](API_DESIGN.md#cross-boundary-flows). These are PostgreSQL candidates. The [temporary SQL](../../research/database/handoffs.sql) deliberately uses small integer keys and reduced records. It is unsuitable for application migration.

## Physical conventions

Use UUID business identifiers, bigint generations, positive versions, timestamptz deadlines and exact bigint minor units. Compare expiry against a fresh database clock after waiting for locks. Use exclusive deadlines. Bound numeric input before conversion. Check quota additions by comparing requested bytes with the remaining allowance. Never round a quote or convert money to points in a retry.

Keep the [global lock order](DATABASE_DESIGN.md#des-19-transactions-and-concurrency). Claim command identity before business locks. Scope it to the actor, action and operation key, or a verified initiation context before login. Bind the canonical request digest and store an opaque result reference. Recheck caller authority before returning even a committed result. A changed request under the same key conflicts. A retry of a completed operation reads its historical outcome without applying the old eligibility decision to a new effect.

## Identity and recovery

Resolve the account from protected evidence. Lock account then challenge and recheck method, purpose, context, deadline, consumption and current account state. For registration without an account, claim the challenge and rely on unique verified provider subjects. Roll back the account, default channel, membership and challenge together on conflict. A concurrent identity collision does not authorize linking.

For recovery, advance the account session generation and invalidate outstanding proofs in the same transaction. Bind pending account challenges to their observed generation as well as the subject. Reject older generations during exchange even if cleanup lags. Sign-out revokes one session. Mass revocation uses the account generation. Require an unexpired, unrevoked session and equality with the account generation on subsequent authenticated decisions. Do not copy session secrets into command results. Session invalidation alone cannot recall delivered media.

## Upload and revision

Lock the responsible account, channel, video and submission before dependent draft, quota and reservation rows in that order when they are needed. Do not hold locks while contacting object storage. Keep the object reference and expected digest stable after reservation. Compare the pinned object version, size and digest when finishing verification. An invalid observation never creates a source. Persist retry or rejection separately under the same reservation guard. Expiry and completion each require an eligible prior state and the observed reservation version. Transfer or release reserved bytes once in the winning transaction.

A draft edit increments only the draft version exposed as submission version. A verified upload increments only reservation version. Submit by comparing the active draft version, matching source provenance and current author membership. Record one revision per submission and draft version, frozen metadata, and a processing intent in one commit. A correction advances the draft version. Processing readiness confers no publication authority.

## Purchase and replay

Lock buyer, relevant channel and title, offer, promotion, quote, existing order and then applicable wallet and lots. Recheck current coverage and the frozen quote before any first purchase. Serialize grants from other sources on the buyer. Validate the exact price, currency, target, terms, promotion and confirmation binding. Do not hold locks across a payment call.

| Boundary | Enforced by physical keys | Required transaction work |
|---|---|---|
| Cash preparation | Unique non-null quote on the order and composite buyer, quote and cash tender reference | Snapshot lines, totals and terms. A prepared order carries no payment effect. An expired replay can retrieve an existing order but cannot start a new payment. |
| Points spending | Unique non-null quote on a debit and a composite buyer, quote and points tender reference | Check positive price, usable lots, current grants and consent. Commit balance, lot allocations, posting, grant, event and command result together. |
| Same quote, new operation key | One immutable tender per quote limits the effect to one path. Each accepted alias references the original result. | Bind the alias to the same request before returning. Refuse reuse for another quote. A separate quote for covered content still requires a fresh eligibility check. |
| Reversal | Retain the original receipt, allocation and debit references | Compensate through new records. Never free an old confirmation for reuse. Preserve independently funded grants. |

For the full model, only interactive purchases use these quote references. Keep renewals, credits, tips and corrections distinct. Require the quote on purchases and forbid it for unrelated posting kinds. Use an explicit tender constraint and a composite FK to quotes(account_id, id, tender). A nullable FK alone would let a missing identifier bypass the check. Validate payment receipts and reversals under the existing funding protocol. Split allocation remains open under ADR-008.

## Decision boundary

[TEST-53 and TEST-54](../specifications/DATABASE_REVIEW.md#client-02-handoff-experiments) provide single-connection evidence. Require native lock races, representative plans and independent review before accepting the related physical choices. Do not infer production throughput, provider behavior or approval from this design.
