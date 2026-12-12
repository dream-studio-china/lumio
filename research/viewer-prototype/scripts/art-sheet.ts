/** Renders a contact sheet of every scene so the placeholder art can be reviewed. */
import { chromium } from 'playwright-core'
import { renderArt, type ArtSpec } from '../src/art/generate'

const specs: [ArtSpec, boolean][] = [
  [{ scene: 'hillside', palette: 'harbor-dusk', seed: 3, figures: 1 }, true],
  [{ scene: 'interior', palette: 'interior-amber', seed: 4, figures: 1 }, true],
  [{ scene: 'harbor', palette: 'harbor-night', seed: 5, figures: 1 }, true],
  [{ scene: 'street', palette: 'street-rain', seed: 6, figures: 1 }, true],
  [{ scene: 'sea', palette: 'sea-fog', seed: 7, figures: 0 }, true],
  [{ scene: 'cosmos', palette: 'cosmos', seed: 8, figures: 1 }, true],
  [{ scene: 'ridges', palette: 'andes-day', seed: 9 }, false],
  [{ scene: 'ridges', palette: 'andes-dawn', seed: 10, figures: 1 }, false],
  [{ scene: 'mirror', palette: 'salt-day', seed: 11, figures: 2 }, false],
  [{ scene: 'mirror', palette: 'lake-day', seed: 12 }, false],
  [{ scene: 'table', palette: 'kitchen-warm', seed: 13 }, false],
  [{ scene: 'table', palette: 'kitchen-slate', seed: 14, figures: 1 }, false],
  [{ scene: 'market', palette: 'market-night', seed: 15 }, false],
  [{ scene: 'bloom', palette: 'bloom', seed: 16 }, false],
  [{ scene: 'rooftop', palette: 'rooftop-dusk', seed: 17, figures: 2 }, false],
  [{ scene: 'street', palette: 'hotel-neon', seed: 18, figures: 1 }, false],
  [{ scene: 'interior', palette: 'interior-blue', seed: 19, figures: 2 }, false],
  [{ scene: 'sea', palette: 'sea-fog', seed: 20, figures: 1 }, false],
  [{ scene: 'mirror', palette: 'salt-dusk', seed: 21, figures: 1 }, false],
  [{ scene: 'table', palette: 'kitchen-light', seed: 22 }, false],
]
const cells = specs
  .map(([s, portrait], i) => {
    const [w, h] = portrait ? [270, 480] : [480, 270]
    return `<figure><div>${renderArt(s, w, h, { uid: `s${i}` })}</div><figcaption>${s.scene} · ${s.palette}</figcaption></figure>`
  })
  .join('')
const html = `<html><body style="margin:0;background:#111;color:#aaa;font:12px sans-serif;display:flex;flex-wrap:wrap;gap:8px;padding:8px;width:1960px">${cells}<style>figure{margin:0}svg{display:block}</style></body></html>`
const browser = await chromium.launch({ channel: 'chrome' })
const page = await browser.newPage({ viewport: { width: 1980, height: 800 } })
await page.setContent(html)
await page.screenshot({ path: process.argv[2] ?? '.cache/art-sheet.png', fullPage: true })
await browser.close()
