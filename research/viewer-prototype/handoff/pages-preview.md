# Temporary GitHub Pages preview

2026-12-12 · Research only · not production · not reviewed or approved · expected to be unpublished

Assignment 1 is published as a temporary clickable URL so reviewers do not need a local setup. Only the viewer prototype build is published; no other research output, server, account data or secret is involved.

## Site

| Item | Value |
|---|---|
| URL | <https://dream-studio-china.github.io/lumio/> |
| Directions | `/a/` dark cinema catalog, `/b/` light editorial catalog |
| Pages setting | `build_type=workflow`, HTTPS enforced, project base path `/lumio/` |
| Source commit | `5e7e60e` (base-path aware Pages preview) |
| Workflow | [`.github/workflows/pages.yml`](../../../.github/workflows/pages.yml) |
| First deployment | Run [48926031478](https://github.com/dream-studio-china/lumio/actions/runs/48926031478), 2026-12-12T03:36:10Z; build 19 s, deploy 9 s, success |
| Published artifact | `research/viewer-prototype/dist` only, 4.6 MB on disk |
| Media | the 47 committed page-demo clips (2.7 MiB tracked); no full-length render |
| CI software | `ubuntu-latest`, Node 22, `checkout@v4`, `configure-pages@v5`, `setup-node@v4`, `upload-pages-artifact@v3`, `deploy-pages@v5` |
| Secrets and external services | none; no ffmpeg or Chrome step |

The workflow rebuilds on pushes that touch `research/viewer-prototype/**` or the workflow itself, and can be run manually. Pages is public: the repository is public and the site is served without authentication.

## Base path handling

A project site is served below `/<repo>/`, so root-absolute paths had to become base-aware. The changes are inert at the default `/` base used by local runs and the browser checks.

| File | Change |
|---|---|
| `vite.config.ts` | Reads `BASE_PATH` and sets Vite `base` |
| `src/router.ts` | History base is `BASE_URL + direction` |
| `src/state/direction.ts` | Strips the base prefix before reading `/a/` or `/b/` |
| `src/data/fixtureAdapter.ts` | Media URLs use `BASE_URL + media/...` |
| `src/pages/PrototypeIndex.vue` | Reviewer and scenario links use the same base |
| `.github/workflows/pages.yml` | Copies `index.html` to `404.html` so scenario deep links still boot the app |

## Checks actually run

Local checks ran on the final code before this deployment; the deployed site received a focused smoke test, not the full suite.

| Check | Environment | Result |
|---|---|---|
| Unit tests | Local Node 22.23.1, npm 10.9.8 | 23 of 23 passed |
| Browser checks | Local dev server, Chrome 158.0.8127.109 via `playwright-core` | 60 of 60 passed; evidence in [e2e-results.md](e2e-results.md) |
| Base-path build | `BASE_PATH=/lumio npm run build`, local `vite preview` | Reviewer index, `/lumio/a/`, deep links and `/lumio/media/...` resolve; 0 console errors |
| Deployed index | `curl` | 200 |
| Deployed asset | `curl` | 200 |
| Deployed media range | `curl -H 'Range: bytes=0-99'` | 206, 100 bytes |
| Deployed direction A | Chrome, 1440 × 900 | Catalog opened with 48 title links, no page errors |
| Deployed deep link | Chrome, `/lumio/a/watch/vid_tide_07` | Document returns HTTP 404 and the app shell boots; resume starts at `0:52 / 2:14`; only `/lumio/media/full/vid_tide_07.mp4` is requested |
| Deployed preview | Chrome, `/lumio/a/watch/vid_tide_11` | Stops at 45.00 s with `previewEnded`; only the preview asset is requested |
| Deployed phone feed | Chrome, 390 × 844, direction B | One video element mounted, no page errors |

Not checked on the deployed URL: the full browser suite, Safari and Firefox, real phones, iOS safe areas, screen readers, and network throttling. The local 60-check run covers those gaps only as recorded in the handoff.

## Known limitations

- Scenario deep links return HTTP 404 with the app shell, because Pages has no SPA fallback; navigation and playback still work. The index and catalog pages return 200.
- The page-demo clips map clip time onto title time, so the deployed preview is not playback-evidence for delivery timing.
- Every push to the prototype redeploys the site. Actions emits a Node 20 deprecation warning for the current action versions; it does not fail the run.
- The deployment is unauthenticated and public. Do not add real identities, payments, credentials or protected media to the prototype while it is published.
- The artifact is far below the Pages limits checked on 2026-12-12: 1 GB published site, 10-minute deployment timeout, 100 GB per month soft bandwidth.

## Removal

```sh
# Unpublish the site. The URL stops serving after this call.
gh api -X DELETE repos/dream-studio-china/lumio/pages

# Stop automatic deployments.
git rm .github/workflows/pages.yml
```

Then remove this file and the preview paragraph in [README.md](../README.md#temporary-github-pages-preview). The base-path changes can stay: at the default `/` base they change nothing.
