<script setup lang="ts">
import { RouterLink } from 'vue-router'
import { ui } from '@/state/ui'
import LumioMark from './LumioMark.vue'
import Icon from './Icon.vue'

/** Feed chrome. The Discover / Browse switch is always visible. */
defineProps<{ mode: 'feed' | 'watch'; videoId?: string }>()
const tab =
  'relative inline-flex min-h-11 items-center px-3.5 text-[15px] font-semibold transition da:text-white/70 da:hover:text-white db:rounded-[4px] db:px-3 db:text-[14px] db:text-[#554E46]'
const activeTab = 'da:text-white da:after:absolute da:after:inset-x-3.5 da:after:bottom-1.5 da:after:h-0.5 da:after:rounded da:after:bg-white db:bg-[#1A1714] db:text-white'
</script>

<template>
  <header
    class="on-stage pointer-events-none absolute inset-x-0 top-0 z-30 flex items-center gap-2 px-3 pt-[calc(var(--safe-top)+6px)] pb-6 scrim-top short:pt-[calc(var(--safe-top)+2px)] short:pb-3"
  >
    <RouterLink :to="{ name: 'browse' }" class="pointer-events-auto grid size-11 place-items-center rounded-full" aria-label="Lumio home">
      <LumioMark :size="24" tone="light" />
    </RouterLink>
    <nav aria-label="Viewing mode" class="pointer-events-auto mx-auto flex items-center db:rounded-[6px] db:p-1 db:paper-glass db:shadow-lg">
      <RouterLink
        :to="{ name: 'feed', params: videoId ? { videoId } : {} }"
        :class="[tab, mode === 'feed' && activeTab]"
        :aria-current="mode === 'feed' ? 'page' : undefined"
        data-testid="switch-feed"
        >Discover</RouterLink
      >
      <RouterLink :to="{ name: 'browse' }" :class="tab" data-testid="switch-browse">Browse</RouterLink>
    </nav>
    <RouterLink
      :to="{ name: 'browse', query: { focus: 'search' } }"
      class="pointer-events-auto grid size-11 place-items-center rounded-full text-white hover:bg-white/10 db:rounded-[6px] db:text-[#1A1714] db:paper-glass"
      aria-label="Search"
      ><Icon name="search" :size="21"
    /></RouterLink>
    <button
      class="pointer-events-auto grid size-11 place-items-center rounded-full text-white hover:bg-white/10 db:rounded-[6px] db:text-[#1A1714] db:paper-glass"
      aria-label="Playback details"
      :aria-pressed="ui.details"
      data-testid="details-toggle"
      @click="ui.details = !ui.details"
    >
      <Icon name="info" :size="20" />
    </button>
  </header>
</template>
