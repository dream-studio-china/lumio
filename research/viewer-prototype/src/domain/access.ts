/**
 * Viewer eligibility, following the order in docs/03-domain/COMMERCE.md (DES-05):
 * availability first, then free access, then active grants, then preview or lock.
 * Follows, saves, likes and history are deliberately not inputs.
 */
import type { AccessDecision, Account, Grant, Offer, Progress, Series, Video, VideoId, EpisodeState } from './types'

export function isGrantActive(grant: Grant, now: number): boolean {
  return grant.startsAt <= now && (grant.endsAt === undefined || now < grant.endsAt)
}

export function coveringGrant(grants: Grant[], videoId: VideoId, now: number): Grant | undefined {
  const active = grants.filter((g) => isGrantActive(g, now) && g.coversVideoIds.includes(videoId))
  // Prefer lasting rights so the viewer sees the most durable reason for access.
  const rank = (g: Grant) => (g.endsAt === undefined ? 0 : 1)
  return active.sort((a, b) => rank(a) - rank(b))[0]
}

export function isAvailableIn(video: Video, region: string): boolean {
  return !video.regions || video.regions.includes(region)
}

export interface AccessInput {
  account: Account
  video: Video
  grants: Grant[]
  offers: Offer[]
  now: number
}

export function decideAccess({ account, video, grants, offers, now }: AccessInput): AccessDecision {
  if (!isAvailableIn(video, account.region)) {
    return { state: 'restricted', disclose: video.disclosure === 'public' }
  }
  if (video.pricing === 'free') return { state: 'free' }
  const grant = coveringGrant(grants, video.id, now)
  if (grant) return { state: 'covered', grant }

  const applicable = offers.filter((o) => video.offerIds.includes(o.id) && o.coversVideoIds.includes(video.id))
  // Grants the viewer holds nearby (same creator scope) explain why this title is still locked.
  const related = grants.filter(
    (g) => isGrantActive(g, now) && offers.some((o) => o.id === g.offerId && o.creatorId === video.creatorId),
  )
  const signInRequired = account.kind === 'guest'
  if (video.previewSec && video.previewSec > 0) {
    return { state: 'preview', previewSec: video.previewSec, offers: applicable, related, signInRequired }
  }
  return { state: 'locked', offers: applicable, related, signInRequired }
}

export function canPlayFull(decision: AccessDecision | { state: string }): boolean {
  return decision.state === 'free' || decision.state === 'covered'
}

/** Episode to resume: the most recently touched unfinished episode, else the one after the last finished. */
export function resumeEpisode(series: Series, progress: Record<VideoId, Progress>): VideoId {
  let best: { id: VideoId; at: number; completed: boolean } | undefined
  for (const id of series.episodeIds) {
    const p = progress[id]
    if (p && (!best || p.updatedAt > best.at)) best = { id, at: p.updatedAt, completed: p.completed }
  }
  if (!best) return series.episodeIds[0]
  if (!best.completed) return best.id
  const index = series.episodeIds.indexOf(best.id)
  return series.episodeIds[Math.min(index + 1, series.episodeIds.length - 1)]
}

export function episodeState(
  videoId: VideoId,
  currentId: VideoId | undefined,
  progress: Progress | undefined,
  decision: AccessDecision,
): EpisodeState {
  if (videoId === currentId) return 'current'
  if (decision.state === 'preview') return 'preview'
  if (decision.state === 'locked' || decision.state === 'restricted') return 'locked'
  if (progress?.completed) return 'watched'
  return 'available'
}

export function nextInSeries(series: Series, videoId: VideoId): VideoId | undefined {
  const i = series.episodeIds.indexOf(videoId)
  return i >= 0 ? series.episodeIds[i + 1] : undefined
}

export function previousInSeries(series: Series, videoId: VideoId): VideoId | undefined {
  const i = series.episodeIds.indexOf(videoId)
  return i > 0 ? series.episodeIds[i - 1] : undefined
}
