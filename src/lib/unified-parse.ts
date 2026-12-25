import { abortableResult } from '@/lib/abortable-result'
import { ApiRequestError } from '@/lib/api-errors'
import { API_ENDPOINT_CANDIDATES, API_ENDPOINTS } from '@/lib/config'
import {
    getLastLocalEngineBridgeDiagnostic,
    parseWithLocalEngine,
} from '@/lib/local-engine-bridge'
import { normalizeParserCapabilities } from '@/lib/parser-capabilities'
import { isMislabelledSharedImageDownload } from '@/lib/image-download-source'
import { isTikTokPhotoPlaceholder } from '@/lib/tiktok-photo'
import { isKuaishouMarketingShell } from '@/lib/document-media-priority'
import { notifyTodayParseStatsChanged } from '@/lib/parse-stats'
import { explicitPublicParseLink, publicParseSource } from '@/lib/parse-source'
import { isTerminalParseCode } from '@/lib/parse-access-policy'
import type { UnifiedParseResult } from '@/lib/types'

const UNIFIED_PARSE_RELOAD_THRESHOLD = 60

export type UnifiedParseSuccessResult = UnifiedParseResult & {
    success: true
    data: NonNullable<UnifiedParseResult['data']>
}

let unifiedParseAttemptCount = 0

export class UnifiedParseReloadError extends Error {
    constructor() {
        super('Unified parse threshold reached')
        this.name = 'UnifiedParseReloadError'
    }
}

export function resetUnifiedParseAttemptCountForTests() {
    unifiedParseAttemptCount = 0
}

function maybeReloadUnifiedParsePage(deferReload = false): boolean {
    if (typeof window === 'undefined') {
        return false
    }

    if (!deferReload && unifiedParseAttemptCount >= UNIFIED_PARSE_RELOAD_THRESHOLD) {
        window.location.reload()
        return true
    }

    unifiedParseAttemptCount += 1
    return false
}

function normalizeSuccessPayload(payload: UnifiedParseResult, sourceUrl: string): UnifiedParseSuccessResult {
    const normalized = normalizeParserCapabilities(
        payload.data as unknown as Record<string, unknown>
    ) as NonNullable<UnifiedParseResult['data']>
    return {
        ...payload,
        success: true,
        // Keep valid canonical results, but the history/share/collection
        // source must not become a raw share caption or an unsafe URL.
        data: { ...normalized, url: explicitPublicParseLink(normalized.url) || sourceUrl },
    } as UnifiedParseSuccessResult
}

/** A parser's HTTP success is not proof that an image note was extracted.
 * Treat only the unambiguous empty-placeholder shape as failed. Real text-only
 * posts, image covers, valid galleries and mixed media continue unchanged. */
export function isEmptyImagePlaceholder(data: UnifiedParseSuccessResult['data']): boolean {
    if (data.kind !== 'image' && data.noteType !== 'image') return false
    const meaningful = (value: unknown): boolean => typeof value === 'string'
        && !/^(?:|无标题|無標題|未命名|Untitled|Unknown title|No title)$/i.test(value.trim())
    if ([data.title, data.desc, data.textContent, data.markdownContent].some(meaningful)) return false
    const source = (value: unknown) => typeof value === 'string' && Boolean(value.trim())
        && !isMislabelledSharedImageDownload(value)
    if ([data.cover, data.downloadVideoUrl, data.originDownloadVideoUrl, data.downloadAudioUrl, data.originDownloadAudioUrl].some(source)) return false
    if ((data.images || []).some(image => typeof image === 'string' ? source(image)
        : image && (source(image.url) || source(image.downloadUrl)))) return false
    return !(data.videos?.length || data.pages?.length || data.episodes?.length)
}

async function requestParseCandidate(endpoint: string, params: URLSearchParams, signal?: AbortSignal): Promise<UnifiedParseSuccessResult> {
    signal?.throwIfAborted()
    const separator = endpoint.includes('?') ? '&' : '?'
    const requestUrl = `${endpoint}${separator}${params.toString()}`
    let response: Response

    try {
        response = await abortableResult(fetch(requestUrl, {
            method: 'GET',
            cache: 'no-store',
            ...(signal ? { signal } : {}),
        }), signal)
        signal?.throwIfAborted()
    } catch (error) {
        signal?.throwIfAborted()
        throw new ApiRequestError({
            fallbackMessage: error instanceof Error ? error.message : 'Parser request failed',
        })
    }

    let payload: UnifiedParseResult | null = null
    try {
        payload = await abortableResult(response.json(), signal) as UnifiedParseResult
        signal?.throwIfAborted()
    } catch {
        signal?.throwIfAborted()
        throw new ApiRequestError({
            status: response.status,
        })
    }

    if (!response.ok || !payload?.success || !payload.data) {
        throw new ApiRequestError({
            code: payload?.code,
            status: payload?.status ?? response.status,
            requestId: payload?.requestId,
            details: payload?.details,
            fallbackMessage: payload?.error || payload?.message,
        })
    }

    const source = params.get('url') || ''
    const normalized = normalizeSuccessPayload(payload, source)
    if (isEmptyImagePlaceholder(normalized.data) || isTikTokPhotoPlaceholder(source, normalized.data)
        || isKuaishouMarketingShell(source, normalized.data)) {
        throw new ApiRequestError({
            code: 'PARSE_FAILED',
            fallbackMessage: 'The parser did not return any post content or downloadable media',
        })
    }
    return normalized
}

function isTerminalParseFailure(error: unknown): boolean {
    return error instanceof ApiRequestError && isTerminalParseCode(error.code)
}

function isVimeoUrl(value: string): boolean {
    try {
        const url = new URL(value)
        return /(^|\.)vimeo\.com$/i.test(url.hostname)
    } catch {
        return false
    }
}

async function tryVimeoNative(videoUrl: string, signal?: AbortSignal): Promise<UnifiedParseSuccessResult | null> {
    signal?.throwIfAborted()
    if (!isVimeoUrl(videoUrl)) return null
    try {
        return await requestParseCandidate('/api/vimeo-native', new URLSearchParams({ url: videoUrl }), signal)
    } catch (error) {
        signal?.throwIfAborted()
        if (isTerminalParseFailure(error)) throw error
        // Ordinary provider failures can fall through. Structured denial is
        // terminal; do not swap backends to work around it.
        return null
    }
}

async function tryDocumentFirst(sourceUrl: string, signal?: AbortSignal): Promise<UnifiedParseSuccessResult | null> {
    signal?.throwIfAborted()
    try {
        return await requestParseCandidate(
            API_ENDPOINTS.unified.documentParse,
            new URLSearchParams({ url: sourceUrl }),
            signal,
        )
    } catch (error) {
        signal?.throwIfAborted()
        // A source/redirect explicitly rejected by the first-party public URL
        // boundary must not be passed to a different backend as a workaround.
        if (isTerminalParseFailure(error) || (error instanceof ApiRequestError && (error.details?.parser === 'public-photo-catalog' || error.details?.parser === 'web-document') && error.details.noFallback === true)) throw error
        // The document route deliberately returns UNSUPPORTED_PLATFORM for
        // video-first sites and pages without a meaningful gallery/article.
        // Ordinary public-network failures may fall through. An explicit
        // challenge or access-control rejection above is not retried.
        return null
    }
}

export async function requestUnifiedParse(input: string, signal?: AbortSignal, options?: {deferReload?: boolean}): Promise<UnifiedParseSuccessResult> {
    signal?.throwIfAborted()
    const videoUrl = publicParseSource(input)
    if (!videoUrl) throw new ApiRequestError({
        code: 'BAD_REQUEST',
        fallbackMessage: 'Enter one public HTTP(S) link or share text with one public link',
    })
    // Batch collection depends on the current document for resumable rows.
    // Count its attempts as usual, but defer the legacy reload to a later
    // ordinary parse instead of destroying an in-progress or resumed batch.
    if (maybeReloadUnifiedParsePage(options?.deferReload)) {
        throw new UnifiedParseReloadError()
    }

    // Vimeo currently has an upstream yt-dlp anonymous-auth regression. Try
    // Vimeo's own player/config data first so public videos never touch browser
    // Cookie SQLite databases. This route supports both progressive MP4 and HLS.
    const vimeoNative = await tryVimeoNative(videoUrl, signal)
    signal?.throwIfAborted()
    if (vimeoNative) {
        notifyTodayParseStatsChanged()
        return vimeoNative
    }

    // Product pages, image posts and articles must be inspected before a generic
    // video extractor. Otherwise one embedded product video can cause us to
    // return early and silently lose the page gallery, caption and article text.
    // The same-origin route quickly declines normal video-first platforms.
    const documentPayload = await tryDocumentFirst(videoUrl, signal)
    signal?.throwIfAborted()
    if (documentPayload) {
        notifyTodayParseStatsChanged()
        return documentPayload
    }

    let localDiagnostic: string | null = null

    // Prefer the portable local engine for platforms that benefit from local
    // IP/login state. On current Chromium/Edge builds this request may require
    // explicit Local Network Access permission; the bridge layer requests
    // loopback access explicitly and records a useful diagnostic.
    if (typeof window !== 'undefined') {
        const localPayload = await parseWithLocalEngine(videoUrl, signal)
        signal?.throwIfAborted()
        if (localPayload?.success && localPayload.data) {
            const normalized = normalizeSuccessPayload(localPayload, videoUrl)
            if (!isEmptyImagePlaceholder(normalized.data) && !isTikTokPhotoPlaceholder(videoUrl, normalized.data)
                && !isKuaishouMarketingShell(videoUrl, normalized.data)) {
                notifyTodayParseStatsChanged()
                return normalized
            }
        }
        if (localPayload && !localPayload.success && isTerminalParseCode(localPayload.code)) {
            throw new ApiRequestError({
                code: localPayload.code,
                status: localPayload.status,
                requestId: localPayload.requestId,
                details: localPayload.details,
                fallbackMessage: localPayload.error || localPayload.message || getLastLocalEngineBridgeDiagnostic() || undefined,
            })
        }
        localDiagnostic = getLastLocalEngineBridgeDiagnostic()
    }

    const params = new URLSearchParams({ url: videoUrl })
    let lastError: unknown = null

    for (const endpoint of API_ENDPOINT_CANDIDATES.unified.parse) {
        signal?.throwIfAborted()
        try {
            const payload = await requestParseCandidate(endpoint, params, signal)
            signal?.throwIfAborted()
            notifyTodayParseStatsChanged()
            return payload
        } catch (error) {
            signal?.throwIfAborted()
            if (isTerminalParseFailure(error)) throw error
            lastError = error
        }
    }

    // Social gallery fallback only after the normal media parsers failed.
    // Match the actual current post, rather than interpreting a video cover as a gallery.
    try {
        const host = new URL(videoUrl).hostname
        if (/(^|\.)douyin\.com$|(^|\.)xiaohongshu\.com$|^xhslink\.com$/i.test(host)) {
            const gallery = await requestParseCandidate(API_ENDPOINTS.unified.documentParse, new URLSearchParams({url:videoUrl,postFallback:'1'}), signal)
            signal?.throwIfAborted()
            notifyTodayParseStatsChanged()
            return gallery
        }
    } catch (error) {
        signal?.throwIfAborted()
        if (isTerminalParseFailure(error)) throw error
        // Preserve the original actionable parser error.
    }

    signal?.throwIfAborted()
    // Do not replace a useful local failure with the old generic remote
    // "service unavailable" message. This is especially important when the
    // browser denied localhost/LNA permission or yt-dlp returned an actionable
    // authentication error.
    if (localDiagnostic) {
        throw new ApiRequestError({
            code: 'LOCAL_ENGINE_PARSE_FAILED',
            fallbackMessage: localDiagnostic,
        })
    }

    if (lastError) throw lastError
    throw new ApiRequestError({ fallbackMessage: 'No parser endpoint is configured' })
}