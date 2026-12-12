# Encrypted HLS ladder experiment

2026-12-12 · [REQ-02 / DES-02 / TASK-02](../../docs/specifications/WEEK_01.md) · Local synthetic tests passed. No cloud or production assets.

## Reproduce

Use Python 3.14.6, FFmpeg and FFprobe 9.0.2 with libx264 and AAC, and OpenSSL 3.6.5 on macOS arm64. From the repository root:

```sh
sh research/media/hls-smoke.sh
python3 research/media/ladder.py > /tmp/lumio-ladder-results.json
```

The [smoke test](hls-smoke.sh) checks 450 decoded frames and failure without a key. The [ladder test](ladder.py) writes timings to stderr and emits JSON only after all checks pass. It uses a private temporary directory and discards keys, playlists and media on exit. The [recorded run](ladder-results.json) includes output bytes, encoding wall time and first video timestamp per rendition. Timing includes synthetic generation and packaging. Other local workloads varied during the run. Do not infer GPU throughput from these timings.

## TEST-02b results

Each synthetic input has four isolated H.264 renditions at 25 fps. The landscape sizes are 640×360, 854×480, 1280×720 and 1920×1080. Portrait swaps the dimensions. The video limits are 400, 750, 1500 and 3100 kbps with two-second VBV buffers, CRF 21 and the veryfast preset. Each rendition includes stereo AAC at 96 kbps and 48 kHz. High motion uses testsrc2 at full frame rate. Low motion pans over a nearly static pattern. Neither is a representative catalog sample.

| Input | Motion | Encrypted TS and media playlists (bytes) | Decimal MB per minute | Segments across four renditions |
|---|---|---:|---:|---:|
| Portrait, 13 s | High | 10,769,652 | 49.71 | 12 |
| Portrait, 13 s | Low | 1,572,100 | 7.26 | 12 |
| Landscape, 121 s | High | 96,202,224 | 47.70 | 84 |
| Landscape, 121 s | Low | 13,412,336 | 6.65 | 84 |

- All 16 outputs decoded without errors. FFprobe inspected each of 192 segments independently. Every segment began with a video keyframe, contained both streams and matched the expected video frame timeline. All renditions started at PTS 1.48 s. Segments lasted six seconds with a one-second tail. AAC timestamps were continuous with start and end offsets below 50 ms.
- The initial FFmpeg configuration reused an explicit zero IV across segments. The final configuration rereads key information at each boundary with periodic_rekey. Each rendition has a separate random AES-128 key. The test checks the exact sequence-derived IV on every segment. The key stays constant within a rendition. Production key rotation and delivery remain open.
- Withholding the second segment in each output triggered 16 inventory rejections. This is a local completeness check. The decoder alone cannot establish publication eligibility.

The [repeat run](ladder-repeat.json) passed the same checks. Compared with the recorded run, the high-motion portrait output decreased by 0.159% and landscape by 0.007%. Both low-motion totals were unchanged. The capacity estimates below use the first recorded run. Compare timeline and integrity checks across runs rather than requiring identical encoded sizes.

## Storage implications

Divide total bytes by source seconds and multiply by 60. For 10,000 titles, decimal TB = MB per minute × mean minutes / 100. The following sensitivity uses the two high-motion rates and the [planning model](../../docs/01-research/FEASIBILITY.md) of USD 0.0185 per GB-month after a 10 GB allowance. These are scenario calculations at steady occupancy, excluding request costs and delivery. They are not invoices or guaranteed bounds.

| Mean duration | Published TB | Monthly storage USD |
|---|---:|---:|
| 5 min | 2.39–2.49 | 43.94–45.79 |
| 10 min | 4.77–4.97 | 88.07–91.77 |
| 20 min | 9.54–9.94 | 176.32–183.73 |
| 30 min | 14.31–14.91 | 264.57–275.68 |

At ten minutes the low-motion cases yield 0.67–0.73 TB. A nearly static pattern compresses unusually well. Keep the original planning range until duration-weighted samples are available. Five decimal TB leaves only about 29–230 GB at the high-motion ten-minute assumption. Reserving 20% for growth would reduce the corresponding mean duration to about 8.0–8.4 minutes.

This measures one published version, excluding master playlists, originals, backups, thumbnails, captions, keys and transient objects. Duration and orientation vary together, so the two input lengths cannot isolate an orientation effect. A 121-second sample exercises repeated boundaries, leaving long-form drift and sustained throughput untested. Follow up with authorized catalog footage, NVENC, real ABR switches, browser playback and authorization before cache access.
