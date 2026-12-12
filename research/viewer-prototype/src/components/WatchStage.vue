<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue'
import { api } from '@/data'
import { controls, player } from '@/state/player'
import { ui, openEpisodes } from '@/state/ui'
import { accessOf } from '@/state/access'
import { clock } from '@/domain/format'
import { nextInSeries, previousInSeries } from '@/domain/access'
import { episodeNumber } from '@/state/viewer'
import PlayerSurface from './PlayerSurface.vue'
import EndCard from './EndCard.vue'
import Scrubber from './Scrubber.vue'
import PlaybackDetails from './PlaybackDetails.vue'
import Icon from './Icon.vue'

/** Landscape player: desktop watch page, tablets and phones held sideways. */
const props = defineProps<{ videoId: string; fill?: boolean }>()
const emit = defineEmits<{ go: [id: string] }>()

const root = ref<HTMLElement>()
const video = computed(() => api.video(props.videoId)!)
const series = computed(() => (video.value.seriesId ? api.series(video.value.seriesId) : undefined))
const nextId = computed(() => (series.value ? nextInSeries(series.value, props.videoId) : undefined))
const prevId = computed(() => (series.value ? previousInSeries(series.value, props.videoId) : undefined))
const mine = computed(() => player.videoId === props.videoId)
const time = computed(() => (mine.value ? player.time : 0))
const fullDuration = computed(() => video.value.durationSec)
/** Restricted titles get no controls at all: even the duration is withheld. */
const withheld = computed(() => {
  const a = accessOf(props.videoId)
  return !!video.value.redacted || (a?.state === 'restricted' && !a.disclose)
})

const awake = ref(true)
let idle: number | undefined
function wake() {
  awake.value = true
  clearTimeout(idle)
  idle = window.setTimeout(() => (awake.value = false), 2600)
}
onBeforeUnmount(() => clearTimeout(idle))
const showControls = computed(() => awake.value || !player.playing)

function fullscreen() {
  if (document.fullscreenElement) void document.exitFullscreen()
  else void root.value?.requestFullscreen?.()
}
defineExpose({ fullscreen })

const btn = 'grid size-10 place-items-center rounded-full text-white hover:bg-white/15 disabled:opacity-35'
</script>

<template>
  <div
    ref="root"
    class="on-stage group/stage relative overflow-hidden bg-stage"
    :class="fill ? 'h-full w-full' : 'aspect-video w-full rounded-[var(--r-card)] da:rounded-[10px]'"
    @pointermove="wake"
    @focusin="wake"
  >
    <PlayerSurface :video-id="videoId" :active="true" @ended="() => {}" />
    <!-- Click anywhere on the picture to play or pause. -->
    <button
      v-if="player.kind && !player.previewEnded && !player.ended"
      class="absolute inset-0 z-0 cursor-default"
      :aria-label="player.playing ? 'Pause' : 'Play'"
      tabindex="-1"
      @click="controls.toggle()"
    />
    <EndCard v-if="mine && player.ended" class="z-20" :video-id="videoId" @advance="(id) => emit('go', id)" @replay="controls.seek(0), controls.play()" />
    <PlaybackDetails v-if="ui.details" :video-id="videoId" />

    <div
      v-if="!withheld"
      class="absolute inset-x-0 bottom-0 z-10 px-3 pt-16 pb-2 transition-opacity duration-300 scrim-bottom"
      :class="showControls ? 'opacity-100' : 'pointer-events-none opacity-0'"
    >
      <Scrubber
        class="mx-1"
        :time="time"
        :duration="fullDuration"
        :limit="player.kind === 'preview' && mine ? player.duration : undefined"
        :label="`Seek ${video.title}`"
        @seek="controls.seek"
      />
      <div class="flex items-center gap-1 text-white">
        <button v-if="prevId" :class="btn" aria-label="Previous episode" aria-keyshortcuts="Shift+P" @click="emit('go', prevId)"><Icon name="prev" :size="18" /></button>
        <button :class="btn" :aria-label="player.playing ? 'Pause' : 'Play'" aria-keyshortcuts="Space K" :disabled="!player.kind || player.previewEnded" data-testid="toggle" @click="controls.toggle()">
          <Icon :name="player.playing ? 'pause' : 'play'" :size="22" />
        </button>
        <button v-if="nextId" :class="btn" aria-label="Next episode" aria-keyshortcuts="N" data-testid="next-episode" @click="emit('go', nextId)"><Icon name="next" :size="18" /></button>
        <span class="tabular ml-2 text-[13px] text-white/90">
          {{ clock(time) }} <span class="text-white/55">/ {{ clock(fullDuration) }}</span>
        </span>
        <span v-if="series" class="ml-3 hidden truncate text-[13px] text-white/70 sm:inline">Episode {{ episodeNumber(video) }} · {{ video.title }}</span>
        <span class="flex-1" />
        <button v-if="series && fill" :class="btn" aria-label="Episodes" @click="openEpisodes(series.id, videoId, (id) => emit('go', id))"><Icon name="list" :size="20" /></button>
        <button :class="btn" aria-label="Playback details" aria-keyshortcuts="I" :aria-pressed="ui.details" data-testid="details-toggle" @click="ui.details = !ui.details"><Icon name="info" :size="20" /></button>
        <button :class="btn" aria-label="Full screen" aria-keyshortcuts="F" @click="fullscreen"><Icon name="expand" :size="19" /></button>
      </div>
    </div>
  </div>
</template>
