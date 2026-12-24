import { afterEach, expect, it, vi } from 'vitest'
import { NextRequest } from 'next/server'
import { GET } from '@/app/api/web-document/route'
import { publicPhotoSource } from '@/lib/public-photo-catalog'

afterEach(() => vi.unstubAllGlobals())
const nasaId = 'GSFC_20171208_Archive_e001788'
const nasaSource = 'https://images.nasa.gov/details/' + nasaId
const nasaPrefix = 'https://images-assets.nasa.gov/image/' + nasaId + '/' + nasaId + '~'
const locId = '2004664519'
const locSource = 'https://www.loc.gov/item/' + locId + '/'
const locPrefix = 'https://tile.loc.gov/storage-services/service/pnp/cph/3g10000/3g11000/3g11100/3g11115'
const req = (url: string) => GET(new NextRequest('https://galaxy.invalid/api/web-document?' + new URLSearchParams({ url })))
function mock(body: unknown, status = 200) {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } }))
    vi.stubGlobal('fetch', fetchMock)
    return fetchMock
}
function nasa(links: unknown[], media_type = 'image', id = nasaId) {
    return { collection: { items: [{ data: [{ nasa_id:id, media_type, title:'Blue Marble', description:'<b>Earth</b>' }], links }] } }
}
function link(name: string, width: number, size: number) {
    return { href:nasaPrefix + name, width, height:width, size, render:'image', rel:'alternate' }
}
function loc(files: unknown[], format = ['photo, print, drawing'], id = locId) {
    return { item: { id:'http://www.loc.gov/item/' + id + '/', original_format:format, image_url:files.flatMap(group => Array.isArray(group) ? group.flatMap(f => typeof f?.url === 'string' ? [f.url+'#h=826&w=1024'] : []) : []), title:'A View in 1843', description:['Photograph'], rights_information:'No known restrictions.', resources:[{url:'https://www.loc.gov/resource/cph.3g11115/', image:locPrefix+'v.jpg', files:files.length}] }, resources:[{ files, url:'https://www.loc.gov/resource/cph.3g11115/', image:locPrefix+'v.jpg' }], related_items:[{ image_url:'https://unrelated.invalid/logo.jpg' }] }
}
function file(name: string, width: number, size: number, mimetype='image/jpeg') {
    return { url:locPrefix+name, width, height:width, size, mimetype }
}
it('recognizes only canonical catalog item URLs and extracts the largest bounded NASA image', async () => {
    const fetchMock=mock(nasa([link('small.jpg',640,65000),link('medium.jpg',1280,235000),link('large.jpg',1920,494000),link('orig.jpg',6000,40*1024*1024)]))
    const response=await req(nasaSource+'?tracking=1')
    const body=await response.json()
    expect(response.status).toBe(200)
    expect(body.data.images).toEqual([{ index:1,url:nasaPrefix+'large.jpg',downloadUrl:nasaPrefix+'large.jpg' }])
    expect(body.data.videos).toEqual([])
    expect(body.data.desc).toBe('Earth')
    const expected=new URL('https://images-api.nasa.gov/search')
    expected.searchParams.set('nasa_id',nasaId); expected.searchParams.set('media_type','image')
    expect(fetchMock).toHaveBeenCalledWith(expected,expect.objectContaining({ redirect:'manual',cache:'no-store' }))
})
it.each([
    'https://images.nasa.gov.evil.invalid/details/id','https://images.nasa.gov:9999/details/id','https://images.nasa.gov/details/../id',
    'https://images.nasa.gov/details/id%2Fother','https://images.nasa.gov/search?q=x','https://loc.gov/resource/id',
    'https://user@www.loc.gov/item/id','https://www.loc.gov/item/a%2fb',
])('does not recognize %s',url => expect(publicPhotoSource(new URL(url))).toBeNull())
it.each([
    nasa([link('large.jpg',1920,494000)],'video'),
    nasa([link('large.jpg',1920,494000)],'audio'),
    nasa([link('large.jpg',1920,494000)],'image','different-id'),
    nasa([{...link('large.jpg',1920,494000), href:'https://images-assets.nasa.gov/image/other/other~large.jpg'}]),
    nasa([{...link('large.jpg',1920,494000), href:'https://images-assets.nasa.gov.evil.invalid/image/other.jpg'}]),
    nasa([link('orig.jpg',8000,40*1024*1024)]),
    nasa([{...link('large.jpg',1920,494000),size:undefined}]),
    nasa([{...link('large.jpg',1920,494000),href:nasaPrefix+'large.mp4'}]),
])('fails closed without downloading any catalog media %#',async payload => {
    const fetchMock=mock(payload)
    const response=await req(nasaSource)
    expect(response.status).toBe(422); expect(fetchMock).toHaveBeenCalledOnce()
})
it('chooses one LOC service resolution per photo group, excluding thumbnails, master TIFF, duplicates and site assets',async()=>{
    const best=file('v.jpg',1024,117932)
    const fetchMock=mock(loc([[file('_150px.jpg',150,5113),file('r.jpg',640,54094),best,best,file('u.tif',6000,63293148,'image/tiff'),{...best,url:'https://other.invalid/fake.jpg'}]]))
    const response=await req(locSource)
    const body=await response.json()
    expect(response.status).toBe(200)
    expect(body.data.images).toEqual([{ index:1,url:best.url,downloadUrl:best.url }])
    expect(body.data.desc).toContain('No known restrictions')
    expect(fetchMock).toHaveBeenCalledWith(new URL(locSource+'?fo=json'),expect.objectContaining({redirect:'manual'}))
})
it.each([
    loc([[file('v.jpg',1024,117932)]],['sound recording']),
    loc([[file('v.jpg',1024,117932)]],['photo, print, drawing'],'wrong'),
    loc([[{...file('v.jpg',1024,117932),url:'https://tile.loc.gov/storage-services/master/pnp/cph/test.jpg'}]]),
    loc([[{...file('v.jpg',1024,117932),url:'https://tile.loc.gov/storage-services/service/pnp/cph/test.jpg?next=x'}]]),
])('rejects nonphoto, mismatched identity or unsupported rendition %#',async payload=>{
    const fetchMock=mock(payload)
    expect((await req(locSource)).status).toBe(422); expect(fetchMock).toHaveBeenCalledOnce()
})
it.each([401,403,429,302,404])('does not retry other pages on catalog HTTP %s',async status=>{
    const fetchMock=mock({},status)
    const response=await req(nasaSource)
    expect(response.status).toBe(status===403?401:status===302||status===404?422:status)
    expect(fetchMock).toHaveBeenCalledOnce()
})
it('bounds both declared and actual metadata bytes',async()=>{
    const fixture = '{"x":"'+'x'.repeat(4*1024*1024)+'"}'
    for (const header of [true,false]) {
        vi.stubGlobal('fetch', vi.fn(async () => new Response(fixture, {headers:{'content-type':'application/json',...(header?{'content-length':String(fixture.length)}:{})}})))
        const response=await req(nasaSource)
        expect(response.status).toBe(header?422:502)
        expect((await response.json()).success).toBe(false)
    }
})

it('does not use an unlisted LOC resource from even the correct host',async()=>{
    const payload=loc([[file('v.jpg',1024,117932)]])
    ;(payload.resources[0].files[0] as unknown[]).push(file('unrelated.jpg',8192,117932))
    mock(payload)
    const body=await (await req(locSource)).json()
    expect(body.data.images).toHaveLength(1)
    expect(body.data.imageRendition).toBe('catalog')
    expect(body.data.images[0].url).toBe(locPrefix+'v.jpg')
})
it('rejects thumbnail-only and unreasonable declared dimensions',async()=>{
    for(const payload of [nasa([link('thumb.jpg',640,65000)]),nasa([link('large.jpg',2147483647,100)])]){
        mock(payload); expect((await req(nasaSource)).status).toBe(422)
    }
})

it('rejects explicit LOC access and offsite restrictions and unbound resource summaries',async()=>{
    const payload=loc([[file('v.jpg',1024,117932)]])
    for(const item of [{...payload.item,access_restricted:true},{...payload.item,unrestricted:false},{...payload.item,display_offsite:false},{...payload.item,resources:[]}]){
        mock({...payload,item}); expect((await req(locSource)).status).toBe(item.resources.length===0?422:401)
    }
    mock({...payload,unrestricted:false}); expect((await req(locSource)).status).toBe(401)
})

it('rejects malformed item paths without substituting a generic gallery',async()=>{
    const fetchMock=mock({})
    for(const url of [locSource+'extra',nasaSource+'/extra','https://www.loc.gov/item/a%2fb']) {
        expect((await req(url)).status).toBe(400)
    }
    expect(fetchMock).not.toHaveBeenCalled()
})
it('returns a bounded diagnostic for malformed catalog JSON rather than exposing it',async()=>{
    const fetchMock=vi.fn(async()=>new Response('malformed private upstream debug text',{headers:{'content-type':'application/json'}}))
    vi.stubGlobal('fetch',fetchMock)
    const response=await req(nasaSource)
    expect(response.status).toBe(502)
    const body=await response.json(); expect(body.details.noFallback).toBe(true)
    expect(body.error).not.toContain('private upstream')
})

it('keeps separate LOC resource families even if an approved other-photo file is injected',async()=>{
    const a=file('v.jpg',1024,117932), b={...a,url:locPrefix.replace('3g11115','3g22222')+'v.jpg',width:2048,height:2048}
    const payload=loc([[a,b]])
    payload.item.resources.push({url:'https://www.loc.gov/resource/cph.3g22222/',image:b.url,files:1})
    payload.resources.push({url:'https://www.loc.gov/resource/cph.3g22222/',image:b.url,files:[[b]]})
    mock(payload)
    const body=await (await req(locSource)).json()
    expect(body.data.images.map((x:{url:string})=>x.url)).toEqual([a.url,b.url])
})
it('does not allow a confirmed photo with only a thumbnail to use generic fallbacks',async()=>{
    mock(nasa([link('thumb.jpg',640,65000)]))
    const body=await (await req(nasaSource)).json()
    expect(body.details.noFallback).toBe(true)
})

it('rejects missing, repeated or malformed catalog resources instead of silently truncating a gallery',async()=>{
    const payload=loc([[file('v.jpg',1024,117932)]])
    payload.item.resources.push({url:'https://www.loc.gov/resource/cph.3g22222/',image:locPrefix+'v.jpg',files:1})
    for(const resources of [payload.resources,[payload.resources[0],payload.resources[0]]]){
        mock({...payload,resources})
        const body=await (await req(locSource)).json(); expect(body.success).toBe(false); expect(body.details.noFallback).toBe(true)
    }
    for(const malformed of [{},{collection:{items:{}}}]){
        mock(malformed); const body=await (await req(nasaSource)).json(); expect(body.success).toBe(false); expect(body.details.noFallback).toBe(true)
    }
    mock({collection:{items:[]}}); const body=await (await req(nasaSource)).json(); expect(body.details.noFallback).toBe(false)
})
