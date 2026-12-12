<script setup lang="ts">
import { useRoute, useRouter } from 'vue-router'

const route = useRoute()
const router = useRouter()
const cats = [
  ['all', 'All'],
  ['series', 'Series'],
  ['free', 'Free'],
  ['drama', 'Drama'],
  ['travel', 'Travel'],
  ['cooking', 'Cooking'],
  ['documentary', 'Documentary'],
  ['independent', 'Independent creators'],
] as const
const current = () => (route.query.c as string) || 'all'
function choose(c: string) {
  void router.replace({ name: 'browse', query: { ...route.query, c: c === 'all' ? undefined : c } })
}
</script>

<template>
  <nav aria-label="Categories" class="scrollbar-none -mx-4 overflow-x-auto px-4 sm:mx-0 sm:px-0">
    <ul class="flex w-max gap-2 db:gap-0 db:border-b db:border-line">
      <li v-for="[id, label] in cats" :key="id">
        <button
          class="min-h-10 rounded-full px-3.5 text-[13.5px] font-medium whitespace-nowrap transition da:bg-surface da:text-muted da:ring-1 da:ring-line da:hover:text-ink db:relative db:min-h-12 db:rounded-none db:px-4 db:text-[14.5px] db:text-muted db:hover:text-ink"
          :class="current() === id && 'da:bg-ink! da:text-canvas! da:ring-ink db:text-ink! db:font-semibold db:after:absolute db:after:inset-x-4 db:after:-bottom-px db:after:h-[3px] db:after:bg-accent'"
          :aria-pressed="current() === id"
          :data-testid="`cat-${id}`"
          @click="choose(id)"
        >
          {{ label }}
        </button>
      </li>
    </ul>
  </nav>
</template>
