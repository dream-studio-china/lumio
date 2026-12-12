<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { api } from '@/data'
import { invalidateAccess } from '@/state/access'
import { ui, toast } from '@/state/ui'
import { me } from '@/state/viewer'
import { dateTime, points } from '@/domain/format'
import Avatar from './Avatar.vue'
import Icon from './Icon.vue'

/** Synthetic account switcher with points balance and recent ledger entries. */
const root = ref<HTMLElement>()
const account = computed(() => me.value.account)
const ledger = computed(() => [...me.value.ledger].reverse().slice(0, 4))

function choose(id: string) {
  api.switchAccount(id)
  invalidateAccess()
  ui.accountMenu = false
  toast(`Viewing as ${api.snapshot().account.name}`)
}
function outside(e: MouseEvent) {
  if (ui.accountMenu && root.value && !root.value.contains(e.target as Node)) ui.accountMenu = false
}
function esc(e: KeyboardEvent) {
  if (e.key === 'Escape') ui.accountMenu = false
}
onMounted(() => {
  document.addEventListener('mousedown', outside)
  document.addEventListener('keydown', esc)
})
onBeforeUnmount(() => {
  document.removeEventListener('mousedown', outside)
  document.removeEventListener('keydown', esc)
})
</script>

<template>
  <div ref="root" class="relative">
    <button
      class="flex min-h-10 items-center gap-2 rounded-full py-1 pr-1 pl-3 transition hover:bg-raised db:rounded-[4px] db:ring-1 db:ring-line"
      :aria-expanded="ui.accountMenu"
      aria-haspopup="true"
      data-testid="account-button"
      @click="ui.accountMenu = !ui.accountMenu"
    >
      <span v-if="account.kind === 'member'" class="tabular text-[13px] font-semibold" data-testid="points-balance">{{ points(me.points) }}</span>
      <span v-else class="text-[13px] font-semibold">Sign in</span>
      <Avatar :colors="account.avatar" :initials="account.initials" :size="30" />
    </button>
    <div
      v-if="ui.accountMenu"
      class="rise absolute top-[calc(100%+8px)] right-0 z-50 w-[22rem] overflow-hidden rounded-[12px] bg-raised shadow-[0_24px_60px_rgb(0_0_0/.35)] ring-1 ring-line db:rounded-[6px]"
      role="menu"
    >
      <div class="border-b border-line p-4">
        <p class="text-[12px] font-semibold tracking-[0.08em] text-faint uppercase">Synthetic accounts</p>
        <p class="mt-1 text-[13px] text-muted">Prototype identities. Switching keeps each account's own grants, points and progress.</p>
      </div>
      <button
        v-for="a in api.accounts()"
        :key="a.id"
        role="menuitemradio"
        :aria-checked="a.id === account.id"
        class="flex w-full items-start gap-3 px-4 py-3 text-left transition hover:bg-surface"
        :data-testid="`account-${a.id}`"
        @click="choose(a.id)"
      >
        <Avatar :colors="a.avatar" :initials="a.initials" :size="34" />
        <span class="min-w-0 flex-1">
          <span class="flex items-center gap-2 text-[14px] font-semibold">{{ a.name }}<span class="text-[12px] font-normal text-faint">{{ a.regionLabel }}</span></span>
          <span class="mt-0.5 block text-[12.5px] leading-snug text-muted">{{ a.note }}</span>
        </span>
        <Icon v-if="a.id === account.id" name="check" :size="18" class="mt-1 text-accent" />
      </button>
      <div v-if="account.kind === 'member'" class="border-t border-line p-4">
        <p class="flex items-baseline justify-between text-[12px] font-semibold tracking-[0.08em] text-faint uppercase">
          Points activity <span class="tabular text-[13px] tracking-normal text-ink normal-case">{{ points(me.points) }}</span>
        </p>
        <ul v-if="ledger.length" class="mt-2 space-y-1.5" data-testid="ledger">
          <li v-for="e in ledger" :key="e.id" class="flex justify-between gap-3 text-[12.5px]">
            <span class="min-w-0 truncate text-muted">{{ e.label }} · {{ dateTime(e.at) }}</span>
            <span class="tabular shrink-0 font-semibold">{{ e.points }}</span>
          </li>
        </ul>
        <p v-else class="mt-2 text-[12.5px] text-muted">No points spent in this session.</p>
      </div>
    </div>
  </div>
</template>
