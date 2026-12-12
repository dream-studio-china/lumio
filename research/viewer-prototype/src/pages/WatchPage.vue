<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { api } from '@/data'
import { accessOf } from '@/state/access'
import { controls } from '@/state/player'
import { openEpisodes, ui, toast } from '@/state/ui'
import { isCompactLandscape, isImmersive } from '@/state/viewport'
import { ago, compact } from '@/domain/format'
import { nextInSeries, previousInSeries } from '@/domain/access'
import { episodeNumber, grantPhrase, me } from '@/state/viewer'
import AppHeader from '@/components/AppHeader.vue'
import WatchStage from '@/components/WatchStage.vue'
import ImmersiveItem from '@/components/ImmersiveItem.vue'
import ImmersiveTopBar from '@/components/ImmersiveTopBar.vue'
import EpisodeList from '@/components/EpisodeList.vue'
import RelatedList from '@/components/RelatedList.vue'
import CreatorRow from '@/components/CreatorRow.vue'
import Icon from '@/components/Icon.vue'

const route = useRoute()
const router = useRouter()
const id = computed(() => route.params.videoId as string)
const video = computed(() => api.video(id.value))
const series = computed(() => (video.value?.seriesId ? api.series(video.value.seriesId) : undefined))
const access = computed(() => accessOf(id.value))
const hidden = computed(() => !!video.value?.redacted || (access.value?.state === 'restricted' && !access.value.disclose))
const stage = ref<InstanceType<typeof WatchStage>>()

function go(next: string) {
  void router.push({ name: 'watch', params: { videoId: next } })
}

const saved = computed(() => me.value.saved.includes(id.value))
const liked = computed(() => me.value.liked.includes(id.value))
async function share() {
  const url = `${location.origin}${location.pathname.split('/').slice(0, 2).join('/')}/watch/${id.value}`
  try {
    await navigator.clipboard.writeText(url)
    toast('Link copied. It opens the title page and checks access again.')
  } catch {
    toast(url)
  }
}

function onKey(e: KeyboardEvent) {
  const t = e.target as HTMLElement
  if (isImmersive.value || t.closest('input, textarea, dialog[open]') || ui.access.open || ui.episodes.open || e.metaKey || e.ctrlKey || e.altKey) return
  if (t.getAttribute('role') === 'slider') return
  const s = series.value
  switch (e.key) {
    case ' ':
    case 'k':
      if (t.tagName === 'BUTTON' || t.tagName === 'A') return
      controls.toggle()
      break
    case 'j':
      controls.skip(-10)
      break
    case 'l':
      controls.skip(10)
      break
    case 'ArrowLeft':
      controls.skip(-5)
      break
    case 'ArrowRight':
      controls.skip(5)
      break
    case 'n':
      if (s && nextInSeries(s, id.value)) go(nextInSeries(s, id.value)!)
      break
    case 'P':
      if (s && previousInSeries(s, id.value)) go(previousInSeries(s, id.value)!)
      break
    case 'e':
      if (s) openEpisodes(s.id, id.value, go)
      break
    case 'f':
      stage.value?.fullscreen()
      break
    case 'i':
      ui.details = !ui.details
      break
    default:
      return
  }
  e.preventDefault()
}
onMounted(() => window.addEventListener('keydown', onKey))
onBeforeUnmount(() => window.removeEventListener('keydown', onKey))

const accessNote = computed(() => {
  const a = access.value
  if (!a || a.state === 'checking') return 'Checking your access…'
  if (a.state === 'free') return episodeNumber(video.value!) ? 'Free episode. It does not unlock the rest of the series.' : 'Free to watch.'
  if (a.state === 'covered') return `${grantPhrase(a.grant)}. Replays never charge again.`
  if (a.state === 'preview') return 'Not included in what you own. A free preview is available.'
  if (a.state === 'locked') return 'Not included in what you own. No preview for this one.'
  if (a.state === 'unknown') return "We couldn't confirm your access. Retry from the player."
  return 'Not available in your region.'
})
</script>

<template>
  <div v-if="!video" class="grid min-h-full place-items-center p-8 text-center">
    <div>
      <p class="text-[18px] font-semibold">This title doesn't exist</p>
      <RouterLink :to="{ name: 'browse' }" class="mt-3 inline-block underline">Back to browse</RouterLink>
    </div>
  </div>

  <!-- Portrait phone: immersive player for this title -->
  <main v-else-if="isImmersive" class="fixed inset-0 bg-black" data-testid="watch-immersive">
    <h1 class="sr-only">{{ hidden ? 'Unavailable title' : video.title }}</h1>
    <ImmersiveTopBar mode="watch" :video-id="id" />
    <ImmersiveItem :key="'watch'" :video-id="id" :active="true" @go="go" />
  </main>

  <!-- Phone held sideways: full-bleed player, whole frame visible -->
  <main v-else-if="isCompactLandscape" class="fixed inset-0 bg-black" data-testid="watch-landscape">
    <h1 class="sr-only">{{ hidden ? 'Unavailable title' : video.title }}</h1>
    <WatchStage ref="stage" :video-id="id" fill @go="go" />
    <div class="on-stage pointer-events-none absolute inset-x-0 top-0 z-20 flex items-center gap-2 px-[calc(var(--safe-left)+8px)] pt-[calc(var(--safe-top)+6px)] pb-6 scrim-top">
      <RouterLink :to="{ name: 'browse' }" class="pointer-events-auto grid size-11 place-items-center rounded-full text-white hover:bg-white/10" aria-label="Back to browse"><Icon name="back" :size="20" /></RouterLink>
      <p class="truncate text-[14px] font-semibold text-white">
        <template v-if="hidden">Unavailable title</template>
        <template v-else-if="series">{{ series.title }} · Episode {{ episodeNumber(video) }}</template>
        <template v-else>{{ video.title }}</template>
      </p>
      <RouterLink :to="{ name: 'feed', params: { videoId: id } }" class="pointer-events-auto ml-auto inline-flex min-h-11 items-center rounded-full px-3 text-[13px] font-semibold text-white ring-1 ring-white/30">Discover</RouterLink>
    </div>
  </main>

  <!-- Desktop and tablet -->
  <div v-else class="min-h-full">
    <AppHeader />
    <main class="mx-auto grid max-w-[1520px] gap-6 px-4 pt-5 pb-16 sm:px-8 lg:grid-cols-[minmax(0,1fr)_380px] db:max-w-[1440px] db:gap-10 db:pt-8" data-testid="watch-desktop">
      <div class="min-w-0">
        <WatchStage ref="stage" :video-id="id" @go="go" />
        <template v-if="!hidden">
          <div class="mt-4 db:mt-6">
            <p v-if="series" class="text-[13px] font-medium text-accent db:text-[12px] db:font-semibold db:tracking-[0.12em] db:uppercase">
              <RouterLink :to="{ name: 'watch', params: { videoId: series.episodeIds[0] } }" class="hover:underline">{{ series.title }}</RouterLink> · Episode {{ episodeNumber(video) }} of {{ series.episodeIds.length }}
            </p>
            <h1 class="mt-0.5 text-[20px] leading-snug font-semibold db:mt-2 db:display-b db:text-[40px] db:leading-[1.05] db:font-[520]" data-testid="watch-title">{{ video.title }}</h1>
            <p class="tabular mt-1 text-[13px] text-muted db:mt-2">{{ compact(video.views) }} views · {{ ago(video.publishedDaysAgo) }} · Rated {{ video.rating }}</p>
          </div>
          <div class="mt-4 flex flex-wrap items-center justify-between gap-4 border-y border-line py-3.5 db:mt-6">
            <CreatorRow :creator-id="video.creatorId" />
            <div class="flex items-center gap-1.5">
              <button class="inline-flex min-h-10 items-center gap-1.5 rounded-[var(--r-control)] px-3.5 text-[13.5px] font-medium ring-1 ring-line hover:bg-surface" :aria-pressed="liked" @click="api.toggleLike(id)">
                <Icon name="heart" :size="17" :filled="liked" /><span class="tabular">{{ compact(video.likes + (liked ? 1 : 0)) }}</span>
              </button>
              <button
                class="inline-flex min-h-10 items-center gap-1.5 rounded-[var(--r-control)] px-3.5 text-[13.5px] font-medium ring-1 ring-line hover:bg-surface"
                :aria-pressed="saved"
                data-testid="save"
                @click="toast(api.toggleSave(id) ? 'Saved to your library. Saving does not unlock paid episodes.' : 'Removed from your library')"
              >
                <Icon name="bookmark" :size="17" :filled="saved" />{{ saved ? 'Saved' : 'Save' }}
              </button>
              <button class="inline-flex min-h-10 items-center gap-1.5 rounded-[var(--r-control)] px-3.5 text-[13.5px] font-medium ring-1 ring-line hover:bg-surface" @click="share">
                <Icon name="share" :size="17" />Share
              </button>
            </div>
          </div>
          <div class="mt-4 grid gap-4 rounded-[var(--r-card)] bg-surface p-4 ring-1 ring-line md:grid-cols-[1fr_auto] da:rounded-[10px] db:bg-transparent db:p-0 db:ring-0">
            <p class="max-w-[68ch] text-[14px] leading-relaxed db:display-b db:text-[19px] db:leading-[1.5] db:font-[380]">{{ video.description }}</p>
            <p class="flex items-start gap-2 text-[13px] text-muted md:max-w-[17rem]" data-testid="access-note">
              <Icon :name="access?.state === 'covered' || access?.state === 'free' ? 'check' : 'lock'" :size="16" class="mt-0.5 shrink-0" />{{ accessNote }}
            </p>
          </div>
        </template>
        <div v-else class="mt-5">
          <h1 class="text-[20px] font-semibold db:display-b db:text-[32px]">Unavailable title</h1>
          <p class="mt-1 text-[14px] text-muted">Details are hidden because this title isn't offered in your region.</p>
        </div>
      </div>
      <aside class="min-w-0 lg:sticky lg:top-[calc(80px+var(--safe-top))] lg:self-start">
        <EpisodeList v-if="series && !hidden" :series-id="series.id" :current-id="id" class="lg:max-h-[calc(100dvh-104px)]" @go="go" />
        <RelatedList v-else-if="!hidden" :video-id="id" />
      </aside>
    </main>
  </div>
</template>
