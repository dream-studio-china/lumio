# Browser check results

Run: 2026-12-12T02:46:55.702Z · Base: http://localhost:4180 · Google Chrome via playwright-core · 60/60 passed

| Dir | Check | Result | Evidence |
|---|---|---|---|
| A | Entry: landscape opens catalog, portrait phone opens feed | Pass | desktop → /browse, phone → /a/feed/vid_tide_07 |
| A | Search and category filters work | Pass | “ledger” → Tide of Small Lies (episode title match); Documentary → 3; Series → 3; empty state shown |
| A | Home shows Continue Watching with progress, and a restricted item without details | Pass | 4 resumable cards, 1 redacted card, restricted title absent from the page |
| A | Watch page plays a covered episode; episode list shows all states | Pass | resumed at 52.0s; states: watched, current, available, preview, locked |
| A | Standalone watch page lists related works, not episodes | Pass | related works shown |
| A | Follow is free and distinct from the paid subscription; following or saving grants nothing | Pass | follow “Following Free” vs “Subscribe · 60 points / 30 days”; Episode 11 still preview-only, 150 points |
| A | Locked next episode stops advancement without charging or fetching media | Pass | end card says Episode 11 is not included; stayed on Episode 10 for 6.5 s; 0 debits; no Episode 11 media requested |
| A | Alternate grant (creator subscription) permits advancement with no charge | Pass | countdown advanced Bruno to Episode 11 full playback; points 40 → 40; ledger empty |
| A | Timed preview stops at the boundary and never loads the full clip | Pass | paused at 45.00 s of the 45 s preview; only /media/preview requested |
| A | Locked title without preview shows poster and description only | Pass | locked gate with description; no media requested |
| A | Points purchase shows price, duration and scope, confirms explicitly, charges once | Pass | review: 12 points, “Yours to keep”; double-click confirm → 1 debit, 150 → 138; full clip only after confirmation |
| A | Guest can watch a preview but must sign in before any spending | Pass | guest sees offers with sign-in only, no review or spend control |
| A | Eligibility failure shows Retry and never a purchase prompt | Pass | two failed checks: Retry only, no offers, no media, no debit |
| A | Retry recovers after a transient failure | Pass | first check failed, Retry → playback |
| A | Restricted direct link withholds title, artwork and description | Pass | gate says “Not available where you are”; no title, description, duration or controls in the page |
| A | Feed: swipe changes works and pauses the outgoing item | Pass | touch swipe vid_tide_07 → vid_rooftop; 1 media element; outgoing paused |
| A | Feed: keyboard and tap alternatives; Next moves through the series | Pass | Next episode → vid_tide_08 in place; ArrowDown → vid_rooftop; Previous work button → back to Episode 8 |
| A | Episode picker shows watched, current, available, preview and locked | Pass | 20 tiles; picking locked Episode 12 shows the locked gate, no charge |
| A | Rotation preserves route, video ID, position, viewing ID and preview time | Pass | 2.6 s → 2.6 s, preview left 42.4 → 42.4 s, viewing ID vw_mxjt9k980 kept both ways |
| A | Rotation after purchase never charges again | Pass | 48-hour pass for 5 points, three rotations: 1 debit total, same viewing ID |
| A | Feed rotation keeps the active work | Pass | vid_market stays active through portrait → landscape → portrait |
| A | Layout narrow 360: no horizontal overflow, no overlay collisions | Pass | gate cards clear of rail, info and top bar; rail, info, seek bar and top bar are disjoint |
| A | Layout phone 390: no horizontal overflow, no overlay collisions | Pass | gate cards clear of rail, info and top bar; rail, info, seek bar and top bar are disjoint |
| A | Layout phone landscape: no horizontal overflow, no overlay collisions | Pass | gate cards clear of rail, info and top bar; rail, info, seek bar and top bar are disjoint |
| A | Layout tablet 768: no horizontal overflow, no overlay collisions | Pass | gate cards clear of rail, info and top bar; rail, info, seek bar and top bar are disjoint |
| A | Touch targets in the feed are at least 44 × 44 px (or padded to it) | Pass | all interactive controls meet the size floor |
| A | Keyboard: visible focus ring and the player responds to keys | Pass | k pauses and resumes; l skips +10 s; focus ring 2px solid on BUTTON |
| A | Dialog traps focus and Escape closes it | Pass | focus stays inside after 12 Tabs; Escape closes |
| A | Reduced motion: transitions and animations collapse | Pass | durations 1e-06s/1e-06s; feed step jumps instantly |
| A | Text contrast of theme tokens meets WCAG AA | Pass | ink/canvas 16.3, muted/canvas 8.0, faint/canvas 5.3, muted/surface 7.3, faint/surface 4.9, accent-ink/accent 10.3, accent/canvas 10.8 |
| B | Entry: landscape opens catalog, portrait phone opens feed | Pass | desktop → /browse, phone → /b/feed/vid_tide_07 |
| B | Search and category filters work | Pass | “ledger” → Tide of Small Lies (episode title match); Documentary → 3; Series → 3; empty state shown |
| B | Home shows Continue Watching with progress, and a restricted item without details | Pass | 4 resumable cards, 1 redacted card, restricted title absent from the page |
| B | Watch page plays a covered episode; episode list shows all states | Pass | resumed at 52.0s; states: watched, current, available, preview, locked |
| B | Standalone watch page lists related works, not episodes | Pass | related works shown |
| B | Follow is free and distinct from the paid subscription; following or saving grants nothing | Pass | follow “Following Free” vs “Subscribe · 60 points / 30 days”; Episode 11 still preview-only, 150 points |
| B | Locked next episode stops advancement without charging or fetching media | Pass | end card says Episode 11 is not included; stayed on Episode 10 for 6.5 s; 0 debits; no Episode 11 media requested |
| B | Alternate grant (creator subscription) permits advancement with no charge | Pass | countdown advanced Bruno to Episode 11 full playback; points 40 → 40; ledger empty |
| B | Timed preview stops at the boundary and never loads the full clip | Pass | paused at 45.00 s of the 45 s preview; only /media/preview requested |
| B | Locked title without preview shows poster and description only | Pass | locked gate with description; no media requested |
| B | Points purchase shows price, duration and scope, confirms explicitly, charges once | Pass | review: 12 points, “Yours to keep”; double-click confirm → 1 debit, 150 → 138; full clip only after confirmation |
| B | Guest can watch a preview but must sign in before any spending | Pass | guest sees offers with sign-in only, no review or spend control |
| B | Eligibility failure shows Retry and never a purchase prompt | Pass | two failed checks: Retry only, no offers, no media, no debit |
| B | Retry recovers after a transient failure | Pass | first check failed, Retry → playback |
| B | Restricted direct link withholds title, artwork and description | Pass | gate says “Not available where you are”; no title, description, duration or controls in the page |
| B | Feed: swipe changes works and pauses the outgoing item | Pass | touch swipe vid_tide_07 → vid_rooftop; 1 media element; outgoing paused |
| B | Feed: keyboard and tap alternatives; Next moves through the series | Pass | Next episode → vid_tide_08 in place; ArrowDown → vid_rooftop; Previous work button → back to Episode 8 |
| B | Episode picker shows watched, current, available, preview and locked | Pass | 20 tiles; picking locked Episode 12 shows the locked gate, no charge |
| B | Rotation preserves route, video ID, position, viewing ID and preview time | Pass | 2.7 s → 2.7 s, preview left 42.3 → 42.3 s, viewing ID vw_mxjtbtes0 kept both ways |
| B | Rotation after purchase never charges again | Pass | 48-hour pass for 5 points, three rotations: 1 debit total, same viewing ID |
| B | Feed rotation keeps the active work | Pass | vid_market stays active through portrait → landscape → portrait |
| B | Layout narrow 360: no horizontal overflow, no overlay collisions | Pass | gate cards clear of rail, info and top bar; rail, info, seek bar and top bar are disjoint |
| B | Layout phone 390: no horizontal overflow, no overlay collisions | Pass | gate cards clear of rail, info and top bar; rail, info, seek bar and top bar are disjoint |
| B | Layout phone landscape: no horizontal overflow, no overlay collisions | Pass | gate cards clear of rail, info and top bar; rail, info, seek bar and top bar are disjoint |
| B | Layout tablet 768: no horizontal overflow, no overlay collisions | Pass | gate cards clear of rail, info and top bar; rail, info, seek bar and top bar are disjoint |
| B | Touch targets in the feed are at least 44 × 44 px (or padded to it) | Pass | all interactive controls meet the size floor |
| B | Keyboard: visible focus ring and the player responds to keys | Pass | k pauses and resumes; l skips +10 s; focus ring 2px solid on BUTTON |
| B | Dialog traps focus and Escape closes it | Pass | focus stays inside after 12 Tabs; Escape closes |
| B | Reduced motion: transitions and animations collapse | Pass | durations 1e-06s/1e-06s; feed step jumps instantly |
| B | Text contrast of theme tokens meets WCAG AA | Pass | ink/canvas 15.6, muted/canvas 7.1, faint/canvas 5.2, muted/surface 7.7, faint/surface 5.6, accent-ink/accent 5.2, accent/canvas 4.6 |
