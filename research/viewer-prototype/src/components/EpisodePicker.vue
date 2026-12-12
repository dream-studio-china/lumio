<script setup lang="ts">
import { computed } from 'vue'
import { api } from '@/data'
import { episodeState } from '@/domain/access'
import { clock, points } from '@/domain/format'
import { listAccess, me, seriesSummary } from '@/state/viewer'
import { pickEpisode, ui } from '@/state/ui'
import type { AccessDecision, EpisodeState } from '@/domain/types'
import Sheet from './Sheet.vue'
import Icon from './Icon.vue'

/** Phone episode picker: a numbered grid with watched, current, available, preview and locked states. */
const series = computed(() => (ui.episodes.seriesId ? api.series(ui.episodes.seriesId) : undefined))
const tiles = computed(() =>
  (series.value?.episodeIds ?? []).map((id, i) => {
    const raw = listAccess(id)
    const d = (['free', 'covered', 'preview', 'locked', 'restricted'].includes(raw.state) ? raw : api.peekAccess(id)) as AccessDecision
    const state: EpisodeState = episodeState(id, ui.episodes.currentId, me.value.progress[id], d)
    const price = d.state === 'preview' || d.state === 'locked' ? Math.min(...d.offers.map((o) => o.pricePoints)) : 0
    return { id, n: i + 1, state, price, v: api.video(id)! }
  }),
)
const current = computed(() => tiles.value.find((t) => t.state === 'current'))
const summary = computed(() => (series.value ? seriesSummary(series.value) : undefined))
const bundle = computed(() => me.value.grants.find((g) => g.source === 'collection' && series.value?.episodeIds.includes(g.coversVideoIds[0])))
const label: Record<EpisodeState, string> = { watched: 'watched', current: 'now playing', available: 'available', preview: 'locked, preview available', locked: 'locked' }
const legend: [EpisodeState, string][] = [['watched', 'Watched'], ['current', 'Now playing'], ['available', 'Available'], ['preview', 'Preview'], ['locked', 'Locked']]
</script>

<template>
  <Sheet :open="ui.episodes.open" :label="series ? `${series.title} episodes` : 'Episodes'" wide @close="ui.episodes.open = false">
    <div v-if="series" class="flex min-h-0 flex-col" data-testid="episode-picker">
      <header class="flex items-start gap-3 px-5 pt-3 pb-3 sm:px-6 sm:pt-5">
        <div class="min-w-0 flex-1">
          <h2 class="text-[18px] font-semibold db:display-b db:text-[24px]">{{ series.title }}</h2>
          <p class="mt-0.5 text-[13.5px] text-muted">
            {{ series.episodeIds.length }} episodes ·
            <template v-if="bundle">You own {{ bundle.label.split('·').pop()!.trim() }} (fixed bundle)</template>
            <template v-else>{{ summary?.label }}</template>
          </p>
        </div>
        <button class="grid size-10 shrink-0 place-items-center rounded-full hover:bg-surface" aria-label="Close" @click="ui.episodes.open = false"><Icon name="close" :size="20" /></button>
      </header>
      <div class="min-h-0 overflow-y-auto px-5 pb-2 sm:px-6">
        <ol class="grid grid-cols-5 gap-2 sm:grid-cols-10">
          <li v-for="t in tiles" :key="t.id">
            <button
              class="relative flex aspect-square w-full flex-col items-center justify-center rounded-[10px] text-[17px] font-semibold transition tabular db:rounded-[4px] db:display-b db:text-[20px]"
              :class="{
                'bg-accent text-accent-ink ring-2 ring-accent ring-offset-2 ring-offset-raised': t.state === 'current',
                'bg-surface text-muted ring-1 ring-line': t.state === 'watched',
                'bg-surface text-ink ring-1 ring-line-strong hover:bg-canvas': t.state === 'available',
                'text-ink ring-1 ring-dashed ring-line-strong [background:repeating-linear-gradient(135deg,var(--c-accent-soft)_0_6px,transparent_6px_12px)]': t.state === 'preview',
                'bg-canvas text-faint ring-1 ring-line': t.state === 'locked',
              }"
              :aria-label="`Episode ${t.n}, ${t.v.title}, ${clock(t.v.durationSec)}, ${label[t.state]}${t.price ? `, from ${points(t.price)}` : ''}`"
              :aria-current="t.state === 'current' ? 'true' : undefined"
              :data-state="t.state"
              :data-testid="`pick-${t.n}`"
              @click="pickEpisode(t.id)"
            >
              {{ t.n }}
              <Icon v-if="t.state === 'watched'" name="check" :size="13" class="absolute top-1 right-1 text-positive" />
              <Icon v-else-if="t.state === 'locked'" name="lock" :size="12" class="absolute top-1 right-1" />
              <Icon v-else-if="t.state === 'preview'" name="eye" :size="12" class="absolute top-1 right-1" />
            </button>
          </li>
        </ol>
        <ul class="mt-3 flex flex-wrap gap-x-3.5 gap-y-1.5 text-[12px] text-muted" aria-label="Legend">
          <li v-for="[s, l] in legend" :key="s" class="flex items-center gap-1.5">
            <span
              class="inline-block size-3 rounded-[3px]"
              :class="{
                'bg-surface ring-1 ring-line': s === 'watched',
                'bg-accent': s === 'current',
                'bg-surface ring-1 ring-line-strong': s === 'available',
                'ring-1 ring-line-strong [background:repeating-linear-gradient(135deg,var(--c-accent-soft)_0_2px,transparent_2px_4px)]': s === 'preview',
                'bg-canvas ring-1 ring-line': s === 'locked',
              }"
            />{{ l }}
          </li>
        </ul>
      </div>
      <footer v-if="current" class="mt-2 border-t border-line px-5 py-3.5 text-[13.5px] sm:px-6">
        <p class="font-semibold">Episode {{ current.n }} · {{ current.v.title }}</p>
        <p class="mt-0.5 line-clamp-2 text-muted">{{ current.v.description }}</p>
      </footer>
    </div>
  </Sheet>
</template>
