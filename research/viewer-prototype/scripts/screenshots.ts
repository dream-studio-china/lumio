/**
 * Captures the handoff screenshots for both directions. Needs the dev or preview server.
 *   BASE=http://localhost:5180 npm run shots
 * Output: handoff/screenshots/<direction>-<view>.png
 */
import { chromium, type Browser, type Page } from 'playwright-core'
import { mkdirSync } from 'node:fs'
import { join, resolve } from 'node:path'

const BASE = process.env.BASE ?? 'http://localhost:5180'
const out = join(resolve(import.meta.dirname, '..'), 'handoff/screenshots')
mkdirSync(out, { recursive: true })

type Size = { w: number; h: number; touch?: boolean }
const desktop: Size = { w: 1440, h: 900 }
const phone: Size = { w: 390, h: 844, touch: true }

async function shot(browser: Browser, dir: string, name: string, size: Size, path: string, prepare?: (p: Page) => Promise<void>) {
  const ctx = await browser.newContext({ viewport: { width: size.w, height: size.h }, hasTouch: !!size.touch, isMobile: !!size.touch, deviceScaleFactor: 2 })
  const page = await ctx.newPage()
  await page.addInitScript('window.__name = (f) => f')
  await page.goto(`${BASE}/${dir}/${path}`)
  await page.waitForTimeout(1600)
  if (prepare) await prepare(page)
  await page.screenshot({ path: join(out, `${dir}-${name}.png`) })
  console.log(`${dir}-${name}.png`)
  await ctx.close()
}

const playing = (p: Page) =>
  p.waitForFunction(() => (window as unknown as { __lumio: { player: { playing: boolean; time: number } } }).__lumio.player.playing, null, { timeout: 8000 })
const hover = async (p: Page) => {
  await p.mouse.move(500, 400)
  await p.mouse.move(520, 420)
  await p.waitForTimeout(250)
}

async function main() {
  const browser = await chromium.launch({ channel: 'chrome' })
  for (const dir of ['a', 'b']) {
    await shot(browser, dir, 'home-1440', desktop, 'browse')
    await shot(browser, dir, 'home-search-1440', desktop, 'browse?q=lima')
    await shot(browser, dir, 'feed-390', phone, 'feed/vid_tide_07', async (p) => {
      await playing(p)
      await p.waitForTimeout(1200)
    })
    await shot(browser, dir, 'watch-series-1440', desktop, 'watch/vid_tide_07', async (p) => {
      await playing(p)
      await p.waitForTimeout(1500)
      await hover(p)
    })
    await shot(browser, dir, 'watch-standalone-1440', desktop, 'watch/vid_salt', async (p) => {
      await playing(p)
      await hover(p)
    })
    await shot(browser, dir, 'locked-preview-1440', desktop, 'watch/vid_tide_11', async (p) => {
      await playing(p)
      await p.getByTestId('scrubber').first().focus()
      await p.keyboard.press('End')
      await p.getByTestId('gate-preview-ended').waitFor()
      await hover(p)
    })
    await shot(browser, dir, 'locked-no-preview-390', phone, 'feed/vid_tide_12', async (p) => {
      await p.getByTestId('gate-locked').waitFor()
    })
    await shot(browser, dir, 'next-locked-390', phone, 'feed/vid_tide_10', async (p) => {
      await playing(p)
      await p.getByTestId('active-item').getByTestId('scrubber').focus()
      await p.keyboard.press('End')
      await p.getByTestId('next-locked').waitFor()
    })
    await shot(browser, dir, 'episode-picker-390', phone, 'feed/vid_tide_07', async (p) => {
      await p.getByTestId('active-item').getByTestId('open-episodes').click()
      await p.getByTestId('episode-picker').waitFor()
      await p.waitForTimeout(300)
    })
    await shot(browser, dir, 'access-offers-390', phone, 'feed/vid_tide_11', async (p) => {
      await p.getByTestId('preview-pill').waitFor()
      await p.getByTestId('preview-pill').getByRole('button', { name: 'Unlock' }).click()
      await p.getByTestId('access-sheet').waitFor()
      await p.waitForTimeout(300)
    })
    await shot(browser, dir, 'access-confirm-1440', desktop, 'watch/vid_tide_11', async (p) => {
      await p.getByTestId('preview-pill').waitFor()
      await p.getByTestId('preview-pill').getByRole('button', { name: 'Unlock' }).click()
      await p.getByTestId('offer-off_tide_11_perm').click()
      await p.getByTestId('review').click()
      await p.getByTestId('sheet-review').waitFor()
      await p.waitForTimeout(300)
    })
    await shot(browser, dir, 'retry-390', phone, 'feed/vid_tide_11?fault=vid_tide_11:always', async (p) => {
      await p.getByTestId('gate-unknown').waitFor()
    })
    await shot(browser, dir, 'restricted-1440', desktop, 'watch/vid_hotel', async (p) => {
      await p.getByTestId('gate-restricted').waitFor()
    })
    await shot(browser, dir, 'feed-360', { w: 360, h: 740, touch: true }, 'feed/vid_locksmith', async (p) => {
      await playing(p)
    })
    await shot(browser, dir, 'watch-landscape-844', { w: 844, h: 390, touch: true }, 'watch/vid_tide_07', async (p) => {
      await playing(p)
      await p.mouse.move(400, 200)
      await p.waitForTimeout(200)
    })
    await shot(browser, dir, 'home-768', { w: 768, h: 1024, touch: true }, 'browse')
    await shot(browser, dir, 'watch-768', { w: 768, h: 1024, touch: true }, 'watch/vid_tide_07', async (p) => {
      await playing(p)
    })
    await shot(browser, dir, 'channel-1440', desktop, 'channel/casa-marea')
  }
  await browser.close()
}

main().catch((e) => {
  console.error(e)
  process.exit(1)
})
