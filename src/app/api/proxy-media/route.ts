import { NextRequest, NextResponse } from 'next/server'

import { normalizeSingleByteRange, validPartialRange } from '@/lib/http-range'
import { isSafePublicHttpUrl } from '@/lib/public-url'
import { declaredContentLength, limitReadableStream } from '@/lib/stream-byte-limit'

const USER_AGENT = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36'
const MAX_REDIRECTS = 5
const MAX_MEDIA_BYTES = 8 * 1024 * 1024 * 1024

function safeSourceReferer(value: string | null): string | null {
    if (!value) return null
    try {
        const url = new URL(value)
        if (!isSafePublicHttpUrl(url)) return null
        return url.toString()
    } catch {
        return null
    }
}

// A CDN URL often has no suffix. Use the declared container first rather
// than labelling every extensionless response MP4.
const VIDEO_TYPES = new Map([
    ['video/mp4', 'mp4'], ['video/webm', 'webm'], ['video/quicktime', 'mov'],
    ['video/x-m4v', 'm4v'], ['video/x-matroska', 'mkv'], ['video/mpeg', 'mpeg'],
    ['video/mp2t', 'ts'], ['video/ogg', 'ogv'], ['video/x-msvideo', 'avi'],
    ['video/3gpp', '3gp'], ['video/3gpp2', '3g2'],
])
const TYPES_BY_EXTENSION = new Map([...VIDEO_TYPES].map(([type, extension]) => [extension, type]))
const BINARY_TYPES = new Set(['application/octet-stream', 'binary/octet-stream'])

function fileContainer(url: URL, declared: string): { type: string; extension: string } | null {
    const suffix = url.pathname.match(/\.([a-z0-9]{2,6})$/i)?.[1]?.toLowerCase()
    const pathExtension = suffix && TYPES_BY_EXTENSION.has(suffix) ? suffix : undefined
    if (declared.startsWith('video/')) {
        return { type: declared, extension: VIDEO_TYPES.get(declared) || pathExtension || 'bin' }
    }
    // A .mp4 URL can return an explicit text/html, XML or JSON error page.
    // A URL suffix must never overrule such an explicit type.
    if (!BINARY_TYPES.has(declared) && (declared || !pathExtension)) return null
    return {
        type: (pathExtension && TYPES_BY_EXTENSION.get(pathExtension)) || 'application/octet-stream',
        extension: pathExtension || 'bin',
    }
}

function safeFilename(value: string, extension: string): string {
    const cleaned = value
        .replace(/[\u0000-\u001f\u007f<>:"/\\|?*]+/g, '-')
        .replace(/\s+/g, ' ')
        .trim()
        .replace(/\.(?:mp4|webm|mov|m4v|mkv|mpeg|ts|ogv|avi|3gp|3g2|bin)$/i, '')
    // Avoid truncating a surrogate pair and throwing in encodeURIComponent.
    const stem = Array.from(cleaned).slice(0, 120).join('') || 'media'
    return encodeURIComponent(stem + '.' + extension).replace(/['()*]/g,
        char => '%' + char.charCodeAt(0).toString(16).toUpperCase())
}

async function fetchMedia(
    initialUrl: URL,
    sourceReferer: string | null,
    range: string | null,
    ifRange: string | null,
    signal: AbortSignal,
): Promise<{ response: Response; finalUrl: URL }> {
    let current = initialUrl
    for (let redirect = 0; redirect <= MAX_REDIRECTS; redirect += 1) {
        if (!isSafePublicHttpUrl(current)) throw new Error('Media URL is not allowed')
        const headers = new Headers({
            Accept: 'video/mp4,video/webm,video/*;q=0.9,application/octet-stream;q=0.8,*/*;q=0.5',
            'Accept-Encoding': 'identity',
            'User-Agent': USER_AGENT,
        })
        if (sourceReferer) headers.set('Referer', sourceReferer)
        if (range) {
            headers.set('Range', range)
            if (ifRange) headers.set('If-Range', ifRange)
        }
        const response = await fetch(current.toString(), {
            method: 'GET',
            headers,
            redirect: 'manual',
            signal,
            cache: 'no-store',
        })
        if (response.status >= 300 && response.status < 400) {
            const location = response.headers.get('location')
            void response.body?.cancel()
            if (!location) throw new Error(`Media redirect ${response.status} has no Location`)
            current = new URL(location, current)
            continue
        }
        return { response, finalUrl: current }
    }
    throw new Error('Media exceeded redirect limit')
}

export async function GET(request: NextRequest) {
    const rawTarget = request.nextUrl.searchParams.get('url')?.trim() || ''
    let target: URL
    try {
        target = new URL(rawTarget)
    } catch {
        return NextResponse.json({ error: 'Invalid media url' }, { status: 400 })
    }
    if (!isSafePublicHttpUrl(target)) {
        return NextResponse.json({ error: 'Media url is not allowed' }, { status: 400 })
    }

    let range: string | null
    try {
        range = normalizeSingleByteRange(request.headers.get('range'))
    } catch {
        return NextResponse.json({ error: 'Range must be a single valid bytes range' }, { status: 400 })
    }

    const ifRange = range ? request.headers.get('if-range') : null
    if (ifRange && ifRange.length > 256) {
        return NextResponse.json({ error: 'If-Range validator is too long' }, { status: 400 })
    }
    const sourceReferer = safeSourceReferer(request.nextUrl.searchParams.get('source'))
    const requestedName = request.nextUrl.searchParams.get('name')?.trim() || ''

    try {
        const { response: upstream, finalUrl } = await fetchMedia(target, sourceReferer, range, ifRange, request.signal)
        if (upstream.status === 416 && range) {
            void upstream.body?.cancel()
            const headers = new Headers({ 'Cache-Control': 'private, no-store' })
            const size = upstream.headers.get('content-range')
            if (size && /^bytes \*\/\d+$/i.test(size)) headers.set('Content-Range', size)
            return NextResponse.json({ error: 'Requested range is not satisfiable' }, { status: 416, headers })
        }
        if (upstream.status === 206 && (!range || !validPartialRange(
            range, upstream.headers.get('content-range'), upstream.headers.get('content-length'),
        ))) {
            void upstream.body?.cancel()
            return NextResponse.json({ error: 'Upstream partial response does not match the requested range' }, { status: 502 })
        }
        if (upstream.status !== 200 && upstream.status !== 206) {
            void upstream.body?.cancel()
            return NextResponse.json({ error: `Upstream media request failed (${upstream.status})` }, { status: 502 })
        }
        if (!upstream.body) {
            return NextResponse.json({ error: 'Upstream media has no response body' }, { status: 502 })
        }

        const declaredLength = declaredContentLength(upstream.headers)
        if (declaredLength !== null && declaredLength > MAX_MEDIA_BYTES) {
            void upstream.body.cancel()
            return NextResponse.json({ error: 'Media exceeds size limit' }, { status: 413 })
        }

        const contentType = (upstream.headers.get('content-type') || '').split(';')[0]!.trim().toLowerCase()
        const container = fileContainer(finalUrl, contentType)
        if (!container) {
            void upstream.body.cancel()
            return NextResponse.json({ error: 'Upstream response is not a downloadable video' }, { status: 415 })
        }

        const headers = new Headers()
        headers.set('Content-Type', container.type)
        headers.set('Content-Disposition', `attachment; filename*=UTF-8''${safeFilename(requestedName, container.extension)}`)
        headers.set('Cache-Control', 'private, no-store')
        headers.set('X-Robots-Tag', 'noindex, nofollow, noarchive')
        headers.set('Cross-Origin-Resource-Policy', 'same-origin')
        headers.set('X-Content-Type-Options', 'nosniff')
        headers.set('X-Galaxy-Max-Media-Bytes', String(MAX_MEDIA_BYTES))
        for (const name of ['content-length', 'accept-ranges', 'etag', 'last-modified', ...(upstream.status === 206 ? ['content-range'] : [])]) {
            const value = upstream.headers.get(name)
            if (value) headers.set(name, value)
        }

        // Content-Length is only advisory: chunked responses may omit it or lie.
        // Always enforce the byte ceiling on the actual stream as well.
        const limitedBody = limitReadableStream(upstream.body, MAX_MEDIA_BYTES)
        return new NextResponse(limitedBody, {
            status: upstream.status === 206 ? 206 : 200,
            headers,
        })
    } catch (error) {
        return NextResponse.json(
            { error: error instanceof Error ? error.message : 'Media proxy failed' },
            { status: 502 },
        )
    }
}
