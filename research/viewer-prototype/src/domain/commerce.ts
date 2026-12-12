/**
 * Simulated points spending. Mirrors the rules in docs/03-domain/COMMERCE.md (DES-06):
 * a quote shown before an explicit confirmation, a re-check of coverage before debiting,
 * one debit per confirmation ID, and no partial state on insufficient funds.
 * No real payment, provider or network call exists in this prototype.
 */
import { coveringGrant } from './access'
import type { Grant, LedgerEntry, Offer, VideoId } from './types'

export interface Wallet {
  points: number
  grants: Grant[]
  ledger: LedgerEntry[]
  /** Results keyed by confirmation ID so a repeated confirmation returns the original outcome. */
  confirmations: Record<string, PurchaseResult>
}

export type PurchaseResult =
  | { status: 'granted'; grant: Grant; entry: LedgerEntry }
  | { status: 'already-covered'; grant: Grant }
  | { status: 'insufficient'; balance: number; price: number }
  | { status: 'quote-changed'; price: number }

export interface PurchaseRequest {
  offer: Offer
  /** Title the viewer was trying to watch. Used for the coverage re-check. */
  videoId: VideoId
  confirmationId: string
  /** Price the viewer saw and confirmed. */
  quotedPoints: number
  now: number
}

let counter = 0
const nextId = (prefix: string) => `${prefix}_${Date.now().toString(36)}${(counter++).toString(36)}`

export function newConfirmationId(): string {
  return nextId('cnf')
}

export function newViewingId(): string {
  return nextId('vw')
}

export function grantSourceFor(offer: Offer): Grant['source'] {
  if (offer.kind === 'creator-subscription') return 'subscription'
  if (offer.kind === 'collection-fixed') return 'collection'
  return 'title'
}

/** Applies a confirmed purchase to a wallet in place and returns the outcome. */
export function confirmPurchase(wallet: Wallet, req: PurchaseRequest): PurchaseResult {
  const previous = wallet.confirmations[req.confirmationId]
  if (previous) return previous

  const { offer, now } = req
  let result: PurchaseResult
  const existing = coveringGrant(wallet.grants, req.videoId, now)
  if (existing && offer.coversVideoIds.every((id) => coveringGrant(wallet.grants, id, now))) {
    result = { status: 'already-covered', grant: existing }
  } else if (offer.pricePoints !== req.quotedPoints) {
    result = { status: 'quote-changed', price: offer.pricePoints }
  } else if (wallet.points < offer.pricePoints) {
    result = { status: 'insufficient', balance: wallet.points, price: offer.pricePoints }
  } else {
    const grant: Grant = {
      id: nextId('grt'),
      offerId: offer.id,
      source: grantSourceFor(offer),
      label: offer.title,
      coversVideoIds: [...offer.coversVideoIds],
      startsAt: now,
      endsAt: offer.durationHours ? now + offer.durationHours * 3_600_000 : undefined,
      confirmationId: req.confirmationId,
    }
    wallet.points -= offer.pricePoints
    const entry: LedgerEntry = {
      id: nextId('led'),
      at: now,
      points: -offer.pricePoints,
      balanceAfter: wallet.points,
      label: offer.title,
      offerId: offer.id,
      confirmationId: req.confirmationId,
    }
    wallet.grants.push(grant)
    wallet.ledger.push(entry)
    result = { status: 'granted', grant, entry }
  }
  // Only final outcomes are replayed. A changed quote or low balance may be retried with a new quote.
  if (result.status === 'granted' || result.status === 'already-covered') wallet.confirmations[req.confirmationId] = result
  return result
}
