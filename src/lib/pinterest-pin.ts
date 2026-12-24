import type { ParsedWebDocument } from './web-document'

const PIN_ID_RE = /^\d{5,24}$/
const MAX_RELAY_BODY = 2_500_000
const MAX_RELAY_REQUESTS = 60

export function isPinterestSource(url: URL): boolean {
    return url.hostname === 'pin.it' || url.hostname === 'pinterest.com' || url.hostname.endsWith('.pinterest.com')
}

export function pinterestPinId(url: URL): string | null {
    if (!['http:', 'https:'].includes(url.protocol) || !isPinterestSource(url) || url.hostname === 'pin.it' || url.username || url.password || url.port) return null
    return url.pathname.match(/^\/pin\/(?:[^/]+--)?(\d{5,24})\/?$/)?.[1] || null
}

function object(value: unknown): Record<string, unknown> | null {
    return value && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : null
}

function text(value: unknown, max: number): string {
    return typeof value === 'string' ? value.trim().slice(0, max) : ''
}

function hasMedia(value: unknown): boolean {
    if (value == null || value === false || value === '') return false
    if (Array.isArray(value)) return value.length > 0
    const record = object(value)
    return record ? Object.keys(record).length > 0 : true
}

function originalImage(pin: Record<string, unknown>): string | null {
    const raw = object(pin.images_orig)?.url
    if (typeof raw !== 'string') return null
    try {
        const url = new URL(raw)
        const path = url.pathname.match(/^\/originals\/([a-f0-9]{2})\/([a-f0-9]{2})\/([a-f0-9]{2})\/([a-f0-9]{32})\.(?:jpe?g|png|webp|gif|avif|bmp)$/i)
        if (url.protocol !== 'https:' || url.hostname !== 'i.pinimg.com' || url.port || url.username || url.password
            || !path || path[1]+path[2]+path[3] !== path[4].slice(0,6)) return null
        if (pin.imageSignature != null && pin.imageSignature !== path[4]) return null
        url.hash = ''
        return url.href
    } catch { return null }
}

/** Exact public image-only Pin, explicitly eligible for Pinterest image download.
 * Relay calls contain data-only JSON arguments; never execute JavaScript or scan
 * a page for arbitrary CDN URLs. Unverified/video/carousel Pins fall back to
 * the normal media parser instead of returning their posters or site assets. */
export function extractPinterestPin(source: URL, html: string): ParsedWebDocument | null {
    const id = pinterestPinId(source)
    if (!id || !PIN_ID_RE.test(id)) return null
    const encodedId = btoa('Pin:'+id)
    const exact: Record<string, unknown>[] = []
    let count = 0
    for (const match of html.matchAll(/<script\b[^>]*>([\s\S]*?)<\/script>/gi)) {
        const body = match[1].trim()
        if (!body.startsWith('window.__PWS_RELAY_REGISTER_COMPLETED_REQUEST__(')) continue
        if (++count > MAX_RELAY_REQUESTS) return null
        if (body.length > MAX_RELAY_BODY) continue
        const call = body.match(/^window\.__PWS_RELAY_REGISTER_COMPLETED_REQUEST__\(([\s\S]*?)\)\s*;?$/)
        if (!call) continue
        try {
            const args: unknown = JSON.parse('['+call[1]+']')
            if (!Array.isArray(args) || args.length !== 2 || typeof args[0] !== 'string') continue
            const query = object(JSON.parse(decodeURIComponent(args[0])))
            if (object(query?.variables)?.pinId !== id) continue
            const payload = object(args[1])
            const result = object(object(payload?.data)?.v3GetPinQueryv2)
            const pin = object(result?.data)
            if (!pin || pin.entityId !== id || (pin.id !== id && pin.id !== encodedId)) continue
            exact.push(pin)
        } catch { /* Ignore malformed data-only scripts. */ }
    }
    if (!exact.length) return null
    const mediaKeys = ['videos','videoList','videoStatus','embed','storyPinData','storyPinDataId',
        'carouselData','collectionPin','shuffle','shuffleAsset','musicAttributions']
    // A second response may be only a partial fragment, but an explicit
    // download denial or a video/mixed declaration on any exact record wins.
    if (exact.some(pin => pin.isEligibleForImageDownload === false || pin.isVideo === true
        || pin.isViewerRestricted === true || pin.isHidden === true || pin.hasHiddenInnerPin === true
        || pin.isV1IdeaPin === true || mediaKeys.some(key => hasMedia(pin[key])))) return null
    const verified = exact.filter(pin => pin.isEligibleForImageDownload === true && pin.isVideo === false)
    if (!verified.length) return null
    const originals = new Set(verified.map(originalImage))
    // Do not substitute a resized preview for an unavailable original, or
    // arbitrarily choose between conflicting original records.
    if (originals.size !== 1 || originals.has(null)) return null
    const image = originals.values().next().value!
    if (!image) return null
    const firstText = (keys: string[], max: number) => {
        for (const pin of exact) for (const key of keys) {
            const val = text(pin[key],max)
            if (val) return val
        }
        return ''
    }
    const author = exact.map(pin => object(pin.pinner)).map(pinner => text(pinner?.fullName,200)||text(pinner?.username,200)).find(Boolean)
    const title = firstText(['title','gridTitle','seoTitle'],300) || `Pinterest ${id}`
    const description = firstText(['description','gridDescription','seoDescription'],50_000)
    return {
        title, description, textContent: description, author: author || undefined,
        publishedAt: firstText(['createdAt'],100) || undefined,
        siteName: 'Pinterest', platform: 'pinterest', documentType: 'post',
        images: [{ index: 1, url: image, downloadUrl: image }], videos: [],
    }
}
