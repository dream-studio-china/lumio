<script setup lang="ts">
import { computed } from 'vue'
import { RouterLink } from 'vue-router'
import { api } from '@/data'
import { controls, player } from '@/state/player'
import { openEpisodes, toast, ui } from '@/state/ui'
import { accessOf } from '@/state/access'
import { compact, clock } from '@/domain/format'
import { nextInSeries } from '@/domain/access'
import { episodeNumber, grantPhrase, me } from '@/state/viewer'
import PlayerSurface from './PlayerSurface.vue'
import EndCard from './EndCard.vue'
import Scrubber from './Scrubber.vue'
import PlaybackDetails from './PlaybackDetails.vue'
import Avatar from './Avatar.vue'
import Icon from './Icon.vue'

/** One full-height work in the portrait feed or a phone watch page. */
const props = defineProps<{ videoId: string; active: boolean; feed?: boolean; first?: boolean; last?: boolean }>()
const emit = defineEmits<{ go: [id: string]; step: [d: 1 | -1] }>()

const video = computed(() => api.video(props.videoId)!)
const creator = computed(() => api.creator(video.value.creatorId)!)
const series = computed(() => (video.value.seriesId ? api.series(video.value.seriesId) : undefined))
const ep = computed(() => episodeNumber(video.value))
const nextId = computed(() => (series.value ? nextInSeries(series.value, props.videoId) : undefined))
const mine = computed(() => props.active && player.videoId === props.videoId)
const access = computed(() => accessOf(props.videoId))
const following = computed(() => me.value.follows.includes(creator.value.id))
const saved = computed(() => me.value.saved.includes(props.videoId))
const liked = computed(() => me.value.liked.includes(props.videoId))

/** A gate card already explains the title, so the caption drops its description to make room. */
const gated = computed(() => {
  const a = access.value
  return !!a && (a.state === 'locked' || a.state === 'unknown' || a.state === 'restricted' || (a.state === 'preview' && mine.value && player.previewEnded))
})

const accessLine = computed(() => {
  const a = access.value
  if (!a || a.state === 'checking') return { text: 'Checking access', tone: 'muted' }
  if (a.state === 'free') return { text: ep.value ? 'Free episode' : 'Free to watch', tone: 'free' }
  if (a.state === 'covered') return { text: grantPhrase(a.grant), tone: 'owned' }
  if (a.state === 'preview') return { text: `Preview ${clock(a.previewSec)} · then unlock`, tone: 'preview' }
  if (a.state === 'locked') return { text: 'Locked · no preview', tone: 'locked' }
  if (a.state === 'unknown') return { text: 'Access unknown · retry', tone: 'locked' }
  return { text: 'Unavailable', tone: 'locked' }
})

function follow() {
  const on = api.toggleFollow(creator.value.id)
  toast(on ? `Following ${creator.value.name}. Following is free and unlocks nothing.` : `Unfollowed ${creator.value.name}`)
}
function save() {
  const on = api.toggleSave(props.videoId)
  toast(on ? 'Saved to your library. Saving does not unlock paid episodes.' : 'Removed from your library')
}
function like() {
  api.toggleLike(props.videoId)
}
async function share() {
  const url = `${location.origin}${location.pathname.split('/').slice(0, 2).join('/')}/watch/${props.videoId}`
  try {
    await navigator.clipboard.writeText(url)
    toast('Link copied. It opens the title page and checks access again.')
  } catch {
    toast(url)
  }
}

const rail =
  'flex flex-col items-center gap-1 text-[12px] font-medium text-white [text-shadow:0_1px_3px_rgb(0_0_0/.7)] short:gap-0'
const railBtn =
  'grid size-12 place-items-center rounded-full transition active:scale-95 da:bg-black/25 da:hover:bg-black/40 db:bg-[#FAF8F3]/92 db:text-[#1A1714] db:shadow-md db:[text-shadow:none] short:size-11'
</script>

<template>
  <section
    class="on-stage relative h-full w-full overflow-hidden bg-black"
    :aria-label="video.redacted ? 'Unavailable title' : series ? `${series.title}, episode ${ep}` : video.title"
    :data-testid="active ? 'active-item' : 'feed-item'"
    :data-video-id="videoId"
  >
    <PlayerSurface :video-id="videoId" :active="active" immersive />
    <button
      v-if="mine && player.kind && !player.previewEnded && !player.ended"
      class="absolute inset-0 z-0 cursor-default"
      :aria-label="player.playing ? 'Pause' : 'Play'"
      tabindex="-1"
      @click="controls.toggle()"
    />
    <div class="pointer-events-none absolute inset-x-0 bottom-0 h-[46%] scrim-bottom db:h-[30%]" />
    <EndCard v-if="mine && player.ended" class="z-20" :video-id="videoId" immersive @advance="(id) => emit('go', id)" @replay="controls.seek(0), controls.play()" />
    <PlaybackDetails v-if="active && ui.details" :video-id="videoId" class="top-[calc(var(--safe-top)+60px)]!" />

    <!-- Withheld title: no creator, caption, actions or duration. -->
    <div v-if="video.redacted" class="absolute bottom-[calc(var(--safe-bottom)+46px)] left-[calc(var(--safe-left)+12px)] z-10 db:rounded-[8px] db:p-3.5 db:paper-glass">
      <h2 class="text-[17px] font-semibold da:text-white db:display-b db:text-[21px]">Unavailable title</h2>
      <p class="mt-1 text-[13.5px] da:text-white/80 db:text-[#554E46]">Details are hidden in your region.</p>
    </div>
    <template v-else>
    <!-- Creator actions -->
    <div
      class="absolute right-[calc(var(--safe-right)+10px)] bottom-[calc(var(--safe-bottom)+92px)] z-10 flex flex-col items-center gap-3.5 short:bottom-[calc(var(--safe-bottom)+44px)] short:gap-2"
    >
      <RouterLink :to="{ name: 'channel', params: { creatorId: creator.id } }" :aria-label="`${creator.name} channel`" class="mb-1 block rounded-full ring-2 ring-white/90 short:hidden">
        <Avatar :colors="creator.avatar" :initials="creator.initials" :size="46" />
      </RouterLink>
      <div :class="rail">
        <button :class="railBtn" :aria-pressed="liked" :aria-label="liked ? 'Unlike' : 'Like'" @click="like">
          <Icon name="heart" :size="24" :filled="liked" :class="liked && 'text-[#FF6B6B]'" />
        </button>
        <span class="tabular short:hidden">{{ compact(video.likes + (liked ? 1 : 0)) }}</span>
      </div>
      <div :class="rail">
        <button :class="railBtn" :aria-pressed="saved" :aria-label="saved ? 'Remove from library' : 'Save to library'" data-testid="save" @click="save">
          <Icon name="bookmark" :size="23" :filled="saved" />
        </button>
        <span class="short:hidden">{{ saved ? 'Saved' : 'Save' }}</span>
      </div>
      <div v-if="series" :class="rail">
        <button :class="railBtn" aria-label="Episodes" aria-keyshortcuts="E" data-testid="open-episodes" @click="openEpisodes(series.id, videoId, (id) => emit('go', id))">
          <Icon name="list" :size="23" />
        </button>
        <span class="tabular short:hidden">{{ ep }}/{{ series.episodeIds.length }}</span>
      </div>
      <div :class="rail">
        <button :class="railBtn" aria-label="Copy link" @click="share"><Icon name="share" :size="22" /></button>
        <span class="short:hidden">Share</span>
      </div>
      <div v-if="feed" class="mt-1 flex flex-col overflow-hidden rounded-full ring-1 ring-white/20 da:bg-black/30 db:bg-[#FAF8F3]/92 db:text-[#1A1714] short:hidden">
        <button class="grid h-11 w-12 place-items-center text-white disabled:opacity-30 db:text-[#1A1714]" aria-label="Previous work" aria-keyshortcuts="ArrowUp" :disabled="first" data-testid="prev-work" @click="emit('step', -1)">
          <Icon name="up" :size="22" />
        </button>
        <span class="mx-3 h-px bg-white/25 db:bg-black/15" />
        <button class="grid h-11 w-12 place-items-center text-white disabled:opacity-30 db:text-[#1A1714]" aria-label="Next work" aria-keyshortcuts="ArrowDown" :disabled="last" data-testid="next-work" @click="emit('step', 1)">
          <Icon name="down" :size="22" />
        </button>
      </div>
    </div>

    <!-- Title, creator and series navigation -->
    <div
      class="absolute bottom-[calc(var(--safe-bottom)+46px)] left-[calc(var(--safe-left)+12px)] z-10 w-[calc(100%-96px-var(--safe-left)-var(--safe-right))] max-w-[34rem] short:bottom-[calc(var(--safe-bottom)+40px)] short:max-w-[calc(50%-24px)] db:rounded-[8px] db:p-3.5 db:paper-glass db:shadow-xl db:short:p-2.5"
    >
      <div class="-my-1.5 flex items-center gap-2">
        <RouterLink :to="{ name: 'channel', params: { creatorId: creator.id } }" class="flex min-h-11 min-w-0 items-center gap-2 font-semibold da:text-white da:[text-shadow:0_1px_3px_rgb(0_0_0/.6)]">
          <Avatar class="hidden short:inline-grid" :colors="creator.avatar" :initials="creator.initials" :size="26" />
          <span class="truncate text-[15px]">{{ creator.name }}</span>
        </RouterLink>
        <button
          class="relative min-h-8 shrink-0 rounded-full px-3 text-[13px] font-semibold transition before:absolute before:-inset-1.5 da:ring-1 da:ring-white/70 da:text-white db:rounded-[4px]"
          :class="following ? 'da:bg-white/15 db:bg-[#1A1714]/8 db:text-[#1A1714]' : 'da:bg-transparent db:bg-[#1A1714] db:text-white'"
          :aria-pressed="following"
          data-testid="follow"
          @click="follow"
        >
          {{ following ? 'Following' : 'Follow' }}
        </button>
      </div>
      <h2 class="mt-1 leading-snug da:text-[17px] da:font-semibold da:text-white da:[text-shadow:0_1px_4px_rgb(0_0_0/.6)] db:display-b db:text-[21px] db:font-[600] short:text-[15px]!">
        <template v-if="series">{{ series.title }}</template>
        <template v-else>{{ video.title }}</template>
      </h2>
      <p v-if="series" class="mt-0.5 text-[14px] da:text-white/90 db:text-[#554E46]">Episode {{ ep }} · {{ video.title }}</p>
      <p v-if="!gated" class="mt-1.5 line-clamp-2 text-[13.5px] leading-snug da:text-white/80 db:text-[#554E46] short:hidden">{{ video.description }}</p>
      <div class="mt-2.5 flex flex-wrap items-center gap-2 short:mt-1.5">
        <span
          class="inline-flex min-h-7 items-center gap-1.5 rounded-full px-2.5 text-[12.5px] font-medium db:rounded-[3px]"
          :class="{
            'da:bg-white/15 da:text-white db:bg-[#2C6E48]/12 db:text-[#2C6E48]': accessLine.tone === 'free' || accessLine.tone === 'owned',
            'da:bg-[#F4B740] da:text-[#1A1205] db:bg-[#C23E22] db:text-white': accessLine.tone === 'preview',
            'da:bg-black/50 da:text-white db:bg-[#1A1714] db:text-white': accessLine.tone === 'locked',
            'da:text-white/70 db:text-[#554E46]': accessLine.tone === 'muted',
          }"
          data-testid="access-line"
        >
          <Icon v-if="accessLine.tone === 'owned'" name="check" :size="14" />
          <Icon v-else-if="accessLine.tone === 'locked' || accessLine.tone === 'preview'" name="lock" :size="13" />
          {{ accessLine.text }}
        </span>
      </div>
      <div v-if="series" class="mt-2.5 flex gap-2 short:mt-1.5">
        <button
          class="inline-flex min-h-11 flex-1 items-center justify-center gap-1.5 rounded-full text-[13.5px] font-semibold da:bg-white/15 da:text-white da:backdrop-blur db:rounded-[4px] db:ring-1 db:ring-[#1A1714]/25 short:min-h-9"
          @click="openEpisodes(series.id, videoId, (id) => emit('go', id))"
        >
          <Icon name="grid" :size="16" />All episodes
        </button>
        <button
          v-if="nextId"
          class="inline-flex min-h-11 flex-1 items-center justify-center gap-1 rounded-full text-[13.5px] font-semibold da:bg-white da:text-black db:rounded-[4px] db:bg-[#1A1714] db:text-white short:min-h-9"
          aria-keyshortcuts="N"
          data-testid="next-episode"
          @click="emit('go', nextId)"
        >
          Next episode<Icon name="right" :size="16" />
        </button>
      </div>
    </div>

    <!-- Seek bar -->
    <div class="absolute inset-x-0 bottom-[var(--safe-bottom)] z-10 flex items-center gap-2.5 px-[calc(var(--safe-left)+14px)] pb-2.5 text-white">
      <span class="tabular w-10 text-[11.5px] text-white/85">{{ clock(mine ? player.time : 0) }}</span>
      <Scrubber
        class="flex-1"
        thin
        :time="mine ? player.time : 0"
        :duration="video.durationSec"
        :limit="mine && player.kind === 'preview' ? player.duration : undefined"
        :label="`Seek ${series ? `episode ${ep}` : video.title}`"
        @seek="controls.seek"
      />
      <span class="tabular w-10 text-right text-[11.5px] text-white/85">{{ clock(video.durationSec) }}</span>
    </div>
    </template>
  </section>
</template>
