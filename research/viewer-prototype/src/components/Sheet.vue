<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'

/** Native modal dialog: focus is trapped, Escape closes, focus returns to the opener. Bottom sheet on phones. */
const props = defineProps<{ open: boolean; label: string; wide?: boolean }>()
const emit = defineEmits<{ close: [] }>()
const el = ref<HTMLDialogElement>()
let opener: HTMLElement | null = null

function sync(open: boolean) {
  const d = el.value
  if (!d) return
  if (open && !d.open) {
    opener = document.activeElement as HTMLElement | null
    d.showModal()
  } else if (!open && d.open) {
    d.close()
    opener?.focus?.()
  }
}
watch(() => props.open, sync)
onMounted(() => sync(props.open))
function backdrop(e: MouseEvent) {
  if (e.target === el.value) emit('close')
}
</script>

<template>
  <dialog
    ref="el"
    :aria-label="label"
    class="m-0 mt-auto max-h-[92dvh] w-full max-w-none overflow-hidden rounded-t-[18px] bg-raised p-0 text-ink shadow-[0_-20px_60px_rgb(0_0_0/.35)] ring-1 ring-line outline-none sm:m-auto sm:max-h-[86dvh] sm:rounded-[14px] sm:shadow-[0_30px_80px_rgb(0_0_0/.45)] db:rounded-t-[10px] db:sm:rounded-[8px]"
    :class="wide ? 'sm:w-[40rem]' : 'sm:w-[30rem]'"
    @cancel.prevent="emit('close')"
    @click="backdrop"
  >
    <div v-if="open" class="flex max-h-[inherit] flex-col pb-[var(--safe-bottom)]">
      <div class="mx-auto mt-2 h-1 w-10 shrink-0 rounded-full bg-line-strong sm:hidden" aria-hidden="true" />
      <slot />
    </div>
  </dialog>
</template>
