import {stopOnUpstreamRefusal} from './parser-upstream-refusal'
import { isSafePublicHttpUrl } from './public-url'
import { declaredContentLength, limitReadableStream } from './stream-byte-limit'

const MAX_METADATA_BYTES = 8 * 1024 * 1024
const MAX_REDIRECTS = 5
const REDIRECTS = new Set([301, 302, 303, 307, 308])
const ID_RE = /^\d{5,20}$/

export interface ApplePodcastSource {
    url: URL
    showId: string
    episodeId: string | null
}

export type AppleLookupItem = {
    wrapperType?: string
    kind?: string
    trackId?: number
    collectionId?: number
    trackName?: string
    collectionName?: string
    artistName?: string
    episodeUrl?: string
    trackTimeMillis?: number
    releaseDate?: string
    artworkUrl600?: string
    artworkUrl100?: string
}

export type AppleLookupPayload = { results?: AppleLookupItem[] }
export type ApplePageEpisode = { streamUrl: string; title?: string; cover?: string; duration?: number }

export function isApplePodcastId(value: string | null | undefined): value is string {
    return typeof value === 'string' && ID_RE.test(value)
}

/** Public Apple episode pages only; an episode's source must match its IDs. */
export function applePodcastSource(value: string | URL): ApplePodcastSource | null {
    try {
        const url = new URL(value)
        if (!isSafePublicHttpUrl(url) || url.hostname !== 'podcasts.apple.com' || url.port) return null
        const showId = url.pathname.match(/(?:^|\/)podcast\/(?:[^/]+\/)?id(\d{5,20})\/?$/i)?.[1]
        const episodeIds = url.searchParams.getAll('i')
        if (!showId || episodeIds.length > 1 || (episodeIds.length && !isApplePodcastId(episodeIds[0]))) return null
        // Official legacy HTTP links can be requested directly via HTTPS;
        // never make a plaintext Apple metadata request.
        url.protocol = 'https:'
        url.hash = ''
        return { url, showId, episodeId: episodeIds[0] || null }
    } catch { return null }
}

export function applePublisherUrl(value: unknown): URL | null {
    if (typeof value !== 'string' || !value) return null
    try {
        const url = new URL(value)
        if (!isSafePublicHttpUrl(url) || url.port) return null
        url.hash = ''
        return url
    } catch { return null }
}

type SafeRequest = { headers: HeadersInit; signal?: AbortSignal }

/** Validate each hop before issuing it. This is an edge literal URL policy,
 * not DNS pinning: private egress must also be enforced by the runtime. */
async function fetchPodcastResource(
    initial: URL,
    request: SafeRequest,
    allowed: (target: URL) => boolean,
): Promise<{ response: Response; url: URL }> {
    let url = initial
    for (let hop = 0; hop <= MAX_REDIRECTS; hop++) {
        if (!allowed(url)) throw new Error('Podcast target URL is not allowed')
        const response = await fetch(url, { method: 'GET', ...request, credentials: 'omit', redirect: 'manual', cache: 'no-store' })
        if (!REDIRECTS.has(response.status)) {
            const finalUrl = response.url ? new URL(response.url) : url
            if (response.redirected || !allowed(finalUrl) || (url.protocol === 'https:' && finalUrl.protocol !== 'https:')) {
                void response.body?.cancel()
                throw new Error('Podcast response URL is not allowed')
            }
            return {response, url: finalUrl}
        }
        const location = response.headers.get('location')
        void response.body?.cancel()
        if (!location || hop === MAX_REDIRECTS) throw new Error('Podcast redirect limit exceeded')
        const next = new URL(location, url)
        if (url.protocol === 'https:' && next.protocol !== 'https:') throw new Error('Podcast HTTPS downgrade is not allowed')
        url = next
    }
    throw new Error('Podcast redirect limit exceeded')
}

async function readMetadata(response: Response): Promise<string> {
    const length = declaredContentLength(response.headers)
    if (!response.body || (length !== null && length > MAX_METADATA_BYTES)) {
        void response.body?.cancel()
        throw new Error('Apple podcast metadata exceeds its size limit')
    }
    return new Response(limitReadableStream(response.body, MAX_METADATA_BYTES)).text()
}

function record(value: unknown): Record<string, unknown> | null {
    return value && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : null
}

function showMatches(offer: Record<string, unknown>, expected: ApplePodcastSource): boolean {
    let matched = false
    if (typeof offer.storeUrl === 'string') {
        const parsed = applePodcastSource(offer.storeUrl)
        if (!parsed || parsed.showId !== expected.showId || parsed.episodeId !== expected.episodeId) return false
        matched = true
    }
    for (const key of ['showOffer', 'podcastOffer']) {
        const show = record(offer[key])
        if (show?.adamId !== undefined && show.adamId !== null) {
            if (String(show.adamId) !== expected.showId) return false
            matched = true
        }
    }
    return matched
}

function meta(html: string, property: string): string | undefined {
    const value = html.match(new RegExp('<meta[^>]+property=["\']'+property+'["\'][^>]+content=["\']([^"\']+)["\']','i'))?.[1]
        || html.match(new RegExp('<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']'+property+'["\']','i'))?.[1]
    return value?.replace(/&amp;/gi, '&').replace(/&quot;/gi, '"').replace(/&#39;/g, "'")
}

/** Never take a page's first streamUrl. A matching episode offer must carry
 * the requested contentId and show identity on the same record. */
export function extractAppleEpisodeOffer(html: string, source: ApplePodcastSource): ApplePageEpisode | null {
    if (!source.episodeId) return null
    const script = html.match(/<script[^>]+id=["']serialized-server-data["'][^>]*>([\s\S]*?)<\/script>/i)?.[1]
    if (!script) return null
    let payload: unknown
    try { payload = JSON.parse(script) } catch { return null }
    const work: unknown[] = [payload]
    const matches = new Map<string, ApplePageEpisode>()
    const cover = applePublisherUrl(meta(html, 'og:image'))?.href
    for (let visited = 0; work.length; visited++) {
        if (visited >= 100_000) return null
        const value = work.pop()
        if (Array.isArray(value)) { for (const child of value) work.push(child); continue }
        const item = record(value)
        if (!item) continue
        if (String(item.contentId) === source.episodeId && showMatches(item, source)
            && (item.mediaType === undefined || item.mediaType === null || item.mediaType === 'audio')) {
            const stream = applePublisherUrl(item.streamUrl)
            if (stream) {
                const previous = matches.get(stream.href)
                matches.set(stream.href, {
                    streamUrl: stream.href,
                    title: previous?.title || (typeof item.title === 'string' ? item.title : undefined),
                    cover,
                    duration: previous?.duration ?? (typeof item.duration === 'number' && Number.isFinite(item.duration) && item.duration >= 0 ? item.duration : undefined),
                })
            }
        }
        for (const child of Object.values(item)) if (child && typeof child === 'object') work.push(child)
    }
    // Conflicting matching offers are ambiguous; let the official id lookup
    // supply the episode instead of guessing.
    return matches.size === 1 ? matches.values().next().value || null : null
}

export async function fetchAppleEpisodePage(source: ApplePodcastSource, request: SafeRequest): Promise<ApplePageEpisode | null> {
    const { response } = await fetchPodcastResource(source.url, request, target => {
        const parsed = applePodcastSource(target)
        return target.protocol === 'https:' && parsed?.showId === source.showId && parsed.episodeId === source.episodeId
    })
    stopOnUpstreamRefusal(response)
    if (!response.ok) { void response.body?.cancel(); return null }
    return extractAppleEpisodeOffer(await readMetadata(response), source)
}

export async function fetchApplePodcastLookup(showId: string, request: SafeRequest): Promise<AppleLookupPayload> {
    if (!isApplePodcastId(showId)) throw new Error('Invalid Apple podcast show ID')
    const url = new URL('https://itunes.apple.com/lookup')
    url.searchParams.set('id', showId)
    url.searchParams.set('entity', 'podcastEpisode')
    url.searchParams.set('limit', '200')
    const { response } = await fetchPodcastResource(url, request, target =>
        target.protocol === 'https:' && target.hostname === 'itunes.apple.com' &&
        !target.port && isSafePublicHttpUrl(target) && /^\/(?:[a-z]{2}\/)?lookup$/i.test(target.pathname) &&
        target.searchParams.getAll('id').length === 1 && target.searchParams.get('id') === showId &&
        target.searchParams.get('entity') === 'podcastEpisode'
    )
    stopOnUpstreamRefusal(response)
    if (!response.ok) { void response.body?.cancel(); throw new Error('Apple podcast lookup failed') }
    const payload = JSON.parse(await readMetadata(response))
    return record(payload) ? payload as AppleLookupPayload : {}
}

export function isOfficialAppleEpisode(item: AppleLookupItem | null | undefined, showId: string): boolean {
    return !!item && (item.kind === 'podcast-episode' || item.wrapperType === 'podcastEpisode') &&
        isApplePodcastId(String(item.trackId ?? '')) &&
        (item.collectionId === undefined || item.collectionId === null || String(item.collectionId) === showId) &&
        !!applePublisherUrl(item.episodeUrl)
}

export async function fetchApplePublisherMedia(value: string, request: SafeRequest): Promise<{response: Response; url: URL}> {
    const url = applePublisherUrl(value)
    if (!url) throw new Error('Podcast media URL is not allowed')
    return fetchPodcastResource(url, request, target => !!applePublisherUrl(target.href))
}
