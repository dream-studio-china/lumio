<script setup lang="ts">
import { computed } from 'vue'
import { api } from '@/data'
import { episodeState, resumeEpisode } from '@/domain/access'
import { me, listAccess } from '@/state/viewer'
import type { AccessDecision } from '@/domain/types'

/**
 * B's series signature: every episode as a cell, with what the viewer owns bracketed
 * above. It makes the purchase scope visible before anyone opens a title.
 */
const props = defineProps<{ seriesId: string; size?: 'md' | 'lg' }>()
const series = computed(() => api.series(props.seriesId)!)
const current = computed(() => resumeEpisode(series.value, me.value.progress))
const cells = computed(() =>
  series.value.episodeIds.map((id, i) => {
    const raw = listAccess(id)
    const d = (['free', 'covered', 'preview', 'locked', 'restricted'].includes(raw.state) ? raw : api.peekAccess(id)) as AccessDecision
    return { id, n: i + 1, state: episodeState(id, current.value, me.value.progress[id], d), open: d.state === 'free' || d.state === 'covered', source: d.state === 'covered' ? d.grant.source : d.state }
  }),
)
/** Contiguous runs of the same access source, labeled above the cells. */
const runs = computed(() => {
  const out: { from: number; to: number; label: string; open: boolean }[] = []
  for (const c of cells.value) {
    const label = c.source === 'free' ? 'Free' : c.source === 'collection' ? 'Owned bundle' : c.source === 'subscription' ? 'Subscription' : c.source === 'title' ? 'Owned' : 'Locked'
    const last = out[out.length - 1]
    if (last && last.label === label) last.to = c.n
    else out.push({ from: c.n, to: c.n, label, open: c.open })
  }
  return out
})
const summary = computed(() => runs.value.map((r) => `${r.label}: episode${r.from === r.to ? ` ${r.from}` : `s ${r.from}–${r.to}`}`).join('. '))
</script>

<template>
  <div class="w-full" role="img" :aria-label="`Episode access. ${summary}.`" data-testid="episode-ribbon">
    <div class="flex gap-[3px]" aria-hidden="true">
      <div v-for="r in runs" :key="r.from" :style="{ flex: r.to - r.from + 1 }" class="min-w-0">
        <p class="truncate border-b pb-1 text-[11px] font-semibold tracking-[0.06em] uppercase" :class="r.open ? 'border-ink text-ink' : 'border-line-strong text-faint'">
          {{ r.label }} <span class="tabular font-normal">{{ r.from === r.to ? r.from : `${r.from}–${r.to}` }}</span>
        </p>
      </div>
    </div>
    <ol class="mt-1.5 flex gap-[3px]" aria-hidden="true">
      <li
        v-for="c in cells"
        :key="c.id"
        class="flex-1 rounded-[2px]"
        :class="[
          size === 'lg' ? 'h-7' : 'h-5',
          {
            'bg-ink': c.state === 'watched',
            'bg-accent': c.state === 'current',
            'ring-1 ring-inset ring-ink/60': c.state === 'available',
            'ring-1 ring-inset ring-line-strong [background:repeating-linear-gradient(135deg,var(--c-accent-soft)_0_3px,transparent_3px_6px)]': c.state === 'preview',
            'bg-line': c.state === 'locked',
          },
        ]"
      />
    </ol>
  </div>
</template>
