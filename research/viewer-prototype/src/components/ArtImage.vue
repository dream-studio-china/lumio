<script setup lang="ts">
import { computed } from 'vue'
import { artUri, type ArtSpec } from '@/art/generate'

/**
 * Generated placeholder artwork. When a portrait work sits in a landscape frame (or the
 * reverse) the full image stays visible over a blurred extension of itself.
 */
const props = defineProps<{ spec: ArtSpec; frame: 'landscape' | 'portrait' | 'poster' | 'square'; content?: 'landscape' | 'portrait'; alt?: string }>()

const dims = { landscape: [640, 360], portrait: [360, 640], poster: [400, 600], square: [400, 400] } as const
const contentFrame = computed(() => props.content ?? (props.frame === 'portrait' || props.frame === 'poster' ? 'portrait' : 'landscape'))
const mismatch = computed(() => (props.frame === 'landscape') !== (contentFrame.value === 'landscape') && props.frame !== 'square')
const src = computed(() => {
  const [w, h] = mismatch.value ? dims[contentFrame.value] : dims[props.frame]
  return artUri(props.spec, w, h)
})
const ratio = { landscape: '16 / 9', portrait: '9 / 16', poster: '2 / 3', square: '1 / 1' }
</script>

<template>
  <div class="relative overflow-hidden bg-stage" :style="{ aspectRatio: ratio[frame] }">
    <template v-if="mismatch">
      <img :src="src" alt="" class="absolute inset-0 h-full w-full scale-125 object-cover opacity-70 blur-xl" />
      <img :src="src" :alt="alt ?? ''" class="absolute inset-0 h-full w-full object-contain" />
    </template>
    <img v-else :src="src" :alt="alt ?? ''" class="absolute inset-0 h-full w-full object-cover" />
    <slot />
  </div>
</template>
