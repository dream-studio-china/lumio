# Release storage and submission capacity

Draft · 2026-12-12 · OQ-03/05/06. The owner confirmed that duration is unknown. Keep multiple scenarios and separate the initial 10,000 titles from new submissions. Use decimal TB and 30-day months.

## Initial library

Assume four renditions from [baseline §4](../LUMIO_PROJECT_CONTEXT.md) at a combined 4.8–7.6 Mbps including audio. Published TB = titles × mean minutes × 60 × combined Mbps / 8,000,000. Exclude packaging overhead, originals, covers, historical versions, backups, and rejected outputs.

| Mean duration | Source hours | Four renditions in TB | Minimum source hours per wall hour for a 14-day import |
|---|---:|---:|---:|
| 5 min | 833 | 1.8–2.85 | 2.48 |
| 10 min | 1,667 | 3.6–5.7 | 4.96 |
| 20 min | 3,333 | 7.2–11.4 | 9.92 |
| 30 min | 5,000 | 10.8–17.1 | 14.88 |
| 60 min | 10,000 | 21.6–34.2 | 29.76 |

The 14-day window illustrates sensitivity only. Throughput counts source duration completed across all target renditions by the entire machine assuming uninterrupted operation. Measure download, decode, encode, encryption, writes, verification, and retries. The 5 TB assumption does not define upload quotas. See [sample tests](../specifications/WEEK_01.md).

## Ongoing submissions

Assume 10 minutes per submission, 80% publication, and 3 minutes of staff handling each. Exclude full viewing, reports, and appeals.

| Daily submissions | Daily source hours | New published TB/month | Daily staff hours |
|---|---:|---:|---:|
| 10 | 1.67 | 0.0864–0.1368 | 0.5 |
| 100 | 16.67 | 0.864–1.368 | 5 |
| 1,000 | 166.67 | 8.64–13.68 | 50 |

The table assumes universal review. Multiply review hours by (1 − x) if a fraction x is exempt. Add spot checks, reports, and appeals separately. Encoding before review consumes capacity for all inputs. Preview-first moderation incurs preview costs plus full encoding of approved content. Daily input GB × mean quarantine days approximates steady-state occupancy. Allow separately for incomplete uploads, bursts, and long-term archives.

Reserve dual-GPU capacity for daily traffic during import. If daily capacity cannot exceed incoming work, the system cannot drain its backlog. Monitor oldest job age, review queue, cost per item, and failures.

## Delivery and cost

Use the average delivered bitrate of one selected rendition. Retain [baseline §6](../LUMIO_PROJECT_CONTEXT.md) scenarios A/B/C. C assumes 1,000 average streams at 3 Mbps and 972 TB/month with a proposed peak of 5,000. See [feasibility](../01-research/FEASIBILITY.md) for R2 pricing and rounding. Paying accounts, online users, and submitters cannot substitute for active streams.

## Mixed formats and feed traffic

The 5–60 minute rows are sample means, not release limits. Measure total duration and long-tail sizes across short clips, episodes, and long-form titles. Budget separate preview assets, source files, and interrupted uploads. Track useful playback bytes, preview bytes, and unused prefetch separately. Add only bytes and requests absent from the base model. A skipped feed item can incur delivery cost without constituting a paid view.

## Independent archive with automatic expiry

For steady intake, estimate active archive GB as verified source GB/day × retention days. Add the unexpired portion of the initial import, holds, deletion backlog, replicas, and separately aged backups without counting an object twice. For example, at 100 GB/day, 30, 90, and 180 days would require 3, 9, and 18 decimal TB before extras. These are sensitivity examples only. No period is approved. Track deleted originals separately from published media. See [archive policy](../02-architecture/POLICIES.md).
