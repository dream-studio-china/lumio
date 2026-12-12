# Initial feasibility findings

Draft · 2026-12-12 · Public documentation review and a local experiment. No account measurements, quotes, or vendor commitments.

## OQ-01 · Laravel Go

The [installation guide](https://laravel.com/go/docs/installation) describes a beta requiring Go ≥1.27. APIs and configuration may change before 1.0. [Workflow documentation](https://laravel.com/go/docs/workflows) covers step retries, suspension, and recovery. Test crashes between external object writes and database commits. The [isolated Go probe](../../research/laravel-go/README.md) built v0.3.0 with Go 1.27.5. Sequential rollback and replay passed on PGlite. Upstream workflow tests and Redis driver tests passed separately.

The [pinned starter experiment](../../research/laravel-go/README.md#test-55--starter-and-vue-delivery) verified loopback HTTP and a separate Vue manifest build. A [Chrome probe](../../research/laravel-go/phase0-browser.md) then mounted the Vue build and followed Inertia links without a document reload. Safari, mobile browsers, SSR, hydration, authenticated routes and the viewer prototype remain unverified.

Native PostgreSQL 18.7 initialization failed at the shared memory allocation step, and host-native `native.sh` remains unverified. A [disposable PostgreSQL 16.14 container](../../research/laravel-go/phase0-database.md) then passed migration rollback and replay plus contention across independent sessions. [TASK-01](../specifications/WEEK_01.md) now covers abrupt worker termination and replacement with local synthetic files. Concurrent valid submissions, Workflow recovery and the 18.7/`native.sh` path still need verification. Keep ADR-001 open.

## OQ-02 · Cloudflare

- [CDN terms](https://www.cloudflare.com/service-specific-terms-application-services/) require non-Enterprise customers to use specified paid services for video and mention the Developer Platform. Confirm the specific account, route, volume, and conditions.
- [R2 limits](https://developers.cloudflare.com/r2/platform/limits/) list default account bandwidth of 100 Gbps in each direction. The 5,000 × 3 Mbps estimate of 15 Gbps describes viewer demand. It cannot establish origin bandwidth, regional throughput, or an SLA.
- [Workers Cache API](https://developers.cloudflare.com/workers/runtime-apis/cache/) isolates entries by data center. cache.put does not support tiered caching. Measure by region, node, cache state, and popularity. Enforce revocation through authorization checks. A local deletion cannot invalidate every node.
- Unsent vendor question: Does the proposed paid plan cover per-request Workers authorization, Cache API caching of encrypted HLS segments, and private R2 binding reads for Latin America at approximately 972 TB/month and 15 Gbps peak? Confirm surcharges, limits, advance notice, and required upgrades.

## OQ-03/05 · Budget sensitivities

Using four renditions from [baseline §4](../LUMIO_PROJECT_CONTEXT.md) at 4.8–7.6 Mbps including audio, 5 decimal TB / 10,000 gives 500 MB per title. Maximum mean minutes = 500 × 8 / combined Mbps / 60, approximately **8.8–13.9 minutes**. A 10-minute mean consumes 3.6–5.7 TB before packaging, older versions, originals, and backups. Weight sample bytes by duration and content mix.

[R2 pricing](https://developers.cloudflare.com/r2/pricing/) announced a Standard pay-as-you-go change to $0.0185/GB-month for new or renewed subscriptions from 2027-01-01 and existing subscriptions from 2027-03-15. Assume steady monthly occupancy and all free allowances available. Exclude the transition month.

| Scenario C monthly item | Calculation in USD |
|---|---|
| 5 TB storage | (5,000 − 10) × 0.015 or 0.0185 ≈ 74.85 or 92.32 |
| Class B | 432M segments × 10% misses at one read per miss. Subtract 10M, round up to 34M, and multiply by $0.36 per million = 12.24 |
| [Workers Standard](https://developers.cloudflare.com/workers/platform/pricing/) | 1 ms CPU per request. 5 + (432 − 10) × 0.30 + (432 − 30) × 0.02 = 139.64 |
| Subtotal | Approximately 226.73 at the old rate or 244.20 at the new rate |

Whole-million R2 rounding corrects the linear estimate in baseline §6.2. Assume multiplexed six-second segments only. Exclude extra requests, writes, logs, authorization state, application servers, labor, and tax. The 90% hit rate and 1 ms CPU time remain unverified.

## TEST-02a · Local result

Run `sh research/media/hls-smoke.sh` at the repository root. FFmpeg 9.0.2, libx264, AAC, synthetic 640×360 at 25 fps, temporary random key. Generated three six-second AES-128 HLS segments and decoded 450 frames. Decoding failed after key removal as expected. Exit status 0. The [script](../../research/media/hls-smoke.sh) handles local synthetic content only. Browser support, independent key delivery, NVENC and cloud authorization remain untested.

## TEST-02b · Four encrypted renditions

The [local experiment](../../research/media/README.md) passed all 16 synthetic outputs and 192 segment checks. Removing one segment per output triggered 16 rejections. Explicit per-segment IV checks now cover both media tests. Across four renditions, high-motion output used 47.70–49.71 MB per minute and nearly static output used 6.65–7.26 MB per minute. At 10,000 ten-minute titles the high-motion scenarios use 4.77–4.97 decimal TB for a single published version. Keep OQ-05 and OQ-06 open pending representative duration, motion and hardware measurements.

## TEST-03 · Local HTTP authorization

[Five local runs](../../research/playback/README.md) confirmed three cold misses for viewer A and three warm hits for viewer B with independent key requests. Renewed access survived the simulated expiry boundary. Removing rights or withdrawing the title prevented further access without clearing the segment cache. This validates a single-node fixture. Keep OQ-07 and OQ-08 open until browser behavior and distributed timing are measured.
