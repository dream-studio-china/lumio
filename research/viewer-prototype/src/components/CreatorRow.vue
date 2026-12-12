<script setup lang="ts">
import { computed } from 'vue'
import { RouterLink } from 'vue-router'
import { api } from '@/data'
import { openAccess, toast } from '@/state/ui'
import { me } from '@/state/viewer'
import { coveringGrant } from '@/domain/access'
import { compact, date, points } from '@/domain/format'
import Avatar from './Avatar.vue'
import Icon from './Icon.vue'

/**
 * Following is free and never grants access. Subscribing is a paid, time-limited grant
 * with a disclosed scope. The two controls are labeled and styled differently on purpose.
 */
const props = defineProps<{ creatorId: string; size?: 'md' | 'lg'; actionsOnly?: boolean }>()
const creator = computed(() => api.creator(props.creatorId)!)
const following = computed(() => me.value.follows.includes(props.creatorId))
const sub = computed(() => (creator.value.subscriptionOfferId ? api.offer(creator.value.subscriptionOfferId) : undefined))
const activeSub = computed(() => me.value.grants.find((g) => g.offerId === sub.value?.id && (g.endsAt ?? Infinity) > Date.now()))

function follow() {
  const on = api.toggleFollow(props.creatorId)
  toast(on ? `Following ${creator.value.name}. Following is free and unlocks nothing.` : `Unfollowed ${creator.value.name}`)
}
function subscribe() {
  if (!sub.value) return
  const target = sub.value.coversVideoIds.find((id) => !coveringGrant(me.value.grants as never, id, Date.now())) ?? sub.value.coversVideoIds[0]
  openAccess(target, { offerIds: [sub.value.id], title: `Subscribe to ${creator.value.name}` })
}
</script>

<template>
  <div class="flex flex-wrap items-center gap-x-4 gap-y-3">
    <RouterLink v-if="!actionsOnly" :to="{ name: 'channel', params: { creatorId } }" class="group flex min-w-0 items-center gap-3 rounded">
      <Avatar :colors="creator.avatar" :initials="creator.initials" :size="size === 'lg' ? 48 : 40" />
      <span class="min-w-0">
        <span class="block truncate text-[15px] font-semibold group-hover:underline db:display-b db:text-[17px]">{{ creator.name }}</span>
        <span class="tabular block text-[12.5px] text-muted">{{ compact(creator.followers + (following ? 1 : 0)) }} followers</span>
      </span>
    </RouterLink>
    <div class="flex flex-wrap items-center gap-2">
      <button
        class="inline-flex min-h-10 items-center gap-1.5 rounded-[var(--r-control)] px-4 text-[14px] font-semibold ring-1 transition"
        :class="following ? 'bg-raised ring-line text-ink' : 'ring-line-strong text-ink hover:bg-raised'"
        :aria-pressed="following"
        data-testid="follow"
        @click="follow"
      >
        <Icon :name="following ? 'check' : 'plus'" :size="16" />{{ following ? 'Following' : 'Follow' }}
        <span class="text-[12px] font-normal text-faint">Free</span>
      </button>
      <template v-if="sub">
        <span
          v-if="activeSub"
          class="inline-flex min-h-10 items-center gap-1.5 rounded-[var(--r-control)] bg-positive-soft px-4 text-[13.5px] font-semibold text-positive"
          data-testid="subscribed"
        >
          <Icon name="check" :size="16" />Subscribed until {{ date(activeSub.endsAt!) }}
        </span>
        <button
          v-else
          class="inline-flex min-h-10 items-center gap-1.5 rounded-[var(--r-control)] bg-accent px-4 text-[14px] font-semibold text-accent-ink transition hover:brightness-110"
          data-testid="subscribe"
          @click="subscribe"
        >
          <Icon name="spark" :size="16" />Subscribe
          <span class="tabular font-normal opacity-85">· {{ points(sub.pricePoints) }} / 30 days</span>
        </button>
      </template>
    </div>
  </div>
</template>
