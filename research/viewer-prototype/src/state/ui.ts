import { reactive } from 'vue'
import type { OfferId, SeriesId, VideoId } from '@/domain/types'

export const ui = reactive({
  access: { open: false, videoId: '' as VideoId, offerIds: undefined as OfferId[] | undefined, title: undefined as string | undefined },
  episodes: { open: false, seriesId: '' as SeriesId, currentId: '' as VideoId },
  toast: { id: 0, text: '' },
  details: false,
  accountMenu: false,
})

let onPick: ((id: VideoId) => void) | null = null
let onUnlocked: ((id: VideoId) => void) | null = null

export function openAccess(videoId: VideoId, opts: { offerIds?: OfferId[]; title?: string; onUnlocked?: (id: VideoId) => void } = {}) {
  ui.access = { open: true, videoId, offerIds: opts.offerIds, title: opts.title }
  onUnlocked = opts.onUnlocked ?? null
}
export function closeAccess() {
  ui.access.open = false
}
export function notifyUnlocked(id: VideoId) {
  onUnlocked?.(id)
}

export function openEpisodes(seriesId: SeriesId, currentId: VideoId, pick: (id: VideoId) => void) {
  ui.episodes = { open: true, seriesId, currentId }
  onPick = pick
}
export function pickEpisode(id: VideoId) {
  ui.episodes.open = false
  onPick?.(id)
}

let timer: number | undefined
export function toast(text: string) {
  ui.toast = { id: ui.toast.id + 1, text }
  clearTimeout(timer)
  timer = window.setTimeout(() => (ui.toast.text = ''), 3200)
}
