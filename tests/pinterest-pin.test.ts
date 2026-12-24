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

function reduxPin(data:Record<string,unknown>={}) {
    return { id:ID,node_id:btoa('Pin:'+ID),type:'pin',privacy:'public',
        is_eligible_for_image_download:true,is_video:false,is_playable:false,is_hidden:false,
        videos:null,embed:null,carousel_data:null,story_pin_data:null,story_pin_data_id:null,
        music_attributions:[],image_signature:'aabbcc01234567890123456789012345',
        images:{orig:{url:IMAGE,width:1000,height:1500},'736x':{url:PREVIEW}},
        grid_title:'Redux pin fixture',description:'Exact primary Pin image.',pinner:{full_name:'Fixture author'},
        ...data }
}
const resourceKey=JSON.stringify([['exclude_collection_pin',true],['field_set_key','unauth_react_main_pin'],['id',ID]])
function reduxState(pins:Record<string,unknown>,resources:Record<string,unknown>={},extra:Record<string,unknown>={}) {
    return '<script id="__PWS_INITIAL_PROPS__" type="application/json">'+JSON.stringify({
        isAppShell:false,initialReduxState:{pins,resources:{PinResource:resources},...extra}
    })+'</script>'
}
describe('Pinterest public Redux bootstrap (anonymous page variant)',()=>{
    it('reads only exact Redux Pin and resource records, ignoring image previews and other pins',()=>{
        const target=reduxPin()
        const unrelated=reduxPin({id:WRONG_ID,node_id:btoa('Pin:'+WRONG_ID),images:{orig:{url:WRONG}}})
        const result=extractWebDocumentFromHtml(SOURCE,page(reduxState({[ID]:target,[WRONG_ID]:unrelated},{[resourceKey]:{data:target}})))
        expect(result).toMatchObject({title:'Redux pin fixture',description:'Exact primary Pin image.',author:'Fixture author',platform:'pinterest',images:[{index:1,url:IMAGE,downloadUrl:IMAGE}],videos:[]})
        expect(extractWebDocumentFromHtml(SOURCE,page(reduxState({}, {[resourceKey]:{data:target}})))?.images).toEqual([{index:1,url:IMAGE,downloadUrl:IMAGE}])
        expect(extractWebDocumentFromHtml(SOURCE,page(relay(),reduxState({[ID]:target})))?.images).toEqual([{index:1,url:IMAGE,downloadUrl:IMAGE}])
        expect(extractWebDocumentFromHtml(SOURCE,page(reduxState({[WRONG_ID]:unrelated},{},{recommendations:[target]})))).toBeNull()
    })
    it.each([
        {is_eligible_for_image_download:false},{is_eligible_for_image_download:undefined},{is_video:true},{is_video:undefined},
        {is_playable:true},{is_playable:undefined},{is_hidden:true},{privacy:'secret'},{privacy:undefined},{is_viewer_restricted:true},
        {videos:{format:'video'}},{carousel_data:{slots:[{}]}},{story_pin_data_id:'story'},{embed:{url:'video'}},
        {collection_pin:{children:[{}]}},{music_attributions:[{}]},{images:null},{images:{orig:{url:PREVIEW}}},
        {image_signature:'mismatch'},{image_signature:undefined},{id:WRONG_ID},{node_id:btoa('Pin:'+WRONG_ID)},{type:'board'}
    ])('rejects denied, missing, mixed or mismatched Redux metadata %j',partial=>{
        expect(extractWebDocumentFromHtml(SOURCE,page(reduxState({[ID]:reduxPin(partial)})))).toBeNull()
    })
    it('rejects disagreements between Redux map, resource, or Relay',()=>{
        const conflicting=reduxPin({image_signature:'aabbdd01234567890123456789012345',images:{orig:{url:WRONG}}})
        expect(extractWebDocumentFromHtml(SOURCE,page(relay(),reduxState({[ID]:conflicting})))).toBeNull()
        expect(extractWebDocumentFromHtml(SOURCE,page(relay(),reduxState({[ID]:reduxPin({is_eligible_for_image_download:false})})))).toBeNull()
        expect(extractWebDocumentFromHtml(SOURCE,page(relay(pin({isVideo:true})),reduxState({[ID]:reduxPin()})))).toBeNull()
        expect(extractWebDocumentFromHtml(SOURCE,page(reduxState({[ID]:reduxPin()},{[resourceKey]:{data:conflicting}})))).toBeNull()
        expect(extractWebDocumentFromHtml(SOURCE,page(reduxState({[ID]:reduxPin()},{[resourceKey]:{data:reduxPin({is_playable:true})}})))).toBeNull()
        expect(extractWebDocumentFromHtml(SOURCE,page(relay(),reduxState({[ID]:{...conflicting,is_eligible_for_image_download:null}})))).toBeNull()
        expect(extractWebDocumentFromHtml(SOURCE,page(relay(),reduxState({[ID]:{...conflicting,images:null,is_eligible_for_image_download:null}})))).toBeNull()
    })
    it('does not parse lookup data from unrelated script attributes or arbitrary recommenders',()=>{
        const target=reduxState({[ID]:reduxPin()})
        expect(extractWebDocumentFromHtml(SOURCE,page(target.replace(' id=',' data-id=')))).toBeNull()
        expect(extractWebDocumentFromHtml(SOURCE,page(target.replace('application/json','text/javascript')))).toBeNull()
        expect(extractWebDocumentFromHtml(SOURCE,page(reduxState({},{[JSON.stringify([['id',WRONG_ID]])]:{data:reduxPin()}})))).toBeNull()
    })
    it('returns one original file through the actual web document route',async()=>{
        vi.stubGlobal('fetch',vi.fn(async()=>new Response(page(reduxState({[ID]:reduxPin()})),{headers:{'Content-Type':'text/html'}})))
        const response=await GET(new NextRequest('https://fixture.invalid/api/web-document?url='+encodeURIComponent(SOURCE)))
        expect(response.status).toBe(200)
        expect((await response.json()).data.images).toEqual([{index:1,url:IMAGE,downloadUrl:IMAGE}])
    })
})
