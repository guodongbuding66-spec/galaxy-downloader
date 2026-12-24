import { isSafePublicHttpUrl } from '@/lib/public-url'

/** The shared parser sometimes attaches its video/audio download endpoint to
 * a photo item. Do not request it as an image: it may deliver a different
 * media stream before the image downloader can inspect the response. */
export function isMislabelledSharedImageDownload(value: unknown): boolean {
    if (typeof value !== 'string') return false
    try {
        const url = new URL(value)
        return url.hostname.toLowerCase() === 'downloader-api.bhwa233.com'
            && url.pathname === '/api/download'
            && /^(?:video|audio)$/i.test(url.searchParams.get('type') || '')
    } catch {
        return false
    }
}

function staticImageSource(value: unknown): string | null {
    if (typeof value !== 'string' || !value.trim() || isMislabelledSharedImageDownload(value)) return null
    const raw = value.trim()
    try {
        const url = new URL(raw)
        if (!isSafePublicHttpUrl(url) || url.username || url.password) return null
        const host = url.hostname.toLowerCase()
        if (/\.(?:mp[34]|m4[av]|mov|webm|m3u8|mpd|ogg|ogv|wav|aac|flac)$/i.test(url.pathname)) return null
        // An explicitly named raster file or a known image-only CDN path.
        // Preserve the original signed URL; the first-party image relay still
        // validates content type and magic bytes on the actual download.
        if (/\.(?:avif|bmp|gif|jpe?g|png|webp)$/i.test(url.pathname)) return raw
        if (/^sns-(?:img|web)(?:-[a-z0-9]+)*\.(?:xhscdn|rednotecdn)\.com$/i.test(host)
            && url.pathname.length > 1) return raw
        return null
    } catch {
        return null
    }
}

/** Keep the legacy behavior of correctly formed image entries. Repair only
 * a known incompatible shared media endpoint, without changing real top-level
 * videos/audio or embedded-video entries in mixed posts. */
export function repairSharedImageEntry<T>(entry: T): T | null {
    if (typeof entry === 'string') return isMislabelledSharedImageDownload(entry) ? null : entry
    if (!entry || typeof entry !== 'object' || Array.isArray(entry)) return entry
    const image = entry as Record<string, unknown>
    const badPreview = isMislabelledSharedImageDownload(image.url)
    const badDownload = isMislabelledSharedImageDownload(image.downloadUrl)
    if (!badPreview && !badDownload) return entry
    const source = staticImageSource(image.url) || staticImageSource(image.downloadUrl)
    if (!source) return null
    return { ...image, url: source, downloadUrl: source } as T
}
