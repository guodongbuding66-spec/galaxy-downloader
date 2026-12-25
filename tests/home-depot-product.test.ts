import { NextRequest } from 'next/server'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { extractWebDocumentFromHtml } from '@/lib/web-document'
import { GET } from '@/app/api/web-document/route'
import { productAccessState } from '@/lib/document-public-body'

const ID = '700000100'
const WRONG = '700000200'
const SOURCE = 'https://www.homedepot.com/p/old-name/' + ID + '#overlay'
const CANONICAL = 'https://www.homedepot.com/p/new-name/' + ID
const ROOT = 'https://images.thdstatic.com/productImages/'
const url = (n: number, size: string|number) => ROOT + 'test-' + n + '/svn/model-' + n + '_' + size + '.jpg'
const fixture = (id=ID) => ({
    itemId:id, identifiers:{itemId:id,productLabel:'Fixture shed'}, media:{images:Array.from({length:10},(_,i)=>({url:url(i,'<SIZE>'),sizes:['65','100','600','1000']}))},
})
const state = (p=fixture()) => '<script>window.__APOLLO_STATE__='+JSON.stringify({['base-catalog-'+ID]:p,['base-catalog-'+WRONG]:fixture(WRONG)})+';window.unrelated={};</script>'
const ld = (record:Record<string,unknown>={})=>'<script type="application/ld+json">'+JSON.stringify({'@type':'Product',productID:ID,name:'Fixture shed',description:'Product directions.',image:[url(0,100),url(1,100)],offers:{url:CANONICAL},...record})+'</script>'
const page = (payload:string)=>'<html><head>'+payload+'</head><body><img src="https://assets.thdstatic.com/images/payment.png"><img src="'+url(999,1000)+'"></body></html>'
const request = (url: string) => new NextRequest('https://galaxy.invalid/api/web-document?' + new URLSearchParams({url}))
afterEach(()=>vi.unstubAllGlobals())

describe('Home Depot exact product gallery',()=>{
    it('selects ten images from the matching structured product, not page-wide chrome or thumbnails',()=>{
        const result=extractWebDocumentFromHtml(SOURCE,page(ld()+state()))
        expect(result).toMatchObject({platform:'homedepot',documentType:'product',title:'Fixture shed',description:'Product directions.',videos:[]})
        expect(result?.images.map(i=>i.downloadUrl)).toEqual(Array.from({length:10},(_,i)=>url(i,1000)))
    })
    it('on JSON-LD-only pages upgrades only the exact same image family actually present',()=>{
        const result=extractWebDocumentFromHtml(SOURCE,page(ld()+'<img src="'+url(0,600)+'"><img src="'+url(100,1000)+'">'))
        expect(result?.images.map(i=>i.url)).toEqual([url(0,600),url(1,100)])
    })
    it('does not create a guessed larger rendition or invalid template size',()=>{
        const p=fixture(); p.media.images=[{url:url(1,'<SIZE>'),sizes:['bad','0','1000000','300']}]
        expect(extractWebDocumentFromHtml(SOURCE,page(state(p)))?.images.map(i=>i.url)).toEqual([url(1,300)])
    })
    it.each([
        state(fixture(WRONG)),ld({productID:WRONG}),ld({offers:{url:CANONICAL.replace(ID,WRONG)}}),
        ld({image:['https://images.thdstatic.com.evil.invalid/productImages/a/svn/a_600.jpg','https://assets.thdstatic.com/payment.png','https://evil@images.thdstatic.com/productImages/a/svn/a_600.jpg','http://images.thdstatic.com/productImages/a/svn/a_600.jpg']}),
        '<title>Access Denied</title><img src="'+url(0,1000)+'">',
        '<script>window.__APOLLO_STATE__=getState()</script>',
    ])('rejects unmatched, denied, malformed or unrelated assets',payload=>{
        expect(extractWebDocumentFromHtml(SOURCE,page(payload))).toBeNull()
    })
    it.each([
        '<title>Access Denied</title>',
        '<dialog open>Access <b>Denied</b></dialog>',
        '<h1>Verify that you are human</h1>',
        '<h1>Verify&#32;you are human</h1>',
        '<p>Request was <span>blocked</span></p>',
        '<p>Press and hold to verify</p>',
        '<iframe src="https://example.invalid/captcha"></iframe>',
    ])('rejects stale matching data on late challenge page',async challenge=>{
        const html=page(state()+ld()+'<!--'+'x'.repeat(1_800_000)+'-->'+challenge)
        expect(extractWebDocumentFromHtml(SOURCE,html)).toBeNull()
        const fetchMock=vi.fn(async()=>new Response(html,{headers:{'Content-Type':'text/html'}}))
        vi.stubGlobal('fetch',fetchMock)
        const res=await GET(request(SOURCE))
        expect(res.status).toBe(401)
        expect((await res.json()).details).toMatchObject({noFallback:true,documentChallenge:true})
        expect(fetchMock).toHaveBeenCalledTimes(1)
    })
    it('does not treat a dormant challenge configuration as a visible denial',async()=>{
        const html=page(state()+ld()+'<script>window.config={copy:"security check",enabled:false}</script>')
        expect(extractWebDocumentFromHtml(SOURCE,html)?.images).toHaveLength(10)
        vi.stubGlobal('fetch',vi.fn(async()=>new Response(html,{headers:{'Content-Type':'text/html'}})))
        expect((await GET(request(SOURCE))).status).toBe(200)
    })
    it.each([
        '<template><dialog open>Access Denied</dialog><iframe src="https://example.invalid/captcha"></iframe></template>',
        '<div hidden>Please complete the security check to continue</div>',
        '<iframe hidden src="https://example.invalid/captcha"></iframe>',
        '<div style="display:none"><dialog>Access Denied</dialog></div>',
        '<p>Check the lock during your routine security check.</p>',
        '<div data-note="a>b">Public product details</div>',
    ])('allows dormant inert examples and ordinary product prose',async suffix=>{
        const html=page(state()+ld()+suffix)
        expect(productAccessState(html)).toBe('clear')
        expect(extractWebDocumentFromHtml(SOURCE,html)?.images).toHaveLength(10)
        vi.stubGlobal('fetch',vi.fn(async()=>new Response(html,{headers:{'Content-Type':'text/html'}})))
        expect((await GET(request(SOURCE))).status).toBe(200)
    })
    it.each([
        '<dialog open>Access De<span>nied</span></dialog>',
        '<dialog>You must sign in to continue</dialog>',
        '<h1>Security Check</h1>',
        '<title>Security Check</title>',
        '<div aria-hidden="true">Access Denied</div>',
        '<div hidden style="display:block">Access Denied</div>',
        '<div style="display:none;display:block">Access Denied</div>',
        '<div>Access De<div hidden>unused</div>nied</div>',
    ])('detects explicit access prompts even across inline text',async suffix=>{
        const html=page(state()+ld()+suffix)
        expect(productAccessState(html)).toBe('challenge')
        expect(extractWebDocumentFromHtml(SOURCE,html)).toBeNull()
        vi.stubGlobal('fetch',vi.fn(async()=>new Response(html,{headers:{'Content-Type':'text/html'}})))
        expect((await GET(request(SOURCE))).status).toBe(401)
    })
    it.each([
        '<div class="dangling"',
        '<div hidden>unclosed container',
        '<p hidden><div>Access Denied</div>',
        '<p hidden><span><div>Access Denied</div></span>',
    ])('fails closed but does not claim captcha or login on malformed markup',async suffix=>{
        const html=page(state()+ld())+suffix
        expect(productAccessState(html)).toBe('unverified')
        expect(extractWebDocumentFromHtml(SOURCE,html)).toBeNull()
        vi.stubGlobal('fetch',vi.fn(async()=>new Response(html,{headers:{'Content-Type':'text/html'}})))
        const response=await GET(request(SOURCE));expect(response.status).toBe(404)
        expect((await response.json()).details).toMatchObject({noFallback:true,productIdentityUnverified:true})
    })
    it.each([
        '<!--'+state()+ld()+'-->',
        '<template>'+state()+ld()+'</template>',
        '<div hidden>'+state()+ld()+'</div>',
        '<textarea>'+state()+ld()+'</textarea>',
        '<noscript>'+state()+ld()+'</noscript>',
        '<object>'+state()+ld()+'</object>',
        '<svg>'+state()+ld()+'</svg>',
        '<iframe>'+state()+ld()+'</iframe>',
        '<script>const sample='+JSON.stringify(state()+ld())+'</script>',
        state().replace('<script>','<script src="https://example.invalid/unrelated.js">'),
        state().replace('<script>','<script type="text/plain">'),
        state().replace('<script>','<script type="application/ld+json">'),
    ])('does not treat inactive or nested script-looking records as current product data',async payload=>{
        const html=page(payload)
        expect(extractWebDocumentFromHtml(SOURCE,html)).toBeNull()
        vi.stubGlobal('fetch',vi.fn(async()=>new Response(html,{headers:{'Content-Type':'text/html'}})))
        const response=await GET(request(SOURCE));expect(response.status).toBe(404)
        expect((await response.json()).details.noFallback).toBe(true)
    })
    it('does not use inert larger URL literals to promote a real image family',()=>{
        const real=ld()
        const html=page(real+'<!-- <img src="'+url(0,1000)+'"> --> <template><img src="'+url(0,1000)+'"></template><script>const sample="'+url(0,1000)+'";</script><img hidden src="'+url(0,1000)+'">')
        expect(extractWebDocumentFromHtml(SOURCE,html)?.images.map(i=>i.url)).toEqual([url(0,100),url(1,100)])
        const wrapped=page(real+'<img src="https://unrelated.invalid/?url='+url(0,1000)+'">')
        expect(extractWebDocumentFromHtml(SOURCE,wrapped)?.images.map(i=>i.url)).toEqual([url(0,100),url(1,100)])
    })
    it('accepts the same-item canonical redirect',async()=>{
        const fetchMock=vi.fn(async (target:URL)=>target.href===SOURCE
            ? new Response(null,{status:301,headers:{Location:CANONICAL}})
            : new Response(page(state()+ld()),{headers:{'Content-Type':'text/html'}}))
        vi.stubGlobal('fetch',fetchMock)
        const res=await GET(request(SOURCE))
        expect(res.status).toBe(200)
        const payload=await res.json()
        expect(payload.data.images).toHaveLength(10)
        expect(fetchMock).toHaveBeenCalledTimes(2)
    })
    it.each([CANONICAL.replace(ID,WRONG),CANONICAL.replace('https:','http:'),'https://unrelated.invalid/item','https://images.thdstatic.com/productImages/a/svn/a_1000.jpg'])('rejects an unrelated redirect before issuing a second request (%s)',async target=>{
        const fetchMock=vi.fn(async()=>new Response(null,{status:301,headers:{Location:target}}))
        vi.stubGlobal('fetch',fetchMock)
        const res=await GET(request(SOURCE))
        expect(res.status).toBe(404)
        expect((await res.json()).details.noFallback).toBe(true)
        expect(fetchMock).toHaveBeenCalledTimes(1)
    })
    it('returns a terminal failure when the matching public product is absent',async()=>{
        vi.stubGlobal('fetch',vi.fn(async()=>new Response(page(ld({productID:WRONG})),{headers:{'Content-Type':'text/html'}})))
        const res=await GET(request(SOURCE))
        expect(res.status).toBe(404)
        expect((await res.json()).details.noFallback).toBe(true)
    })
    it('does not interpret an unrelated image returned directly at a product URL as a gallery',async()=>{
        const fetchMock=vi.fn(async()=>new Response(new Uint8Array([137,80,78,71,13,10,26,10]),{headers:{'Content-Type':'image/png'}}))
        vi.stubGlobal('fetch',fetchMock)
        const res=await GET(request(SOURCE))
        expect(res.status).toBe(404)
        expect((await res.json()).details.noFallback).toBe(true)
    })
})
