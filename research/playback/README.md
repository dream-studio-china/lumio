# Single-node playback and withdrawal probe

2026-12-12 · [REQ-03 / DES-03 / TASK-03 / TEST-03](../../docs/specifications/WEEK_01.md) · Partial evidence for [ADR-002 and ADR-007](../../docs/adr/README.md). No production authorization or delivery infrastructure.

## Reproduction

Run `python3 research/playback/probe.py` from the repository root. Tested with Python 3.14.6 and FFmpeg 9.0.2 on macOS arm64. The [probe](probe.py) creates 18 seconds of synthetic 640×360 H.264/AAC media, a random AES-128 key and three six-second encrypted segments with distinct IVs. A temporary loopback HTTP server serves only allowlisted paths. No CDN, external account, alternate origin route or persistent media is required.

Use an isolated development machine. FFmpeg receives a test-only Cookie header in local process arguments. Never supply a real credential. Request logging is disabled. The probe emits aggregate counters and deletes its fixture on exit.

## Observations

Five consecutive runs produced identical counts. Each run exercised the following sequence.

| Stage | Check | Result |
|---|---|---|
| Cold and warm | Anonymous and invalid credentials for playlist, segment and key | 12 denials across both states |
| Viewer A | Decode all video and audio over HTTP | 450 frames, three segment misses, one key read |
| Viewer B | Repeat with a distinct credential | 450 frames, three hits, one independent key read |
| Resource scope | Other title, version and preview routes, path aliases and unlisted files | 15 denials |
| Simulated second 29 | Rotate A, replay old renewal and retry all three resource types | Old renewal refused, three resource denials |
| Second 30 | Expire B, retry renewal and resources, use renewed A for playlist, key and nonsequential segments | B refused, three resource denials, A allowed |
| Account rights removed | Retry A with the renewed credential | Renewal refused, three resource denials |
| Final slot | Eight simultaneous issuance calls for a fresh account with one slot | One winner under a process lock |
| Second 31 | Fetch a segment, withdraw the title, retry using the winning credential | Last success and subsequent three denials at the same logical second. New issuance and renewal refused |

Totals per run: 39 denied GETs, three playlist reads, three key reads and nine segment lookups comprising three misses and six hits. Each denial group left all cache and source counters unchanged. The three encrypted segments remained cached through withdrawal. Bytes already returned to a viewer remained available locally.

## Interpretation and remaining tests

- **SEC-02/03/04.** Check current rights, publication, exact route, session and expiry before looking up a segment. The local cache uses a versioned path without credentials. HTTP responses carry private, no-store directives. The synthetic session model uses a strict single-cookie match and exact path allowlist. Browser cookie parsing, canonicalization across proxies and credential transport selection remain open.
- **SEC-05.** A key read requires the same current checks and bypasses the shared cache. The fixture reads a temporary local key. Independent Key Service credentials, encrypted storage, key recovery and audit remain unverified.
- **SEC-06/10.** The clock, account set, slot authority, publication flag and cache are local. The 30-second lifetime is a test parameter. No distributed lease, paid pass binding, propagation deadline, failover or alternative CDN was measured.
- **Browser follow-up.** Local Chrome exited before the hls.js test could start. SafariDriver returned no usable status. Repeat on native Safari HLS and hls.js with the [four-rendition fixture](../media/README.md), actual cookie or signed URL issuance, pause beyond expiry, seek, rendition switch, reconnect and withdrawal. Record last authorized network fetch separately from buffered playback. The FFmpeg runs each used one credential throughout.
- **Integration follow-up.** Exercise actual publication generations from [TASK-01](../laravel-go/README.md), including replacement, and compare multiple nodes under delayed revocation before selecting an enforcement window. No external load or paid tests were run.
