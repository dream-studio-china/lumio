import { computed } from 'vue'
import { api } from '@/data'
import { accessOf } from './access'
import { clock, points } from '@/domain/format'
import type { AccessDecision, AccessView, Grant, Series, Video, VideoId } from '@/domain/types'

export const me = computed(() => api.snapshot())

export function grantPhrase(g: Grant): string {
  if (g.source === 'subscription') return 'Included with your subscription'
  if (g.source === 'collection') return g.label.includes('Episodes') ? `In your ${g.label.split('·').pop()!.trim()} bundle` : 'In your bundle'
  return g.endsAt ? 'Your pass is active' : 'You own this'
}

export interface Badge {
  tone: 'free' | 'owned' | 'preview' | 'locked' | 'unknown' | 'restricted'
  text: string
}

export function badgeFor(decision: AccessDecision | AccessView): Badge {
  switch (decision.state) {
    case 'free':
      return { tone: 'free', text: 'Free' }
    case 'covered':
      return { tone: 'owned', text: decision.grant.source === 'subscription' ? 'Subscribed' : decision.grant.endsAt ? 'Pass active' : 'Owned' }
    case 'preview': {
      const from = Math.min(...decision.offers.map((o) => o.pricePoints))
      return { tone: 'preview', text: `Preview ${clock(decision.previewSec)}${decision.offers.length ? ` · from ${points(from)}` : ''}` }
    }
    case 'locked': {
      const from = decision.offers.length ? Math.min(...decision.offers.map((o) => o.pricePoints)) : 0
      return { tone: 'locked', text: decision.offers.length ? `From ${points(from)}` : 'Locked' }
    }
    case 'restricted':
      return { tone: 'restricted', text: 'Unavailable' }
    case 'unknown':
      return { tone: 'unknown', text: 'Access unknown' }
    default:
      return { tone: 'unknown', text: 'Checking…' }
  }
}

/** Decision for list badges: the latest checked result if any, else a local evaluation. */
export function listAccess(videoId: VideoId): AccessDecision | AccessView {
  void me.value.grants.length
  return accessOf(videoId) ?? api.peekAccess(videoId)
}

export function creatorOf(v: Video | Series) {
  return api.creator(v.creatorId)!
}

export function episodeNumber(v: Video): number | undefined {
  if (!v.seriesId) return undefined
  return api.series(v.seriesId)!.episodeIds.indexOf(v.id) + 1
}

export function seriesSummary(s: Series): { owned: number; free: number; total: number; label: string } {
  let owned = 0
  let free = 0
  for (const id of s.episodeIds) {
    const d = api.peekAccess(id)
    if (d.state === 'covered') owned++
    if (d.state === 'free') free++
  }
  const total = s.episodeIds.length
  const label =
    free === total ? 'All episodes free' : owned + free === total ? 'All episodes unlocked' : owned ? `${owned + free} of ${total} unlocked` : free ? `${free} free, then paid` : 'Paid series'
  return { owned, free, total, label }
}
