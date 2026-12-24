import { isSafePublicHttpUrl } from '@/lib/public-url'

export function isTikTokPhotoSource(raw: string): boolean {
    try {
        const url = new URL(raw)
        return (url.hostname === 'tiktok.com' || url.hostname.endsWith('.tiktok.com'))
            && /^\/@[^/]+\/photo\/\d+\/?$/.test(url.pathname)
    } catch {
        return false
    }
}

const isPlaceholder = (raw: unknown): boolean => typeof raw !== 'string'
    || /^(?:|tiktok(?: media|\s*-\s*make your day)?|untitled|无标题|無標題)$/i.test(raw.trim())
    || /(?:^|\/)static\/(?:js|css)\//i.test(raw)
    || /\.(?:m?js|css)$/i.test(raw.trim())

function crediblePhoto(raw: unknown): boolean {
    if (typeof raw !== 'string') return false
    try {
        const url = new URL(raw)
        if (!isSafePublicHttpUrl(url) || url.username || url.password
            || /(?:^|\/)static\/(?:js|css)\//i.test(url.pathname)
            || /\.(?:m?js|css|html?|mp[34]|m4[av]|webm|mov|m3u8|mpd)$/i.test(url.pathname)) return false
        if (/\.(?:avif|bmp|gif|jpe?g|png|webp)$/i.test(url.pathname)) return true
        return /(?:^|\.)tiktokcdn(?:-us|-eu)?\.com$/i.test(url.hostname)
            && /(?:photo|image|tplv-.*(?:webp|jpeg|png))/i.test(url.pathname)
    } catch {
        return false
    }
}

/** A known /photo/ link plus only a generic TikTok title, no actual
 * caption and no credible static media is not a successful photo result.
 * In particular, do not turn an opaque video relay into a photo result. */
export function isTikTokPhotoPlaceholder(source: string, data: Record<string, unknown>): boolean {
    if (!isTikTokPhotoSource(source) && !(typeof data.url === 'string' && isTikTokPhotoSource(data.url))) return false
    if (![data.title,data.desc,data.textContent,data.markdownContent].every(isPlaceholder)) return false
    const images = Array.isArray(data.images) ? data.images : []
    return !images.some((image: unknown) => {
        if (typeof image === 'string') return crediblePhoto(image)
        if (!image || typeof image !== 'object') return false
        const entry=image as Record<string, unknown>
        return crediblePhoto(entry.url) || crediblePhoto(entry.downloadUrl)
    })
}
