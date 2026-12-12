<script setup lang="ts">
import { computed } from 'vue'
import { RouterLink } from 'vue-router'
import { api } from '@/data'
import type { Work } from '@/data/adapter'
import { direction } from '@/state/direction'
import { resumeEpisode } from '@/domain/access'
import { categoryLabel, remaining } from '@/domain/format'
import { episodeNumber, me, seriesSummary } from '@/state/viewer'
import type { Series } from '@/domain/types'
import ArtImage from './ArtImage.vue'
import EpisodeRibbon from './EpisodeRibbon.vue'
import Icon from './Icon.vue'

/**
 * Series discovery.
 * A: compact tiles led by the poster and a strip of upcoming episode stills.
 * B: an editorial desk where each series shows its full episode run and what the viewer owns.
 */
const props = defineProps<{ works: Work[] }>()
const list = computed(() => props.works.filter((w): w is Extract<Work, { kind: 'series' }> => w.kind === 'series'))

function info(s: Series) {
  const resumeId = resumeEpisode(s, me.value.progress)
  const v = api.video(resumeId)!
  const p = me.value.progress[resumeId]
  const n = episodeNumber(v)!
  const started = !!p && !p.completed && p.position > 0
  return {
    v,
    n,
    cta: started ? `Resume Episode ${n}` : n > 1 ? `Continue with Episode ${n}` : 'Start Episode 1',
    left: started ? remaining(v.durationSec, p.position) : '',
    upcoming: s.episodeIds.slice(n - 1, n + 3).map((id) => api.video(id)!),
    creator: api.creator(s.creatorId)!,
    summary: seriesSummary(s),
  }
}
</script>

<template>
  <section v-if="list.length" aria-labelledby="series-heading" data-testid="series-shelf">
    <!-- A ------------------------------------------------------------- -->
    <template v-if="direction === 'a'">
      <div class="mb-3 flex items-baseline justify-between">
        <h2 id="series-heading" class="text-[15px] font-semibold">Series</h2>
        <p class="text-[12.5px] text-faint">Watch in story order. Progress follows each episode.</p>
      </div>
      <div class="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        <article v-for="w in list" :key="w.series.id" class="flex gap-3.5 rounded-[10px] bg-surface p-3 ring-1 ring-line">
          <RouterLink :to="{ name: 'watch', params: { videoId: info(w.series).v.id } }" class="w-[104px] shrink-0 rounded-[6px]" :aria-label="`${info(w.series).cta}, ${w.series.title}`">
            <ArtImage :spec="w.series.art" frame="poster" class="rounded-[6px]" />
          </RouterLink>
          <div class="flex min-w-0 flex-1 flex-col">
            <p class="text-[11.5px] text-faint">{{ categoryLabel[w.series.category] }} · {{ w.series.episodeIds.length }} episodes · {{ w.series.status === 'complete' ? 'Complete' : w.series.releaseNote }}</p>
            <h3 class="mt-0.5 truncate text-[15px] font-semibold">
              <RouterLink :to="{ name: 'watch', params: { videoId: info(w.series).v.id } }" class="hover:underline">{{ w.series.title }}</RouterLink>
            </h3>
            <p class="truncate text-[12.5px] text-muted">{{ info(w.series).creator.name }} · {{ info(w.series).summary.label }}</p>
            <ol class="mt-2.5 grid grid-cols-4 gap-1.5" :aria-label="`Next episodes of ${w.series.title}`">
              <li v-for="(e, k) in info(w.series).upcoming" :key="e.id">
                <RouterLink :to="{ name: 'watch', params: { videoId: e.id } }" class="block rounded-[4px]" :aria-label="`Episode ${episodeNumber(e)}: ${e.title}`">
                  <ArtImage :spec="e.art" :frame="w.series.orientation === 'portrait' ? 'square' : 'landscape'" :content="w.series.orientation" class="rounded-[4px]" :class="k === 0 && 'ring-2 ring-accent'">
                    <span class="tabular absolute bottom-0.5 left-1 text-[10.5px] font-semibold text-white [text-shadow:0_1px_2px_#000]">{{ episodeNumber(e) }}</span>
                  </ArtImage>
                </RouterLink>
              </li>
            </ol>
            <RouterLink
              :to="{ name: 'watch', params: { videoId: info(w.series).v.id } }"
              class="mt-auto inline-flex min-h-9 items-center gap-1.5 self-start pt-2 text-[13px] font-semibold text-accent hover:underline"
            >
              <Icon name="play" :size="14" />{{ info(w.series).cta }}<span v-if="info(w.series).left" class="font-normal text-faint">· {{ info(w.series).left }}</span>
            </RouterLink>
          </div>
        </article>
      </div>
    </template>

    <!-- B ------------------------------------------------------------- -->
    <template v-else>
      <div class="mb-6 flex items-end justify-between gap-6 border-b border-ink pb-3">
        <h2 id="series-heading" class="display-b text-[34px] leading-none font-[500]">The series desk</h2>
        <p class="max-w-sm text-right text-[13.5px] text-muted">Every episode at a glance. Brackets show what you already own.</p>
      </div>
      <div class="grid gap-x-10 gap-y-10 lg:grid-cols-12">
        <article
          v-for="(w, i) in list"
          :key="w.series.id"
          class="grid gap-5"
          :class="i === 0 ? 'sm:grid-cols-[200px_1fr] lg:col-span-7 lg:row-span-2 lg:grid-cols-[220px_1fr] lg:border-r lg:border-line lg:pr-10' : 'sm:grid-cols-[180px_1fr] lg:col-span-5 lg:grid-cols-1 xl:grid-cols-[170px_1fr]'"
          data-testid="series-module"
        >
          <RouterLink :to="{ name: 'watch', params: { videoId: info(w.series).v.id } }" class="block self-start" :aria-label="`${info(w.series).cta}, ${w.series.title}`">
            <ArtImage :spec="w.series.art" :frame="i === 0 ? 'poster' : 'landscape'" :content="i === 0 ? 'portrait' : w.series.orientation" class="rounded-[3px] shadow-[0_18px_40px_-18px_rgb(26_23_20/.55)]" />
          </RouterLink>
          <div class="min-w-0">
            <p class="text-[11.5px] font-semibold tracking-[0.12em] text-accent uppercase">
              {{ categoryLabel[w.series.category] }} · {{ w.series.episodeIds.length }} episodes · {{ w.series.status === 'complete' ? 'Complete' : 'New on Fridays' }}
            </p>
            <h3 class="mt-2 display-b leading-[1.02] font-[520]" :class="i === 0 ? 'text-[44px]' : 'text-[27px]'">
              <RouterLink :to="{ name: 'watch', params: { videoId: info(w.series).v.id } }" class="hover:underline decoration-1 underline-offset-4">{{ w.series.title }}</RouterLink>
            </h3>
            <p class="mt-1.5 text-[13.5px] text-muted">by {{ info(w.series).creator.name }}</p>
            <p v-if="i === 0" class="mt-4 max-w-[38ch] display-b text-[19px] leading-snug font-[380] text-ink/85 italic">{{ w.series.synopsis }}</p>
            <div class="mt-5"><EpisodeRibbon :series-id="w.series.id" :size="i === 0 ? 'lg' : 'md'" /></div>
            <div class="mt-5 flex flex-wrap items-center gap-x-4 gap-y-2">
              <RouterLink
                :to="{ name: 'watch', params: { videoId: info(w.series).v.id } }"
                class="inline-flex min-h-11 items-center gap-2 rounded-[4px] bg-ink px-4 text-[14px] font-semibold text-canvas hover:bg-black"
              >
                <Icon name="play" :size="15" />{{ info(w.series).cta }}
              </RouterLink>
              <span class="text-[13px] text-muted">
                <template v-if="info(w.series).left">{{ info(w.series).left }} · </template>{{ info(w.series).v.title }}
              </span>
            </div>
          </div>
        </article>
      </div>
    </template>
  </section>
</template>
