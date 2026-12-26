import { loopbackAddressSpaceHint, type LoopbackRequestInit } from '@/lib/loopback-address-space'
import { LOCAL_ENGINE_REQUIRED_VERSION } from '@/lib/local-engine'

const IMAGE_ENGINE_BASE_URLS = [
  'http://localhost:17837',
  'http://127.0.0.1:17837',
] as const

const REQUEST_TIMEOUT_MS = 1600

export type LocalImageArchiveFormat = 'zip' | 'cbz'

export interface LocalImageDownloadJob {
  images: string[]
  title: string
  sourceUrl?: string | null
  platform?: string | null
  package?: boolean
  archiveFormat?: LocalImageArchiveFormat
  description?: string | null
  markdownContent?: string | null
  author?: string | null
  publishedAt?: string | null
}

export type LocalImageEngineOutcome = 'unavailable' | 'accepted' | 'busy' | 'rejected' | 'unknown'

export interface LocalImageEngineSubmission {
  outcome: LocalImageEngineOutcome
  available: boolean
  accepted: boolean
  busy: boolean
  status?: number
  message?: string
}

type LocalImageFeedback = {
  localImageAckUnknown: string
  localImageSubmissionRejected: string
  localImageBusy: string
  api: Record<'AUTH_REQUIRED' | 'ACCESS_DENIED' | 'RATE_LIMITED', string>
}

export function canUseWebImageFallback(submission: LocalImageEngineSubmission): boolean {
  // Only a definite non-submission permits another download path. An image
  // job whose POST may already have reached the local engine is never replayed.
  return submission.outcome === 'unavailable'
}

export function localImageSubmissionError(submission: LocalImageEngineSubmission, copy: LocalImageFeedback): string {
  if (submission.outcome === 'unknown') return copy.localImageAckUnknown
  if (submission.outcome === 'busy') return copy.localImageBusy
  if (submission.status === 401) return copy.api.AUTH_REQUIRED
  if (submission.status === 403) return copy.api.ACCESS_DENIED
  if (submission.status === 429) return copy.api.RATE_LIMITED
  return copy.localImageSubmissionRejected
}

let preferredBaseUrl: string | null = null
let localImageMutationInFlight = false

function versionParts(value: string): number[] | null {
  const match = value.trim().match(/^(\d+)\.(\d+)\.(\d+)/)
  if (!match) return null
  return match.slice(1, 4).map(Number)
}

function versionAtLeast(value: string, minimum: string): boolean {
  const current = versionParts(value)
  const required = versionParts(minimum)
  if (!current || !required) return false
  for (let index = 0; index < 3; index += 1) {
    if (current[index]! > required[index]!) return true
    if (current[index]! < required[index]!) return false
  }
  return true
}

function candidateBaseUrls(): string[] {
  const values = preferredBaseUrl
    ? [preferredBaseUrl, ...IMAGE_ENGINE_BASE_URLS]
    : [...IMAGE_ENGINE_BASE_URLS]
  return [...new Set(values)]
}

type LoopbackReply = {
  status: number
  ok: boolean
  payload: Record<string, unknown>
}

function submission(outcome: LocalImageEngineOutcome, status?: number, message?: string): LocalImageEngineSubmission {
  return {
    outcome,
    available: outcome !== 'unavailable',
    accepted: outcome === 'accepted',
    busy: outcome === 'busy',
    ...(status !== undefined ? { status } : {}),
    ...(message ? { message } : {}),
  }
}

async function loopbackRequest(baseUrl: string, path: string, init?: RequestInit): Promise<LoopbackReply | null> {
  const controller = new AbortController()
  const timeout = window.setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS)
  try {
    const requestInit: LoopbackRequestInit = {
      cache: 'no-store',
      ...init,
      redirect: 'error',
      signal: controller.signal,
      ...loopbackAddressSpaceHint(),
    }
    const response = await fetch(`${baseUrl}${path}`, requestInit)
    // Keep the same deadline active until the acknowledgement body is read.
    // Headers alone cannot establish that the local job was accepted.
    let payload: Record<string, unknown> = {}
    try {
      const value: unknown = await response.json()
      if (value && typeof value === 'object' && !Array.isArray(value)) {
        payload = value as Record<string, unknown>
      }
    } catch {
      // A malformed/unreadable ACK still preserves any observed HTTP status.
    }
    return { status: response.status, ok: response.ok, payload }
  } catch {
    return null
  } finally {
    window.clearTimeout(timeout)
  }
}

type LocalProbe =
  | { kind: 'ready'; baseUrl: string; version: string }
  | { kind: 'rejected'; status: number; message?: string }
  | { kind: 'unavailable' }

function replyMessage(reply: LoopbackReply): string | undefined {
  const value = reply.payload.message || reply.payload.error
  return typeof value === 'string' ? value.slice(0, 300) : undefined
}

async function probeLocalImageEngine(): Promise<LocalProbe> {
  if (typeof window === 'undefined') return { kind: 'unavailable' }
  for (const baseUrl of candidateBaseUrls()) {
    // GET /status is read-only and can safely try another loopback hostname.
    const reply = await loopbackRequest(baseUrl, '/status')
    if (!reply) continue
    if ([401, 403, 429].includes(reply.status)) {
      return { kind: 'rejected', status: reply.status, message: replyMessage(reply) }
    }
    const version = reply.payload.version
    if (!reply.ok || !reply.payload.ok || !reply.payload.imageDownloads
        || typeof version !== 'string' || !versionAtLeast(version, LOCAL_ENGINE_REQUIRED_VERSION)) {
      return { kind: 'unavailable' }
    }
    preferredBaseUrl = baseUrl
    return { kind: 'ready', baseUrl, version }
  }
  return { kind: 'unavailable' }
}

export async function getLocalImageEngineVersion(): Promise<string | null> {
  const probe = await probeLocalImageEngine()
  return probe.kind === 'ready' ? probe.version : null
}

export async function submitLocalImageDownload(
  job: LocalImageDownloadJob,
): Promise<LocalImageEngineSubmission> {
  if (localImageMutationInFlight) return submission('busy')
  // Claim the entire admission from the first probe through the ACK, not just
  // POST. A slow second probe must not start another overlapping user action
  // after the first one has already completed. Read-only status/version checks
  // are still independent, and a later deliberate action may submit again.
  localImageMutationInFlight = true
  try {
    const probe = await probeLocalImageEngine()
    if (probe.kind === 'unavailable') return submission('unavailable')
    if (probe.kind === 'rejected') return submission('rejected', probe.status, probe.message)

    // Do not retry POST on another hostname: a missing ACK is ambiguous.
    const reply = await loopbackRequest(probe.baseUrl, '/download-images', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(job),
    })
    if (!reply) return submission('unknown')

    const { status, ok, payload } = reply
    const message = replyMessage(reply)
    if (ok && payload.accepted === true) return submission('accepted', status, message)
    if (status === 409) return submission('busy', status, message)
    // Explicit refusals are not permission to retry via the cloud. Timeouts,
    // server failures and malformed 2xx/3xx replies are ambiguous admissions.
    if (status >= 400 && status < 500 && status !== 408 && payload.accepted !== true) {
      return submission('rejected', status, message)
    }
    if (ok && payload.accepted === false) return submission('rejected', status, message)
    return submission('unknown', status)
  } finally {
    localImageMutationInFlight = false
  }
}
