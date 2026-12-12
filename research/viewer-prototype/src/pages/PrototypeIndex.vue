<script setup lang="ts">
/** Reviewer index. Lists both directions and scenario links. Not part of the viewer. */
const scenarios = [
  ['Catalog home', 'browse', 'Search, categories, Continue Watching, series and grid'],
  ['Portrait feed', 'feed', 'Open at 390 × 844. Swipe or use ArrowUp/ArrowDown between works'],
  ['Series watch page', 'watch/vid_tide_07', 'Ana resumes Episode 7 of the 20-episode drama'],
  ['Locked episode with preview', 'watch/vid_tide_11', 'Episode 11 sits outside the Episodes 1–10 bundle'],
  ['Locked episode without preview', 'watch/vid_tide_12', 'Poster and description only'],
  ['Standalone watch page', 'watch/vid_ferry', 'Related works instead of an episode list. First access check fails; Retry recovers'],
  ['Eligibility failure on a locked episode', 'watch/vid_tide_11?fault=vid_tide_11', 'Retry only. No purchase prompt while access is unknown'],
  ['Restricted title, details withheld', 'watch/vid_hotel', 'Ana is in Peru, where this title is not offered'],
] as const

/** Keep the reviewer index working when the site is served below a base path. */
const base = import.meta.env.BASE_URL
</script>

<template>
  <main class="mx-auto max-w-3xl px-6 py-14 text-[15px] leading-relaxed">
    <p class="text-[12px] font-semibold tracking-[0.14em] text-muted uppercase">Research prototype · not production</p>
    <h1 class="mt-2 display-b text-[44px] leading-none font-[520]">Lumio viewer directions</h1>
    <p class="mt-4 text-muted">Two treatments of the same component tree and the same synthetic content. Choose a direction; the viewer has no switch between them. Artwork and clips are generated placeholders. Accounts, points and grants are simulated in the browser session.</p>
    <div class="mt-8 grid gap-4 sm:grid-cols-2">
      <a :href="`${base}a/`" class="block rounded-[8px] bg-[#0C0D10] p-5 text-[#EDEBE6] ring-1 ring-black/10 hover:brightness-110" data-testid="open-a">
        <span class="text-[12px] font-semibold tracking-[0.12em] text-[#F4B740] uppercase">Direction A</span>
        <span class="mt-1 block text-[22px] font-semibold">Dark cinema catalog</span>
        <span class="mt-1 block text-[13.5px] text-[#A6A5AB]">Compact grid, restrained type, episode photography first.</span>
      </a>
      <a :href="`${base}b/`" class="block rounded-[8px] bg-[#FAF8F3] p-5 ring-1 ring-black/10 hover:bg-white" data-testid="open-b">
        <span class="text-[12px] font-semibold tracking-[0.12em] text-[#C23E22] uppercase">Direction B</span>
        <span class="mt-1 block display-b text-[26px] font-[520]">Light editorial catalog</span>
        <span class="mt-1 block text-[13.5px] text-[#554E46]">Generous spacing, serif hierarchy, a series desk with episode ribbons.</span>
      </a>
    </div>
    <h2 class="mt-12 display-b text-[26px] font-[500]">Scenarios</h2>
    <table class="mt-3 w-full text-left text-[14px]">
      <thead class="text-[12px] tracking-[0.08em] text-muted uppercase"><tr><th class="py-2">Scenario</th><th>A</th><th>B</th></tr></thead>
      <tbody>
        <tr v-for="[label, path, note] in scenarios" :key="path" class="border-t border-line align-top">
          <td class="py-2.5 pr-4"><span class="font-semibold">{{ label }}</span><br /><span class="text-[13px] text-muted">{{ note }}</span></td>
          <td class="py-2.5 pr-3"><a class="underline" :href="`${base}a/${path}`">open</a></td>
          <td class="py-2.5"><a class="underline" :href="`${base}b/${path}`">open</a></td>
        </tr>
      </tbody>
    </table>
    <p class="mt-8 text-[13.5px] text-muted">
      Synthetic accounts: <b>Ana</b> (Peru, Episodes 1–10 bundle, 150 points), <b>Bruno</b> (Brazil, bundle plus Casa Marea subscription, 40 points), <b>Guest</b> (Mexico).
      Switch from the avatar menu. <a class="underline" :href="`${base}a/browse?reset=1`">Reset all synthetic data</a>.
    </p>
  </main>
</template>
