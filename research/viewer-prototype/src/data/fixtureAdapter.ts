import { reactive } from 'vue'
import { canPlayFull, decideAccess, isAvailableIn, resumeEpisode } from '@/domain/access'
import { confirmPurchase, type Wallet } from '@/domain/commerce'
import type { AccessDecision, AccountId, CreatorId, Progress, VideoId } from '@/domain/types'
import { accounts, creators, editorialOrder, offers, seedFor, series, videos, type AccountSeed } from './fixtures'
import { EligibilityUnavailableError, type AccountSnapshot, type CatalogQuery, type ViewerAdapter, type Work } from './adapter'

const STORAGE_KEY = 'lumio-prototype-v1'

type FaultMode = 'once' | 'always'

interface AccountState extends AccountSeed, Wallet {}

interface ServerState {
  active: AccountId
  byAccount: Record<AccountId, AccountState>
  /** Simulated eligibility outages, keyed by video ID. */
  faults: Record<VideoId, FaultMode>
  /** `${account}:${video}` pairs whose single injected failure was already served. */
  faultsServed: string[]
}

export interface FixtureOptions {
  latencyMs?: number
  storage?: Pick<Storage, 'getItem' | 'setItem' | 'removeItem'> | null
  now?: () => number
  faults?: Record<VideoId, FaultMode>
}

const DEFAULT_FAULTS: Record<VideoId, FaultMode> = { vid_ferry: 'once' }

function fresh(now: number, faults: Record<VideoId, FaultMode>): ServerState {
  const byAccount: Record<AccountId, AccountState> = {}
  for (const a of accounts) byAccount[a.id] = { ...seedFor(a.id, now), ledger: [], confirmations: {} }
  return { active: 'ana', byAccount, faults: { ...faults }, faultsServed: [] }
}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms))

export function createFixtureAdapter(opts: FixtureOptions = {}): ViewerAdapter {
  const latency = opts.latencyMs ?? 380
  const storage = opts.storage === undefined ? (typeof sessionStorage === 'undefined' ? null : sessionStorage) : opts.storage
  const now = opts.now ?? (() => Date.now())

  let initial: ServerState | null = null
  try {
    const raw = storage?.getItem(STORAGE_KEY)
    if (raw) initial = JSON.parse(raw) as ServerState
  } catch {
    initial = null
  }
  const state = reactive<ServerState>(initial ?? fresh(now(), opts.faults ?? DEFAULT_FAULTS))
  if (opts.faults) {
    Object.assign(state.faults, opts.faults)
    // A fault requested in the URL should fire again even if an earlier one was already served.
    state.faultsServed = state.faultsServed.filter((k) => !(k.split(':')[1] in opts.faults!))
  }

  const persist = () => storage?.setItem(STORAGE_KEY, JSON.stringify(state))
  const current = () => state.byAccount[state.active]
  const account = () => accounts.find((a) => a.id === state.active)!
  const video = (id: VideoId) => videos.find((v) => v.id === id)
  const seriesById = (id: string) => series.find((s) => s.id === id)

  const decide = (videoId: VideoId): AccessDecision => {
    const v = video(videoId)
    if (!v) return { state: 'restricted', disclose: false }
    return decideAccess({ account: account(), video: v, grants: current().grants, offers, now: now() })
  }

  const visible = (id: VideoId) => {
    const v = video(id)
    return !!v && isAvailableIn(v, account().region)
  }

  const toWork = (entry: (typeof editorialOrder)[number]): Work | null => {
    if (entry.kind === 'video') {
      const v = video(entry.id)
      return v && visible(v.id) ? { kind: 'video', video: v } : null
    }
    const s = seriesById(entry.id)
    if (!s) return null
    const episode = video(resumeEpisode(s, current().progress))!
    return { kind: 'series', series: s, episode }
  }

  const matches = (w: Work, q: CatalogQuery) => {
    const cat = q.category && q.category !== 'all' ? q.category : undefined
    const base = w.kind === 'video' ? w.video : w.series
    if (cat === 'series' && w.kind !== 'series') return false
    if (cat === 'free') {
      if (w.kind === 'video' ? w.video.pricing !== 'free' : !w.series.episodeIds.every((id) => video(id)?.pricing === 'free')) return false
    } else if (cat && cat !== 'series' && base.category !== cat) return false
    const text = q.text?.trim().toLowerCase()
    if (!text) return true
    const creator = creators.find((c) => c.id === base.creatorId)
    const haystack = [
      base.title,
      creator?.name ?? '',
      base.category,
      w.kind === 'video' ? w.video.description : w.series.synopsis,
      ...(w.kind === 'series' ? w.series.episodeIds.map((id) => video(id)?.title ?? '') : []),
    ]
      .join(' ')
      .toLowerCase()
    return text.split(/\s+/).every((t) => haystack.includes(t))
  }

  const api: ViewerAdapter = {
    accounts: () => accounts,
    activeAccountId: () => state.active,
    snapshot(): AccountSnapshot {
      const s = current()
      return { account: account(), points: s.points, grants: s.grants, ledger: s.ledger, progress: s.progress, follows: s.follows, saved: s.saved, liked: s.liked }
    },
    creator: (id) => creators.find((c) => c.id === id),
    video(id) {
      const v = video(id)
      if (!v || isAvailableIn(v, account().region) || v.disclosure === 'public') return v
      // Withheld at the boundary, as a server would omit it from page props.
      return { ...v, title: 'Unavailable title', description: '', durationSec: 0, views: 0, likes: 0, seriesId: undefined, offerIds: [], redacted: true }
    },
    series: seriesById,
    offer: (id) => offers.find((o) => o.id === id),
    works(query = {}) {
      return editorialOrder.map(toWork).filter((w): w is Work => !!w && matches(w, query))
    },
    worksByCreator(id: CreatorId) {
      const order = editorialOrder.map(toWork).filter((w): w is Work => !!w)
      return order.filter((w) => (w.kind === 'video' ? w.video.creatorId : w.series.creatorId) === id)
    },
    continueWatching() {
      const s = current()
      const latestBySeries = new Map<string, { id: VideoId; p: Progress }>()
      const items: { id: VideoId; p: Progress }[] = []
      for (const [id, p] of Object.entries(s.progress)) {
        if (p.completed) continue
        const v = video(id)
        if (!v) continue
        if (v.seriesId) {
          const prev = latestBySeries.get(v.seriesId)
          if (!prev || prev.p.updatedAt < p.updatedAt) latestBySeries.set(v.seriesId, { id, p })
        } else items.push({ id, p })
      }
      return [...items, ...latestBySeries.values()]
        .sort((a, b) => b.p.updatedAt - a.p.updatedAt)
        .map(({ id, p }) => {
          const v = video(id)!
          if (!isAvailableIn(v, account().region) && v.disclosure === 'hidden-when-restricted') {
            // Hash-free opaque key: the UI must not learn which title this was.
            return { kind: 'redacted' as const, key: `redacted-${p.updatedAt}`, progress: { ...p, position: 0 } }
          }
          return { kind: 'visible' as const, video: v, progress: p }
        })
    },
    async checkEligibility(videoId) {
      await sleep(latency)
      const mode = state.faults[videoId]
      const key = `${state.active}:${videoId}`
      if (mode === 'always' || (mode === 'once' && !state.faultsServed.includes(key))) {
        if (mode === 'once') state.faultsServed.push(key)
        persist()
        throw new EligibilityUnavailableError()
      }
      return decide(videoId)
    },
    peekAccess: decide,
    async purchase({ offerId, videoId, confirmationId, quotedPoints }) {
      await sleep(latency)
      const offer = offers.find((o) => o.id === offerId)
      if (!offer) throw new Error(`Unknown offer ${offerId}`)
      if (account().kind === 'guest') throw new Error('Sign in required')
      const result = confirmPurchase(current(), { offer, videoId, confirmationId, quotedPoints, now: now() })
      persist()
      return result
    },
    mediaUrl(videoId, decision) {
      const media = `${import.meta.env.BASE_URL}media`
      if (canPlayFull(decision)) return { url: `${media}/full/${videoId}.mp4`, kind: 'full' }
      if (decision.state === 'preview') return { url: `${media}/preview/${videoId}.mp4`, kind: 'preview' }
      return null
    },
    switchAccount(id) {
      state.active = id
      persist()
    },
    saveProgress(videoId, position, completed) {
      const s = current()
      const prev = s.progress[videoId]
      // Once finished, an episode stays "watched" even if the viewer starts it again.
      s.progress[videoId] = { position, completed: completed || !!prev?.completed, updatedAt: now() }
      persist()
    },
    toggleFollow(creatorId) {
      const s = current()
      const i = s.follows.indexOf(creatorId)
      if (i >= 0) s.follows.splice(i, 1)
      else s.follows.push(creatorId)
      persist()
      return i < 0
    },
    toggleSave(videoId) {
      const s = current()
      const i = s.saved.indexOf(videoId)
      if (i >= 0) s.saved.splice(i, 1)
      else s.saved.push(videoId)
      persist()
      return i < 0
    },
    toggleLike(videoId) {
      const s = current()
      const i = s.liked.indexOf(videoId)
      if (i >= 0) s.liked.splice(i, 1)
      else s.liked.push(videoId)
      persist()
      return i < 0
    },
    reset() {
      const next = fresh(now(), DEFAULT_FAULTS)
      Object.assign(state, next)
      storage?.removeItem(STORAGE_KEY)
      persist()
    },
  }
  return api
}
