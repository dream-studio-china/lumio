<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, shallowRef, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api } from '@/data'
import type { Work } from '@/data/adapter'
import { controls } from '@/state/player'
import { openEpisodes, ui } from '@/state/ui'
import { nextInSeries } from '@/domain/access'
import { artUri } from '@/art/generate'
import ImmersiveItem from '@/components/ImmersiveItem.vue'
import ImmersiveTopBar from '@/components/ImmersiveTopBar.vue'

/**
 * Portrait discovery feed. Swiping (or ArrowUp/ArrowDown, or the rail chevrons) moves
 * between works; Next moves through a series in place. Only the active item has a media
 * element, so the outgoing item is paused and nothing is preloaded for its neighbors.
 */
const route = useRoute()
const router = useRouter()
const scroller = ref<HTMLDivElement>()

const works = shallowRef<Work[]>(api.works())
/** Episode shown for each series slot. Pinned once seen so progress saves don't reshuffle it. */
const pinned = reactive<Record<string, string>>({})
const active = ref(0)

const idOf = (w: Work) => (w.kind === 'video' ? w.video.id : (pinned[w.series.id] ?? w.episode.id))
const keyOf = (w: Work) => (w.kind === 'video' ? w.video.id : w.series.id)
const currentId = computed(() => (works.value[active.value] ? idOf(works.value[active.value]) : undefined))

function locate(videoId: string | undefined): number {
  if (!videoId) return 0
  const i = works.value.findIndex((w) => (w.kind === 'video' ? w.video.id === videoId : w.series.episodeIds.includes(videoId)))
  if (i >= 0) {
    const w = works.value[i]
    if (w.kind === 'series') pinned[w.series.id] = videoId
    return i
  }
  return 0
}

function syncRoute() {
  const id = currentId.value
  if (id && route.params.videoId !== id) void router.replace({ name: 'feed', params: { videoId: id } })
}

let settling = false
function jumpTo(i: number, smooth: boolean) {
  const el = scroller.value
  if (!el) return
  const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches
  el.scrollTo({ top: i * el.clientHeight, behavior: smooth && !reduced ? 'smooth' : 'auto' })
}

function commit(i: number) {
  if (i === active.value) return
  active.value = i
  const w = works.value[i]
  if (w?.kind === 'series' && !pinned[w.series.id]) pinned[w.series.id] = w.episode.id
  syncRoute()
}

function step(d: 1 | -1) {
  const target = Math.max(0, Math.min(works.value.length - 1, active.value + d))
  if (target === active.value) return
  // Commit immediately so the outgoing item pauses before the scroll animation finishes.
  commit(target)
  settling = true
  jumpTo(target, true)
  window.setTimeout(() => (settling = false), 700)
}

let scrollTimer: number | undefined
function onScroll() {
  if (settling || resizing) return
  clearTimeout(scrollTimer)
  scrollTimer = window.setTimeout(() => {
    const el = scroller.value!
    commit(Math.round(el.scrollTop / el.clientHeight))
  }, 90)
}

function goEpisode(id: string) {
  const w = works.value[active.value]
  if (w?.kind === 'series' && w.series.episodeIds.includes(id)) {
    pinned[w.series.id] = id
    syncRoute()
  } else {
    void router.push({ name: 'watch', params: { videoId: id } })
  }
}

// Keep the active item in place through rotation and resizes.
let resizing = false
let ro: ResizeObserver | undefined
onMounted(async () => {
  active.value = locate(route.params.videoId as string | undefined)
  const w = works.value[active.value]
  if (w?.kind === 'series' && !pinned[w.series.id]) pinned[w.series.id] = w.episode.id
  await nextTick()
  jumpTo(active.value, false)
  syncRoute()
  ro = new ResizeObserver(() => {
    resizing = true
    jumpTo(active.value, false)
    requestAnimationFrame(() => requestAnimationFrame(() => (resizing = false)))
  })
  ro.observe(scroller.value!)
  window.addEventListener('keydown', onKey)
})
onBeforeUnmount(() => {
  ro?.disconnect()
  window.removeEventListener('keydown', onKey)
})

watch(
  () => api.activeAccountId(),
  () => {
    works.value = api.works()
    for (const k of Object.keys(pinned)) delete pinned[k]
    active.value = Math.min(active.value, works.value.length - 1)
  },
)

function onKey(e: KeyboardEvent) {
  const t = e.target as HTMLElement
  if (t.closest('input, textarea, select, dialog[open]') || ui.access.open || ui.episodes.open || e.metaKey || e.ctrlKey || e.altKey) return
  if (t.getAttribute('role') === 'slider' && ['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(e.key)) return
  const w = works.value[active.value]
  switch (e.key) {
    case 'ArrowDown':
    case 'PageDown':
      step(1)
      break
    case 'ArrowUp':
    case 'PageUp':
      step(-1)
      break
    case ' ':
    case 'k':
      if (t.tagName === 'BUTTON' || t.tagName === 'A') return
      controls.toggle()
      break
    case 'ArrowLeft':
      controls.skip(-5)
      break
    case 'ArrowRight':
      controls.skip(5)
      break
    case 'n': {
      if (w?.kind !== 'series') return
      const next = nextInSeries(w.series, idOf(w))
      if (next) goEpisode(next)
      break
    }
    case 'e':
      if (w?.kind === 'series') openEpisodes(w.series.id, idOf(w), goEpisode)
      break
    case 'i':
      ui.details = !ui.details
      break
    default:
      return
  }
  e.preventDefault()
}

const posterFor = (w: Work) => {
  const v = w.kind === 'video' ? w.video : api.video(idOf(w))!
  return artUri(v.art, v.orientation === 'portrait' ? 540 : 960, v.orientation === 'portrait' ? 960 : 540)
}
</script>

<template>
  <main class="fixed inset-0 bg-black" data-testid="feed">
    <h1 class="sr-only">Discover</h1>
    <ImmersiveTopBar mode="feed" :video-id="currentId" />
    <div ref="scroller" class="scrollbar-none h-full snap-y snap-mandatory overflow-y-auto overscroll-contain" @scroll.passive="onScroll">
      <div v-for="(w, i) in works" :key="keyOf(w)" class="h-full snap-start snap-always" :data-index="i">
        <ImmersiveItem
          v-if="Math.abs(i - active) <= 1"
          :video-id="idOf(w)"
          :active="i === active"
          feed
          :first="i === 0"
          :last="i === works.length - 1"
          @go="goEpisode"
          @step="step"
        />
        <div v-else class="relative h-full w-full bg-black">
          <img :src="posterFor(w)" alt="" class="absolute inset-0 h-full w-full object-contain opacity-60" loading="lazy" />
        </div>
      </div>
    </div>
  </main>
</template>
