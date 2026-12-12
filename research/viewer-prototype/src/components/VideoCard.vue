<script setup lang="ts">
import { computed } from 'vue'
import { RouterLink } from 'vue-router'
import { api } from '@/data'
import type { Work } from '@/data/adapter'
import { ago, categoryLabel, clock, compact } from '@/domain/format'
import { episodeNumber, me } from '@/state/viewer'
import ArtImage from './ArtImage.vue'
import AccessBadge from './AccessBadge.vue'
import Avatar from './Avatar.vue'
import Icon from './Icon.vue'

const props = defineProps<{ work: Work }>()
const base = computed(() => (props.work.kind === 'video' ? props.work.video : props.work.series))
const target = computed(() => (props.work.kind === 'video' ? props.work.video : props.work.episode))
const creator = computed(() => api.creator(base.value.creatorId)!)
const progress = computed(() => {
  const p = me.value.progress[target.value.id]
  return p && !p.completed ? p.position / target.value.durationSec : 0
})
const title = computed(() => base.value.title)
const views = computed(() => (props.work.kind === 'video' ? props.work.video.views : props.work.series.episodeIds.reduce((n, id) => n + (api.video(id)?.views ?? 0), 0)))
</script>

<template>
  <article class="group relative" data-testid="video-card" :data-work="work.kind === 'video' ? work.video.id : work.series.id">
    <RouterLink :to="{ name: 'watch', params: { videoId: target.id } }" class="block rounded-[var(--r-card)] focus-visible:outline-offset-4">
      <div class="relative">
        <!-- Series read as a stack in A -->
        <template v-if="work.kind === 'series'">
          <span class="absolute inset-x-3 -top-1.5 h-3 rounded-t-[var(--r-card)] bg-raised ring-1 ring-line db:hidden" aria-hidden="true" />
          <span class="absolute inset-x-1.5 -top-[3px] h-3 rounded-t-[var(--r-card)] bg-line-strong db:hidden" aria-hidden="true" />
        </template>
        <ArtImage :spec="base.art" frame="landscape" :content="base.orientation" :alt="''" class="rounded-[var(--r-card)] transition duration-300 group-hover:brightness-110 db:group-hover:brightness-105">
          <span class="absolute top-2 left-2 flex gap-1.5"><AccessBadge :video-id="target.id" on-image /></span>
          <span
            v-if="work.kind === 'series'"
            class="tabular absolute right-2 bottom-2 inline-flex items-center gap-1 rounded bg-black/75 px-1.5 py-0.5 text-[11.5px] font-semibold text-white"
          >
            <Icon name="stack" :size="13" />{{ work.series.episodeIds.length }} episodes
          </span>
          <span v-else class="tabular absolute right-2 bottom-2 rounded bg-black/75 px-1.5 py-0.5 text-[11.5px] font-semibold text-white">{{ clock(work.video.durationSec) }}</span>
          <span v-if="base.orientation === 'portrait' && work.kind === 'video'" class="absolute right-2 top-2 grid size-6 place-items-center rounded bg-black/60 text-white" title="Vertical video">
            <Icon name="portrait" :size="14" />
            <span class="sr-only">Vertical video</span>
          </span>
          <span v-if="progress" class="absolute inset-x-0 bottom-0 h-[3px] bg-white/25"><span class="block h-full bg-accent" :style="{ width: `${progress * 100}%` }" /></span>
        </ArtImage>
      </div>
    </RouterLink>
    <div class="mt-2.5 flex gap-2.5 db:mt-3.5">
      <RouterLink :to="{ name: 'channel', params: { creatorId: creator.id } }" class="shrink-0 rounded-full db:hidden" :aria-label="creator.name">
        <Avatar :colors="creator.avatar" :initials="creator.initials" :size="30" />
      </RouterLink>
      <div class="min-w-0">
        <p class="hidden text-[11.5px] font-semibold tracking-[0.12em] text-accent uppercase db:block">
          {{ categoryLabel[base.category] }}<template v-if="work.kind === 'series'"> · Series</template>
        </p>
        <h3 class="line-clamp-2 text-[14px] leading-snug font-semibold db:mt-1 db:display-b db:text-[21px] db:leading-[1.15] db:font-[560]">
          <RouterLink :to="{ name: 'watch', params: { videoId: target.id } }" class="hover:underline">{{ title }}</RouterLink>
        </h3>
        <p v-if="work.kind === 'series' && episodeNumber(target)! > 1" class="mt-0.5 text-[12.5px] text-muted">Continue with Episode {{ episodeNumber(target) }}</p>
        <p class="mt-0.5 truncate text-[12.5px] text-muted db:mt-1.5 db:text-[13px]">
          <RouterLink :to="{ name: 'channel', params: { creatorId: creator.id } }" class="hover:text-ink">{{ creator.name }}</RouterLink>
        </p>
        <p class="tabular text-[12px] text-faint">{{ compact(views) }} views · {{ ago(target.publishedDaysAgo) }}</p>
      </div>
    </div>
  </article>
</template>
