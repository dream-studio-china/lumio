# Product decisions and release boundaries

Owner response · 2026-12-12 · The numbers below match the 40 planning questions. This record supplements the [PRD](PRD.md). Scope decisions do not certify compliance, provider eligibility, technical readiness, or delivery dates.

**Initial** identifies intended product capabilities. **Conditional** depends on a policy or a provider. **Reserve** preserves an extension point without building the feature. **Later** defers delivery. **Evaluate** keeps the choice open.

## Audience and accounts

| ID | Stage | Decision |
|---|---|---|
| Q01 | Initial | Target Latin America first and design for global expansion. Individual launch countries remain open. |
| Q02 | Conditional | Support general-purpose video. Adult content is a possible category. No decision to enable it in any market has been made. |
| Q03 | Initial | Provide manual language selection and an extensible locale catalog beyond Spanish, Portuguese, and English. Final language list pending. |
| Q04 | Initial | Apply country-specific content availability rules. |
| Q05 | Initial | Mandatory content ratings. Require classification before publication. |
| Q06 | Initial | Allow guests to watch eligible free videos and previews without sign-in. |
| Q07 | Initial | Support email, Google, and Apple sign-in. |
| Q08 | Conditional | No blanket phone or real-name requirement for ordinary accounts. Evaluate creator verification separately. Audience eligibility is a separate check. |
| Q09 | Initial | Default to two simultaneous streams per account. Allow tier-specific limits. |
| Q10 | Initial | Support multiple channels per account with one by default. |

## Commerce

| ID | Stage | Decision |
|---|---|---|
| Q11 | Initial | Support multiple currencies with USD as the reference currency. |
| Q12 | Initial | Creators price their offers within platform limits. |
| Q13 | Initial | Support points top-ups, grants, and expiration. |
| Q14 | Initial | Points wallet only. No user cash balance. |
| Q15 | Conditional | Configurable subscription and membership auto-renewal where the provider supports it. |
| Q16 | Initial | Support coupons, promotions, and discounts. |
| Q17 | Reserve | Separate future module for invitations, referrals, commissions, and distribution partners. |
| Q18 | Reserve | Allow future pre-roll, mid-roll, and feed ad placements. No initial ad delivery commitment. |
| Q19 | Initial | Support voluntary tips in points. |

## Media and storage

| ID | Stage | Decision |
|---|---|---|
| Q20 | Initial | Publish up to 1080p initially. Reserve 4K support. |
| Q21 | Initial | Archive original uploads independently and delete automatically after a configured retention period. Duration and clock start remain open. |
| Q22 | Initial | Support multilingual WebVTT subtitle tracks. |
| Q23 | Reserve | Publish one audio track initially. Keep the model extensible to multiple tracks. |
| Q24 | Later | AI subtitle generation and translation. |
| Q25 | Initial | Support scheduled publication. |
| Q26 | Initial | Public, unlisted, and private visibility. |
| Q27 | Initial | Configure upload capacity by account and tier. |

## Creators, community, and future architecture

| ID | Stage | Decision |
|---|---|---|
| Q28 | Initial | Provide a dedicated creator studio. |
| Q29 | Initial | Show detailed playback and earnings analytics within the creator's permissions. |
| Q30 | Initial | Multiple managers per channel with delegated roles and permissions. |
| Q31 | Initial | Custom HTML and restricted CSS. Disallow creator JavaScript. |
| Q32 | Later | Custom channel domains. |
| Q33 | Later | Private messaging in phase two. |
| Q34 | Later | Time-synchronized viewer comments in phase two. |
| Q35 | Initial | Basic creator posts with text and images. |
| Q36 | Reserve | Maintain API coverage for future native apps. |
| Q37 | Reserve | Preserve a separate integration boundary for live streaming. |
| Q38 | Evaluate | Revisit multi-tenancy when independent site operations have a business case. Multiple channels alone do not imply multiple tenants. |
| Q39 | Later | No initial white-label offering. |
| Q40 | Initial | Keep module boundaries explicit. Extract shared packages when actual reuse is established. |

See [policy design](../02-architecture/POLICIES.md) and [acceptance scenarios](../specifications/BUSINESS.md). Historical planning estimates exclude some of this scope.
