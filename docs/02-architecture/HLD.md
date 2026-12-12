# Lumio high-level architecture

Draft · 2026-12-12 · For review against the [baseline](../LUMIO_PROJECT_CONTEXT.md) and [release requirements](../00-project/PRD.md). The framework is selected. Component behavior and deployment topology need validation.

## Responsibilities and trust boundaries

```mermaid
flowchart TB
  U["Web / H5"] -->|"Submissions, catalog, rights, sessions"| C["Laravel Go Core"]
  U -->|"Time-limited object upload"| Q["Private quarantine"]
  P["Payment provider"] -->|"Verified payment events"| C
  C --> D[("PostgreSQL")]
  C --> S[("Session and job coordination")]
  W["Isolated media worker"] -->|"Claim, heartbeat, completion"| C
  W -->|"Current job only"| Q
  W -->|"Candidate version only"| V["Private staging"]
  C -->|"Verify and seal"| V
  C -->|"Commit immutable objects"| R["Private release storage"]
  U -->|"Playlists and segments"| E["Edge authorization and cache"]
  E -->|"Cache miss"| R
  U -->|"Protected key endpoint"| K["Key Service"]
  K -->|"Verify session and rights"| C
  W -->|"Job-scoped key"| K
```

Core includes the control plane and restricted publication jobs. Use storage-side copies or equivalent sealing. API servers never proxy media. Test write isolation across three buckets or equivalent boundaries. GPU nodes cannot access the business database, consume the entire Redis queue, or modify published objects.

The [domain ownership matrix](../03-domain/DOMAIN_MODEL.md#des-16-module-ownership) defines the authoritative writer for each business record. See [state transitions](../03-domain/TRANSITIONS.md) for coordination across modules and recovery after interrupted commands.

Core is a modular monolith. Transactions may coordinate several modules while each module owns its writes. Caches and search indexes cannot independently authorize access. Key Service holds secrets. The database stores references only.

## DES-01 / DES-02 Submission, processing, and publication

1. All registered users can submit their own work. Validate account, quota, and declaration before reserving space and issuing scoped upload access. Completion triggers verification. Reconcile size, digest, and version. Release expired reservations once. Late callbacks cannot revive expired jobs.
2. Pin the source version or copy into immutable storage before parsing under resource limits. Identify work by revision, encoding profile version, and step. Increment the lease generation on reassignment. Isolate outputs by attempt and reject stale completions.
3. Require approval for the current revision unless a trusted creator qualifies for exemption. Record trust and policy versions. Recheck trust at commit and return unapproved work to review if revoked. Verify rendition manifests, digests, duration, and key references. Seal outputs and verify completeness in release storage. Bind approval or exemption and outputs to the same revision.
4. Within one transaction check revision, moderation, verification, withdrawal status, and expected prior version. Switch the publication pointer and write a pending event atomically. Preserve the previous pointer on failure. Reconcile sealed but invisible objects. Deduplicate index updates by event ID.
5. On withdrawal stop issuance and renewal first. Clean indexes and caches asynchronously. Stale events, decisions, and jobs cannot republish content. Before physical deletion check references, recovery windows, and retention rules.

## DES-03 Entitlements and playback

On creation and renewal, Core checks account or guest session, availability, version, scope, and time before allocating or renewing a slot atomically. Submission rights, administration, and history alone confer no full playback. Scope review previews separately. Never expose the raw source.

Bind short-lived credentials to the session, title, version, resource scope, and expiry. Cap expiry at the end of the grant. Edge validates each request before cache lookup. Separate ciphertext by version, rendition, and object. The key endpoint verifies current rights independently and never caches clear keys. Validate credential transport with Safari and hls.js.

Revocation, early termination, and withdrawal stop new grants and key delivery. Measure remaining segment token lifetime plus clock skew against the agreed window. Evaluate edge revocation synchronization if tighter bounds are needed. Delivered keys and bytes cannot be recalled.

## Failure handling and review

- If eligibility or concurrency coordination is unavailable, reject creation and renewal with a retryable error. Avoid suggesting another purchase. Existing credentials cannot outlive their validity.
- Recover missing queue entries from durable jobs. Choose Workflow or a PostgreSQL state machine after crash tests.
- Suspend key delivery during outages. Restore database, key references, and media together. Offline GPUs should affect only new processing.
- Record providers, token format, lease storage, and deployment in ADRs. See [experiments](../specifications/WEEK_01.md) and [security review](../06-security/THREAT_MODEL.md).

## DES-04 through DES-07 Distribution and transactions

Evaluate private R2 and Workers under the [feasibility plan](../01-research/FEASIBILITY.md) for terms, request cost, and regional caches. See [commerce rules](../03-domain/COMMERCE.md) for DES-05 through DES-07. Providers report financial facts to Core. Edge, players, and GPUs cannot modify orders. Preserve grants by source and retain the purchased charging and collection terms. Re-evaluate sessions after grant changes. Use PostgreSQL transactions internally and reconciliation for external payments and manual settlements.

After point-in-time recovery, reconcile provider records, points, rights, and paid batches before resuming charges and settlements. Database RPO does not authorize loss of confirmed payments.

## DES-08 Media shape and duration

Read display orientation including rotation metadata before selecting renditions. Preserve display aspect ratio and avoid cropping or stretching. Test both 1920×1080 and 1080×1920 alongside rotated sources. The product has no editorial duration ceiling. Enforce bounded processing through resumable uploads, storage reservations, checkpointed work, per-step resource budgets, and explicit capacity errors. Never silently truncate a long video.

## DES-09 Free, preview, and paid access

Resolve availability before price. Return full access for eligible free titles or covered grants, scoped preview access for eligible samples, and a locked state otherwise. Keep service errors distinct from denial. Allow eligible guests to view free titles and configured previews under DES-12. Even free sessions require scoped delivery credentials. Keep staff review separate from audience previews.

Propose a creator-selected opening duration as the first preview format. Produce a separate bounded asset from the approved revision, with its own manifest, segments, key, and cache namespace. When the boundary falls inside a segment, package a shorter final segment. Never rely on a player timer to protect the full stream. If the preview is missing or stale, show the poster. Recheck rights on upgrade, renewal, and policy changes. Apply withdrawal to both assets.

## DES-10 Creator pages and social actions

Support custom HTML and restricted CSS without creator JavaScript. Propose an allowlist for elements, attributes, styles, theme tokens, and media references. Validate and sanitize with a maintained parser before publishing an immutable revision. Preview through the same isolated renderer. Keep revision history, rollback, report handling, and an emergency disable switch.

Render on a separate cookie-free site inside a sandboxed frame with no privileged capabilities. Restrict resource loads by policy. Disallow creator scripts, forms, embedded frames, arbitrary external trackers, and top-level navigation. Keep account, payment, follow, and moderation controls outside the frame. Never pass auth credentials or payment data into creator markup. Serve the standard channel on failure. Trusted video status does not exempt HTML review.

Core owns social actions and comment moderation. Bind follows and likes to unique actor-target pairs. Expose no transferable playback credentials in share links. Separate comment visibility, report state, and creator trust.

## DES-11 Responsive entry

Use the [entry rules](../07-frontend/PRODUCT_DIRECTION.md) for initial home navigation only. Share one player and one authorization flow across layouts. Changing layout must not create a second financial action or viewing record.

## Authorization enforcement

[DES-20 through DES-23](../06-security/AUTHORIZATION.md) distinguish audience, personal, channel, staff, and service operations. Use the [action matrix](../06-security/ACTIONS.csv) when defining routes and queued commands.

## DES-12 through DES-15 Policy boundaries

Apply [audience, channel, archive, and commerce policies](POLICIES.md) to discovery, scheduled publication, purchase, playback, and recovery. Free, unlisted, trusted, and paid status cannot override rating and country restrictions.
