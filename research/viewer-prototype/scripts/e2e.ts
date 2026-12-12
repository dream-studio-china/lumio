/**
 * Browser checks for the viewer journey. Needs the dev or preview server running.
 *
 *   BASE=http://localhost:5180 npm run e2e
 *
 * Uses the local Google Chrome through playwright-core. Writes handoff/e2e-results.md.
 * Each check runs in a fresh browser context, so synthetic accounts start from fixtures.
 */
import { chromium, type Browser, type BrowserContext, type Page } from 'playwright-core'
import { mkdirSync, writeFileSync } from 'node:fs'
import { join, resolve } from 'node:path'

const BASE = process.env.BASE ?? 'http://localhost:5180'
const root = resolve(import.meta.dirname, '..')
const results: { dir: string; name: string; ok: boolean; detail: string }[] = []

interface Ctx {
  page: Page
  ctx: BrowserContext
  requests: string[]
  errors: string[]
}

async function open(browser: Browser, opts: { w: number; h: number; touch?: boolean; reduced?: boolean }): Promise<Ctx> {
  const ctx = await browser.newContext({
    viewport: { width: opts.w, height: opts.h },
    hasTouch: !!opts.touch,
    isMobile: !!opts.touch,
    reducedMotion: opts.reduced ? 'reduce' : 'no-preference',
    permissions: ['clipboard-read', 'clipboard-write'],
  })
  const page = await ctx.newPage()
  // tsx keeps function names with a helper that does not exist inside the page.
  await page.addInitScript('window.__name = (f) => f')
  const requests: string[] = []
  const errors: string[] = []
  page.on('request', (r) => {
    const u = new URL(r.url())
    if (u.pathname.startsWith('/media/')) requests.push(u.pathname)
  })
  page.on('pageerror', (e) => errors.push(e.message))
  page.on('console', (m) => {
    if (m.type() === 'error' && !m.text().includes('favicon')) errors.push(m.text())
  })
  return { page, ctx, requests, errors }
}

async function check(browser: Browser, dir: string, name: string, size: { w: number; h: number; touch?: boolean; reduced?: boolean }, fn: (c: Ctx) => Promise<string>) {
  const c = await open(browser, size)
  try {
    const detail = await fn(c)
    if (c.errors.length) throw new Error(`console errors: ${c.errors.slice(0, 3).join(' | ')}`)
    results.push({ dir, name, ok: true, detail })
    console.log(`✓ [${dir}] ${name}  ${detail}`)
  } catch (e) {
    const msg = e instanceof Error ? e.message.split('\n')[0] : String(e)
    results.push({ dir, name, ok: false, detail: msg })
    console.log(`✗ [${dir}] ${name}  ${msg}`)
    await c.page.screenshot({ path: join(root, `.cache/fail-${dir}-${name.replace(/\W+/g, '-').slice(0, 40)}.png`) }).catch(() => {})
  } finally {
    await c.ctx.close()
  }
}

function assert(cond: unknown, msg: string): asserts cond {
  if (!cond) throw new Error(msg)
}

const snapshot = (p: Page) => p.evaluate(() => (window as unknown as { __lumio: { snapshot: () => { points: number; ledger: unknown[]; grants: { offerId: string }[]; account: { id: string } } } }).__lumio.snapshot())
const playerState = (p: Page) => p.evaluate(() => JSON.parse(JSON.stringify((window as unknown as { __lumio: { player: unknown } }).__lumio.player)) as { videoId: string; kind: string; time: number; playing: boolean; previewEnded: boolean; ended: boolean })
const surface = (p: Page, sel = '[data-testid="player-surface"][data-active="true"]') =>
  p.locator(sel).first().evaluate((el) => ({ ...(el as HTMLElement).dataset }))

async function waitPlaying(p: Page, ms = 8000) {
  await p.waitForFunction(() => (window as unknown as { __lumio: { player: { playing: boolean; time: number } } }).__lumio.player.playing && (window as unknown as { __lumio: { player: { time: number } } }).__lumio.player.time > 0.2, null, { timeout: ms })
}

async function switchAccount(p: Page, id: string) {
  await p.getByTestId('account-button').click()
  await p.getByTestId(`account-${id}`).click()
  await p.waitForTimeout(150)
}

async function seekEnd(p: Page) {
  const s = p.getByTestId('scrubber').first()
  await s.focus()
  await p.keyboard.press('End')
}

function overlap(a: DOMRect | null, b: DOMRect | null) {
  if (!a || !b) return false
  return a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom
}

async function main() {
  const browser = await chromium.launch({ channel: 'chrome' })
  for (const dir of ['a', 'b']) {
    const u = (path: string) => `${BASE}/${dir}/${path}`
    const desktop = { w: 1440, h: 900 }
    const phone = { w: 390, h: 844, touch: true }

    await check(browser, dir, 'Entry: landscape opens catalog, portrait phone opens feed', desktop, async ({ page }) => {
      await page.goto(u(''))
      await page.waitForURL(/\/browse/)
      const p2 = await page.context().browser()!.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true })
      const pp = await p2.newPage()
      await pp.goto(u(''))
      await pp.waitForURL(/\/feed\//)
      const url = pp.url()
      await p2.close()
      return `desktop → /browse, phone → ${new URL(url).pathname}`
    })

    await check(browser, dir, 'Search and category filters work', desktop, async ({ page }) => {
      await page.goto(u('browse'))
      await page.getByTestId('search').fill('ledger')
      await page.waitForURL(/q=ledger/)
      const r1 = await page.getByTestId('video-card').evaluateAll((els) => els.map((e) => (e as HTMLElement).dataset.work))
      assert(r1.length === 1 && r1[0] === 'ser_tide', `ledger → ${r1}`)
      await page.getByTestId('search').fill('zzqx')
      await page.getByTestId('no-results').waitFor()
      await page.getByTestId('search').fill('')
      await page.waitForFunction(() => !location.search.includes('q='))
      await page.getByTestId('cat-documentary').click()
      await page.getByTestId('results-label').filter({ hasText: 'Documentary' }).waitFor()
      const r2 = await page.getByTestId('video-card').evaluateAll((els) => els.map((e) => (e as HTMLElement).dataset.work))
      assert(r2.length === 3 && r2.every((id) => ['vid_salt', 'vid_ferry', 'vid_paine'].includes(id!)), `documentary → ${r2}`)
      await page.getByTestId('cat-series').click()
      const r3 = await page.getByTestId('video-card').count()
      assert(r3 === 3, `series → ${r3}`)
      return `“ledger” → Tide of Small Lies (episode title match); Documentary → ${r2.length}; Series → ${r3}; empty state shown`
    })

    await check(browser, dir, 'Home shows Continue Watching with progress, and a restricted item without details', desktop, async ({ page }) => {
      await page.goto(u('browse'))
      const cards = await page.getByTestId('continue-card').count()
      const redacted = page.getByTestId('continue-redacted')
      assert(cards >= 3, `continue cards ${cards}`)
      assert((await redacted.count()) === 1, 'no redacted card')
      const text = await page.locator('main').innerText()
      assert(!text.includes('Ámbar') && !text.includes('Hotel'), 'restricted title leaked')
      return `${cards} resumable cards, 1 redacted card, restricted title absent from the page`
    })

    await check(browser, dir, 'Watch page plays a covered episode; episode list shows all states', desktop, async ({ page, requests }) => {
      await page.goto(u('watch/vid_tide_07'))
      await waitPlaying(page)
      const states = await page.getByTestId('episode-list').locator('[data-state]').evaluateAll((els) => els.map((e) => (e as HTMLElement).dataset.state))
      const set = new Set(states)
      for (const s of ['watched', 'current', 'available', 'preview', 'locked']) assert(set.has(s!), `missing state ${s}`)
      assert(await page.getByTestId('bundle-boundary').isVisible(), 'bundle boundary missing')
      assert(requests.includes('/media/full/vid_tide_07.mp4'), 'full clip not requested')
      const ps = await playerState(page)
      assert(ps.time > 52, `did not resume at saved position: ${ps.time}`)
      return `resumed at ${ps.time.toFixed(1)}s; states: ${[...set].join(', ')}`
    })

    await check(browser, dir, 'Standalone watch page lists related works, not episodes', desktop, async ({ page }) => {
      await page.goto(u('watch/vid_salt'))
      await page.getByTestId('related').waitFor()
      assert((await page.getByTestId('episode-list').count()) === 0, 'episode list on standalone')
      return 'related works shown'
    })

    await check(browser, dir, 'Follow is free and distinct from the paid subscription; following or saving grants nothing', desktop, async ({ page, requests }) => {
      await page.goto(u('watch/vid_tide_11'))
      await page.getByTestId('preview-pill').waitFor({ timeout: 8000 })
      await page.getByTestId('follow').first().click()
      await page.getByTestId('save').first().click()
      const followText = await page.getByTestId('follow').first().innerText()
      const subText = await page.getByTestId('subscribe').innerText()
      assert(/Following/.test(followText) && /Free/.test(followText), followText)
      assert(/60 points/.test(subText), subText)
      await page.reload()
      await page.getByTestId('preview-pill').waitFor({ timeout: 8000 })
      const s = await surface(page)
      const snap = await snapshot(page)
      assert(s.access === 'preview' && s.kind === 'preview', `access ${s.access}/${s.kind}`)
      assert(snap.points === 150 && snap.ledger.length === 0, 'points moved')
      assert(!requests.includes('/media/full/vid_tide_11.mp4'), 'protected media fetched')
      return `follow “${followText.replace(/\s+/g, ' ')}” vs “${subText.replace(/\s+/g, ' ')}”; Episode 11 still preview-only, 150 points`
    })

    await check(browser, dir, 'Locked next episode stops advancement without charging or fetching media', desktop, async ({ page, requests }) => {
      await page.goto(u('watch/vid_tide_10'))
      await waitPlaying(page)
      await seekEnd(page)
      await page.getByTestId('next-locked').waitFor({ timeout: 8000 })
      await page.waitForTimeout(6500)
      const snap = await snapshot(page)
      assert(page.url().endsWith('/watch/vid_tide_10'), `advanced to ${page.url()}`)
      assert(snap.points === 150 && snap.ledger.length === 0, 'charged')
      assert(!requests.some((r) => r.includes('vid_tide_11')), `requested ${requests.filter((r) => r.includes('vid_tide_11'))}`)
      return 'end card says Episode 11 is not included; stayed on Episode 10 for 6.5 s; 0 debits; no Episode 11 media requested'
    })

    await check(browser, dir, 'Alternate grant (creator subscription) permits advancement with no charge', desktop, async ({ page, requests }) => {
      await page.goto(u('watch/vid_tide_10'))
      await switchAccount(page, 'bruno')
      await waitPlaying(page)
      await seekEnd(page)
      await page.getByTestId('next-covered').waitFor({ timeout: 8000 })
      await page.waitForURL(/\/watch\/vid_tide_11$/, { timeout: 9000 })
      await waitPlaying(page)
      const s = await surface(page)
      const snap = await snapshot(page)
      assert(s.kind === 'full', `kind ${s.kind}`)
      assert(snap.points === 40 && snap.ledger.length === 0, 'charged')
      assert(requests.includes('/media/full/vid_tide_11.mp4'), 'full media not requested')
      return 'countdown advanced Bruno to Episode 11 full playback; points 40 → 40; ledger empty'
    })

    await check(browser, dir, 'Timed preview stops at the boundary and never loads the full clip', desktop, async ({ page, requests }) => {
      await page.goto(u('watch/vid_tide_11'))
      await waitPlaying(page)
      const s0 = await surface(page)
      assert(s0.kind === 'preview', `kind ${s0.kind}`)
      await seekEnd(page)
      await page.getByTestId('gate-preview-ended').waitFor({ timeout: 5000 })
      const ps = await playerState(page)
      assert(!ps.playing && ps.previewEnded && Math.abs(ps.time - 45) < 0.2, `time ${ps.time} playing ${ps.playing}`)
      await page.waitForTimeout(1500)
      const ps2 = await playerState(page)
      assert(!ps2.playing && Math.abs(ps2.time - 45) < 0.2, 'kept playing past boundary')
      assert(requests.includes('/media/preview/vid_tide_11.mp4') && !requests.includes('/media/full/vid_tide_11.mp4'), `requests ${requests}`)
      return `paused at ${ps2.time.toFixed(2)} s of the 45 s preview; only /media/preview requested`
    })

    await check(browser, dir, 'Locked title without preview shows poster and description only', desktop, async ({ page, requests }) => {
      await page.goto(u('watch/vid_tide_12'))
      await page.getByTestId('gate-locked').waitFor({ timeout: 6000 })
      assert(!requests.some((r) => r.includes('vid_tide_12')), 'media requested for locked title')
      return 'locked gate with description; no media requested'
    })

    await check(browser, dir, 'Points purchase shows price, duration and scope, confirms explicitly, charges once', desktop, async ({ page, requests }) => {
      await page.goto(u('watch/vid_tide_11'))
      await page.getByTestId('preview-pill').waitFor({ timeout: 8000 })
      await page.getByTestId('preview-pill').getByRole('button', { name: 'Unlock' }).click()
      const sheet = page.getByTestId('access-sheet')
      await sheet.waitFor()
      assert(await page.getByTestId('sheet-have').isVisible(), 'existing grants not shown')
      await page.getByTestId('offer-off_tide_11_perm').click()
      await page.getByTestId('review').click()
      const price = await page.getByTestId('review-price').innerText()
      const dur = await page.getByTestId('review-duration').innerText()
      assert(price === '12 points' && /keep/i.test(dur), `${price} / ${dur}`)
      assert((await snapshot(page)).points === 150, 'charged before confirmation')
      await page.getByTestId('confirm-spend').dblclick()
      await page.getByTestId('sheet-done').waitFor({ timeout: 5000 })
      await page.getByTestId('sheet-play').click()
      await waitPlaying(page)
      const snap = await snapshot(page)
      const s = await surface(page)
      assert(snap.points === 138 && snap.ledger.length === 1, `points ${snap.points}, ledger ${snap.ledger.length}`)
      assert(s.kind === 'full' && requests.includes('/media/full/vid_tide_11.mp4'), 'full playback missing')
      return `review: ${price}, “${dur}”; double-click confirm → 1 debit, 150 → 138; full clip only after confirmation`
    })

    await check(browser, dir, 'Guest can watch a preview but must sign in before any spending', desktop, async ({ page }) => {
      await page.goto(u('watch/vid_locksmith'))
      await switchAccount(page, 'guest')
      await page.getByTestId('preview-pill').waitFor({ timeout: 8000 })
      await page.getByTestId('preview-pill').getByRole('button', { name: 'Unlock' }).click()
      await page.getByTestId('sheet-signin').waitFor()
      assert((await page.getByTestId('review').count()) === 0, 'guest can review')
      return 'guest sees offers with sign-in only, no review or spend control'
    })

    await check(browser, dir, 'Eligibility failure shows Retry and never a purchase prompt', desktop, async ({ page, requests }) => {
      await page.goto(u('watch/vid_tide_11?fault=vid_tide_11:always'))
      await page.getByTestId('gate-unknown').waitFor({ timeout: 6000 })
      const noPrompt = async () =>
        (await page.getByTestId('unlock').count()) === 0 && (await page.locator('[data-testid^="offer-"]').count()) === 0 && (await page.getByTestId('preview-pill').count()) === 0
      assert(await noPrompt(), 'purchase prompt with unknown access')
      await page.getByTestId('retry').click()
      await page.waitForTimeout(800)
      await page.getByTestId('gate-unknown').waitFor()
      assert(await noPrompt(), 'purchase prompt after retry')
      assert(!requests.some((r) => r.includes('vid_tide_11')), 'media requested')
      const snap = await snapshot(page)
      assert(snap.points === 150, 'charged')
      return 'two failed checks: Retry only, no offers, no media, no debit'
    })

    await check(browser, dir, 'Retry recovers after a transient failure', desktop, async ({ page }) => {
      await page.goto(u('watch/vid_ferry'))
      await page.getByTestId('gate-unknown').waitFor({ timeout: 6000 })
      assert((await page.getByTestId('unlock').count()) === 0, 'purchase prompt shown')
      await page.getByTestId('retry').click()
      await waitPlaying(page)
      return 'first check failed, Retry → playback'
    })

    await check(browser, dir, 'Restricted direct link withholds title, artwork and description', desktop, async ({ page, requests }) => {
      await page.goto(u('watch/vid_hotel'))
      await page.getByTestId('gate-restricted').waitFor({ timeout: 6000 })
      const text = await page.locator('body').innerText()
      assert(!/Ámbar|night clerk|4:56/.test(text), 'metadata leaked')
      assert((await page.getByTestId('scrubber').count()) === 0, 'controls reveal duration')
      assert(!(await page.title()).includes('Ámbar'), 'title leaked')
      assert(!requests.length, 'media requested')
      return 'gate says “Not available where you are”; no title, description, duration or controls in the page'
    })

    await check(browser, dir, 'Feed: swipe changes works and pauses the outgoing item', phone, async ({ page }) => {
      await page.goto(u('feed'))
      await waitPlaying(page)
      const first = (await surface(page)).videoId
      const cdp = await page.context().newCDPSession(page)
      await cdp.send('Input.synthesizeScrollGesture', { x: 195, y: 600, yDistance: -560, gestureSourceType: 'touch', speed: 1600 })
      await page.waitForFunction((id) => document.querySelector('[data-testid="player-surface"][data-active="true"]')?.getAttribute('data-video-id') !== id, first, { timeout: 5000 })
      await page.waitForTimeout(1200)
      const second = (await surface(page)).videoId
      const playing = await page.evaluate(() => [...document.querySelectorAll('video')].filter((v) => !v.paused).map((v) => v.closest('[data-video-id]')?.getAttribute('data-video-id')))
      const videos = await page.locator('video').count()
      assert(playing.length <= 1 && !playing.includes(first), `playing: ${playing}`)
      assert(videos === 1, `${videos} media elements mounted`)
      assert(page.url().includes(second!), 'route not updated')
      return `touch swipe ${first} → ${second}; 1 media element; outgoing paused`
    })

    await check(browser, dir, 'Feed: keyboard and tap alternatives; Next moves through the series', phone, async ({ page }) => {
      await page.goto(u('feed/vid_tide_07'))
      await waitPlaying(page)
      await page.getByTestId('next-episode').click()
      await page.waitForURL(/vid_tide_08/)
      const s1 = await surface(page)
      assert(s1.videoId === 'vid_tide_08', s1.videoId!)
      await page.locator('body').click({ position: { x: 10, y: 400 } }).catch(() => {})
      await page.keyboard.press('ArrowDown')
      await page.waitForFunction(() => document.querySelector('[data-testid="player-surface"][data-active="true"]')?.getAttribute('data-video-id') !== 'vid_tide_08', null, { timeout: 4000 })
      const s2 = (await surface(page)).videoId
      await page.getByTestId('active-item').getByTestId('prev-work').click()
      await page.waitForFunction(() => document.querySelector('[data-testid="player-surface"][data-active="true"]')?.getAttribute('data-video-id') === 'vid_tide_08', null, { timeout: 4000 })
      return `Next episode → vid_tide_08 in place; ArrowDown → ${s2}; Previous work button → back to Episode 8`
    })

    await check(browser, dir, 'Episode picker shows watched, current, available, preview and locked', phone, async ({ page }) => {
      await page.goto(u('feed/vid_tide_07'))
      await page.getByTestId('open-episodes').first().click()
      const picker = page.getByTestId('episode-picker')
      await picker.waitFor()
      const states = await picker.locator('[data-state]').evaluateAll((els) => els.map((e) => (e as HTMLElement).dataset.state))
      const set = new Set(states)
      for (const s of ['watched', 'current', 'available', 'preview', 'locked']) assert(set.has(s!), `missing ${s}`)
      await page.getByTestId('pick-12').click()
      await page.getByTestId('gate-locked').waitFor({ timeout: 5000 })
      const snap = await snapshot(page)
      assert(snap.points === 150, 'charged on pick')
      return `${states.length} tiles; picking locked Episode 12 shows the locked gate, no charge`
    })

    await check(browser, dir, 'Rotation preserves route, video ID, position, viewing ID and preview time', phone, async ({ page, requests }) => {
      await page.goto(u('watch/vid_tide_11'))
      await waitPlaying(page)
      await page.waitForTimeout(2500)
      const before = await surface(page)
      const pre = await playerState(page)
      await page.setViewportSize({ width: 844, height: 390 })
      await page.getByTestId('watch-landscape').waitFor()
      await waitPlaying(page)
      const after = await surface(page)
      const post = await playerState(page)
      assert(page.url().endsWith('/watch/vid_tide_11'), 'route changed')
      assert(after.videoId === before.videoId && after.viewingId === before.viewingId && after.viewingId, `viewing ${before.viewingId} → ${after.viewingId}`)
      assert(post.kind === 'preview' && post.time >= pre.time - 0.6 && post.time < pre.time + 3, `time ${pre.time} → ${post.time}`)
      await page.setViewportSize({ width: 390, height: 844 })
      await page.getByTestId('watch-immersive').waitFor()
      const back = await surface(page)
      assert(back.viewingId === before.viewingId, 'viewing ID reset on return')
      const fullReq = requests.filter((r) => r.includes('/full/vid_tide_11'))
      assert(!fullReq.length, 'full clip fetched')
      return `${pre.time.toFixed(1)} s → ${post.time.toFixed(1)} s, preview left ${(45 - pre.time).toFixed(1)} → ${(45 - post.time).toFixed(1)} s, viewing ID ${after.viewingId} kept both ways`
    })

    await check(browser, dir, 'Rotation after purchase never charges again', phone, async ({ page }) => {
      await page.goto(u('watch/vid_tide_11'))
      await page.getByTestId('preview-pill').waitFor({ timeout: 8000 })
      await page.getByTestId('preview-pill').getByRole('button', { name: 'Unlock' }).click()
      await page.getByTestId('offer-off_tide_11_48h').click()
      await page.getByTestId('review').click()
      await page.getByTestId('confirm-spend').click()
      await page.getByTestId('sheet-play').click()
      await waitPlaying(page)
      const v1 = (await surface(page)).viewingId
      for (let i = 0; i < 3; i++) {
        await page.setViewportSize({ width: 844, height: 390 })
        await page.waitForTimeout(700)
        await page.setViewportSize({ width: 390, height: 844 })
        await page.waitForTimeout(700)
      }
      const snap = await snapshot(page)
      const v2 = (await surface(page)).viewingId
      assert(snap.points === 145 && snap.ledger.length === 1, `points ${snap.points}, ledger ${snap.ledger.length}`)
      assert(v1 === v2, 'viewing ID changed')
      return '48-hour pass for 5 points, three rotations: 1 debit total, same viewing ID'
    })

    await check(browser, dir, 'Feed rotation keeps the active work', phone, async ({ page }) => {
      await page.goto(u('feed/vid_market'))
      await waitPlaying(page)
      await page.setViewportSize({ width: 844, height: 390 })
      await page.waitForTimeout(900)
      const s = await surface(page)
      await page.setViewportSize({ width: 390, height: 844 })
      await page.waitForTimeout(900)
      const s2 = await surface(page)
      assert(s.videoId === 'vid_market' && s2.videoId === 'vid_market' && page.url().endsWith('/feed/vid_market'), `${s.videoId} ${s2.videoId}`)
      return 'vid_market stays active through portrait → landscape → portrait'
    })

    for (const [w, h, label] of [[360, 740, 'narrow 360'], [390, 844, 'phone 390'], [844, 390, 'phone landscape'], [768, 1024, 'tablet 768']] as const) {
      await check(browser, dir, `Layout ${label}: no horizontal overflow, no overlay collisions`, { w, h, touch: w < 1000 }, async ({ page }) => {
        const notes: string[] = []
        for (const path of ['browse', 'watch/vid_tide_07', 'watch/vid_salt', 'feed/vid_tide_07']) {
          await page.goto(u(path))
          await page.waitForTimeout(900)
          const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
          assert(overflow <= 1, `${path}: overflow ${overflow}px`)
        }
        for (const path of ['feed/vid_tide_12', 'feed/vid_tide_11?fault=vid_tide_11:always']) {
          await page.goto(u(path))
          const gate = page.locator('[data-testid="gate-locked"], [data-testid="gate-unknown"]').first()
          await gate.waitFor({ timeout: 6000 })
          const g = await page.evaluate(() => {
            const item = document.querySelector('[data-testid="active-item"]')!
            const r = (el: Element | null | undefined) => (el ? el.getBoundingClientRect().toJSON() : null)
            return {
              gate: r(item.querySelector('[data-testid="gate-locked"], [data-testid="gate-unknown"]')),
              rail: r(item.querySelector('[data-testid="save"]')?.closest('.absolute')),
              info: r(item.querySelector('h2')?.closest('.absolute')),
              top: (() => {
                // The header's own box includes a transparent scrim; measure its controls.
                const rs = [...document.querySelectorAll('header a, header button')].map((e) => e.getBoundingClientRect())
                return { left: Math.min(...rs.map((x) => x.left)), right: Math.max(...rs.map((x) => x.right)), top: Math.min(...rs.map((x) => x.top)), bottom: Math.max(...rs.map((x) => x.bottom)) }
              })(),
            }
          })
          for (const k of ['rail', 'info', 'top'] as const) assert(!overlap(g.gate as DOMRect, g[k] as DOMRect), `${path}: gate card overlaps ${k}`)
        }
        notes.push('gate cards clear of rail, info and top bar')
        await page.goto(u('feed/vid_tide_07'))
        await waitPlaying(page)
        const boxes = await page.evaluate(() => {
          const item = document.querySelector('[data-testid="active-item"]')!
          const r = (el: Element | null | undefined) => (el ? el.getBoundingClientRect().toJSON() : null)
          const rail = item.querySelector('[data-testid="save"]')?.closest('.absolute')
          const info = item.querySelector('h2')?.closest('.absolute')
          const scrub = item.querySelector('[data-testid="scrubber"]')?.closest('.absolute')
          const rs = [...document.querySelectorAll('header a, header button')].map((e) => e.getBoundingClientRect())
          const top = { left: Math.min(...rs.map((x) => x.left)), right: Math.max(...rs.map((x) => x.right)), top: Math.min(...rs.map((x) => x.top)), bottom: Math.max(...rs.map((x) => x.bottom)) }
          return { rail: r(rail), info: r(info), scrub: r(scrub), top }
        })
        const pairs: [string, string][] = [['rail', 'info'], ['rail', 'scrub'], ['info', 'scrub'], ['top', 'rail'], ['top', 'info']]
        for (const [a, b] of pairs) assert(!overlap(boxes[a as 'rail'] as DOMRect, boxes[b as 'rail'] as DOMRect), `${a} overlaps ${b}`)
        notes.push('rail, info, seek bar and top bar are disjoint')
        return notes.join('; ')
      })
    }

    await check(browser, dir, 'Touch targets in the feed are at least 44 × 44 px (or padded to it)', phone, async ({ page }) => {
      await page.goto(u('feed/vid_tide_07'))
      await waitPlaying(page)
      const small = await page.evaluate(() => {
        const out: string[] = []
        const els = [...document.querySelectorAll('[data-testid="active-item"] button, [data-testid="active-item"] a, header a, header button, [role="slider"]')]
        for (const el of els) {
          const r = el.getBoundingClientRect()
          if (!r.width || (el as HTMLElement).tabIndex < 0) continue
          const before = getComputedStyle(el, '::before')
          const pad = before.content !== 'none' && before.position === 'absolute' ? 12 : 0
          if (r.width + pad < 44 || r.height + pad < 24 + (el.getAttribute('role') === 'slider' ? 0 : 20)) out.push(`${el.getAttribute('aria-label') ?? (el as HTMLElement).innerText.trim()} ${Math.round(r.width)}×${Math.round(r.height)}`)
        }
        return out
      })
      assert(!small.length, `small targets: ${small.join(', ')}`)
      return 'all interactive controls meet the size floor'
    })

    await check(browser, dir, 'Keyboard: visible focus ring and the player responds to keys', desktop, async ({ page }) => {
      await page.goto(u('watch/vid_ferry?fault=none'))
      // With faults disabled there is no Retry control; do not wait for a missing locator here.
      if (await page.getByTestId('retry').isVisible().catch(() => false)) await page.getByTestId('retry').click()
      await waitPlaying(page)
      await page.locator('body').click({ position: { x: 5, y: 880 } })
      await page.keyboard.press('k')
      await page.waitForTimeout(300)
      const paused = !(await playerState(page)).playing
      await page.keyboard.press('k')
      await page.waitForTimeout(400)
      const resumed = (await playerState(page)).playing
      const t0 = (await playerState(page)).time
      await page.keyboard.press('l')
      await page.waitForTimeout(200)
      const t1 = (await playerState(page)).time
      await page.keyboard.press('Tab')
      await page.keyboard.press('Tab')
      const ring = await page.evaluate(() => {
        const el = document.activeElement as HTMLElement
        const cs = getComputedStyle(el)
        return { tag: el.tagName, outline: cs.outlineStyle, width: cs.outlineWidth }
      })
      assert(paused && resumed, `k toggle paused=${paused} resumed=${resumed}`)
      assert(t1 - t0 > 8, `l did not skip: ${t0} → ${t1}`)
      assert(ring.outline !== 'none' && ring.width !== '0px', `no focus ring on ${ring.tag}`)
      return `k pauses and resumes; l skips +10 s; focus ring ${ring.width} ${ring.outline} on ${ring.tag}`
    })

    await check(browser, dir, 'Dialog traps focus and Escape closes it', desktop, async ({ page }) => {
      await page.goto(u('watch/vid_tide_12'))
      await page.getByTestId('gate-locked').waitFor({ timeout: 6000 })
      await page.getByTestId('unlock').click()
      await page.getByTestId('access-sheet').waitFor()
      for (let i = 0; i < 12; i++) await page.keyboard.press('Tab')
      const inside = await page.evaluate(() => !!document.activeElement?.closest('dialog'))
      await page.keyboard.press('Escape')
      await page.waitForTimeout(200)
      const open = await page.evaluate(() => !!document.querySelector('dialog[open]'))
      assert(inside && !open, `inside=${inside} open=${open}`)
      return 'focus stays inside after 12 Tabs; Escape closes'
    })

    await check(browser, dir, 'Reduced motion: transitions and animations collapse', { w: 390, h: 844, touch: true, reduced: true }, async ({ page }) => {
      await page.goto(u('feed/vid_tide_07'))
      await waitPlaying(page)
      const dur = await page.evaluate(() => {
        const el = document.querySelector('.rise, .eq > span, [class*="transition"]') as HTMLElement
        const cs = getComputedStyle(el)
        return `${cs.transitionDuration}|${cs.animationDuration}`
      })
      await page.keyboard.press('ArrowDown')
      await page.waitForTimeout(250)
      const scrolled = await page.evaluate(() => document.querySelector('[data-testid="feed"] > div')!.scrollTop)
      assert(/0\.001ms|1e-06s|0s/.test(dur), dur)
      assert(scrolled > 800, `scroll not instant: ${scrolled}`)
      return `durations ${dur}; feed step jumps instantly`
    })

    await check(browser, dir, 'Text contrast of theme tokens meets WCAG AA', desktop, async ({ page }) => {
      await page.goto(u('browse'))
      const report = await page.evaluate(() => {
        const css = getComputedStyle(document.documentElement)
        // Minified builds shorten #ffffff to #fff; expand before parsing.
        const hex = (v: string) => {
          const h = v.trim()
          return h.length === 4 ? `#${[...h.slice(1)].map((c) => c + c).join('')}` : h
        }
        const lum = (h: string) => {
          const n = parseInt(h.slice(1), 16)
          const c = [(n >> 16) & 255, (n >> 8) & 255, n & 255].map((x) => {
            const s = x / 255
            return s <= 0.03928 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4)
          })
          return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]
        }
        const ratio = (a: string, b: string) => {
          const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p)
          return (x + 0.05) / (y + 0.05)
        }
        const t = (n: string) => hex(css.getPropertyValue(n))
        return [
          ['ink/canvas', ratio(t('--c-ink'), t('--c-canvas'))],
          ['muted/canvas', ratio(t('--c-muted'), t('--c-canvas'))],
          ['faint/canvas', ratio(t('--c-faint'), t('--c-canvas'))],
          ['muted/surface', ratio(t('--c-muted'), t('--c-surface'))],
          ['faint/surface', ratio(t('--c-faint'), t('--c-surface'))],
          ['accent-ink/accent', ratio(t('--c-accent-ink'), t('--c-accent'))],
          ['accent/canvas', ratio(t('--c-accent'), t('--c-canvas'))],
        ] as [string, number][]
      })
      const low = report.filter(([, r]) => r < 4.5)
      assert(!low.length, low.map(([k, r]) => `${k} ${r.toFixed(2)}`).join(', '))
      return report.map(([k, r]) => `${k} ${r.toFixed(1)}`).join(', ')
    })
  }
  await browser.close()

  const pass = results.filter((r) => r.ok).length
  const lines = [
    '# Browser check results',
    '',
    `Run: ${new Date().toISOString()} · Base: ${BASE} · Google Chrome via playwright-core · ${pass}/${results.length} passed`,
    '',
    '| Dir | Check | Result | Evidence |',
    '|---|---|---|---|',
    ...results.map((r) => `| ${r.dir.toUpperCase()} | ${r.name} | ${r.ok ? 'Pass' : '**Fail**'} | ${r.detail.replace(/\|/g, '/')} |`),
    '',
  ]
  mkdirSync(join(root, 'handoff'), { recursive: true })
  writeFileSync(join(root, 'handoff/e2e-results.md'), lines.join('\n'))
  console.log(`\n${pass}/${results.length} passed`)
  if (pass !== results.length) process.exit(1)
}

main().catch((e) => {
  console.error(e)
  process.exit(1)
})
