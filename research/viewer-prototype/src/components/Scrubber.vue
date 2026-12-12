<script setup lang="ts">
import { computed, ref } from 'vue'
import { clock } from '@/domain/format'

/**
 * Seek bar spanning the whole title. During a preview the playable part is limited to
 * the preview and the remainder is drawn as locked, so the boundary is visible up front.
 */
const props = defineProps<{ time: number; duration: number; limit?: number; label: string; thin?: boolean }>()
const emit = defineEmits<{ seek: [t: number] }>()

const track = ref<HTMLDivElement>()
const dragging = ref(false)
const hover = ref<number | null>(null)
const max = computed(() => props.limit ?? props.duration)
const pct = (t: number) => `${props.duration ? Math.min(100, (t / props.duration) * 100) : 0}%`

function at(e: PointerEvent) {
  const r = track.value!.getBoundingClientRect()
  return Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)) * props.duration
}
function down(e: PointerEvent) {
  dragging.value = true
  ;(e.currentTarget as HTMLElement).setPointerCapture(e.pointerId)
  emit('seek', Math.min(max.value, at(e)))
}
function move(e: PointerEvent) {
  hover.value = at(e)
  if (dragging.value) emit('seek', Math.min(max.value, at(e)))
}
function key(e: KeyboardEvent) {
  const step = e.shiftKey ? 30 : 5
  const map: Record<string, number> = { ArrowLeft: -step, ArrowRight: step, ArrowDown: -step, ArrowUp: step }
  if (e.key in map) emit('seek', Math.min(max.value, props.time + map[e.key]))
  else if (e.key === 'Home') emit('seek', 0)
  else if (e.key === 'End') emit('seek', max.value)
  else return
  e.preventDefault()
  e.stopPropagation()
}
</script>

<template>
  <div
    ref="track"
    class="group relative flex cursor-pointer touch-none items-center"
    :class="thin ? 'h-6' : 'h-5'"
    role="slider"
    tabindex="0"
    :aria-label="label"
    :aria-valuemin="0"
    :aria-valuemax="Math.round(max)"
    :aria-valuenow="Math.round(time)"
    :aria-valuetext="`${clock(time)} of ${clock(duration)}${limit ? `, preview ends at ${clock(limit)}` : ''}`"
    data-testid="scrubber"
    @pointerdown="down"
    @pointermove="move"
    @pointerup="dragging = false"
    @pointerleave="hover = null"
    @keydown="key"
  >
    <div class="relative h-[3px] w-full overflow-hidden rounded-full bg-white/25 transition-[height] group-hover:h-[5px] group-focus-visible:h-[5px]">
      <div
        v-if="limit"
        class="absolute inset-y-0 right-0"
        :style="{ left: pct(limit), background: 'repeating-linear-gradient(135deg, rgb(255 255 255 / .28) 0 3px, transparent 3px 6px)' }"
      />
      <div class="absolute inset-y-0 left-0 da:bg-[#F4B740] db:bg-white" :style="{ width: pct(time) }" />
    </div>
    <div
      v-if="limit"
      class="absolute top-1/2 h-3 w-0.5 -translate-y-1/2 rounded bg-white"
      :style="{ left: pct(limit) }"
      aria-hidden="true"
    />
    <div
      class="absolute top-1/2 size-3 -translate-x-1/2 -translate-y-1/2 rounded-full bg-white opacity-0 shadow transition-opacity group-hover:opacity-100 group-focus-visible:opacity-100"
      :class="dragging && 'opacity-100'"
      :style="{ left: pct(time) }"
    />
    <div
      v-if="hover !== null"
      class="tabular pointer-events-none absolute -top-7 -translate-x-1/2 rounded bg-black/80 px-1.5 py-0.5 text-[11px] text-white"
      :style="{ left: pct(hover) }"
    >
      {{ clock(hover) }}<span v-if="limit && hover > limit"> · locked</span>
    </div>
  </div>
</template>
