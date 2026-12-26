// A tab-local fence for a single local download whose POST acknowledgement may
// be lost. Store only an opaque ownership ticket, never a media URL or options.
export const LOCAL_DOWNLOAD_REVIEW_KEY = 'galaxy.local-download.receipt-review'
type MarkerStorage = Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>
export type ReceiptReview =
  | { kind: 'loading' | 'ready' | 'unavailable' }
  | { kind: 'review'; ticket: string }

export function readLocalDownloadReview(storage: MarkerStorage | null): ReceiptReview {
  try {
    if (!storage) return {kind:'unavailable'}
    const ticket = storage.getItem(LOCAL_DOWNLOAD_REVIEW_KEY)
    return ticket === null ? {kind:'ready'} : {kind:'review',ticket}
  } catch {
    return {kind:'unavailable'}
  }
}

export function claimLocalDownloadReview(storage: MarkerStorage | null, ticket: string): ReceiptReview | {kind:'claimed';ticket:string} {
  const current = readLocalDownloadReview(storage)
  if (current.kind !== 'ready') return current
  try {
    if (!storage || !/^[a-f0-9]{32}$/.test(ticket)) return {kind:'unavailable'}
    storage.setItem(LOCAL_DOWNLOAD_REVIEW_KEY, ticket)
    return storage.getItem(LOCAL_DOWNLOAD_REVIEW_KEY) === ticket
      ? {kind:'claimed',ticket} : {kind:'unavailable'}
  } catch {
    return {kind:'unavailable'}
  }
}

export function clearLocalDownloadReview(storage: MarkerStorage | null, ticket: string): ReceiptReview {
  // A late response from a previous card/document cannot clear a newer marker.
  const current = readLocalDownloadReview(storage)
  if (current.kind !== 'review' || current.ticket !== ticket) return current
  try {
    if (!storage) return {kind:'unavailable'}
    storage.removeItem(LOCAL_DOWNLOAD_REVIEW_KEY)
    const observed = readLocalDownloadReview(storage)
    return observed.kind === 'review' && observed.ticket === ticket ? {kind:'unavailable'} : observed
  } catch {
    return {kind:'unavailable'}
  }
}
