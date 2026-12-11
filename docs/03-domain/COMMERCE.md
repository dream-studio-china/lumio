# Transactions, viewing rights, and creator earnings

Draft · 2026-12-12 · The [PRD](../00-project/PRD.md) defines the business models. Proposed transaction and accounting behavior requires review before API design is final.

See the [domain model](DOMAIN_MODEL.md) for write ownership and the [transaction boundaries](TRANSITIONS.md) for replay and recovery. Creator subscription scope across multiple channels remains open under ADR-005.

## DES-05 Separate titles from offers

A video identifies content. An offer specifies the rights a customer can acquire. A title can belong to several collections and accept multiple grants. Publication and key management refer to revisions. Ordinary re-encoding preserves purchases. Assign a new content ID when replacing a work with a different one.

| Offer | Verify at playback | Exclusions |
|---|---|---|
| Single title | Buyer, video, validity, revocation | Other works by the creator |
| Collection | Buyer, purchased scope, membership, validity | Titles outside the scope |
| Creator subscription | Creator, validity, eligible catalog | Explicitly separate purchases |
| Platform membership | Tier in the video's allowed set and validity | Purchase-only or points-only titles |
| Points | Quote, confirmation, debit, resulting grant | A balance alone never authorizes a charge |

First check publication, geographic limits, and applicable identity rules. If the title is free, issue full access without a payment, points debit, or paid subscription. Otherwise evaluate active grants. Allow playback without a points debit if any grant covers the title. Otherwise allow only an eligible configured preview or return a locked state. Show applicable offers and wait for an explicit choice. Membership or subscription cannot bypass a points-only restriction. If eligibility is unknown, show temporary unavailability and block charging.

Example: creator A offers one tier-eligible video, a second points-only video, and a third in a purchased collection. A qualifying member who owns the collection can watch the first and third without spending points. Show a quote for the second. Membership expiry leaves the collection intact. Withdrawal overrides every grant.

Free access describes price. Guests may watch eligible free videos and previews after audience checks. Record free views, previews, paid views, and creator review sessions separately. A free episode is a complete free title. It does not unlock the rest of a series.

On a change from free to paid, re-evaluate at issuance and renewal. Preserve historical purchases and never bill retroactively. If a title becomes free between quote and confirmation, recheck before debiting points. Free access must leave existing purchase records intact.

## DES-06 Payments, fulfillment, and points

1. Snapshot offer version, scope, amount, currency, duration, attribution, and rule version. Represent money in integer minor units and points in independent integer units. The client selects the offer. The server determines the terms.
2. Track orders, payment attempts, and fulfillment separately. The return page reads status only. Verify provider authenticity, order ownership, amount, and currency. Deduplicate provider events by ID and enforce unique fulfillment by business order. Reconcile multiple receipts separately.
3. Persist confirmed receipts and pending fulfillment together. Retry delivery reliably. If a charge succeeds but delivery fails, show processing and support reconciliation. Prevent duplicate grants or earnings records. Query the provider before retrying after timeouts.
4. Serialize spending checks for each account. Check eligibility, existing coverage, current quote, and balance in the transaction. Commit ledger entry, balance, grant, and pending event together. Repeated confirmation returns the original result. Insufficient funds abort the transaction. Concurrent requests for the same lasting right charge once.
5. Link refunds and chargebacks to original transactions through reversals. Preserve history. Recompute access after reversing one source. Partial refunds, spent points, and successive renewals need policy decisions. Route unmatched exceptions to manual review.

Automatic renewal is configurable for memberships and creator subscriptions when supported by the provider. Check expiry at playback even if scheduled jobs run late. Segments, retries, rendition changes, and routine renewals must never initiate payment.

## Points and collection scope

The owner confirmed three points modes and two collection policies. Timing and retry details below are proposed.

| Mode | Store at purchase | Replay and changes |
|---|---|---|
| Permanent | Video ID, debit, no scheduled expiry | No new charge for replay, device changes, or re-encoding. Suspend withdrawn content but retain the purchase record. |
| Timed | Start event, duration, start and end timestamps | Propose starting on successful debit with an exclusive end. Offer repurchase after expiry without automatic debits. |
| Per view | One viewing pass per explicit confirmation | Reuse the pass for reconnects, renewals, and seeks. Confirm a new viewing separately. Grace period and startup failure compensation are open. |
| Fixed collection | Immutable member list or version at purchase | Exclude additions. Removal from a collection does not automatically revoke purchased access. |
| Collection with future additions | Collection ID, purchased policy, membership history | Cover newly published additions automatically. Propose retaining previously covered titles subject to global withdrawal. |

Offer changes affect new orders only. Separate viewing passes from short-lived playback tokens. Reuse confirmation IDs for network retries. Reconcile playback failures before restoring points. A client report alone is insufficient. Allow staff review.

## DES-07 Records, assessment, and manual settlement

**The owner confirmed that the initial release will not calculate revenue shares automatically.** Show two detail views. Operations assesses amounts before manual settlement. Display pending assessment separately from zero earnings.

- Sales: track order lines or points spending, timestamp, item, creator associations, actual receipts by currency or points, refunds, and reversals. Separate top-ups from consumption. Record a multi-creator collection sale once with multiple associations. Avoid double-counting total revenue. Do not allocate platform memberships automatically.
- Playback: track video, creator, viewing ID, grant source, start, first frame, and watch time. Renewals and segments do not add views. Separate failures, retries, previews, and anomalous traffic. Hide viewer identities and other creators' income from creator views.
- Assessment: filter or export by creator and period. Record approved amount, currency, rationale, operator, time, source range, and cutoff. Never infer amounts payable from plays, points, or prices.
- Settlement: propose batches by creator, currency, and period. Freeze assessed items. Record external payment reference, amount, time, and operator. Prevent duplicate settlement. Reconcile uncertain outcomes first. A later refund creates a review item. Operations chooses the adjustment and links it to the original record.

## DES-15 Pricing and points

Use USD as the reference currency and preserve order and settlement currencies separately. Snapshot applied rates, offer price, currency, discount, promotion ID, and final amount. Creators set prices within platform bounds. Validate limits server-side and define discount stacking and rounding before checkout.

Maintain a points wallet only. Record top-ups, grants, expiry, spending, tips, and reversals as separate ledger events. Track expiring lots and prevent duplicate expiry. Confirm a tip explicitly and record the recipient channel. Retrying confirmation cannot charge twice, grant playback, or automatically set a cash payout. Show tips separately for manual assessment. Define eligible point types and spending order before launch.

Reserve referral commissions and advertising for independent extensions. Neither participates in initial checkout.

## Open business parameters

- Launch markets, operating entity, content categories, currencies, and providers. Validate notifications, status queries, refunds, and reconciliation after selection.
- Numeric pricing bounds, tier inheritance, provider renewal support, and cancellation terms.
- Rates, taxes, channel fees, point conversion, bonus points, refund and chargeback responsibility, settlement intervals, and payout thresholds.
- Compensation and support when titles are withdrawn, creators leave, or collection membership changes.
