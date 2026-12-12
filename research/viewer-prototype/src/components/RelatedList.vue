<script setup lang="ts">
import { computed } from 'vue'
import { RouterLink } from 'vue-router'
import { api } from '@/data'
import type { Work } from '@/data/adapter'
import { clock, compact } from '@/domain/format'
import ArtImage from './ArtImage.vue'
import AccessBadge from './AccessBadge.vue'

/** Standalone titles end in related works from the creator, never a fabricated episode list. */
const props = defineProps<{ videoId: string }>()
const video = computed(() => api.video(props.videoId)!)
const creator = computed(() => api.creator(video.value.creatorId)!)
const idOf = (w: Work) => (w.kind === 'video' ? w.video.id : w.episode.id)
const fromCreator = computed(() => api.worksByCreator(video.value.creatorId).filter((w) => idOf(w) !== props.videoId))
const similar = computed(() =>
  api
    .works()
    .filter((w) => (w.kind === 'video' ? w.video : w.series).category === video.value.category && idOf(w) !== props.videoId && !fromCreator.value.includes(w))
    .concat(api.works().filter((w) => (w.kind === 'video' ? w.video : w.series).category !== video.value.category))
    .filter((w) => idOf(w) !== props.videoId && !fromCreator.value.some((f) => idOf(f) === idOf(w)))
    .slice(0, 6),
)
const groups = computed(() => [
  { title: `More from ${creator.value.name}`, items: fromCreator.value },
  { title: 'You might also like', items: similar.value },
].filter((g) => g.items.length))
</script>

<template>
  <section class="space-y-6" aria-label="Related works" data-testid="related">
    <div v-for="g in groups" :key="g.title">
      <h2 class="mb-2.5 text-[14px] font-semibold db:display-b db:text-[22px]">{{ g.title }}</h2>
      <ul class="space-y-1">
        <li v-for="w in g.items" :key="idOf(w)">
          <RouterLink :to="{ name: 'watch', params: { videoId: idOf(w) } }" class="group -mx-2 flex gap-3 rounded-[8px] p-2 hover:bg-surface">
            <ArtImage
              :spec="w.kind === 'video' ? w.video.art : w.series.art"
              frame="landscape"
              :content="(w.kind === 'video' ? w.video : w.series).orientation"
              class="w-[150px] shrink-0 rounded-[var(--r-card)]"
            >
              <span class="tabular absolute right-1.5 bottom-1.5 rounded bg-black/75 px-1.5 py-0.5 text-[11px] font-semibold text-white">
                {{ w.kind === 'video' ? clock(w.video.durationSec) : `${w.series.episodeIds.length} episodes` }}
              </span>
            </ArtImage>
            <span class="min-w-0">
              <span class="line-clamp-2 text-[14px] leading-snug font-medium group-hover:underline db:display-b db:text-[16px]">{{ w.kind === 'video' ? w.video.title : w.series.title }}</span>
              <span class="mt-1 block truncate text-[12.5px] text-muted">{{ api.creator((w.kind === 'video' ? w.video : w.series).creatorId)!.name }}</span>
              <span class="mt-1 flex items-center gap-2 text-[12px] text-faint">
                <span v-if="w.kind === 'video'" class="tabular">{{ compact(w.video.views) }} views</span>
                <AccessBadge :video-id="idOf(w)" size="sm" />
              </span>
            </span>
          </RouterLink>
        </li>
      </ul>
    </div>
  </section>
</template>
