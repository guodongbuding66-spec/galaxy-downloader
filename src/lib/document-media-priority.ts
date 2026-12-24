/** A reproducible Kuaishou short-post response: the site's marketing shell
 * was treated as a document, because a /short-video/e page link looked like
 * a video URL to the generic scanner. Keep this predicate deliberately narrow
 * and shared between the document and unified parser paths. */
const KUAISHOU_SHELL_TITLE = /^短视频\s*[-–—]\s*快手$/
const KUAISHOU_SHELL_COPY = '快手是一款国民级短视频App。在快手，了解真实的世界，认识有趣的人，也可以记录真实而有趣的自己。快手，拥抱每一种生活。'

function isKuaishouHost(host: string): boolean {
    const normalized = host.toLowerCase()
    return normalized === 'kuaishou.com' || normalized.endsWith('.kuaishou.com')
}

function isKuaishouShortPost(source: string): boolean {
    try {
        const url = new URL(source)
        return isKuaishouHost(url.hostname) && /^\/short-video\/[^/]+\/?$/.test(url.pathname)
    } catch {
        return false
    }
}

function presentString(value: unknown): value is string {
    return typeof value === 'string' && Boolean(value.trim()) && value.trim() !== '#'
}

function record(value: unknown): Record<string, unknown> | undefined {
    return value && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : undefined
}

function imageSource(value: unknown): boolean {
    if (presentString(value)) return true
    const item = record(value)
    return presentString(item?.url) || presentString(item?.downloadUrl)
}

function actualMediaSource(value: unknown): boolean {
    if (!presentString(value)) return false
    // A URL to another HTML short-post page is not the media stream. Do not
    // infer a CDN URL by modifying it. Leave all other possible real sources
    // and existing trusted parser endpoints untouched.
    return !isKuaishouShortPost(value)
}

function embeddedMediaSource(value: unknown): boolean {
    if (presentString(value)) return actualMediaSource(value)
    const item = record(value)
    if (!item) return false
    // On the document route a proxy is built around originDownloadVideoUrl.
    // Validate the original when present rather than counting its proxy URL
    // as independent evidence of a stream.
    const video = item.originDownloadVideoUrl || item.downloadVideoUrl || item.url
    const audio = item.originDownloadAudioUrl || item.downloadAudioUrl
    return actualMediaSource(video) || actualMediaSource(audio)
}

interface KuaishouDocumentSignals {
    title?: unknown
    desc?: unknown
    description?: unknown
    textContent?: unknown
    markdownContent?: unknown
    images?: unknown
    videos?: unknown
    pages?: unknown
    episodes?: unknown
    downloadVideoUrl?: unknown
    originDownloadVideoUrl?: unknown
    downloadAudioUrl?: unknown
    originDownloadAudioUrl?: unknown
}

export function isKuaishouMarketingShell(source: string, data: KuaishouDocumentSignals): boolean {
    if (!isKuaishouShortPost(source) || !presentString(data.title) || !KUAISHOU_SHELL_TITLE.test(data.title.trim())) return false
    const text = [data.desc, data.description, data.textContent, data.markdownContent].filter(presentString)
    if (!text.length || !text.every(value => value.replace(/\s+/g, '') === KUAISHOU_SHELL_COPY)) return false
    if (Array.isArray(data.images) && data.images.some(imageSource)) return false
    if (Array.isArray(data.videos) && data.videos.some(embeddedMediaSource)) return false
    if (Array.isArray(data.pages) && data.pages.length || Array.isArray(data.episodes) && data.episodes.length) return false
    const video = data.originDownloadVideoUrl || data.downloadVideoUrl
    const audio = data.originDownloadAudioUrl || data.downloadAudioUrl
    return !actualMediaSource(video) && !actualMediaSource(audio)
}
