import { NextRequest } from 'next/server'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { GET } from '@/app/api/proxy-media/route'

function request(path = 'asset', name = 'demo', range?: string) {
    const url = new URL('https://galaxy.example/api/proxy-media')
    url.searchParams.set('url', 'https://cdn.example.com/' + path)
    url.searchParams.set('name', name)
    return new NextRequest(url, range ? { headers: { Range: range } } : {})
}

afterEach(() => vi.unstubAllGlobals())

describe('media relay transfer contract', () => {
    it.each([
        ['asset', 'video/webm', 'webm', 'video/webm'],
        ['wrong.mp4', 'video/quicktime', 'mov', 'video/quicktime'],
        ['clip.webm', 'application/octet-stream', 'webm', 'video/webm'],
        ['no_suffix', 'application/octet-stream', 'bin', 'application/octet-stream'],
    ])('uses the actual format for %s, %s', async (path, mime, ext, type) => {
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('fixture', { headers: { 'Content-Type': mime } })))
        const res = await GET(request(path, 'demo.mp4'))
        expect([res.status, res.headers.get('content-type'), await res.text()]).toEqual([200, type, 'fixture'])
        expect(res.headers.get('content-disposition')).toBe("attachment; filename*=UTF-8''demo." + ext)
    })
    it.each(['text/html', 'application/json', 'application/xml'])('rejects explicit %s at a .mp4 path', async type => {
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('not a video', { headers: { 'Content-Type': type } })))
        const res = await GET(request('missing.mp4'))
        expect(res.status).toBe(415)
        expect(res.headers.has('content-disposition')).toBe(false)
    })
    it('keeps a 120th astral character intact in the downloaded name', async () => {
        const name = 'a'.repeat(119) + '🌙more'
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('fixture', { headers: { 'Content-Type': 'video/mp4' } })))
        const res = await GET(request('clip.mp4', name))
        expect(res.status).toBe(200)
        expect(decodeURIComponent(res.headers.get('content-disposition') || '')).toContain('a🌙.mp4')
    })
    it('returns 416 and the resource length without relaying an upstream error body', async () => {
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('provider error body', { status: 416, headers: { 'Content-Range': 'bytes */10' } })))
        const res = await GET(request('clip.mp4', 'demo', 'bytes=10-'))
        expect(res.status).toBe(416)
        expect(res.headers.get('content-range')).toBe('bytes */10')
        expect(await res.text()).not.toContain('provider error body')
    })
    it('forwards a valid range and client cancellation signal without rewriting partial bytes', async () => {
        const req = request('clip.webm', 'demo', 'bytes=2-4')
        const fetchMock = vi.fn().mockResolvedValue(new Response('cde', { status: 206, headers: {
            'Content-Range': 'bytes 2-4/6', 'Content-Length': '3', 'Content-Type': 'video/webm',
        } }))
        vi.stubGlobal('fetch', fetchMock)
        const res = await GET(req)
        expect(fetchMock.mock.calls[0][1].headers.get('Range')).toBe('bytes=2-4')
        expect(fetchMock.mock.calls[0][1].signal).toBe(req.signal)
        expect(res.status).toBe(206)
        expect(res.headers.get('content-range')).toBe('bytes 2-4/6')
        expect(await res.text()).toBe('cde')
    })
})

describe('validated resume response', () => {
    it.each([
        ['bytes=2-10', 'bytes 2-4/6', '3', 206],
        ['bytes=2-', 'bytes 2-4/*', '3', 206],
        ['bytes=-6', 'bytes 0-2/6', '3', 206],
        ['bytes=-4', 'bytes 2-4/6', '3', 206],
        ['bytes=5-', 'bytes 2-4/6', '3', 502],
        ['bytes=0-1', 'bytes 0-2/6', '3', 502],
        ['bytes=0-', 'bytes 0-2/6', '4', 502],
        ['bytes=-4', 'bytes 2-4/*', '3', 502],
        ['bytes=3-', 'bytes 3-5/5', '3', 502],
    ])('checks %s / %s', async (reqRange, responseRange, length, status) => {
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('abc', { status: 206, headers: {
            'Content-Type': 'video/mp4', 'Content-Range': String(responseRange), 'Content-Length': String(length),
        } })))
        expect((await GET(request('test.mp4', 'x', String(reqRange)))).status).toBe(status)
    })
    it('preserves If-Range and falls back to a full unlabelled range when the tag changes', async () => {
        const req = request('test.mp4', 'demo', 'bytes=2-')
        req.headers.set('If-Range', '"old-tag"')
        const origin = vi.fn().mockResolvedValue(new Response('fresh!', { status: 200, headers: {
            'Content-Type': 'video/mp4', 'ETag': '"new-tag"', 'Content-Range': 'bytes 0-5/6',
        } }))
        vi.stubGlobal('fetch', origin)
        const res = await GET(req)
        expect(origin.mock.calls[0][1].headers.get('If-Range')).toBe('"old-tag"')
        expect([res.status, res.headers.get('content-range'), res.headers.get('etag'), await res.text()])
            .toEqual([200, null, '"new-tag"', 'fresh!'])
    })
    it('rejects an oversized validator before fetching an unconditional range', async () => {
        const req = request('test.mp4', 'demo', 'bytes=2-')
        req.headers.set('If-Range', 'x'.repeat(257))
        const origin = vi.fn()
        vi.stubGlobal('fetch', origin)
        expect((await GET(req)).status).toBe(400)
        expect(origin).not.toHaveBeenCalled()
    })
})
