# API contracts and delivery boundaries

Draft · DES-24 / DES-25 · 2026-12-12 · Client 0.2.0-draft · Staff and internal 0.1.0-draft

This is the contract for the 69 proposed actions in the [authorization matrix](../06-security/ACTIONS.csv). It defines design-time HTTP surfaces and internal facts. No service is deployed. The remaining product entry points are listed below. See the [review plan](../specifications/API_REVIEW.md) for evidence.

## DES-24 HTTP surfaces

| Contract | Relative root | Caller and boundary |
|---|---|---|
| [Client](contracts/client.openapi.yaml) | /api/v1 | 6 entry, 6 audience, 17 personal, and 16 studio operations. Guests may browse eligible works. Account and channel actions require authenticated context. |
| [Staff](contracts/staff.openapi.yaml) | /staff/v1 | 12 administrative actions. Require the protected staff ingress, current staff assignment, verified MFA, and case or financial scope. |
| [Internal](contracts/internal.openapi.yaml) | /internal/v1 | 12 workload operations. Propose mutual TLS with purpose-specific service identity and request-level resource checks. Never mount this surface on the public ingress. |

Roots denote separate routing contexts. A path prefix alone grants no protection. Use separate client generation targets. Components in each [OpenAPI 3.1.1](https://spec.openapis.org/oas/v3.1.1.html) document are self-contained. The proposed bearer and cookie transports need browser and framework validation. ADR-002 remains open.

Each operation links to one action via `x-action` and one canonical target kind via `x-resource`. `x-domain` identifies the coordinating module, `x-relation` a primary record or projection source, and `x-test` a [scenario group](../specifications/AUTHORIZATION_REVIEW.md). A relation reference does not grant write access. Compound effects follow [transaction rules](../03-domain/TRANSITIONS.md).

### Resolution and representation

- Resolve the principal from the authenticated session or service connection. A route account ID is the target of a delegated action, never the caller identity. Resolve /me from the session. On nested routes verify parent membership and target ownership using stored relationships. Recheck at commit. Never trust request-supplied roles, balances, scope, or raw origin paths.
- Use UUID identifiers, RFC 3339 timestamps with offsets, and integer millisecond positions. Monetary minor units and points are decimal strings to avoid browser numeric precision loss. Check signed PostgreSQL bigint bounds, currency scale, and quote equality on the server. Omitted optional properties and explicit null differ. Reject unknown JSON properties.
- Filter rows before counts and pagination. Bind opaque cursors to actor, filter, ordering, and scope. Default page size 20, maximum 100. An absent next_cursor means the end. Sort with a stable ID tie-breaker. Expired or incompatible cursors require a fresh list.
- Only return declared fields. Return no-store on protected responses. The Edge ciphertext cache uses a separate media contract. Never cache session links, account responses, upload capabilities, or clear keys. Redact credentials, URLs containing capabilities, and raw payment material from logs.
- Cookie-dependent mutations require origin and CSRF checks. Reassess the transport before enabling a browser client. For HLS, the audience key request requires a scoped playback credential, even for a free session. Successful key responses are exactly 16 raw bytes. Binary length, TLS, cookies, and response headers require runtime tests.

### Commands and errors

Every non-GET operation in this draft requires an Idempotency-Key UUID, including link issuance, staff inspections, and job heartbeats. Use a fresh key for each new command or heartbeat and retain it across transport retries. Scope the key by authenticated principal and action. Before identity exists, use a server-bound initiation context and action, never a shared anonymous namespace. Bind a digest of the canonical target, request, and preconditions. Never cache a reusable secret as the replay result.

1. Check current authority before returning a prior result. The same request retrieves the committed effect or pending operation. Reissue an expired capability only after fresh authorization. Deny revoked authority without disclosing the prior response.
2. A reused key with different content returns 409 idempotency_conflict. A concurrent duplicate waits for the first transaction or receives a retryable response. Preserve natural resource uniqueness beyond the command cache lifetime.
3. Check expected_version against the target aggregate. For channel membership and staff assignments use the parent channel or account version. Publication schedules and commits use expected_generation. A stale mutation returns 409 state_conflict and requires a fresh read. A changed quote requires renewed consent.
4. A 202 response acknowledges durable intake. It does not establish fulfillment, payout, or object deletion. A 204 job claim means there is no eligible work. Retry with backoff. A 204 personal deletion returns no body.

| Status | Consumer behavior |
|---|---|
| 400 / 422 | Correct malformed input or invalid business fields. |
| 401 | Obtain valid authentication for the requested realm. |
| 403 | Respect denial. Offer purchase only for playback_locked after audience checks. |
| 404 | Treat hidden and unknown resources identically. Do not infer availability from another channel or cached page. |
| 409 | Inspect the stable code. Refresh changed terms, respect stream limits or insufficient points, discard stale worker output, or resolve conflicting retries. |
| 429 / 503 | Honor Retry-After when supplied. Retry with bounded backoff and the original confirmation key. Never infer missing coverage from a timeout. |

Errors use application/problem+json with code, message, and correlation_id. The shared error vocabulary is a superset. Clients branch on code, never localized text. A transport failure alone cannot justify repeating an external charge or transfer.

## Cross-boundary flows

### Identity and account recovery

The six entry operations have no prior account requirement. An empty OpenAPI security array does not remove initiation checks. Require a trusted request context, origin protection for browser mutations, rate limits and server-side challenge binding. No other endpoint may use this exemption.

1. guest.start sets a bounded guest cookie. It confers no account privileges, channel membership or paid access. Registration and sign-in start distinct challenges for email, Google or Apple. Accept provider proofs through a separately verified adapter only. Provider callbacks and actual proof delivery are still pending.
2. Bind every challenge to its purpose, initiating context, method, expiry and verified subject. Accept single-use proof only for that challenge. identity.exchange consumes registration or sign-in evidence and returns the proposed account bearer session. Registration establishes one default channel exactly once. Do not auto-link matching email addresses or use a guest as proof of account ownership.
3. recovery.start returns the same accepted shape and comparable timing regardless of account existence. recovery.finish consumes only recovery evidence, invalidates prior sessions and pending challenges, and requires fresh sign-in. This draft assumes a verified email recovery path. Provider-only recovery and credential replacement need separate design. Never unlock a suspended account through recovery.
4. session.end terminates the caller's current session. session.revoke_all requires recent authentication and invalidates all of the caller's sessions. Recheck dependent playback sessions at renewal and key issuance. No session or proof value belongs in logs, URLs or stored replay bodies. A lost credential response requires a fresh authenticated exchange or new challenge, never a second registration.

### Price and order preparation

quote.create resolves one eligible offer version and optional promotion for the signed-in buyer. Freeze the final price, terms, target, currency or points, expiry and single-use confirmation ID. The response is a proposal. Require deliberate consent to the displayed terms. The ID alone cannot prove consent.

- Cash: order.create accepts only the matching quote and expected cash total. Bind at most one order to a quote and snapshot its lines. Start with pending payment and fulfillment. No provider call, grant or debit occurs during preparation. checkout.confirm matches the buyer, order, quote, confirmation ID and total before starting a payment attempt.
- Points: points.spend consumes the matching quote directly. Reject cash quotes and compare offer version and points exactly. A point-priced offer cannot create a cash order.
- Recheck eligibility, coverage, validity and promotion availability under the relevant locks before the first effect. If a title became free or covered, stop and resolve access. Do not silently reprice. Replay an authorized committed result before attempting another purchase. Different keys cannot consume one confirmation twice. Expired unconfirmed orders require fresh terms. Reconcile late provider receipts independently of quote expiry.

### From selection to delivery

1. Read title details and the current release ID. A free or covered title may start full playback. A locked title can start only an eligible preview. A preview never accepts a pass ID. A successful full session cannot be issued as a preview fallback.
2. Checkout confirmation consumes an existing server quote and order. A points purchase consumes a matching quote and explicit confirmation. Only the points purchase can debit for a viewing pass. Poll the authorized order read after asynchronous payment.
3. Resolve the same viewing on reconnect. Enforce the current account slot and re-evaluate rights on renewal. Preserve the original scope. A preview upgrade requires a separate full request. Changing layouts cannot start a new charge.
4. The player requests playlists and segments from Edge. Edge validates every request before lookup. On an authorized miss, delivery.read may resolve a private object reference. Core never streams the video. Playback.key is the protected player-facing route. Key Service uses key.issue to obtain a current Core decision before returning the matching key. The internal decision contains no key bytes.

### From upload to publication

Client 0.2 changes the reservation response. Remove the premature revision_id and add reservation_version. A revision requires a verified source. This is a breaking change from the previous draft.

1. submission.create returns submission_id, submission version, reservation_id, reservation_version and a short-lived upload capability. Store the digest, expected bytes, declaration and initial metadata. Upload bytes directly to quarantine. submission.edit changes the draft version independently of the reservation. Require complete metadata before submission.
2. upload.complete checks the reservation version, channel, author, parent submission, expiry and quota. A 202 response means verification is queued. Pin the object version, independently verify its size and digest, consume or release quota once, and refuse replacement or late completion. upload.status returns source_id only in the verified state.
3. revision.submit checks the draft version and matching verified source. Snapshot the metadata and rights declaration, create the submitted revision and record durable processing intent together. The response version now refers to the revision. Only this step returns a new revision_id. Retrying the same command must resolve the original revision. processing.status exposes an author-scoped summary with its own version. Ready means processing finished, without any right to publish.

After revision submission, a worker claims a job, renews the same generation, receives input and output capabilities scoped to registered objects, and submits a manifest reference. Job completion does not publish. The publisher rechecks the scheduled actor, rating, review, trust, and expected generation. Expiration of an archive is a separate operation targeting an exact original version.

### Provider callbacks and manual settlement

The external callback URL, signature scheme, vendor headers, and acknowledgement body depend on the selected provider. Do not expose the internal payment-events route as a provider webhook. The authorized adapter verifies the original vendor request and supplies a normalized event. Core validates merchant, currency, amount, and order against durable facts. A reversal requires a separate reversal_ref, including when the original receipt arrives later. Deduplicate the provider event and the receipt independently. Preserve surplus receipts without duplicating delivery.

Only a funded line can produce a fulfillment effect. Statement amounts are absent until assessment. A confirmed zero is represented as the string "0". The settlement record endpoint records a transfer made outside the application. It cannot send money.

## DES-25 Internal events

The [event schema](contracts/events.schema.json) uses JSON Schema 2020-12. Every event carries event_id, event_type, schema_version, aggregate_kind, aggregate_id, aggregate_version, sequence, occurred_at, correlation_id, and a closed payload. The outbox ID is event_id. Persist aggregate_version separately from sequence because one state change may produce several facts. Sequence orders events within an aggregate only.

| Event | Producer | Consumer obligation |
|---|---|---|
| VideoPublished | Catalog | Refresh the projection only for the current generation. |
| VideoWithdrawn | Catalog | Hide stale entries, propagate revocation, and preserve paid history. |
| ReceiptConfirmed | Payments | Check allocation and current reversal state. Only funding can trigger fulfillment. |
| GrantRevoked | Entitlement | Re-evaluate other grants before denying renewal. |
| AssessmentFrozen | Earnings | Preserve the evidence cutoff and batch association. Never trigger automatic payment. |

Commit facts with business changes. A consumer applies its local effect and inbox identity together. Deduplicate by consumer and event_id. On gaps reload current state. A distinct payment fact requires reconciliation regardless of timestamp. Quarantine unknown schema versions and malformed payloads without acknowledging a business effect. The five events cover selected transitions, not the entire workflow.

## Open contract inventory

These entries have no independent authorization action in this version. Keep them disabled until the action, target, policy, replay rules, and tests are reviewed. Existing named actions must not be silently reused to fill gaps.

| Area | Missing entry points or decisions |
|---|---|
| Identity | Challenge delivery, provider callbacks and linking, provider-only recovery, credential replacement, MFA and session transport validation |
| Discovery and profiles | Channel and series reads, episode lists, creator posts and comment lists, locale preferences, viewing progress writes |
| Upload and studio | Resumable part coordination, draft retrieval, subtitle registration, page sanitization, private invitations |
| Commerce | Order history, top-ups, subscription enrollment, offer creation, promotion administration, refunds and disputes |
| Playback | Explicit stop, first frame and progress telemetry, guest limit configuration, final native HLS credential transport |
| Operations | Staff case queues, status lookup for pending commands, exports, hold administration, key rotation, and external payment provider binding |

Prioritize the dependencies for a single guest-to-paid playback journey and one creator upload before generating clients. This is a first contract review, not authorization to implement production routes.
