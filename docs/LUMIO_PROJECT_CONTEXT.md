# Lumio — Project context and engineering baseline

> Version 1.0 · Compiled 2026-12-12 · Planning / Documentation First
>
> Historical planning record for project migration, research, and architecture. It consolidates earlier discussions and two budget proposals. It carries no production approval, vendor quote, or proof of implementation. For subsequent scope decisions, see the [PRD](00-project/PRD.md) and [status](STATUS.md).

## 0. How to use this document

Add this baseline to Lumio Project Sources with the two original documents identified below by their English titles.

- Latin American Video Platform — Technical and Operations Plan v1.1 (DOCX) covers infrastructure, network security, download deterrence, procurement, and operating costs.
- Latin American Video Platform — Development and Technical Operations Budget v1.0 (DOCX) covers staffing, schedule, and maintenance for a team of two or three.

**Precedence.** Retain the Lumio name and Laravel Go decision. Hertz/Gin, RabbitMQ, and a Rust worker were earlier alternatives requiring review. Use the later development and operations supplement for budgeting. The earlier rapid implementation estimate cannot replace the original 8–12 week delivery assumption. Re-estimate for the expanded scope. Reviewed repository documents and ADRs govern implementation.

Status labels: DECIDED means confirmed by the owner, PROPOSED awaits review, ASSUMPTION identifies a planning input, UNVERIFIED requires evidence, and DEFERRED means postponed. Never describe proposals or unverified targets as implemented.

## 1. Project overview

| Item | Baseline | Status |
|---|---|---|
| Name | **Lumio** | DECIDED |
| Product | Commercial video sharing and on-demand streaming for international audiences | DECIDED |
| First market | Latin America, with potential global expansion | DECIDED |
| Initial languages | Spanish, Portuguese, English | PROPOSED |
| Product surface | Web and mobile web first, future app integration, no initial native app | PROPOSED |
| Initial inventory | 10,000 videos | DECIDED planning target |
| Published library | 5 TB initially, about 500 MB per video across released renditions | ASSUMPTION |
| Concurrency | At least 1,000 average active streams over 24 hours. Retain a lower scenario with 1,000 peak. | DECIDED planning target |
| Design peak | 5,000 streams, later 10,000+ | PROPOSED |
| Framework | [Laravel Go](https://laravel.com/go) | DECIDED |
| Protection | In-house download deterrence, commercial DRM deferred | DECIDED |
| GPU | Buy two new RTX 5070 Ti cards and a dedicated host. Do not reuse existing cards. | DECIDED |
| Team | Two or three people responsible for development and maintenance | DECIDED |
| Original schedule | 8–12 weeks including testing, progressive rollout, and contingency | ASSUMPTION |
| Budget | Broad ranges allowing roughly 50% estimation error. Avoid false precision. | DECIDED |

Prioritize reliable global VOD, affordability, network security, content protection, and maintainability by a small team. Avoid unnecessary microservices. Lumio is the internal name. Check domains and trademarks before commercial use. Availability is unconfirmed.

### 1.1 Original release scope

- Registration, login, roles, permissions, sessions, and administrator MFA.
- Catalog, categories, tags, search, lists, details, playback, history, and favorites.
- Authorized uploads, moderation, publishing, reporting, status, and deletion management.
- Administration, operational metrics, and audit logs.
- Independent GPU processing, adaptive HLS, encryption, object storage, and edge authorization.
- Network isolation, rate limits, monitoring, backups, disaster recovery, security updates, and automated deployment.

The original baseline left open registration-based uploads, comments, likes, payments, membership, identity checks, classification, and review standards. It excluded complex recommendations, native apps, live streaming, commercial DRM, payment settlement, and large-scale automated moderation by default. The current PRD supersedes those assumptions for submissions, moderation, payments, viewing rights, and manual settlement. Plan for content operations, copyright complaints, and regulatory obligations.

## 2. Engineering principles and candidate stack

Use documentation-first, specification-driven, AI-assisted development. Pair a modular monolith with distributed media infrastructure. Prioritize least privilege, default denial, explicit boundaries, observability, recovery, and portability. Minimize languages, middleware, and runtimes for the small team.

| Component | Candidate | Validation and constraints |
|---|---|---|
| Backend | Laravel Go / Go | Selected framework. Verify current version, stability, APIs, and defects. |
| Public and staff UI | Vue 3, TypeScript, Inertia, Tailwind CSS | Prefer an integrated stack. Check shadcn-vue compatibility. |
| Primary database | PostgreSQL | Transactions, permissions, migrations, indexes, FTS, and native SQL |
| Cache and jobs | Redis + Laravel Go Queue | Verify implementation. Consider separate instances or policies for cache and durable queues. |
| Durable processing | Laravel Go Durable Workflows | Require recovery, idempotency, and execution semantics tests. |
| Video processing | Go worker + FFmpeg/FFprobe + NVENC | No additional Rust runtime by default |
| Player | hls.js and native Safari HLS | Test authorization, renewal, encryption, and devices. |
| Content encryption | HLS AES-128 | Separate key service. No DRM guarantee. |
| Storage | Cloudflare R2 Standard | Private buckets behind an S3 abstraction |
| Primary CDN and authorization | Cloudflare CDN + TypeScript Workers | Separate permissions from caching. |
| Fallback CDN | Bunny Volume, optional | Enable only if measured quality, availability, or policy requires it. |
| Administration and private networking | Tailscale/WireGuard, Cloudflare Tunnel/Access | ACLs, host firewalls, service authentication, no implicit trust |
| Deployment | Docker Compose and GitHub Actions | Defer Kubernetes. |
| Monitoring | Prometheus, Grafana, structured logs | Compare managed and self-hosted maintenance effort. |

Validate Laravel Go beta status, version, ORM, queues, workflows, Inertia, S3, and agent skills against official documentation and source. Avoid assuming PHP Laravel APIs. Plan a 3–5 day experiment covering transactions, locks, migrations, permissions, middleware, queue recovery, workflows, R2, testing, and deployment. Pin verified versions. Document fallbacks such as native Go libraries or a durable state machine in ADRs. Borrow composable CRUD, metadata, filtering, consistent permissions, and testing practices from CRUD Skeleton without rebuilding a general framework.

## 3. Networks and architecture

### 3.1 Logical topology

```mermaid
flowchart TB
  U[Web / H5 / future App] --> WAF[Cloudflare WAF / DNS / Access]
  WAF --> T[Cloudflare Tunnel / ingress]
  WAF --> E[Lumio Edge: Workers]
  T --> A[Lumio Core A]
  T --> B[Lumio Core B]
  E --> C[Authorized cache]
  C --> R[(Private R2: encrypted media)]
  U -->|Authorized key request| WAF
  A --> DB[(PostgreSQL)]
  B --> DB
  A --> Q[(Redis cache / queue)]
  B --> Q
  A --> K[Lumio Key Service / KMS]
  B --> K
  E -. playback authorization state .-> A
  G[Isolated GPU worker] -->|Outbound task API / scoped identity| TSK[Restricted task endpoint]
  TSK --> A
  G -->|Scoped upload| R
  G -->|Scoped per-job key access| K
  A --> L[Monitoring / audit]
  B --> L
  G --> L
  DB --> BK[Independent encrypted backup]
  K --> BK
  U -. optional alternate playback route .-> BN[Bunny CDN: equivalent authorization]
  BN -->|Authenticated origin| R
```

This diagram describes intended relationships. Confirm actual key access, queue consumption, and fallback routes in detailed designs. GPU nodes cannot access business databases directly or hold unrestricted Redis permissions. Use restricted task and key interfaces with short-lived credentials. Keep media traffic off API servers. Authorize key requests independently and never serve clear keys from CDN caches.

### 3.2 Component responsibilities

- **Lumio Core** combines Identity, Catalog, Playback, Admin, Moderation, Workflow, Security, and Audit. Start with two stateless API instances, PostgreSQL, and Redis for sessions, caching, and jobs as needed. Split modules only at measured bottlenecks.
- **Lumio Worker** runs Go and FFmpeg independently. Limit job, input, credential, key, and output access. Treat uploads as untrusted.
- **Lumio Edge** validates tokens and permissions per request, normalizes paths, manages cache keys, deters hotlinking and abuse, and routes CDN traffic. Avoid synchronous primary database reads per segment.
- **Lumio Key Service** independently generates, protects, issues, revokes, and audits video keys. Physical deployment and redundancy remain open.
- **Storage and CDN** separate releases, quarantine, and optional source backups. Cache immutable encrypted segments. Bunny requires equivalent authorization, protected origin access, and no public direct links.

### 3.3 Resources and trust zones

| Node | Proposed initial capacity | Boundary |
|---|---|---|
| API | Two 2-vCPU, 4 GB nodes, test scaling to 4 vCPU and 8 GB | Authorized proxy ingress only. Aim for separate failure domains. |
| PostgreSQL | One 4-vCPU, 8 GB node, optional replica | Authorized private services only. Independent backups and PITR. |
| Redis | 2 vCPU, 4 GB initially | Private authentication and ACLs. Evaluate queue persistence isolation. |
| Key Service | 1 vCPU, 2 GB initially, add redundancy later | Independent identity and no public administration |
| Monitoring and logs | 2 vCPU, 4 GB or managed | Restrict reading and tampering. |
| GPU host | Dual RTX 5070 Ti, 64 GB, 2–4 TB NVMe | Separate VLAN, VM, or physical isolation. Restrict outbound and home or office LAN access. |
| Administration | Tailscale / Access + MFA | Dedicated operator identities. Aim for no public SSH. |

Miami and Ashburn are candidates. Test routing, startup, stalls, and throughput across ISPs in Brazil, Mexico, Argentina, Chile, Colombia, and other target markets. Treat hosts and ISPs as untrusted. TLS, at-rest encryption, minimal credentials, and independent backups reduce exposure but cannot guarantee runtime secrecy from host administrators. Single database, queue, and key nodes preclude end-to-end high availability claims.

## 4. Media processing and storage

```mermaid
stateDiagram-v2
  [*] --> Uploaded
  Uploaded --> Quarantined
  Quarantined --> Validating
  Validating --> Probing
  Probing --> Transcoding
  Transcoding --> Packaging
  Packaging --> Encrypting
  Encrypting --> Uploading
  Uploading --> Verifying
  Verifying --> Reviewing
  Reviewing --> Published
  Published --> Archived
  Validating --> Rejected
  Transcoding --> RetryableFailure
  Uploading --> RetryableFailure
  RetryableFailure --> Transcoding
  Rejected --> [*]
  Archived --> [*]
```

The diagram is conceptual. Resume from the failed step where possible. Persist state, error classes, job IDs, leases, heartbeats, retry limits, timeouts, idempotent outputs, versions, and orphan cleanup. Verify every object before switching the published version atomically. Use a recoverable state machine, outbox, or equivalent across database and storage without assuming distributed transactions.

| Rendition | Initial bitrate target, audio accounting pending |
|---|---|
| 360p | 0.4–0.6 Mbps |
| 480p | 0.7–1 Mbps |
| 720p | 1.2–2 Mbps |
| 1080p | 2.5–4 Mbps |

Start with H.264, AAC, ABR, and 6–8 second HLS VOD segments. Cost models use six seconds. Adapt startup to the network, target 20–30 seconds of forward buffer, and limit prefetch. Test Safari/iOS, mobile networks, low-end devices, and regional ISPs. Consider AV1/H.265 later. Validate inputs and outputs with FFprobe. Limit size, duration, resolution, and resources. Isolate parsers and patch FFmpeg.

The 5 TB assumption covers published videos only. Account separately for sources, alternative versions, thumbnails, subtitles, history, temporary files, and off-site backups. Estimate bytes from total seconds × sum of rendition bitrates / 8 plus overhead. Determine source retention before deleting any unique recoverable original. Benchmark dual GPUs before and after purchase. Decode, encoder settings, sessions, CPU, PCIe, storage, and cooling constrain throughput. Avoid fixed speed promises.

## 5. Network security and download deterrence

### 5.1 Security invariants

| ID | Requirement |
|---|---|
| SEC-01 | Keep original MP4s and R2 buckets private. Disable uncontrolled development domains and direct origin paths. |
| SEC-02 | Authorize every protected playlist, segment, and key request before cache access. Apply identical rules to hot and cold caches. |
| SEC-03 | Scope tokens to video, session, permission, and time. Normalize paths before verification. Exclude authorization data from shared cache keys and public logs. |
| SEC-04 | Share encrypted segments of the same version across users. Exclude keys and personalized responses from public caches. |
| SEC-05 | Generate independent random AES keys per video. Use correct IVs, separate keys from media, encrypt stored keys, and provide independent credentials, audit, and recovery. |
| SEC-06 | Coordinate account concurrency and revocation globally. Per-node rate limits alone are insufficient. |
| SEC-07 | Process untrusted files in isolation with non-root workers, minimal images, resource limits, read-only systems, restricted networks, and no access to the business database. |
| SEC-08 | Require admin MFA, resource authorization, parameterized queries, CSRF/XSS/SSRF defenses, secure password hashing, service authentication, and supply-chain checks. |
| SEC-09 | Maintain independent encrypted backups, least privilege, recovery exercises, and security logs. Keep credentials and keys out of source and logs. |
| SEC-10 | Enforce equivalent authorization across every CDN. Fallback paths must preserve the security boundary. |
| SEC-11 | Limit financial exposure through WAF, quotas, anomaly detection, CPU caps, emergency controls, and cost alerts. Alerts do not enforce spending limits. |

### 5.2 Playback authorization

```mermaid
sequenceDiagram
  participant U as Player
  participant A as Core
  participant E as Edge
  participant R as R2 / Cache
  participant K as Key Service
  U->>A: Request playback session
  A->>A: Authenticate and authorize resource
  A-->>U: Short-lived scoped token
  U->>E: Playlist / segment request with token
  E->>E: Normalize path and verify token
  E->>R: Read shared encrypted object
  R-->>E: Encrypted bytes
  E-->>U: Authorized encrypted bytes
  U->>K: Scoped key request via protected endpoint
  K->>K: Verify entitlement and session
  K-->>U: Key response (no public cache)
  U->>A: Renew token / update session
```

A protected edge or application endpoint may proxy Key Service. Consider 2–5 minute tokens with automatic renewal. Review signing, replay controls, revocation deadlines, and native Safari HLS cookie or URL compatibility. Choose standard HMAC or asymmetric signing after review. Avoid custom cryptography. Limit key requests separately. Referer, User-Agent, and player reports alone cannot authenticate requests. Avoid hard IP binding that penalizes mobile users.

### 5.3 Abuse controls and watermarking

- Initially propose two streams per account. Use atomic Redis operations or equivalent consistency. Define lease expiry and renewal.
- Monitor sustained request rates, rate relative to bitrate, title count, unusual key access, device switching, and failures. Allow seeks, ABR, buffering, and retries. Treat roughly three times normal speed as a signal without automatic permanent bans.
- Combine short grants, hotlink prevention, bot controls, graduated limits, challenges, revocation, and audit. Monitor false positives and edge costs.
- Consider dynamic client watermarks using pseudonymous user IDs, time, and session for deterrence and investigation. They can be removed. Evaluate forensic server watermarking and A/B segments later.
- After key exposure, re-encrypt a new release and revoke old paths and tokens. Editing a key record alone cannot protect leaked content.

**Limits.** HLS AES-128 delivers keys to authorized clients. Skilled viewers can recover content or record screens. These controls reduce unauthorized access, hotlinking, and bulk extraction without making downloads impossible. Defer commercial DRM. Preserve options for CENC, Widevine, FairPlay, PlayReady, separate license services, and entitlement adapters if rights holders require them.

### 5.4 Threat modeling and operations

Use STRIDE, OWASP ASVS, and OWASP API Security. Consider external actors, authorized abuse, malicious uploads, suppliers, insiders, compromised GPUs, hosting and networks, key exposure, origin bypass, denial of service, ransomware, and cost exhaustion. Record assets, entry points, boundaries, threat paths, mitigations, residual risks, owners, and tests. Require dependency, secret, and container scans, permission regression, warm and cold cache tests, network ACL validation, isolation review, recovery exercises, and incident runbooks. Test only authorized systems.

## 6. Capacity and vendor strategy

### 6.1 Model assumptions (decimal TB and GB, 30 days)

- Average Gbps = average active streams × mean total Mbps / 1,000.
- Monthly TB = average active streams × mean total Mbps × 0.324.
- Monthly multiplexed segment requests = average active streams × 2,592,000 / segment seconds.
- Workers requests = segment requests × separate track count where applicable × overhead factor + other API requests. Avoid double counting.
- R2 reads include actual origin GET, HEAD, and other Class B operations. Request hit rates can differ from byte hit rates. Verify with logs.
- At 30-second intervals heartbeat QPS = active streams / 30. Add browsing, search, issuance, renewal, and staff operations separately. Segments bypass Core.

| Scenario | Peak | Average active | Mean bitrate | Mean bandwidth | Monthly transfer | Six-second segments/month |
|---|---:|---:|---:|---:|---:|---:|
| A Low | 1,000 | 200 | 1.5 Mbps | 0.30 Gbps | 97.2 TB | 86.4 M |
| B Typical | 1,000 | 400 | 1.8 Mbps | 0.72 Gbps | 233.28 TB | 172.8 M |
| C Primary planning target | 5,000 proposed | 1,000 | 3 Mbps | 3 Gbps | 972 TB | 432 M |
| Future example | TBD | 10,000 | 3 Mbps | 30 Gbps | 9.72 PB | 4.32 B |

At 10% overhead, A/B/C generate about 95.04M / 190.08M / 475.2M Workers requests. At 1,000 active streams expect 33 heartbeat and 167 segment requests per second. At 5,000 expect 167 and 833 respectively, plus other traffic and bursts.

**Correction to earlier planning.** Peak 1,000 and average 1,000 describe different workloads. The assumed average-to-peak ratio of 35%–50% needs evidence. With constant active concurrency and bitrate, session duration alone does not change watched bytes. Early exits affect active time and wasted prefetch. The 50–130 TB range reflects relatively low concurrency or bitrate. Budget the primary workload separately.

### 6.2 Historical prices and terms requiring verification

| Service | Historical public reference |
|---|---|
| R2 Standard | $0.015/GB-month, $4.50/M Class A, $0.36/M Class B. Historical allowances of 10 GB, 1M A, 10M B. Zero egress charge. |
| R2 Infrequent Access | Exclude from routine playback due to retrieval charges and minimum duration. |
| Workers Paid | From $5/month including 10M requests and 30M CPU-ms. Additional $0.30/M requests and $0.02/M CPU-ms. |
| Bunny Volume | Earlier model used $0.005/GB for the first 500 TB then $0.004/$0.002 tiers. Negotiate larger volumes and confirm regional tiers. |
| Alibaba Cloud OSS + CDN | Storage, operations, CDN transfer, possible HTTPS and origin fees. Check South American regional rates and enterprise agreements. |

Historical scenario C example: 5 TB, multiplexed six-second segments, 90% request hits, no extra requests. Storage $74.85, 43.2M origin reads about $11.95, Workers at 1 ms CPU per request about $139.64, total about $226.44/month. Excludes extra requests, writes, logs, global state, WAF, labor, and tax. At 10% extra requests Workers reach about $153.46. Long-tail titles, dispersed audiences, and cold caches affect hit rates. See [updated rounding and rates](01-research/FEASIBILITY.md).

Earlier discussions considered compliant Cloudflare distribution of R2-hosted media separately from proxying high-volume external origins. No reliable evidence established a mandatory CDN switch at 150–200 TB/month. Historical bandwidth defaults up to 100 Gbps give no account guarantee. Zero egress fees imply neither unlimited throughput nor free CDN features or enterprise SLA. Confirm account limits, private Workers distribution terms, regional experience, and commercial guarantees in writing where possible.

Use Bunny for regional routing or failover based on evidence. Compare Volume and Standard coverage and pricing. Test South American nodes, ISPs, request authorization, protected origin access, cache keys, and spend cutoffs. Keep Alibaba Cloud as an independent alternative. Exclude mainland China CDN by default for the overseas audience.

Official references for revalidation

- [Cloudflare R2 pricing](https://developers.cloudflare.com/r2/pricing/)
- [R2 limits](https://developers.cloudflare.com/r2/platform/limits/)
- [R2 caching](https://developers.cloudflare.com/cache/interaction-cloudflare-products/r2/)
- [Workers pricing](https://developers.cloudflare.com/workers/platform/pricing/)
- [Cloudflare service-specific terms](https://www.cloudflare.com/service-specific-terms-application-services/)
- [Cloudflare historical video/CDN terms explanation](https://blog.cloudflare.com/updated-tos/)
- [Bunny CDN pricing](https://bunny.net/pricing/cdn/)
- [Alibaba Cloud CDN pricing](https://www.alibabacloud.com/en/product/content-delivery-network/pricing)
- [Alibaba Cloud OSS pricing](https://www.alibabacloud.com/en/product/oss/pricing)

Recheck prices, policies, coverage, and framework versions during research. Record dates, regions, versions, and primary evidence. No vendor quote or network benchmark was obtained while compiling the original baseline.

## 7. Budget baseline in USD

### 7.1 One-time hardware and setup

| Equipment | Budget |
|---|---:|
| Two new RTX 5070 Ti cards | $2,400–3,800 |
| 8–16 core CPU | $250–550 |
| Dual-GPU motherboard with verified lanes and spacing | $250–600 |
| 64 GB DDR5 | $350–1,050 |
| 2–4 TB NVMe | $180–500 |
| 1000–1200 W power supply | $200–400 |
| Case and cooling | $150–400 |
| UPS and network isolation | $150–450 |
| Rounded host budget with contingency | $4,500–9,000 |
| Launch preparation | $100–300 |
| **Hardware and preparation** | **$4,600–9,300** |

Hardware items total $3,930–7,750 before contingency. Confirm purchase location, taxes, stock, and models. Verify PCIe layout, cooling, power transients, and UPS sustained capacity. Historical MSRP cannot establish purchase cost.

### 7.2 Monthly infrastructure on the primary route

| Item | Monthly budget |
|---|---:|
| VPS, database, cache, queue, keys | $70–210 |
| R2 storage and origin reads | $80–250 |
| Workers authorization | $30–250 |
| WAF and network security | $25–100 |
| Backups and monitoring | $30–100 |
| GPU electricity | $30–150 |
| Contingency | $35–140 |
| **Planning total** | **$300–1,200** |

Use the scenario table below instead of stacking every maximum. Includes basic database and key backups but excludes full off-site backup of the 5 TB library. Reconcile overlapping items in revised estimates. These are estimates only.

### 7.3 One-time software development for two or three contributors

| Work package | One-time cost |
|---|---:|
| Requirements and architecture | $1,500–4,000 |
| Core backend and frontend | $4,000–10,000 |
| Media processing | $3,000–8,000 |
| Security and download deterrence | $3,000–8,000 |
| Integration and testing | $2,000–6,000 |
| Deployment and launch tuning | $1,500–4,000 |
| Management and contingency | $2,000–10,000 |
| **Total** | **$17,000–50,000** |

### 7.4 Monthly maintenance by the development team

| Work | Monthly cost |
|---|---:|
| Servers and network | $150–400 |
| Database and cache | $100–300 |
| CDN quality and cost | $100–300 |
| Security monitoring and patches | $200–600 |
| GPU and encoding | $100–300 |
| Fixes and minor updates | $500–1,200 |
| Incident reserve | $200–600 |
| AI and development tools | $150–300 |
| **Total** | **$1,500–4,000** |

Assumes a monthly retainer or part-time maintenance totaling 30–80 hours across the team. Define on-call response, included hours, major changes, and emergency overages. Full-time retention of two or three people or strict 24/7 staffing requires new compensation and shift estimates. Avoid double-counting a separate operations team.

### 7.5 Operating scenarios

| Scenario | Monthly transfer | Infrastructure/month | Including maintenance/month |
|---|---:|---:|---:|
| A Low | 97 TB | $270–700 | $1,770–4,700 |
| B Typical | 233 TB | $300–750 | $1,800–4,750 |
| C Average 1,000 streams | 972 TB | $400–1,100 | $1,900–5,100 |
| B + 10% Bunny | 233 TB | $400–1,000 | $1,900–5,000 |
| C + 10% Bunny | 972 TB | $800–1,900 | $2,300–5,900 |
| B fully on Bunny | 233 TB | $1,200–2,700 | $2,700–6,700 |
| C fully on Bunny | 972 TB | $4,400–8,500 | $5,900–12,500 |

### 7.6 Total project investment on the primary route

| Item | Planning range | Reference |
|---|---:|---:|
| Hardware and launch preparation | $4,600–9,300 | $7,500 |
| Software development | $17,000–50,000 | $32,500 |
| Build total from line items | $21,600–59,300 | $40,000 |
| Rounded build allowance | $22,000–60,000 | $40,000 |
| Infrastructure/month | $300–1,200 | $600 |
| Maintenance/month | $1,500–4,000 | $2,400 |
| Technical operations/month | $1,800–5,200 | $3,000 |
| 12 months after launch | $21,600–62,400 | $36,000 |
| Build plus 12 operating months | $43,200–121,700 | $76,000 |
| Historical rounded first-year allowance | $43,000–123,000 | $76,000 |

The first year includes construction plus 12 operating months after launch. List extra development infrastructure beyond launch preparation separately. The 50% tolerance is not a cap. Exclude commercial DRM, full off-site backups, content acquisition and moderation, support, marketing, legal compliance services, native apps, major upgrades, and taxes. Model major CDN switches separately.

## 8. Staffing and implementation plan

| Role | Count | Responsibilities |
|---|---:|---|
| Technical lead / backend | 1 | Architecture, core business, permissions, review, security, major incidents |
| Full-stack engineer | 1 | Web, administration, APIs, tests, defects, iterations |
| Infrastructure / development | 0–1 | GPU, CDN, deployment, monitoring, recovery, performance tests |

The third contributor can be part-time. Cross-train, document, and hand over incident procedures. Avoid concentrating all production credentials in one person. The original development assumption is 8–12 weeks. AI productivity alone cannot justify earlier commitments.

| Weeks | Phase | Deliverables |
|---|---|---|
| 1–2 | Requirements, design, experiments | PRD, HLD/LLD baseline, framework and vendor checks, procurement preparation |
| 2–5 | Core and media | Catalog, accounts, administration, upload through encoding, encryption, and playback |
| 3–6 | Security | Isolation, keys, tokens, abuse controls, download deterrence |
| 5–7 | Integration | Deployment automation, monitoring, backup, recovery |
| 7–9 | Validation | Staged load, failure injection, security regression, field networks |
| 9–10 | Progressive rollout | Billing, regional QoE, quotas, rollback |
| 10–12 | Acceptance and contingency | Fixes, runbooks, recovery drill, launch approval |

## 9. Acceptance targets pending validation, without SLA commitments

- Pass end-to-end tests at peak 1,000. Stage scenario C up to 5,000. Measure control plane, edge, queue, and database limits independently. Run sustained tests for stability.
- Target ≥99% playback success, P95 first frame ≤3 seconds, and stall time <1%. Define samples by device, region, ISP, and network conditions.
- Deny unauthorized segments and keys, expired or cross-video tokens, direct origins, cache bypass, and unauthorized fallback access. Verify legitimate playback, seeking, switching, and retries.
- Treat 90% request hits as a modeling target. Observe at least seven days of actual requests, CPU, origin reads, costs, and long-tail traffic during rollout. Set 50/80/100% budget alerts and enforceable emergency limits.
- Target database RPO ≤15 minutes and RTO ≤4 hours initially. Define and test separate key, library, and site recovery goals. Exercise single-node failures, backup integrity, and recovery permissions.
- Target 95%+ core business coverage and comprehensive behavior and branch coverage in security-critical paths. Require integration and E2E tests, race detection, fuzzing, lint, static analysis, and dependency and secret scans. Coverage alone cannot demonstrate correctness.

## 10. Documentation-first engineering

### 10.1 Proposed repository structure

```text
lumio/
├── AGENTS.md
├── README.md
├── docs/
├── research/              # Isolated experiments, proofs of concept, and primary evidence
├── apps/
│   ├── core/              # Preserve the official Laravel Go application layout
│   ├── worker/            # Go GPU execution node
│   ├── edge/              # Cloudflare Workers / TypeScript
│   └── keyserver/         # Key Service
├── packages/              # Extract packages only for demonstrated reuse
├── infrastructure/        # Compose / CDN / monitoring / deploy
├── tests/                 # integration / E2E / security / performance
└── go.work                # Multiple modules pending ADR
```

During documentation, create only documentation, research, indexes, necessary experiments, and example configuration. Initialize applications after approval. Avoid empty scaffolds, duplicate abstractions, and unnecessary frameworks.

### 10.2 Required documentation coverage

Default to Markdown. Consolidate overlapping files and avoid empty templates. Use OpenAPI YAML for contracts and machine-readable configuration and budget models where appropriate.

| Directory | Topics |
|---|---|
| `docs/` | README navigation, STATUS, GLOSSARY, CHANGELOG, indexes |
| `00-project/` | PROJECT_OVERVIEW, PROJECT_SCOPE, REQUIREMENTS, NON_FUNCTIONAL_REQUIREMENTS, ROADMAP, MILESTONES, TEAM_RESPONSIBILITIES, ACCEPTANCE_CRITERIA |
| `01-research/` | LARAVEL_GO_RESEARCH, FRAMEWORK_COMPATIBILITY, TECHNOLOGY_COMPARISON, CLOUDFLARE_RESEARCH, CDN_COMPARISON, VIDEO_CODEC_RESEARCH, GPU_BENCHMARK_PLAN, VIDEO_PROTECTION_RESEARCH, OPEN_QUESTIONS |
| `02-architecture/` | HLD, SYSTEM_CONTEXT, COMPONENT_ARCHITECTURE, MODULE_BOUNDARIES, NETWORK_TOPOLOGY, DEPLOYMENT_ARCHITECTURE, DATA_FLOW, TRUST_BOUNDARIES, DISTRIBUTED_ARCHITECTURE, SCALABILITY |
| `03-domain/` | DOMAIN_MODEL, BUSINESS_RULES, USER_MANAGEMENT, AUTHORIZATION, VIDEO_CATALOG, VIDEO_LIFECYCLE, PLAYBACK_SESSION, SEARCH, WATCH_HISTORY, CONTENT_MODERATION, ADMINISTRATION |
| `04-design/` | LLD_CORE, LLD_WORKER, LLD_EDGE, LLD_KEYSERVER, DATABASE_DESIGN, DATA_DICTIONARY, API_DESIGN, INTERNAL_PROTOCOL, EVENT_SCHEMA, QUEUE_DESIGN, WORKFLOW_DESIGN, CACHE_DESIGN, ERROR_HANDLING, IDEMPOTENCY |
| `05-media/` | VIDEO_PIPELINE, GPU_SCHEDULING, TRANSCODING, ENCODING_PROFILES, HLS_PACKAGING, VIDEO_ENCRYPTION, PLAYER_DESIGN, STORAGE_LAYOUT, CDN_ARCHITECTURE, MULTI_CDN |
| `06-security/` | SECURITY_ARCHITECTURE, THREAT_MODEL, ATTACK_SURFACE, NETWORK_SECURITY, APPLICATION_SECURITY, AUTHENTICATION, SECRET_MANAGEMENT, KEY_MANAGEMENT, ANTI_DOWNLOAD, ANTI_HOTLINKING, ABUSE_PREVENTION, RATE_LIMITING, WATERMARKING, WORKER_SANDBOX, SUPPLY_CHAIN_SECURITY, SECURITY_TEST_PLAN, INCIDENT_RESPONSE |
| `07-frontend/` | FRONTEND_ARCHITECTURE, INFORMATION_ARCHITECTURE, USER_FLOWS, PAGE_SPECIFICATIONS, DESIGN_SYSTEM, INTERNATIONALIZATION, ACCESSIBILITY |
| `08-infrastructure/` | INFRASTRUCTURE_DESIGN, SERVER_SIZING, GPU_HARDWARE, NETWORK_CONFIGURATION, ENVIRONMENTS, DOCKER_ARCHITECTURE, CI_CD, OBSERVABILITY, LOGGING, BACKUP_RESTORE, DISASTER_RECOVERY |
| `09-testing/` | TEST_STRATEGY, UNIT_TESTING, INTEGRATION_TESTING, E2E_TESTING, PERFORMANCE_TESTING, LOAD_TESTING, SECURITY_TESTING, FAILURE_TESTING, RELEASE_GATES |
| `10-operations/` | OPERATIONS_MANUAL, DEPLOYMENT_RUNBOOK, ROLLBACK_RUNBOOK, INCIDENT_RUNBOOK, MAINTENANCE_PLAN, MONITORING_ALERTS, SLO_SLI, TROUBLESHOOTING |
| `11-budget/` | CAPACITY_MODEL, HARDWARE_BUDGET, DEVELOPMENT_BUDGET, INFRASTRUCTURE_BUDGET, OPERATIONS_BUDGET, CDN_COST_MODEL, TOTAL_COST_OF_OWNERSHIP |
| `12-compliance/` | PRIVACY, DATA_RETENTION, CONTENT_POLICY, COPYRIGHT_POLICY, ABUSE_REPORTING, REGIONAL_COMPLIANCE |
| `13-development/` | CODING_STANDARDS, PROJECT_STRUCTURE, DEVELOPMENT_WORKFLOW, AI_AGENT_WORKFLOW, CODE_REVIEW, DOCUMENTATION_POLICY, DEFINITION_OF_DONE, IMPLEMENTATION_PLAN |
| `adr/` | ADR registry, template, significant decisions, alternatives, and consequences |
| `specifications/` | Task index, templates, implementation specifications, dependencies, and acceptance tests |

Maintain a central Requirements Traceability Matrix, Risk Register, Open Questions Register, and Development Readiness Report. Avoid duplicate records. Write all documentation, project management materials, budgets, code, and diagram labels in English. Use Mermaid for diagrams. Reserve Chinese for conversations with the owner.

### 10.3 Documentation quality

Include purpose, scope, status, context, requirements, design, constraints, dependencies, security, failure scenarios, alternatives, trade-offs, acceptance criteria, and references as appropriate. Use Draft, Proposed, Accepted, Superseded, or Deferred. Assign REQ, DES, SEC, and TEST identifiers. Map baseline security IDs and trace REQ → DES → TASK → TEST → Acceptance.

Maintain one canonical source for each fact with relative links. Record research URLs, dates, versions, validation steps, and results. Mark assumptions, TBDs, and unverified claims. Never present planned experiments, load tests, or vendor responses as completed. Record architecture changes and trade-offs in ADRs. Review contracts, tests, budgets, and operations for consistency after core changes.

### 10.4 Agent workflow and context

Keep AGENTS.md concise. Include architectural constraints, security invariants, document navigation, selective loading, coding and testing rules, review, and definition of done. Load only task-relevant material and keep shared context stable. The earlier estimate of 80–140 documents and 100K–250K tokens was illustrative. Let complexity determine scope.

Workflow: Requirement → Specification → Implementation Plan → Coding → Tests → Security Review → Independent Code Review → Acceptance → Documentation Update.

Specify ID, objective, requirements and design references, inclusions and exclusions, dependencies, constraints, security, acceptance, and tests. Efficient models may handle research and expansion. Reserve deeper reasoning for HLD, threat modeling, independent review, and final approval checks. Require review and ADRs for architecture changes. Record conflicts between code and documentation before resolving them. Allow an initial 3–7 days for documentation within the delivery timeline and adjust for validation delays.

## 11. Open questions and research priorities

| ID | Question | Priority and verification |
|---|---|---|
| OQ-01 | Current Laravel Go stability, authentication, authorization, migrations, transactions, locking, queues, workflow semantics | P0. Official source and isolated experiments |
| OQ-02 | Private R2 and Workers video terms, account bandwidth, capacity, current pricing | P0. Terms, written support confirmation, 100 GB sample |
| OQ-03 | Online users versus sustained playback, peaks, bitrate, region, duration | P0. Validate business data and retain A/B/C |
| OQ-04 | Target countries, user and operator locations, privacy, rights, uploads, moderation | P0. Owner and qualified compliance review |
| OQ-05 | Can 5 TB cover renditions, originals, backups, and growth? | P0. Measure actual samples, duration, and output |
| OQ-06 | Dual GPU purchase location, models, board lanes, power, throughput, electricity | P0. Quotes and benchmarks |
| OQ-07 | Shared segments, per-request checks, key isolation, token format, renewal, revocation | P0. Warm and cold caches, permissions, device experiments |
| OQ-08 | Global limits, concurrency, disconnection, clock skew, cost exhaustion | P0. Redis or edge coordination, false positives, failures |
| OQ-09 | Multi-CDN authorization, private origins, Bunny coverage | P1, P0 before integration. Verify official mechanisms and measure |
| OQ-10 | Miami/Ashburn hosting, Latin American QoE, fallback routes | P0. Test by country, device, ISP |
| OQ-11 | Availability, database, key and media recovery, source retention, recovery cost | P0. Select RPO/RTO and exercise recovery |
| OQ-12 | Team capabilities, maintenance scope, on-call response, major upgrade costs | P0. Staffing and contract review |
| OQ-13 | Lumio domain and trademark | Confirm before commercialization. Only the name is decided. |
| OQ-14 | Frontend compatibility, product detail, sign-in, publication, search, reporting | P0/P1. Product specifications and experiments |

Official technical references to recheck during research: [Laravel Go](https://laravel.com/go), [Laravel GitHub](https://github.com/laravel), [FFmpeg documentation](https://ffmpeg.org/documentation.html), [NVIDIA Video Codec SDK](https://developer.nvidia.com/video-codec-sdk), [HLS RFC 8216](https://www.rfc-editor.org/rfc/rfc8216), [hls.js](https://github.com/video-dev/hls.js), [OWASP ASVS](https://owasp.org/www-project-application-security-verification-standard/), [OWASP API Security](https://owasp.org/www-project-api-security/). Historical material cannot replace current version checks and local validation.

## 12. Reusable project instructions

The following text can be used in the Lumio ChatGPT project with this document and both original DOCX proposals as shared sources.

```text
Act as Lumio's long-term architecture and engineering collaborator.
Read LUMIO_PROJECT_CONTEXT.md, current approved designs and ADRs, and task-relevant references.
Lumio targets secure, affordable video delivery in Latin America. Use Laravel Go, a modular monolith, distributed media infrastructure, preferred R2 and Workers delivery, two new GPUs, and in-house download deterrence. Defer commercial DRM. Two or three people develop and maintain the system.
Work documentation first. Do not implement production code without owner approval. Design for verification, least privilege, isolation, cost, operational simplicity, and vendor portability.
Distinguish decisions, options, estimates, and verified facts. Never invent tests, quotes, or terms. Cite current official sources for versions, prices, and policies.
Model 1,000 peak and 1,000 average separately. Use broad ranges and distinguish build, infrastructure, maintenance, and other commercial expenses.
Use reviewed repository documents and ADRs as engineering authority. Flag conflicts. Avoid repeating answered questions. State reversible assumptions and present consequential security, business, or budget choices with impacts.
Use traceability, independent specifications, staged review, and acceptance gates. Load relevant context only. Write all repository material in English. Use Chinese only in conversation with the owner.
```

## 13. Coding agent documentation kickoff prompt

This reusable prompt assumes repository and official reference access. Keep the context file at the repository root or under research/input when migrating, or link its current location in docs. Historical suggestions require review.

```text
# Lumio Documentation & Architecture Initialization

ROLE
Act as a senior software, video streaming, security, and DevOps architect. Develop the planning baseline into independently reviewable, implementation-ready engineering documentation.

INPUT
Read the baseline and existing repository documents. Respect confirmed requirements and review proposed, assumed, and unverified items. Retain Laravel Go, a team of two or three, two new RTX 5070 Ti cards, preferred R2 and Workers, and in-house protection without commercial DRM. Do not default to Hertz/Gin, RabbitMQ, or Rust workers.

SCOPE
Restrict work to research, architecture, requirements, specifications, documentation, and isolated experiments. Preserve the stack. Write deliverables into the repository in English. Keep experiments separate from production and mark unverified claims.

PRINCIPLES
Documentation First; Security First; Modular Monolith First; Distributed Infrastructure; Least Privilege; Zero Trust; Fail Secure; Observability; Automated Testing; Infrastructure as Code; Vendor Portability; Operational Simplicity; Cost Efficiency; AI-agent-friendly; Avoid Premature Optimization.

RESEARCH
Check official documentation, source, and standards for Laravel Go transactions, locks, authentication, permissions, queue and workflow recovery, S3, Workers caching and pricing, video terms, Bunny coverage and origins, FFmpeg/NVENC, browser AES-128 HLS, global limits, GPU isolation, Latin American networks, and compliance. When offline or lacking hardware, document blockers and reproducible checks. Record URL, date, version, sample, results, and limitations.

DESIGN REQUIREMENTS
1. Define Core, Worker, Edge, Key Service, trust boundaries, private isolation, distributed processing, and portable storage/CDN interfaces.
2. Cover PRD/NFR, domain model, data dictionary, state machines, HLD, LLD, APIs, events, internal protocols, and exceptions.
3. Design quarantine, quotas, durable jobs, leases, heartbeats, idempotency, retries, GPU scheduling, renditions, HLS/AES, atomic publication, and object lifecycles.
4. Require private storage, authorization before caching, scoped expiring tokens, separate video keys, no shared key caching, global sessions, rate limits, bulk download controls, watermarking, and equivalent fallback authorization. Explain non-DRM limitations.
5. Address STRIDE and OWASP threats, segmentation, compromised nodes, service identities, keys, supply chains, cost exhaustion, incidents, and recovery.
6. Model peak and average 1,000 separately, 5 TB for 10,000 videos, and peak 5,000. Reproduce bandwidth, monthly transfer, R2 and Workers requests, CPU, GPU throughput, growth, and multi-CDN costs. Show ranges and exclusions.
7. Design deployment, monitoring, CI/CD, rollout, rollback, drills, operations, and on-call coverage for two or three people. Review the original 8–12 week schedule against current scope.
8. Record open PRD questions. Document reversible proposals without inventing approvals.

DOCUMENTATION
Follow §10 for project, research, architecture, domain, detailed design, media, security, frontend, infrastructure, testing, operations, budget, compliance, development, ADRs, and specifications. Prioritize consistency over file count. Use Markdown, Mermaid, machine-verifiable contracts, traceable IDs, relative links, status, and acceptance criteria. Maintain status, risks, open questions, and navigation.

AGENT WORKFLOW
Keep AGENTS.md short with stable constraints, selective loading, and definition of done. Give each task an independent scope, references, dependencies, acceptance, and tests. Review core design and security changes. Report and resolve conflicts.

EXECUTION PHASES
Phase 0: Inspect the repository, reconcile the baseline, and establish indexes, status, glossary, and tracking.
Phase 1: Research official sources, run experiments, build a risk matrix, compare options, and draft ADRs.
Phase 2: Prepare PRD, NFR, domain model, HLD, network topology, boundaries, and threats.
Phase 3: Detail LLD, database, APIs, workflow, media, players, and security.
Phase 4: Prepare tests, infrastructure, budget, operations, recovery, development, and agent protocols.
Phase 5: Independently review architecture, security, and consistency. Fix conflicts, links, and unsupported assumptions.
Phase 6: Produce task dependencies, specifications, milestones, acceptance, and DEVELOPMENT_READINESS_REPORT.md.
Write each phase to the repository and update status. Report decisions and blockers after phases 0 and 1. Continue dependent documentation, escalate high-risk decisions, and avoid blocking on minor unknowns.

QUALITY GATE
Require traceable requirements, consistent interfaces, explicit trust boundaries, reproducible capacity and cost calculations, verifiable recovery, assigned risks, and measurable acceptance. Keep incomplete experiments pending and unverified objectives marked Target. Document counts, coverage, and generated output cannot establish correctness alone.

FINAL DELIVERABLES
Deliver navigation, HLD/LLD, domain and interface contracts, media and security architecture, budget and capacity models, deployment and operations runbooks, tests and acceptance plans, AGENTS.md, ADR registry, traceability matrix, risk and question registers, independent specifications, and a development readiness report.

Production implementation requires completed architecture and core security design, mitigation plans, successful necessary experiments, and owner approval.
Begin with Phase 0 and Phase 1.
```

## 14. First steps after migration

1. Upload this file and both original Word proposals to Lumio Project Sources.
2. Optionally configure the project instructions in §12.
3. Start a dedicated Lumio — Architecture & Documentation conversation for OQ-01, OQ-02, and scope confirmation.
4. Give the §13 prompt to a coding agent with repository access. Use the ChatGPT project for research, design discussion, and independent review. Keep formal specifications in Git.
5. Split later discussions into Laravel Go Research, Media Pipeline, Security and Download Deterrence, Infrastructure and Cost, Frontend, and Review and Delivery to limit context growth.

---

**Status at original handoff.** The project baseline and historical budgets were compiled. Full repository documentation, experiments, procurement quotes, vendor commitments, regional network measurements, and load tests remained outstanding. This baseline does not authorize launch.
