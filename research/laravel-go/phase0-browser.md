# Phase 0 browser probe · TEST-55 extension

2026-12-12 · Isolated research for [TASK-28 / TEST-55](../../docs/specifications/IMPLEMENTATION.md) and [REQ-04](../../docs/00-project/PRD.md). No production code, application scaffold or commit. Read with the [starter evidence](README.md#test-55--starter-and-vue-delivery).

## Result

The pinned starter probe now has an opt-in `--browser` path. It serves the disposable Vue build on loopback, mounts it in system Chrome and follows Inertia links. The final harness passed two consecutive normal browser runs after the shutdown-boundary review; earlier revisions passed additional runs. The unchanged default (Go only) and `--vue` (HTTP and asset delivery) paths also passed.

| Check | Assertion | Observed |
|---|---|---|
| Mount | `GET /` returns 200 and Chrome creates `[data-probe="welcome"]`; the prop renders `Laravel 0.3.0` | Vue mounted, correct prop |
| Initial payload | `<script data-page>` names component `Welcome` | `Welcome` |
| Navigation | Clicking the Inertia link to `/probe` sends `X-Inertia: true`, updates the URL and replaces the marker | One XHR, `Probe` mounted, `Welcome` removed |
| No reload | A session-storage document counter stays 1 after both link clicks; a real `reload()` then increments it to 2 | 1 document, then 2 after reload |
| Return | The request list is cleared; the second Inertia link sends a fresh `X-Inertia: true` request to `/`, remounts `Welcome`, removes `Probe` and keeps one document | One `/` XHR, `Probe` absent, one document |
| Clean page | No console error, page error or failed loopback request | None |
| Failure detection | `/probe-broken` names a component the resolver rejects; the harness waits up to 5 s for the matching error and requires no marker | Detected |
| Deadline | Node closes real headless Chrome at its deadline before the Python fallback; the exact profile and Chrome processes are gone | 3.65 s, 7 Chrome processes removed |

The negative control is deliberate: it proves the browser harness fails when a mount does not happen, rather than silently passing. A missing marker, wrong prop, missing Inertia request, reload, browser error or failed local request makes the probe exit non-zero. A reload self-check also confirms that the session-storage counter increments on a real full document load, so the one-document assertion is not blind.

## Changes

| File | Change |
|---|---|
| [starter.py](starter.py) | Adds opt-in `--browser`, which implies `--vue`. In the disposable copy only, it adds `/probe` and `/probe-broken`, a `Probe.vue` page, two Inertia links and `playwright-core`. It runs [starter_browser.mjs](starter_browser.mjs) inside the already-started server. The browser runs in its own process group; after the Node deadline, a 180 s fallback sends `SIGTERM`, then `SIGKILL` after a grace window, and removes the dedicated `.browser-tmp` profile root. |
| [starter_browser.mjs](starter_browser.mjs) | New loopback-only Playwright harness. Launches system Chrome/Chromium via `LUMIO_CHROME_PATH` or `LUMIO_CHROME_CHANNEL`; no browser download. A 150 s watchdog performs a bounded `browser.close()` (10 s) before the Python fallback. Clears the request list before the return visit and waits for the matching resolver error with a bounded deadline. `LUMIO_BROWSER_HOLD` is a test-only hook used to keep real Chrome open for the deadline check. |
| Default and `--vue` behaviour | Existing checks and output remain. The only timing change is described below. |

The extra routes and Vue pages exist only in the temporary copy. The React starter, the repository's viewer prototype and production files are untouched.

## Versions

| Component | Version |
|---|---|
| Host | macOS 26.3.1 (25D771280a), arm64 |
| Python | 3.14.6 |
| Go | 1.27.5 |
| Node / npm | 22.23.1 / 10.9.8 |
| Google Chrome | 158.0.8127.109 |
| playwright-core | 1.66.0 |
| Vue | 3.5.47 |
| @inertiajs/vue3 | 3.8.0 |
| Vite / plugin-vue | 8.4.2 / 6.1.1 |
| Starter | `laravel/go` revision `c1de98e0c183109697b4be41db58730b1b06f450` |
| Starter archive SHA-256 | `c73c3c70b243b4bd91997bdd4f6843f945fda2121398f9551c57a55c791e3f74` |

Go was not on this host's `PATH`. Verification used a disposable Go 1.27.5 toolchain extracted under the temporary directory; nothing was installed globally. The review rerun used a provided Go 1.27.5 binary unchanged (SHA-256 `36596af896fb5cf4601a7a061e2df0df2a9367179692a0bf11a230908ffbf972`). The [README command](README.md#test-55--starter-and-vue-delivery) still works where `go` is on `PATH`.

## Reproduce

From the repository root. The optional browser overrides stay inside the same subshell, before `$d` is removed:

```sh
(
  set -eu
  d=$(mktemp -d)
  trap 'rm -rf "$d"' EXIT
  rev=c1de98e0c183109697b4be41db58730b1b06f450
  curl -fsSL "https://codeload.github.com/laravel/go/tar.gz/$rev" -o "$d/starter.tar.gz"
  # Default: Playwright channel "chrome". Uncomment one override if needed.
  # LUMIO_CHROME_PATH='/path/to/chrome'
  # LUMIO_CHROME_CHANNEL=chrome
  GOWORK=off GOTOOLCHAIN=local python3 research/laravel-go/starter.py "$d/starter.tar.gz" --browser
)
```

Requirements: Go and npm package access, a local Chrome or Chromium, and no credential. The run creates `.browser-tmp` inside the disposable app copy for Playwright profiles and removes it after the browser stops.

Observed output of one passing run:

```text
PASS browser: Vue mounted Welcome and Probe, two Inertia links kept one document, unknown component detected
PASS go-c1de98e0c183109697b4be41db58730b1b06f450 invalid key rejection, health, version, Inertia, 404  
PASS vue invalid key rejection, health, version, Inertia, 404 and Vue HTML and bundle and browser mount and navigation
```

## Timing finding

The existing 8-second invalid-key bound and 5-second boot loop are too short on this macOS host. Executing a freshly built binary for the first time was delayed by host provenance scanning; the binary then printed the expected key error and exited 1.

| Fresh binary | First execution | Later executions |
|---|---:|---:|
| `starter-test` | 8.02 s | 0.03–0.04 s over nine runs |
| `fresh-1` | 27.25 s | — |
| `fresh-2` | 37.90 s | — |
| `fresh-3` | 1.75 s | — |

One `--vue` run hit the 8-second timeout on this delay. The probe now allows 60 seconds for the invalid-key run and for server boot. The assertions are unchanged: a non-zero exit is still required, the error must mention the encryption key, the test marker must not be echoed, and a server that exits during boot still fails immediately. This only increases the time before a hung process is reported.

## Deadline, shutdown and forced-stop verification

The browser has two shutdown layers:

1. [starter_browser.mjs](starter_browser.mjs) starts a 150 s watchdog. When it expires, Node logs the deadline, calls `browser.close()` with a 10 s bound and exits 1. This is the responsive-Node path and lets Playwright remove Chrome and its profile.
2. [starter.py](starter.py) waits 180 s. On timeout, or if Node exits while its process group still exists, it sends `SIGTERM` to that group, waits a grace window, sends `SIGKILL`, and removes `.browser-tmp`. This fallback covers Node and descendants that remain in its process group.

A forced timeout used real headless Chrome through `playwright-core` with `LUMIO_BROWSER_HOLD=1` (test-only), `LUMIO_BROWSER_DEADLINE_MS=2500`, `LUMIO_BROWSER_CLOSE_MS=5000` and a 15 s `run_browser` timeout. While it ran, the test recorded the exact `playwright_chromiumdev_profile-fEd5e5` profile and seven Chrome processes.

| Measure | Result |
|---|---|
| Node deadline | Fired; `FAIL browser: deadline exceeded` |
| Elapsed | 3.65 s; the 15 s Python timeout was not reached |
| Process groups | Node PGID 81014; Chrome PGID 81026, so Chromium was detached from Node's group |
| Recorded Chrome processes | All seven absent afterward |
| Profile and `.browser-tmp` | Removed |
| Cleanup scope | Only the recorded PIDs were checked; no process-name scan or unrelated kill |

Two synthetic fallback cases exercised the Python path with fake Node parents and a sleeping child in Node's group, using a 0.5 s timeout and 2 s grace:

| Case | Behaviour | Result |
|---|---|---|
| Graceful stop | Parent and child use default `SIGTERM` handling | `RuntimeError: browser probe timed out` at 0.61 s; both processes absent; `.browser-tmp` removed |
| Forced stop | Parent and child ignore `SIGTERM` | Grace expired, `SIGKILL` completed at 2.70 s; both processes absent; `.browser-tmp` removed |

Those cases cover the group fallback, not detached Chromium.

## Residual shutdown risk

Actual Chromium detaches from Node's process group (observed PGIDs above). If Node freezes before its watchdog runs, or `browser.close()` exceeds its 10 s bound, the Node process-group signal cannot reach detached Chrome. Detached Chrome may survive the probe. The `.browser-tmp` removal is best-effort and could race with a surviving Chrome; cleanup of detached children is not guaranteed. The probe does not scan for or kill Chrome by name or profile, so it does not target unrelated Chrome processes. A frozen Node is the remaining failure mode; the evidence covers a responsive Node deadline and same-group fallback only.

## Limitations

- One host, one browser and one operating system. Headless Chrome 158 does not represent Safari, Firefox, mobile browsers or visual rendering.
- The check proves client mount, prop rendering, Inertia visits in one document and a rejected component. It does not verify SSR, hydration, type checking, styling, accessibility, asset caching or network failure recovery.
- No database, session or business route participates. Stores are memory-backed, the database URL is closed and the extra pages return static props. Policy, authorization and authenticated navigation remain unverified.
- `playwright-core` is pinned, but transitive npm dependencies are not locked. Review and lock them for an eventual application.
- The negative control covers an unresolved component only. It does not induce a navigation timeout or a bad Inertia response.
- Actual Chromium detaches from Node's process group. The Python fallback covers only Node's group; a frozen Node or a timed-out `browser.close()` can leave detached Chrome and profile residue. No process-name scan or unrelated kill is performed. Shutdown uses POSIX process groups and signals; Windows is unverified.
- Timing observations are host-specific. A rerun after the first execution is fast; the wider bound prevents scan delay from causing a false failure, but it does not make the run faster.
- The probe uses only loopback for the server and browser journey. Downloading the pinned archive, Go modules and npm packages still uses the network. No credentials or real data are used.

## Cleanup

- `TemporaryDirectory` deletes both application copies, the built bundles, the starter binary, the installed `node_modules` and the `.browser-tmp` profile root on every run.
- Verification removed a disposable archive, a Go 1.27.5 toolchain, fresh binary copies, logs, the synthetic shutdown test directories, the real-Chrome timeout directory and the Python `__pycache__` directory. No global npm package, browser download, persistent Chrome profile, browser process or server was left behind. The Playwright browser cache and system temporary profile directories remained absent.
- The probe creates no tracked artifact; it writes only inside the temporary directory.
- No commit, push, deployment or production change was made.

## Status

This extends [TEST-55 starter and Vue delivery](README.md#test-55--starter-and-vue-delivery) with browser mount and Inertia navigation evidence. It does not start [TASK-28](../../docs/specifications/IMPLEMENTATION.md#task-28--core-foundation), close the remaining native, authorization or security checks, or authorize production work. Browser support remains a proposed client direction pending review.
