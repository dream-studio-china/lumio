<script setup lang="ts">
import { computed, onBeforeUnmount, reactive, ref, toRef, watch } from 'vue'
import { api } from '@/data'
import { artUri, neutralUri } from '@/art/generate'
import { useAccess } from '@/state/access'
import { beginViewing, persistSessions, player, registerDriver, releaseDriver, sessionFor } from '@/state/player'
import type { AccessDecision } from '@/domain/types'
import PlayerGate from './PlayerGate.vue'

/**
 * One title's picture. It checks access before requesting any media, plays either the
 * full clip or a separately authorized preview, stops at the preview boundary, and
 * stores position in a session that outlives the component.
 */
const props = defineProps<{ videoId: string; active: boolean; immersive?: boolean }>()
const emit = defineEmits<{ ended: [] }>()

const video = computed(() => api.video(props.videoId)!)
const { view, retry } = useAccess(toRef(props, 'videoId'), toRef(props, 'active'))
const decision = computed(() => (['free', 'covered', 'preview', 'locked', 'restricted'].includes(view.value.state) ? (view.value as AccessDecision) : null))
const media = computed(() => (props.active && decision.value ? api.mediaUrl(props.videoId, decision.value) : null))
const previewSec = computed(() => (decision.value?.state === 'preview' ? decision.value.previewSec : 0))
const session = computed(() => sessionFor(props.videoId))

const el = ref<HTMLVideoElement>()
const owner = Symbol(props.videoId)
const local = reactive({ time: 0, duration: 0, playing: false, waiting: false, simulated: false, previewEnded: false, ended: false, blocked: false })
let simTimer: number | undefined
let lastSaved = 0

const poster = computed(() => {
  if (video.value.redacted) return neutralUri(960, 540, true)
  const portrait = video.value.orientation === 'portrait'
  return artUri(video.value.art, portrait ? 540 : 960, portrait ? 960 : 540)
})

function startPosition(): number {
  const s = session.value
  if (media.value?.kind === 'preview') return Math.min(s.previewPosition, previewSec.value)
  return s.position >= video.value.durationSec - 1 ? 0 : s.position
}

/**
 * Page-demo clips are shorter than the title timeline. Keep every label, saved position and
 * the preview boundary in title seconds and map the clip's own seconds onto that timeline.
 * Full-length clips yield a scale of 1, so their behavior is unchanged.
 */
function timelineSec() {
  if (!media.value) return video.value.durationSec
  return media.value.kind === 'preview' ? previewSec.value : video.value.durationSec
}

function clipScale() {
  const clip = el.value?.duration
  const timeline = timelineSec()
  return clip && Number.isFinite(clip) && clip > 0.5 && timeline > clip ? timeline / clip : 1
}

function toTimeline(clipTime: number) {
  return Math.min(clipTime * clipScale(), timelineSec())
}

function sync() {
  if (!props.active) return
  Object.assign(player, {
    videoId: props.videoId,
    kind: media.value?.kind,
    time: local.time,
    duration: local.duration,
    playing: local.playing,
    waiting: local.waiting,
    simulated: local.simulated,
    previewEnded: local.previewEnded,
    ended: local.ended,
    autoplayBlocked: local.blocked,
  })
}

function record(t: number) {
  local.time = t
  const s = session.value
  if (media.value?.kind === 'preview') s.previewPosition = t
  else if (media.value?.kind === 'full') {
    s.position = t
    if (Math.abs(t - lastSaved) > 3) {
      lastSaved = t
      api.saveProgress(props.videoId, t, false)
    }
  }
  persistSessions()
  if (media.value?.kind === 'preview' && t >= previewSec.value - 0.05) hitPreviewBoundary()
  sync()
}

function hitPreviewBoundary() {
  pause()
  local.playing = false
  local.time = previewSec.value
  session.value.previewPosition = previewSec.value
  local.previewEnded = true
  sync()
}

function play() {
  if (!media.value || local.previewEnded) return
  session.value.wantsPlay = true
  local.ended = false
  beginViewing(session.value, media.value.kind)
  if (local.simulated) {
    local.playing = true
    sync()
    return
  }
  el.value?.play().then(
    () => {
      local.blocked = false
      sync()
    },
    () => {
      // Autoplay refused by the browser: show a play control instead of retrying.
      local.blocked = true
      local.playing = false
      sync()
    },
  )
}

function pause(intent = true) {
  if (intent) session.value.wantsPlay = false
  if (local.simulated) local.playing = false
  else el.value?.pause()
  sync()
}

function seek(t: number) {
  const max = media.value?.kind === 'preview' ? previewSec.value : local.duration || video.value.durationSec
  const target = Math.max(0, Math.min(max - 0.05, t))
  if (media.value?.kind === 'preview' && local.previewEnded && target < max - 0.5) local.previewEnded = false
  local.ended = false
  if (!local.simulated && el.value) el.value.currentTime = target / clipScale()
  record(target)
}

const driver = { play, pause: () => pause(true), seek }

function onLoaded() {
  if (!el.value || !media.value) return
  local.duration = timelineSec()
  const start = startPosition()
  el.value.currentTime = start / clipScale()
  local.time = start
  local.previewEnded = false
  // A preview that already ran out stays ended after a remount; it never restarts on its own.
  if (media.value.kind === 'preview' && start >= previewSec.value - 0.05) {
    local.time = previewSec.value
    local.previewEnded = true
    sync()
    return
  }
  sync()
  if (session.value.wantsPlay) play()
}

function onPlaying() {
  // A seek right at the preview boundary can queue a late "playing" event; the boundary wins.
  if (local.previewEnded || (media.value?.kind === 'preview' && toTimeline(el.value?.currentTime ?? 0) >= previewSec.value - 0.05)) {
    el.value?.pause()
    local.playing = false
  } else {
    local.playing = true
    local.waiting = false
  }
  sync()
}

function onEnded() {
  if (media.value?.kind === 'preview') return hitPreviewBoundary()
  local.playing = false
  local.ended = true
  session.value.position = video.value.durationSec
  api.saveProgress(props.videoId, video.value.durationSec, true)
  sync()
  emit('ended')
}

/** Fallback when the generated clip is missing: a documented simulated timeline. */
function onError() {
  if (local.simulated || !media.value) return
  local.simulated = true
  local.duration = media.value.kind === 'preview' ? previewSec.value : video.value.durationSec
  local.time = startPosition()
  clearInterval(simTimer)
  simTimer = window.setInterval(() => {
    if (!local.playing) return
    const next = local.time + 0.25
    if (next >= local.duration) {
      record(local.duration)
      onEnded()
    } else record(next)
  }, 250)
  sync()
  if (session.value.wantsPlay) play()
}

watch(
  () => [props.active, media.value?.url] as const,
  ([active, url], prev) => {
    if (prev && prev[1] && prev[1] !== url) {
      // Switching from preview to full after unlocking continues where the preview stopped.
      const s = session.value
      if (media.value?.kind === 'full' && s.position < s.previewPosition) s.position = s.previewPosition
      local.simulated = false
      clearInterval(simTimer)
    }
    if (active && url) {
      registerDriver(owner, driver)
      sync()
    } else {
      // Outgoing item: stop playback and keep its place. The intent is preserved for a return.
      if (el.value && !el.value.paused) el.value.pause()
      local.playing = false
      clearInterval(simTimer)
      if (local.simulated) local.simulated = false
      releaseDriver(owner)
      if (active && player.videoId === props.videoId) Object.assign(player, { kind: undefined, playing: false, time: 0, duration: 0 })
    }
  },
  { immediate: true },
)

watch(
  () => props.videoId,
  () => Object.assign(local, { time: 0, duration: 0, playing: false, waiting: false, simulated: false, previewEnded: false, ended: false, blocked: false }),
)

watch(
  () => props.active,
  (active) => {
    if (active) {
      local.ended = false
      if (player.videoId !== props.videoId) Object.assign(player, { videoId: props.videoId, kind: undefined, playing: false, time: 0, duration: 0 })
    }
  },
  { immediate: true },
)

onBeforeUnmount(() => {
  if (el.value && !el.value.paused) el.value.pause()
  if (media.value?.kind === 'full') api.saveProgress(props.videoId, session.value.position, false)
  clearInterval(simTimer)
  releaseDriver(owner)
})

defineExpose({ local, decision, view })
</script>

<template>
  <div
    class="absolute inset-0 overflow-hidden bg-stage"
    data-testid="player-surface"
    :data-video-id="videoId"
    :data-active="active"
    :data-access="view.state"
    :data-kind="media?.kind ?? 'none'"
    :data-viewing-id="session.viewingId ?? ''"
    :data-position="(media?.kind === 'preview' ? session.previewPosition : session.position).toFixed(1)"
  >
    <!-- Blurred extension keeps the full frame visible without black bars dominating. -->
    <img
      v-if="decision?.state !== 'restricted' || decision.disclose"
      :src="poster"
      alt=""
      class="absolute inset-0 h-full w-full scale-110 object-cover opacity-45 blur-2xl"
    />
    <video
      v-if="media && !local.simulated"
      ref="el"
      :key="media.url"
      :src="media.url"
      :poster="poster"
      class="absolute inset-0 h-full w-full object-contain"
      muted
      playsinline
      preload="auto"
      disablepictureinpicture
      @loadedmetadata="onLoaded"
      @timeupdate="el && record(toTimeline(el.currentTime))"
      @playing="onPlaying"
      @pause="(local.playing = false), sync()"
      @waiting="(local.waiting = true), sync()"
      @ended="onEnded"
      @error="onError"
    />
    <img
      v-else-if="media && local.simulated"
      :src="poster"
      alt=""
      class="absolute inset-0 h-full w-full object-contain"
      :style="{ animation: local.playing ? 'drift 40s linear infinite alternate' : undefined }"
    />
    <img
      v-else-if="decision?.state !== 'restricted' || decision.disclose"
      :src="poster"
      alt=""
      class="absolute inset-0 h-full w-full object-contain"
    />
    <PlayerGate
      :video-id="videoId"
      :view="view"
      :kind="media?.kind"
      :local="local"
      :preview-sec="previewSec"
      :immersive="immersive"
      @retry="retry"
      @play="play"
      @replay-preview="seek(0), play()"
    />
  </div>
</template>
