<script setup lang="ts">
/** Original Lumio mark: a disc of light partly eclipsed, read as an aperture opening. */
defineProps<{ wordmark?: boolean; size?: number; tone?: 'auto' | 'light' }>()
</script>

<template>
  <span class="inline-flex items-center gap-2 select-none" :class="tone === 'light' ? 'text-white' : 'text-ink'">
    <svg :width="size ?? 26" :height="size ?? 26" viewBox="0 0 32 32" aria-hidden="true">
      <defs>
        <mask id="lumio-eclipse">
          <rect width="32" height="32" fill="white" />
          <circle cx="21.5" cy="11" r="9.5" fill="black" />
        </mask>
      </defs>
      <circle cx="16" cy="16" r="13.5" fill="var(--c-accent)" mask="url(#lumio-eclipse)" />
      <circle cx="21.5" cy="11" r="3" fill="var(--c-accent)" />
    </svg>
    <span
      v-if="wordmark"
      class="leading-none da:text-[19px] da:font-semibold da:tracking-[-0.03em] db:display-b db:text-[26px] db:font-[560] db:italic"
      >lumio</span
    >
  </span>
</template>
