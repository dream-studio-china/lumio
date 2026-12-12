<script setup lang="ts">
import { ui } from '@/state/ui'
</script>

<template>
  <div class="pointer-events-none fixed inset-x-0 bottom-[calc(var(--safe-bottom)+20px)] z-[60] flex justify-center px-4" aria-live="polite" role="status">
    <p
      v-if="ui.toast.text"
      :key="ui.toast.id"
      class="rise max-w-md rounded-full bg-[#1A1714] px-4 py-2.5 text-center text-[13.5px] font-medium text-white shadow-xl ring-1 ring-white/10 da:bg-[#EDEBE6] da:text-[#0C0D10] db:rounded-[4px]"
      data-testid="toast"
    >
      {{ ui.toast.text }}
    </p>
  </div>
</template>
