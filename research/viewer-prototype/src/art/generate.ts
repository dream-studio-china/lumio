/**
 * Procedural, original placeholder artwork for the Lumio viewer prototype.
 *
 * Every poster, still, thumbnail and synthetic clip frame comes from this file.
 * The output is a self-contained SVG string, so the browser and the media
 * script render identical images. Nothing here depicts real people, places
 * from photographs or third-party brand assets.
 */
import { palettes, type Palette, type PaletteName } from './palettes'

export type SceneName =
  | 'hillside'
  | 'interior'
  | 'harbor'
  | 'street'
  | 'ridges'
  | 'mirror'
  | 'sea'
  | 'table'
  | 'market'
  | 'cosmos'
  | 'bloom'
  | 'rooftop'

export interface ArtSpec {
  scene: SceneName
  palette: PaletteName
  seed: number
  /** Number of silhouettes in the frame. */
  figures?: 0 | 1 | 2 | 3
  /** Shot variation used by synthetic clips. Zero is the cover frame. */
  variant?: number
}

type Rand = () => number

interface Ctx {
  w: number
  h: number
  /** Short side, used for sizes that should look similar in both orientations. */
  u: number
  portrait: boolean
  r: Rand
  p: Palette
  defs: string[]
  uid: string
  next: number
  figures: number
}

const fmt = (v: number) => (Math.round(v * 10) / 10).toString()

function mulberry32(seed: number): Rand {
  let a = seed >>> 0
  return () => {
    a = (a + 0x6d2b79f5) >>> 0
    let t = a
    t = Math.imul(t ^ (t >>> 15), t | 1)
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61)
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

const range = (r: Rand, min: number, max: number) => min + (max - min) * r()
const pick = <T>(r: Rand, list: readonly T[]): T => list[Math.floor(r() * list.length) % list.length]

function hexToRgb(hex: string): [number, number, number] {
  const v = parseInt(hex.slice(1), 16)
  return [(v >> 16) & 255, (v >> 8) & 255, v & 255]
}

export function mix(a: string, b: string, t: number): string {
  const [ar, ag, ab] = hexToRgb(a)
  const [br, bg, bb] = hexToRgb(b)
  const c = (x: number, y: number) => Math.round(x + (y - x) * t).toString(16).padStart(2, '0')
  return `#${c(ar, br)}${c(ag, bg)}${c(ab, bb)}`
}

function id(c: Ctx, prefix: string): string {
  c.next += 1
  return `${c.uid}${prefix}${c.next}`
}

type Stop = [offset: number, color: string, opacity?: number]

function stops(list: Stop[]): string {
  return list
    .map(([o, col, op]) => `<stop offset="${o}" stop-color="${col}"${op === undefined ? '' : ` stop-opacity="${op}"`}/>`)
    .join('')
}

function linear(c: Ctx, list: Stop[], x1 = 0, y1 = 0, x2 = 0, y2 = 1): string {
  const gid = id(c, 'l')
  c.defs.push(`<linearGradient id="${gid}" x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}">${stops(list)}</linearGradient>`)
  return `url(#${gid})`
}

function radial(c: Ctx, list: Stop[], cx: number, cy: number, radius: number): string {
  const gid = id(c, 'r')
  c.defs.push(
    `<radialGradient id="${gid}" gradientUnits="userSpaceOnUse" cx="${fmt(cx)}" cy="${fmt(cy)}" r="${fmt(radius)}">${stops(list)}</radialGradient>`,
  )
  return `url(#${gid})`
}

function blur(c: Ctx, amount: number): string {
  const fid = id(c, 'b')
  c.defs.push(`<filter id="${fid}" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="${fmt(amount)}"/></filter>`)
  return `url(#${fid})`
}

function glow(c: Ctx, x: number, y: number, radius: number, color: string, strength = 0.55): string {
  const fill = radial(c, [[0, color, strength], [0.35, color, strength * 0.35], [1, color, 0]], x, y, radius)
  return `<circle cx="${fmt(x)}" cy="${fmt(y)}" r="${fmt(radius)}" fill="${fill}"/>`
}

function rect(x: number, y: number, w: number, h: number, fill: string, extra = ''): string {
  return `<rect x="${fmt(x)}" y="${fmt(y)}" width="${fmt(w)}" height="${fmt(h)}" fill="${fill}"${extra}/>`
}

interface Ridge {
  d: string
  yAt: (x: number) => number
}

/** Smooth or jagged horizon line filled to the bottom of the frame. */
function ridge(c: Ctx, base: number, amp: number, opts: { sharp?: number; freq?: number; bottom?: number } = {}): Ridge {
  const { w, r } = c
  const segs = 64
  const ph = [r() * 6.28, r() * 6.28, r() * 6.28, r() * 6.28]
  const fq = opts.freq ?? 1
  const sharp = opts.sharp ?? 0
  const ys: number[] = []
  const pts: string[] = []
  for (let i = 0; i <= segs; i++) {
    const t = i / segs
    const x = -0.02 * w + 1.04 * w * t
    let v = 0.55 * Math.sin(t * fq * 3.1 + ph[0]) + 0.3 * Math.sin(t * fq * 7.3 + ph[1]) + 0.15 * Math.sin(t * fq * 15.7 + ph[2])
    if (sharp) v = v * (1 - sharp) + sharp * (1 - 2 * Math.abs(Math.sin(t * fq * 4.4 + ph[3])))
    v += (r() - 0.5) * 0.06 * (1 + sharp)
    const y = base - amp * (v * 0.5 + 0.5)
    ys.push(y)
    pts.push(`${fmt(x)},${fmt(y)}`)
  }
  const bottom = opts.bottom ?? c.h
  const yAt = (x: number) => {
    const t = Math.min(1, Math.max(0, (x + 0.02 * w) / (1.04 * w)))
    const i = Math.min(segs - 1, Math.floor(t * segs))
    const k = t * segs - i
    return ys[i] * (1 - k) + ys[i + 1] * k
  }
  return { d: `M${fmt(-0.02 * w)},${fmt(bottom)} L${pts.join(' L')} L${fmt(1.02 * w)},${fmt(bottom)} Z`, yAt }
}

function skyRect(c: Ctx, y0 = 0, y1 = c.h): string {
  const fill = linear(c, [[0, c.p.sky[0]], [0.58, c.p.sky[1]], [1, c.p.sky[2]]])
  return rect(0, y0, c.w, y1 - y0, fill)
}

function stars(c: Ctx, count: number, maxY: number, color = '#FFFFFF'): string {
  let out = ''
  for (let i = 0; i < count; i++) {
    const rad = range(c.r, 0.4, 1.4) * (c.u / 600)
    out += `<circle cx="${fmt(c.r() * c.w)}" cy="${fmt(c.r() * maxY)}" r="${fmt(rad)}" fill="${color}" opacity="${fmt(range(c.r, 0.25, 0.9))}"/>`
  }
  return out
}

function clouds(c: Ctx, count: number, y0: number, y1: number, color: string, opacity: number): string {
  const f = blur(c, c.u * 0.012)
  let out = `<g filter="${f}" opacity="${opacity}">`
  for (let i = 0; i < count; i++) {
    const cx = c.r() * c.w
    const cy = range(c.r, y0, y1)
    const rw = range(c.r, 0.08, 0.2) * c.w
    out += `<ellipse cx="${fmt(cx)}" cy="${fmt(cy)}" rx="${fmt(rw)}" ry="${fmt(rw * range(c.r, 0.12, 0.22))}" fill="${color}"/>`
    out += `<ellipse cx="${fmt(cx + rw * 0.3)}" cy="${fmt(cy - rw * 0.06)}" rx="${fmt(rw * 0.5)}" ry="${fmt(rw * 0.14)}" fill="${color}"/>`
  }
  return out + '</g>'
}

/** Standing silhouette. Height is measured from feet to the top of the head. */
function person(x: number, base: number, H: number, color: string, opts: { umbrella?: string; lean?: number } = {}): string {
  const top = base - H
  const lean = opts.lean ?? 0
  const hx = x + lean * H * 0.04
  let out = `<g fill="${color}">`
  out += `<circle cx="${fmt(hx)}" cy="${fmt(top + 0.07 * H)}" r="${fmt(0.062 * H)}"/>`
  out += `<path d="M${fmt(x - 0.035 * H)},${fmt(top + 0.13 * H)} L${fmt(x - 0.118 * H)},${fmt(top + 0.185 * H)} Q${fmt(x - 0.135 * H)},${fmt(top + 0.2 * H)} ${fmt(x - 0.128 * H)},${fmt(top + 0.27 * H)} L${fmt(x - 0.118 * H)},${fmt(top + 0.73 * H)} L${fmt(x + 0.118 * H)},${fmt(top + 0.73 * H)} L${fmt(x + 0.128 * H)},${fmt(top + 0.27 * H)} Q${fmt(x + 0.135 * H)},${fmt(top + 0.2 * H)} ${fmt(x + 0.118 * H)},${fmt(top + 0.185 * H)} L${fmt(x + 0.035 * H)},${fmt(top + 0.13 * H)} Z"/>`
  out += rect(x - 0.078 * H, top + 0.7 * H, 0.058 * H, 0.3 * H, color)
  out += rect(x + 0.02 * H, top + 0.7 * H, 0.058 * H, 0.3 * H, color)
  out += '</g>'
  if (opts.umbrella) {
    const uw = 0.34 * H
    const uy = top - 0.04 * H
    out += `<path d="M${fmt(x - uw)},${fmt(uy + 0.12 * H)} Q${fmt(x)},${fmt(uy - 0.2 * H)} ${fmt(x + uw)},${fmt(uy + 0.12 * H)} Q${fmt(x + uw * 0.66)},${fmt(uy + 0.08 * H)} ${fmt(x + uw * 0.33)},${fmt(uy + 0.12 * H)} Q${fmt(x)},${fmt(uy + 0.08 * H)} ${fmt(x - uw * 0.33)},${fmt(uy + 0.12 * H)} Q${fmt(x - uw * 0.66)},${fmt(uy + 0.08 * H)} ${fmt(x - uw)},${fmt(uy + 0.12 * H)} Z" fill="${opts.umbrella}"/>`
    out += `<line x1="${fmt(x)}" y1="${fmt(uy - 0.06 * H)}" x2="${fmt(x)}" y2="${fmt(top + 0.42 * H)}" stroke="${color}" stroke-width="${fmt(0.012 * H)}"/>`
  }
  return out
}

function windowsGrid(c: Ctx, x: number, y: number, w: number, h: number, lit: number, cell: number): string {
  let out = ''
  const cols = Math.max(1, Math.floor(w / cell))
  const rows = Math.max(1, Math.floor(h / cell))
  const ww = cell * 0.42
  const wh = cell * 0.5
  for (let i = 0; i < cols; i++) {
    for (let j = 0; j < rows; j++) {
      if (c.r() < lit) {
        out += rect(x + i * cell + (cell - ww) / 2, y + j * cell + cell * 0.22, ww, wh, c.p.glow, ` opacity="${fmt(range(c.r, 0.55, 1))}"`)
      }
    }
  }
  return out
}

function reflections(c: Ctx, sources: { x: number; color: string }[], y0: number, y1: number): string {
  let out = ''
  for (const s of sources) {
    for (let y = y0 + c.u * 0.006; y < y1; y += c.u * range(c.r, 0.008, 0.016)) {
      const len = c.u * range(c.r, 0.01, 0.05) * (1 - (y - y0) / (y1 - y0) * 0.5)
      out += rect(s.x - len / 2 + (c.r() - 0.5) * c.u * 0.02, y, len, c.u * 0.0035, s.color, ` opacity="${fmt(range(c.r, 0.2, 0.6))}"`)
    }
  }
  return out
}

// ---------------------------------------------------------------- scenes

function hillside(c: Ctx): string {
  const { w, h, u, r, p } = c
  const water = h * (c.portrait ? 0.76 : 0.74)
  const sunX = w * range(r, 0.55, 0.85)
  const sunY = h * range(r, 0.22, 0.34)
  let out = skyRect(c)
  out += glow(c, sunX, sunY, u * 0.5, p.sun, 0.45)
  out += `<circle cx="${fmt(sunX)}" cy="${fmt(sunY)}" r="${fmt(u * 0.05)}" fill="${p.sun}"/>`
  out += clouds(c, 4, h * 0.08, h * 0.3, p.sky[2], 0.35)
  const far = ridge(c, h * 0.5, h * 0.18, { freq: 0.8 })
  out += `<path d="${far.d}" fill="${p.far}"/>`
  const hill = ridge(c, h * 0.6, h * 0.24, { freq: 0.6 })
  out += `<path d="${hill.d}" fill="${p.mid}"/>`
  const lights: { x: number; color: string }[] = []
  const hw = u * 0.06
  for (let y = h * 0.3; y < water; y += hw * 0.62) {
    for (let x = -hw; x < w + hw; x += hw * range(r, 0.85, 1.25)) {
      const top = hill.yAt(x)
      if (y < top + hw * 0.2) continue
      const bw = hw * range(r, 0.75, 1.1)
      const bh = hw * range(r, 0.7, 1.05)
      const depth = (y - h * 0.3) / (water - h * 0.3)
      const base = pick(r, p.accent)
      const col = mix(base, p.mid, 0.55 - depth * 0.35)
      out += rect(x, y - bh, bw, bh, col)
      out += rect(x - bw * 0.04, y - bh, bw * 1.08, bh * 0.14, mix(col, p.ink, 0.45))
      if (r() < 0.55) {
        out += rect(x + bw * 0.2, y - bh * 0.62, bw * 0.18, bh * 0.28, p.glow, ` opacity="${fmt(range(r, 0.6, 1))}"`)
        if (r() < 0.3) lights.push({ x: x + bw * 0.3, color: p.glow })
      }
      if (r() < 0.4) out += rect(x + bw * 0.58, y - bh * 0.62, bw * 0.18, bh * 0.28, mix(col, p.ink, 0.5))
    }
  }
  // Funicular rail climbing the hill.
  const fx = w * range(r, 0.2, 0.45)
  out += `<line x1="${fmt(fx)}" y1="${fmt(water)}" x2="${fmt(fx + w * 0.12)}" y2="${fmt(h * 0.42)}" stroke="${p.ink}" stroke-width="${fmt(u * 0.006)}" opacity="0.8"/>`
  out += rect(fx + w * 0.05, h * 0.57, u * 0.05, u * 0.032, p.accent[1], ` transform="rotate(-38 ${fmt(fx + w * 0.05)} ${fmt(h * 0.57)})"`)
  out += rect(0, water, w, h - water, linear(c, [[0, p.water[0]], [1, p.water[1]]]))
  lights.push({ x: sunX, color: p.sun })
  out += reflections(c, lights, water, h)
  // Cranes at the port edge.
  for (let i = 0; i < 2; i++) {
    const cx = w * (0.72 + i * 0.14)
    const ch = h * range(r, 0.16, 0.22)
    out += `<g stroke="${p.ink}" stroke-width="${fmt(u * 0.007)}" fill="none"><path d="M${fmt(cx)},${fmt(water)} L${fmt(cx)},${fmt(water - ch)} L${fmt(cx - u * 0.16)},${fmt(water - ch * 0.82)} M${fmt(cx)},${fmt(water - ch)} L${fmt(cx + u * 0.05)},${fmt(water - ch * 0.9)} M${fmt(cx - u * 0.12)},${fmt(water - ch * 0.84)} L${fmt(cx - u * 0.12)},${fmt(water - ch * 0.45)}"/></g>`
  }
  if (c.figures) {
    const bx = w * (c.portrait ? 0.3 : 0.18)
    out += rect(0, h * 0.86, w, h * 0.14, p.ink, ' opacity="0.92"')
    out += `<line x1="0" y1="${fmt(h * 0.86)}" x2="${fmt(w)}" y2="${fmt(h * 0.86)}" stroke="${p.glow}" stroke-width="${fmt(u * 0.003)}" opacity="0.5"/>`
    for (let i = 0; i < c.figures; i++) out += person(bx + i * u * 0.12, h * 0.86, u * range(r, 0.26, 0.32), p.ink, { lean: i ? -1 : 1 })
  }
  return out
}

function interior(c: Ctx): string {
  const { w, h, u, r, p } = c
  const floor = h * 0.8
  let out = rect(0, 0, w, h, linear(c, [[0, p.sky[1]], [0.6, p.sky[0]], [1, p.sky[2]]], 0, 0, 1, 1))
  out += rect(0, floor, w, h - floor, linear(c, [[0, p.mid], [1, p.near]]))
  const ww = w * (c.portrait ? 0.62 : 0.4)
  const wx = c.portrait ? (w - ww) / 2 : w * range(r, 0.22, 0.4)
  const wy = h * (c.portrait ? 0.16 : 0.12)
  const wh = h * (c.portrait ? 0.42 : 0.56)
  const clip = id(c, 'c')
  c.defs.push(`<clipPath id="${clip}"><rect x="${fmt(wx)}" y="${fmt(wy)}" width="${fmt(ww)}" height="${fmt(wh)}"/></clipPath>`)
  out += `<g clip-path="url(#${clip})">`
  out += rect(wx, wy, ww, wh, linear(c, [[0, p.water[1]], [1, p.water[0]]]))
  out += glow(c, wx + ww * 0.75, wy + wh * 0.2, ww * 0.25, '#FFFFFF', 0.25)
  out += `<circle cx="${fmt(wx + ww * 0.75)}" cy="${fmt(wy + wh * 0.2)}" r="${fmt(u * 0.025)}" fill="#F4F1E8" opacity="0.9"/>`
  for (let x = wx; x < wx + ww; x += u * range(r, 0.04, 0.08)) {
    const bh = wh * range(r, 0.15, 0.45)
    const bw = u * range(r, 0.04, 0.08)
    out += rect(x, wy + wh - bh, bw, bh, mix(p.water[1], p.ink, 0.3))
    out += windowsGrid(c, x, wy + wh - bh, bw, bh, 0.35, u * 0.018)
  }
  out += '</g>'
  const frame = mix(p.near, p.mid, 0.4)
  const fw = u * 0.012
  out += `<rect x="${fmt(wx)}" y="${fmt(wy)}" width="${fmt(ww)}" height="${fmt(wh)}" fill="none" stroke="${frame}" stroke-width="${fmt(fw * 1.6)}"/>`
  out += rect(wx + ww / 2 - fw / 2, wy, fw, wh, frame)
  out += rect(wx, wy + wh * 0.42 - fw / 2, ww, fw, frame)
  // Moonlight spilling onto the floor.
  out += `<path d="M${fmt(wx)},${fmt(wy + wh)} L${fmt(wx + ww)},${fmt(wy + wh)} L${fmt(wx + ww * 1.5)},${fmt(h)} L${fmt(wx - ww * 0.1)},${fmt(h)} Z" fill="${p.sun}" opacity="0.07"/>`
  // Curtains.
  const curtain = linear(c, [[0, p.far], [0.5, mix(p.far, p.near, 0.5)], [1, p.far]], 0, 0, 1, 0)
  out += `<path d="M${fmt(wx - ww * 0.16)},${fmt(wy - h * 0.05)} L${fmt(wx + ww * 0.06)},${fmt(wy - h * 0.05)} Q${fmt(wx + ww * 0.02)},${fmt(wy + wh * 0.5)} ${fmt(wx + ww * 0.1)},${fmt(floor)} L${fmt(wx - ww * 0.2)},${fmt(floor)} Z" fill="${curtain}" opacity="0.95"/>`
  out += `<path d="M${fmt(wx + ww * 1.16)},${fmt(wy - h * 0.05)} L${fmt(wx + ww * 0.94)},${fmt(wy - h * 0.05)} Q${fmt(wx + ww * 0.98)},${fmt(wy + wh * 0.5)} ${fmt(wx + ww * 0.9)},${fmt(floor)} L${fmt(wx + ww * 1.2)},${fmt(floor)} Z" fill="${curtain}" opacity="0.95"/>`
  // Table lamp.
  const lx = c.portrait ? w * 0.16 : w * 0.84
  const ly = floor - h * 0.14
  out += glow(c, lx, ly, u * 0.55, p.sun, 0.42)
  out += rect(lx - u * 0.12, ly + h * 0.06, u * 0.24, h * 0.08, p.near)
  out += `<path d="M${fmt(lx - u * 0.045)},${fmt(ly - u * 0.05)} L${fmt(lx + u * 0.045)},${fmt(ly - u * 0.05)} L${fmt(lx + u * 0.07)},${fmt(ly + u * 0.02)} L${fmt(lx - u * 0.07)},${fmt(ly + u * 0.02)} Z" fill="${p.sun}"/>`
  out += rect(lx - u * 0.005, ly + u * 0.02, u * 0.01, h * 0.04, p.near)
  const figs = Math.max(1, c.figures)
  for (let i = 0; i < figs; i++) {
    const fx = wx + ww * (figs === 1 ? range(r, 0.3, 0.7) : 0.25 + i * 0.5)
    out += person(fx, h * 0.97, h * range(r, 0.6, 0.68) * (i ? 0.94 : 1), p.ink, { lean: i ? -1 : 1 })
  }
  return out
}

function harbor(c: Ctx): string {
  const { w, h, u, r, p } = c
  const quay = h * 0.68
  let out = skyRect(c)
  out += stars(c, 60, h * 0.4)
  const mx = w * range(r, 0.15, 0.4)
  out += glow(c, mx, h * 0.16, u * 0.2, p.sun, 0.3) + `<circle cx="${fmt(mx)}" cy="${fmt(h * 0.16)}" r="${fmt(u * 0.03)}" fill="${p.sun}"/>`
  const hills = ridge(c, h * 0.58, h * 0.2, { freq: 0.7 })
  out += `<path d="${hills.d}" fill="${p.far}"/>`
  for (let i = 0; i < 120; i++) {
    const x = r() * w
    const y = range(r, hills.yAt(x), quay)
    out += `<circle cx="${fmt(x)}" cy="${fmt(y)}" r="${fmt(u * range(r, 0.002, 0.004))}" fill="${p.glow}" opacity="${fmt(range(r, 0.4, 1))}"/>`
  }
  const cw = u * 0.08
  const ch = u * 0.032
  for (let x = w * 0.04; x < w * 0.66; x += cw * 1.05) {
    const stack = 1 + Math.floor(r() * 4)
    for (let j = 0; j < stack; j++) {
      const col = mix(pick(r, p.accent), p.near, 0.45)
      out += rect(x, quay - (j + 1) * ch, cw, ch * 0.94, col)
      for (let k = 1; k < 6; k++) out += rect(x + (cw * k) / 6, quay - (j + 1) * ch, u * 0.0015, ch * 0.94, p.ink, ' opacity="0.35"')
    }
  }
  const lamps: { x: number; color: string }[] = []
  for (let i = 0; i < 3; i++) {
    const cx = w * (0.18 + i * 0.27) + (r() - 0.5) * w * 0.05
    const ch2 = h * range(r, 0.26, 0.34)
    const top = quay - ch2
    out += `<g stroke="${p.mid}" stroke-width="${fmt(u * 0.008)}" fill="none" stroke-linejoin="round"><path d="M${fmt(cx - u * 0.05)},${fmt(quay)} L${fmt(cx - u * 0.02)},${fmt(top)} M${fmt(cx + u * 0.05)},${fmt(quay)} L${fmt(cx + u * 0.02)},${fmt(top)} M${fmt(cx - u * 0.12)},${fmt(top)} L${fmt(cx + u * 0.22)},${fmt(top)} M${fmt(cx - u * 0.035)},${fmt(top + ch2 * 0.4)} L${fmt(cx + u * 0.035)},${fmt(top + ch2 * 0.4)}"/></g>`
    out += `<circle cx="${fmt(cx + u * 0.22)}" cy="${fmt(top)}" r="${fmt(u * 0.006)}" fill="#FF5A4E"/>`
    lamps.push({ x: cx, color: p.glow })
    out += glow(c, cx, quay - ch2 * 0.4, u * 0.12, p.glow, 0.25)
  }
  out += rect(0, quay, w, h * 0.012, p.mid)
  out += rect(0, quay + h * 0.012, w, h - quay, linear(c, [[0, p.water[0]], [1, p.water[1]]]))
  out += reflections(c, lamps.concat([{ x: mx, color: p.sun }]), quay + h * 0.015, h)
  out += `<path d="M${fmt(w * 0.7)},${fmt(quay + h * 0.08)} L${fmt(w * 1.05)},${fmt(quay + h * 0.08)} L${fmt(w * 1.05)},${fmt(quay + h * 0.16)} L${fmt(w * 0.74)},${fmt(quay + h * 0.16)} Z" fill="${p.ink}"/>`
  out += rect(w * 0.8, quay + h * 0.04, w * 0.14, h * 0.04, p.ink)
  out += windowsGrid(c, w * 0.8, quay + h * 0.045, w * 0.14, h * 0.03, 0.6, u * 0.02)
  if (c.figures) for (let i = 0; i < c.figures; i++) out += person(w * (0.42 + i * 0.06), quay, u * 0.2, p.ink)
  return out
}

function street(c: Ctx): string {
  const { w, h, u, r, p } = c
  const ground = h * 0.7
  let out = skyRect(c, 0, ground)
  for (let layer = 0; layer < 2; layer++) {
    for (let x = -u * 0.05; x < w; ) {
      const bw = u * range(r, 0.14, 0.28)
      const bh = h * range(r, 0.25, 0.5) * (layer ? 0.8 : 1)
      const col = layer ? p.mid : p.far
      out += rect(x, ground - bh, bw, bh, col)
      out += windowsGrid(c, x + u * 0.01, ground - bh + u * 0.02, bw - u * 0.02, bh - u * 0.1, layer ? 0.3 : 0.18, u * 0.04)
      if (layer && r() < 0.35) out += rect(x + bw * 0.15, ground - h * 0.12, bw * 0.7, h * 0.05, pick(r, p.accent), ' opacity="0.85"')
      x += bw + u * range(r, 0, 0.02)
    }
  }
  out += rect(0, ground, w, h - ground, linear(c, [[0, p.water[0]], [1, p.water[1]]]))
  const lamps: { x: number; color: string }[] = []
  const lampXs = [w * range(r, 0.18, 0.3), w * range(r, 0.62, 0.78)]
  for (const lx of lampXs) {
    const top = ground - h * 0.32
    out += `<path d="M${fmt(lx)},${fmt(top + u * 0.02)} L${fmt(lx - u * 0.22)},${fmt(ground + h * 0.08)} L${fmt(lx + u * 0.22)},${fmt(ground + h * 0.08)} Z" fill="${p.glow}" opacity="0.12"/>`
    out += glow(c, lx, top, u * 0.18, p.glow, 0.6)
    out += rect(lx - u * 0.004, top, u * 0.008, ground - top + h * 0.05, p.ink)
    out += rect(lx - u * 0.018, top - u * 0.01, u * 0.036, u * 0.018, p.glow)
    lamps.push({ x: lx, color: p.glow })
  }
  out += reflections(c, lamps.concat([{ x: w * 0.45, color: p.accent[0] }]), ground + h * 0.06, h)
  // Rain.
  let rain = `<g stroke="#DDE6F5" stroke-width="${fmt(u * 0.0018)}" opacity="0.35">`
  for (let i = 0; i < 160; i++) {
    const x = r() * w * 1.1
    const y = r() * h
    const len = u * range(r, 0.02, 0.05)
    rain += `<line x1="${fmt(x)}" y1="${fmt(y)}" x2="${fmt(x - len * 0.25)}" y2="${fmt(y + len)}"/>`
  }
  out += rain + '</g>'
  const figs = Math.max(1, c.figures)
  for (let i = 0; i < figs; i++) {
    out += person(lampXs[i % 2] + u * 0.04 * (i ? -1 : 1), ground + h * 0.1, u * 0.34 * (i ? 0.92 : 1), p.ink, { umbrella: i ? p.ink : mix(p.accent[0], p.ink, 0.3) })
  }
  return out
}

function ridges(c: Ctx): string {
  const { w, h, u, r, p } = c
  const sunX = w * range(r, 0.2, 0.8)
  const sunY = h * range(r, 0.12, 0.25)
  let out = skyRect(c)
  out += glow(c, sunX, sunY, u * 0.45, p.sun, 0.5) + `<circle cx="${fmt(sunX)}" cy="${fmt(sunY)}" r="${fmt(u * 0.045)}" fill="${p.sun}"/>`
  out += clouds(c, 5, h * 0.1, h * 0.35, '#FFFFFF', 0.45)
  const layers = 5
  let road: Ridge | null = null
  for (let i = 0; i < layers; i++) {
    const t = i / (layers - 1)
    const base = h * (0.46 + t * 0.32)
    const col = mix(p.far, p.near, t)
    const rr = ridge(c, base, h * (0.24 - t * 0.12), { sharp: 0.7 - t * 0.6, freq: 1.2 - t * 0.4 })
    out += `<path d="${rr.d}" fill="${col}"/>`
    if (i < layers - 1) out += rect(0, base - h * 0.02, w, h * 0.05, p.sky[2], ` opacity="0.12" filter="${blur(c, u * 0.01)}"`)
    if (i === layers - 2) road = rr
  }
  if (road) {
    const y0 = h * 1.02
    const x0 = w * range(r, 0.25, 0.45)
    const x1 = w * range(r, 0.55, 0.8)
    const y1 = road.yAt(x1) + h * 0.04
    out += `<path d="M${fmt(x0)},${fmt(y0)} C${fmt(x0 + w * 0.3)},${fmt(h * 0.92)} ${fmt(x1 - w * 0.35)},${fmt(y1 + h * 0.06)} ${fmt(x1)},${fmt(y1)}" stroke="#EDE6D6" stroke-width="${fmt(u * 0.014)}" fill="none" stroke-linecap="round" opacity="0.85"/>`
    const bx = x1 - w * 0.06
    const by = y1 + h * 0.02
    out += `<g transform="translate(${fmt(bx)} ${fmt(by)}) rotate(-6)">`
    out += rect(-u * 0.045, -u * 0.03, u * 0.09, u * 0.03, p.accent[0], ` rx="${fmt(u * 0.004)}"`)
    out += rect(-u * 0.04, -u * 0.026, u * 0.08, u * 0.009, '#F6F1E3', ' opacity="0.9"')
    out += `<circle cx="${fmt(-u * 0.025)}" cy="0" r="${fmt(u * 0.006)}" fill="${p.ink}"/><circle cx="${fmt(u * 0.025)}" cy="0" r="${fmt(u * 0.006)}" fill="${p.ink}"/></g>`
  }
  if (c.figures) for (let i = 0; i < c.figures; i++) out += person(w * (0.12 + i * 0.05), h * 0.98, u * 0.3, p.ink)
  return out
}

function mirror(c: Ctx): string {
  const { w, h, u, r, p } = c
  const hz = h * (c.portrait ? 0.48 : 0.52)
  const lake = c.p === palettes['lake-day']
  let out = skyRect(c, 0, hz)
  const sunX = w * range(r, 0.25, 0.75)
  out += glow(c, sunX, hz * 0.45, u * 0.4, p.sun, 0.35)
  out += clouds(c, 6, hz * 0.2, hz * 0.8, '#FFFFFF', 0.5)
  const mtn = ridge(c, hz, h * 0.05, { sharp: 0.5, freq: 1.3, bottom: hz })
  out += `<path d="${mtn.d}" fill="${p.far}"/>`
  const refl = lake
    ? linear(c, [[0, p.water[0]], [1, p.water[1]]])
    : linear(c, [[0, p.sky[2]], [0.45, p.sky[1]], [1, p.sky[0]]])
  out += rect(0, hz, w, h - hz, refl)
  out += `<path d="${mtn.d}" fill="${p.far}" opacity="0.45" transform="translate(0 ${fmt(hz * 2)}) scale(1 -1)"/>`
  if (lake) {
    for (let i = 0; i < 70; i++) {
      const y = hz + Math.pow(r(), 1.6) * (h - hz)
      const len = u * range(r, 0.02, 0.12) * (1 + (y - hz) / h)
      out += rect(r() * w, y, len, u * 0.002, '#FFFFFF', ` opacity="${fmt(range(r, 0.1, 0.35))}"`)
    }
    for (let i = 0; i < 2; i++) {
      const bx = w * (0.3 + i * 0.35)
      const by = hz + (h - hz) * (0.3 + i * 0.25)
      const bl = u * (0.18 + i * 0.06)
      out += `<path d="M${fmt(bx - bl / 2)},${fmt(by - bl * 0.12)} Q${fmt(bx)},${fmt(by + bl * 0.16)} ${fmt(bx + bl / 2)},${fmt(by - bl * 0.12)} Q${fmt(bx)},${fmt(by + bl * 0.02)} ${fmt(bx - bl / 2)},${fmt(by - bl * 0.12)} Z" fill="${p.accent[0]}"/>`
      out += person(bx, by - bl * 0.02, bl * 0.55, p.ink)
    }
  } else {
    // Perspective lines of the salt crust.
    let lines = `<g stroke="#FFFFFF" stroke-width="${fmt(u * 0.002)}" opacity="0.14">`
    for (let k = 1; k < 10; k++) {
      const y = hz + (h - hz) * Math.pow(k / 10, 1.8)
      lines += `<line x1="0" y1="${fmt(y)}" x2="${fmt(w)}" y2="${fmt(y + (r() - 0.5) * u * 0.02)}"/>`
    }
    for (let k = -5; k <= 5; k++) {
      lines += `<line x1="${fmt(w / 2 + k * w * 0.04)}" y1="${fmt(hz)}" x2="${fmt(w / 2 + k * w * 0.5)}" y2="${fmt(h)}"/>`
    }
    out += lines + '</g>'
  }
  const figs = lake ? 0 : Math.max(1, c.figures)
  for (let i = 0; i < figs; i++) {
    const fx = w * (0.38 + i * 0.09) + (r() - 0.5) * w * 0.04
    const fh = u * range(r, 0.12, 0.16)
    out += person(fx, hz + u * 0.01, fh, p.ink)
    out += `<g opacity="0.35" transform="translate(0 ${fmt((hz + u * 0.01) * 2)}) scale(1 -1)">${person(fx, hz + u * 0.01, fh, p.ink)}</g>`
  }
  return out
}

function sea(c: Ctx): string {
  const { w, h, u, r, p } = c
  const hz = h * 0.56
  let out = skyRect(c, 0, hz + 2)
  const sunX = w * range(r, 0.3, 0.8)
  out += glow(c, sunX, hz * 0.6, u * 0.5, p.sun, 0.5)
  out += clouds(c, 4, hz * 0.2, hz * 0.7, '#FFFFFF', 0.4)
  for (let i = 0; i < 3; i++) {
    const isl = ridge(c, hz, h * (0.07 + i * 0.03), { freq: 0.5 + i * 0.3, bottom: hz + 1 })
    out += `<path d="${isl.d}" fill="${mix(p.far, p.mid, i * 0.4)}" opacity="${fmt(0.55 + i * 0.2)}"/>`
    out += rect(0, hz - h * 0.04, w, h * 0.05, p.sky[2], ` opacity="0.35" filter="${blur(c, u * 0.015)}"`)
  }
  out += rect(0, hz, w, h - hz, linear(c, [[0, p.water[0]], [1, p.water[1]]]))
  for (let i = 0; i < 60; i++) {
    const y = hz + Math.pow(r(), 1.4) * (h - hz)
    out += rect(r() * w, y, u * range(r, 0.02, 0.1), u * 0.0022, '#FFFFFF', ` opacity="${fmt(range(r, 0.1, 0.3))}"`)
  }
  out += reflections(c, [{ x: sunX, color: p.sun }], hz, h)
  const fx = w * range(r, 0.3, 0.55)
  const fy = hz + h * 0.06
  const fl = u * 0.42
  out += `<path d="M${fmt(fx - fl / 2)},${fmt(fy - fl * 0.08)} L${fmt(fx + fl / 2)},${fmt(fy - fl * 0.08)} L${fmt(fx + fl * 0.44)},${fmt(fy)} L${fmt(fx - fl * 0.46)},${fmt(fy)} Z" fill="${p.ink}"/>`
  out += rect(fx - fl * 0.3, fy - fl * 0.16, fl * 0.5, fl * 0.08, mix(p.ink, p.mid, 0.2))
  out += rect(fx - fl * 0.2, fy - fl * 0.22, fl * 0.24, fl * 0.06, mix(p.ink, p.mid, 0.3))
  out += rect(fx - fl * 0.08, fy - fl * 0.3, fl * 0.025, fl * 0.08, p.accent[0])
  out += windowsGrid(c, fx - fl * 0.28, fy - fl * 0.15, fl * 0.46, fl * 0.05, 0.75, fl * 0.04)
  out += `<path d="M${fmt(fx - fl / 2)},${fmt(fy + 2)} L${fmt(fx + fl / 2)},${fmt(fy + 2)} L${fmt(fx + fl * 0.4)},${fmt(fy + fl * 0.06)} L${fmt(fx - fl * 0.4)},${fmt(fy + fl * 0.06)} Z" fill="${p.ink}" opacity="0.25"/>`
  let gulls = `<g stroke="${p.ink}" stroke-width="${fmt(u * 0.004)}" fill="none" stroke-linecap="round">`
  for (let i = 0; i < 5; i++) {
    const gx = r() * w
    const gy = range(r, 0.15, 0.4) * h
    const gs = u * range(r, 0.012, 0.025)
    gulls += `<path d="M${fmt(gx - gs)},${fmt(gy)} Q${fmt(gx - gs / 2)},${fmt(gy - gs * 0.6)} ${fmt(gx)},${fmt(gy)} Q${fmt(gx + gs / 2)},${fmt(gy - gs * 0.6)} ${fmt(gx + gs)},${fmt(gy)}"/>`
  }
  out += gulls + '</g>'
  if (c.figures) {
    out += rect(0, h * 0.88, w, h * 0.12, p.ink)
    out += rect(w * 0.08, h * 0.8, u * 0.025, h * 0.1, p.ink)
    for (let i = 0; i < c.figures; i++) out += person(w * (0.7 + i * 0.07), h * 0.88, u * 0.32, p.ink)
  }
  return out
}

function table(c: Ctx): string {
  const { w, h, u, r, p } = c
  let out = ''
  const plank = u * 0.16
  for (let x = 0, i = 0; x < w; x += plank, i++) {
    const col = mix(p.sky[i % 3], p.sky[(i + 1) % 3], r() * 0.5)
    out += rect(x, 0, plank, h, col)
    out += rect(x, 0, u * 0.003, h, p.ink, ' opacity="0.35"')
    for (let k = 0; k < 4; k++) {
      const gx = x + range(r, 0.15, 0.85) * plank
      out += `<path d="M${fmt(gx)},0 Q${fmt(gx + u * 0.02)},${fmt(h / 2)} ${fmt(gx - u * 0.01)},${fmt(h)}" stroke="${p.ink}" stroke-width="${fmt(u * 0.0015)}" fill="none" opacity="0.12"/>`
    }
  }
  // Cloth.
  const cx0 = c.portrait ? w * 0.05 : w * 0.02
  const cy0 = c.portrait ? h * 0.72 : h * 0.6
  out += `<g transform="rotate(-12 ${fmt(cx0)} ${fmt(cy0)})">${rect(cx0, cy0, u * 0.5, u * 0.42, p.far)}`
  for (let k = 0; k < 6; k++) out += rect(cx0, cy0 + k * u * 0.07 + u * 0.02, u * 0.5, u * 0.012, p.accent[2], ' opacity="0.8"')
  out += '</g>'
  const bx = w * (c.portrait ? 0.5 : range(r, 0.46, 0.56))
  const by = h * (c.portrait ? 0.45 : 0.5)
  const R = u * (c.portrait ? 0.36 : 0.33)
  out += `<circle cx="${fmt(bx + R * 0.08)}" cy="${fmt(by + R * 0.1)}" r="${fmt(R * 1.02)}" fill="${p.ink}" opacity="0.35" filter="${blur(c, u * 0.02)}"/>`
  out += `<circle cx="${fmt(bx)}" cy="${fmt(by)}" r="${fmt(R)}" fill="${p.mid}"/>`
  out += `<circle cx="${fmt(bx)}" cy="${fmt(by)}" r="${fmt(R * 0.9)}" fill="${mix(p.mid, '#FFFFFF', 0.15)}"/>`
  out += `<circle cx="${fmt(bx)}" cy="${fmt(by)}" r="${fmt(R * 0.82)}" fill="${radial(c, [[0, p.water[0]], [1, p.water[1]]], bx - R * 0.2, by - R * 0.2, R)}"/>`
  for (let i = 0; i < 26; i++) {
    const a = r() * Math.PI * 2
    const d = Math.sqrt(r()) * R * 0.7
    const x = bx + Math.cos(a) * d
    const y = by + Math.sin(a) * d
    const kind = r()
    if (kind < 0.35) {
      out += `<ellipse cx="${fmt(x)}" cy="${fmt(y)}" rx="${fmt(u * 0.022)}" ry="${fmt(u * 0.009)}" fill="${pick(r, [p.accent[1], p.accent[5] ?? p.accent[1]])}" transform="rotate(${fmt(r() * 180)} ${fmt(x)} ${fmt(y)})"/>`
    } else if (kind < 0.6) {
      out += rect(x - u * 0.02, y - u * 0.014, u * 0.04, u * 0.028, p.accent[0], ` rx="${fmt(u * 0.008)}" transform="rotate(${fmt(r() * 180)} ${fmt(x)} ${fmt(y)})"`)
    } else if (kind < 0.8) {
      out += `<circle cx="${fmt(x)}" cy="${fmt(y)}" r="${fmt(u * 0.013)}" fill="none" stroke="${p.accent[2]}" stroke-width="${fmt(u * 0.006)}"/>`
    } else {
      out += `<circle cx="${fmt(x)}" cy="${fmt(y)}" r="${fmt(u * 0.008)}" fill="${p.glow}" opacity="0.7"/>`
    }
  }
  out += glow(c, bx - R * 0.35, by - R * 0.35, R * 0.5, '#FFFFFF', 0.25)
  // Side bowls.
  const sides = c.portrait
    ? [[0.2, 0.14], [0.78, 0.17], [0.8, 0.8]]
    : [[0.16, 0.22], [0.84, 0.26], [0.86, 0.78]]
  sides.forEach(([sx, sy], i) => {
    const x = w * sx
    const y = h * sy
    const sr = u * (0.1 + (i % 2) * 0.02)
    out += `<circle cx="${fmt(x + sr * 0.1)}" cy="${fmt(y + sr * 0.12)}" r="${fmt(sr)}" fill="${p.ink}" opacity="0.3" filter="${blur(c, u * 0.012)}"/>`
    out += `<circle cx="${fmt(x)}" cy="${fmt(y)}" r="${fmt(sr)}" fill="${p.accent[3]}"/>`
    if (i === 0) {
      for (let k = 0; k < 3; k++) {
        const lx = x + (k - 1) * sr * 0.5
        out += `<circle cx="${fmt(lx)}" cy="${fmt(y)}" r="${fmt(sr * 0.32)}" fill="#8DBF4A"/><circle cx="${fmt(lx)}" cy="${fmt(y)}" r="${fmt(sr * 0.26)}" fill="#D8EBA0"/>`
      }
    } else if (i === 1) {
      for (let k = 0; k < 5; k++) {
        const a = (k / 5) * Math.PI * 2
        out += `<ellipse cx="${fmt(x + Math.cos(a) * sr * 0.4)}" cy="${fmt(y + Math.sin(a) * sr * 0.4)}" rx="${fmt(sr * 0.32)}" ry="${fmt(sr * 0.1)}" fill="${p.accent[2]}" transform="rotate(${fmt((a * 180) / Math.PI)} ${fmt(x + Math.cos(a) * sr * 0.4)} ${fmt(y + Math.sin(a) * sr * 0.4)})"/>`
      }
    } else {
      for (let k = 0; k < 14; k++) out += `<circle cx="${fmt(x + (r() - 0.5) * sr * 1.2)}" cy="${fmt(y + (r() - 0.5) * sr * 1.2)}" r="${fmt(sr * 0.12)}" fill="${p.accent[1]}"/>`
    }
  })
  // Wooden spoon.
  const sx = c.portrait ? w * 0.12 : w * 0.24
  const sy = c.portrait ? h * 0.58 : h * 0.82
  out += `<g transform="rotate(-30 ${fmt(sx)} ${fmt(sy)})"><rect x="${fmt(sx)}" y="${fmt(sy)}" width="${fmt(u * 0.32)}" height="${fmt(u * 0.022)}" rx="${fmt(u * 0.011)}" fill="${p.near}"/><ellipse cx="${fmt(sx + u * 0.36)}" cy="${fmt(sy + u * 0.011)}" rx="${fmt(u * 0.06)}" ry="${fmt(u * 0.04)}" fill="${p.near}"/></g>`
  // Steam.
  const sb = blur(c, u * 0.012)
  for (let k = 0; k < 3; k++) {
    const x = bx + (k - 1) * R * 0.35
    out += `<path d="M${fmt(x)},${fmt(by)} C${fmt(x - u * 0.06)},${fmt(by - R * 0.4)} ${fmt(x + u * 0.06)},${fmt(by - R * 0.7)} ${fmt(x)},${fmt(by - R * 1.1)}" stroke="#FFFFFF" stroke-width="${fmt(u * 0.025)}" fill="none" opacity="0.18" filter="${sb}"/>`
  }
  if (c.figures) {
    // A hand reaching in from the edge.
    const hx = c.portrait ? w * 0.95 : w * 0.97
    const hy = c.portrait ? h * 0.62 : h * 0.58
    out += `<path d="M${fmt(hx + u * 0.2)},${fmt(hy - u * 0.05)} L${fmt(hx - u * 0.12)},${fmt(hy - u * 0.04)} Q${fmt(hx - u * 0.17)},${fmt(hy)} ${fmt(hx - u * 0.12)},${fmt(hy + u * 0.04)} L${fmt(hx + u * 0.2)},${fmt(hy + u * 0.06)} Z" fill="#C68B59"/>`
  }
  return out
}

function market(c: Ctx): string {
  const { w, h, u, r, p } = c
  let out = skyRect(c)
  out += stars(c, 25, h * 0.25)
  for (let x = 0; x < w; ) {
    const bw = u * range(r, 0.12, 0.25)
    const bh = h * range(r, 0.2, 0.42)
    out += rect(x, h * 0.55 - bh, bw, bh, p.far)
    out += windowsGrid(c, x, h * 0.55 - bh, bw, bh, 0.15, u * 0.035)
    x += bw
  }
  const stalls = c.portrait ? 2 : 4
  const sw = w / stalls
  for (let i = 0; i < stalls; i++) {
    const x = i * sw + sw * 0.04
    const top = h * range(r, 0.42, 0.5)
    const aw = sw * 0.92
    const ah = h * 0.07
    out += rect(x, top + ah, aw, h * 0.32, mix(p.mid, p.glow, 0.18))
    out += glow(c, x + aw / 2, top + ah + h * 0.08, aw * 0.6, p.glow, 0.5)
    const colors = [pick(r, p.accent), '#F6F1E3']
    const stripes = 8
    for (let k = 0; k < stripes; k++) {
      out += rect(x + (aw / stripes) * k, top, aw / stripes, ah, colors[k % 2])
      out += `<circle cx="${fmt(x + (aw / stripes) * (k + 0.5))}" cy="${fmt(top + ah)}" r="${fmt(aw / stripes / 2)}" fill="${colors[k % 2]}"/>`
    }
    const counter = top + ah + h * 0.18
    out += rect(x, counter, aw, h * 0.03, p.near)
    for (let k = 0; k < 40; k++) {
      const px = x + range(r, 0.05, 0.95) * aw
      const py = counter - Math.pow(r(), 0.8) * h * 0.06
      out += `<circle cx="${fmt(px)}" cy="${fmt(py)}" r="${fmt(u * range(r, 0.012, 0.022))}" fill="${pick(r, p.accent)}"/>`
    }
  }
  for (let line = 0; line < 3; line++) {
    const y1 = h * (0.12 + line * 0.1)
    const y2 = h * (0.16 + line * 0.08)
    const sag = h * 0.08
    out += `<path d="M0,${fmt(y1)} Q${fmt(w / 2)},${fmt((y1 + y2) / 2 + sag * 2)} ${fmt(w)},${fmt(y2)}" stroke="${p.ink}" stroke-width="${fmt(u * 0.003)}" fill="none"/>`
    for (let k = 1; k < 18; k++) {
      const t = k / 18
      const x = w * t
      const y = (1 - t) * (1 - t) * y1 + 2 * (1 - t) * t * ((y1 + y2) / 2 + sag * 2) + t * t * y2
      out += glow(c, x, y + u * 0.01, u * 0.035, p.glow, 0.5) + `<circle cx="${fmt(x)}" cy="${fmt(y + u * 0.01)}" r="${fmt(u * 0.007)}" fill="${p.sun}"/>`
    }
  }
  for (let i = 0; i < 14; i++) {
    const x = r() * w
    const H = u * range(r, 0.3, 0.42)
    out += person(x, h * 1.12, H, p.ink)
  }
  return out
}

function cosmos(c: Ctx): string {
  const { w, h, u, r, p } = c
  let out = rect(0, 0, w, h, linear(c, [[0, p.sky[0]], [0.6, p.sky[1]], [1, p.sky[2]]]))
  out += stars(c, 160, h)
  const px = w * (c.portrait ? 0.55 : 0.6)
  const py = h * (c.portrait ? 0.36 : 0.42)
  const R = u * 0.26
  const pclip = id(c, 'pc')
  c.defs.push(`<clipPath id="${pclip}"><circle cx="${fmt(px)}" cy="${fmt(py)}" r="${fmt(R)}"/></clipPath>`)
  out += `<ellipse cx="${fmt(px)}" cy="${fmt(py)}" rx="${fmt(R * 1.8)}" ry="${fmt(R * 0.42)}" fill="none" stroke="${p.accent[0]}" stroke-width="${fmt(u * 0.012)}" opacity="0.6" transform="rotate(-16 ${fmt(px)} ${fmt(py)})"/>`
  out += `<circle cx="${fmt(px + u * 0.02)}" cy="${fmt(py + u * 0.025)}" r="${fmt(R)}" fill="${p.ink}" opacity="0.5"/>`
  out += `<g clip-path="url(#${pclip})"><circle cx="${fmt(px)}" cy="${fmt(py)}" r="${fmt(R)}" fill="${p.far}"/>`
  for (let k = 0; k < 6; k++) out += rect(px - R, py - R + k * R * 0.36 + R * 0.1, R * 2, R * range(r, 0.08, 0.18), pick(r, p.accent), ' opacity="0.85"')
  out += `<circle cx="${fmt(px + R * 0.45)}" cy="${fmt(py + R * 0.3)}" r="${fmt(R * 1.05)}" fill="${p.ink}" opacity="0.28"/></g>`
  out += `<path d="M${fmt(px - R * 1.8)},${fmt(py + R * 0.5)} A${fmt(R * 1.8)},${fmt(R * 0.42)} -16 0 0 ${fmt(px + R * 1.75)},${fmt(py - R * 0.5)}" fill="none" stroke="${p.accent[0]}" stroke-width="${fmt(u * 0.012)}" opacity="0.9"/>`
  for (let k = 0; k < 3; k++) {
    out += `<ellipse cx="${fmt(w * 0.5)}" cy="${fmt(h * 0.5)}" rx="${fmt(w * (0.32 + k * 0.12))}" ry="${fmt(h * (0.18 + k * 0.08))}" fill="none" stroke="${p.accent[0]}" stroke-dasharray="${fmt(u * 0.01)} ${fmt(u * 0.02)}" stroke-width="${fmt(u * 0.002)}" opacity="0.35"/>`
  }
  for (let k = 0; k < 4; k++) {
    const sx = r() * w
    const sy = r() * h * 0.7
    const s = u * range(r, 0.025, 0.045)
    out += `<g transform="rotate(${fmt(r() * 60 - 30)} ${fmt(sx)} ${fmt(sy)})">${rect(sx - s * 0.4, sy - s * 0.4, s * 0.8, s * 0.8, p.accent[0])}${rect(sx - s * 1.9, sy - s * 0.25, s * 1.3, s * 0.5, p.accent[4])}${rect(sx + s * 0.6, sy - s * 0.25, s * 1.3, s * 0.5, p.accent[4])}<line x1="${fmt(sx)}" y1="${fmt(sy - s * 0.4)}" x2="${fmt(sx)}" y2="${fmt(sy - s)}" stroke="${p.accent[0]}" stroke-width="${fmt(u * 0.003)}"/></g>`
  }
  const hill = ridge(c, h * 0.9, h * 0.06, { freq: 0.5 })
  out += `<path d="${hill.d}" fill="${p.ink}"/>`
  out += `<path d="${hill.d}" fill="none" stroke="${p.accent[0]}" stroke-width="${fmt(u * 0.003)}" opacity="0.5"/>`
  const figs = Math.max(1, c.figures)
  for (let i = 0; i < figs; i++) {
    const fx = w * (0.22 + i * 0.06)
    out += person(fx, hill.yAt(fx) + u * 0.01, u * (0.16 - i * 0.03), p.ink)
  }
  return out
}

function bloom(c: Ctx): string {
  const { w, h, u, r, p } = c
  let out = rect(0, 0, w, h, linear(c, [[0, p.sky[0]], [0.55, p.sky[1]], [1, p.sky[2]]]))
  const blooms = c.portrait ? 3 : 4
  for (let i = 0; i < blooms; i++) {
    const bx = w * ((i + 0.5) / blooms) + (r() - 0.5) * w * 0.08
    const by = h * range(r, 0.3, 0.6)
    const size = u * range(r, 0.12, 0.22) * (i === 1 ? 1.4 : 1)
    out += `<path d="M${fmt(bx)},${fmt(by)} C${fmt(bx + size * 0.4)},${fmt(by + h * 0.2)} ${fmt(bx - size * 0.4)},${fmt(by + h * 0.3)} ${fmt(bx)},${fmt(h)}" stroke="${p.far}" stroke-width="${fmt(u * 0.012)}" fill="none"/>`
    out += `<ellipse cx="${fmt(bx + size * 0.4)}" cy="${fmt(by + h * 0.25)}" rx="${fmt(size * 0.4)}" ry="${fmt(size * 0.12)}" fill="${mix(p.far, p.sun, 0.25)}" transform="rotate(-30 ${fmt(bx + size * 0.4)} ${fmt(by + h * 0.25)})"/>`
    out += glow(c, bx, by, size * 2.2, pick(r, p.accent), 0.35)
    const petals = 6 + Math.floor(r() * 5)
    const col = pick(r, p.accent)
    const pf = linear(c, [[0, mix(col, '#FFFFFF', 0.35)], [1, mix(col, p.ink, 0.25)]])
    for (let k = 0; k < petals; k++) {
      const a = (k / petals) * 360
      out += `<ellipse cx="${fmt(bx)}" cy="${fmt(by - size * 0.55)}" rx="${fmt(size * 0.22)}" ry="${fmt(size * 0.55)}" fill="${pf}" opacity="0.92" transform="rotate(${fmt(a)} ${fmt(bx)} ${fmt(by)})"/>`
    }
    out += `<circle cx="${fmt(bx)}" cy="${fmt(by)}" r="${fmt(size * 0.22)}" fill="${p.sun}"/>`
    out += `<circle cx="${fmt(bx)}" cy="${fmt(by)}" r="${fmt(size * 0.12)}" fill="${p.ink}" opacity="0.4"/>`
  }
  let lines = `<g fill="#000000" opacity="0.18">`
  for (let y = 0; y < h; y += u * 0.008) lines += rect(0, y, w, u * 0.003, '#000000')
  out += lines + '</g>'
  return out
}

function rooftop(c: Ctx): string {
  const { w, h, u, r, p } = c
  const roof = h * 0.74
  let out = skyRect(c)
  const sunX = w * range(r, 0.55, 0.85)
  out += glow(c, sunX, h * 0.45, u * 0.5, p.sun, 0.5) + `<circle cx="${fmt(sunX)}" cy="${fmt(h * 0.45)}" r="${fmt(u * 0.06)}" fill="${p.sun}"/>`
  for (let layer = 0; layer < 2; layer++) {
    for (let x = -u * 0.05; x < w; ) {
      const bw = u * range(r, 0.08, 0.2)
      const bh = h * range(r, 0.15, 0.4) * (layer ? 0.7 : 1)
      out += rect(x, roof - bh, bw, bh, layer ? p.mid : p.far)
      out += windowsGrid(c, x, roof - bh, bw, bh, layer ? 0.3 : 0.12, u * 0.03)
      x += bw
    }
  }
  out += rect(0, roof, w, h - roof, p.near)
  out += rect(0, roof, w, u * 0.012, mix(p.near, p.sun, 0.25))
  const tx = w * (c.portrait ? 0.72 : 0.8)
  out += rect(tx - u * 0.08, roof - h * 0.32, u * 0.16, h * 0.16, p.near)
  out += `<ellipse cx="${fmt(tx)}" cy="${fmt(roof - h * 0.32)}" rx="${fmt(u * 0.08)}" ry="${fmt(u * 0.02)}" fill="${mix(p.near, p.sun, 0.2)}"/>`
  out += `<path d="M${fmt(tx - u * 0.07)},${fmt(roof - h * 0.16)} L${fmt(tx - u * 0.09)},${fmt(roof)} M${fmt(tx + u * 0.07)},${fmt(roof - h * 0.16)} L${fmt(tx + u * 0.09)},${fmt(roof)}" stroke="${p.near}" stroke-width="${fmt(u * 0.008)}"/>`
  const ly = roof - h * 0.2
  out += `<path d="M0,${fmt(ly)} Q${fmt(w * 0.3)},${fmt(ly + h * 0.04)} ${fmt(w * 0.6)},${fmt(ly - h * 0.02)}" stroke="${p.ink}" stroke-width="${fmt(u * 0.003)}" fill="none"/>`
  for (let k = 0; k < 6; k++) {
    const x = w * (0.05 + k * 0.09)
    out += rect(x, ly + h * 0.012, u * range(r, 0.04, 0.07), u * range(r, 0.06, 0.1), pick(r, p.accent), ' opacity="0.9"')
  }
  const figs = Math.max(1, c.figures)
  for (let i = 0; i < figs; i++) out += person(w * (0.36 + i * 0.07), roof + h * 0.02, u * 0.36 * (i ? 0.94 : 1), p.ink, { lean: i ? -1 : 1 })
  return out
}

const scenes: Record<SceneName, (c: Ctx) => string> = {
  hillside,
  interior,
  harbor,
  street,
  ridges,
  mirror,
  sea,
  table,
  market,
  cosmos,
  bloom,
  rooftop,
}

export interface RenderOptions {
  grain?: boolean
  /** Prefix for SVG ids; required only when several SVGs are inlined in one document. */
  uid?: string
}

export function renderArt(spec: ArtSpec, w: number, h: number, opts: RenderOptions = {}): string {
  const variant = spec.variant ?? 0
  const c: Ctx = {
    w,
    h,
    u: Math.min(w, h),
    portrait: h > w,
    r: mulberry32(spec.seed * 7919 + variant * 104729 + 17),
    p: palettes[spec.palette],
    defs: [],
    uid: opts.uid ?? 'a',
    next: 0,
    figures: spec.figures ?? 0,
  }
  const body = scenes[spec.scene](c)
  const vig = radial(c, [[0, '#000000', 0], [0.62, '#000000', 0], [1, '#000000', 0.5]], w / 2, h / 2, Math.hypot(w, h) / 2)
  let overlay = rect(0, 0, w, h, vig)
  if (opts.grain !== false) {
    const gid = id(c, 'g')
    c.defs.push(
      `<filter id="${gid}" x="0" y="0" width="100%" height="100%"><feTurbulence type="fractalNoise" baseFrequency="${fmt(900 / c.u)}" numOctaves="2" seed="${spec.seed}" stitchTiles="stitch"/><feColorMatrix type="saturate" values="0"/><feComponentTransfer><feFuncA type="table" tableValues="0 0.5"/></feComponentTransfer></filter>`,
    )
    overlay += `<rect width="${w}" height="${h}" filter="url(#${gid})" opacity="0.32" style="mix-blend-mode:overlay"/>`
  }
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${w} ${h}" width="${w}" height="${h}" preserveAspectRatio="xMidYMid slice"><defs>${c.defs.join('')}</defs>${body}${overlay}</svg>`
}

const cache = new Map<string, string>()

/** Data URI for use in <img> elements, memoized by spec and size. */
export function artUri(spec: ArtSpec, w: number, h: number): string {
  const key = `${spec.scene}|${spec.palette}|${spec.seed}|${spec.figures ?? 0}|${spec.variant ?? 0}|${w}x${h}`
  let uri = cache.get(key)
  if (!uri) {
    uri = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(renderArt(spec, w, h))}`
    cache.set(key, uri)
  }
  return uri
}

/** Neutral Lumio pattern used when a title's own artwork must not be disclosed. */
export function neutralUri(w: number, h: number, dark: boolean): string {
  const bg = dark ? '#121317' : '#E9E4DA'
  const fg = dark ? '#1C1E24' : '#DDD6C8'
  let rings = ''
  for (let k = 1; k < 9; k++) rings += `<circle cx="${w * 0.7}" cy="${h * 0.4}" r="${k * Math.min(w, h) * 0.12}" fill="none" stroke="${fg}" stroke-width="${Math.min(w, h) * 0.02}"/>`
  return `data:image/svg+xml;charset=utf-8,${encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${w} ${h}"><rect width="${w}" height="${h}" fill="${bg}"/>${rings}</svg>`)}`
}
