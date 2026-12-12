# Lumio viewer prototype brief

Copy the first assignment into an agent with repository access. Use the second assignment after selecting a direction. Visual choices below are proposals for evaluation.

## Assignment 1 — Art direction and working prototype

Act as Lumio's product designer and frontend engineer. Build a runnable, interactive visual reference for a commercial video platform that hosts both standalone works and episodic series. The first screen must let someone discover or resume a video immediately. Skip marketing pages, admin dashboards and onboarding tours.

### Context and boundaries

Read AGENTS.md, docs/STATUS.md and docs/README.md first. Then read docs/07-frontend/PRODUCT_DIRECTION.md, docs/00-project/PRD.md and docs/00-project/SCOPE.md. Consult docs/03-domain/COMMERCE.md for access rules. Respect confirmed decisions. Label your own visual assumptions in the handoff.

Work only in research/viewer-prototype/. Inspect existing work before editing. Keep every file, comment, fixture and interface string in English. Use Vue 3, TypeScript, Vite and Tailwind CSS in an isolated package with a local lockfile. Keep fixtures behind a small typed adapter so an Inertia integration can replace them later. Use local state and synthetic accounts. Do not edit shared configuration, install global packages, connect external services, implement production code, process real payments, execute creator HTML, commit or push.

### Make a visual decision

Build two visibly different treatments of the same desktop home and portrait feed using one shared component tree and identical content. Provide a simple preview URL for each. Keep the comparison switch out of the viewer interface.

- A: a dark, compact cinema catalog with restrained typography and prominent episode photography.
- B: a light, editorial catalog with generous spacing, stronger type hierarchy and a distinct approach to series discovery. Keep the immersive player readable over video.

Use original Lumio branding. Borrow browsing patterns from YouTube and continuous viewing patterns from PineDrama and Hongguo. Avoid copying brand assets, screen layouts pixel for pixel or third-party footage. Use consistent, locally available, rights-cleared or generated artwork. If imagery is unavailable, create original illustrated posters locally and disclose placeholders. Include a mix of drama, travel, cooking, documentary and independent creators. Use believable titles, durations and episode metadata. Avoid repeated generic cards, empty gray rectangles, oversized hero banners and dashboard styling.

### Build one shared viewer journey

1. Desktop home at 1440 × 900. Show search, categories, Continue Watching and a thumbnail grid with creator identity, duration and progress. Make search and category selection work.
2. Desktop watch. Open a wide player with an adjacent episode list for a series or related works for a standalone video. Include a creator link and distinguish free follow from paid subscription.
3. Phone at 390 × 844. Default to one active full-height video with unobtrusive controls, creator actions, safe-area spacing and a visible catalog switch. Swipe changes works. Next moves through a series. Expose a keyboard and tap alternative. Pause the outgoing item.
4. Episode picker and access sheet. Show watched, current, available and locked states. Use one 20-episode series with a fixed bundle covering episodes 1–10. Episode 11 is locked unless another valid grant applies. Include a timed preview, a locked title without preview, a covered subscription and an eligibility failure with Retry. Present a clear price, duration and explicit confirmation for simulated point spending. Following or saving confers no paid access.

Use a local synthetic clip if possible. Otherwise implement a clearly documented simulated timeline with functional play, pause and seek. Keep the whole frame visible. Preserve the current route, stable video ID, position, viewing identity and remaining preview time across rotation. Stop at the preview boundary. Never charge on swipe, autoplay, preload, renewal or rotation. Never fetch protected media. Hide restricted metadata when eligibility forbids disclosure. Prefer a small complete flow over extra screens with dead controls.

### Verify and hand off

Run the build and any tests. If browser automation is available, inspect rendered screenshots, fix visible problems and capture the final views at 1440 × 900 and 390 × 844. Check narrow screens at 360 px, tablet at 768 px and phone rotation. Check keyboard focus, readable contrast, wrapping, touch targets, reduced motion and overlay collisions. Verify that a locked episode stops advancement, an alternate grant permits it, Retry never shows a purchase prompt, and rotation preserves progress without a second charge.

Return the start command, preview URLs, paired screenshots for both directions, a watch-page screenshot, a locked-episode screenshot, test outcomes, known limitations and one recommendation with reasons. Save the handoff under research/viewer-prototype/. State which checks were actually run. Stop before expanding into creator tools or production integration.

## Assignment 2 — Refine the selected direction

Read AGENTS.md, docs/STATUS.md, docs/README.md, docs/07-frontend/PRODUCT_DIRECTION.md, the first assignment in docs/07-frontend/PROTOTYPE_PROMPT.md and the prototype handoff. Use the owner's selected direction and feedback. Keep the first assignment's boundaries. Work only in research/viewer-prototype/. Preserve the selected composition and visual identity. Consolidate repeated spacing, type, color and motion values into tokens. Correct the highest-impact issues visible in the screenshots. Complete loading, empty, error and disabled states for the existing journey. Verify episode access, preview expiry, rotation, keyboard use and responsive layout. Report changed files, before-and-after screenshots, build and test results, and remaining gaps. Do not add unrelated screens or change shared contracts.
