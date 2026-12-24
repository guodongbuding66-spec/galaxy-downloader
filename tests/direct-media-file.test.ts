import { createHash } from 'node:crypto'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { NextRequest } from 'next/server'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { GET as parse } from '@/app/api/web-document/route'
import { GET as relay } from '@/app/api/proxy-media/route'
import { MAX_MEDIA_BYTES } from '@/lib/direct-media-file'
import { buildMediaPreviewUrl, buildPrimaryResultPreview } from '@/components/downloader/media-preview'
import type { UnifiedParseResult } from '@/lib/types'
import { requestUnifiedParse, resetUnifiedParseAttemptCountForTests } from '@/lib/unified-parse'

const site = 'https://galaxy.example'
const publicFile = 'https://cdn.example.org/asset'

function parseRequest(source = publicFile) {
    return new NextRequest(`${site}/api/web-document?${new URLSearchParams({ url: source })}`)
}

function relayRequest(source = publicFile, name = 'clip', range?: string) {
    return new NextRequest(`${site}/api/proxy-media?${new URLSearchParams({ url: source, name })}`, range ? {
        headers: { Range: range },
    } : undefined)
}

function trackedResponse(type: string, options: { status?: number; size?: string } = {}) {
    const cancel = vi.fn()
    const stream = new ReadableStream<Uint8Array>({
        pull(controller) { controller.enqueue(new Uint8Array([0, 1, 2, 3])) },
        cancel,
    })
    const response = new Response(stream, {
        status: options.status ?? 200,
        headers: { 'Content-Type': type, ...(options.size !== undefined ? { 'Content-Length': options.size } : {}) },
    })
    return { response, cancel }
}

afterEach(() => vi.unstubAllGlobals())

describe('public direct file metadata and relay', () => {
    it.each([
        ['video/mp4', 'video', 'mp4'],
        ['video/webm; charset=binary', 'video', 'webm'],
        ['audio/mpeg', 'audio', 'mp3'],
        ['audio/wav', 'audio', 'wav'],
        ['audio/ogg', 'audio', 'ogg'],
    ] as const)('recognizes an explicit %s on an extensionless public URL without reading the file', async (type, kind, extension) => {
        const { response, cancel } = trackedResponse(type, { size: '1234' })
        const origin = vi.fn<typeof fetch>().mockResolvedValue(response)
        vi.stubGlobal('fetch', origin)
        const request = parseRequest()
        const res = await parse(request)
        const payload = await res.json() as UnifiedParseResult
        expect(res.status).toBe(200)
        expect(cancel).toHaveBeenCalledTimes(1)
        expect(origin.mock.calls[0][1]?.signal).toBe(request.signal)
        expect(origin.mock.calls[0][1]?.redirect).toBe('manual')
        expect(payload.data?.kind).toBe(kind)
        expect(payload.data?.platform).toBe('generic')
        expect(payload.data?.directFile).toEqual({ contentType: type.split(';')[0], extension, sizeBytes: 1234 })
        expect(payload.data?.qualityOptions).toBeUndefined()
        expect(payload.data?.duration).toBeUndefined()
        const video = payload.data?.downloadVideoUrl
        const audio = payload.data?.downloadAudioUrl
        const direct = kind === 'video' ? video : audio
        expect(kind === 'video' ? audio : video).toBeNull()
        expect(direct).toMatch(/^\/api\/proxy-media\?/)
        expect(new URL(direct!, site).searchParams.get('url')).toBe(publicFile)
        const preview = buildPrimaryResultPreview(payload.data!)
        expect(preview?.mediaType).toBe(kind)
        expect(buildMediaPreviewUrl(preview!)).toBe(direct)
    })

    it('uses the same unified parser path and never asks the shared backend to resolve an ordinary file', async () => {
        resetUnifiedParseAttemptCountForTests()
        const source = 'https://cdn.example.org/voice.mp3'
        const origin = vi.fn<typeof fetch>(async input => {
            const url = String(input)
            if (url.startsWith('/api/web-document?')) return parse(new NextRequest(new URL(url, site)))
            if (url === source) return new Response('fixture', { headers: { 'Content-Type': 'audio/mpeg' } })
            if (url.startsWith('/api/site-stats')) return new Response('{}')
            throw new Error(`Unexpected fallback fetch: ${url}`)
        })
        vi.stubGlobal('fetch', origin)
        const result = await requestUnifiedParse(source)
        expect(result.data.directFile?.contentType).toBe('audio/mpeg')
        expect(result.data.kind).toBe('audio')
        expect(result.data.downloadAudioUrl).toMatch(/^\/api\/proxy-media\?/)
        expect(origin.mock.calls.map(([input]) => String(input)).filter(url => !url.startsWith('/api/site-stats'))).toEqual([
            '/api/web-document?' + new URLSearchParams({ url: source }),
            source,
        ])
        resetUnifiedParseAttemptCountForTests()
    })

    it.each(['text/html', 'application/json', 'application/ogg', 'audio/x-mpegurl', 'video/vnd.mpegurl', 'application/dash+xml'])(
        'does not classify %s as a direct media file from a filename', async type => {
            const response = new Response('<html>not a declared media file</html>', { headers: { 'Content-Type': type } })
            vi.stubGlobal('fetch', vi.fn<typeof fetch>().mockResolvedValue(response))
            const res = await parse(parseRequest('https://cdn.example.org/phony.mp4'))
            expect((await res.json() as UnifiedParseResult).data?.directFile).toBeUndefined()
        },
    )

    it.each(['text/html', 'application/json', 'audio/x-mpegurl', 'video/vnd.mpegurl'])(
        'refuses explicit unsupported %s in the byte relay despite a media suffix', async type => {
            const { response, cancel } = trackedResponse(type)
            vi.stubGlobal('fetch', vi.fn<typeof fetch>().mockResolvedValue(response))
            const res = await relay(relayRequest('https://cdn.example.org/not-media.ogv'))
            expect(res.status).toBe(415)
            expect(res.headers.has('content-disposition')).toBe(false)
            expect(cancel).toHaveBeenCalledTimes(1)
        },
    )

    it.each([
        [200, String(MAX_MEDIA_BYTES + 1)],
        [200, '0'],
        [206, '10'],
    ])('rejects unusable direct-file response status %s and length %s', async (status, length) => {
        const { response, cancel } = trackedResponse('audio/mpeg', { status, size: length })
        vi.stubGlobal('fetch', vi.fn<typeof fetch>().mockResolvedValue(response))
        const res = await parse(parseRequest())
        expect(res.status).not.toBe(200)
        expect((await res.json() as UnifiedParseResult).success).toBe(false)
        expect(cancel).toHaveBeenCalledTimes(1)
    })

    it.each(['http://127.0.0.1/audio.mp3', 'http://server.local/audio.mp3', 'https://username:secret@cdn.example.org/clip.mp4'])(
        'does not fetch non-public URL %s', async source => {
            const origin = vi.fn<typeof fetch>()
            vi.stubGlobal('fetch', origin)
            expect((await parse(parseRequest(source))).status).toBe(400)
            expect(origin).not.toHaveBeenCalled()
        },
    )

    it('rejects a private redirect without reading its response body', async () => {
        const cancel = vi.fn()
        const body = new ReadableStream({ cancel })
        const origin = vi.fn<typeof fetch>().mockResolvedValue(new Response(body, {
            status: 302, headers: { Location: 'http://169.254.169.254/audio.mp3' },
        }))
        vi.stubGlobal('fetch', origin)
        const res = await parse(parseRequest())
        expect(res.status).not.toBe(200)
        expect(origin).toHaveBeenCalledTimes(1)
        expect(cancel).toHaveBeenCalledTimes(1)
    })

    it('follows a public redirect and uses the actual container MIME rather than the misleading suffix', async () => {
        const origin = vi.fn<typeof fetch>()
            .mockResolvedValueOnce(new Response(null, { status: 302, headers: { Location: 'https://files.example.net/speech.mp4' } }))
            .mockResolvedValueOnce(new Response('fixture', { headers: { 'Content-Type': 'audio/mpeg' } }))
        vi.stubGlobal('fetch', origin)
        const res = await parse(parseRequest())
        const payload = await res.json() as UnifiedParseResult
        expect(res.status).toBe(200)
        expect(payload.data?.kind).toBe('audio')
        expect(payload.data?.directFile?.extension).toBe('mp3')
        expect(origin.mock.calls[1][0].toString()).toBe('https://files.example.net/speech.mp4')
        expect(new URL(payload.data!.downloadAudioUrl!, site).searchParams.get('url')).toBe(publicFile)
    })

    it('supports native direct paths on video-first hosts without interpreting a platform HTML page as a direct file', async () => {
        const origin = vi.fn<typeof fetch>()
            .mockResolvedValueOnce(new Response('fixture', { headers: { 'Content-Type': 'video/mp4' } }))
            .mockResolvedValueOnce(new Response('<html>page</html>', { headers: { 'Content-Type': 'text/html' } }))
        vi.stubGlobal('fetch', origin)
        expect((await parse(parseRequest('https://vimeo.com/assets/video.mp4'))).status).toBe(200)
        expect((await parse(parseRequest('https://vimeo.com/assets/false.mp4'))).status).toBe(422)
        expect((await parse(parseRequest('https://vimeo.com/123456789'))).status).toBe(422)
        expect(origin).toHaveBeenCalledTimes(2)
    })

    it('preserves audio bytes, MIME, range headers and filename extension through the proxy', async () => {
        const origin = vi.fn<typeof fetch>().mockResolvedValue(new Response('bcd', { status: 206, headers: {
            'Content-Type': 'audio/mpeg', 'Content-Range': 'bytes 1-3/5', 'Content-Length': '3',
        } }))
        vi.stubGlobal('fetch', origin)
        const res = await relay(relayRequest('https://cdn.example.org/speech', 'speech.mp3', 'bytes=1-3'))
        expect(res.status).toBe(206)
        expect(res.headers.get('content-type')).toBe('audio/mpeg')
        expect(res.headers.get('content-range')).toBe('bytes 1-3/5')
        expect(res.headers.get('content-disposition')).toBe("attachment; filename*=UTF-8''speech.mp3")
        expect(await res.text()).toBe('bcd')
    })

    it('caps chunked document bytes while reading rather than buffering an unbounded body', async () => {
        const cancel = vi.fn()
        const body = new ReadableStream<Uint8Array>({
            pull(controller) { controller.enqueue(new Uint8Array(5 * 1024 * 1024)) },
            cancel,
        })
        vi.stubGlobal('fetch', vi.fn<typeof fetch>().mockResolvedValue(new Response(body, {
            headers: { 'Content-Type': 'text/html' },
        })))
        expect((await parse(parseRequest())).status).toBe(502)
        expect(cancel).toHaveBeenCalledTimes(1)
    })
})

// Optional offline integration of public-domain/nonmusic files from the
// independently captured publisher bytes. The default test suite requires no
// external media or network, and no external bytes are checked into Git.
const fixtureDirectory = process.env.GALAXY_DIRECT_FIXTURES_DIR
describe.runIf(Boolean(fixtureDirectory))('publisher-authorized fixture byte-for-byte integration', () => {
    const fixtures = [
        { file: 'mdn-source.mp4', mime: 'video/mp4', kind: 'video', source: 'https://interactive-examples.mdn.mozilla.net/media/cc0-videos/flower.mp4', sha: '0cd83d944a6ca7822b4a8306cecc60a36e859b041f6702c6a1ad9ead78924451' },
        { file: 'nasa-source.mp3', mime: 'audio/mpeg', kind: 'audio', source: 'https://www.nasa.gov/wp-content/uploads/2015/01/569462main_eagle_has_landed.mp3', sha: 'c2cf9c2754ec3c2f7315acd4fcdd7d892fb2027919c1a80adf90a49f63c0316c' },
    ] as const
    it.each(fixtures)('probes, transfers and reconstructs exactly $file', async fixture => {
        const bytes = new Uint8Array(readFileSync(join(fixtureDirectory!, fixture.file)))
        const digest = createHash('sha256').update(bytes).digest('hex')
        if (fixture.sha) expect(digest).toBe(fixture.sha)
        const origin = vi.fn<typeof fetch>(async (input, init) => {
            expect(String(input)).toBe(fixture.source)
            const range = new Headers(init?.headers).get('Range')
            const indices = range && /^bytes=(\d+)-(\d+)$/.exec(range)
            if (indices) {
                const start = Number(indices[1]), end = Number(indices[2])
                const data = bytes.slice(start, end + 1)
                return new Response(data, { status: 206, headers: {
                    'Content-Type': fixture.mime, 'Content-Range': `bytes ${start}-${end}/${bytes.length}`,
                    'Content-Length': String(data.length),
                } })
            }
            return new Response(bytes.slice(), { headers: {
                'Content-Type': fixture.mime, 'Content-Length': String(bytes.length),
            } })
        })
        vi.stubGlobal('fetch', origin)
        const metadata = await parse(parseRequest(fixture.source))
        expect(metadata.status).toBe(200)
        const payload = (await metadata.json() as UnifiedParseResult).data!
        expect(payload.kind).toBe(fixture.kind)
        expect(payload.directFile?.sizeBytes).toBe(bytes.length)
        const url = (fixture.kind === 'video' ? payload.downloadVideoUrl : payload.downloadAudioUrl)!
        const full = await relay(new NextRequest(new URL(url, site)))
        expect(full.status).toBe(200)
        expect(createHash('sha256').update(new Uint8Array(await full.arrayBuffer())).digest('hex')).toBe(digest)
        const split = Math.floor(bytes.length / 2)
        const first = await relay(new NextRequest(new URL(url, site), { headers: { Range: `bytes=0-${split - 1}` } }))
        const second = await relay(new NextRequest(new URL(url, site), { headers: { Range: `bytes=${split}-${bytes.length - 1}` } }))
        expect([first.status, second.status]).toEqual([206, 206])
        expect(createHash('sha256').update(new Uint8Array(await first.arrayBuffer())).update(new Uint8Array(await second.arrayBuffer())).digest('hex')).toBe(digest)
    })
})
