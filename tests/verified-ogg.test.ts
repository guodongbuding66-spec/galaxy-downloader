import { createHash } from 'node:crypto'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { NextRequest } from 'next/server'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { identifyOggMedia, OGG_PREFIX_BYTES } from '@/lib/ogg-container'
import { GET as parse } from '@/app/api/web-document/route'
import { GET as relay } from '@/app/api/proxy-media/route'
import { buildPrimaryResultPreview, canSharePlayResult } from '@/components/downloader/media-preview'
import { sniffPrefixAndLimitStream } from '@/lib/stream-byte-limit'
import type { UnifiedParseResult } from '@/lib/types'

const site = 'https://galaxy.example'
const source = 'https://media.example.org/asset'
const encode = (text: string) => Uint8Array.from([...text].map(char => char.charCodeAt(0)))

function concat(...parts: Uint8Array[]): Uint8Array<ArrayBuffer> {
    const out = new Uint8Array(parts.reduce((total, part) => total + part.length, 0))
    let offset = 0
    for (const part of parts) { out.set(part, offset); offset += part.length }
    return out
}

// Independently generate test pages with a slow bitwise Ogg CRC rather than
// importing the production implementation or relying on downloaded codecs.
function makePage(serial: number, seq: number, flags: number, lacing: number[], payload: Uint8Array): Uint8Array<ArrayBuffer> {
    if (lacing.reduce((total, value) => total + value, 0) !== payload.length) throw new Error('bad fixture lacing')
    const page = new Uint8Array(27 + lacing.length + payload.length)
    page.set(encode('OggS'), 0)
    page[5] = flags
    const view = new DataView(page.buffer)
    view.setUint32(14, serial, true)
    view.setUint32(18, seq, true)
    page[26] = lacing.length
    page.set(lacing, 27)
    page.set(payload, 27 + lacing.length)
    let crc = 0
    for (const byte of page) {
        crc ^= byte << 24
        for (let bit = 0; bit < 8; bit += 1) crc = (crc & 0x80000000) ? (crc << 1) ^ 0x04c11db7 : crc << 1
    }
    view.setUint32(22, crc >>> 0, true)
    return page
}

function packets(serial: number, seq: number, flags: number, ...packets: Uint8Array[]): Uint8Array<ArrayBuffer> {
    const lacing = packets.flatMap(packet => {
        const parts = Array(Math.floor(packet.length / 255)).fill(255) as number[]
        return [...parts, packet.length % 255]
    })
    return makePage(serial, seq, flags, lacing, concat(...packets))
}

function theoraHead() {
    const head = new Uint8Array(42)
    head.set(encode('\x80theora'), 0)
    head.set([3, 2, 1], 7)
    const view = new DataView(head.buffer)
    view.setUint16(10, 2)
    view.setUint16(12, 2)
    head[16] = 32
    head[19] = 32
    view.setUint32(22, 30)
    view.setUint32(26, 1)
    return head
}

function vorbisHead() {
    const head = new Uint8Array(30)
    head.set(encode('\x01vorbis'), 0)
    head[11] = 2
    new DataView(head.buffer).setUint32(12, 48000, true)
    head[28] = 0xb8
    head[29] = 1
    return head
}

function opusHead() {
    const head = new Uint8Array(19)
    head.set(encode('OpusHead'), 0)
    head[8] = 1
    head[9] = 1
    new DataView(head.buffer).setUint32(12, 48000, true)
    return head
}

function skeletonHead() {
    const head = new Uint8Array(64)
    head.set(encode('fishead\0'), 0)
    head[8] = 3
    head[20] = 1
    head[36] = 1
    return head
}

const theoraBos = packets(1, 0, 2, theoraHead())
const theoraData = packets(1, 1, 4, encode('\x81theora\0'), encode('\x82theora\0'), new Uint8Array([0, 2]))
const vorbisBos = packets(2, 0, 2, vorbisHead())
const vorbisData = packets(2, 1, 4, encode('\x03vorbis\0'), encode('\x05vorbis\0'), new Uint8Array([0, 4]))
const opusBos = packets(3, 0, 2, opusHead())
const opusData = packets(3, 1, 4, concat(encode('OpusTags'), new Uint8Array(8)), new Uint8Array([0xf8, 0xff]))
const skeletonBos = packets(4, 0, 2, skeletonHead())
const skeletonEnd = packets(4, 1, 4)
const theoraFile = concat(theoraBos, theoraData)

function request(path: string, range?: string) {
    return new NextRequest(`${site}${path}?${new URLSearchParams({ url: source, name: 'original.ogv' })}`, range ? {
        headers: { Range: range },
    } : undefined)
}
afterEach(() => vi.unstubAllGlobals())

describe('bounded Ogg media verification', () => {
    it.each([
        ['Theora', theoraFile, 'video/ogg', 'ogv'],
        ['Vorbis', concat(vorbisBos, vorbisData), 'audio/ogg', 'ogg'],
        ['Opus', concat(opusBos, opusData), 'audio/ogg', 'opus'],
        ['mixed Theora+Vorbis', concat(vorbisBos, theoraBos, vorbisData, theoraData), 'video/ogg', 'ogv'],
        ['Skeleton plus Theora', concat(skeletonBos, theoraBos, skeletonEnd, theoraData), 'video/ogg', 'ogv'],
    ] as const)('classifies %s by validated pages and packet structure', (_name, bytes, type, extension) => {
        expect(identifyOggMedia(bytes, true)).toMatchObject({ type, extension })
    })

    it('supports actual continuation lacing while bounding packet prefixes', () => {
        const first = makePage(1, 1, 0, [8, 8, 255], concat(encode('\x81theora\0'), encode('\x82theora\0'), new Uint8Array(255)))
        const second = makePage(1, 2, 5, [3], new Uint8Array([1, 2, 3]))
        expect(identifyOggMedia(concat(theoraBos, first, second), true)?.kind).toBe('video')
        const invalid = makePage(1, 2, 4, [3], new Uint8Array([1, 2, 3]))
        expect(identifyOggMedia(concat(theoraBos, first, invalid), true)).toBeNull()
    })

    it.each([
        ['actually HTML despite apparent suffix', encode('<html>OggS theora</html>')],
        ['truncated page header', theoraFile.slice(0, 26)],
        ['truncated packet body', theoraFile.slice(0, theoraFile.length - 1)],
        ['truncated after BOS', theoraBos],
        ['data-only Skeleton', concat(skeletonBos, skeletonEnd)],
        ['unknown registered BOS', concat(theoraBos, packets(10, 0, 2, encode('unknown')), theoraData)],
        ['duplicate BOS serial', concat(theoraBos, theoraBos, theoraData)],
        ['bad page sequence', concat(theoraBos, packets(1, 3, 4, encode('\x81theora\0'), encode('\x82theora\0'), new Uint8Array([0])))],
        ['bogus Theora identification', concat(packets(1, 0, 2, encode('\x80theora')), theoraData)],
        ['no media data packet', concat(theoraBos, packets(1, 1, 4, encode('\x81theora\0'), encode('\x82theora\0')))],
        ['missing EOS in a complete short file', concat(theoraBos, packets(1, 1, 0, encode('\x81theora\0'), encode('\x82theora\0'), new Uint8Array([0])))],
    ] as const)('rejects %s', (_name, bytes) => {
        expect(identifyOggMedia(bytes, true)).toBeNull()
    })

    it('rejects correctly checksummed identification packets with invalid codec fields', () => {
        const brokenTheora = theoraHead()
        brokenTheora[14] = brokenTheora[15] = brokenTheora[16] = 0
        const brokenVorbis = vorbisHead()
        brokenVorbis[11] = 0
        const brokenOpus = opusHead()
        brokenOpus[9] = 0
        for (const [head, serial, data] of [
            [brokenTheora, 1, theoraData],
            [brokenVorbis, 2, vorbisData],
            [brokenOpus, 3, opusData],
        ] as const) {
            expect(identifyOggMedia(concat(packets(serial, 0, 2, head), data), true)).toBeNull()
        }
    })

    it('rejects a page containing a tampered byte even when its codec signatures still match', () => {
        const bytes = theoraFile.slice()
        bytes[bytes.length - 1] ^= 1
        expect(identifyOggMedia(bytes, true)).toBeNull()
        expect(identifyOggMedia(bytes, false)).toBeNull()
    })

    it('keeps prefix allocation bounded and replays a larger initial chunk exactly once', async () => {
        const bytes = new Uint8Array(4 * OGG_PREFIX_BYTES)
        bytes.fill(0x6c)
        const { prefix, stream, complete } = await sniffPrefixAndLimitStream(new Response(bytes).body!, bytes.length, OGG_PREFIX_BYTES)
        expect(prefix.byteLength).toBe(OGG_PREFIX_BYTES)
        expect(complete).toBe(false)
        expect(createHash('sha256').update(new Uint8Array(await new Response(stream).arrayBuffer())).digest('hex'))
            .toBe(createHash('sha256').update(bytes).digest('hex'))
    })

    it('bounds streams that drip zero-byte or tiny chunks instead of supplying the prefix', async () => {
        const cancel = vi.fn()
        const body = new ReadableStream<Uint8Array>({
            pull(controller) { controller.enqueue(new Uint8Array(0)) },
            cancel,
        })
        await expect(sniffPrefixAndLimitStream(body, OGG_PREFIX_BYTES, OGG_PREFIX_BYTES, { maxReads: 8 }))
            .rejects.toThrow('read limit')
        expect(cancel).toHaveBeenCalledTimes(1)
    })

    it('times out a stalled prefix and initiates cancellation', async () => {
        const cancel = vi.fn()
        const body = new ReadableStream<Uint8Array>({ cancel })
        await expect(sniffPrefixAndLimitStream(body, OGG_PREFIX_BYTES, OGG_PREFIX_BYTES, { maxReadTimeMs: 20 }))
            .rejects.toThrow('timed out')
        expect(cancel).toHaveBeenCalledTimes(1)
    })
})

describe('generic application/ogg full-download contract', () => {
    it('returns a truthful byte-preserving direct video result without browser preview or resume', async () => {
        vi.stubGlobal('fetch', vi.fn<typeof fetch>().mockImplementation(async () => new Response(theoraFile, {
            headers: { 'Content-Type': 'application/ogg', 'Content-Length': String(theoraFile.length), 'Accept-Ranges': 'bytes' },
        })))
        const metadata = await parse(request('/api/web-document'))
        const result = (await metadata.json() as UnifiedParseResult).data!
        expect(metadata.status).toBe(200)
        expect(result.kind).toBe('video')
        expect(result.directFile).toEqual({
            contentType: 'video/ogg', extension: 'ogv', sizeBytes: theoraFile.length, rangeSupported: false,
        })
        expect(buildPrimaryResultPreview(result)).toBeNull()
        expect(canSharePlayResult(result)).toBe(false)
        const res = await relay(new NextRequest(new URL(result.downloadVideoUrl!, site)))
        expect(res.status).toBe(200)
        expect(res.headers.get('content-type')).toBe('video/ogg')
        expect(res.headers.has('accept-ranges')).toBe(false)
        expect(res.headers.has('content-range')).toBe(false)
        expect(new Uint8Array(await res.arrayBuffer())).toEqual(theoraFile)
    })

    it('returns an actual Opus audio result instead of assuming every Ogg is video', async () => {
        const bytes = concat(opusBos, opusData)
        vi.stubGlobal('fetch', vi.fn<typeof fetch>().mockImplementation(async () => new Response(bytes, {
            headers: { 'Content-Type': 'application/ogg', 'Content-Length': String(bytes.length) },
        })))
        const metadata = await parse(request('/api/web-document'))
        const result = (await metadata.json() as UnifiedParseResult).data!
        expect(result.kind).toBe('audio')
        expect(result.directFile).toEqual({ contentType: 'audio/ogg', extension: 'opus', sizeBytes: bytes.length, rangeSupported: false })
        expect(result.downloadVideoUrl).toBeNull()
        expect(buildPrimaryResultPreview(result)).toBeNull()
        const res = await relay(new NextRequest(new URL(result.downloadAudioUrl!, site)))
        expect(res.status).toBe(200)
        expect(res.headers.get('content-disposition')).toMatch(/\.opus$/)
        expect(new Uint8Array(await res.arrayBuffer())).toEqual(bytes)
    })

    it.each(['bytes=0-', 'bytes=0-9', 'bytes=1-9', 'bytes=-10'])('returns 416 without relabeling partial %s bytes', async range => {
        const end = range === 'bytes=0-' ? theoraFile.length - 1 : range === 'bytes=-10' ? theoraFile.length - 1 : 9
        const start = range === 'bytes=-10' ? theoraFile.length - 10 : range.startsWith('bytes=1') ? 1 : 0
        vi.stubGlobal('fetch', vi.fn<typeof fetch>().mockResolvedValue(new Response(theoraFile.slice(start, end + 1), {
            status: 206,
            headers: { 'Content-Type': 'application/ogg', 'Content-Range': `bytes ${start}-${end}/${theoraFile.length}`, 'Content-Length': String(end - start + 1), 'Accept-Ranges': 'bytes' },
        })))
        const res = await relay(request('/api/proxy-media', range))
        expect(res.status).toBe(416)
        expect(res.headers.get('content-range')).toBe(`bytes */${theoraFile.length}`)
        expect(res.headers.has('accept-ranges')).toBe(false)
        expect(res.headers.has('content-disposition')).toBe(false)
    })

    it.each(['video/ogg', 'audio/ogg'])('preserves existing explicit %s byte ranges', async type => {
        vi.stubGlobal('fetch', vi.fn<typeof fetch>().mockResolvedValue(new Response('slice', { status: 206, headers: {
            'Content-Type': type, 'Content-Range': 'bytes 10-14/20', 'Content-Length': '5', 'Accept-Ranges': 'bytes',
        } })))
        const res = await relay(request('/api/proxy-media', 'bytes=10-14'))
        expect(res.status).toBe(206)
        expect(res.headers.get('content-type')).toBe(type)
        expect(res.headers.get('accept-ranges')).toBe('bytes')
        expect(await res.text()).toBe('slice')
    })

    it('generic Ogg data-only/faked content is rejected by both parser and relay', async () => {
        const bytes = concat(skeletonBos, skeletonEnd)
        vi.stubGlobal('fetch', vi.fn<typeof fetch>().mockImplementation(async () => new Response(bytes, { headers: { 'Content-Type': 'application/ogg' } })))
        expect((await parse(request('/api/web-document'))).status).toBe(502)
        expect((await relay(request('/api/proxy-media'))).status).toBe(415)
    })

    it('does not identify encoded bytes as a verified original Ogg resource', async () => {
        vi.stubGlobal('fetch', vi.fn<typeof fetch>().mockImplementation(async () => new Response(theoraFile, {
            headers: { 'Content-Type': 'application/ogg', 'Content-Encoding': 'gzip' },
        })))
        expect((await parse(request('/api/web-document'))).status).toBe(502)
        expect((await relay(request('/api/proxy-media'))).status).toBe(415)
    })

    it('does not accept a truncated short Ogg when Content-Length disagrees with the available prefix', async () => {
        vi.stubGlobal('fetch', vi.fn<typeof fetch>().mockImplementation(async () => new Response(theoraFile, { headers: {
            'Content-Type': 'application/ogg', 'Content-Length': String(theoraFile.length + 100),
        } })))
        expect((await parse(request('/api/web-document'))).status).toBe(502)
        expect((await relay(request('/api/proxy-media'))).status).toBe(415)
    })
})

const fixtureDirectory = process.env.GALAXY_OGG_FIXTURES_DIR
describe.runIf(Boolean(fixtureDirectory))('public-domain NASA Commons OGV (no audio)', () => {
    it('verifies actual publisher Ogg pages and transfers all original 826860 bytes unchanged', async () => {
        const bytes = new Uint8Array(readFileSync(join(fixtureDirectory!, 'commons-original.ogv')))
        const expected = '6206bfd10ba22d64d4aba984fb402b7734523c3bb0ef7755fd1fe0e8c0ab749a'
        expect(bytes.length).toBe(826860)
        expect(createHash('sha256').update(bytes).digest('hex')).toBe(expected)
        expect(identifyOggMedia(bytes.slice(0, OGG_PREFIX_BYTES))).toEqual({ kind: 'video', type: 'video/ogg', extension: 'ogv' })
        vi.stubGlobal('fetch', vi.fn<typeof fetch>().mockImplementation(async () => new Response(bytes, {
            headers: { 'Content-Type': 'application/ogg', 'Content-Length': String(bytes.length), 'Accept-Ranges': 'bytes' },
        })))
        const metadata = await parse(request('/api/web-document'))
        expect(metadata.status).toBe(200)
        const payload = (await metadata.json() as UnifiedParseResult).data!
        expect(payload.kind).toBe('video')
        expect(payload.downloadAudioUrl).toBeNull()
        expect(payload.directFile?.rangeSupported).toBe(false)
        const download = await relay(new NextRequest(new URL(payload.downloadVideoUrl!, site)))
        expect(download.status).toBe(200)
        expect(download.headers.get('content-type')).toBe('video/ogg')
        expect(createHash('sha256').update(new Uint8Array(await download.arrayBuffer())).digest('hex')).toBe(expected)
    })
})
