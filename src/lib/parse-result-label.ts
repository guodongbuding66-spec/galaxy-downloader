import { explicitPublicParseLink } from '@/lib/parse-source'
import { parsedMediaUrl } from '@/lib/media-download-options'
import { declaredRasterType, hasKnownRasterPath } from '@/lib/raster-image-file'
import { declaredDirectMediaType, hasKnownMediaPath } from '@/lib/direct-media-file'
import { getPlatformLabel } from '@/lib/platforms'
import { isMislabelledSharedImageDownload, repairSharedImageEntry } from '@/lib/image-download-source'
import type { Dictionary, ResultDict } from '@/lib/i18n/types'
import type { UnifiedParseResult } from '@/lib/types'

type ParsedContentKind = keyof ResultDict['parsedContent']
type ParsedData = NonNullable<UnifiedParseResult['data']>
type MediaItem = Pick<ParsedData, 'videoAudioMode' | 'downloadVideoUrl' | 'downloadAudioUrl' | 'originDownloadVideoUrl' | 'originDownloadAudioUrl' | 'qualityOptions'>

const PLACEHOLDER = /^(?:无标题|無標題|未命名|Untitled|Unknown title|No title|#)$/i

function hasText(value: unknown): boolean {
    return typeof value === 'string' && Boolean(value.trim()) && !PLACEHOLDER.test(value.trim())
}

/** A display label is about the parsed shape, never a media access or
 * successful-download guarantee. Do not count a page URL or a placeholder as
 * an independent stream. Reuse the existing parsed-media URL boundary. */
function mediaSource(value: unknown, source: string, kind: 'video' | 'audio'): boolean {
    if (typeof value !== 'string' || /[\s\\\u0000-\u001f\u007f]/u.test(value.trim()) || !parsedMediaUrl(value, source)) return false
    const url = new URL(value.trim(), 'https://galaxy.invalid')
    // A poster or a known opposite-type download job is not a stream of
    // the requested kind. Do not infer unknown codecs from a generic suffix.
    if (hasKnownRasterPath(url) || ['/api/proxy-image', '/api/image-proxy'].includes(url.pathname)) return false
    if (url.pathname === '/api/download') {
        const declared = url.searchParams.get('type')?.toLowerCase()
        if ((declared === 'audio' || declared === 'video') && declared !== kind) return false
    }
    return !(kind === 'video' && /\.(?:mp3|m4a|aac|wav|flac|opus|aiff|wma)$/i.test(url.pathname))
}

function videoSource(item: Partial<MediaItem>, source: string): boolean {
    if (item.videoAudioMode === 'pure_music') return false
    return mediaSource(item.downloadVideoUrl, source, 'video') || mediaSource(item.originDownloadVideoUrl, source, 'video')
        || (Array.isArray(item.qualityOptions) && item.qualityOptions.some(option => option
            && (typeof option.vcodec !== 'string' || option.vcodec.trim().toLowerCase() !== 'none')
            && mediaSource(option.downloadUrl, source, 'video')))
}

function audioSource(item: Partial<MediaItem>, source: string): boolean {
    return mediaSource(item.downloadAudioUrl, source, 'audio') || mediaSource(item.originDownloadAudioUrl, source, 'audio')
}

function imageSource(value: unknown): boolean {
    if (typeof value !== 'string' || isMislabelledSharedImageDownload(value)) return false
    const raw = value.trim()
    if (/[\s\\\u0000-\u001f\u007f]/u.test(raw)) return false
    if (!explicitPublicParseLink(raw) && !/^\/api\/(?:proxy-image|image-proxy)\?[^?]/.test(raw)) return false
    const url = new URL(raw, 'https://galaxy.invalid')
    return !hasKnownMediaPath(url) && !/\.(?:m3u8|mpd)$/i.test(url.pathname)
        && !(url.pathname === '/api/download' && /^(?:video|audio)$/i.test(url.searchParams.get('type') || ''))
}

function hasParsedImages(data: ParsedData): boolean {
    if (!Array.isArray(data.images) || data.noteType === 'audio' || data.kind === 'audio') return false
    const cover = typeof data.cover === 'string' ? data.cover.trim() : ''
    return data.images.some(raw => {
        const image = repairSharedImageEntry(raw)
        if (!image) return false
        const candidates = typeof image === 'string' ? [image] : [image.url, image.downloadUrl]
        return candidates.some(value => imageSource(value) && (data.noteType === 'image' || data.kind === 'image' || (value?.trim() !== cover)))
    })
}

/** Classify confirmed parser fields, not the platform key, title, poster or
 * the optimistic `kind` alone. An article may contain images without losing
 * its body/summary distinction; a video with separate audio tracks is still
 * a video, not a mixed-image post. */
export function classifyParsedContent(data: ParsedData): ParsedContentKind {
    const source = typeof data.url === 'string' ? data.url : ''
    const mime = typeof data.directFile?.contentType === 'string' ? data.directFile.contentType.split(';')[0]!.trim().toLowerCase() : ''
    // A direct-file result carries a content-type probe; no codec/track or
    // remote transfer assertion is made here. The source must be explicit.
    if (explicitPublicParseLink(source)) {
        if (mime && declaredRasterType(mime)) return 'image'
        const media = declaredDirectMediaType(mime)
        if (media) return media.kind
    }

    const text = [data.textContent, data.markdownContent, data.desc].some(hasText)
    const images = hasParsedImages(data)
    const pages = Array.isArray(data.pages) ? data.pages.filter(Boolean) : []
    const videos = Array.isArray(data.videos) ? data.videos.filter(Boolean) : []
    const episodes = Array.isArray(data.episodes) ? data.episodes.filter(item => item && hasText(item.id) && hasText(item.title)) : []
    const collection = episodes.length > 0
        || pages.filter(item => typeof item.page === 'number' && item.page > 0 && hasText(item.cid)).length > 1
        || videos.filter(item => hasText(item.id) && hasText(item.title)).length > 1
    const video = ((data.kind !== 'audio' && data.noteType !== 'audio') && videoSource(data, source))
        || [...pages, ...videos].some(item => videoSource(item, source))
    const audio = audioSource(data, source) || [...pages, ...videos, ...episodes].some(item => audioSource(item, source))
    const article = text && (data.documentType === 'article' || data.textScope === 'body')
    if (data.documentType === 'product' && (text || images || video || audio)) return 'product'
    if (article) {
        if (video || audio) return 'documentMedia'
        if (data.textScope === 'summary') return 'documentSummary'
        if (data.textScope === 'body') return 'documentBody'
        return 'document'
    }
    // A selectable episode result is a collection even when its currently
    // selected episode happens to have an audio source.
    if (episodes.length > 0 || (data.kind === 'picker' && collection)) return 'collection'
    if (images && (video || audio)) return 'mixed'
    if (video) return 'video'
    if (audio) return 'audio'
    if (images) return text ? 'imageText' : 'image'
    if (collection) return 'collection'
    if (text) return data.textScope === 'summary' ? 'documentSummary' : 'text'
    return 'unconfirmed'
}

/** Keep the provider identity separate from what the parser actually returned. */
export function getParsedResultLabel(data: ParsedData, dict: Pick<Dictionary, 'history' | 'guide' | 'result'>): string {
    return `${getPlatformLabel(data.platform, dict)} · ${dict.result.parsedContent[classifyParsedContent(data)]}`
}

/** A metadata response without an identifiable content type gets a neutral
 * receipt, not the same visual success state as an identified result. */
export function getParsedResultStatus(data: ParsedData, dict: Pick<Dictionary, 'history' | 'guide' | 'result' | 'toast'>) {
    const kind = classifyParsedContent(data)
    const identified = kind !== 'unconfirmed'
    const prefix = identified ? dict.toast.douyinParseSuccess : dict.result.parsedUnconfirmed
    return { identified, text: `${prefix} · ${getPlatformLabel(data.platform, dict)} · ${dict.result.parsedContent[kind]}` }
}
