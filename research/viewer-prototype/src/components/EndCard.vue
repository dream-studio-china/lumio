<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { api } from '@/data'
import { accessOf, checkAccess } from '@/state/access'
import { openAccess } from '@/state/ui'
import { clock, points } from '@/domain/format'
import { nextInSeries } from '@/domain/access'
import { episodeNumber } from '@/state/viewer'
import ArtImage from './ArtImage.vue'
import Icon from './Icon.vue'

/**
 * Shown when a title finishes. Inside a series it checks the next episode's access
 * before anything starts: covered episodes count down, locked ones stop and wait.
 */
const props = defineProps<{ videoId: string; immersive?: boolean }>()
const emit = defineEmits<{ advance: [id: string]; replay: [] }>()

const video = computed(() => api.video(props.videoId)!)
const series = computed(() => (video.value.seriesId ? api.series(video.value.seriesId) : undefined))
const nextId = computed(() => (series.value ? nextInSeries(series.value, props.videoId) : undefined))
const next = computed(() => (nextId.value ? api.video(nextId.value) : undefined))
const view = computed(() => (nextId.value ? accessOf(nextId.value) : undefined))
const related = computed(() =>
  api
    .worksByCreator(video.value.creatorId)
    .filter((w) => (w.kind === 'video' ? w.video.id : w.episode.id) !== props.videoId)
    .slice(0, 3),
)

const countdown = ref(5)
let timer: number | undefined
watch(
  nextId,
  (id) => {
    if (id) void checkAccess(id)
  },
  { immediate: true },
)
watch(
  () => view.value?.state,
  (state) => {
    clearInterval(timer)
    if (state === 'free' || state === 'covered') {
      countdown.value = 5
      timer = window.setInterval(() => {
        countdown.value -= 1
        if (countdown.value <= 0) {
          clearInterval(timer)
          emit('advance', nextId.value!)
        }
      }, 1000)
    }
  },
  { immediate: true },
)
const cancelled = ref(false)
function cancel() {
  clearInterval(timer)
  cancelled.value = true
}
onBeforeUnmount(() => clearInterval(timer))

const offers = computed(() => (view.value?.state === 'preview' || view.value?.state === 'locked' ? view.value.offers : []))
const from = computed(() => (offers.value.length ? Math.min(...offers.value.map((o) => o.pricePoints)) : 0))
const bundleNote = computed(() => {
  const v = view.value
  if (v?.state !== 'preview' && v?.state !== 'locked') return ''
  const g = v.related.find((r) => r.source === 'collection')
  return g ? `Your ${g.label.split('·').pop()!.trim()} bundle ends here.` : ''
})

const card = computed(() => (props.immersive ? 'w-full max-w-[24rem] ' : 'w-[min(26rem,calc(100%-2rem))] ') + cardBase)
const cardBase =
  'pointer-events-auto rounded-[14px] p-5 shadow-[0_20px_60px_rgb(0_0_0/.5)] rise da:bg-[#121418]/92 da:text-[#EDEBE6] da:ring-1 da:ring-white/10 da:backdrop-blur-md db:paper-glass db:rounded-[6px]'
const primary =
  'inline-flex min-h-11 items-center justify-center gap-2 rounded-full px-5 text-[14px] font-semibold da:bg-[#F4B740] da:text-[#1A1205] db:rounded-[4px] db:bg-[#1A1714] db:text-white'
const secondary =
  'inline-flex min-h-11 items-center justify-center gap-2 rounded-full px-4 text-[14px] font-medium da:bg-white/10 da:text-white db:rounded-[4px] db:ring-1 db:ring-[#1A1714]/25'
const muted = 'da:text-[#A6A5AB] db:text-[#554E46]'
</script>

<template>
  <div class="absolute inset-0 grid place-items-center bg-black/45" :class="immersive ? 'content-start justify-items-start pt-[calc(var(--safe-top)+68px)] pr-[calc(var(--safe-right)+80px)] pl-[calc(var(--safe-left)+12px)] short:justify-items-end short:pt-[calc(var(--safe-top)+50px)] short:pl-[50%]' : ''" data-testid="end-card">
    <div v-if="next" :class="card">
      <p class="text-[12px] font-semibold tracking-[0.08em] uppercase" :class="muted">Up next · Episode {{ episodeNumber(next) }}</p>
      <div class="mt-3 flex gap-3">
        <ArtImage :spec="next.art" frame="portrait" class="w-14 shrink-0 rounded-[6px]" />
        <div class="min-w-0">
          <h3 class="text-[17px] leading-snug font-semibold db:display-b db:text-[21px]">{{ next.title }}</h3>
          <p class="tabular mt-1 text-[13px]" :class="muted">{{ clock(next.durationSec) }}</p>
        </div>
      </div>

      <template v-if="!view || view.state === 'checking'">
        <p class="mt-4 text-[14px]" :class="muted" role="status">Checking your access to the next episode…</p>
      </template>
      <template v-else-if="view.state === 'free' || view.state === 'covered'">
        <p class="mt-4 text-[14px]" :class="muted" role="status" data-testid="next-covered">
          {{ view.state === 'covered' && view.grant.source === 'subscription' ? 'Included with your subscription. ' : view.state === 'covered' ? 'Included in what you own. ' : '' }}
          <template v-if="!cancelled">Starting in {{ countdown }}…</template>
        </p>
        <div class="mt-4 flex gap-2">
          <button :class="primary" data-testid="play-next" @click="emit('advance', next.id)"><Icon name="play" :size="16" />Play now</button>
          <button v-if="!cancelled" :class="secondary" @click="cancel">Cancel</button>
        </div>
      </template>
      <template v-else-if="view.state === 'preview' || view.state === 'locked'">
        <p class="mt-4 flex items-start gap-2 text-[14px] leading-relaxed" data-testid="next-locked">
          <Icon name="lock" :size="18" class="mt-0.5" />
          <span>{{ bundleNote }} Episode {{ episodeNumber(next) }} isn't included, so nothing will play or be charged until you choose.</span>
        </p>
        <div class="mt-4 flex flex-wrap gap-2">
          <button v-if="view.state === 'preview'" :class="primary" data-testid="watch-preview" @click="emit('advance', next.id)">
            <Icon name="play" :size="16" />Watch {{ clock(view.previewSec) }} preview
          </button>
          <button :class="view.state === 'preview' ? secondary : primary" data-testid="end-unlock" @click="openAccess(next.id, { onUnlocked: (id) => emit('advance', id) })">
            Unlock options<span v-if="from" class="tabular font-normal opacity-80">· from {{ points(from) }}</span>
          </button>
        </div>
      </template>
      <template v-else-if="view.state === 'unknown'">
        <p class="mt-4 text-[14px]" :class="muted">We couldn't check the next episode. Nothing was charged.</p>
        <button class="mt-3" :class="primary" @click="checkAccess(next.id, true)"><Icon name="retry" :size="16" />Retry</button>
      </template>
      <template v-else>
        <p class="mt-4 text-[14px]" :class="muted">The next episode isn't available in your region.</p>
      </template>
    </div>

    <div v-else :class="card">
      <p class="text-[12px] font-semibold tracking-[0.08em] uppercase" :class="muted">{{ series ? 'You finished the series' : 'More from this creator' }}</p>
      <div class="mt-3 space-y-2">
        <button
          v-for="w in related"
          :key="w.kind === 'video' ? w.video.id : w.series.id"
          class="flex w-full items-center gap-3 rounded-[8px] p-1.5 text-left hover:bg-white/10 db:hover:bg-black/5"
          @click="emit('advance', w.kind === 'video' ? w.video.id : w.episode.id)"
        >
          <ArtImage :spec="w.kind === 'video' ? w.video.art : w.series.art" frame="landscape" :content="(w.kind === 'video' ? w.video : w.series).orientation" class="w-24 shrink-0 rounded-[4px]" />
          <span class="text-[14px] leading-snug font-medium">{{ w.kind === 'video' ? w.video.title : w.series.title }}</span>
        </button>
      </div>
      <button class="mt-3" :class="secondary" @click="emit('replay')"><Icon name="retry" :size="16" />Watch again</button>
    </div>
  </div>
</template>
