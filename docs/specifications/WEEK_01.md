# First-week experiments and traceability

Proposed · 2026-12-12 · Allow 3–5 working days. Record incomplete items accurately. See [baseline](../LUMIO_PROJECT_CONTEXT.md) §§3–6 for requirements and SEC identifiers. DES entries are hypotheses pending approval.

| Requirement | Design | Task | Test | Evidence |
|---|---|---|---|---|
| REQ-01 Publish only complete versions satisfying review policy | DES-01 Transactional pointer switch | TASK-01 | TEST-01 | [Partial; local crash drill passed and native contention passed on PostgreSQL 16.14, with 18.7 and Workflow recovery unverified](../../research/laravel-go/README.md) |
| REQ-02 Recoverable encrypted VOD | DES-02 Isolation and versioned objects | TASK-02 | TEST-02a/b | [Both passed on synthetic fixtures](../../research/media/README.md) |
| REQ-03 Authorized playback with shared ciphertext cache | DES-03 Authorize before lookup | TASK-03 | TEST-03 | [Local HTTP passed, browser and distributed checks pending](../../research/playback/README.md) |
| REQ-04 Verify distribution terms and cost | DES-04 Private R2 and Workers | TASK-04 | TEST-04 | Public documentation only |

## TASK-01 · Days 1–3 · Atomic publication

Requires Go ≥1.27, isolated PostgreSQL and Redis. Record toolchain, go.mod, go.sum, framework source version, and test commands. Use simulated storage and test accounts only. Exclude full administration UI. Apply SEC-07 / SEC-08 / SEC-09.

1. Migrate test videos, candidates, and jobs. Confirm ordinary accounts cannot publish. Have two consumers claim one job. Record lease generations.
2. Terminate after object writes but before completion commits. Reclaim after lease expiry, verify existing outputs, and replay the former consumer's completion.
3. TEST-01: Missing segments, missing required approval, and stale leases cannot change publication. Concurrent valid submissions produce one publication effect. Query it after restart. Rollback preserves the old pointer. Retain sanitized transaction and job logs.

## TASK-02 · Days 1–3 · Media output measurements

Run alongside TASK-01. Apply SEC-01 / SEC-05 / SEC-07. Use synthetic or authorized samples and temporary keys. No GPU purchase required.

- TEST-02a: Repeat the [local script](../../research/media/hls-smoke.sh) against [recorded results](../01-research/FEASIBILITY.md).
- TEST-02b: Use adequate-resolution short, long, high-motion, and low-motion clips. Produce four renditions in isolated versions. Verify duration, audio, keyframes, and segment boundaries with FFprobe. Record bytes, time, parameters, and errors per rendition. Omit a segment and require rejection.
- Report bytes per published minute and extrapolate by library duration distribution. Retain scenarios if distribution is unknown. CPU results cannot establish dual-GPU throughput.

## TASK-03 · Days 2–5 · Playback and withdrawal

Use TEST-02a outputs or equivalent fixtures. Mock publication initially and integrate with TASK-01 later. Apply SEC-02 through 06 and 10. Disable fallback routes.

- TEST-03: On one node, authorized A starts cold and B starts warm. Record decisions and cache hits. Share encrypted segments for the same version. Deny unauthorized playlist, segment, and key requests in both states. Prevent key caching and redact logs.
- Cross a renewal boundary on native Safari HLS and hls.js. Test seeks, rendition switches, pauses, and recovery. Reject expired and cross-title credentials. At most one contender gets the final slot.
- Record withdrawal, refusal of new sessions and renewals, and last successful old credential use. Separate buffered bytes from new requests. Measure without claiming compliance until a revocation deadline is agreed.

## TASK-04 · Start day 1 · Schedule external validation separately

Requires project account, approved test allowance, and authorized samples. Apply SEC-01 / SEC-09 / SEC-11. Review [questions and pricing](../01-research/FEASIBILITY.md). Do not activate paid services or conduct large load tests in this task.

TEST-04: After confirming conditions, replay popular and long-tail access on the 100 GB sample from OQ-02. Record nodes, requests, CPU-ms, origin reads, and billing window. Explain billing differences. Submit written plan eligibility and revised A/B/C ranges. Public pricing or local simulation alone leaves this pending.
