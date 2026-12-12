# Viewer prototype · Assignment 1 handoff

Research prototype · 2026-12-12 · Not production code. Not reviewed or approved. Scope: [Assignment 1](../../docs/07-frontend/PROTOTYPE_PROMPT.md#assignment-1--art-direction-and-working-prototype) of the prototype brief, against [discovery and continuous viewing](../../docs/07-frontend/PRODUCT_DIRECTION.md), the [PRD](../../docs/00-project/PRD.md) (REQ-03, REQ-07 to REQ-09, REQ-13, REQ-16, REQ-17, REQ-19, REQ-20, REQ-22, REQ-23), [scope decisions](../../docs/00-project/SCOPE.md) Q06 and Q09, and the [commerce rules](../../docs/03-domain/COMMERCE.md) DES-05 and DES-06.

Two visual directions share one component tree and identical synthetic content. Everything runs locally in the browser: no external service, no real payment, no creator HTML, no network fetch beyond the local dev server.

## Start

```sh
cd research/viewer-prototype
npm ci                       # local lockfile, no global packages
npm run media                # optional: full-length clips (about 4 min, 200 MB, replaces the committed clips)
npm run media -- --short     # optional: page-demo clips, 18 s each at 480×270 (committed, 3.3 MB)
npm run dev                  # http://localhost:5180/
```

The 47 page-demo clips are committed under `public/media`, so a fresh clone plays without running ffmpeg.

`npm run media` needs `ffmpeg` with libx264 on PATH and a local Google Chrome. Without the clips the player falls back to a labeled simulated timeline (see [Limitations](#known-limitations)).

The page-demo profile caps every clip at 18 seconds and renders it at 480×270 (270×480 portrait). The player maps clip time onto the title timeline, so episode durations, saved positions, the 45-second preview boundary and the browser checks keep their documented values; the picture simply advances faster. `public/media/.profile` records the current profile, and switching profiles rebuilds the clips.

| Preview | URL |
|---|---|
| Reviewer index with scenario links | http://localhost:5180/ |
| Direction A, dark cinema catalog | http://localhost:5180/a/ |
| Direction B, light editorial catalog | http://localhost:5180/b/ |

The direction is chosen by the URL prefix only. The viewer interface has no switch between them. `/a/` and `/b/` open the catalog on landscape screens and the portrait feed on portrait phones. Append `?reset=1` to any URL to restore all synthetic accounts.

### Temporary GitHub Pages preview

A temporary public preview is published at <https://dream-studio-china.github.io/lumio/> from the committed page-demo clips. The workflow (`.github/workflows/pages.yml`) builds this package with the project base path, copies the app shell to `404.html` for scenario deep links, and uploads only `research/viewer-prototype/dist`. It needs no ffmpeg, Chrome or secrets. Deployment record, checks and limitations: [handoff/pages-preview.md](handoff/pages-preview.md).

To retire it: delete the deployment under repository **Settings → Pages**, then delete `.github/workflows/pages.yml`. Removing the workflow alone leaves the last deployment online. The base-path handling in `vite.config.ts`, `router.ts`, `direction.ts`, `fixtureAdapter.ts` and `PrototypeIndex.vue` is inert at the default `/` base and can stay.

Scenario links (replace `a` with `b` for the other direction):

| Scenario | Path |
|---|---|
| Resume a series episode on the watch page | `/a/watch/vid_tide_07` |
| Episode 11, outside the fixed bundle, 45-second preview | `/a/watch/vid_tide_11` |
| Episode 12, locked without a preview | `/a/watch/vid_tide_12` |
| Standalone title with related works; first access check fails, Retry recovers | `/a/watch/vid_ferry` |
| Eligibility failure on a locked episode (Retry only) | `/a/watch/vid_tide_11?fault=vid_tide_11:always` |
| Restricted title with metadata withheld | `/a/watch/vid_hotel` |
| Portrait feed | `/a/feed` at 390 × 844 |
| Channel with free follow and paid subscription | `/a/channel/casa-marea` |

## Synthetic accounts and access fixtures

Switch accounts from the avatar menu on catalog and watch pages, or from the sign-in step in the unlock sheet.

| Account | Region | Points | Grants | Starting point |
|---|---|---|---|---|
| Ana Lucía Ríos | Peru | 150 | *Tide of Small Lies* Episodes 1–10 fixed bundle; *The Salt Keepers of Uyuni* permanent | Episodes 1–6 watched, Episode 7 at 0:52 |
| Bruno Tavares | Brazil | 40 | Same bundle plus an active Casa Marea subscription (Episodes 11–20 and *The Locksmith's Daughter*, 25 days left) | Episode 10 at 2:31 of 2:47 |
| Guest | Mexico | none | none | Free titles and previews only |

*Tide of Small Lies* has 20 portrait episodes. Episode 1 is free. Episodes 1–10 form the fixed bundle. Episodes 11, 13, 14 and 17 have 30–45 second previews; the others have none. Each of Episodes 11–20 offers a permanent unlock (12 points), a 48-hour pass (5 points), the Episodes 11–20 bundle (90 points) and the creator subscription (60 points for 30 days). The catalog also has a free five-part travel series, a free cooking series that is still releasing, and eleven standalone works across drama, travel, cooking, documentary and independent animation.

## Screenshots

All files are in [handoff/screenshots](handoff/screenshots). They were captured from the production build (`vite preview`) in Google Chrome. Desktop captures are 1440 × 900; phone captures are 390 × 844 at 2× density.

| View | A | B |
|---|---|---|
| Desktop home, 1440 × 900 | [a-home-1440](handoff/screenshots/a-home-1440.png) | [b-home-1440](handoff/screenshots/b-home-1440.png) |
| Portrait feed, 390 × 844 | [a-feed-390](handoff/screenshots/a-feed-390.png) | [b-feed-390](handoff/screenshots/b-feed-390.png) |
| Watch page, series | [a-watch-series-1440](handoff/screenshots/a-watch-series-1440.png) | [b-watch-series-1440](handoff/screenshots/b-watch-series-1440.png) |
| Watch page, standalone | [a-watch-standalone-1440](handoff/screenshots/a-watch-standalone-1440.png) | [b-watch-standalone-1440](handoff/screenshots/b-watch-standalone-1440.png) |
| Locked episode, preview ended | [a-locked-preview-1440](handoff/screenshots/a-locked-preview-1440.png) | [b-locked-preview-1440](handoff/screenshots/b-locked-preview-1440.png) |
| Locked episode, no preview (phone) | [a-locked-no-preview-390](handoff/screenshots/a-locked-no-preview-390.png) | [b-locked-no-preview-390](handoff/screenshots/b-locked-no-preview-390.png) |
| Next episode not covered, autoplay stopped | [a-next-locked-390](handoff/screenshots/a-next-locked-390.png) | [b-next-locked-390](handoff/screenshots/b-next-locked-390.png) |
| Episode picker | [a-episode-picker-390](handoff/screenshots/a-episode-picker-390.png) | [b-episode-picker-390](handoff/screenshots/b-episode-picker-390.png) |
| Unlock options | [a-access-offers-390](handoff/screenshots/a-access-offers-390.png) | [b-access-offers-390](handoff/screenshots/b-access-offers-390.png) |
| Points confirmation | [a-access-confirm-1440](handoff/screenshots/a-access-confirm-1440.png) | [b-access-confirm-1440](handoff/screenshots/b-access-confirm-1440.png) |
| Eligibility failure with Retry | [a-retry-390](handoff/screenshots/a-retry-390.png) | [b-retry-390](handoff/screenshots/b-retry-390.png) |
| Restricted, metadata withheld | [a-restricted-1440](handoff/screenshots/a-restricted-1440.png) | [b-restricted-1440](handoff/screenshots/b-restricted-1440.png) |
| Search with no results | [a-home-search-1440](handoff/screenshots/a-home-search-1440.png) | [b-home-search-1440](handoff/screenshots/b-home-search-1440.png) |
| Narrow phone, 360 × 740 | [a-feed-360](handoff/screenshots/a-feed-360.png) | [b-feed-360](handoff/screenshots/b-feed-360.png) |
| Phone rotated, 844 × 390 | [a-watch-landscape-844](handoff/screenshots/a-watch-landscape-844.png) | [b-watch-landscape-844](handoff/screenshots/b-watch-landscape-844.png) |
| Tablet home, 768 × 1024 | [a-home-768](handoff/screenshots/a-home-768.png) | [b-home-768](handoff/screenshots/b-home-768.png) |
| Tablet watch, 768 × 1024 | [a-watch-768](handoff/screenshots/a-watch-768.png) | [b-watch-768](handoff/screenshots/b-watch-768.png) |
| Channel | [a-channel-1440](handoff/screenshots/a-channel-1440.png) | [b-channel-1440](handoff/screenshots/b-channel-1440.png) |

[handoff/art-sheet.png](handoff/art-sheet.png) shows every generated scene and palette.

## The two directions

Both directions keep the immersive player dark with the full frame visible over a blurred extension of the same image. Only the chrome changes.

**A · Dark cinema catalog.** Near-black canvas, one amber accent, Instrument Sans at 12–15 px with medium weights. The home is dense: five Continue Watching tiles, compact series tiles led by a poster and a strip of the next four episode stills, and a five-column grid. The watch page lists episodes with portrait stills and lock, preview and watched overlays. Over video, text sits on gradient scrims and the rail uses translucent dark buttons.

**B · Light editorial catalog.** Warm paper canvas, ink text, a persimmon accent, Fraunces for display and Instrument Sans for interface text. The home opens with a dateline and greeting instead of a hero banner. Series discovery happens on a "series desk": each series shows its whole episode run as a ribbon, with brackets for what the viewer owns ("Owned bundle 1–10", "Locked 11–20"). The watch page uses a typographic episode index with large numerals. Over video, captions and controls sit on paper-glass cards with ink text.

## Journey coverage

| Brief item | Where | Evidence |
|---|---|---|
| Desktop home with search, categories, Continue Watching, grid with creator, duration and progress | `BrowsePage`, `VideoCard`, `ContinueCard`, `SeriesShelf` | Search matches titles, creators, descriptions and episode titles. Categories include Series and Free. |
| Wide player with episode list or related works; creator link; follow distinct from subscription | `WatchPage`, `WatchStage`, `EpisodeList`, `RelatedList`, `CreatorRow` | Follow is outlined and labeled "Free". Subscribe is filled and shows "60 points / 30 days". A subscriber sees "Subscribed until …". |
| Phone: one active full-height item, creator actions, safe areas, visible catalog switch, swipe, Next, keyboard and tap alternatives, outgoing paused | `FeedPage`, `ImmersiveItem`, `ImmersiveTopBar` | Discover/Browse switch at the top. ArrowUp/ArrowDown or the rail chevrons change works. "Next episode" and `N` move through the series in place. Only the active item mounts a media element. |
| Episode picker and access sheet with watched, current, available and locked states | `EpisodePicker`, `EpisodeList`, `AccessSheet` | A fifth state, *preview*, marks locked episodes that have a preview. |
| Fixed bundle 1–10; Episode 11 locked unless another grant applies | Fixtures, `decideAccess` | Ana is stopped at Episode 11. Bruno's subscription covers it. |
| Timed preview, locked without preview, covered subscription, eligibility failure with Retry | `PlayerGate`, `EndCard` | See the scenario links above. |
| Clear price, duration and explicit confirmation for points | `AccessSheet` review step | The review step shows what the viewer gets, access duration and end time, scope, price, and balance before and after. Points move only when "Spend N points" is pressed. |
| Following or saving confers no access | `decideAccess` takes neither as input | Unit and browser checks. The unlock sheet says so when the viewer follows or has saved the title. |
| Local synthetic clip with play, pause and seek | `PlayerSurface`, `scripts/generate-media.ts` | Real H.264 clips at each title's real duration, or 18 s page-demo clips mapped onto the same timeline. |
| Rotation preserves route, video ID, position, viewing ID and remaining preview time | Sessions in `state/player.ts`, cached decisions in `state/access.ts` | Browser checks rotate portrait ↔ landscape on watch and feed routes. |
| Stop at the preview boundary; never charge on swipe, autoplay, preload, renewal or rotation | `PlayerSurface`, `commerce.ts` | `api.purchase` is called only from the confirm button. |
| Never fetch protected media | `ViewerAdapter.mediaUrl` returns a URL only for free or covered titles, or the separate preview asset | Browser checks record every `/media/` request. |
| Hide restricted metadata | The adapter redacts title, description, duration and offers; lists omit the title; history shows a redacted card | Browser and unit checks search the page and the data for the title's text. |

## Checks actually run

All results below come from runs in this session on macOS with Node 22.23.1, npm 10.9.8, ffmpeg 9.0.2 and Google Chrome 158.0.8127.109.

| Check | Command | Result |
|---|---|---|
| Type check and production build | `npm run build` (`vue-tsc --noEmit && vite build`) | Pass, no errors |
| Unit tests: access rules, commerce, adapter | `npm test` | 23 of 23 passed |
| Browser checks, both directions, against the production build | `npm run build && npx vite preview`, then `BASE=http://localhost:4180 npm run e2e` | 60 of 60 passed. Per-check evidence: [handoff/e2e-results.md](handoff/e2e-results.md) |
| The same browser checks against the dev server | `npm run dev`, then `npm run e2e` | 60 of 60 passed on the final code |
| Page-demo media profile | `npm run media -- --short`, then `BASE=http://localhost:5180 npm run e2e` | 60 of 60 passed with 18 s mapped clips |
| Simulated-timeline fallback | Manual script with one clip moved away | Played, skipped +10 s, paused and held; labeled "Simulated timeline" |
| Visual review | Screenshots inspected after each iteration | Fixed in response: card collisions with the rail at 360 and 390 px and in landscape, a duplicate unlock control, undersized touch targets, a missing serif treatment in B, header and content width mismatch in B, grid column count at 1440 in A, and a missing space in the preview-ended text |

The browser checks cover: entry layout by viewport; search and categories; Continue Watching and redaction; resume position; all five episode states and the bundle boundary; related works for standalone titles; follow and save conferring nothing; a locked next episode stopping autoplay without a debit or media request; the subscription permitting advancement without a debit; the preview boundary at 45.00 s with only the preview asset requested; locked titles without media requests; the purchase review and a double-clicked confirmation producing one debit; guest sign-in before spending; Retry-only failure states, repeated; Retry recovery; restricted direct links; a synthesized touch swipe with the outgoing item paused; keyboard and tap alternatives; the picker; rotation with route, position, viewing ID and preview time preserved; three rotations after a purchase with one debit; feed rotation; no horizontal overflow and no overlay collisions at 360, 390, 844 × 390 and 768 px; touch targets of at least 44 px; visible focus and player keys; focus trapping and Escape in dialogs; reduced motion; token contrast at WCAG AA.

Not checked: Safari and Firefox, real devices and real rotation events (rotation was simulated by resizing the viewport), screen readers, VoiceOver gestures, iOS safe areas on hardware, network throttling, and contrast of text over arbitrary video frames (scrims and cards were inspected visually only).

## Structure

```
src/
  art/            procedural artwork generator and palettes
  domain/         types, access decisions, simulated points spending, formatting (unit tested)
  data/
    adapter.ts          ViewerAdapter interface: the only data boundary for components
    fixtureAdapter.ts   in-memory implementation with latency, fault injection and session persistence
    fixtures.ts         synthetic catalog, offers, accounts
  state/          viewport, access cache, playback sessions and the single active player, UI state
  components/     shared component tree used by both directions
  pages/          browse, watch, feed, channel, reviewer index
scripts/          generate-media, e2e, screenshots, art-sheet
handoff/          screenshots, browser check results, art sheet
```

Reads on `ViewerAdapter` are synchronous, matching Inertia page props. Actions (`checkEligibility`, `purchase`, follow, save) are asynchronous. An Inertia adapter can implement the same interface with page props and visits without changing components. The adapter returns a media URL only for an access decision that allows it, so components cannot request protected media for a locked title.

## Visual and product assumptions

These are my proposals, not owner decisions.

- **Brand.** The "lumio" wordmark and the eclipsed-disc mark are original placeholders. Amber (A) and persimmon (B) are proposed accents.
- **Type.** Instrument Sans and Fraunces, bundled locally through Fontsource (SIL Open Font License).
- **Artwork.** All posters, stills and clip frames are original procedural illustrations generated by `src/art`. They are placeholders. No photography, stock imagery, third-party footage or brand assets are used.
- **Clips.** Silent, low-motion pans across generated shots, marked "Synthetic clip" or "Preview · synthetic clip" in the frame.
- **Prices and terms.** Point prices, the 48-hour and 3-day passes, the 30-day subscription and its scope are illustrative. Prices are shown in points only. Currency display and point conversion are open in COMMERCE.md.
- **Episode 1 free.** A free first episode is assumed. It is treated as a complete free title that unlocks nothing else.
- **Creator subscription scope.** The subscription covers an explicit list (Episodes 11–20 and one standalone film). Creator subscription scope across channels is still open under ADR-005.
- **Preview semantics.** A timed preview is a separate asset covering the first N seconds. After purchase, full playback continues from the preview position.
- **Up next.** Covered next episodes start after a 5-second countdown that can be cancelled. Uncovered ones stop and wait. Following the end card's preview button starts the separate preview asset; nothing starts automatically.
- **Retry.** When access is unknown, the gate and the unlock sheet show Retry only. A successful retry that resolves to "locked" shows the locked gate; offers appear only after the viewer opens Unlock options.
- **Discover.** The feed tab is labeled "Discover" rather than a label borrowed from another product.
- **Region rule.** The restricted title models a rating-dependent country rule (REQ-24, Q04). Ana's history contains it to show the redacted Continue Watching card.
- **Playback details panel.** The "i" control opens a reviewer readout showing video ID, viewing ID, viewing kind, access source and position. It is in the viewer for evaluation and would be hidden or moved in production.

## Known limitations

- Media is unprotected local MP4 served by Vite. There is no HLS, no keys, no tokens, no renewal and no concurrency limit. "Never fetch protected media" is demonstrated only at the client boundary (no URL is produced for a locked title). The server-side controls from TEST-03 are not exercised.
- Eligibility, purchases and the ledger are simulated in the browser and persisted to `sessionStorage`. There is no server re-check, no reconciliation and no refund path.
- Clips have no audio track, so there is no volume control. There are no captions.
- Rotation was verified by resizing the viewport in Chrome, not on hardware. iOS Safari autoplay, safe areas and the `orientationchange` event are unverified.
- Swipe uses native scroll snapping and was verified with a synthesized Chrome touch gesture only.
- Without `npm run media`, the player falls back to a simulated timeline over the poster. It supports play, pause, seek and preview boundaries but shows a still image.
- Loading skeletons, empty library pages, sign-in, top-ups, comments, reports and creator posts are not implemented. They are out of scope for Assignment 1 or reserved for Assignment 2. No control in the prototype is dead: unavailable actions are explained in text.
- The committed clips are the page-demo profile: 47 clips, 3.3 MB, largest 192 KB. Running `npm run media` without `--short` replaces them with full-length clips of about 200 MB, which should not be committed; run `npm run media -- --short` to regenerate the page-demo profile. Screenshots total about 14 MB and are not ignored.
- The page-demo profile is a presentation aid, not playback evidence: one second of clip represents several seconds of title time, so timing measurements taken from it do not describe real delivery.
- The playback details panel and the `window.__lumio` read-only hook exist for review and testing only.

## Recommendation

**Take direction B into Assignment 2**, keeping the dark immersive player that both directions share. Reasons:

1. **It makes access scope visible.** Lumio's hardest viewer problem is explaining fixed bundles, previews and subscriptions before someone commits points. B's episode ribbon shows "Owned bundle 1–10 · Locked 11–20" on the home page. A needs the watch page to explain the same thing.
2. **It has a distinct identity.** A resembles existing dark streaming catalogs. B's editorial voice suits independent creators and serialized storytelling, and still borrows YouTube's browsing structure.
3. **It stays readable over video.** The paper-glass caption card passed the same collision, contrast and touch-target checks as A's scrims at 360 px, 390 px and in landscape.

The cost of B is density. At 1440 px it shows three grid columns to A's five, and the series desk will not scale to dozens of series without a different layout. For Assignment 2, I suggest adding A's episode stills to B's watch-page index and defining a compact grid mode for search results.

Next step: the owner chooses a direction and gives feedback for Assignment 2. These choices still need owner decisions: the preview-to-full continuation, the up-next countdown, and the Retry presentation.
