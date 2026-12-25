import type { ParsedWebDocument } from './web-document'
import { hasProductAccessChallenge } from './document-public-body'
import { decodeDocumentEntities, escapeDocumentMarkdownLiteral } from './document-source-url'

const MAX_SCRIPT = 2_500_000
const MAX_IMAGES = 120

export function isHomeDepotHost(url: URL): boolean {
    return url.hostname === 'homedepot.com' || url.hostname.endsWith('.homedepot.com')
}

export function homeDepotProductId(url: URL): string | null {
    if (!isHomeDepotHost(url) || !['https:', 'http:'].includes(url.protocol) || url.username || url.password || url.port) return null
    return url.pathname.match(/^\/(?:p|pep)\/(?:[^/]+\/)?(\d{6,16})\/?$/)?.[1] || null
}

type RecordValue = Record<string, unknown>
function record(value: unknown): RecordValue | null {
    return value !== null && typeof value === 'object' && !Array.isArray(value) ? value as RecordValue : null
}
function text(value: unknown, max: number): string {
    return typeof value === 'string' ? decodeDocumentEntities(value).replace(/<[^>]*>/g, ' ').trim().slice(0, max) : ''
}
function matchesId(value: unknown, id: string): boolean {
    return (typeof value === 'string' || typeof value === 'number') && String(value) === id
}

/** Read only a bounded JSON object after the known assignment; never evaluate
 * JavaScript or consume a later assignment/executable statement. */
function jsonObjectPrefix(body: string): RecordValue | null {
    const raw = body.trimStart()
    if (!raw.startsWith('{') || raw.length > MAX_SCRIPT) return null
    let depth = 0, quoted = false, escaped = false
    for (let i = 0; i < raw.length; i++) {
        const c = raw[i]
        if (quoted) {
            if (escaped) escaped = false
            else if (c === '\\') escaped = true
            else if (c === '"') quoted = false
            continue
        }
        if (c === '"') quoted = true
        else if (c === '{') depth++
        else if (c === '}' && --depth === 0) {
            // JSON.parse is the only interpretation of the data.
            try { return record(JSON.parse(raw.slice(0, i + 1))) } catch { return null }
        }
    }
    return null
}

type ProductImage = { key: string; url: string; size: number }
function productImage(raw: unknown): ProductImage | null {
    if (typeof raw !== 'string' || raw.length > 2048) return null
    try {
        const url = new URL(raw)
        if (url.protocol !== 'https:' || url.hostname !== 'images.thdstatic.com' || url.username || url.password || url.port) return null
        const match = url.pathname.match(/^(\/productImages\/[a-z0-9-]+\/[a-z0-9_-]+\/[a-z0-9_.-]+?)(?:_(\d{2,5}))?(\.(?:jpe?g|png|webp|avif|gif))$/i)
        if (!match) return null
        url.hash = ''
        return { key: match[1] + match[3], url: url.href, size: Number(match[2] || 0) }
    } catch { return null }
}
function catalogImage(value: unknown): ProductImage | null {
    const image = record(value)
    if (!image || typeof image.url !== 'string') return null
    if (!image.url.includes('<SIZE>')) return productImage(image.url)
    const sizes = Array.isArray(image.sizes) ? image.sizes
        .filter(size => (typeof size === 'string' || typeof size === 'number') && /^\d{2,5}$/.test(String(size)))
        .map(Number).filter(n => n >= 32 && n <= 8192) : []
    // Use exactly the largest rendition the product record explicitly lists,
    // not an invented suffix or a guessed original.
    return sizes.length ? productImage(image.url.replace('<SIZE>', String(Math.max(...sizes)))) : null
}

export function extractHomeDepotProduct(base: URL, html: string): ParsedWebDocument | null {
    const id = homeDepotProductId(base)
    if (!id || hasProductAccessChallenge(html)) return null
    const images = new Map<string, ProductImage>()
    let name = '', description = '', productMatched = false
    function add(image: ProductImage | null) {
        if (!image) return
        const prev = images.get(image.key)
        if (prev ? image.size > prev.size : images.size < MAX_IMAGES) images.set(image.key, image)
    }
    // Only product-ID-matched structured records can introduce assets. An
    // advertisement, a recommendation, or a logo never gets a gallery entry.
    for (const match of html.matchAll(/<script\b([^>]*)>([\s\S]*?)<\/script>/gi)) {
        const body = match[2]!.trim()
        if (!body || body.length > MAX_SCRIPT) continue
        if (/^window\.__APOLLO_STATE__\s*=/.test(body)) {
            const state = jsonObjectPrefix(body.replace(/^window\.__APOLLO_STATE__\s*=\s*/, ''))
            const product = record(state?.['base-catalog-' + id])
            const identities = record(product?.identifiers)
            if (!product || !matchesId(identities?.itemId, id) || (product.itemId != null && !matchesId(product.itemId, id))) continue
            productMatched = true
            name ||= text(identities?.productLabel, 1000)
            const info = record(product.info)
            description ||= text(info?.description, 20_000)
            const media = record(product.media)
            if (Array.isArray(media?.images)) for (const image of media.images.slice(0, MAX_IMAGES)) add(catalogImage(image))
            continue
        }
        if (!/(?:^|\s)type\s*=\s*['"]application\/ld\+json['"]/i.test(match[1]!)) continue
        let data: unknown
        try { data = JSON.parse(body) } catch { continue }
        const dataRecord = record(data)
        const candidates = Array.isArray(data) ? data : Array.isArray(dataRecord?.['@graph']) ? dataRecord['@graph'] : [data]
        for (const value of candidates.slice(0, 100)) {
            const item = record(value)
            if (!item || item['@type'] !== 'Product' || !matchesId(item.productID, id)) continue
            const offers = record(item.offers)
            if (typeof offers?.url === 'string') {
                try { if (homeDepotProductId(new URL(offers.url, base)) !== id) continue } catch { continue }
            }
            productMatched = true
            name = text(item.name, 1000) || name
            description = text(item.description, 20_000) || description
            const originals = Array.isArray(item.image) ? item.image : [item.image]
            for (const raw of originals.slice(0, MAX_IMAGES)) add(productImage(typeof raw === 'string' ? raw : record(raw)?.url))
        }
    }
    if (!productMatched || !images.size) return null
    // No page-wide gallery scan. Upgrade only already identified assets to
    // a larger, literal, public URL actually present on the page.
    for (const match of html.matchAll(/https:\/\/images\.thdstatic\.com\/productImages\/[a-z0-9_./-]+\.(?:jpe?g|png|webp|avif|gif)(?![a-z0-9?&#%])/gi)) {
        const candidate = productImage(match[0])
        if (candidate && images.has(candidate.key) && !new URL(images.get(candidate.key)!.url).search) add(candidate)
    }
    const title = name || 'Home Depot ' + id
    return {
        title, description, textContent: description,
        markdownContent: [title, description].filter(Boolean).map(escapeDocumentMarkdownLiteral).join('\n\n'),
        platform: 'homedepot', documentType: 'product', siteName: 'The Home Depot',
        images: Array.from(images.values(), (image, index) => ({ index: index + 1, url: image.url, downloadUrl: image.url })),
        videos: [],
    }
}
