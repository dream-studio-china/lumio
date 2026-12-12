<script setup lang="ts">
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api } from '@/data'
import { me } from '@/state/viewer'
import { categoryLabel } from '@/domain/format'
import AppHeader from '@/components/AppHeader.vue'
import CategoryTabs from '@/components/CategoryTabs.vue'
import VideoCard from '@/components/VideoCard.vue'
import ContinueCard from '@/components/ContinueCard.vue'
import SeriesShelf from '@/components/SeriesShelf.vue'
import Icon from '@/components/Icon.vue'

const route = useRoute()
const router = useRouter()
const text = computed(() => ((route.query.q as string) ?? '').trim())
const cat = computed(() => (route.query.c as string) || 'all')
const filtering = computed(() => !!text.value || cat.value !== 'all')

const all = computed(() => {
  void me.value.account.id
  return api.works()
})
const results = computed(() => {
  void me.value.account.id
  return api.works({ text: text.value, category: cat.value })
})
const standalone = computed(() => all.value.filter((w) => w.kind === 'video'))
const continuing = computed(() => {
  void me.value.progress
  return api.continueWatching().slice(0, 5)
})
const greeting = computed(() => {
  const h = new Date().getHours()
  const part = h < 12 ? 'Good morning' : h < 19 ? 'Good afternoon' : 'Good evening'
  return me.value.account.kind === 'guest' ? `${part}.` : `${part}, ${me.value.account.firstName}.`
})
const today = new Date().toLocaleDateString('en-US', { weekday: 'long', month: 'long', day: 'numeric' })
const resultsLabel = computed(() => {
  const n = results.value.length
  const scope = cat.value === 'all' ? '' : cat.value === 'free' ? ' free' : cat.value === 'series' ? ' series' : ` in ${categoryLabel[cat.value]}`
  return text.value ? `${n} result${n === 1 ? '' : 's'}${scope} for “${text.value}”` : `${n} title${n === 1 ? '' : 's'}${scope}`
})
function clearFilters() {
  void router.replace({ name: 'browse' })
}
const keyOf = (w: import('@/data/adapter').Work) => (w.kind === 'video' ? w.video.id : w.series.id)
</script>

<template>
  <div class="min-h-full">
    <AppHeader />
    <main class="mx-auto max-w-[1520px] px-4 pb-20 sm:px-8 db:max-w-[1320px]" data-testid="browse">
      <h1 class="sr-only">Browse Lumio</h1>
      <!-- B masthead: a dateline, not a hero banner -->
      <div class="hidden items-baseline justify-between gap-6 pt-7 pb-4 db:flex">
        <p class="display-b text-[30px] leading-tight font-[420] sm:text-[34px]">{{ greeting }}</p>
        <p class="hidden text-[12px] font-semibold tracking-[0.14em] text-muted uppercase sm:block">{{ today }} · {{ me.account.regionLabel }}</p>
      </div>
      <div class="sticky top-[calc(56px+var(--safe-top))] z-30 -mx-4 bg-canvas/90 px-4 py-3 backdrop-blur-xl sm:-mx-8 sm:px-8 db:static db:mx-0 db:bg-transparent db:px-0 db:py-0 db:backdrop-blur-none">
        <CategoryTabs />
      </div>

      <template v-if="filtering">
        <div class="mt-5 mb-4 flex items-baseline justify-between gap-4 db:mt-8">
          <h2 class="text-[15px] font-semibold db:display-b db:text-[28px] db:font-[480]" aria-live="polite" data-testid="results-label">{{ resultsLabel }}</h2>
          <button class="min-h-9 text-[13px] font-medium text-muted underline-offset-2 hover:text-ink hover:underline" @click="clearFilters">Clear</button>
        </div>
        <div v-if="results.length" class="grid gap-x-4 gap-y-7 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 da:min-[1340px]:grid-cols-5 db:gap-x-8 db:gap-y-12 db:xl:grid-cols-3" data-testid="results">
          <VideoCard v-for="w in results" :key="keyOf(w)" :work="w" />
        </div>
        <div v-else class="mx-auto mt-16 max-w-md text-center" data-testid="no-results">
          <Icon name="search" :size="28" class="mx-auto text-faint" />
          <p class="mt-3 text-[16px] font-semibold db:display-b db:text-[24px]">Nothing matches yet</p>
          <p class="mt-1 text-[14px] text-muted">Try a creator, a place or a dish. Episode titles are searchable too.</p>
          <button class="mt-4 min-h-10 rounded-full px-4 text-[14px] font-semibold ring-1 ring-line-strong hover:bg-surface db:rounded-[4px]" @click="clearFilters">Show everything</button>
        </div>
      </template>

      <template v-else>
        <section v-if="continuing.length" class="mt-5 db:mt-9" aria-labelledby="continue-heading" data-testid="continue-row">
          <div class="mb-3 flex items-baseline justify-between db:mb-5 db:border-b db:border-ink db:pb-3">
            <h2 id="continue-heading" class="text-[15px] font-semibold db:display-b db:text-[34px] db:leading-none db:font-[500]">Continue watching</h2>
            <p class="text-[12.5px] text-faint db:text-[13.5px] db:text-muted">Picks up where you stopped, on any device</p>
          </div>
          <div class="scrollbar-none -mx-4 flex snap-x gap-4 overflow-x-auto px-4 sm:mx-0 sm:grid sm:grid-cols-3 sm:overflow-visible sm:px-0 lg:grid-cols-4 xl:grid-cols-5 db:gap-8 db:xl:grid-cols-4">
            <ContinueCard
              v-for="(c, i) in continuing"
              :key="c.kind === 'visible' ? c.video.id : c.key"
              :item="c"
              class="w-[72vw] shrink-0 snap-start sm:w-auto"
              :class="i >= 4 && 'db:hidden db:xl:hidden'"
            />
          </div>
        </section>

        <div class="mt-9 db:mt-16"><SeriesShelf :works="all" /></div>

        <section class="mt-10 db:mt-16" aria-labelledby="latest-heading">
          <div class="mb-3 flex items-baseline justify-between db:mb-6 db:border-b db:border-ink db:pb-3">
            <h2 id="latest-heading" class="text-[15px] font-semibold db:display-b db:text-[34px] db:leading-none db:font-[500]">Films, trips and kitchens</h2>
            <p class="text-[12.5px] text-faint db:text-[13.5px] db:text-muted">Standalone works from independent creators</p>
          </div>
          <div class="grid gap-x-4 gap-y-7 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 da:min-[1340px]:grid-cols-5 db:gap-x-8 db:gap-y-12 db:xl:grid-cols-3" data-testid="grid">
            <VideoCard v-for="w in standalone" :key="keyOf(w)" :work="w" />
          </div>
        </section>
      </template>
    </main>
  </div>
</template>
