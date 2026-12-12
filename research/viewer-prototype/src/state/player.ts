import { reactive } from 'vue'
import { api } from '@/data'
import { newViewingId } from '@/domain/commerce'
import type { VideoId } from '@/domain/types'

/**
 * Playback sessions live outside components so a layout change (rotation, resize)
 * can unmount one player and mount another without losing position, viewing ID or
 * remaining preview time.
 */
export interface Session {
  videoId: VideoId
  /** Position in the full title. */
  position: number
  /** Position inside the separately authorized preview asset. */
  previewPosition: number
  /** Viewing identity for the current kind of playback. Preview and paid views are counted separately. */
  viewingId?: string
  viewingKind?: 'full' | 'preview'
  /** The viewer's last intent; restored after a remount. */
  wantsPlay: boolean
}

const STORAGE_KEY = 'lumio-prototype-sessions-v1'
const stored = (() => {
  try {
    return JSON.parse(sessionStorage.getItem(STORAGE_KEY) ?? '{}') as Record<string, Session>
  } catch {
    return {}
  }
})()

const sessions = reactive<Record<string, Session>>(stored)
let saveTimer: number | undefined
export function persistSessions() {
  clearTimeout(saveTimer)
  saveTimer = window.setTimeout(() => sessionStorage.setItem(STORAGE_KEY, JSON.stringify(sessions)), 250)
}

export function sessionFor(videoId: VideoId): Session {
  const key = `${api.activeAccountId()}:${videoId}`
  if (!sessions[key]) {
    const p = api.snapshot().progress[videoId]
    const v = api.video(videoId)
    const resumeAt = p && !p.completed && v && p.position < v.durationSec - 3 ? p.position : 0
    sessions[key] = { videoId, position: resumeAt, previewPosition: 0, wantsPlay: true }
  }
  return sessions[key]
}

export function beginViewing(s: Session, kind: 'full' | 'preview') {
  if (s.viewingKind !== kind || !s.viewingId) {
    s.viewingId = newViewingId()
    s.viewingKind = kind
    persistSessions()
  }
}

export function resetSessions() {
  for (const k of Object.keys(sessions)) delete sessions[k]
  sessionStorage.removeItem(STORAGE_KEY)
}

/** The single active player. Only one item plays at a time anywhere in the app. */
export const player = reactive({
  videoId: undefined as VideoId | undefined,
  kind: undefined as 'full' | 'preview' | undefined,
  time: 0,
  duration: 0,
  playing: false,
  waiting: false,
  simulated: false,
  previewEnded: false,
  ended: false,
  autoplayBlocked: false,
})

interface Driver {
  play(): void
  pause(): void
  seek(t: number): void
}
let driver: { owner: symbol; impl: Driver } | null = null

export function registerDriver(owner: symbol, impl: Driver) {
  if (driver && driver.owner !== owner) driver.impl.pause()
  driver = { owner, impl }
}
export function releaseDriver(owner: symbol) {
  if (driver?.owner === owner) driver = null
}

export const controls = {
  play: () => driver?.impl.play(),
  pause: () => driver?.impl.pause(),
  toggle: () => (player.playing ? driver?.impl.pause() : driver?.impl.play()),
  seek: (t: number) => driver?.impl.seek(t),
  skip: (d: number) => driver?.impl.seek(player.time + d),
}
