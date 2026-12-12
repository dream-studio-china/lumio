<script setup lang="ts">
import { computed } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import { api } from '@/data'
import { me } from '@/state/viewer'
import { compact } from '@/domain/format'
import AppHeader from '@/components/AppHeader.vue'
import ArtImage from '@/components/ArtImage.vue'
import Avatar from '@/components/Avatar.vue'
import CreatorRow from '@/components/CreatorRow.vue'
import VideoCard from '@/components/VideoCard.vue'
import SeriesShelf from '@/components/SeriesShelf.vue'

/** Standard channel. Identity, follow and subscription stay in the platform shell. */
const route = useRoute()
const creator = computed(() => api.creator(route.params.creatorId as string))
const works = computed(() => {
  void me.value.account.id
  return creator.value ? api.worksByCreator(creator.value.id) : []
})
const videos = computed(() => works.value.filter((w) => w.kind === 'video'))
const keyOf = (w: import('@/data/adapter').Work) => (w.kind === 'video' ? w.video.id : w.series.id)
</script>

<template>
  <div class="min-h-full">
    <AppHeader />
    <main v-if="creator" class="mx-auto max-w-[1520px] px-4 pb-20 sm:px-8 db:max-w-[1320px]" data-testid="channel">
      <ArtImage :spec="creator.banner" frame="landscape" class="mt-4 rounded-[var(--r-card)] [aspect-ratio:7/1]! da:rounded-[12px]" />
      <div class="mt-5 flex flex-wrap items-start gap-5">
        <Avatar :colors="creator.avatar" :initials="creator.initials" :size="84" />
        <div class="min-w-0 flex-1">
          <h1 class="text-[24px] font-semibold db:display-b db:text-[44px] db:leading-none db:font-[520]">{{ creator.name }}</h1>
          <p class="tabular mt-1 text-[13.5px] text-muted">{{ creator.handle }} · {{ compact(creator.followers + (me.follows.includes(creator.id) ? 1 : 0)) }} followers · {{ creator.tagline }}</p>
          <p class="mt-3 max-w-[70ch] text-[14px] leading-relaxed">{{ creator.bio }}</p>
          <div class="mt-4"><CreatorRow :creator-id="creator.id" actions-only /></div>
          <p class="mt-2 text-[12.5px] text-faint">Following is free and adds new uploads to your feed. A subscription is a paid, time-limited unlock for the works it lists.</p>
        </div>
      </div>
      <div v-if="works.some((w) => w.kind === 'series')" class="mt-12"><SeriesShelf :works="works" /></div>
      <section v-if="videos.length" class="mt-12" aria-labelledby="works-heading">
        <h2 id="works-heading" class="mb-4 text-[15px] font-semibold db:display-b db:text-[30px] db:font-[500]">Works</h2>
        <div class="grid gap-x-4 gap-y-7 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 db:gap-x-8 db:xl:grid-cols-3">
          <VideoCard v-for="w in videos" :key="keyOf(w)" :work="w" />
        </div>
      </section>
    </main>
    <main v-else class="p-10 text-center">
      <p>Channel not found.</p>
      <RouterLink :to="{ name: 'browse' }" class="underline">Back to browse</RouterLink>
    </main>
  </div>
</template>
