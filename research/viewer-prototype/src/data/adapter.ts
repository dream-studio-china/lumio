/**
 * The only boundary between the viewer UI and its data.
 *
 * Reads are synchronous because an Inertia page receives them as props. Actions are
 * asynchronous because they would be visits or requests to the Laravel application.
 * src/data/fixtureAdapter.ts implements this with in-memory fixtures; an Inertia
 * adapter can replace it without touching components.
 */
import type {
  AccessDecision,
  Account,
  AccountId,
  Creator,
  CreatorId,
  Grant,
  LedgerEntry,
  Offer,
  OfferId,
  Progress,
  Series,
  SeriesId,
  Video,
  VideoId,
} from '@/domain/types'
import type { PurchaseResult } from '@/domain/commerce'

export interface AccountSnapshot {
  account: Account
  points: number
  grants: readonly Grant[]
  ledger: readonly LedgerEntry[]
  progress: Readonly<Record<VideoId, Progress>>
  follows: readonly CreatorId[]
  saved: readonly VideoId[]
  liked: readonly VideoId[]
}

export type Work = { kind: 'video'; video: Video } | { kind: 'series'; series: Series; episode: Video }

export interface CatalogQuery {
  text?: string
  category?: string
}

/** Raised when eligibility cannot be established. The UI must offer Retry and never a purchase. */
export class EligibilityUnavailableError extends Error {
  constructor(message = 'The access service did not respond in time.') {
    super(message)
    this.name = 'EligibilityUnavailableError'
  }
}

export interface ViewerAdapter {
  accounts(): readonly Account[]
  activeAccountId(): AccountId
  snapshot(): AccountSnapshot

  creator(id: CreatorId): Creator | undefined
  video(id: VideoId): Video | undefined
  series(id: SeriesId): Series | undefined
  offer(id: OfferId): Offer | undefined
  /** Public works for the active viewer, in editorial order, with restricted titles removed. */
  works(query?: CatalogQuery): Work[]
  worksByCreator(id: CreatorId): Work[]
  /** Last-touched unfinished items. Restricted items are returned redacted so the UI can say so without details. */
  continueWatching(): ({ kind: 'visible'; video: Video; progress: Progress } | { kind: 'redacted'; key: string; progress: Progress })[]

  checkEligibility(videoId: VideoId): Promise<AccessDecision>
  /** Re-evaluates without latency or faults. Used to paint list badges, never to start playback. */
  peekAccess(videoId: VideoId): AccessDecision
  purchase(input: { offerId: OfferId; videoId: VideoId; confirmationId: string; quotedPoints: number }): Promise<PurchaseResult>
  /** Returns a media URL only when the decision allows it. Locked titles never get a URL. */
  mediaUrl(videoId: VideoId, decision: AccessDecision): { url: string; kind: 'full' | 'preview' } | null

  switchAccount(id: AccountId): void
  saveProgress(videoId: VideoId, position: number, completed: boolean): void
  toggleFollow(creatorId: CreatorId): boolean
  toggleSave(videoId: VideoId): boolean
  toggleLike(videoId: VideoId): boolean
  reset(): void
}
