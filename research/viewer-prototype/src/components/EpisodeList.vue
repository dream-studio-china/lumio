<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { api } from '@/data'
import { episodeState } from '@/domain/access'
import { clock, points } from '@/domain/format'
import { me, listAccess, seriesSummary } from '@/state/viewer'
import type { AccessDecision, EpisodeState } from '@/domain/types'
import ArtImage from './ArtImage.vue'
import Icon from './Icon.vue'

/** Desktop episode list. A shows episode photography; B uses a typographic index. */
const props = defineProps<{ seriesId: string; currentId: string }>()
const emit = defineEmits<{ go: [id: string] }>()
const list = ref<HTMLElement>()

const series = computed(() => api.series(props.seriesId)!)
const summary = computed(() => seriesSummary(series.value))
const rows = computed(() =>
  series.value.episodeIds.map((id, i) => {
    const v = api.video(id)!
    const access = listAccess(id)
    const decision = (['free', 'covered', 'preview', 'locked', 'restricted'].includes(access.state) ? access : api.peekAccess(id)) as AccessDecision
    const p = me.value.progress[id]
    const state: EpisodeState = episodeState(id, props.currentId, p, decision)
    const price = decision.state === 'preview' || decision.state === 'locked' ? Math.min(...decision.offers.map((o) => o.pricePoints)) : 0
    const open = decision.state === 'free' || decision.state === 'covered'
    return { v, n: i + 1, state, decision, price, open, progress: p && !p.completed ? p.position / v.durationSec : 0 }
  }),
)
/** Index after which coverage stops, to draw the bundle boundary. */
const boundary = computed(() => {
  const r = rows.value
  for (let i = 0; i < r.length - 1; i++) if (r[i].open && !r[i + 1].open && r.slice(i + 1).every((x) => !x.open)) return i
  return -1
})
const ownedGrant = computed(() => me.value.grants.find((g) => g.source === 'collection' && series.value.episodeIds.includes(g.coversVideoIds[0])))

const stateText: Record<EpisodeState, string> = { watched: 'Watched', current: 'Now playing', available: 'Available', preview: 'Preview', locked: 'Locked' }

onMounted(async () => {
  await nextTick()
  list.value?.querySelector('[aria-current="true"]')?.scrollIntoView({ block: 'center' })
})
watch(() => props.currentId, async () => {
  await nextTick()
  list.value?.querySelector('[aria-current="true"]')?.scrollIntoView({ block: 'nearest', behavior: 'smooth' })
})
</script>

<template>
  <section class="flex min-h-0 flex-col overflow-hidden rounded-[var(--r-card)] bg-surface ring-1 ring-line da:rounded-[10px]" aria-labelledby="episodes-heading">
    <header class="border-b border-line px-4 pt-4 pb-3.5 db:px-5 db:pt-5">
      <p class="text-[11.5px] font-semibold tracking-[0.1em] text-faint uppercase">Series · {{ series.episodeIds.length }} episodes</p>
      <h2 id="episodes-heading" class="mt-1 text-[16px] font-semibold db:display-b db:text-[24px] db:leading-tight">{{ series.title }}</h2>
      <p class="mt-1.5 text-[13px] text-muted" data-testid="series-ownership">
        <template v-if="ownedGrant">You own {{ ownedGrant.label.split('·').pop()!.trim() }} as a fixed bundle.</template>
        <template v-else>{{ summary.label }}.</template>
      </p>
    </header>
    <ol ref="list" class="min-h-0 flex-1 overflow-y-auto py-1.5" data-testid="episode-list">
      <template v-for="(r, i) in rows" :key="r.v.id">
        <li>
          <button
            class="group flex w-full items-center gap-3 px-3 py-2 text-left transition hover:bg-raised db:gap-4 db:px-5 db:py-3"
            :class="r.state === 'current' && 'bg-accent-soft hover:bg-accent-soft'"
            :aria-current="r.state === 'current' ? 'true' : undefined"
            :aria-label="`Episode ${r.n}, ${r.v.title}, ${clock(r.v.durationSec)}, ${stateText[r.state]}${r.price ? `, from ${points(r.price)}` : ''}`"
            :data-state="r.state"
            :data-testid="`episode-${r.n}`"
            @click="emit('go', r.v.id)"
          >
            <!-- A: episode photography -->
            <div class="relative w-[54px] shrink-0 overflow-hidden rounded-[5px] db:hidden">
              <ArtImage :spec="r.v.art" frame="portrait" :class="(r.state === 'locked' || r.state === 'preview') && 'opacity-55 grayscale-[.5]'" />
              <span v-if="r.state === 'locked' || r.state === 'preview'" class="absolute inset-0 grid place-items-center text-white"><Icon name="lock" :size="16" /></span>
              <span v-if="r.state === 'watched'" class="absolute inset-0 grid place-items-center bg-black/45 text-white"><Icon name="check" :size="18" /></span>
              <span v-if="r.state === 'current'" class="eq absolute inset-0 flex items-end justify-center gap-[3px] bg-black/35 pb-3" aria-hidden="true">
                <span class="h-3 w-[3px] rounded bg-accent" /><span class="h-3 w-[3px] rounded bg-accent" /><span class="h-3 w-[3px] rounded bg-accent" />
              </span>
              <span v-if="r.progress" class="absolute inset-x-0 bottom-0 h-[3px] bg-white/25"><span class="block h-full bg-accent" :style="{ width: `${r.progress * 100}%` }" /></span>
            </div>
            <!-- B: typographic numeral -->
            <span class="hidden w-9 shrink-0 text-right display-b text-[30px] leading-none font-[400] tabular db:block" :class="r.state === 'locked' || r.state === 'preview' ? 'text-faint' : r.state === 'current' ? 'text-accent' : 'text-ink'">{{ r.n }}</span>
            <span class="min-w-0 flex-1">
              <span class="block text-[12px] text-faint db:hidden">Episode {{ r.n }}</span>
              <span class="block truncate text-[14px] leading-snug font-medium db:text-[15px]" :class="r.state === 'current' ? 'text-accent db:text-ink' : ''">{{ r.v.title }}</span>
              <span class="mt-0.5 flex items-center gap-1.5 text-[12.5px] text-muted">
                <span class="tabular">{{ clock(r.v.durationSec) }}</span>
                <span aria-hidden="true">·</span>
                <span v-if="r.state === 'watched'" class="inline-flex items-center gap-1"><Icon name="check" :size="13" />Watched</span>
                <span v-else-if="r.state === 'current'" class="font-semibold text-accent">{{ r.decision.state === 'preview' ? 'Previewing' : r.decision.state === 'locked' ? 'Selected · locked' : 'Now playing' }}</span>
                <span v-else-if="r.state === 'preview'" class="inline-flex items-center gap-1 font-medium text-ink"><Icon name="eye" :size="13" />Preview {{ clock(r.decision.state === 'preview' ? r.decision.previewSec : 0) }}</span>
                <span v-else-if="r.state === 'locked'" class="inline-flex items-center gap-1"><Icon name="lock" :size="13" />No preview</span>
                <span v-else>{{ r.decision.state === 'free' ? 'Free' : 'Included' }}</span>
                <span v-if="r.progress && r.state !== 'current'" class="tabular hidden db:inline">· {{ Math.round(r.progress * 100) }}% watched</span>
              </span>
            </span>
            <span v-if="r.price" class="tabular shrink-0 rounded-full px-2 py-0.5 text-[12px] font-semibold ring-1 ring-line-strong db:rounded-[3px]">{{ r.price }} pts</span>
          </button>
        </li>
        <li v-if="i === boundary" class="mx-3 my-2 flex items-center gap-2 rounded-[6px] bg-canvas px-3 py-2 text-[12.5px] text-muted ring-1 ring-line db:mx-5" data-testid="bundle-boundary">
          <Icon name="lock" :size="15" class="text-faint" />
          <span>Your access ends after Episode {{ r.n }}. Episodes {{ r.n + 1 }}–{{ rows.length }} need a separate unlock.</span>
        </li>
      </template>
    </ol>
  </section>
</template>
