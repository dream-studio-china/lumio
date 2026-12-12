import { describe, expect, it } from 'vitest'
import { decideAccess, resumeEpisode } from './access'
import { accounts, offers, seedFor, series, videos } from '@/data/fixtures'
import type { Series } from './types'

const now = Date.UTC(2026, 11, 12, 12)
const ana = accounts.find((a) => a.id === 'ana')!
const bruno = accounts.find((a) => a.id === 'bruno')!
const guest = accounts.find((a) => a.id === 'guest')!
const v = (id: string) => videos.find((x) => x.id === id)!
const decide = (who: typeof ana, id: string, grants = seedFor(who.id, now).grants) =>
  decideAccess({ account: who, video: v(id), grants, offers, now })

describe('fixed bundle and alternate grants', () => {
  it('covers episodes 1–10 with the fixed bundle', () => {
    expect(decide(ana, 'vid_tide_10').state).toBe('covered')
  })
  it('locks episode 11 for a bundle-only viewer and offers a timed preview', () => {
    const d = decide(ana, 'vid_tide_11')
    expect(d.state).toBe('preview')
    if (d.state === 'preview') {
      expect(d.previewSec).toBe(45)
      expect(d.offers.map((o) => o.id)).toContain('off_tide_11_perm')
      expect(d.related.map((g) => g.offerId)).toContain('off_tide_b1')
    }
  })
  it('locks episode 12 without a preview', () => {
    expect(decide(ana, 'vid_tide_12').state).toBe('locked')
  })
  it('lets an active creator subscription cover episode 11', () => {
    const d = decide(bruno, 'vid_tide_11')
    expect(d.state).toBe('covered')
    if (d.state === 'covered') expect(d.grant.source).toBe('subscription')
  })
  it('stops covering after the subscription ends (exclusive end)', () => {
    const grants = seedFor('bruno', now)
    const sub = grants.grants.find((g) => g.source === 'subscription')!
    const d = decideAccess({ account: bruno, video: v('vid_tide_11'), grants: grants.grants, offers, now: sub.endsAt! })
    expect(d.state).toBe('preview')
  })
  it('does not grow a fixed bundle when the series grows', () => {
    const bundle = seedFor('ana', now).grants.find((g) => g.offerId === 'off_tide_b1')!
    expect(bundle.coversVideoIds).toHaveLength(10)
    expect(bundle.coversVideoIds).not.toContain('vid_tide_11')
  })
})

describe('free, guest and restricted titles', () => {
  it('treats a free first episode as a complete free title only', () => {
    expect(decide(guest, 'vid_tide_01').state).toBe('free')
    expect(decide(guest, 'vid_tide_02').state).toBe('locked')
  })
  it('requires sign-in before showing a guest how to buy', () => {
    const d = decide(guest, 'vid_tide_11')
    expect(d.state === 'preview' && d.signInRequired).toBe(true)
  })
  it('withholds metadata where the title is restricted', () => {
    expect(decide(ana, 'vid_hotel')).toEqual({ state: 'restricted', disclose: false })
    expect(decide(bruno, 'vid_hotel').state).toBe('free')
  })
})

describe('progress keyed by stable video ID', () => {
  it('resumes the same episode after the series is reordered', () => {
    const tide = series.find((s) => s.id === 'ser_tide')!
    const progress = seedFor('ana', now).progress
    expect(resumeEpisode(tide, progress)).toBe('vid_tide_07')
    const reordered: Series = { ...tide, episodeIds: [...tide.episodeIds].reverse() }
    expect(resumeEpisode(reordered, progress)).toBe('vid_tide_07')
    expect(progress['vid_tide_07'].position).toBe(52)
  })
  it('moves to the next episode once the latest one is complete', () => {
    const tide = series.find((s) => s.id === 'ser_tide')!
    const progress = { vid_tide_03: { position: 144, completed: true, updatedAt: 5 } }
    expect(resumeEpisode(tide, progress)).toBe('vid_tide_04')
  })
})
