import { isSafePublicHttpUrl } from '@/lib/public-url'
import { declaredContentLength, limitReadableStream } from '@/lib/stream-byte-limit'

export const DAILYMOTION_HLS_ATTEMPTS = 3
export const DAILYMOTION_HLS_USER_AGENT = 'GalaxyDownloader-HLS/2.1'
const DAILYMOTION_MEDIA_HOSTS = ['dmcdn.net', 'dailymotion.com', 'dailymotioncdn.com']
const MAX_HLS_REDIRECTS = 5
const MAX_PLAYLIST_BYTES = 2 * 1024 * 1024

export type DailymotionHlsFetchOptions = {
  id: string
  target: URL
  range?: string | null
  userAgent: string
  signal?: AbortSignal
}

export class DailymotionHlsAccessError extends Error {
  readonly code: 'AUTH_REQUIRED' | 'ACCESS_DENIED' | 'DRM_PROTECTED' | 'RATE_LIMITED' | 'CONTENT_RESTRICTED'
  readonly status: 401 | 403 | 429 | 451
  constructor(status: 401 | 403 | 429 | 451, drm = false) {
    super(drm
      ? 'Dailymotion HLS declares protected media; no key or media segment was requested'
      : `Dailymotion denied access to this HLS resource (HTTP ${status})`)
    this.name = 'DailymotionHlsAccessError'
    this.code = drm ? 'DRM_PROTECTED' : status === 401 ? 'AUTH_REQUIRED' : status === 429 ? 'RATE_LIMITED' : status === 451 ? 'CONTENT_RESTRICTED' : 'ACCESS_DENIED'
    this.status = status
  }
}

export function retryableDailymotionStatus(status: number): boolean {
  // Authentication/authorization denials and rate limits are not retries.
  // Only transport/service failures can repeat the same ordinary request.
  return status === 408 || status >= 500
}

export function safeDailymotionTarget(raw: string): URL | null {
  try {
    const url = new URL(raw)
    const host = url.hostname.toLowerCase()
    if (url.protocol !== 'https:' || url.port || !isSafePublicHttpUrl(url)
      || !DAILYMOTION_MEDIA_HOSTS.some(domain => host === domain || host.endsWith(`.${domain}`))) return null
    url.hash = ''
    return url
  } catch {
    return null
  }
}

export function selectDailymotionHlsTarget(qualities: unknown): URL | null {
  if (!qualities || typeof qualities !== 'object') return null
  for (const sources of Object.values(qualities)) {
    if (!Array.isArray(sources)) continue
    for (const item of sources) {
      if (typeof item?.url !== 'string') continue
      const target = safeDailymotionTarget(item.url)
      if (!target) continue
      if (target.pathname.toLowerCase().endsWith('.m3u8')
        || (typeof item.type === 'string' && item.type.toLowerCase().includes('mpegurl'))) return target
    }
  }
  return null
}

export function dailymotionHlsHeaders(options: DailymotionHlsFetchOptions): Headers {
  const headers = new Headers({
    Accept: '*/*',
    'Accept-Language': 'en-US,en;q=0.9',
    'Accept-Encoding': 'identity',
    'User-Agent': options.userAgent,
  })
  // Do not alter the fingerprint/referrer or invent authorization context.
  if (options.range && !options.target.pathname.toLowerCase().endsWith('.m3u8')) {
    headers.set('Range', options.range)
  }
  return headers
}

async function fetchValidatedHlsResource(options: DailymotionHlsFetchOptions): Promise<Response> {
  let target = safeDailymotionTarget(options.target.toString())
  if (!target) throw new Error('Dailymotion HLS target is not allowed')
  for (let redirect = 0; redirect <= MAX_HLS_REDIRECTS; redirect += 1) {
    const upstream = await fetch(target.toString(), {
      method: 'GET',
      headers: dailymotionHlsHeaders({ ...options, target }),
      redirect: 'manual',
      cache: 'no-store',
      signal: options.signal,
    })
    if (upstream.status < 300 || upstream.status >= 400) return upstream
    const location = upstream.headers.get('location')
    void upstream.body?.cancel().catch(() => undefined)
    if (!location || redirect === MAX_HLS_REDIRECTS) throw new Error('Invalid Dailymotion HLS redirect')
    target = safeDailymotionTarget(new URL(location, target).toString())
    if (!target) throw new Error('Dailymotion HLS redirect target is not allowed')
  }
  throw new Error('Dailymotion HLS redirect limit exceeded')
}

export async function fetchDailymotionHlsResource(options: DailymotionHlsFetchOptions): Promise<Response> {
  let lastError: unknown = null
  for (let attempt = 0; attempt < DAILYMOTION_HLS_ATTEMPTS; attempt += 1) {
    if (options.signal?.aborted) throw options.signal.reason
    try {
      const upstream = await fetchValidatedHlsResource(options)
      if (!retryableDailymotionStatus(upstream.status) || attempt === DAILYMOTION_HLS_ATTEMPTS - 1) {
        return upstream
      }
      void upstream.body?.cancel().catch(() => undefined)
    } catch (error) {
      lastError = error
      // Refusing an unapproved redirect is a validation failure, not a
      // network condition to retry. Aborts likewise must stop immediately.
      if (options.signal?.aborted || (error instanceof Error && /redirect|target is not allowed/.test(error.message))) throw error
      if (attempt === DAILYMOTION_HLS_ATTEMPTS - 1) break
    }
    await new Promise((resolve) => setTimeout(resolve, 100 * (attempt + 1)))
  }
  const detail = lastError instanceof Error ? lastError.message : String(lastError || 'unknown error')
  throw new Error(`Dailymotion HLS fetch failed after ${DAILYMOTION_HLS_ATTEMPTS} attempts: ${detail}`)
}

export function dailymotionHlsAccessError(status: number): DailymotionHlsAccessError | null {
  return status === 401 || status === 403 || status === 429 || status === 451 ? new DailymotionHlsAccessError(status) : null
}

export function validatedDailymotionUri(base: URL, raw: string): URL {
  // URL() would silently percent-encode HTML, spaces and malformed text as
  // a relative path. A manifest must contain an actual URI, not a login shell.
  if (!raw || /[\s<>"\\{}]/u.test(raw)) throw new Error('Invalid Dailymotion HLS URI')
  const uri = safeDailymotionTarget(new URL(raw, base).toString())
  if (!uri) throw new Error('Dailymotion HLS URI target is not allowed')
  return uri
}

function hlsAttributes(text: string): Map<string, string> {
  const attrs = new Map<string, string>()
  // Quoted attribute values may contain commas; do not split them naively.
  const token = /([A-Z0-9-]+)=("[^"\r\n]*"|[^,\s"]+)(?:,|$)/gy
  while (token.lastIndex < text.length) {
    const match = token.exec(text)
    if (!match || attrs.has(match[1])) throw new Error('Invalid or duplicate Dailymotion HLS attribute')
    attrs.set(match[1], match[2])
  }
  if (text.endsWith(',')) throw new Error('Invalid Dailymotion HLS attribute')
  return attrs
}

/** Inspect a complete, bounded manifest only, never its child segments or keys. */
export async function readDailymotionHlsPlaylist(response: Response, base: URL): Promise<string> {
  const declared = response.headers.get('content-type')?.split(';')[0]?.trim().toLowerCase() || ''
  const supported = new Set([
    '', 'application/vnd.apple.mpegurl', 'application/x-mpegurl', 'application/mpegurl',
    'audio/mpegurl', 'audio/x-mpegurl', 'text/plain', 'application/octet-stream',
  ])
  if (response.status !== 200 || response.headers.has('content-range') || !response.body
    || !supported.has(declared) || (declaredContentLength(response.headers) ?? 0) > MAX_PLAYLIST_BYTES) {
    void response.body?.cancel().catch(() => undefined)
    throw new Error('Dailymotion did not return a complete supported HLS playlist')
  }
  const text = await new Response(limitReadableStream(response.body, MAX_PLAYLIST_BYTES)).text()
  const lines = text.replace(/^\uFEFF/, '').trimStart().split(/\r?\n/)
  if (lines[0]?.trim() !== '#EXTM3U') throw new Error('Dailymotion HLS playlist is invalid')

  let pending: 'master' | 'media' | null = null
  let kind: 'master' | 'media' | null = null
  let count = 0
  for (const raw of lines.slice(1)) {
    const line = raw.trim()
    if (!line) continue
    if (!line.startsWith('#')) {
      if (!pending) throw new Error('Invalid Dailymotion HLS unassociated URI')
      validatedDailymotionUri(base, line)
      if (kind && kind !== pending) throw new Error('Mixed Dailymotion HLS playlist types')
      kind = pending
      pending = null
      count += 1
      continue
    }
    if (line.startsWith('#EXT-X-STREAM-INF:')) {
      if (pending) throw new Error('Invalid Dailymotion HLS missing stream URI')
      const bandwidth = hlsAttributes(line.slice('#EXT-X-STREAM-INF:'.length)).get('BANDWIDTH')
      if (!bandwidth || !/^[1-9]\d*$/.test(bandwidth)) throw new Error('Invalid Dailymotion HLS bandwidth')
      pending = 'master'
    } else if (line.startsWith('#EXTINF:')) {
      if (pending || !/^#EXTINF:\d+(?:\.\d+)?,/.test(line)) throw new Error('Invalid Dailymotion HLS segment duration/URI')
      pending = 'media'
    }
    if (line.startsWith('#EXT-X-CONTENT-STEERING:') || line.startsWith('#EXT-X-DEFINE:')) {
      // Dynamic cross-origin or variable-driven routes cannot be verified or
      // rewritten safely with this bounded first-party relay.
      throw new Error('Unsupported Dailymotion HLS dynamic routing')
    }
    const key = /^#EXT-X-(?:SESSION-)?KEY:/.test(line)
    if (key || /^#EXT-X-[A-Z0-9-]+:/.test(line) && /(?:[:,])\s*URI=/.test(line)) {
      const attrs = hlsAttributes(line.slice(line.indexOf(':') + 1))
      const uri = attrs.get('URI')
      if (uri) {
        if (!/^"[^"]+"$/.test(uri)) throw new Error('Invalid Dailymotion HLS URI attribute')
        validatedDailymotionUri(base, uri.slice(1, -1))
      }
      if (key) {
        const method = attrs.get('METHOD')
        const keyFormat = attrs.get('KEYFORMAT')
        if (!method || (method === 'NONE' && attrs.size !== 1) || (method !== 'NONE' && !uri)) {
          throw new Error('Invalid Dailymotion HLS key declaration')
        }
        if (method !== 'NONE' && (method !== 'AES-128' || (keyFormat && keyFormat !== '"identity"'))) {
          throw new DailymotionHlsAccessError(403, true)
        }
      }
    }
  }
  if (!count || pending) throw new Error('Dailymotion HLS playlist is invalid or empty')
  return text
}
