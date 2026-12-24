import { NextRequest } from 'next/server'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { GET as parse } from '@/app/api/web-document/route'
import { GET as relay } from '@/app/api/proxy-image/route'
import { MAX_RASTER_BYTES } from '@/lib/raster-image-file'
import { resolveImageDownloadSrc } from '@/components/downloader/result-card-utils'
const URL_SOURCE='https://long-tail.fixture.invalid/raw.png?sig=one%2Btwo'
const PNG=Uint8Array.from(Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/X1sAAAAASUVORK5CYII=','base64'))
const request=(route:string,source:string=URL_SOURCE)=>new NextRequest('https://galaxy.fixture.invalid/api/'+route+'?'+new URLSearchParams({url:source,mode:'download',exact:'1'}))
afterEach(()=>vi.unstubAllGlobals())
describe('direct raster source from any public host, not a platform allowlist',()=>{
    it('returns a real raster result after bounded prefix, cancels instead of reading remaining file',async()=>{
        let canceled=false
        let read=0
        const stream=new ReadableStream<Uint8Array>({
            pull(c){read++; c.enqueue(PNG);},
            cancel(){canceled=true}
        })
        const mock=vi.fn(async()=>new Response(stream,{headers:{'Content-Type':'image/png','Content-Length':'9000'}}))
        vi.stubGlobal('fetch',mock)
        const response=await parse(request('web-document'))
        expect(response.status).toBe(200)
        const body=await response.json()
        expect(body.data).toMatchObject({platform:'generic',kind:'image',noteType:'image',
            url:URL_SOURCE,images:[{index:1,url:URL_SOURCE,downloadUrl:URL_SOURCE}],
            mediaActions:{video:'hide',audio:'hide'},downloadVideoUrl:null,downloadAudioUrl:null})
        expect(canceled).toBe(true)
        expect(read).toBeLessThanOrEqual(2)
        expect(mock).toHaveBeenCalledTimes(1)
    })
    it('direct original uses ordinary exact image relay and saves byte-identical content',async()=>{
        const proxy=resolveImageDownloadSrc(URL_SOURCE,URL_SOURCE)
        expect(new URL(proxy,'https://galaxy.fixture.invalid').searchParams.get('exact')).toBe('1')
        const calls:string[]=[]
        vi.stubGlobal('fetch',vi.fn(async input=>{
            calls.push(String(input))
            return new Response(PNG,{headers:{'Content-Type':'image/png','Content-Length':String(PNG.length)}})
        }))
        const parsed=await parse(request('web-document'))
        expect(parsed.status).toBe(200)
        const downloaded=await relay(new NextRequest(new URL(proxy,'https://galaxy.fixture.invalid')))
        expect(downloaded.status).toBe(200)
        expect(downloaded.headers.get('Content-Type')).toBe('image/png')
        expect(downloaded.headers.get('Content-Disposition')).toContain('attachment')
        expect(new Uint8Array(await downloaded.arrayBuffer())).toEqual(PNG)
        expect(calls).toEqual([URL_SOURCE,URL_SOURCE])
    })
    it.each([
        ['image/png',new TextEncoder().encode('<html>not an image</html>')],
        ['image/jpeg',PNG],
        ['image/svg+xml',new TextEncoder().encode('<svg xmlns="http://www.w3.org/2000/svg"/>')],
        ['application/octet-stream',new TextEncoder().encode('fake')],
        ['image/png',new Uint8Array()],
    ])('declines fake, active, mismatched, unknown or empty image MIME %s',async(type,bytes)=>{
        vi.stubGlobal('fetch',vi.fn(async()=>new Response(bytes,{headers:{'Content-Type':type}})))
        expect((await parse(request('web-document'))).status).not.toBe(200)
        expect((await relay(request('proxy-image'))).status).not.toBe(200)
    })
    it('accepts a generic binary declared raster path only when its magic agrees',async()=>{
        vi.stubGlobal('fetch',vi.fn(async()=>new Response(PNG,{headers:{'Content-Type':'application/octet-stream'}})))
        expect((await parse(request('web-document'))).status).toBe(200)
        expect((await parse(request('web-document','https://fixture.invalid/raw.jpg'))).status).not.toBe(200)
        expect((await parse(request('web-document','https://fixture.invalid/unknown'))).status).not.toBe(200)
    })
    it('recognizes the compatible AVIF brand within the bounded ftyp header',async()=>{
        const avif=Uint8Array.from([0,0,0,24,102,116,121,112,109,105,102,49,0,0,0,0,97,118,105,102,109,105,97,102])
        vi.stubGlobal('fetch',vi.fn(async()=>new Response(avif,{headers:{'Content-Type':'image/avif'}})))
        expect((await parse(request('web-document','https://fixture.invalid/raw.avif'))).status).toBe(200)
        expect((await relay(request('proxy-image','https://fixture.invalid/raw.avif'))).status).toBe(200)
    })
    it('rejects declared over-limit and unsolicited partial raster before streaming',async()=>{
        vi.stubGlobal('fetch',vi.fn(async()=>new Response(PNG,{headers:{'Content-Type':'image/png','Content-Length':String(MAX_RASTER_BYTES+1)}})))
        expect((await parse(request('web-document'))).status).not.toBe(200)
        expect((await relay(request('proxy-image'))).status).toBe(413)
        vi.stubGlobal('fetch',vi.fn(async()=>new Response(PNG,{status:206,headers:{'Content-Type':'image/png','Content-Range':'bytes 0-15/100'}})))
        expect((await parse(request('web-document'))).status).not.toBe(200)
        expect((await relay(request('proxy-image'))).status).not.toBe(200)
    })
    it('does not widen private or redirected target access, or Pin identity',async()=>{
        const mock=vi.fn(async()=>new Response(null,{status:302,headers:{Location:'http://127.0.0.1/image.png'}}))
        vi.stubGlobal('fetch',mock)
        expect((await parse(request('web-document'))).status).toBe(400)
        expect(mock).toHaveBeenCalledTimes(1)
        expect((await relay(request('proxy-image'))).status).not.toBe(200)
        expect(mock).toHaveBeenCalledTimes(2)
        vi.stubGlobal('fetch',vi.fn(async()=>new Response(PNG,{headers:{'Content-Type':'image/png'}})))
        expect((await parse(request('web-document','https://www.pinterest.com/pin/123456789/'))).status).toBe(422)
    })
    it('explicit direct raster on a video-first hostname may be probed; arbitrary page still defers media platform',async()=>{
        const mock=vi.fn(async()=>new Response(PNG,{headers:{'Content-Type':'image/png'}}))
        vi.stubGlobal('fetch',mock)
        expect((await parse(request('web-document','https://www.youtube.com/fixture.png'))).status).toBe(200)
        expect((await parse(request('web-document','https://www.youtube.com/watch?v=fixture'))).status).toBe(422)
        expect(mock).toHaveBeenCalledTimes(1)
    })
    it('exact mode skips historical WeChat gallery rewrite and preserves valid HTTP direct link',async()=>{
        const source='http://mmbiz.qpic.cn/photo/640?tp=webp&sig=fixture'
        const requested:string[]=[]
        vi.stubGlobal('fetch',vi.fn(async input=>{
            requested.push(String(input))
            return new Response(PNG,{headers:{'Content-Type':'image/png'}})
        }))
        const response=await relay(request('proxy-image',source))
        expect(response.status).toBe(200)
        expect(requested).toEqual([source])
        expect(new Uint8Array(await response.arrayBuffer())).toEqual(PNG)
    })
})
