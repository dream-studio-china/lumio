# Discovery and continuous viewing

Draft · 2026-12-12 · Entry modes and feature direction confirmed. Interaction details proposed. The [PRD](../00-project/PRD.md) governs scope and the [commerce rules](../03-domain/COMMERCE.md) govern access. The owner named Hongguo, PineDrama, and YouTube as references. The owner confirmed free publishing, configurable previews, channels with custom HTML, basic social features, both orientations, and unrestricted editorial duration.

## What to borrow

| Reference reviewed on 2026-12-12 | Relevant pattern | Lumio proposal |
|---|---|---|
| [Hongguo](https://apps.apple.com/cn/app/id6451407032) | Swipe discovery, catalog grid, following a series, episode selection | Let viewers switch between sampling and deliberate browsing without losing their place. |
| [PineDrama](https://apps.apple.com/us/app/pinedrama-short-dramas/id6754134922) | Vertical viewing, genre discovery, sequential autoplay | Separate discovering another work from watching the next episode. |
| [YouTube series playlists](https://support.google.com/youtube/answer/6084043?hl=en) | Creators group related videos for sequential viewing. | Let standalone videos and ordered series share the same player. |

## Separate viewing order from purchase scope

- A video is a playable work with a stable ID. It can stand alone.
- A series orders video IDs and supplies a title, cover, episode labels, and publication status. Track progress by stable video ID and position. Reordering episodes must preserve progress.
- A collection defines a purchasable set under fixed or future-inclusive terms. Series membership alone never grants viewing rights. A collection can span series.
- A channel groups a creator's published works. Following a channel or saving a series must never create a paid subscription.

Example: a 20-episode series sells episodes 1–10 as a fixed bundle. Completing episode 10 may surface episode 11, but the player must check other grants before starting it. Without coverage, show the available purchase choices and wait. Adding episode 21 must not expand the fixed bundle.

## First prototype

| Entry context | Default home | Within a title |
|---|---|---|
| Landscape web | Search, Continue Watching, categories, and a thumbnail grid with creator and duration | Wide player with adjacent related titles or episode list |
| Portrait phone | One active item per screen in a vertical feed, with an accessible catalog switch | Immersive player with creator link, actions, and an episode picker when relevant |
| Other layouts (proposal) | Catalog with a feed switch | Adapt controls to available space |

Use viewport layout rather than video orientation to select the home experience. A direct title, channel, or episode link takes precedence. Rotation must preserve route, playback position, grant, and viewing ID. Do not restart the feed, issue another debit, or reset a timed preview. Fit the full image in both orientations by default. Start with editorial placement, recency, and viewing progress.

In discovery, swiping selects a different work. Inside a series, Next advances in story order. Show an episode picker with watched, current, available, and locked states. A standalone video ends with related titles from the creator instead of a fabricated episode list.

Allow autoplay only after confirming existing access. Never debit points on swipe, preload, autoplay, or token renewal. When eligibility is uncertain, offer retry. Show a separately authorized preview when available. Otherwise show a poster and description only if the audience policy allows disclosure. Stop at the preview boundary. Never queue a paid segment without full access. Pause the previous feed item before starting the next. If browser autoplay is unavailable, show a play control.

## Channels and social interaction

Keep channel identity, follow, subscription, report, and checkout controls in the platform shell. Offer a default channel with avatar, banner, biography, works, and series. A creator may publish a custom HTML presentation within the [isolation boundary](../02-architecture/HLD.md#des-10-creator-pages-and-social-actions). Retain a standard channel when custom presentation is unavailable.

Propose free follows, reversible likes, plain-text comments, share links, and reports. Distinguish following from paid subscription in labels and counts. Shared links resolve to canonical title pages with fresh eligibility checks. Use sign-in for follows, likes, and comments. Support removal and reporting of abusive comments. Add creator text and image posts. Private messaging and synchronized viewer comments are deferred to phase two.

## Prototype checks

1. A returning viewer resumes the same video at the saved position after an episode reorder.
2. A viewer with both a bundle and a valid creator subscription advances through covered episodes without an extra charge.
3. A locked next episode without a preview stops autoplay before charging or requesting protected media. A failed eligibility check does not show a purchase prompt.
4. A creator can publish a standalone landscape video without creating a series or collection.

Evaluate both default layouts using time to first intentional play, next-episode starts among eligible viewers, return-to-series rate, and unused prefetched bytes. Keep preview impressions separate from paid views.
