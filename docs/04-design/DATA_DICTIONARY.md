# Logical data dictionary

Draft · DES-18 · 2026-12-12. Use with the [relational design](DATABASE_DESIGN.md) and [domain ownership matrix](../03-domain/DOMAIN_MODEL.md). These are candidate relations and business fields. Final migrations, concrete state enums, provider fields, and framework-owned tables remain open.

## Notation

- Each row has an implicit UUID primary key named `id` and `created_at timestamptz` unless the rules specify a natural PK instead. Mutable roots also carry `updated_at timestamptz` and a positive `version bigint` for conditional edits.
- Fields are required unless marked `?`. An untyped name ending in `_id` is a UUID reference to the indicated local entity. Other untyped fields are text. External identifiers and opaque references use text explicitly. Use restrictive foreign keys by default. No cascade from account or content removal into financial records.
- Type aliases: `ts` = timestamptz, `n` = bigint, `i` = integer, `b` = boolean, `j` = jsonb. Financial amounts are integer minor units in an explicit currency. Points are integer units. Duration and position use milliseconds. Store locale and language tags separately from country codes. Use UTC instants with exclusive end times.
- PK replaces the implicit ID. U means unique. FK names implicit parent links where unambiguous. List composite foreign keys explicitly. Text states use constrained vocabularies from the [transition rules](../03-domain/TRANSITIONS.md). JSON snapshots retain historical terms and do not replace indexed relationships. Checks spanning several rows require a transaction.
- A pseudonymous guest or account maps to a playback principal. For administrative commands actor means the authenticated account, channel means the delegated scope, and payee means a separately verified settlement reference. These identities are never interchangeable.

## Identity and channels

| Relation | Business fields | Integrity and purpose |
|---|---|---|
| accounts | status, locale?, suspended_at:ts?, session_generation:n | Stable person identifier across sign-in methods |
| identity_challenges | context_ref, purpose, method, protected_subject_ref, account_id?, observed_generation:n?, expires_at:ts, consumed_at:ts?, attempts:i | Bind purpose and context. Require generation for existing account challenges. Single consumption before expiry. Never store raw proof. |
| account_sessions | account_id, generation:n, protected_session_ref, authenticated_at:ts, expires_at:ts, revoked_at:ts? | U(protected_session_ref). Require current generation and valid lifetime. |
| login_identities | account_id, provider, subject, verified_at:ts?, credential_ref? | U(provider, subject). Normalize verified email subjects. Store only protected credential references. |
| staff_roles | account_id, role, granted_at:ts, revoked_at:ts? | One active assignment per account and role. Administrator operations require verified MFA. |
| channels | handle, name, biography?, state, current_page_id? | U(normalized handle). Page must belong to this channel. |
| channel_members | channel_id, account_id, role, revoked_at:ts? | U(channel_id, account_id) while active. Preserve history. Serialize owner changes. |
| page_revisions | channel_id, revision_no:i, author_id, sanitized_ref, policy_version:n, status | U(channel_id, revision_no) and U(channel_id, id). Reference isolated rendered output. |
| playback_principals | account_id?, guest_ref?, expires_at:ts? | Exactly one identity. U(account_id), U(guest_ref). Guest requires expiry. |
| stream_limits | tier_id?, max_streams:i | One default and at most one override per tier. Positive count. Default two. |

## Intake, publication, and moderation

| Relation | Business fields | Integrity and purpose |
|---|---|---|
| videos | channel_id, visibility, publication_state, current_release_id?, generation:n, access_mode, withdrawn_at:ts? | FK(id, current_release_id) to releases(video_id, id). Live requires a pointer. Withdrawal increments generation. |
| submissions | video_id, actor_id, state, current_revision_id? | The current revision belongs to this submission and video. Distinct from the live release. |
| submission_drafts | submission_id, title, description?, language?, rights_snapshot:j | PK(submission_id). Version independent of the upload reservation. Validate complete metadata on submit. |
| upload_quotas | account_id, period_start:ts, period_end:ts, limit_bytes:n, reserved_bytes:n, used_bytes:n, tier_id? | U(account_id, period_start). Nonnegative counters, no overlapping periods per account. |
| upload_reservations | submission_id, quota_id, object_ref, expected_bytes:n, expected_digest, state, expires_at:ts | U(object_ref), U(submission_id, id). Positive reservation, consumed or returned once. |
| sources | submission_id, reservation_id, object_version, digest, size_bytes:n, verified_at:ts | U(reservation_id), U(submission_id, id). FK(submission_id, reservation_id) to upload_reservations. Keep the record after bytes expire. |
| revisions | video_id, submission_id, revision_no:i, draft_version:n, source_id, title, description, language, rights_snapshot:j, state | U(video_id, revision_no), U(video_id, id), U(submission_id, id). U(submission_id, draft_version). Composite links to submissions(video_id, id) and sources(submission_id, id). |
| trust_decisions | channel_id, actor_id, decision, effective_at:ts, reason | Append-only. Recheck the latest effective decision at publish time. |
| rating_decisions | revision_id, scheme, rating, policy_version:n, decided_at:ts, actor_id | Version classification decisions. Missing required classification blocks publication. |
| review_decisions | revision_id, decision, reviewer_id?, trust_decision_id?, reason, decided_at:ts | Exemptions require matching active trust. Manual decisions require an authorized reviewer. |
| distribution_rules | video_id, country, action, starts_at:ts, ends_at:ts?, policy_version:n | Validate market and interval. Explicit policy for unknown territory and restricted categories. |
| private_access | video_id, account_id, revoked_at:ts? | One active invitation per pair. Visibility permission alone cannot unlock paid content. |
| reports | reporter_id?, target_kind, target_ref, revision_id?, reason, status, handler_id?, resolution? | Typed target resolved by moderation. Require immutable revision evidence for video reports. Restrict reporter data. |
| publication_schedules | video_id, revision_id, expected_generation:n, due_at:ts, source_zone, state | FK(video_id, revision_id) to revisions. Recheck all eligibility at execution. |
| releases | video_id, revision_id, asset_set_id, review_decision_id, rating_decision_id, published_at:ts | U(video_id, id). FK(video_id, revision_id, asset_set_id) to asset_sets. Decisions must match the revision. |
| categories | parent_id?, slug, label | Parent refers to categories. U(slug). Reject cycles. |
| tags | slug, label | U(slug) |
| video_categories | video_id, category_id | PK(video_id, category_id) |
| video_tags | video_id, tag_id | PK(video_id, tag_id) |
| series | channel_id, title, state | Editorial grouping |
| episodes | series_id, video_id, position:i, label | U(series_id, position), deferrable for reorder. ID remains stable. |

## Media and retention

| Relation | Business fields | Integrity and purpose |
|---|---|---|
| processing_jobs | revision_id, profile_version:n, state, next_step, ready_at:ts | U(revision_id, profile_version) for a logical job. Retry through attempts. |
| step_attempts | job_id, step, generation:n, worker_ref, lease_until:ts, state, output_ref?, error_class? | U(job_id, step, generation). Only the current leased generation can complete. |
| asset_sets | video_id, revision_id, job_id, manifest_digest, sealed_at:ts?, verified_at:ts? | U(video_id, revision_id, id). FK(video_id, revision_id) to revisions. Match job revision. |
| media_assets | asset_set_id, scope, kind, track_key, object_prefix, digest, key_ref?, duration_ms:n, language?, width:i?, height:i? | U(asset_set_id, scope, track_key). One record per manifest or track, no per-segment DB lookup. Never store key material. |
| archive_entries | source_id, object_ref, object_version, digest, verified_at:ts?, policy_version:n, delete_after:ts?, state, deleted_at:ts? | U(object_ref, object_version). No implicit deadline. Missing policy blocks deletion. |
| archive_holds | archive_entry_id, reason, actor_id, released_at:ts? | Any open hold blocks expiry. Record release separately from destruction. |

## Offers, orders, and external money

| Relation | Business fields | Integrity and purpose |
|---|---|---|
| collections | owner_channel_id, name, state | Commercial grouping independent of episode order |
| collection_editions | collection_id, edition_no:i, effective_at:ts | U(collection_id, edition_no). Immutable membership snapshot |
| edition_items | edition_id, video_id | PK(edition_id, video_id). Preserve all sold editions. |
| membership_tiers | code, name, state | U(code). Platform membership |
| creator_plans | channel_id, scope_version:n, state | Channel scope proposed under ADR-005. Cross-channel coverage requires explicit mapping. |
| tier_titles | tier_id, video_id, starts_at:ts, ends_at:ts? | U(tier_id, video_id, starts_at). No implied tier inheritance. |
| plan_titles | plan_id, video_id, starts_at:ts, ends_at:ts? | U(plan_id, video_id, starts_at). Explicit subscription coverage |
| offer_versions | offer_key, revision_no:i, kind, video_id?, edition_id?, plan_id?, tier_id?, pack_points:n?, price_minor:n?, currency?, price_points:n?, terms:j | U(offer_key, revision_no). Exactly one target. Exactly one price unit. Terms include collection inclusion and watch duration. |
| promotions | code, rules_version:n, starts_at:ts, ends_at:ts?, conditions:j, max_uses:n? | U(code, rules_version). Serialize limited redemptions. |
| subscriptions | account_id, offer_version_id, provider_ref?, auto_renew:b, state, next_due_at:ts? | Paid periods survive cancellation of renewal. One billing obligation per period. |
| quotes | account_id, offer_version_id, confirmation_id, tender, units:n, currency?, promotion_id?, terms:j, expires_at:ts | U(confirmation_id), U(account_id, id, tender). Immutable quote. Currency required only for cash. Positive units for points. |
| orders | account_id, quote_id?, tender?, operation_key, currency, total_minor:n, state, subscription_id?, period_start:ts? | U(account_id, operation_key). U(subscription_id, period_start) for renewals. One currency per order. Unique quote for interactive orders. See [purchase binding](PHYSICAL_HANDOFFS.md#purchase-and-replay). |
| order_lines | order_id, line_no:i, offer_version_id, list_minor:n, discount_minor:n, final_minor:n, terms:j | U(order_id, line_no), U(order_id, id). Validate totals and snapshot conversion, price, and scope. |
| line_channels | line_id, channel_id | PK(line_id, channel_id). Attribution only. Do not sum receipts through this join. |
| redemptions | promotion_id, order_id, discount_minor:n, state | U(promotion_id, order_id). Record consumed or released reservations. |
| payment_attempts | order_id, merchant, attempt_key, external_ref?, state | U(merchant, attempt_key), U(order_id, merchant, id). Merchant includes provider namespace. |
| provider_events | merchant, event_ref, receipt_ref?, kind, received_at:ts, digest, state | U(merchant, event_ref). Record unmatched reversals before receipt matching. |
| receipts | order_id, attempt_id, merchant, provider_receipt, amount_minor:n, currency, received_at:ts | U(merchant, provider_receipt), U(order_id, id). FK(order_id, merchant, attempt_id) to payment_attempts. Preserve surplus receipts. |
| funding | order_id, receipt_id | PK(order_id), U(receipt_id). FK(order_id, receipt_id) to receipts. One funding receipt proposed in ADR-008. |
| reversals | receipt_id, merchant, external_ref, amount_minor:n, kind, state | U(merchant, external_ref). Lock receipt before checking cumulative amount. |
| fulfillments | order_id, line_id, effect, state, applied_at:ts? | U(line_id, effect). Reference funding(order_id) and order_lines(order_id, id). |

## Points, grants, and playback

| Relation | Business fields | Integrity and purpose |
|---|---|---|
| points_accounts | account_id, balance:n | PK(account_id). Nonnegative, reconciled against signed postings. |
| ledger_entries | account_id, quote_id?, tender?, operation_key, kind, delta:n, fulfillment_id?, original_entry_id?, offer_version_id?, terms:j | U(account_id, operation_key), U(account_id, id), U(fulfillment_id). Unique quote for interactive points purchases. Nonzero signed units. Append compensating entries. |
| credit_lots | account_id, credit_entry_id, remaining:n, expires_at:ts?, expiry_entry_id? | U(credit_entry_id), U(account_id, id). FK(account_id, credit_entry_id) to ledger_entries. Nonnegative remaining units. Expiration consumes a lot once. |
| lot_allocations | account_id, debit_id, lot_id, units:n | PK(debit_id, lot_id). Positive units. Composite FKs to ledger_entries(account_id, id) and credit_lots(account_id, id). |
| tips | debit_id, channel_id | U(debit_id). A tip cannot fund playback. |
| grants | account_id, fulfillment_id?, debit_id?, offer_version_id, starts_at:ts, ends_at:ts?, revoked_at:ts?, reason? | U(fulfillment_id), U(debit_id). Exactly one source. Check purchaser, eligible source kind, and matching offer. End must follow start. |
| viewing_passes | grant_id, viewing_id?, bound_at:ts?, closed_at:ts? | PK(grant_id), U(viewing_id). Only per-view grants. Never rebind a closed pass. |
| viewings | principal_id, video_id, mode, start_key, first_frame_at:ts?, ended_at:ts?, watched_ms:n | U(principal_id, start_key). Record the first successful start once. |
| playback_sessions | viewing_id, release_id, grant_id?, scope, expires_at:ts, revoked_at:ts? | Validate matching video, principal, mode, and scope. Store no bearer credential. |
| stream_leases | principal_id, slot:i, viewing_id, generation:n, state, expires_at:ts | Candidate PostgreSQL authority under ADR-007. PK(principal_id, slot). U(viewing_id) for active or reserved rows. |

## Community, library, assessment, and operations

| Relation | Business fields | Integrity and purpose |
|---|---|---|
| follows | account_id, channel_id | PK(account_id, channel_id). No subscription effect. |
| reactions | account_id, video_id, kind | PK(account_id, video_id, kind) |
| posts | channel_id, author_id, body, image_refs:j, state | Filter by visibility and moderation. |
| comments | author_id, video_id, parent_id?, body, state | Parent belongs to the same video. |
| saved_titles | account_id, video_id | PK(account_id, video_id) |
| viewing_progress | account_id, video_id, mode, position_ms:n, updated_at:ts | PK(account_id, video_id, mode). Reject stale updates. |
| assessments | channel_id, payee_ref, period_start:ts, period_end:ts, cutoff:ts, currency, amount_minor:n?, operator_id?, rationale?, state, adjusts_id? | Pending is null. Zero requires explicit assessment. Adjustments reference an earlier assessment. |
| assessment_evidence | assessment_id, fact_kind, fact_ref, digest | PK(assessment_id, fact_kind, fact_ref). Freeze source membership and cutoff. |
| settlement_batches | payee_ref, currency, period_start:ts, period_end:ts, state, frozen_at:ts? | Lock before adding or freezing items. |
| settlement_items | batch_id, assessment_id | PK(assessment_id). One payable batch per assessment. |
| payment_records | batch_id, payment_route, external_ref, amount_minor:n, currency, operator_id, paid_at:ts | U(payment_route, external_ref), U(batch_id). One confirmed full payment per batch initially. |
| command_results | actor_ref, operation, operation_key, request_digest, result_ref | PK(actor_ref, operation, operation_key). Reject conflicting replays. |
| outbox | aggregate_kind, aggregate_ref:uuid, aggregate_version:n, sequence:n, event_type, schema_version:i, correlation_ref:uuid, occurred_at:ts, payload:j, ready_at:ts, sent_at:ts? | U(aggregate_kind, aggregate_ref, sequence). Map id to event_id, aggregate_ref to aggregate_id, and correlation_ref to correlation_id. Payload excludes secrets. |
| inbox | consumer, event_id:uuid, applied_at:ts | PK(consumer, event_id). External event identity survives outbox cleanup. |
| audit_entries | actor_ref, channel_id?, action, target_ref, reason, correlation_ref, occurred_at:ts | Append only. Restrict access and retention by data class. |

Sales and playback details are projections over order lines, receipts, reversals, ledger entries, and viewings. They do not own money. For evidence and reports with several target types, validate typed references in the owning command and retain a stable snapshot or digest. Physical design should prefer concrete foreign keys when the target set is closed.

## Authorization inputs pending physical design

The [authorization model](../06-security/AUTHORIZATION.md) requires additional facts. These are logical dependencies, outside the candidate relation count. Choose a verified source before enabling dependent routes.

| Input | Minimum binding | Invalid or missing evidence |
|---|---|---|
| Session assurance | Account, session, MFA verification time, expiry, and revocation | No staff action |
| Staff case assignment | Case, scoped resource, assignee or queue, effective interval | No case access or decision |
| Eligibility evidence | Principal, applicable scheme and market, outcome, expiry, and policy version | Withhold affected restricted content |
| Workload credentials | Service, purpose, target scope, expiry, and current generation where applicable | No delegated operation |
| Scheduled authority | Actor, channel, revision, action, expected publication generation | Block if the original delegation cannot be revalidated |
| Privileged decision log | Correlation ID, realm, actor, action, target, reason, outcome, policy version, and time | Do not complete a privileged mutation without its audit record |

Resolve staff conflicts against channel membership, recorded assessors, and beneficiary attribution. Preserve the acting human separately from the executing workload. No raw identity documents, passwords, or service keys belong in these decision records.
