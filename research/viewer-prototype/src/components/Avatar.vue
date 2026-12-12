<script setup lang="ts">
defineProps<{ colors: [string, string]; initials: string; size?: number }>()
</script>

<template>
  <span
    class="inline-grid shrink-0 place-items-center rounded-full font-semibold text-white"
    :style="{
      width: `${size ?? 32}px`,
      height: `${size ?? 32}px`,
      fontSize: `${Math.round((size ?? 32) * 0.36)}px`,
      background: `linear-gradient(135deg, ${colors[0]}, ${colors[1]})`,
      textShadow: '0 1px 2px rgb(0 0 0 / .35)',
    }"
    aria-hidden="true"
    >{{ initials }}</span
  >
</template>
