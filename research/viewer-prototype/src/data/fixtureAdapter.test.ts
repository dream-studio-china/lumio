import { describe, expect, it } from 'vitest'
import { createFixtureAdapter } from './fixtureAdapter'
import { EligibilityUnavailableError } from './adapter'

const make = (faults?: Record<string, 'once' | 'always'>) => createFixtureAdapter({ latencyMs: 0, storage: null, faults })

describe('fixture adapter', () => {
  it('fails an injected eligibility check once, then succeeds on retry', async () => {
    const api = make()
    await expect(api.checkEligibility('vid_ferry')).rejects.toBeInstanceOf(EligibilityUnavailableError)
    await expect(api.checkEligibility('vid_ferry')).resolves.toEqual({ state: 'free' })
  })
  it('does not unlock anything when following or saving', async () => {
    const api = make()
    api.toggleFollow('casa-marea')
    api.toggleSave('vid_tide_11')
    api.toggleLike('vid_tide_11')
    expect((await api.checkEligibility('vid_tide_11')).state).toBe('preview')
    expect(api.snapshot().points).toBe(150)
  })
  it('never hands out a URL for locked media and only a preview URL for previews', () => {
    const api = make()
    expect(api.mediaUrl('vid_tide_12', api.peekAccess('vid_tide_12'))).toBeNull()
    expect(api.mediaUrl('vid_tide_11', api.peekAccess('vid_tide_11'))).toEqual({ url: '/media/preview/vid_tide_11.mp4', kind: 'preview' })
    expect(api.mediaUrl('vid_tide_07', api.peekAccess('vid_tide_07'))?.kind).toBe('full')
  })
  it('hides restricted titles from lists and redacts them in history', () => {
    const api = make()
    expect(api.works().some((w) => w.kind === 'video' && w.video.id === 'vid_hotel')).toBe(false)
    const redacted = api.continueWatching().filter((c) => c.kind === 'redacted')
    expect(redacted).toHaveLength(1)
    expect(JSON.stringify(redacted)).not.toContain('Hotel')
    const direct = api.video('vid_hotel')!
    expect(direct.redacted).toBe(true)
    expect(JSON.stringify(direct)).not.toMatch(/Ámbar|night clerk/)
    expect(direct.durationSec).toBe(0)
    api.switchAccount('bruno')
    expect(api.video('vid_hotel')!.title).toContain('Ámbar')
    expect(api.works().some((w) => w.kind === 'video' && w.video.id === 'vid_hotel')).toBe(true)
  })
  it('searches titles, creators and episode names', () => {
    const api = make()
    expect(api.works({ text: 'ledger' }).map((w) => (w.kind === 'series' ? w.series.id : w.video.id))).toEqual(['ser_tide'])
    expect(api.works({ text: 'inés' }).length).toBeGreaterThan(1)
    expect(api.works({ category: 'documentary' }).every((w) => w.kind === 'video' && w.video.category === 'documentary')).toBe(true)
  })
  it('keeps the original result when the same confirmation is sent twice', async () => {
    const api = make()
    const req = { offerId: 'off_tide_11_perm', videoId: 'vid_tide_11', confirmationId: 'cnf_x', quotedPoints: 12 }
    const [a, b] = await Promise.all([api.purchase(req), api.purchase(req)])
    expect(a).toEqual(b)
    expect(api.snapshot().points).toBe(138)
    expect(api.snapshot().ledger).toHaveLength(1)
  })
})
