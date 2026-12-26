import { abortableResult } from '@/lib/abortable-result'
import { API_ENDPOINTS } from '@/lib/config'
import { isHlsPlaylistUrl } from '@/lib/hls-playback'
import { isTerminalParseCode } from '@/lib/parse-access-policy'
import { isSafePublicHttpUrl } from '@/lib/public-url'
import { classifyPreviewMime, type PreviewEvidence } from '@/lib/preview-diagnostic'

const MAX_RESOLVER_BYTES = 64 * 1024
const MAX_RESOLVER_WAIT_MS = 30_000

export function isLegacyPlaybackJob(value: string): boolean {
    try {
        return new URL(value, 'https://relative.invalid').pathname === '/api/download'
    } catch {
        return false
    }
}

type ResolvedPreview = { url: string; hls: boolean }
type JsonObject = Record<string, unknown>
type PreviewDenialCode = 'AUTH_REQUIRED' | 'ACCESS_DENIED' | 'RATE_LIMITED' | 'NOT_FOUND'
    | 'CONTENT_RESTRICTED' | 'DRM_PROTECTED' | 'BROWSER_COOKIE_UNAVAILABLE'
export class PreviewAccessError extends Error {
    constructor(readonly code: PreviewDenialCode) { super(code) }
}
function rejectAccess(status: unknown, code?: unknown): void {
    const supplied = typeof code === 'string' ? code.trim().toUpperCase() : ''
    // Some shared resolvers use their own challenge/rate-limit code names.
    // A challenge is a refusal to grant access, not an alternate-source signal.
    const known = supplied === 'CAPTCHA_REQUIRED' ? 'ACCESS_DENIED'
        : supplied === 'TOO_MANY_REQUESTS' ? 'RATE_LIMITED' : supplied
    const statuses: Record<number, PreviewDenialCode> = {
        401: 'AUTH_REQUIRED', 403: 'ACCESS_DENIED', 429: 'RATE_LIMITED', 404: 'NOT_FOUND', 410: 'NOT_FOUND',
    }
    const explicit = ['AUTH_REQUIRED', 'ACCESS_DENIED', 'RATE_LIMITED', 'NOT_FOUND',
        'DRM_PROTECTED', 'CONTENT_RESTRICTED', 'BROWSER_COOKIE_UNAVAILABLE'].includes(known)
        ? known as PreviewDenialCode : undefined
    const reason = statuses[Number(status)] || explicit
    if (reason) throw new PreviewAccessError(reason)
}
const asObject = (value: unknown): JsonObject | null =>
    value && typeof value === 'object' && !Array.isArray(value) ? value as JsonObject : null
function rejectPayloadAccess(data: JsonObject): void {
    // HTTP 200 can wrap an upstream refusal. Inspect the explicit upstream
    // status as well as the envelope before accepting any returned media URL.
    rejectAccess(asObject(data.details)?.upstreamStatus)
    rejectAccess(data.status, data.code)
}
const isRejected = (data?: JsonObject | null): boolean => Boolean(data && (data.success === false || data.ready === false || data.error
    || Number(data.status) >= 400 || Number(asObject(data.details)?.upstreamStatus) >= 400 || isTerminalParseCode(data.code)))

function rejectPreview(): never {
    throw new Error('Preview resolver did not return a public playable stream')
}

async function readBoundedJson(response: Response, signal: AbortSignal): Promise<unknown> {
    const length = response.headers.get('content-length')
    if (length && Number(length) > MAX_RESOLVER_BYTES) {
        void response.body?.cancel().catch(() => undefined)
        return rejectPreview()
    }
    if (!response.body) return rejectPreview()
    const reader = response.body.getReader()
    let completed = false
    try {
        const decoder = new TextDecoder('utf-8', { fatal: true })
        let bytes = 0
        let json = ''
        while (true) {
            const entry = await abortableResult(reader.read(), signal)
            if (entry.done) break
            bytes += entry.value.byteLength
            if (bytes > MAX_RESOLVER_BYTES) return rejectPreview()
            json += decoder.decode(entry.value, { stream: true })
        }
        completed = true
        return JSON.parse(json + decoder.decode())
    } finally {
        if (!completed) void reader.cancel().catch(() => undefined)
        reader.releaseLock()
    }
}

function resolvedUrl(payload: unknown, resolver: URL, source: URL): URL {
    const data = asObject(payload)
    if (!data) return rejectPreview()
    const nested = asObject(data.data)
    rejectPayloadAccess(data)
    if (nested) rejectPayloadAccess(nested)
    if (isRejected(data) || isRejected(nested)) return rejectPreview()
    const raw = [data.url, data.downloadUrl, data.data, nested?.url, nested?.downloadUrl, nested?.download_url]
        .find(value => typeof value === 'string' && value.trim())
    if (typeof raw !== 'string') return rejectPreview()
    const value = raw.trim()
    if (!/^https?:\/\//i.test(value) && !/^\/(?![\/\\])/u.test(value)) return rejectPreview()
    const url = new URL(value, resolver)
    if (!isSafePublicHttpUrl(url) || url.hash || isLegacyPlaybackJob(url.href)
        || (url.origin === source.origin && url.pathname === source.pathname)
        || url.href === resolver.href
        || /\.(?:mpd|m4s|html?|json)$/i.test(url.pathname)) return rejectPreview()
    // Extensionless signed media links are common. The native media element
    // must validate their actual bytes; don't pass these URLs through a proxy.
    return url
}

/**
 * Resolve the configured legacy download endpoint's JSON response before it
 * reaches a media decoder. No multi-provider resolver, cookie forwarding or
 * fallback on access denial. A genuine streaming response stays on the same
 * endpoint, with the one-byte probe discarded rather than buffered.
 */
export async function resolveLegacyPlaybackJob(input: string, sourceUrl: string, mediaType: 'video' | 'audio',
    externalSignal: AbortSignal, origin = window.location.origin,
    onResponse?: (evidence: PreviewEvidence) => void): Promise<ResolvedPreview> {
    const url = new URL(input, origin)
    const configured = new URL(API_ENDPOINTS.unified.play, origin)
    const source = new URL(sourceUrl)
    const requestedSource = new URL(url.searchParams.get('url') || '')
    if (!isSafePublicHttpUrl(url) || !isSafePublicHttpUrl(source)
        || !isLegacyPlaybackJob(url.href) || configured.pathname !== url.pathname || configured.origin !== url.origin
        || url.searchParams.getAll('url').length !== 1 || url.searchParams.getAll('type').length !== 1
        || url.searchParams.get('type') !== mediaType || requestedSource.href !== source.href
        || url.username || url.password || url.hash) return rejectPreview()

    const requestController = new AbortController()
    const abortRequest = () => requestController.abort(externalSignal.reason)
    externalSignal.addEventListener('abort', abortRequest, { once: true })
    if (externalSignal.aborted) abortRequest()
    const timeout = setTimeout(() => requestController.abort(new Error('Preview resolver timed out')), MAX_RESOLVER_WAIT_MS)
    const signal = requestController.signal
    try {
        signal.throwIfAborted()
        const response = await abortableResult(fetch(url.href, {
            method: 'GET',
            credentials: 'omit',
            redirect: 'error',
            cache: 'no-store',
            headers: { Range: 'bytes=0-0' },
            signal,
        }), signal)
        onResponse?.({ httpStatus: response.status, mime: classifyPreviewMime(response.headers.get('content-type')) })
        if (!response.ok || response.redirected) {
            void response.body?.cancel().catch(() => undefined)
            rejectAccess(response.status)
            return rejectPreview()
        }
        const mime = (response.headers.get('content-type') || '').split(';')[0]?.trim().toLowerCase() || ''
        if (mime === 'application/json' || mime.endsWith('+json')) {
            // Reject partial JSON; the Range hint is only for real streams.
            if (response.status !== 200) {
                void response.body?.cancel().catch(() => undefined)
                return rejectPreview()
            }
            const mediaUrl = resolvedUrl(await readBoundedJson(response, signal), url, source)
            return { url: mediaUrl.href, hls: isHlsPlaylistUrl(mediaUrl.href) }
        }
        void response.body?.cancel().catch(() => undefined)
        const hls = mediaType === 'video' && /^(?:application\/(?:vnd\.apple\.mpegurl|x-mpegurl))$/i.test(mime)
        const matches = mediaType === 'video' ? /^video\//.test(mime) : /^audio\//.test(mime)
        if ((response.status !== 200 && response.status !== 206) || !(matches || hls || mime === 'application/ogg')) return rejectPreview()
        return { url: url.href, hls }
    } finally {
        clearTimeout(timeout)
        requestController.abort()
        externalSignal.removeEventListener('abort', abortRequest)
    }
}
