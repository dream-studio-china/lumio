import { describe, expect, it } from 'vitest'
import { confirmPurchase, type Wallet } from './commerce'
import { coveringGrant } from './access'
import { offers, seedFor } from '@/data/fixtures'

const now = Date.UTC(2026, 11, 12, 12)
const offer = (id: string) => offers.find((o) => o.id === id)!
const wallet = (who: string, points?: number): Wallet => {
  const s = seedFor(who, now)
  return { points: points ?? s.points, grants: s.grants, ledger: [], confirmations: {} }
}

describe('points confirmation', () => {
  it('debits once and grants exactly the quoted scope', () => {
    const w = wallet('ana')
    const r = confirmPurchase(w, { offer: offer('off_tide_11_perm'), videoId: 'vid_tide_11', confirmationId: 'c1', quotedPoints: 12, now })
    expect(r.status).toBe('granted')
    expect(w.points).toBe(138)
    expect(w.ledger).toHaveLength(1)
    expect(coveringGrant(w.grants, 'vid_tide_11', now)).toBeTruthy()
    expect(coveringGrant(w.grants, 'vid_tide_12', now)).toBeUndefined()
  })
  it('returns the original result for a repeated confirmation ID', () => {
    const w = wallet('ana')
    const req = { offer: offer('off_tide_11_perm'), videoId: 'vid_tide_11', confirmationId: 'c2', quotedPoints: 12, now }
    const a = confirmPurchase(w, req)
    const b = confirmPurchase(w, req)
    expect(b).toBe(a)
    expect(w.points).toBe(138)
    expect(w.ledger).toHaveLength(1)
  })
  it('never charges when an existing grant already covers the offer', () => {
    const w = wallet('bruno')
    const r = confirmPurchase(w, { offer: offer('off_tide_11_perm'), videoId: 'vid_tide_11', confirmationId: 'c3', quotedPoints: 12, now })
    expect(r.status).toBe('already-covered')
    expect(w.points).toBe(40)
    expect(w.ledger).toHaveLength(0)
  })
  it('aborts without side effects on insufficient points', () => {
    const w = wallet('bruno')
    const before = w.grants.length
    const r = confirmPurchase(w, { offer: offer('off_casamarea_sub'), videoId: 'vid_locksmith', confirmationId: 'c4', quotedPoints: 60, now })
    expect(r.status === 'granted').toBe(false)
    expect(w.points).toBe(40)
    expect(w.grants).toHaveLength(before)
  })
  it('rejects a confirmation whose quote no longer matches', () => {
    const w = wallet('ana')
    const r = confirmPurchase(w, { offer: offer('off_tide_11_perm'), videoId: 'vid_tide_11', confirmationId: 'c5', quotedPoints: 10, now })
    expect(r.status).toBe('quote-changed')
    expect(w.points).toBe(150)
  })
  it('starts a timed pass on confirmation with an exclusive end', () => {
    const w = wallet('ana')
    const r = confirmPurchase(w, { offer: offer('off_tide_11_48h'), videoId: 'vid_tide_11', confirmationId: 'c6', quotedPoints: 5, now })
    expect(r.status).toBe('granted')
    if (r.status === 'granted') {
      expect(r.grant.endsAt).toBe(now + 48 * 3_600_000)
      expect(coveringGrant(w.grants, 'vid_tide_11', r.grant.endsAt! - 1)).toBeTruthy()
      expect(coveringGrant(w.grants, 'vid_tide_11', r.grant.endsAt!)).toBeUndefined()
    }
  })
})
