<script setup lang="ts">
import { computed } from 'vue'
import { RouterLink } from 'vue-router'
import { api } from '@/data'
import { neutralUri } from '@/art/generate'
import { direction } from '@/state/direction'
import { remaining } from '@/domain/format'
import { episodeNumber } from '@/state/viewer'
import type { Progress, Video } from '@/domain/types'
import ArtImage from './ArtImage.vue'
import Icon from './Icon.vue'

const props = defineProps<{ item: { kind: 'visible'; video: Video; progress: Progress } | { kind: 'redacted'; key: string; progress: Progress } }>()
const v = computed(() => (props.item.kind === 'visible' ? props.item.video : undefined))
const series = computed(() => (v.value?.seriesId ? api.series(v.value.seriesId) : undefined))
const ratio = computed(() => (v.value ? props.item.progress.position / v.value.durationSec : 0))
const neutral = neutralUri(640, 360, direction === 'a')
</script>

<template>
  <article v-if="v" class="group" data-testid="continue-card" :data-video-id="v.id">
    <RouterLink :to="{ name: 'watch', params: { videoId: v.id } }" class="block rounded-[var(--r-card)]">
      <ArtImage :spec="v.art" frame="landscape" :content="v.orientation" class="rounded-[var(--r-card)] transition group-hover:brightness-110">
        <span class="absolute inset-0 grid place-items-center opacity-0 transition group-hover:opacity-100">
          <span class="grid size-12 place-items-center rounded-full bg-black/55 text-white backdrop-blur"><Icon name="play" :size="22" /></span>
        </span>
        <span class="tabular absolute right-2 bottom-2.5 rounded bg-black/75 px-1.5 py-0.5 text-[11.5px] font-semibold text-white">{{ remaining(v.durationSec, item.progress.position) }}</span>
        <span class="absolute inset-x-0 bottom-0 h-1 bg-white/25"><span class="block h-full bg-accent" :style="{ width: `${ratio * 100}%` }" /></span>
      </ArtImage>
    </RouterLink>
    <div class="mt-2 db:mt-3">
      <p v-if="series" class="text-[12px] font-medium text-accent db:text-[11.5px] db:font-semibold db:tracking-[0.12em] db:uppercase">Episode {{ episodeNumber(v) }} of {{ series.episodeIds.length }}</p>
      <h3 class="line-clamp-1 text-[14px] font-semibold db:display-b db:text-[20px] db:font-[560]">
        <RouterLink :to="{ name: 'watch', params: { videoId: v.id } }" class="hover:underline">{{ series ? series.title : v.title }}</RouterLink>
      </h3>
      <p class="truncate text-[12.5px] text-muted">{{ series ? v.title : api.creator(v.creatorId)!.name }}</p>
    </div>
  </article>
  <article v-else class="opacity-90" data-testid="continue-redacted">
    <div class="relative overflow-hidden rounded-[var(--r-card)] ring-1 ring-line" style="aspect-ratio: 16 / 9">
      <img :src="neutral" alt="" class="absolute inset-0 h-full w-full object-cover" />
      <span class="absolute inset-0 grid place-items-center text-faint"><Icon name="globe" :size="28" /></span>
    </div>
    <div class="mt-2 db:mt-3">
      <h3 class="text-[14px] font-semibold db:display-b db:text-[20px]">Unavailable in your region</h3>
      <p class="text-[12.5px] text-muted">A title in your history can't be shown here.</p>
    </div>
  </article>
</template>
