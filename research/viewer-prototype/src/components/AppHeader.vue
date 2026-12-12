<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import LumioMark from './LumioMark.vue'
import AccountMenu from './AccountMenu.vue'
import Icon from './Icon.vue'
import { isImmersive } from '@/state/viewport'

const route = useRoute()
const router = useRouter()
const input = ref<HTMLInputElement>()
const q = ref((route.query.q as string) ?? '')

watch(() => route.query.q, (v) => (q.value = (v as string) ?? ''))

let t: number | undefined
function onInput() {
  clearTimeout(t)
  t = window.setTimeout(() => {
    const query = { ...route.query, q: q.value || undefined, focus: undefined }
    if (route.name === 'browse') void router.replace({ name: 'browse', query })
    else void router.push({ name: 'browse', query })
  }, 160)
}
function clear() {
  q.value = ''
  onInput()
  input.value?.focus()
}
function onKey(e: KeyboardEvent) {
  if (e.key === '/' && document.activeElement?.tagName !== 'INPUT') {
    e.preventDefault()
    input.value?.focus()
  }
}
onMounted(() => {
  window.addEventListener('keydown', onKey)
  if (route.query.focus === 'search') input.value?.focus()
})
</script>

<template>
  <header class="sticky top-0 z-40 border-b border-line bg-canvas/88 backdrop-blur-xl pt-[var(--safe-top)]">
    <div class="mx-auto flex h-14 max-w-[1520px] items-center gap-3 px-4 sm:gap-6 sm:px-8 db:h-[68px] db:max-w-[1320px]">
      <RouterLink :to="{ name: 'browse' }" class="flex min-h-10 shrink-0 items-center rounded" aria-label="Lumio home">
        <LumioMark wordmark :size="26" />
      </RouterLink>
      <form role="search" class="relative mx-auto w-full max-w-[560px]" @submit.prevent="onInput">
        <label for="site-search" class="sr-only">Search Lumio</label>
        <Icon name="search" :size="18" class="pointer-events-none absolute top-1/2 left-3.5 -translate-y-1/2 text-faint" />
        <input
          id="site-search"
          ref="input"
          v-model="q"
          type="search"
          autocomplete="off"
          placeholder="Search titles, creators, episodes"
          class="h-10 w-full rounded-full bg-surface pr-10 pl-10 text-[14px] text-ink ring-1 ring-line outline-none placeholder:text-faint focus:ring-2 focus:ring-accent [&::-webkit-search-cancel-button]:hidden db:h-11 db:rounded-[4px] db:bg-raised"
          data-testid="search"
          @input="onInput"
        />
        <button v-if="q" type="button" class="absolute top-1/2 right-1.5 grid size-8 -translate-y-1/2 place-items-center rounded-full text-muted hover:bg-raised" aria-label="Clear search" @click="clear">
          <Icon name="close" :size="16" />
        </button>
      </form>
      <RouterLink
        v-if="isImmersive"
        :to="{ name: 'feed' }"
        class="grid size-10 shrink-0 place-items-center rounded-full ring-1 ring-line"
        aria-label="Switch to the Discover feed"
        data-testid="switch-feed"
        ><Icon name="portrait" :size="19"
      /></RouterLink>
      <AccountMenu class="shrink-0" />
    </div>
  </header>
</template>
