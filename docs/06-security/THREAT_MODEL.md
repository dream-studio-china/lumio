# Initial threat model and acceptance

Draft · 2026-12-12 · [Architecture](../02-architecture/HLD.md) · [Security requirements](../LUMIO_PROJECT_CONTEXT.md). The integration tests below are pending. See [offline authorization evidence](../specifications/AUTHORIZATION_REVIEW.md) for limited model checks. Use project-owned isolated environments only. Owners are proposed.

| Test and owner | Risk and control | Pass condition |
|---|---|---|
| TEST-05 Backend · SEC-01 / SEC-07 / SEC-11 | Quota exhaustion or unauthorized edits. Bind objects to principal, revision, budget, and expiry. | Identical filenames stay isolated. Deny cross-account operations. Concurrent reservations respect quotas. Release each expired reservation once. |
| TEST-06 Media · SEC-05 / SEC-07 | Untrusted inputs or compromised workers affect other titles. Isolate jobs and credentials. | Terminate over-limit jobs. Deny worker access to the business database, other job keys, and release writes. |
| TEST-07 Operations and backend · SEC-08 / SEC-09 | Unauthorized moderation or stale publication. Require MFA, resource permissions, and audit. | Only reviewers approve. Replacement invalidates approval. Replayed success cannot undo withdrawal. |
| TEST-08 Backend · SEC-03 / SEC-06 / SEC-08 | Forged, duplicate, or expired grants | Only trusted sources issue rights. Duplicate notifications do not extend coverage. Refuse expiry renewals and measure early revocation latency. |
| TEST-03 Playback · SEC-02 through 06 and 10 | Cache leakage, key disclosure, excess sessions | Run [cold and warm cache and concurrency scenarios](../specifications/WEEK_01.md). Disable fallback until equivalent tests pass. |
| TEST-09 Operations · SEC-05 / SEC-09 | Unreadable backups or restored withdrawals | Restore in isolation, verify sample keys and versions, and reconcile withdrawals and revocations before resuming issuance. |
| TEST-10 Operations · SEC-09 / SEC-11 | Logged secrets or runaway costs | Inspect ingress, application, edge, error, and tracing records for clear keys and tokens. Simulate budget overrun and verify enforced limits. |

## Residual risks for release review

- Authorized viewers can retain delivered content. HLS encryption cannot guarantee commercial DRM protection.
- Short grants limit exposure. Measure the last successful key request, segment request, and renewal separately to assess revocation latency.
- Backlogs, storage growth, and abusive registrations can coincide. Set account and site limits. Prefer pausing new submissions while preserving authorized playback and withdrawals.
- Local encryption results alone cannot satisfy these tests. Record version, principal, input, expected and actual results, sanitized logs, and gaps.

## Transaction boundaries

| Asset and owner | Failure to prevent | Evidence |
|---|---|---|
| Trust status / moderation | Publication after trust expires or an account is suspended | TEST-11 trust version, revocation, and publication times |
| Prices and grants / commerce | Client price changes, out-of-order receipts, restoration after refunds | TEST-13 / TEST-14 reconcile order snapshot, provider receipts, and active rights |
| Points / commerce | Concurrent overspending or background player charges | TEST-15 compare confirmations, ledger, and grants |
| Creator earnings / settlement | Duplicate payouts, unexplained edits, creator data exposure | TEST-16 / TEST-17 restrict recording and trace adjustments to original transactions |

See [business scenarios](../specifications/BUSINESS.md). Provider and checkout remain open. Evaluate hosted checkout first to keep full card numbers and security codes outside platform storage.

## Creator content and audience access

| Risk | Required outcome | Evidence and owner |
|---|---|---|
| Preview reaches the full asset or a stale release | Separate grants, keys, and caches. Withdraw both variants. | TEST-21, playback |
| Custom markup affects platform controls or discloses viewer data | Isolate creator HTML, restrict resources, and restore the standard channel on failure. | TEST-22, frontend and security |
| Social abuse or credential sharing | Rate-limit writes, enforce ownership, moderate reports, and share canonical links only. | TEST-23, moderation |
| Long submissions or feed prefetch exhaust resources | Bound outstanding work and prefetch, preserve completed steps, and surface capacity limits. | TEST-20/24, media |

See [design controls](../02-architecture/HLD.md) and [acceptance cases](../specifications/BUSINESS.md). These controls are proposed and unverified.

## Policy and lifecycle review

Review [policy boundaries](../02-architecture/POLICIES.md) before exposing any restricted category. Distribution for a category and market requires an explicit decision. Test with synthetic labels and ordinary fixtures only.

| Risk | Proposed owner | Evidence |
|---|---|---|
| Exposure through thumbnails, subtitles, notifications, or cached pages | Moderation and playback | TEST-25 covers guest, trusted, and paid scenarios across regions. |
| Wrong account or cross-channel access | Identity | TEST-26 and TEST-29 verify account-level limits and delegated permissions. |
| Duplicate tips, expired points, or invalid pricing | Commerce | TEST-27 reconciles confirmations and ledger effects. |
| Irreversible loss or accidental release deletion | Media operations | TEST-28 checks holds, retry behavior, and recovery using disposable storage. |
