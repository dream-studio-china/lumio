<script setup lang="ts">
import { computed } from 'vue'
import { badgeFor, listAccess } from '@/state/viewer'
import Icon from './Icon.vue'

const props = defineProps<{ videoId: string; size?: 'sm' | 'md'; onImage?: boolean }>()
const badge = computed(() => badgeFor(listAccess(props.videoId)))
</script>

<template>
  <span
    class="inline-flex shrink-0 items-center gap-1 rounded-full font-semibold whitespace-nowrap db:rounded-[3px]"
    :class="[
      size === 'sm' ? 'px-1.5 py-px text-[11px]' : 'px-2 py-0.5 text-[11.5px]',
      onImage
        ? {
            'bg-black/70 text-white': true,
            'da:bg-[#F4B740]! da:text-[#1A1205]! db:bg-[#C23E22]!': badge.tone === 'preview',
          }
        : {
            'bg-positive-soft text-positive': badge.tone === 'owned',
            'bg-raised text-muted ring-1 ring-line': badge.tone === 'free',
            'bg-accent-soft text-ink': badge.tone === 'preview' || badge.tone === 'locked',
            'text-faint': badge.tone === 'unknown' || badge.tone === 'restricted',
          },
    ]"
    :data-tone="badge.tone"
  >
    <Icon v-if="badge.tone === 'owned'" name="check" :size="12" />
    <Icon v-else-if="badge.tone === 'locked' || badge.tone === 'preview'" name="lock" :size="11" />
    {{ badge.text }}
  </span>
</template>
