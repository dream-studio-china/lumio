import { computed, reactive, watch, type Ref } from 'vue'
import { api } from '@/data'
import { EligibilityUnavailableError } from '@/data/adapter'
import type { AccessView, VideoId } from '@/domain/types'

/**
 * Eligibility results per viewer and title. A cached result plays the role of the
 * short-lived playback grant: remounting a player (for example after rotation) reuses
 * it instead of re-checking, so position, viewing ID and preview time carry over.
 */
const cache = reactive<Record<string, AccessView>>({})
const inflight = new Map<string, Promise<void>>()

const keyFor = (videoId: VideoId) => `${api.activeAccountId()}:${videoId}`

export function accessOf(videoId: VideoId): AccessView | undefined {
  return cache[keyFor(videoId)]
}

export function checkAccess(videoId: VideoId, force = false): Promise<void> {
  const key = keyFor(videoId)
  const existing = cache[key]
  if (!force && existing && existing.state !== 'unknown') return Promise.resolve()
  const pending = inflight.get(key)
  if (pending) return pending
  const attempts = existing?.state === 'unknown' ? existing.attempts : 0
  cache[key] = { state: 'checking' }
  const run = api
    .checkEligibility(videoId)
    .then((decision) => {
      cache[key] = decision
    })
    .catch((e: unknown) => {
      const message = e instanceof EligibilityUnavailableError ? e.message : 'Something went wrong while checking access.'
      cache[key] = { state: 'unknown', message, attempts: attempts + 1 }
    })
    .finally(() => inflight.delete(key))
  inflight.set(key, run)
  return run
}

/** Drop cached results after a purchase or account switch so the next view re-checks. */
export function invalidateAccess(): void {
  for (const k of Object.keys(cache)) delete cache[k]
}

export function useAccess(videoId: Ref<VideoId | undefined>, enabled: Ref<boolean>) {
  watch(
    // Re-check when the title, the viewer, or a cleared cache entry changes (purchase, account switch).
    [() => videoId.value && keyFor(videoId.value), enabled, () => !!(videoId.value && accessOf(videoId.value))],
    () => {
      if (videoId.value && enabled.value) void checkAccess(videoId.value)
    },
    { immediate: true },
  )
  const view = computed<AccessView | { state: 'idle' }>(() => (videoId.value ? accessOf(videoId.value) : undefined) ?? { state: 'idle' })
  const retry = () => videoId.value && checkAccess(videoId.value, true)
  return { view, retry }
}
