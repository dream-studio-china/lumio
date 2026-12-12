# Authorization model

Draft · DES-20 through DES-23 · 2026-12-12. This proposal applies the [owner decisions](../00-project/SCOPE.md) to the [domain model](../03-domain/DOMAIN_MODEL.md). The [action matrix](ACTIONS.csv) defines candidate permissions. [Validation](../specifications/AUTHORIZATION_REVIEW.md) separates synthetic policy results from required integration evidence.

## DES-20 Decision contract

One request selects one action and one authority realm. Resolve the action from the handler. Resolve actor, effective roles, and target relationships on the server. Never union privileges across realms. A staff reviewer who is also a creator must enter the appropriate workflow. A service acting on a delayed request must prove its own scope and revalidate the original delegation where relevant.

| Input | Trusted source |
|---|---|
| Principal | Current account or guest session, or authenticated workload identity. Reject suspended accounts, invalid credentials, and expired sessions. |
| Resource | Load the canonical record and its parent chain. For creation, resolve the existing parent. Reject a route channel that disagrees with the stored channel. |
| Action | Stable verb from the matrix. A read does not imply list, export, write, or admin access. |
| Context | Server time, policy version, MFA evidence, audience policy, current grant facts, job generation, and session scope as required by the action. |
| Result | Decision, internal reason, permitted projection or asset scope, expiry if applicable, correlation ID, and policy version. Never include secret material. |

Only an explicit allow permits an effect. A missing action, role, relationship, or required check denies access. If a required authority is unavailable, return a retryable failure with no protected data or side effect. Do not convert uncertainty into a purchase prompt. An optional absent grant after a successful lookup is a normal lack of coverage.

| Result | Proposed external behavior |
|---|---|
| Unauthenticated | Request sign-in for account-only actions. Guests remain eligible for permitted free content. |
| Hidden | Return the same unavailable response as an unknown resource. Omit records from lists, counts, search facets, notifications, and shared metadata. |
| Forbidden | Reject a known action outside the actor's authority. Do not disclose staff role names or reviewer details. |
| Locked | Only after audience and visibility checks, expose applicable offers and any authorized preview. Never bill automatically. |
| Limit reached | Explain the stream limit to the affected account. Keep an unused viewing pass available. |
| Retry | Report temporary unavailability. Preserve confirmation identity for safe retries. |

### Reading the matrix

Each row requires the exact action, realm, and target kind, one listed role, every realm guard below, and every space-separated check. A role name has meaning only within its realm. No wildcards or implicit inheritance. The matrix is a design artifact. It cannot authorize a request on its own.

| Realm | Mandatory guards | Role source |
|---|---|---|
| entry | Request bound to a server-recognized initiation context and within abuse limits | Visitor without account authority |
| audience | Active account or valid scoped guest context | Authenticated session type |
| personal | Active account and server-resolved target | Account identity |
| channel | Active account with a current membership on the canonical channel | One active channel role per account and channel |
| staff | Active account, active staff assignment, and verified MFA for this session | Selected staff role |
| service | Authenticated workload with current audience, purpose, and credential scope | Service identity, never a user role |

Only the signed-in owner of a private resource passes `self`. For an order this means its buyer, not the seller. Resolve membership for each target including bulk operations. Apply row scope before pagination and totals. Use explicit field selections when serializing. Reject a mixed-authority bulk mutation atomically unless the endpoint explicitly defines independent commands. UI visibility never replaces the server check.

### Entry, intake and purchase guards

- Entry requires request_bound and abuse_limits before any action. guest_policy limits anonymous sessions. method_allowed restricts initiation methods. challenge_bound checks expiry, purpose, one-time use and the initiating context. login_proof and recovery_proof are distinct server decisions. account_allowed rejects suspended or otherwise ineligible accounts. recent_auth requires fresh verification for mass revocation.
- author requires the recorded submitting account even for a channel owner. reservation_bound and revision_bound check the entire stored parent chain. reservation_open also checks expiry and version. verified_source requires completed verification for this submission and immutable object version. declarations requires complete metadata and the appropriate rights snapshot.
- quote_current binds buyer, target, terms, expiry, promotion, amount and confirmation context to trusted records. cash_only and points_only enforce mutually exclusive tender paths. Recheck uncovered before a new effect. A legitimate retry resolves the original effect after authorization and never incurs a second charge.

## DES-21 Channel and staff authority

The proposed single-role channel profiles fit the [dictionary](../04-design/DATA_DICTIONARY.md). Owner can administer a channel, editor handles content, publisher handles release requests and offers, designer manages presentation, moderator handles comments, analyst reads aggregate playback, and finance reads channel-specific financial summaries. Every registered account can submit through its own default channel. A suspended channel or revoked membership cannot write.

- **Editorial checks.** Quota reserves capacity against the responsible account. Editable means the current mutable draft. Draft scope issues a short review-only preview of a specific submitted revision. It cannot authorize audience playback or source download. A schedule references the current frozen revision. Publication still requires independent checks at execution.
- **Delegation.** Permit only approved channel roles on the same channel. An owner cannot grant platform roles. Serialize membership edits and preserve at least one active owner. Require a separate verified transfer procedure for ownership changes. Staff assignment forbids self-elevation and unapproved role grants.
- **Staff decisions.** Assigned means the current work item belongs to the reviewer or authorized queue. Independent means no self-review, channel-management conflict, or financial interest. For settlement, also exclude the operator who assessed any included item. This separation is proposed for review with the small team. An auditor has no modification rights.
- **Content and reports.** Require a reason for privileged changes. Staff inspection uses a case-specific review scope. Trusted creator status can waive ordinary manual video review only. It grants no staff authority, unrestricted HTML, rating exemption, or audience override. Reports accept an eligible content reference and never return another reporter's identity.
- **Projection.** Analytics exposes aggregated channel metrics. Finance exposes attributed sales, assessed amounts, and settlement state, excluding viewer identity, provider details, and other contributors' earnings. Audit queries use restricted fields and an explicit purpose. An export must recheck scope at generation and retrieval. No export action is enabled by this draft.
- **Presentation and social actions.** Require sanitized page revisions and moderated post assets. Apply accessibility rules to follows, visibility to interactions, and ownership to personal removal. Restrict offer edits to platform price bounds. Keep payment and staff controls outside creator HTML.

## DES-22 Audience, grants, and viewing

```mermaid
flowchart TD
    A["Resolve title and viewer"] --> B{"Published, visible and eligible?"}
    B -->|No| H["Hide protected details"]
    B -->|Unknown| R["Retry without charging"]
    B -->|Yes| C{"Free or valid coverage?"}
    C -->|Unknown| R
    C -->|Yes| D["Request full scope"]
    C -->|No| E{"Eligible preview?"}
    E -->|Yes| F["Request preview scope"]
    E -->|No| G["Show applicable offers"]
    D --> I["Reserve or reuse a valid slot"]
    F --> I
```

**Visibility** combines publication, withdrawal, country, applicable rating, category enablement, and any private invitation. Only public titles pass listing. Unlisted titles may open directly. An invitation permits consideration of a private title and cannot replace a paid grant. Withhold restricted categories where evidence is missing. Apply the same boundary to captions and thumbnails. See [audience policy](../02-architecture/POLICIES.md).

**Coverage** is free access or at least one active source owned by this account covering this video. Evaluate inclusive start, exclusive end, revocation, actual scope, and any pass binding at server time. Check title ID, purchased collection edition and inclusion terms, creator plan scope, or eligible tier as appropriate. A role, follow, save, tip, balance, or expired order cannot satisfy coverage. Two managers in common never connect subscription catalogs. See [commerce](../03-domain/COMMERCE.md) and ADR-005.

**Charging** requires a separate authenticated command. Resolve the selected eligible offer and its amount, currency or points, recipient, validity, and terms before confirmation. Bind confirmation to those facts and the actor. A changed quote needs new consent. For points purchases, recheck existing coverage and available lots inside the transaction. A tip requires an eligible recipient and never issues a grant. A player, feed prefetch, retry, or renewal cannot initiate spending.

**Delivery** requires a current release, matching principal, active lease and generation, session purpose, permitted asset class, and expiry. Capacity defaults to two account-wide slots with tier overrides. Apply an independent anonymous limit. Recheck coverage on renewal and key delivery. An existing preview stays bounded until an explicit scope upgrade. Never fall back from an expired full session to a preview under the same credentials. When one grant disappears, another valid source may sustain full access after reassessment. A per-view pass follows one viewing through reconnects. See [lease recovery](../03-domain/TRANSITIONS.md).

**Revocation** invalidates new decisions against the updated authority. Recheck membership and policy inside the write transaction after locking. Recheck scheduled work at execution. After withdrawal, deny new credentials, renewals, and keys. An existing Edge credential may persist until its expiry or earlier propagated revocation. Measure this separately from already buffered content. The maximum acceptable delay and signature format remain open under ADR-002.

## DES-23 Service identities and enforcement

| Principal | Required binding | Explicit exclusions |
|---|---|---|
| Worker | Assigned queue for claim. Subsequent operations require worker, job, step, current generation, time, and scoped input, output or key. Validate manifest on completion. | Business DB, full queue credentials, unrelated jobs, release writes |
| Publisher | Expected revision, current delegated authority, classification, trust or approval, sealed outputs, due schedule, publication generation, and no withdrawal | Grant, settlement, or review decisions |
| Edge | Validate delivery credential, canonical path, resource scope, release, asset type, and time before cache lookup. Only share matching ciphertext. | Key issuance, direct account writes, arbitrary origin paths |
| Key Service | Current Core playback decision plus matching session and key reference, or a separate job-scoped worker request | Public key caching, bulk key access, credential logging |
| Payment adapter | Verified provider and merchant identity, event provenance, order, amount, currency, and replay handling | Browser-driven confirmation or direct grant issuance |
| Fulfillment | Confirmed funding, matching line effect, no blocking reversal, and idempotency guard | Independent charge initiation or new offer terms |
| Archiver | Exact archived version, deadline reached, holds clear, recovery dependencies satisfied | Published objects, keys, unrelated originals |

A queued command records initiating actor, channel, target revision, and expected generation. A worker's technical identity never substitutes for an actor's revoked business authority. Require purpose-specific credentials for each service, including on private networks. Unknown authority state fails closed.

## Enforcement and remaining data decisions

Laravel Go handlers and background jobs call the same domain checks. Constrain reads at query construction, then verify the object and returned fields. Persist privileged decisions with actor, realm, target, reason, time, outcome, policy version, and correlation ID. Log denied attempts separately when the business transaction rolls back. Aggregate routine segment telemetry without persisting one audit row per segment.

Current dictionary gaps include staff case assignment, verified session assurance, eligibility evidence references, and service credential provenance. Resolve these before API or physical schema approval. Prefer a minimal outcome and expiry over raw identity evidence. Never place secrets in the action matrix or audit trail.

Reference guidance reviewed 2026-12-12: [OWASP Authorization Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html), [OWASP API1 object-level authorization](https://owasp.org/API-Security/editions/2023/en/0xa1-broken-object-level-authorization/), and [OWASP Transaction Authorization](https://cheatsheetseries.owasp.org/cheatsheets/Transaction_Authorization_Cheat_Sheet.html). The role profiles and action names are Lumio proposals.
