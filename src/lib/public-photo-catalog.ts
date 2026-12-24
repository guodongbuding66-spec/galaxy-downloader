import { MAX_RASTER_BYTES } from './raster-image-file'
import { declaredContentLength, limitReadableStream } from './stream-byte-limit'
import type { UnifiedParseResult } from './types'

const METADATA_LIMIT = 4 * 1024 * 1024
type PhotoSource = { catalog: 'nasa' | 'loc' | 'cleveland'; id: string }
type Photo = { url: string; width: number; height: number; size: number }

export function isPublicPhotoItemRoute(url: URL): boolean {
    return (url.hostname === 'images.nasa.gov' && /^\/details(?:\/|$)/.test(url.pathname))
        || (['www.loc.gov','loc.gov'].includes(url.hostname) && /^\/item(?:\/|$)/.test(url.pathname))
        || (['www.clevelandart.org','clevelandart.org'].includes(url.hostname) && /^\/art\/.+/.test(url.pathname))
}
export function publicPhotoSource(url: URL): PhotoSource | null {
    if (!['https:', 'http:'].includes(url.protocol) || url.port || url.username || url.password) return null
    const nasa = url.hostname === 'images.nasa.gov' && /^\/details\/([A-Za-z0-9_-]{1,100})\/?$/.exec(url.pathname)
    if (nasa) return { catalog: 'nasa', id: nasa[1] }
    const loc = ['www.loc.gov', 'loc.gov'].includes(url.hostname) && /^\/item\/([A-Za-z0-9_-]{1,64})\/?$/.exec(url.pathname)
    if (loc) return { catalog: 'loc', id: loc[1] }
    const cma = ['www.clevelandart.org','clevelandart.org'].includes(url.hostname) && /^\/art\/([0-9]{4}\.[0-9]{1,12}(?:\.[A-Za-z0-9]{1,12}){0,4})\/?$/.exec(url.pathname)
    return cma ? { catalog: 'cleveland', id: cma[1] } : null
}
function record(value: unknown): Record<string, unknown> {
    return value && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : {}
}
function list(value: unknown): unknown[] { return Array.isArray(value) ? value : [] }
function plain(value: unknown, limit: number): string {
    return typeof value === 'string' ? value.replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').trim().slice(0, limit) : ''
}
function positive(value: unknown): value is number {
    return typeof value === 'number' && Number.isSafeInteger(value) && value > 0
}
function photo(value: Record<string, unknown>, raw: unknown, hostname: string, match: (path: string) => boolean): Photo | null {
    if (typeof raw !== 'string' || !positive(value.width) || !positive(value.height)
        || value.width > 32768 || value.height > 32768 || value.width * value.height > 64_000_000
        || !positive(value.size) || value.size > MAX_RASTER_BYTES) return null
    let url: URL
    try { url = new URL(raw) } catch { return null }
    if (url.protocol !== 'https:' || url.hostname !== hostname || url.port || url.username || url.password
        || url.search || url.hash || !match(url.pathname)) return null
    return { url: url.href, width: value.width, height: value.height, size: value.size }
}
function largest(photos: (Photo | null)[]): Photo | undefined {
    return photos.filter((p): p is Photo => p !== null).sort((a,b) => b.width * b.height - a.width * a.height || b.size - a.size)[0]
}

function nasaPhoto(source: PhotoSource, data: unknown) {
    const items = list(record(record(data).collection).items)
    const matches = items.flatMap(item => list(record(item).data).filter(d => {
        const row = record(d)
        return row.nasa_id === source.id && row.media_type === 'image'
    }).map(d => ({ item: record(item), row: record(d) })))
    if (matches.length !== 1) return null
    const { row, item } = matches[0]
    const pathPrefix = '/image/' + source.id + '/' + source.id + '~'
    const best = largest(list(item.links).map(link => {
        const r = record(link)
        return r.render === 'image' && ['alternate','canonical'].includes(String(r.rel)) ? photo(r, r.href, 'images-assets.nasa.gov', path =>
            path.startsWith(pathPrefix) && /^(large|medium|orig)\.(jpg|jpeg|png)$/i.test(path.slice(pathPrefix.length))) : null
    }))
    if (!best) return null
    return { title: plain(row.title, 400), description: plain(row.description, 4000), date: plain(row.date_created, 80), photos: [best] }
}
function locServiceFamily(value: string): string | null {
    let image: URL
    try { image = new URL(value) } catch { return null }
    if (image.protocol !== 'https:' || image.hostname !== 'tile.loc.gov' || image.port || image.username || image.password
        || image.search || image.hash || !/^\/storage-services\/service\/[A-Za-z0-9_./-]+\.(jpg|jpeg|png|gif)$/i.test(image.pathname)) return null
    return image.pathname.replace(/(?:_\d+px|[rtv])?\.(?:jpg|jpeg|png|gif)$/i, '')
}
function locPhoto(source: PhotoSource, data: unknown) {
    const root = record(data), item = record(root.item)
    let identity: URL
    try { if (typeof item.id !== 'string') return null; identity = new URL(item.id) } catch { return null }
    if (publicPhotoSource(identity)?.id !== source.id || publicPhotoSource(identity)?.catalog !== 'loc'
        || !list(item.original_format).includes('photo, print, drawing')) return null
    // Each files group contains alternate resolutions of one resource. Select
    // one bounded, raster service derivative per group; never collect site
    // chrome, related-items images, master TIFFs or repeated thumbnail sizes.
    const approved = new Set(list(item.image_url).flatMap(raw => {
        if (typeof raw !== 'string') return []
        try {
            const image = new URL(raw)
            image.hash = ''
            return [image.href]
        } catch { return [] }
    }))
    const summaries = list(item.resources).map(record)
    const summaryUrls = new Set(summaries.map(s => s.url))
    if (summaries.length !== summaryUrls.size || summaries.length !== list(root.resources).length) return null
    const resources = list(root.resources).map(record).filter(resource => {
        if (typeof resource.url !== 'string' || typeof resource.image !== 'string') return false
        const match = summaries.filter(item => item.url === resource.url && item.image === resource.image && item.files === list(resource.files).length)
        // A single resource preview establishes one image family. Multi-page
        // resources without an independently identified preview for each page
        // are deliberately out of scope (no silent incomplete gallery).
        return match.length === 1 && list(resource.files).length === 1
            && approved.has(resource.image) && locServiceFamily(resource.image) !== null
    })
    if (resources.length !== list(root.resources).length || resources.length > 100 || new Set(resources.map(r => r.url)).size !== summaryUrls.size) return null
    const photos = resources.slice(0, 100).flatMap(resource => list(resource.files).slice(0, 100).map(group =>
        largest(list(group).map(file => {
            const r = record(file)
            return typeof r.url === 'string' && approved.has(r.url) && locServiceFamily(r.url) === locServiceFamily(String(resource.image))
                && positive(r.width) && r.width > 150 && ['image/jpeg','image/png'].includes(String(r.mimetype)) ? photo(r, r.url, 'tile.loc.gov', path =>
                /^\/storage-services\/service\/[A-Za-z0-9_./-]+\.(jpg|jpeg|png)$/i.test(path)) : null
        })))).filter((p): p is Photo => p !== undefined)
    if (!photos.length || photos.length !== resources.length || new Set(photos.map(p => p.url)).size !== photos.length) return null
    const desc = list(item.description).map(d => plain(d, 1000)).filter(Boolean).join(' ').slice(0, 3600)
    const rights = plain(item.rights_information, 400)
    return { title: plain(item.title, 400), description: [desc, rights].filter(Boolean).join('\n'), date: plain(item.date, 80), photos: [...new Map(photos.map(p => [p.url,p])).values()].slice(0, 100) }
}
// CMA metadata dimensions and byte lengths are decimal strings. Use only
// bounded JPEG catalog renditions, not the separate master TIFF or videos.
function catalogInteger(value: unknown): number {
    return typeof value === 'string' && /^\d{1,12}$/.test(value) ? Number(value) : positive(value) ? value : 0
}
function clevelandPhoto(source: PhotoSource, data: unknown) {
    const row = record(record(data).data)
    let identity: PhotoSource | null = null
    try { if (typeof row.url === 'string') identity=publicPhotoSource(new URL(row.url)) } catch { return null }
    if (identity?.catalog !== 'cleveland' || identity.id !== source.id || row.accession_number !== source.id
        || row.share_license_status !== 'CC0'
        || !['Painting','Drawing','Print','Photograph','Sculpture','Textile','Ceramic','Vessel','Metalwork','Woodwork','Glass'].includes(String(row.type))) return null
    const images = record(row.images)
    const best = largest(['print','web'].map(rendition => {
        const r = record(images[rendition])
        const filename = source.id + '_' + rendition + '.jpg'
        if (r.filename !== filename) return null
        return photo({width:catalogInteger(r.width),height:catalogInteger(r.height),size:catalogInteger(r.filesize)}, r.url,
            'openaccess-cdn.clevelandart.org', path => path === '/' + source.id + '/' + filename)
    }))
    if (!best) return null
    const creators=list(row.creators).map(record).map(r=>plain(r.description||r.name,200)).filter(Boolean).slice(0,5).join('; ')
    return { title:plain(row.title,400), description:[creators,plain(row.creation_date,80),'The Cleveland Museum of Art · CC0',plain(row.wall_description,3000)].filter(Boolean).join('\n'), date:plain(row.creation_date,80), photos:[best] }
}
export async function resolvePublicPhoto(source: PhotoSource, url: string, signal: AbortSignal): Promise<UnifiedParseResult> {
    const siteName = source.catalog === 'nasa' ? 'NASA Image and Video Library' : source.catalog === 'loc' ? 'Library of Congress' : 'The Cleveland Museum of Art'
    const target = source.catalog === 'nasa' ? new URL('https://images-api.nasa.gov/search') : source.catalog === 'loc' ? new URL('https://www.loc.gov/item/' + source.id + '/') : new URL('https://openaccess-api.clevelandart.org/api/artworks/' + source.id)
    if (source.catalog === 'nasa') {
        target.searchParams.set('nasa_id', source.id)
        target.searchParams.set('media_type','image')
    } else if (source.catalog === 'loc') target.searchParams.set('fo','json')
    const fail = (status: number, code: string, error: string, noFallback = false): UnifiedParseResult => ({ success: false, status, code, error, url, details: { parser: 'public-photo-catalog', noFallback } })
    let response: Response
    try {
        response = await fetch(target, { redirect: 'manual', cache: 'no-store', signal: AbortSignal.any([signal, AbortSignal.timeout(12_000)]), headers: { Accept: 'application/json' } })
    } catch { return fail(502,'UPSTREAM_ERROR','The catalog metadata request failed or timed out.',true) }
    const rawLength = response.headers.get('content-length')?.trim()
    const declaredLength = declaredContentLength(response.headers)
    const encoding = response.headers.get('content-encoding')?.trim().toLowerCase()
    const knownEncoding = !encoding || encoding.split(',').every(value => /^(?:identity|gzip|x-gzip|deflate|br|zstd)$/.test(value.trim()))
    const identityEncoding = !encoding || encoding.split(',').every(value=>value.trim()==='identity')
    if (!response.ok || response.status !== 200 || !response.body
        || response.headers.has('content-range')
        || (rawLength !== undefined && (!/^\d+$/.test(rawLength) || declaredLength === null))
        || !knownEncoding
        || !/^application\/json(?:\s*;|$)/i.test(response.headers.get('content-type') || '')
        || (declaredLength ?? 0) > METADATA_LIMIT) {
        void response.body?.cancel().catch(() => undefined)
        if (response.status === 401 || response.status === 403) return fail(401,'AUTH_REQUIRED','The catalog denied access.',true)
        if (response.status === 429) return fail(429,'RATE_LIMITED','The catalog is rate limiting requests.',true)
        return fail(422,'UNSUPPORTED_PLATFORM','No matching public photo catalog metadata.',true)
    }
    let data: unknown
    try {
        const raw = await new Response(limitReadableStream(response.body, METADATA_LIMIT)).arrayBuffer()
        if (identityEncoding && declaredLength !== null && raw.byteLength !== declaredLength) {
            throw new Error('Incomplete catalog metadata')
        }
        data = JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(raw))
    } catch {
        return fail(502,'UPSTREAM_ERROR','The catalog returned invalid or oversized metadata.',true)
    }
    if (source.catalog === 'loc') {
        const root = record(data), item = record(root.item)
        if (root.unrestricted === false || item.unrestricted === false || item.access_restricted === true || item.display_offsite === false) {
            return fail(401,'AUTH_REQUIRED','The catalog restricts access to this item.',true)
        }
    }
    if (source.catalog === 'cleveland') {
        const license=record(record(data).data).share_license_status
        if (typeof license !== 'string' || !license) return fail(422,'UNSUPPORTED_PLATFORM','No confirmed public image license was returned by the catalog.',true)
        if (license !== 'CC0') return fail(401,'AUTH_REQUIRED','The catalog does not designate this item as an open CC0 image.',true)
    }
    const parsed = source.catalog === 'nasa' ? nasaPhoto(source, data) : source.catalog === 'loc' ? locPhoto(source, data) : clevelandPhoto(source,data)
    if (!parsed || !parsed.title) {
        // Only a clear non-photo response may continue through existing
        // generic parsers. Confirmed photo metadata with no valid image must
        // not become another provider's unrelated poster.
        let nonPhoto = false
        if (source.catalog === 'loc') {
            const item = record(record(data).item)
            const formats = list(item.original_format)
            try {
                const identity = typeof item.id === 'string' ? publicPhotoSource(new URL(item.id)) : null
                nonPhoto = identity?.catalog === 'loc' && identity.id === source.id && formats.length > 0 && !formats.includes('photo, print, drawing')
            } catch { /* ambiguous identity is not a non-photo result */ }
        } else if (source.catalog === 'nasa') {
            const rawItems = record(record(data).collection).items
            const items = list(rawItems)
            const exact = items.flatMap(item => list(record(item).data)).map(record).filter(row => row.nasa_id === source.id)
            nonPhoto = (Array.isArray(rawItems) && rawItems.length === 0) || (exact.length === 1 && ['video','audio'].includes(String(exact[0].media_type)))
        }
        return fail(422,'UNSUPPORTED_PLATFORM','No matching public raster photo rendition.',!nonPhoto)
    }
    const images = parsed.photos.map((p,index) => ({ index: index+1, url:p.url, downloadUrl:p.url }))
    return { success: true, data: {
        title:parsed.title, desc:parsed.description, textContent:parsed.description,
        siteName, publishedAt:parsed.date, documentType:'gallery', imageRendition:'catalog', cover:images[0].url, platform:'generic',
        url, kind:'image', noteType:'image', videoAudioMode:'not_applicable', mediaActions:{ video:'hide',audio:'hide' },
        downloadVideoUrl:null, downloadAudioUrl:null, originDownloadVideoUrl:null, originDownloadAudioUrl:null, images, videos:[],
    } }
}
