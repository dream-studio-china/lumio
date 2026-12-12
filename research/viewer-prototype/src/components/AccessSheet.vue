<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { api } from '@/data'
import { accessOf, checkAccess, invalidateAccess } from '@/state/access'
import { closeAccess, notifyUnlocked, toast, ui } from '@/state/ui'
import { me, episodeNumber, grantPhrase } from '@/state/viewer'
import { newConfirmationId, type PurchaseResult } from '@/domain/commerce'
import { accessDuration, clock, dateTime, points } from '@/domain/format'
import type { Offer } from '@/domain/types'
import Sheet from './Sheet.vue'
import Icon from './Icon.vue'
import Avatar from './Avatar.vue'

/**
 * Unlock options and simulated points spending.
 * choose → review (explicit price, duration, scope, balance after) → spend → done.
 * Eligibility failures show Retry only. Nothing here runs without a button press.
 */
const step = ref<'choose' | 'review' | 'spending' | 'done' | 'failed'>('choose')
const selected = ref<string>()
const confirmationId = ref('')
const result = ref<PurchaseResult>()
const error = ref('')

const videoId = computed(() => ui.access.videoId)
const video = computed(() => api.video(videoId.value))
const view = computed(() => (videoId.value ? accessOf(videoId.value) : undefined))
const ep = computed(() => (video.value ? episodeNumber(video.value) : undefined))
const subject = computed(() => (ep.value ? `Episode ${ep.value}` : video.value?.title ?? ''))
const guest = computed(() => me.value.account.kind === 'guest')
const offers = computed<Offer[]>(() => {
  const v = view.value
  if (ui.access.offerIds) return ui.access.offerIds.map((id) => api.offer(id)!).filter(Boolean)
  if (v?.state === 'preview' || v?.state === 'locked') return [...v.offers].sort((a, b) => a.pricePoints - b.pricePoints)
  return []
})
const related = computed(() => (view.value?.state === 'preview' || view.value?.state === 'locked' ? view.value.related : []))
const offer = computed(() => offers.value.find((o) => o.id === selected.value))
const following = computed(() => !!video.value && me.value.follows.includes(video.value.creatorId))
const saved = computed(() => me.value.saved.includes(videoId.value))
const now = () => Date.now()

watch(
  () => ui.access.open,
  (open) => {
    if (!open) return
    step.value = 'choose'
    result.value = undefined
    error.value = ''
    if (videoId.value) void checkAccess(videoId.value)
  },
)
watch(
  offers,
  (list) => {
    if (!list.find((o) => o.id === selected.value)) selected.value = list.find((o) => o.pricePoints <= me.value.points)?.id ?? list[0]?.id
  },
  { immediate: true },
)

function kindLabel(o: Offer): string {
  return { 'title-permanent': 'Keep', 'title-timed': 'Pass', 'collection-fixed': 'Bundle', 'creator-subscription': 'Subscription' }[o.kind]
}
function accessText(o: Offer): string {
  if (!o.durationHours) return 'Yours to keep'
  return `${accessDuration(o.durationHours)}, until ${dateTime(now() + o.durationHours * 3_600_000)}`
}

function review() {
  if (!offer.value) return
  confirmationId.value = newConfirmationId()
  step.value = 'review'
}

async function spend() {
  if (!offer.value || step.value === 'spending') return
  step.value = 'spending'
  try {
    // The same confirmation ID is reused if this request is retried, so it can charge at most once.
    result.value = await api.purchase({ offerId: offer.value.id, videoId: videoId.value, confirmationId: confirmationId.value, quotedPoints: offer.value.pricePoints })
    if (result.value.status === 'granted' || result.value.status === 'already-covered') {
      invalidateAccess()
      await checkAccess(videoId.value, true)
      step.value = 'done'
    } else step.value = 'failed'
  } catch (e) {
    error.value = e instanceof Error ? e.message : 'The request failed.'
    step.value = 'failed'
  }
}

function signInAs(id: string) {
  api.switchAccount(id)
  invalidateAccess()
  void checkAccess(videoId.value, true)
  toast(`Signed in as ${api.snapshot().account.name} (synthetic)`)
}

function finish() {
  closeAccess()
  notifyUnlocked(videoId.value)
}

const primary =
  'inline-flex min-h-12 w-full items-center justify-center gap-2 rounded-full bg-accent px-5 text-[15px] font-semibold text-accent-ink transition hover:brightness-110 disabled:opacity-45 db:rounded-[4px] db:bg-ink db:text-canvas'
const secondary = 'inline-flex min-h-12 items-center justify-center gap-2 rounded-full px-5 text-[15px] font-medium ring-1 ring-line-strong hover:bg-surface db:rounded-[4px]'
</script>

<template>
  <Sheet :open="ui.access.open" :label="ui.access.title ?? `Unlock ${subject}`" @close="closeAccess">
    <div v-if="video" class="flex min-h-0 flex-col" data-testid="access-sheet" :data-step="step">
      <header class="flex items-start gap-3 border-b border-line px-5 pt-4 pb-4 sm:px-6 sm:pt-5">
        <div class="min-w-0 flex-1">
          <p class="text-[12px] font-semibold tracking-[0.08em] text-faint uppercase">
            {{ ui.access.title ? 'Creator subscription' : video.seriesId ? api.series(video.seriesId)!.title : 'Unlock' }}
          </p>
          <h2 class="mt-1 text-[19px] leading-snug font-semibold db:display-b db:text-[25px]">
            {{ ui.access.title ?? (step === 'done' ? `${subject} is unlocked` : `Unlock ${subject}`) }}
          </h2>
          <p v-if="ep && !ui.access.title" class="mt-0.5 text-[14px] text-muted">{{ video.title }} · <span class="tabular">{{ clock(video.durationSec) }}</span></p>
        </div>
        <button class="grid size-10 shrink-0 place-items-center rounded-full hover:bg-surface" aria-label="Close" @click="closeAccess"><Icon name="close" :size="20" /></button>
      </header>

      <div class="min-h-0 flex-1 overflow-y-auto px-5 py-4 sm:px-6">
        <!-- Eligibility unknown: Retry only. -->
        <div v-if="view?.state === 'unknown'" role="alert" data-testid="sheet-unknown">
          <p class="text-[15px] font-semibold">We couldn't confirm your access</p>
          <p class="mt-1 text-[14px] text-muted">{{ view.message }} Unlock options stay hidden until we know what you already have, so you're never charged twice.</p>
          <button class="mt-4" :class="secondary" data-testid="retry" @click="checkAccess(videoId, true)"><Icon name="retry" :size="18" />Retry</button>
        </div>

        <p v-else-if="!view || view.state === 'checking'" class="py-6 text-center text-[14px] text-muted" role="status">Checking what you already have…</p>

        <div v-else-if="view.state === 'restricted'">
          <p class="text-[15px]">This title isn't offered in your region.</p>
        </div>

        <!-- Already covered (free, owned or subscribed) and nothing else requested. -->
        <div v-else-if="(view.state === 'free' || view.state === 'covered') && step !== 'done' && !ui.access.offerIds" data-testid="sheet-covered">
          <p class="flex items-center gap-2 text-[15px] font-semibold text-positive"><Icon name="check" :size="18" />{{ view.state === 'free' ? 'This is free to watch.' : `${grantPhrase(view.grant)}.` }}</p>
          <p class="mt-1 text-[14px] text-muted">Nothing to buy. Playback won't charge you.</p>
        </div>

        <!-- Done -->
        <div v-else-if="step === 'done' && result" class="py-2" data-testid="sheet-done">
          <div class="flex items-start gap-3 rounded-[10px] bg-positive-soft p-4 text-positive db:rounded-[4px]">
            <Icon name="check" :size="22" />
            <div class="text-[14px]">
              <p class="font-semibold">{{ result.status === 'granted' ? `Spent ${points(-result.entry.points)}` : 'Already covered. Nothing was charged.' }}</p>
              <p v-if="result.status === 'granted'" class="mt-0.5 text-ink/80">
                {{ result.grant.label }} · {{ result.grant.endsAt ? `until ${dateTime(result.grant.endsAt)}` : 'yours to keep' }}. Balance
                <span class="tabular">{{ points(result.entry.balanceAfter) }}</span>.
              </p>
            </div>
          </div>
          <p class="mt-3 text-[12.5px] text-faint">Confirmation {{ confirmationId }}. Replays, rotation and reconnects use this grant without charging again.</p>
        </div>

        <!-- Failed -->
        <div v-else-if="step === 'failed'" role="alert" data-testid="sheet-failed">
          <template v-if="result?.status === 'insufficient'">
            <p class="text-[15px] font-semibold">Not enough points</p>
            <p class="mt-1 text-[14px] text-muted">This costs {{ points(result.price) }} and you have {{ points(result.balance) }}. Nothing was charged. Top-ups aren't part of this prototype.</p>
          </template>
          <template v-else-if="result?.status === 'quote-changed'">
            <p class="text-[15px] font-semibold">The price changed</p>
            <p class="mt-1 text-[14px] text-muted">It's now {{ points(result.price) }}. Nothing was charged. Review the new price to continue.</p>
          </template>
          <template v-else>
            <p class="text-[15px] font-semibold">That didn't go through</p>
            <p class="mt-1 text-[14px] text-muted">{{ error }} Nothing was charged.</p>
          </template>
        </div>

        <!-- Review: the explicit confirmation step -->
        <div v-else-if="step === 'review' || step === 'spending'" data-testid="sheet-review">
          <dl v-if="offer" class="divide-y divide-line rounded-[10px] ring-1 ring-line db:rounded-[4px]">
            <div class="flex justify-between gap-4 px-4 py-3"><dt class="text-muted">You get</dt><dd class="text-right font-medium">{{ offer.title }}</dd></div>
            <div class="flex justify-between gap-4 px-4 py-3"><dt class="text-muted">Access</dt><dd class="text-right font-medium" data-testid="review-duration">{{ accessText(offer) }}</dd></div>
            <div class="px-4 py-3 text-[13px] leading-relaxed text-muted">{{ offer.scopeNote }}</div>
            <div class="flex justify-between gap-4 px-4 py-3"><dt class="text-muted">Price</dt><dd class="tabular text-[17px] font-semibold" data-testid="review-price">{{ points(offer.pricePoints) }}</dd></div>
            <div class="flex justify-between gap-4 px-4 py-3">
              <dt class="text-muted">Balance</dt>
              <dd class="tabular">{{ points(me.points) }} → <span class="font-semibold">{{ points(me.points - offer.pricePoints) }}</span></dd>
            </div>
          </dl>
          <p class="mt-3 text-[12.5px] text-faint">Simulated points only. No money moves. Points are spent once, when you press the button below.</p>
        </div>

        <!-- Choose -->
        <div v-else>
          <section v-if="related.length || following || saved" class="mb-4 rounded-[10px] bg-surface p-3.5 text-[13.5px] ring-1 ring-line db:rounded-[4px]" aria-label="What you already have" data-testid="sheet-have">
            <p class="text-[12px] font-semibold tracking-[0.08em] text-faint uppercase">What you already have</p>
            <ul class="mt-2 space-y-1.5">
              <li v-for="g in related" :key="g.id" class="flex gap-2">
                <Icon name="check" :size="16" class="mt-0.5 text-positive" />
                <span><span class="font-medium">{{ g.label }}</span><span class="text-muted"> · doesn't include {{ subject }}</span></span>
              </li>
              <li v-if="following" class="flex gap-2 text-muted"><Icon name="user" :size="16" class="mt-0.5" />You follow this creator. Following is free and unlocks nothing.</li>
              <li v-if="saved" class="flex gap-2 text-muted"><Icon name="bookmark" :size="16" class="mt-0.5" />Saved to your library. Saving doesn't unlock it.</li>
            </ul>
          </section>
          <fieldset v-if="offers.length">
            <legend class="mb-2 text-[12px] font-semibold tracking-[0.08em] text-faint uppercase">Choose how to unlock</legend>
            <div class="space-y-2" role="radiogroup">
              <label
                v-for="o in offers"
                :key="o.id"
                class="flex cursor-pointer items-start gap-3 rounded-[10px] p-3.5 ring-1 transition db:rounded-[4px]"
                :class="[selected === o.id ? 'bg-accent-soft ring-2 ring-accent' : 'ring-line hover:bg-surface', !guest && o.pricePoints > me.points && 'opacity-60']"
                :data-testid="`offer-${o.id}`"
              >
                <input v-model="selected" type="radio" name="offer" :value="o.id" class="mt-1 size-4 accent-[var(--c-accent)]" />
                <span class="min-w-0 flex-1">
                  <span class="flex items-baseline justify-between gap-3">
                    <span class="font-semibold">{{ o.title.split('·').slice(1).join('·').trim() || o.title }}</span>
                    <span class="tabular shrink-0 font-semibold">{{ points(o.pricePoints) }}</span>
                  </span>
                  <span class="mt-0.5 flex flex-wrap gap-x-2 text-[12.5px] text-muted">
                    <span class="font-medium text-ink/80">{{ kindLabel(o) }}</span><span>·</span><span>{{ accessDuration(o.durationHours) }}</span>
                  </span>
                  <span class="mt-1 block text-[12.5px] leading-snug text-muted">{{ o.scopeNote }}</span>
                  <span v-if="!guest && o.pricePoints > me.points" class="mt-1 block text-[12.5px] font-medium text-warn">Needs {{ points(o.pricePoints - me.points) }} more</span>
                </span>
              </label>
            </div>
          </fieldset>
          <p v-else class="text-[14px] text-muted">There are no unlock options for this title right now.</p>
          <div v-if="guest" class="mt-4 rounded-[10px] bg-surface p-3.5 ring-1 ring-line db:rounded-[4px]" data-testid="sheet-signin">
            <p class="text-[14px] font-semibold">Sign in to unlock</p>
            <p class="mt-0.5 text-[13px] text-muted">Guests can watch free titles and previews. Choose a synthetic account to continue.</p>
            <div class="mt-3 flex flex-wrap gap-2">
              <button v-for="a in api.accounts().filter((x) => x.kind === 'member')" :key="a.id" class="inline-flex min-h-11 items-center gap-2 rounded-full py-1 pr-4 pl-1.5 ring-1 ring-line-strong hover:bg-raised db:rounded-[4px]" @click="signInAs(a.id)">
                <Avatar :colors="a.avatar" :initials="a.initials" :size="30" />{{ a.firstName }}
              </button>
            </div>
          </div>
        </div>
      </div>

      <footer class="flex gap-2 border-t border-line px-5 py-4 sm:px-6">
        <template v-if="view?.state === 'unknown' || view?.state === 'restricted' || !view || view.state === 'checking'">
          <button :class="secondary" class="w-full" @click="closeAccess">Close</button>
        </template>
        <template v-else-if="step === 'done' || ((view.state === 'free' || view.state === 'covered') && !ui.access.offerIds)">
          <button :class="primary" data-testid="sheet-play" @click="finish"><Icon name="play" :size="18" />{{ ui.access.title ? 'Done' : `Play ${subject}` }}</button>
        </template>
        <template v-else-if="step === 'review' || step === 'spending'">
          <button :class="secondary" :disabled="step === 'spending'" @click="step = 'choose'">Back</button>
          <button v-if="offer" :class="primary" class="flex-1" :disabled="step === 'spending'" data-testid="confirm-spend" @click="spend">
            {{ step === 'spending' ? 'Spending…' : `Spend ${points(offer.pricePoints)}` }}
          </button>
        </template>
        <template v-else-if="step === 'failed'">
          <button :class="secondary" class="w-full" @click="step = 'choose'">Back to options</button>
        </template>
        <template v-else>
          <button v-if="!guest" :class="primary" :disabled="!offer || offer.pricePoints > me.points" data-testid="review" @click="review">
            {{ offer ? `Review · ${points(offer.pricePoints)}` : 'Choose an option' }}
          </button>
          <button v-else :class="secondary" class="w-full" @click="closeAccess">Not now</button>
        </template>
      </footer>
    </div>
  </Sheet>
</template>
