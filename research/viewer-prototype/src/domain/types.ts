/**
 * Viewer-side read models for the prototype.
 *
 * These shapes mirror the vocabulary in docs/07-frontend/PRODUCT_DIRECTION.md and
 * docs/03-domain/COMMERCE.md (video, series, collection offer, grant) but they are
 * not the draft API contract. An Inertia integration would map page props onto them.
 */
import type { ArtSpec } from '@/art/generate'

export type VideoId = string
export type SeriesId = string
export type CreatorId = string
export type OfferId = string
export type AccountId = string

export type Category = 'drama' | 'travel' | 'cooking' | 'documentary' | 'independent'
export type Orientation = 'landscape' | 'portrait'

export interface Creator {
  id: CreatorId
  name: string
  handle: string
  tagline: string
  bio: string
  followers: number
  /** Two colors for the generated monogram avatar. */
  avatar: [string, string]
  initials: string
  banner: ArtSpec
  subscriptionOfferId?: OfferId
}

export interface Video {
  /** Stable ID. Progress and grants refer to this, never to the episode position. */
  id: VideoId
  title: string
  creatorId: CreatorId
  category: Category
  orientation: Orientation
  durationSec: number
  publishedDaysAgo: number
  description: string
  art: ArtSpec
  views: number
  likes: number
  rating: 'All ages' | '13+' | '16+'
  seriesId?: SeriesId
  /** Free titles need no grant. Paid titles need a covering grant for full playback. */
  pricing: 'free' | 'paid'
  /** Length of a separately authorized preview asset, if the creator configured one. */
  previewSec?: number
  offerIds: OfferId[]
  /** Countries where the title is available. Absent means everywhere. */
  regions?: string[]
  /** When restricted, may the platform still disclose title, poster and description? */
  disclosure: 'public' | 'hidden-when-restricted'
  /** Set by the adapter when the viewer may not see this title's metadata. Title, text, art and duration are blanked. */
  redacted?: boolean
}

export interface Series {
  id: SeriesId
  title: string
  creatorId: CreatorId
  category: Category
  orientation: Orientation
  synopsis: string
  art: ArtSpec
  /** Story order. Reordering this list must not lose progress, which is keyed by video ID. */
  episodeIds: VideoId[]
  status: 'complete' | 'releasing'
  releaseNote?: string
}

export type OfferKind = 'title-permanent' | 'title-timed' | 'collection-fixed' | 'creator-subscription'

export interface Offer {
  id: OfferId
  kind: OfferKind
  creatorId: CreatorId
  title: string
  pricePoints: number
  /** Timed passes and subscriptions. Permanent offers omit this. */
  durationHours?: number
  coversVideoIds: VideoId[]
  /** Plain-language scope disclosed before confirmation. */
  scopeNote: string
}

export type GrantSource = 'title' | 'collection' | 'subscription'

export interface Grant {
  id: string
  offerId: OfferId
  source: GrantSource
  label: string
  /** Snapshot of the purchased scope. A fixed collection never grows. */
  coversVideoIds: VideoId[]
  startsAt: number
  /** Exclusive end. Absent for permanent rights. */
  endsAt?: number
  confirmationId?: string
}

export interface Account {
  id: AccountId
  kind: 'guest' | 'member'
  name: string
  firstName: string
  region: string
  regionLabel: string
  avatar: [string, string]
  initials: string
  note: string
}

export interface LedgerEntry {
  id: string
  at: number
  points: number
  balanceAfter: number
  label: string
  offerId: OfferId
  confirmationId: string
}

export interface Progress {
  position: number
  updatedAt: number
  completed: boolean
}

export type AccessDecision =
  | { state: 'free' }
  | { state: 'covered'; grant: Grant }
  | { state: 'preview'; previewSec: number; offers: Offer[]; related: Grant[]; signInRequired: boolean }
  | { state: 'locked'; offers: Offer[]; related: Grant[]; signInRequired: boolean }
  /** Not available for this viewer. Metadata is withheld when disclosure is not allowed. */
  | { state: 'restricted'; disclose: boolean }

/** Client-side view of an eligibility request, including the uncertain states. */
export type AccessView =
  | { state: 'checking' }
  | { state: 'unknown'; message: string; attempts: number }
  | AccessDecision

export type EpisodeState = 'watched' | 'current' | 'available' | 'preview' | 'locked'
