import { NextRequest } from 'next/server'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { GET } from '@/app/api/web-document/route'
import { extractWebDocumentFromHtml } from '@/lib/web-document'
import { requestUnifiedParse } from '@/lib/unified-parse'
import { API_ENDPOINTS } from '@/lib/config'
import { isKuaishouMarketingShell } from '@/lib/document-media-priority'
const KS='https://www.kuaishou.com/short-video/fixture'
const OD='https://odysee.com/@fixture:0/claim:1'
const IMAGE='https://fixture.invalid/image.png'
const CLIP='https://fixture.invalid/sample.mp4'
const BOILERPLATE='快手是一款国民级短视频App。在快手，了解真实的世界，认识有趣的人，也可以记录真实而有趣的自己。快手，拥抱每一种生活。'
const KS_SHELL={title:'短视频-快手',desc:BOILERPLATE,textContent:BOILERPLATE,images:[],videos:[{
    originDownloadVideoUrl:'https://www.kuaishou.com/short-video/e',
    downloadVideoUrl:'https://fixture.invalid/api/proxy-media?url=placeholder',
}]}
const shell='<title>短视频-快手</title><meta property="og:description" content="'+BOILERPLATE+'"><script type="application/json">{"video":"e"}</script>'
const poster='<meta name="description" content="This claim contains a genuine public image or document."><meta property="og:image" content="'+IMAGE+'">'
const request=(url:string)=>new NextRequest('https://fixture.invalid/api/web-document?url='+encodeURIComponent(url))
const json=(body:unknown)=>new Response(JSON.stringify(body),{headers:{'Content-Type':'application/json'}})
afterEach(()=>vi.unstubAllGlobals())
describe('Kuaishou application-shell precedence',()=>{
    it('rejects a generic App shell containing another short-video HTML link instead of a media source',async()=>{
        expect(isKuaishouMarketingShell(KS,KS_SHELL)).toBe(true)
        expect(extractWebDocumentFromHtml(KS,shell)).toBeNull()
        vi.stubGlobal('fetch',vi.fn(async()=>new Response(shell,{headers:{'Content-Type':'text/html'}})))
        const response=await GET(request(KS))
        expect(response.status).toBe(422)
        expect((await response.json()).success).toBe(false)
    })
    it('ignores the shell signature on unrelated hosts and keeps real post text, images and genuine media',()=>{
        expect(isKuaishouMarketingShell('https://fixture.invalid/short-video/example',KS_SHELL)).toBe(false)
        expect(isKuaishouMarketingShell(KS,{...KS_SHELL,desc:'好',textContent:'好'})).toBe(false)
        expect(isKuaishouMarketingShell(KS,{...KS_SHELL,images:[{url:IMAGE}]})).toBe(false)
        expect(isKuaishouMarketingShell(KS,{...KS_SHELL,videos:[{originDownloadVideoUrl:CLIP}]})).toBe(false)
        expect(isKuaishouMarketingShell(KS,{...KS_SHELL,downloadVideoUrl:CLIP})).toBe(false)
        expect(extractWebDocumentFromHtml(KS,'<title>Real post</title>'+poster)?.images[0]?.url).toBe(IMAGE)
    })
    it('falls back from an older recorded-shaped shell payload to the correct dedicated media result',async()=>{
        const wrong={success:true,data:{...KS_SHELL,url:KS,kind:'image',noteType:'image',platform:'generic'}}
        const right={success:true,data:{title:'A genuine video',url:KS,kind:'video',platform:'kuaishou',downloadVideoUrl:CLIP}}
        const calls:string[]=[]
        vi.stubGlobal('fetch',vi.fn(async (input:RequestInfo|URL)=>{
            const url=String(input)
            if(url.includes('/api/site-stats'))return json({})
            calls.push(url)
            return json(url.startsWith(API_ENDPOINTS.unified.documentParse+'?')?wrong:right)
        }))
        expect((await requestUnifiedParse(KS)).data.downloadVideoUrl).toBe(CLIP)
        expect(calls).toHaveLength(2)
    })
})
describe('Odysee playable claims versus image or document claims',()=>{
    it.each([
        '<meta property="og:type" content="music.song">',
        '<meta property="og:type" content="video.other">',
        '<meta property="og:audio:type" content="audio/mpeg">',
        '<meta property="og:video:type" content="video/mp4">',
        '<meta property="og:audio" content="https://fixture.invalid/synthetic.mp3">',
        '<meta name="twitter:player:stream:content_type" content="video/mp4">',
        '<meta name="twitter:card" content="player"><meta property="og:video:duration" content="13"><meta property="og:video" content="https://odysee.com/%24/embed/fixture">',
    ])('defers an explicitly playable claim instead of returning its poster: %s',async declaration=>{
        const html='<title>Playable claim</title>'+poster+declaration
        expect(extractWebDocumentFromHtml(OD,html)).toBeNull()
        vi.stubGlobal('fetch',vi.fn(async()=>new Response(html,{headers:{'Content-Type':'text/html'}})))
        expect((await GET(request(OD))).status).toBe(422)
    })
    it('keeps real image/document-only claims and does not globally block Odysee or generic websites',async()=>{
        const image='<title>Image claim</title>'+poster+'<meta property="og:type" content="image"><meta name="twitter:card" content="player"><meta property="og:video:duration" content="0">'
        expect(extractWebDocumentFromHtml(OD,image)?.images[0]?.url).toBe(IMAGE)
        const article='<title>Text claim</title><article><p>A real document, with no playable audio or video.</p></article><meta name="description" content="A real text claim with no playback media.">'
        expect(extractWebDocumentFromHtml(OD,article)?.documentType).toBe('article')
        // A generic image claim and an actual embedded video must remain
        // available. A generic *video* poster without a stream now correctly
        // defers to the media parser, just like an Odysee playback claim.
        expect(extractWebDocumentFromHtml('https://fixture.invalid/claim',poster+'<meta property="og:type" content="image">')?.images).toHaveLength(1)
        expect(extractWebDocumentFromHtml('https://fixture.invalid/claim',poster+'<meta property="og:type" content="video.other">')).toBeNull()
        expect(extractWebDocumentFromHtml('https://fixture.invalid/claim',poster+'<meta property="og:type" content="video.other"><meta property="og:video" content="https://fixture.invalid/sample.mp4">')?.videos).toHaveLength(1)
        vi.stubGlobal('fetch',vi.fn(async()=>new Response(image,{headers:{'Content-Type':'text/html'}})))
        expect((await GET(request(OD))).status).toBe(200)
    })
})
