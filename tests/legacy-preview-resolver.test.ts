import { afterEach, describe, expect, it, vi } from 'vitest'
import { API_ENDPOINTS } from '../src/lib/config'
import { resolveLegacyPlaybackJob } from '../src/lib/legacy-preview-resolver'

const base = 'https://galaxy.example.org'
const source = 'https://www.douyin.com/video/synthetic'
const job = new URL(API_ENDPOINTS.unified.play, base)
job.searchParams.set('url', source)
job.searchParams.set('type', 'video')
const media = 'https://fixture.example.org/asset?synthetic=1'
const run = (input = job.href, signal = new AbortController().signal) => resolveLegacyPlaybackJob(input, source, 'video', signal, base)
const mock = (response: Response) => {
    const fetcher = vi.fn().mockResolvedValue(response)
    vi.stubGlobal('fetch', fetcher)
    return fetcher
}
afterEach(() => {
    vi.unstubAllGlobals()
    vi.useRealTimers()
})
describe('strict legacy playback JSON', () => {
    it.each([{url: media}, {downloadUrl: media}, {data: media}, {data:{download_url: media}},
        {success: true, data:{downloadUrl: media}}])('resolves known contract, never fetches another backend: %j', async payload => {
        const fetcher = mock(Response.json(payload))
        expect(await run()).toEqual({url:media, hls:false})
        expect(fetcher).toHaveBeenCalledTimes(1)
        expect(fetcher).toHaveBeenCalledWith(job.href, expect.objectContaining({
            method:'GET', credentials:'omit', redirect:'error', headers:{Range:'bytes=0-0'},
        }))
    })
    it('accepts relative media path only on the resolver origin', async () => {
        mock(Response.json({url:'/streams/clip.mp4'}))
        expect(await run()).toEqual({url:job.origin+'/streams/clip.mp4', hls:false})
    })
    it('recognizes a declared HLS result instead of decoding its JSON wrapper', async () => {
        mock(Response.json({url:'https://fixture.example.org/master.m3u8'}))
        expect(await run()).toEqual({url:'https://fixture.example.org/master.m3u8', hls:true})
    })
    it.each([401,403,429,410,500])('stops after HTTP %s even with a URL in the response', async status => {
        const fetcher = mock(Response.json({url:media}, {status}))
        await expect(run()).rejects.toThrow()
        expect(fetcher).toHaveBeenCalledTimes(1)
    })
    it.each([{url:media,success:false},{data:{url:media, status:403}},{url:media,code:'AUTH_REQUIRED'},
        {url:media,error:'denied'},{ready:true},{url:source+'?different=1'},{url:job.href},
        {url:'//foreign.example.org/a.mp4'},{url:'../private.mp4'},{url:'http://127.0.0.1/a.mp4'},
        {url:'https://user:pass@fixture.example.org/a.mp4'},{url:'https://fixture.example.org/a.m4s'},
        {url:'https://fixture.example.org/a.html'},{url:'https://fixture.example.org/a.mp4#fragment'},
        {url:'javascript:alert(1)'},{url:'https://fixture.example.org/a.mpd'}])(
        'rejects access denials, empty and invalid/unsafe media URLs: %j', async payload => {
            const fetcher = mock(Response.json(payload))
            await expect(run()).rejects.toThrow()
            expect(fetcher).toHaveBeenCalledTimes(1)
        })
    it.each([
        [{success:true, url:media, status:200, details:{upstreamStatus:403}}, 'ACCESS_DENIED'],
        [{success:true, data:{url:media, status:200, details:{upstreamStatus:'403'}}}, 'ACCESS_DENIED'],
        [{success:true, url:media, details:{upstreamStatus:401}}, 'AUTH_REQUIRED'],
        [{success:true, data:{url:media, details:{upstreamStatus:429}}}, 'RATE_LIMITED'],
        [{success:false, url:media, data:{details:{upstreamStatus:403}}}, 'ACCESS_DENIED'],
        [{success:true, url:media, code:'CAPTCHA_REQUIRED'}, 'ACCESS_DENIED'],
        [{success:true, data:{url:media, code:' CAPTCHA_REQUIRED '}}, 'ACCESS_DENIED'],
        [{success:true, url:media, code:'TOO_MANY_REQUESTS'}, 'RATE_LIMITED'],
        [{success:false, url:media, data:{code:'TOO_MANY_REQUESTS'}}, 'RATE_LIMITED'],
    ])('stops on structured denial even in successful HTTP JSON: %j', async (payload, code) => {
        const fetcher = mock(Response.json(payload))
        await expect(run()).rejects.toMatchObject({ name: expect.any(String), code })
        expect(fetcher).toHaveBeenCalledTimes(1)
    })
    it('does not accept an upstream failure status even if a media URL is present', async () => {
        const fetcher = mock(Response.json({success:true, url:media, details:{upstreamStatus:502}}))
        await expect(run()).rejects.toThrow()
        expect(fetcher).toHaveBeenCalledTimes(1)
    })
    it('rejects unconfigured endpoints or a different source without a request', async () => {
        const fetcher = mock(Response.json({url:media}))
        await expect(run(job.href.replace(job.origin,'https://unconfigured.example.org'))).rejects.toThrow()
        await expect(run(job.href.replace(encodeURIComponent(source),encodeURIComponent('https://different.example.org/')))).rejects.toThrow()
        expect(fetcher).not.toHaveBeenCalled()
    })
    it.each(['text/html','text/plain','application/json'])('rejects unsupported/malformed content: %s', async type => {
        mock(new Response('not media', {headers:{'Content-Type':type}}))
        await expect(run()).rejects.toThrow()
    })
    it.each([[403,'application/json','json'],[200,'text/html','html']] as const)('reports observed resolver response %s %s only once', async (status, type, mime) => {
        const fetcher = mock(new Response('not playable', {status, headers:{'Content-Type':type}}))
        const evidence = vi.fn()
        await expect(resolveLegacyPlaybackJob(job.href, source, 'video', new AbortController().signal, base, evidence)).rejects.toThrow()
        expect(evidence).toHaveBeenCalledExactlyOnceWith({httpStatus:status,mime})
        expect(fetcher).toHaveBeenCalledTimes(1)
    })
    it('rejects oversized JSON and truncated JSON', async () => {
        mock(Response.json({url:media, filler:'x'.repeat(65536)}))
        await expect(run()).rejects.toThrow()
        mock(new Response('{"u', {status:206,headers:{'Content-Type':'application/json'}}))
        await expect(run()).rejects.toThrow()
    })
    it('streaming endpoint cancels its probe body and continues only same URL', async () => {
        const cancel = vi.fn()
        mock(new Response(new ReadableStream({cancel}), {status:206,headers:{'content-type':'video/mp4'}}))
        expect(await run()).toEqual({url:job.href,hls:false})
        expect(cancel).toHaveBeenCalledTimes(1)
    })
    it('aborts a nonsettling fetch on timeout and a separate request on cancellation', async () => {
        vi.useFakeTimers()
        const fetcher = vi.fn().mockImplementation(() => new Promise(() => {}))
        vi.stubGlobal('fetch',fetcher)
        const timed = expect(run()).rejects.toThrow()
        await vi.advanceTimersByTimeAsync(30_001)
        await timed
        expect(fetcher.mock.calls[0][1].signal.aborted).toBe(true)
        const cancel = new AbortController()
        const cancelled = expect(run(job.href,cancel.signal)).rejects.toThrow()
        cancel.abort()
        await cancelled
        expect(fetcher.mock.calls[1][1].signal.aborted).toBe(true)
    })
})
