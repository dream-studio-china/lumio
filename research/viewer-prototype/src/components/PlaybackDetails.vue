<script setup lang="ts">
import { computed } from 'vue'
import { api } from '@/data'
import { accessOf } from '@/state/access'
import { player, sessionFor } from '@/state/player'
import { ui } from '@/state/ui'
import { clock } from '@/domain/format'
import Icon from './Icon.vue'

/** Reviewer-facing readout, in the spirit of a "stats for nerds" panel. */
const props = defineProps<{ videoId: string }>()
const s = computed(() => sessionFor(props.videoId))
const access = computed(() => {
  const a = accessOf(props.videoId)
  if (!a) return 'not checked'
  if (a.state === 'covered') return `covered · ${a.grant.source} · ${a.grant.label}`
  return a.state
})
const rows = computed(() => [
  ['Video ID', props.videoId],
  ['Viewing ID', s.value.viewingId ?? 'none yet'],
  ['Viewing kind', s.value.viewingKind ?? 'none'],
  ['Access', access.value],
  ['Position', `${clock(player.videoId === props.videoId ? player.time : s.value.position)}${player.kind === 'preview' ? ' (preview asset)' : ''}`],
  ['Media', player.simulated ? 'simulated timeline' : player.kind ? `synthetic clip · ${player.kind}` : 'not requested'],
  ['Account', `${api.snapshot().account.name} · ${api.snapshot().account.regionLabel}`],
])
</script>

<template>
  <div
    class="on-stage absolute top-3 right-3 z-30 w-[min(20rem,calc(100%-1.5rem))] rounded-[10px] bg-black/80 p-3 font-mono text-[11.5px] leading-relaxed text-white/90 ring-1 ring-white/15 backdrop-blur"
    data-testid="playback-details"
    role="region"
    aria-label="Playback details"
  >
    <div class="mb-1.5 flex items-center justify-between font-sans text-[12px] font-semibold">
      Playback details
      <button class="grid size-8 place-items-center rounded-full hover:bg-white/10" aria-label="Close playback details" @click="ui.details = false"><Icon name="close" :size="16" /></button>
    </div>
    <dl class="grid grid-cols-[6.5rem_1fr] gap-x-2">
      <template v-for="[k, v] in rows" :key="k">
        <dt class="text-white/55">{{ k }}</dt>
        <dd class="break-all" :data-testid="`detail-${k.toLowerCase().replace(/\s/g, '-')}`">{{ v }}</dd>
      </template>
    </dl>
  </div>
</template>
