import { NextRequest, NextResponse } from 'next/server'

import { extractDocumentMarkdown } from '@/lib/document-markdown'
import { isKuaishouMarketingShell } from '@/lib/document-media-priority'
import { homeDepotProductId } from '@/lib/home-depot-product'
import { productAccessState } from '@/lib/document-public-body'
import { declaredDirectMediaType, hasKnownMediaPath, MAX_MEDIA_BYTES, normalizedContentType, type DirectMediaType } from '@/lib/direct-media-file'
import { identifyOggMedia, OGG_PREFIX_BYTES, OGG_PREFIX_PROBE_LIMITS } from '@/lib/ogg-container'
import { isSafePublicHttpUrl } from '@/lib/public-url'
import { isPublicPhotoItemRoute, publicPhotoSource, resolvePublicPhoto } from '@/lib/public-photo-catalog'
import { declaredRasterType, hasKnownRasterPath, MAX_RASTER_BYTES, RASTER_ACCEPT, RASTER_PROBE_LIMITS, RASTER_SNIFF_BYTES, rasterExtension, rasterTypeFromPath, sniffRasterType } from '@/lib/raster-image-file'
import { declaredContentLength, limitReadableStream, sniffPrefixAndLimitStream } from '@/lib/stream-byte-limit'
import { pinterestPinId, isPinterestSource } from '@/lib/pinterest-pin'
import type { EmbeddedVideoInfo, UnifiedParseResult } from '@/lib/types'
import { extractSocialPostFromHtml, extractWebDocumentFromHtml, type ParsedWebDocument } from '@/lib/web-document'

const USER_AGENT = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36'
const MAX_HTML_BYTES = 8 * 1024 * 1024
const MAX_REDIRECTS = 5

const VIDEO_FIRST_HOSTS = [
    'youtube.com', 'youtu.be', 'vimeo.com', 'dailymotion.com', 'dai.ly',
    'bilibili.com', 'tiktok.com', 'instagram.com', 'twitter.com', 'x.com',
    'twitch.tv', 'soundcloud.com', 'reddit.com', 'pinterest.com', 'streamable.com',
    'nicovideo.jp', 'niconico.com', 'vk.com', 'tumblr.com', 'threads.net',
]

const CHALLENGE_RE = /(?:wappoc_appmsgcaptcha|captcha\.gtimg\.com|verify you are human|are you a human|robot check|security check|unusual traffic|automated access|enter the characters you see below|press and hold|cf-chl-|challenge-platform)/i

function noStoreJson(payload: UnifiedParseResult, status = 200) {
    const response = NextResponse.json(payload, { status })
    response.headers.set('Cache-Control', 'no-store')
    response.headers.set('X-Robots-Tag', 'noindex, nofollow, noarchive')
    return response
}

function hostMatches(hostname: string, domain: string): boolean {
    return hostname === domain || hostname.endsWith(`.${domain}`)
}

function isVideoFirstHost(url: URL): boolean {
    const host = url.hostname.toLowerCase()
    const path = url.pathname

    if (hostMatches(host, 'xiaohongshu.com') || host === 'xhslink.com') return true
    if (hostMatches(host, 'douyin.com')) return !/(?:^|\/)note(?:\/|$)/i.test(path)
    if (hostMatches(host, 'tiktok.com')) return !/(?:^|\/)photo(?:\/|$)/i.test(path)
    if (hostMatches(host, 'instagram.com')) {
        if (/(?:^|\/)(?:reel|reels|tv)(?:\/|$)/i.test(path)) return true
        return !/(?:^|\/)p(?:\/|$)/i.test(path)
    }
    if (hostMatches(host, 'reddit.com') || hostMatches(host, 'redd.it')) {
        return !/(?:^|\/)(?:gallery|comments)(?:\/|$)/i.test(path)
    }
    if (hostMatches(host, 'pinterest.com') || host === 'pin.it') return false
    if (hostMatches(host, 'twitter.com') || hostMatches(host, 'x.com')) {
        return !/(?:^|\/)status(?:\/|$)/i.test(path)
    }
    if (hostMatches(host, 'threads.net') || hostMatches(host, 'threads.com')) return !/(?:^|\/)post(?:\/|$)/i.test(path)
    if (hostMatches(host, 'tumblr.com')) return false

    return VIDEO_FIRST_HOSTS.some((domain) => hostMatches(host, domain))
}

type ParsedResource =
    | { kind: 'document'; html: string; finalUrl: URL }
    | { kind: 'media'; media: DirectMediaType; size: number | null; finalUrl: URL; rangeSupported?: false }
    | { kind: 'image'; contentType: string; size: number | null; finalUrl: URL }
    | { kind: 'unhandled' }
    | { kind: 'product-identity-unverified' }

class UnsafeSourceUrlError extends Error {}

// Unlike a 403 from a parser service, this status came from the actual
// source (or a validated redirect) during the document request itself.
class SourceResponseError extends Error {
    constructor(readonly upstreamStatus: number) { super(`Page request failed (${upstreamStatus})`) }
}
const definitiveSourceErrors: Record<number,string> = {
    401:'AUTH_REQUIRED', 403:'ACCESS_DENIED', 404:'NOT_FOUND', 410:'NOT_FOUND', 429:'RATE_LIMITED', 451:'CONTENT_RESTRICTED',
}

function discardBody(response: Response) {
    void response.body?.cancel().catch(() => undefined)
}

async function fetchResource(startUrl: URL, signal: AbortSignal, allowDocument: boolean): Promise<ParsedResource> {
    let current = startUrl
    const pinterestPage = isPinterestSource(startUrl)
    let boundPinterestPin = pinterestPinId(startUrl)
    const requestedHomeDepotProduct = homeDepotProductId(startUrl)
    for (let redirectCount = 0; redirectCount <= MAX_REDIRECTS; redirectCount += 1) {
        if (!isSafePublicHttpUrl(current)) throw new UnsafeSourceUrlError('URL or redirect destination is not allowed')
        if (requestedHomeDepotProduct && (homeDepotProductId(current) !== requestedHomeDepotProduct || (startUrl.protocol === 'https:' && current.protocol !== 'https:'))) return { kind: 'product-identity-unverified' }
        if (pinterestPage) {
            const currentPin = pinterestPinId(current)
            // A short link may resolve to a public Pin. Once known, keep that
            // exact Pin ID on every hop and never request an unrelated site.
            if (!isPinterestSource(current) || (boundPinterestPin && currentPin !== boundPinterestPin)
                || (!currentPin && current.hostname !== 'pin.it')) return { kind: 'unhandled' }
            if (currentPin) boundPinterestPin = currentPin
        }
        const response = await fetch(current, {
            method: 'GET',
            redirect: 'manual',
            cache: 'no-store',
            signal,
            headers: {
                Accept: 'text/html,application/xhtml+xml,application/xml;q=0.9,video/*;q=0.8,audio/*;q=0.8,application/ogg;q=0.7,' + RASTER_ACCEPT + ',*/*;q=0.5',
                'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.7',
                'Accept-Encoding': 'identity',
                'User-Agent': USER_AGENT,
            },
        })
        if (response.status >= 300 && response.status < 400) {
            const location = response.headers.get('location')
            discardBody(response)
            if (!location) throw new Error(`Redirect ${response.status} without Location`)
            current = new URL(location, current)
            continue
        }
        if (!response.ok) {
            discardBody(response)
            throw new SourceResponseError(response.status)
        }

        const contentType = response.headers.get('content-type') || ''
        if (requestedHomeDepotProduct && !/\b(?:text\/html|application\/xhtml\+xml)\b/i.test(contentType)) {
            discardBody(response)
            return { kind: 'product-identity-unverified' }
        }
        const media = declaredDirectMediaType(contentType)
        const size = declaredContentLength(response.headers)
        const genericOgg = normalizedContentType(contentType) === 'application/ogg'
        const declaredRaster = declaredRasterType(contentType)
        const genericBinary = ['application/octet-stream', 'binary/octet-stream', 'application/binary', ''].includes(normalizedContentType(contentType))
        // Generic binary is only eligible when a known raster path and its
        // actual magic agree. A suffix alone never classifies this resource.
        const raster = declaredRaster || (genericBinary ? rasterTypeFromPath(current) : null)
        if (raster) {
            // A social Pin URL must still identify a public image-only post,
            // never bypass exact Pin identity by accepting a redirect body.
            if (pinterestPage) {
                discardBody(response)
                return { kind: 'unhandled' }
            }
            if (response.status !== 200 || !response.body || size === 0
                || (size !== null && size > MAX_RASTER_BYTES)) {
                discardBody(response)
                throw new Error('Direct image is empty, incomplete, or exceeds the image limit')
            }
            const encoding = response.headers.get('content-encoding')?.trim().toLowerCase()
            if (encoding && encoding !== 'identity') {
                discardBody(response)
                throw new Error('Cannot verify an encoded raster image')
            }
            // Metadata-only probe: verify the declared inert format against
            // bounded bytes and cancel. Actual relay still enforces its own
            // byte limit, MIME/magic validation and every public redirect.
            const { prefix, stream, complete } = await sniffPrefixAndLimitStream(
                response.body, MAX_RASTER_BYTES, RASTER_SNIFF_BYTES, RASTER_PROBE_LIMITS)
            void stream.cancel().catch(() => undefined)
            const lengthMatches = size === null || (complete ? size === prefix.byteLength : size >= prefix.byteLength)
            if (!lengthMatches || sniffRasterType(prefix) !== raster) throw new Error('Direct image type is unverified')
            return { kind: 'image', contentType: raster, size, finalUrl: current }
        }
        if (media || genericOgg) {
            if (pinterestPage) {
                discardBody(response)
                return { kind: 'unhandled' }
            }
            // A direct-file parse is a metadata probe, not a full download.
            if (response.status !== 200 || !response.body || size === 0) {
                discardBody(response)
                throw new Error('Direct media did not return a complete non-empty file response')
            }
            if (size !== null && size > MAX_MEDIA_BYTES) {
                discardBody(response)
                throw new Error('Media exceeds size limit')
            }
            if (media) {
                discardBody(response)
                return { kind: 'media', media, size, finalUrl: current }
            }
            // Generic application/ogg has no audio/video distinction in the
            // MIME header. Validate actual pages and initial codec packets with
            // a fixed prefix ceiling, then immediately stop the probe.
            const encoding = response.headers.get('content-encoding')?.trim().toLowerCase()
            if (encoding && encoding !== 'identity') {
                discardBody(response)
                throw new Error('Cannot verify an encoded Ogg file')
            }
            const { prefix, stream, complete } = await sniffPrefixAndLimitStream(response.body, MAX_MEDIA_BYTES, OGG_PREFIX_BYTES, OGG_PREFIX_PROBE_LIMITS)
            void stream.cancel().catch(() => undefined)
            const lengthMatches = size === null || (complete ? size === prefix.byteLength : size >= prefix.byteLength)
            const classified = lengthMatches ? identifyOggMedia(prefix, complete || size === prefix.byteLength) : null
            if (!classified) throw new Error('Unsupported or unverified Ogg media container')
            return { kind: 'media', media: classified, size, finalUrl: current, rangeSupported: false }
        }

        if (!allowDocument) {
            discardBody(response)
            return { kind: 'unhandled' }
        }
        if (contentType && !/^(?:text\/html|application\/xhtml\+xml|text\/plain)(?:\s*;|\s*$)/i.test(contentType)) {
            discardBody(response)
            throw new Error(`Unsupported document content type: ${contentType}`)
        }
        if(response.status!==200||response.headers.has('content-range')){
            discardBody(response)
            throw new Error('Incomplete document response')
        }
        if (size !== null && size > MAX_HTML_BYTES) {
            discardBody(response)
            throw new Error('Document is too large to parse safely')
        }
        if (!response.body) throw new Error('Document has no response body')
        // Enforce the ceiling while reading, not after arrayBuffer has
        // already buffered a lying/chunked upstream response.
        const buffer = await new Response(limitReadableStream(response.body, MAX_HTML_BYTES)).arrayBuffer()
        const encoding=response.headers.get('content-encoding')?.trim().toLowerCase()
        if(size!==null&&(!encoding||encoding==='identity')&&buffer.byteLength!==size)throw new Error('Incomplete document body')
        return { kind: 'document', html: new TextDecoder().decode(buffer), finalUrl: current }
    }
    throw new Error('Too many redirects')
}

function directFilename(url: URL, media: { extension: string }): string {
    let name = url.pathname.split('/').pop() || ''
    try { name = decodeURIComponent(name) } catch { /* Keep malformed encoding literal. */ }
    name = Array.from(name.replace(/[\u0000-\u001f\u007f<>:"/\\|?*]+/g, '-').trim()).slice(0, 120).join('')
    return name || `media.${media.extension}`
}

function directMediaResult(sourceUrl: string, resource: Extract<ParsedResource, { kind: 'media' }>): UnifiedParseResult {
    const { media, size, finalUrl } = resource
    const name = directFilename(finalUrl, media)
    // Relative first-party relay URLs stay first-party even when the generic
    // backend is configured on a different origin. The relay revalidates the
    // original source and every redirect on the actual transfer.
    const downloadUrl = '/api/proxy-media?' + new URLSearchParams({ url: sourceUrl, name }).toString()
    return {
        success: true,
        data: {
            title: name,
            platform: 'generic',
            cover: null,
            url: sourceUrl,
            kind: media.kind,
            noteType: media.kind,
            videoAudioMode: 'not_applicable',
            downloadVideoUrl: media.kind === 'video' ? downloadUrl : null,
            downloadAudioUrl: media.kind === 'audio' ? downloadUrl : null,
            originDownloadVideoUrl: media.kind === 'video' ? sourceUrl : null,
            originDownloadAudioUrl: media.kind === 'audio' ? sourceUrl : null,
            mediaActions: media.kind === 'video'
                ? { video: 'direct-download', audio: 'hide' }
                : { video: 'hide', audio: 'direct-download' },
            directFile: {
                contentType: media.type, extension: media.extension, sizeBytes: size,
                ...(resource.rangeSupported === false ? { rangeSupported: false } : {}),
            },
        },
    }
}

function directImageResult(sourceUrl: string, resource: Extract<ParsedResource, { kind: 'image' }>): UnifiedParseResult {
    const extension = rasterExtension(resource.contentType)!
    return {
        success: true,
        data: {
            title: directFilename(resource.finalUrl, { extension }),
            platform: 'generic',
            cover: sourceUrl,
            url: sourceUrl,
            kind: 'image',
            noteType: 'image',
            videoAudioMode: 'not_applicable',
            mediaActions: { video: 'hide', audio: 'hide' },
            downloadVideoUrl: null,
            downloadAudioUrl: null,
            originDownloadVideoUrl: null,
            originDownloadAudioUrl: null,
            // Keep the exact original link (including any signed query) for
            // the existing first-party image relay and local-image handoff.
            images: [{ index: 1, url: sourceUrl, downloadUrl: sourceUrl }],
            videos: [],
            directFile: { contentType: resource.contentType, extension, sizeBytes: resource.size },
        },
    }
}

function hasMeaningfulDocumentSignal(document: ParsedWebDocument, markdownContent: string): boolean {
    const text = (document.textContent || document.description || '').trim()
    const images = document.images.length
    const videos = document.videos.length
    if (document.textScope==='body' && markdownContent && text.length) return true
    if (document.documentType === 'product') return images >= 1 || videos >= 1 || text.length >= 20
    if (document.documentType === 'article') return Boolean(markdownContent) || text.length >= 20 || images >= 2 || videos >= 1
    if (document.platform === 'threads' && document.documentType === 'post') return images >= 1 || videos >= 1 || text.length > 0
    if (document.documentType === 'post' || document.documentType === 'gallery') return images >= 1 || videos >= 1 || text.length >= 20
    return images >= 2 || videos >= 1 || (images >= 1 && text.length >= 20)
}

function proxiedEmbeddedVideos(
    request: NextRequest,
    sourceUrl: string,
    videos: EmbeddedVideoInfo[],
): EmbeddedVideoInfo[] {
    return videos.map((video, index) => {
        const raw = video.originDownloadVideoUrl || video.downloadVideoUrl || ''
        if (!raw) return video
        const proxy = new URL('/api/proxy-media', request.nextUrl.origin)
        proxy.searchParams.set('url', raw)
        proxy.searchParams.set('source', sourceUrl)
        proxy.searchParams.set('name', `${video.title || 'media'}-${index + 1}`)
        return {
            ...video,
            downloadVideoUrl: proxy.toString(),
            originDownloadVideoUrl: raw,
        }
    })
}

export async function GET(request: NextRequest) {
    const sourceUrl = request.nextUrl.searchParams.get('url')?.trim() || ''
    let parsed: URL
    try {
        parsed = new URL(sourceUrl)
    } catch {
        return noStoreJson({ success: false, code: 'BAD_REQUEST', status: 400, error: 'Invalid source URL', url: sourceUrl }, 400)
    }
    if (!isSafePublicHttpUrl(parsed)) {
        return noStoreJson({ success: false, code: 'BAD_REQUEST', status: 400, error: 'URL is not allowed', url: sourceUrl }, 400)
    }
    const socialFallback = request.nextUrl.searchParams.get('postFallback') === '1' && (hostMatches(parsed.hostname,'xiaohongshu.com') || parsed.hostname === 'xhslink.com' || hostMatches(parsed.hostname,'douyin.com'))
    const directOnly = isVideoFirstHost(parsed) && !socialFallback
    if (directOnly && !hasKnownMediaPath(parsed) && !hasKnownRasterPath(parsed)) {
        return noStoreJson({ success: false, code: 'UNSUPPORTED_PLATFORM', status: 422, error: 'Prefer the media parser for this platform', url: sourceUrl }, 422)
    }

    try {
        const photoSource = publicPhotoSource(parsed)
        if (photoSource) {
            const result = await resolvePublicPhoto(photoSource, sourceUrl, request.signal)
            return noStoreJson(result, result.status || 200)
        }
        if (isPublicPhotoItemRoute(parsed)) {
            return noStoreJson({ success:false, status:400, code:'BAD_REQUEST', error:'Invalid catalog item URL', url:sourceUrl },400)
        }
        const resource = await fetchResource(parsed, request.signal, !directOnly)
        if (resource.kind === 'media') return noStoreJson(directMediaResult(sourceUrl, resource))
        if (resource.kind === 'image') return noStoreJson(directImageResult(sourceUrl, resource))
        if (resource.kind === 'product-identity-unverified') {
            return noStoreJson({success:false,code:'NOT_FOUND',status:404,error:'The requested product identity could not be verified.',details:{parser:'web-document',noFallback:true,productIdentityUnverified:true},url:sourceUrl},404)
        }
        if (resource.kind === 'unhandled') {
            return noStoreJson({ success: false, code: 'UNSUPPORTED_PLATFORM', status: 422, error: 'Prefer the media parser for this platform', url: sourceUrl }, 422)
        }
        const { html, finalUrl } = resource
        const isHomeDepotProduct = Boolean(homeDepotProductId(parsed))
        const accessState = isHomeDepotProduct ? productAccessState(html) : 'clear'
        if (accessState === 'unverified') {
            return noStoreJson({success:false,code:'NOT_FOUND',status:404,error:'The public product page could not be verified.',details:{parser:'web-document',noFallback:true,productIdentityUnverified:true},url:sourceUrl},404)
        }
        if (isHomeDepotProduct ? accessState === 'challenge' : CHALLENGE_RE.test(`${finalUrl.toString()}\n${html.slice(0, 1_500_000)}`)) {
            return noStoreJson({
                success: false,
                code: 'AUTH_REQUIRED',
                status: 401,
                error: 'The target page returned a CAPTCHA or automated-access challenge.',
                details: { parser: 'web-document', documentChallenge: true, ...(isHomeDepotProduct ? {noFallback:true} : {}) },
                url: sourceUrl,
            }, 401)
        }

        // A deleted/redirected pin must not silently become another pin or a
        // generic article. Short pin.it links resolve to an exact public pin.
        const requestedPin = pinterestPinId(parsed)
        if (isPinterestSource(parsed) && (!pinterestPinId(finalUrl) || (requestedPin && pinterestPinId(finalUrl) !== requestedPin))) {
            return noStoreJson({ success: false, code: 'UNSUPPORTED_PLATFORM', status: 422, error: 'No matching public Pinterest pin', url: sourceUrl }, 422)
        }

        const targetedSocial = hostMatches(finalUrl.hostname,'douyin.com') || hostMatches(finalUrl.hostname,'xiaohongshu.com')
        const document = socialFallback || targetedSocial
            ? extractSocialPostFromHtml(finalUrl.toString(), html)
            : extractWebDocumentFromHtml(finalUrl.toString(), html)
        if (!document && homeDepotProductId(parsed)) {
            return noStoreJson({success:false,code:'NOT_FOUND',status:404,error:'No matching public Home Depot product gallery found.',details:{parser:'web-document',noFallback:true,productIdentityUnverified:true},url:sourceUrl},404)
        }
        if (!document || isKuaishouMarketingShell(sourceUrl, document)) {
            return noStoreJson({ success: false, code: 'UNSUPPORTED_PLATFORM', status: 422, error: 'No downloadable document media found', url: sourceUrl }, 422)
        }
        if(document.publicBodyRestricted){
            return noStoreJson({success:false,code:'AUTH_REQUIRED',status:401,error:'The page explicitly restricts access to the article body.',details:{parser:'web-document',documentChallenge:true},url:sourceUrl},401)
        }
        const markdownContent = targetedSocial || socialFallback ? '' : document.markdownContent || extractDocumentMarkdown(finalUrl.toString(), html, document.platform)
        if (!hasMeaningfulDocumentSignal(document, markdownContent)) {
            return noStoreJson({
                success: false,
                code: 'UNSUPPORTED_PLATFORM',
                status: 422,
                error: 'The static page is only a shell; try local dynamic rendering.',
                details: { parser: 'web-document', staticShell: true },
                url: sourceUrl,
            }, 422)
        }

        const images = document.images
        const videos = proxiedEmbeddedVideos(request, sourceUrl, document.videos)
        const cover = images[0]?.downloadUrl || images[0]?.url || null
        return noStoreJson({
            success: true,
            data: {
                title: document.title,
                desc: document.description || document.textContent.slice(0, 1200),
                textContent: document.textContent,
                ...(document.textScope ? {textScope:document.textScope} : {}),
                markdownContent: markdownContent || undefined,
                author: document.author,
                publishedAt: document.publishedAt,
                siteName: document.siteName,
                documentType: document.documentType,
                cover,
                platform: document.platform,
                downloadAudioUrl: null,
                downloadVideoUrl: null,
                originDownloadAudioUrl: null,
                originDownloadVideoUrl: null,
                videoAudioMode: 'not_applicable',
                mediaActions: { video: 'hide', audio: 'hide' },
                url: sourceUrl,
                kind: 'image',
                noteType: 'image',
                images,
                videos,
            },
        })
    } catch (error) {
        if (error instanceof SourceResponseError && definitiveSourceErrors[error.upstreamStatus]) {
            const status = error.upstreamStatus
            return noStoreJson({
                success: false, status, code: definitiveSourceErrors[status], error: error.message,
                details: { parser: 'web-document', upstreamStatus: status, noFallback: true },
                url: sourceUrl,
            }, status)
        }
        if (error instanceof UnsafeSourceUrlError) {
            return noStoreJson({ success: false, code: 'BAD_REQUEST', status: 400, error: error.message, url: sourceUrl }, 400)
        }
        const message = error instanceof Error ? error.message : String(error)
        return noStoreJson({
            success: false,
            code: 'UPSTREAM_ERROR',
            status: 502,
            error: message,
            details: { parser: 'web-document' },
            url: sourceUrl,
        }, 502)
    }
}
