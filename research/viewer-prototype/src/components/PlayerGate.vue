<script setup lang="ts">
import { computed } from 'vue'
import { api } from '@/data'
import { clock, points } from '@/domain/format'
import { openAccess } from '@/state/ui'
import { controls } from '@/state/player'
import { episodeNumber } from '@/state/viewer'
import type { AccessView } from '@/domain/types'
import Icon from './Icon.vue'

const props = defineProps<{
  videoId: string
  view: AccessView | { state: 'idle' }
  kind?: 'full' | 'preview'
  local: { time: number; playing: boolean; waiting: boolean; previewEnded: boolean; ended: boolean; blocked: boolean; simulated: boolean }
  previewSec: number
  immersive?: boolean
}>()
const emit = defineEmits<{ retry: []; play: []; 'replay-preview': [] }>()

const video = computed(() => api.video(props.videoId)!)
const ep = computed(() => episodeNumber(video.value))
const name = computed(() => (ep.value ? `Episode ${ep.value}` : video.value.title))
const related = computed(() => (props.view.state === 'preview' || props.view.state === 'locked' ? props.view.related : []))
const offers = computed(() => (props.view.state === 'preview' || props.view.state === 'locked' ? props.view.offers : []))
const fromPrice = computed(() => (offers.value.length ? Math.min(...offers.value.map((o) => o.pricePoints)) : 0))
const signIn = computed(() => (props.view.state === 'preview' || props.view.state === 'locked') && props.view.signInRequired)
const left = computed(() => Math.max(0, props.previewSec - props.local.time))

function relatedNote(): string {
  const g = related.value.find((r) => r.source === 'collection')
  if (g) return `Your ${g.label.split('·').pop()!.trim()} bundle doesn't include ${name.value}.`
  return ''
}

const card = computed(() => (props.immersive ? 'w-full max-w-[22rem] ' : 'w-[min(22rem,calc(100%-2.5rem))] ') + cardBase)
const cardBase =
  'pointer-events-auto rounded-[14px] p-5 text-left short:p-4 shadow-[0_20px_60px_rgb(0_0_0/.45)] rise da:bg-[#121418]/90 da:text-[#EDEBE6] da:ring-1 da:ring-white/10 da:backdrop-blur-md db:paper-glass db:rounded-[6px]'
const primary =
  'inline-flex min-h-11 items-center justify-center gap-2 rounded-full px-5 text-[14px] font-semibold transition da:bg-[#F4B740] da:text-[#1A1205] da:hover:bg-[#FFC95E] db:rounded-[4px] db:bg-[#1A1714] db:text-white db:hover:bg-black'
const secondary =
  'inline-flex min-h-11 items-center justify-center gap-2 rounded-full px-4 text-[14px] font-medium transition da:bg-white/10 da:text-white da:hover:bg-white/15 db:rounded-[4px] db:ring-1 db:ring-[#1A1714]/25 db:hover:bg-black/5'
const muted = 'da:text-[#A6A5AB] db:text-[#554E46]'
</script>

<template>
  <div class="pointer-events-none absolute inset-0 z-[5] grid place-items-center" :class="immersive ? 'content-start justify-items-start pt-[calc(var(--safe-top)+68px)] pr-[calc(var(--safe-right)+80px)] pl-[calc(var(--safe-left)+12px)] short:justify-items-end short:pt-[calc(var(--safe-top)+50px)] short:pl-[50%]' : ''">
    <!-- Checking: no media has been requested yet. -->
    <div
      v-if="view.state === 'checking' || view.state === 'idle'"
      class="flex items-center gap-2 rounded-full bg-black/55 px-3.5 py-2 text-[13px] text-white/90 backdrop-blur"
      role="status"
      aria-live="polite"
    >
      <span class="size-3.5 animate-spin rounded-full border-2 border-white/30 border-t-white reduced:animate-none" />
      Checking access
    </div>

    <!-- Eligibility unknown: Retry only. Never a purchase prompt, never a charge. -->
    <div v-else-if="view.state === 'unknown'" :class="card" role="alert" data-testid="gate-unknown">
      <p class="text-[12px] font-semibold tracking-[0.08em] uppercase" :class="muted">Access check failed</p>
      <h3 class="mt-1.5 text-[18px] leading-snug font-semibold db:display-b db:text-[22px]">We couldn't confirm your access</h3>
      <p class="mt-2 text-[14px] leading-relaxed" :class="muted">{{ view.message }} Nothing was charged and no purchase is needed to try again.</p>
      <div class="mt-4 flex items-center gap-3">
        <button :class="primary" data-testid="retry" @click="emit('retry')"><Icon name="retry" :size="18" />Retry</button>
        <span v-if="view.attempts > 1" class="text-[12px]" :class="muted">Attempt {{ view.attempts }}</span>
      </div>
    </div>

    <!-- Restricted: metadata is withheld unless the policy allows disclosure. -->
    <div v-else-if="view.state === 'restricted'" :class="card" data-testid="gate-restricted">
      <Icon name="globe" :size="22" />
      <h3 class="mt-2 text-[18px] font-semibold db:display-b db:text-[22px]">Not available where you are</h3>
      <p class="mt-2 text-[14px] leading-relaxed" :class="muted">
        <template v-if="view.disclose">{{ video.title }} isn't offered in your region.</template>
        <template v-else>This title isn't offered in your region, so we can't show its details.</template>
      </p>
    </div>

    <!-- Locked without a preview: disclosed poster and description, then the viewer decides. -->
    <div v-else-if="view.state === 'locked'" :class="card" data-testid="gate-locked">
      <p class="flex items-center gap-1.5 text-[12px] font-semibold tracking-[0.08em] uppercase" :class="muted"><Icon name="lock" :size="15" />Locked · no preview</p>
      <h3 class="mt-1.5 text-[18px] leading-snug font-semibold db:display-b db:text-[22px]">{{ name }}<span v-if="ep" class="font-normal">: {{ video.title }}</span></h3>
      <p class="mt-2 line-clamp-3 text-[14px] leading-relaxed" :class="muted">{{ video.description }}</p>
      <p v-if="relatedNote()" class="mt-2 text-[13px]" :class="muted">{{ relatedNote() }}</p>
      <div class="mt-4 flex flex-wrap items-center gap-3">
        <button :class="primary" data-testid="unlock" @click="openAccess(videoId)">{{ signIn ? 'Sign in to unlock' : 'Unlock options' }}</button>
        <span v-if="fromPrice" class="tabular text-[13px]" :class="muted">from {{ points(fromPrice) }}</span>
      </div>
    </div>

    <!-- Preview ended at its boundary. -->
    <div v-else-if="view.state === 'preview' && local.previewEnded" :class="card" data-testid="gate-preview-ended">
      <p class="text-[12px] font-semibold tracking-[0.08em] uppercase" :class="muted">Preview ended · {{ clock(previewSec) }}</p>
      <h3 class="mt-1.5 text-[18px] leading-snug font-semibold db:display-b db:text-[22px]">Keep watching {{ name }}</h3>
      <p class="mt-2 text-[14px] leading-relaxed" :class="muted">
        {{ `Unlock to continue from ${clock(previewSec)}.${relatedNote() ? ` ${relatedNote()}` : ''}` }}
      </p>
      <div class="mt-4 flex flex-wrap gap-2">
        <button :class="primary" data-testid="unlock" @click="openAccess(videoId)">{{ signIn ? 'Sign in to unlock' : 'Unlock options' }}</button>
        <button :class="secondary" @click="emit('replay-preview')">Watch preview again</button>
      </div>
    </div>

    <!-- Paused or autoplay refused: a clear play control. -->
    <button
      v-else-if="kind && !local.playing && !local.ended && !local.waiting"
      class="pointer-events-auto grid size-[72px] place-items-center rounded-full bg-black/45 text-white ring-1 ring-white/25 backdrop-blur-md transition hover:bg-black/60 hover:scale-105"
      :aria-label="local.blocked ? 'Start playback' : 'Play'"
      data-testid="center-play"
      @click="controls.play()"
    >
      <Icon name="play" :size="30" />
    </button>

    <div
      v-if="view.state === 'preview' && kind === 'preview' && !local.previewEnded"
      class="pointer-events-auto absolute left-3 flex items-center gap-2 rounded-full py-1 pr-1 pl-3 text-[13px] font-medium shadow-lg"
      :class="[immersive ? 'top-[calc(var(--safe-top)+60px)]' : 'top-3', 'da:bg-[#F4B740] da:text-[#1A1205] db:bg-[#FAF8F3] db:text-[#1A1714]']"
      data-testid="preview-pill"
      role="status"
    >
      <span class="tabular">Preview · {{ clock(left) }} left</span>
      <button class="min-h-8 rounded-full px-3 text-[12px] font-semibold da:bg-black/15 db:bg-[#C23E22] db:text-white" @click="openAccess(videoId)">Unlock</button>
    </div>
    <div v-if="local.simulated" class="absolute right-3 bottom-3 rounded bg-black/60 px-2 py-1 text-[11px] text-white/80">Simulated timeline · clip not generated</div>
  </div>
</template>
