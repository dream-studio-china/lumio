/**
 * Generates silent synthetic clips for every fixture video.
 *
 *   npm run media            build missing clips
 *   npm run media -- --force rebuild everything
 *   npm run media -- --short page-demo profile: short clips at reduced size
 *   npm run media -- vid_tide_11 vid_salt   build selected IDs
 *
 * Each clip is a slow pan across several procedurally generated shots of the title's
 * artwork, at the title's real duration, with a "Synthetic clip" mark burned in.
 * Titles with a preview also get a separate, shorter preview file, so a locked title's
 * full clip is never needed to show its preview.
 *
 * The page-demo profile caps every clip at 18 seconds and renders it at 480x270 (or
 * 270x480 portrait). The player maps clip time to the title timeline, so labels,
 * resume positions and the preview boundary keep their documented values. Running
 * without --short rebuilds the full-length clips.
 *
 * Requires ffmpeg with libx264 on PATH and a local Google Chrome (used through playwright-core).
 */
import { chromium, type Page } from 'playwright-core'
import { spawn } from 'node:child_process'
import { existsSync, mkdirSync, readFileSync, statSync, writeFileSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { renderArt } from '../src/art/generate'
import { videos } from '../src/data/fixtures'
import type { Video } from '../src/domain/types'

const root = resolve(import.meta.dirname, '..')
const out = join(root, 'public/media')
const frames = join(root, '.cache/frames')
for (const d of [join(out, 'full'), join(out, 'preview'), frames]) mkdirSync(d, { recursive: true })

const args = process.argv.slice(2)
const force = args.includes('--force')
const short = args.includes('--short')
const only = args.filter((a) => !a.startsWith('--'))
const profile = short ? 'short' : 'full'
const profileFile = join(out, '.profile')
const previous = existsSync(profileFile) ? readFileSync(profileFile, 'utf8').trim() || 'full' : 'full'
const reprofile = previous !== profile
const FPS = short ? 10 : 12
const CRF = short ? 34 : 30
const SHORT_SECONDS = 18
const OVERSCAN = 1.2

function run(cmd: string, argv: string[]): Promise<void> {
  return new Promise((ok, fail) => {
    const p = spawn(cmd, argv, { stdio: ['ignore', 'ignore', 'pipe'] })
    let err = ''
    p.stderr.on('data', (d) => (err += d))
    p.on('close', (code) => (code === 0 ? ok() : fail(new Error(`${cmd} exited ${code}: ${err.slice(-800)}`))))
  })
}

const size = (v: Video) => {
  if (short) return v.orientation === 'portrait' ? [270, 480] : [480, 270]
  return v.orientation === 'portrait' ? [540, 960] : [960, 540]
}

async function renderPng(page: Page, svg: string, w: number, h: number, path: string, transparent = false) {
  await page.setViewportSize({ width: w, height: h })
  await page.setContent(`<html><body style="margin:0;background:transparent">${svg}</body></html>`)
  await page.screenshot({ path, omitBackground: transparent, clip: { x: 0, y: 0, width: w, height: h } })
}

async function watermark(page: Page, w: number, h: number, label: string, path: string) {
  const html = `<div style="width:${w}px;height:${h}px;position:relative;font:600 ${Math.round(Math.min(w, h) * 0.024)}px -apple-system,Helvetica,Arial,sans-serif;letter-spacing:.14em;color:rgba(255,255,255,.62)">
    <div style="position:absolute;top:${Math.round(h * 0.035)}px;left:0;right:0;text-align:center;text-shadow:0 1px 3px rgba(0,0,0,.6)">${label}</div></div>`
  await page.setViewportSize({ width: w, height: h })
  await page.setContent(`<html><body style="margin:0;background:transparent">${html}</body></html>`)
  await page.screenshot({ path, omitBackground: true })
}

interface Job {
  video: Video
  kind: 'full' | 'preview'
  duration: number
  target: string
}

async function main() {
  const selected = videos.filter((v) => !only.length || only.includes(v.id))
  const jobs: Job[] = []
  for (const v of selected) {
    const full = short ? Math.min(v.durationSec, SHORT_SECONDS) : v.durationSec
    jobs.push({ video: v, kind: 'full', duration: full, target: join(out, 'full', `${v.id}.mp4`) })
    if (v.previewSec) {
      const preview = short ? Math.min(v.previewSec, SHORT_SECONDS) : v.previewSec
      jobs.push({ video: v, kind: 'preview', duration: preview, target: join(out, 'preview', `${v.id}.mp4`) })
    }
  }
  const todo = jobs.filter((j) => force || reprofile || !existsSync(j.target) || statSync(j.target).size === 0)
  if (!todo.length) {
    console.log(`All synthetic clips are present (${profile} profile). Use --force to rebuild.`)
    return
  }
  if (reprofile) console.log(`Media profile changed from ${previous} to ${profile}; rebuilding all selected clips.`)

  const browser = await chromium.launch({ channel: 'chrome' })
  const page = await browser.newPage({ deviceScaleFactor: 1 })
  const marks: [number, number][] = short
    ? [[480, 270], [270, 480]]
    : [[960, 540], [540, 960]]
  for (const [w, h] of marks) {
    await watermark(page, w, h, 'SYNTHETIC CLIP · LUMIO PROTOTYPE', join(frames, `mark_full_${w}x${h}.png`))
    await watermark(page, w, h, 'PREVIEW · SYNTHETIC CLIP', join(frames, `mark_preview_${w}x${h}.png`))
  }

  // Render shots once per video; previews reuse the first shots of the same title.
  const shotsFor = new Map<string, string[]>()
  for (const v of new Set(todo.map((j) => j.video))) {
    const [w, h] = size(v)
    const sw = Math.round(w * OVERSCAN)
    const sh = Math.round(h * OVERSCAN)
    const count = Math.max(2, Math.min(6, Math.ceil(v.durationSec / 30)))
    const paths: string[] = []
    for (let k = 0; k < count; k++) {
      const path = join(frames, `${v.id}_${k}.png`)
      if (force || !existsSync(path)) await renderPng(page, renderArt({ ...v.art, variant: k }, sw, sh), sw, sh, path)
      paths.push(path)
    }
    shotsFor.set(v.id, paths)
  }
  await browser.close()

  const encode = async (job: Job) => {
    const { video: v } = job
    const [w, h] = size(v)
    const shots = shotsFor.get(v.id)!
    // Cut between shots every 18-42 seconds, cycling through the rendered variants.
    const lines: string[] = []
    let t = 0
    let i = 0
    while (t < job.duration) {
      const len = Math.min(job.duration - t, 18 + ((i * 7919 + v.id.length * 31) % 25))
      lines.push(`file '${shots[i % shots.length]}'`, `duration ${len.toFixed(2)}`)
      t += len
      i++
    }
    lines.push(`file '${shots[(i - 1) % shots.length]}'`)
    const list = join(frames, `${v.id}_${job.kind}.txt`)
    writeFileSync(list, lines.join('\n'))
    const mark = join(frames, `mark_${job.kind}_${w}x${h}.png`)
    const pan = `crop=${w}:${h}:x='(iw-ow)/2+(iw-ow)/2*sin(t/11)':y='(ih-oh)/2+(ih-oh)/2*cos(t/17)'`
    await run('ffmpeg', [
      '-hide_banner', '-loglevel', 'error', '-y',
      '-f', 'concat', '-safe', '0', '-i', list,
      '-i', mark,
      '-filter_complex', `[0:v]fps=${FPS},${pan}[v];[v][1:v]overlay=0:0,format=yuv420p`,
      '-t', job.duration.toFixed(2),
      '-r', String(FPS),
      '-an',
      '-c:v', 'libx264', '-preset', 'veryfast', '-crf', String(CRF), '-tune', 'stillimage', '-g', String(FPS * 2),
      '-movflags', '+faststart',
      job.target,
    ])
    console.log(`${job.kind.padEnd(7)} ${v.id.padEnd(16)} ${job.duration}s  ${(statSync(job.target).size / 1024).toFixed(0)} KB`)
  }

  const queue = [...todo]
  const workers = Array.from({ length: 4 }, async () => {
    for (let job = queue.shift(); job; job = queue.shift()) await encode(job)
  })
  await Promise.all(workers)
  // A partial run must not claim the profile for clips it did not touch.
  if (!only.length) writeFileSync(profileFile, `${profile}\n`)
  console.log(`Profile: ${profile} · ${todo.length} clips encoded`)
}

main().catch((e) => {
  console.error(e)
  process.exit(1)
})
