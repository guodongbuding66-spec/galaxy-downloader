import { NextRequest } from 'next/server'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { GET as parse } from '@/app/api/local-parse/route'
import { GET as relay } from '@/app/api/local-media/route'
import {
  DAILYMOTION_HLS_ATTEMPTS,
  DAILYMOTION_HLS_USER_AGENT,
  dailymotionHlsHeaders,
  fetchDailymotionHlsResource,
  readDailymotionHlsPlaylist,
  retryableDailymotionStatus,
  safeDailymotionTarget,
} from '@/lib/dailymotion-hls'

const target = new URL('https://proxy.dmcdn.net/master.m3u8')
const options = { id: 'x123', target, userAgent: DAILYMOTION_HLS_USER_AGENT }
const master = '#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=100000\nchild.m3u8\n'
const playlist = (body = master) => new Response(body, { headers: { 'Content-Type': 'application/vnd.apple.mpegurl' } })
const metadata = () => Response.json({ title: 'synthetic', duration: 1, qualities: { auto: [{ type: 'application/x-mpegURL', url: target.toString() }] } })
const parseRequest = () => new NextRequest('https://galaxy.example/api/local-parse?url=https%3A%2F%2Fwww.dailymotion.com%2Fvideo%2Fx123')
const relayRequest = (url: string, headers?: HeadersInit) => new NextRequest(
  'https://galaxy.example/api/local-media?' + new URLSearchParams({ platform: 'dailymotion', id: 'x123', mode: 'hls', target: url }),
  { headers },
)

afterEach(() => vi.unstubAllGlobals())

describe('Dailymotion HLS relay', () => {
  it('only retries transport/service failures within the bounded budget', () => {
    expect(DAILYMOTION_HLS_ATTEMPTS).toBe(3)
    for (const status of [408, 500, 503]) expect(retryableDailymotionStatus(status), String(status)).toBe(true)
    for (const status of [401, 403, 404, 429]) expect(retryableDailymotionStatus(status), String(status)).toBe(false)
  })

  it('does not invent access headers or send range to a playlist', () => {
    const h = dailymotionHlsHeaders({ ...options, range: 'bytes=0-99' })
    expect(h.get('Range')).toBeNull()
    expect(h.get('Referer')).toBeNull()
    expect(h.get('Origin')).toBeNull()
    expect(h.get('Authorization')).toBeNull()
    expect(h.get('Cookie')).toBeNull()
    expect(h.get('User-Agent')).toBe(DAILYMOTION_HLS_USER_AGENT)
    expect(dailymotionHlsHeaders({ ...options, target: new URL('https://proxy.dmcdn.net/segment.ts'), range: 'bytes=0-99' }).get('Range')).toBe('bytes=0-99')
  })

  it.each([401, 403, 404, 429])('does not retry HTTP %s', async status => {
    const mock = vi.fn(async () => new Response('denied', { status }))
    vi.stubGlobal('fetch', mock)
    expect((await fetchDailymotionHlsResource(options)).status).toBe(status)
    expect(mock).toHaveBeenCalledTimes(1)
  })

  it('retries ordinary 503 with identical URL and headers', async () => {
    const mock = vi.fn().mockResolvedValueOnce(new Response('busy', { status: 503 })).mockResolvedValueOnce(playlist())
    vi.stubGlobal('fetch', mock)
    expect((await fetchDailymotionHlsResource(options)).status).toBe(200)
    expect(mock).toHaveBeenCalledTimes(2)
    expect(mock.mock.calls[0][0]).toBe(mock.mock.calls[1][0])
    expect([...mock.mock.calls[0][1].headers]).toEqual([...mock.mock.calls[1][1].headers])
  })

  it('validates every redirect and refuses unapproved targets before requesting them', async () => {
    for (const value of ['http://proxy.dmcdn.net/a', 'https://evil-dmcdn.net/a', 'https://dmcdn.net.evil.example/a',
      'https://user:password@dmcdn.net/a', 'https://proxy.dmcdn.net:444/a', 'https://127.0.0.1/a']) {
      expect(safeDailymotionTarget(value), value).toBeNull()
    }
    const mock = vi.fn(async () => new Response(null, { status: 302, headers: { Location: 'https://127.0.0.1/file' } }))
    vi.stubGlobal('fetch', mock)
    await expect(fetchDailymotionHlsResource(options)).rejects.toThrow('redirect target is not allowed')
    expect(mock).toHaveBeenCalledTimes(1)
  })

  it('rejects oversized, fake, empty and protected manifest responses without following any URI', async () => {
    await expect(readDailymotionHlsPlaylist(new Response('<html>login</html>', { headers: { 'Content-Type': 'text/html' } }), target)).rejects.toThrow()
    await expect(readDailymotionHlsPlaylist(playlist('#EXTM3U\n'), target)).rejects.toThrow()
    await expect(readDailymotionHlsPlaylist(playlist('#EXTM3U\n#EXT-X-KEY:METHOD=SAMPLE-AES,URI="key"\n#EXTINF:1.0,\nsegment.ts'), target)).rejects.toMatchObject({ code: 'DRM_PROTECTED' })
    await expect(readDailymotionHlsPlaylist(playlist('#EXTM3U\n#EXT-X-KEY:METHOD=AES-128,KEYFORMAT="com.apple.streamingkeydelivery",URI="key"\n#EXTINF:1.0,\nsegment.ts'), target)).rejects.toMatchObject({ code: 'DRM_PROTECTED' })
    await expect(readDailymotionHlsPlaylist(playlist('#EXTM3U\n' + 'a'.repeat(2*1024*1024)), target)).rejects.toThrow('byte limit')
    expect(await readDailymotionHlsPlaylist(playlist(master), target)).toBe(master)
  })

  it.each([
    '#EXTM3U\n<html>login denied</html>',
    '#EXTM3U\nNot a playlist',
    '#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1000\n<html>login</html>',
    '#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1000\nhttps://external.invalid/child.m3u8',
    '#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1000\nhttps://user:pass@proxy.dmcdn.net/child.m3u8',
    '#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1000\n',
    '#EXTM3U\n#EXT-X-MAP:URI="https://external.invalid/file"\n#EXTINF:1,\nsegment.ts',
    '#EXTM3U\n#EXT-X-KEY:URI="key"\n#EXTINF:1,\nsegment.ts',
    '#EXTM3U\n#EXT-X-KEY:METHOD=AES-128,METHOD=NONE,URI="key"\n#EXTINF:1,\nsegment.ts',
  ])('rejects malformed or out-of-bound manifest %s', async body => {
    await expect(readDailymotionHlsPlaylist(playlist(body), target)).rejects.toThrow()
  })

  it('does not relabel a partial manifest as a successful full download', async () => {
    const mock = vi.fn(async () => new Response(master, { status: 206,
      headers: { 'Content-Type': 'application/vnd.apple.mpegurl', 'Content-Range': 'bytes 0-20/100' } }))
    vi.stubGlobal('fetch', mock)
    const result = await relay(relayRequest(target.toString()))
    expect(result.status).toBe(502)
    expect((await result.json()).success).toBe(false)
    expect(mock).toHaveBeenCalledTimes(1)
  })

  it('reports manifest access denial instead of advertising a download from metadata alone', async () => {
    const mock = vi.fn().mockResolvedValueOnce(metadata()).mockResolvedValueOnce(new Response('denied', { status: 403 }))
    vi.stubGlobal('fetch', mock)
    const response = await parse(parseRequest())
    expect(response.status).toBe(403)
    expect(await response.json()).toMatchObject({ success: false, code: 'ACCESS_DENIED' })
    expect(mock).toHaveBeenCalledTimes(2)
    expect(mock.mock.calls[1][0]).toBe(target.toString())
  })

  it('offers an ordinary HLS action only after manifest validation, without segment requests', async () => {
    const mock = vi.fn().mockResolvedValueOnce(metadata()).mockResolvedValueOnce(playlist())
    vi.stubGlobal('fetch', mock)
    const response = await parse(parseRequest())
    expect(response.status).toBe(200)
    const payload = await response.json()
    expect(payload.success).toBe(true)
    expect(payload.data.downloadVideoUrl).toContain('mode=hls')
    expect(mock).toHaveBeenCalledTimes(2)
  })

  it('returns structured access denial from the actual relay with no retries', async () => {
    const mock = vi.fn(async () => new Response('denied', { status: 403 }))
    vi.stubGlobal('fetch', mock)
    const response = await relay(relayRequest(target.toString()))
    expect(response.status).toBe(403)
    expect(await response.json()).toMatchObject({ success: false, code: 'ACCESS_DENIED' })
    expect(mock).toHaveBeenCalledTimes(1)
  })

  it('rewrites a valid synthetic manifest relative to the validated redirect destination', async () => {
    const final = 'https://proxy.dmcdn.net/new/path/master.m3u8'
    const response = playlist()
    Object.defineProperty(response, 'url', { value: final })
    const mock = vi.fn().mockResolvedValueOnce(new Response(null, { status: 302, headers: { Location: final } })).mockResolvedValueOnce(response)
    vi.stubGlobal('fetch', mock)
    const result = await relay(relayRequest(target.toString()))
    expect(result.status).toBe(200)
    const child = (await result.text()).split('\n').find(line => line.startsWith('/api/local-media?'))!
    expect(new URL(child, 'https://galaxy.example').searchParams.get('target')).toBe('https://proxy.dmcdn.net/new/path/child.m3u8')
    expect(mock).toHaveBeenCalledTimes(2)
  })

  it('returns synthetic segment bytes including range and rejects malformed range without requesting it', async () => {
    const mock = vi.fn(async () => new Response(Uint8Array.from([1,2,3,4]), { status: 206,
      headers: { 'Content-Type': 'video/mp2t', 'Content-Range': 'bytes 0-3/8', 'Content-Length': '4' } }))
    vi.stubGlobal('fetch', mock)
    const result = await relay(relayRequest('https://proxy.dmcdn.net/segment.ts', { Range: 'bytes=0-3' }))
    expect(result.status).toBe(206)
    expect(result.headers.get('Content-Range')).toBe('bytes 0-3/8')
    expect([...new Uint8Array(await result.arrayBuffer())]).toEqual([1,2,3,4])
    const bad = await relay(relayRequest('https://proxy.dmcdn.net/segment.ts', { Range: 'bytes=0-1,3-4' }))
    expect(bad.status).toBe(416)
    expect(mock).toHaveBeenCalledTimes(1)
  })
})
