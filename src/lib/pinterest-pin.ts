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

type ExactPin = { pin: Record<string, unknown>; redux: boolean }

const REDUX_FIELDS = {
    isEligibleForImageDownload: 'is_eligible_for_image_download',
    isVideo: 'is_video', isPlayable: 'is_playable',
    isViewerRestricted: 'is_viewer_restricted', isHidden: 'is_hidden',
    hasHiddenInnerPin: 'has_hidden_inner_pin', isV1IdeaPin: 'is_v1_idea_pin',
    videos: 'videos', videoList: 'video_list', videoStatus: 'video_status',
    embed: 'embed', storyPinData: 'story_pin_data', storyPinDataId: 'story_pin_data_id',
    carouselData: 'carousel_data', collectionPin: 'collection_pin', shuffle: 'shuffle',
    shuffleAsset: 'shuffle_asset', musicAttributions: 'music_attributions',
    imageSignature: 'image_signature', title: 'title', gridTitle: 'grid_title',
    seoTitle: 'seo_title', description: 'description', gridDescription: 'grid_description',
    seoDescription: 'seo_description', createdAt: 'created_at',
} as const

// Pinterest also serves a public, data-only Redux bootstrap instead of Relay.
// Read only the exact Pin map entry and exact PinResource request key, never
// traverse arbitrary state/recommendations or execute inline scripts.
function reduxPins(htmlAttributes: string, body: string, id: string, encodedId: string): ExactPin[] | null {
    if (!/(?:^|\s)id\s*=\s*["']__PWS_INITIAL_PROPS__["'](?=\s|$)/i.test(htmlAttributes)
        || !/(?:^|\s)type\s*=\s*["']application\/json["'](?=\s|$)/i.test(htmlAttributes)) return []
    if (body.length > MAX_RELAY_BODY) return null
    try {
        const props = object(JSON.parse(body))
        const state = object(props?.initialReduxState)
        const records: unknown[] = []
        const map = object(state?.pins)
        if (map && Object.hasOwn(map,id)) records.push(map[id])
        const resources = object(object(state?.resources)?.PinResource)
        if (resources) {
            for (const [key, resource] of Object.entries(resources)) {
                let args: unknown
                try { args = JSON.parse(key) } catch { continue }
                if (!Array.isArray(args) || !args.some(pair => Array.isArray(pair) && pair[0] === 'id' && pair[1] === id)) continue
                if (args.some(pair => Array.isArray(pair) && pair[0] === 'id' && pair[1] !== id)) return null
                const data = object(resource)?.data
                if (data != null) records.push(data)
                if (records.length > MAX_RELAY_REQUESTS) return null
            }
        }
        return records.map(record => {
            const raw = object(record)
            if (!raw || raw.id !== id || raw.type !== 'pin' || (raw.node_id != null && raw.node_id !== encodedId)) throw new Error('Mismatched Pin')
            const pin: Record<string, unknown> = {}
            for (const [key, source] of Object.entries(REDUX_FIELDS)) pin[key] = raw[source]
            pin.images_orig = object(raw.images)?.orig
            pin.privacy = raw.privacy
            const pinner = object(raw.pinner)
            pin.pinner = { fullName: pinner?.full_name, username: pinner?.username }
            // A non-public or restricted record must never be overridden by
            // a duplicate public-looking Relay/Redux fragment.
            if (raw.privacy != null && raw.privacy !== 'public') pin.isViewerRestricted = true
            return { pin, redux: true }
        })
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
    const exact: ExactPin[] = []
    let count = 0
    for (const match of html.matchAll(/<script\b([^>]*)>([\s\S]*?)<\/script>/gi)) {
        const body = match[2].trim()
        const redux = reduxPins(match[1],body,id,encodedId)
        if (redux === null) return null
        exact.push(...redux)
        if (exact.length > MAX_RELAY_REQUESTS) return null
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
            exact.push({pin,redux:false})
        } catch { /* Ignore malformed data-only scripts. */ }
    }
    if (!exact.length) return null
    const mediaKeys = ['videos','videoList','videoStatus','embed','storyPinData','storyPinDataId',
        'carouselData','collectionPin','shuffle','shuffleAsset','musicAttributions']
    // A second response may be only a partial fragment, but an explicit
    // download denial or a video/mixed declaration on any exact record wins.
    if (exact.some(({pin}) => pin.isEligibleForImageDownload === false || pin.isVideo === true || pin.isPlayable === true
        || pin.isViewerRestricted === true || pin.isHidden === true || pin.hasHiddenInnerPin === true
        || pin.isV1IdeaPin === true || mediaKeys.some(key => hasMedia(pin[key])))) return null
    const verified = exact.filter(({pin,redux}) => pin.isEligibleForImageDownload === true && pin.isVideo === false
        && (!redux || (pin.isPlayable === false && pin.privacy === 'public' && typeof pin.imageSignature === 'string')))
    if (!verified.length) return null
    const originals = new Set(verified.map(({pin}) => originalImage(pin)))
    // Do not substitute a resized preview for an unavailable original, or
    // arbitrarily choose between conflicting original records.
    if (originals.size !== 1 || originals.has(null)) return null
    const image = originals.values().next().value!
    if (!image) return null
    const signature = new URL(image).pathname.split('/').pop()!.split('.')[0]
    if (exact.some(({pin}) => (hasMedia(pin.images_orig) && originalImage(pin) !== image)
        || (pin.imageSignature != null && pin.imageSignature !== signature))) return null
    const firstText = (keys: string[], max: number) => {
        for (const {pin} of exact) for (const key of keys) {
            const val = text(pin[key],max)
            if (val) return val
        }
        return ''
    }
    const author = exact.map(({pin}) => object(pin.pinner)).map(pinner => text(pinner?.fullName,200)||text(pinner?.username,200)).find(Boolean)
    const title = firstText(['title','gridTitle','seoTitle'],300) || `Pinterest ${id}`
    const description = firstText(['description','gridDescription','seoDescription'],50_000)
    return {
        title, description, textContent: description, author: author || undefined,
        publishedAt: firstText(['createdAt'],100) || undefined,
        siteName: 'Pinterest', platform: 'pinterest', documentType: 'post',
        images: [{ index: 1, url: image, downloadUrl: image }], videos: [],
    }
}
