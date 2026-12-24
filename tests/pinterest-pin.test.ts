import { NextRequest } from 'next/server'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { GET } from '@/app/api/web-document/route'
import { extractWebDocumentFromHtml } from '@/lib/web-document'

const ID='142567144449130105'
const WRONG_ID='142567144449130106'
const SOURCE='https://www.pinterest.com/pin/'+ID+'/'
const SHORT='https://pin.it/FakeFixture'
const IMAGE='https://i.pinimg.com/originals/aa/bb/cc/aabbcc01234567890123456789012345.png'
const WRONG='https://i.pinimg.com/originals/aa/bb/dd/aabbdd01234567890123456789012345.jpg'
const PREVIEW='https://i.pinimg.com/736x/aa/bb/cc/aabbcc01234567890123456789012345.jpg'

function pin(data: Record<string,unknown>={}) {
    return {entityId:ID,id:btoa('Pin:'+ID),isVideo:false,isEligibleForImageDownload:true,
        isViewerRestricted:false,isHidden:false,images_orig:{url:IMAGE,width:1000,height:1500},
        images_736x:{url:PREVIEW,width:736,height:1104},imageSignature:'aabbcc01234567890123456789012345',
        title:'Public pin fixture',description:'One explicitly downloadable static image.',pinner:{fullName:'Fixture maker'},
        videos:null,embed:null,carouselData:null,storyPinData:null,collectionPin:null,musicAttributions:[],
        ...data}
}
function relay(value=pin(),id=ID) {
    const req=encodeURIComponent(JSON.stringify({queryID:'fixture',variables:{pinId:id}}))
    return '<script data-relay-completed-request="true">window.__PWS_RELAY_REGISTER_COMPLETED_REQUEST__('
        +JSON.stringify(req)+','+JSON.stringify({data:{v3GetPinQueryv2:{data:value}}})+');</script>'
}
function page(...parts: string[]) {
    return '<!doctype html><html><head><meta property="og:image" content="'+PREVIEW+'"><meta property="og:title" content="Pin fallback">'
        +'<script type="application/ld+json">'+JSON.stringify({'@type':'SocialMediaPosting',image:PREVIEW,mainEntityOfPage:{'@id':SOURCE}})+'</script>'
        +'<link rel="stylesheet" href="https://s.pinimg.com/webapp/theme.css">'
        +parts.join('')+'</head><body><img src="'+WRONG+'"><script src="https://s.pinimg.com/webapp/app.mjs"></script></body></html>'
}
afterEach(()=>vi.unstubAllGlobals())
describe('Pinterest exact image-only pin original',()=>{
    it('ignores page-wide assets, recommendations, previews and unrelated Pin relay responses',()=>{
        const exact=extractWebDocumentFromHtml(SOURCE,page(relay(pin({entityId:WRONG_ID,id:btoa('Pin:'+WRONG_ID),images_orig:{url:WRONG}}),WRONG_ID),relay(),relay()))
        expect(exact).toMatchObject({title:'Public pin fixture',description:'One explicitly downloadable static image.',author:'Fixture maker',platform:'pinterest',documentType:'post',images:[{index:1,url:IMAGE,downloadUrl:IMAGE}],videos:[]})
        expect(exact?.images).toHaveLength(1)
    })
    it.each([
        {isEligibleForImageDownload:false}, {isEligibleForImageDownload:null}, {isVideo:true}, {isVideo:null},
        {isHidden:true}, {isViewerRestricted:true}, {hasHiddenInnerPin:true}, {videos:{format:'video'}},
        {storyPinData:{pages:[{}]}}, {carouselData:{slots:[{}]}}, {collectionPin:{children:[{}]}},
        {musicAttributions:[{title:'unrelated'}]}, {images_orig:null}, {images_orig:{url:PREVIEW}},
        {images_orig:{url:'https://s.pinimg.com/webapp/file.css'}}, {images_orig:{url:'https://i.pinimg.com.fixture.invalid/originals/aa/bb/cc/aabbcc01234567890123456789012345.png'}},
        {images_orig:{url:'https://evil@i.pinimg.com/originals/aa/bb/cc/aabbcc01234567890123456789012345.png'}},
        {images_orig:{url:'https://i.pinimg.com:444/originals/aa/bb/cc/aabbcc01234567890123456789012345.png'}},
        {images_orig:{url:'http://i.pinimg.com/originals/aa/bb/cc/aabbcc01234567890123456789012345.png'}},
        {images_orig:{url:'https://i.pinimg.com/originals/aa/bb/cc/aabbcc01234567890123456789012345.mp4'}},
        {imageSignature:'mismatch'}, {entityId:WRONG_ID}, {id:btoa('Pin:'+WRONG_ID)},
    ])('declines a denied, mixed, unverified or mismatched pin %j',partial=>{
        expect(extractWebDocumentFromHtml(SOURCE,page(relay(pin(partial))))).toBeNull()
    })
    it('does not guess using current-pin metadata, raw image tags or unverified scripts alone',()=>{
        expect(extractWebDocumentFromHtml(SOURCE,page())).toBeNull()
        expect(extractWebDocumentFromHtml(SOURCE,page(relay(pin(),WRONG_ID)))).toBeNull()
        expect(extractWebDocumentFromHtml(SOURCE,page(relay().replace(');</script>',');alert("fixture");</script>')))).toBeNull()
    })
    it('conflicting exact responses fail instead of silently choosing',()=>{
        expect(extractWebDocumentFromHtml(SOURCE,page(relay(),relay(pin({images_orig:{url:WRONG},imageSignature:'aabbdd01234567890123456789012345'}))))).toBeNull()
        expect(extractWebDocumentFromHtml(SOURCE,page(relay(),relay(pin({isVideo:true}))))).toBeNull()
        expect(extractWebDocumentFromHtml(SOURCE,page(relay(),relay(pin({isEligibleForImageDownload:false}))))).toBeNull()
    })
    it('known short link resolves exact public pin while mismatched numeric pin redirects decline',async()=>{
        const fetchMock=vi.fn((url:URL)=>Promise.resolve(url.href===SHORT
            ?new Response(null,{status:302,headers:{Location:SOURCE}})
            :url.href.includes(WRONG_ID)
                ?new Response(null,{status:302,headers:{Location:SOURCE}})
                :new Response(page(relay()),{headers:{'Content-Type':'text/html'}})))
        vi.stubGlobal('fetch',fetchMock)
        const request=(url:string)=>new NextRequest('https://fixture.invalid/api/web-document?url='+encodeURIComponent(url))
        const ok=await GET(request(SHORT))
        expect(ok.status).toBe(200)
        expect((await ok.json()).data.images).toEqual([{index:1,url:IMAGE,downloadUrl:IMAGE}])
        const rejected=await GET(request(SOURCE.replace(ID,WRONG_ID)))
        expect(rejected.status).toBe(422)
        expect((await rejected.json()).success).toBe(false)
    })
})

describe('Pinterest redirects cannot bypass exact post identification via direct media probing',()=>{
    const request=(url:string)=>new NextRequest('https://fixture.invalid/api/web-document?url='+encodeURIComponent(url))
    it.each([
        ['https://unrelated.fixture.invalid/video.mp4',SOURCE],
        [SOURCE.replace(ID,WRONG_ID),SOURCE],
        ['https://i.pinimg.com/originals/a/b/video.mp4',SHORT],
        ['https://unrelated.fixture.invalid/page',SHORT],
    ])('rejects invalid next hop before requesting it (%s)',async(target,source)=>{
        const fetchMock=vi.fn(async()=>new Response(null,{status:302,headers:{Location:target}}))
        vi.stubGlobal('fetch',fetchMock)
        const response=await GET(request(source))
        expect(response.status).toBe(422)
        expect(fetchMock).toHaveBeenCalledTimes(1)
    })
    it('pins identity after short-link resolution and permits same-ID canonical redirects',async()=>{
        const canonical='https://pinterest.com/pin/fixture--'+ID+'/'
        const fetchMock=vi.fn(async(url:URL|string)=>{
            switch(String(url)){
                case SHORT:return new Response(null,{status:302,headers:{Location:SOURCE}})
                case SOURCE:return new Response(null,{status:302,headers:{Location:canonical}})
                case canonical:return new Response(page(relay()),{headers:{'Content-Type':'text/html'}})
                default:throw new Error('unexpected mock request')
            }
        })
        vi.stubGlobal('fetch',fetchMock)
        const response=await GET(request(SHORT))
        expect(response.status).toBe(200)
        expect((await response.json()).data.images).toEqual([{index:1,url:IMAGE,downloadUrl:IMAGE}])
        expect(fetchMock.mock.calls.map(([url])=>String(url))).toEqual([SHORT,SOURCE,canonical])
    })
    it('does not fetch a subsequent changed Pin ID after short-link binding',async()=>{
        const fetchMock=vi.fn(async(url:URL|string)=>new Response(null,{status:302,headers:{Location:String(url)===SHORT?SOURCE:SOURCE.replace(ID,WRONG_ID)}}))
        vi.stubGlobal('fetch',fetchMock)
        expect((await GET(request(SHORT))).status).toBe(422)
        expect(fetchMock.mock.calls.map(([url])=>String(url))).toEqual([SHORT,SOURCE])
    })
    it.each(['video/mp4','audio/mpeg','application/ogg'])('rejects even a direct media declaration on Pin URL (%s)',async type=>{
        const cancelled=vi.fn()
        const fetchMock=vi.fn(async()=>new Response(new ReadableStream({cancel:cancelled}),{headers:{'Content-Type':type}}))
        vi.stubGlobal('fetch',fetchMock)
        expect((await GET(request(SOURCE))).status).toBe(422)
        expect(cancelled).toHaveBeenCalledOnce()
    })
})
