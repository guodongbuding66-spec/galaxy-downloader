import { NextRequest } from 'next/server'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { GET } from '@/app/api/web-document/route'
import { extractWebDocumentFromHtml } from '@/lib/web-document'
import { requestUnifiedParse } from '@/lib/unified-parse'
import { API_ENDPOINTS } from '@/lib/config'
const source='https://unlisted-example.invalid/watch/fixture'
const poster='https://unlisted-example.invalid/poster.png'
const caption='A genuine media title and description, not a static image gallery.'
const base='<title>Unlisted fixture</title><meta property="og:description" content="'+caption+'"><meta property="og:image" content="'+poster+'">'
const query=new URLSearchParams({url:source})
const request=new NextRequest('https://fixture.invalid/api/web-document?'+query)
const json=(data:unknown,status=200)=>new Response(JSON.stringify(data),{status,headers:{'Content-Type':'application/json'}})
afterEach(()=>vi.unstubAllGlobals())
describe('host-independent media-first fallback on strongly declared playback pages',()=>{
    it.each([
        '<meta property="og:type" content="video.other">',
        '<meta property="og:type" content="music.song">',
        '<meta property="og:audio:type" content="audio/mpeg">',
        '<meta property="og:audio" content="https://unlisted-example.invalid/synthetic.mp3">',
        '<meta property="og:type" content="video.other"><meta property="og:video" content="https://unlisted-example.invalid/player/fixture"><meta property="og:video:type" content="text/html">',
    ])('does not convert a media poster into a successful image parse: %s',async meta=>{
        const html=base+meta
        expect(extractWebDocumentFromHtml(source,html)).toBeNull()
        vi.stubGlobal('fetch',vi.fn(async()=>new Response(html,{headers:{'Content-Type':'text/html'}})))
        const response=await GET(request)
        expect(response.status).toBe(422)
        expect((await response.json()).code).toBe('UNSUPPORTED_PLATFORM')
    })
    it('runs the real long-tail generic fallback chain instead of returning a poster',async()=>{
        const html=base+'<meta property="og:type" content="video.other">'
        vi.stubGlobal('fetch',vi.fn(async()=>new Response(html,{headers:{'Content-Type':'text/html'}})))
        const document=await GET(request)
        const refused=await document.json()
        const calls:string[]=[]
        vi.stubGlobal('fetch',vi.fn(async(input:RequestInfo|URL)=>{
            const url=String(input)
            if(url.includes('/api/site-stats'))return json({})
            calls.push(url)
            if(url.startsWith(API_ENDPOINTS.unified.documentParse+'?'))return json(refused,422)
            if(url.startsWith('/api/local-parse?'))return json({success:false,code:'UNSUPPORTED_PLATFORM'},422)
            return json({success:true,data:{title:'Synthetic real clip',platform:'generic',url:source,kind:'video',
                downloadVideoUrl:'https://unlisted-example.invalid/sample.mp4',downloadAudioUrl:null}})
        }))
        expect((await requestUnifiedParse(source)).data.title).toBe('Synthetic real clip')
        expect(calls).toHaveLength(3)
    })
    it('preserves image-only, real articles, actual galleries and product pages with embedded video',()=>{
        const playback='<meta property="og:type" content="video.other">'
        expect(extractWebDocumentFromHtml(source,base+'<meta property="og:type" content="image">')?.images[0]?.url).toBe(poster)
        expect(extractWebDocumentFromHtml(source,base+playback+'<article><p>'+caption+'</p></article>')?.documentType).toBe('article')
        expect(extractWebDocumentFromHtml(source,base+playback+'<img src="https://fixture.invalid/another.png">')?.images).toHaveLength(2)
        expect(extractWebDocumentFromHtml('https://www.amazon.com/dp/fixture',base+playback)?.documentType).toBe('product')
    })
    it('preserves explicit direct video in the webpage result, not HTML player links',()=>{
        const html=base+'<meta property="og:type" content="video.other"><meta property="og:video" content="https://fixture.invalid/primary.mp4">'
        expect(extractWebDocumentFromHtml(source,html)?.videos[0]?.downloadVideoUrl).toBe('https://fixture.invalid/primary.mp4')
        const player=base+'<meta property="og:type" content="video.other"><meta property="og:video:type" content="video/mp4"><script type="application/json">{"video":"https://fixture.invalid/player/123"}</script>'
        expect(extractWebDocumentFromHtml(source,player)).toBeNull()
    })
})
