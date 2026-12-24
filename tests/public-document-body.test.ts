import {afterEach,expect,it,vi} from 'vitest'
import {NextRequest} from 'next/server'
import {GET as webDocument} from '@/app/api/web-document/route'
import {extractWebDocumentFromHtml} from '@/lib/web-document'
import {extractPublicDocumentBody} from '@/lib/document-public-body'
import {decodeDocumentEntities,documentHttpUrl,documentSrcset} from '@/lib/document-source-url'
import {buildCollectionArchive} from '@/lib/collection-archive-builder'
import {collectionText,collectionMatrix,type CollectionRow} from '@/lib/content-collection'
import {buildOfflineReader} from '@/lib/collection-offline-reader'
import {collectionLabels} from '@/lib/collection-labels'
import {i18n} from '@/lib/i18n/config'
import type {UnifiedParseResult} from '@/lib/types'
import {createHash} from 'node:crypto'
import {deflateSync} from 'node:zlib'
import JSZip from 'jszip'

const pageA='https://fixture.invalid/guide'
const pageB='https://fixture.invalid/help'
const pageC='https://fixture.invalid/ambiguous'
const photoA='https://pic.invalid/image,original.png?signature=a%2Fb,opaque&token=keep%2Bz'
const photoB='https://pic.invalid/high,detail.png?sig=z%2F1,keep'
const photoC='https://fixture.invalid/lazy,original.png?k=exact%2F,part'
const preview='https://pic.invalid/thumbnail.png'
const cover='https://pic.invalid/cover,summary.png?sig=1,2'
const attr=(s:string)=>s.replace(/&/g,'&amp;').replace(/"/g,'&quot;')
const summary='Summary teaser for the uncertain public listing, not its full article.'
const htmlA=`<!doctype html><head><title>Guide title</title><meta name="description" content="Only a short teaser"><script>const fake='<article>not actual body</article>'</script></head><body><nav>OUTSIDE NAV</nav><main><article>
<h1>Public assembly guide</h1><p>The actual first paragraph describes the complete assembly process and its dimensions.</p>
<p>Before diagram <img alt="Main diagram" src="${attr(photoA)}"> After diagram text.</p>
<p>Literal &lt;script&gt;not executable&lt;/script&gt; and &#999999999; are visible text.</p>
<ul><li>Measure the base carefully.</li><li><img alt="List diagram" src="${preview}" srcset="${attr('https://pic.invalid/low,detail.png?sig=x%2F')} 1x, ${attr(photoB)} 2x"></li><li>Check the final alignment.</li></ul>
<table><tr><th>Part</th><th>Quantity</th></tr><tr><td>Beam</td><td>2</td></tr><tr><td>Panel</td><td>4</td></tr></table>
<figure><img data-original="/lazy,original.png?k=exact%2F,part" src="/placeholder.png" alt="Final diagram"><figcaption>Finished view</figcaption></figure>
<div hidden>HIDDEN SECRET <img src="https://fixture.invalid/hidden.png"></div><aside>UNRELATED RELATED ARTICLE</aside>
<script>window.UNSAFE_SCRIPT='not visible'</script><template><article>FAKE TEMPLATE TEXT</article></template>
<p>The final paragraph confirms all pieces are ready for the next step.</p></article></main><footer>OUTSIDE FOOTER</footer></body>`
const htmlB=`<title>Help center</title><main><h1>Public maintenance instructions</h1><p>Start with a clean dry surface before inspecting the equipment and its attachments.</p><ol><li>Inspect all surfaces.</li><li>Check the screws.</li></ol><p>The second paragraph is real body text, not a meta description, and must reach the archive.</p></main>`
const htmlC=`<title>Ambiguous listing</title><meta name="description" content="${summary}"><meta property="og:image" content="${cover}"><main><article><h2>First card</h2><p>Unconfirmed card one is not a complete article body.</p></article><article><h2>Second card</h2><p>Unconfirmed card two must not be promoted to the full article.</p></article></main>`

const jsonBody=async(url:string)=>await (await webDocument(new NextRequest('https://galaxy.invalid/api/web-document?url='+encodeURIComponent(url)))).json() as UnifiedParseResult
function png(color:number):Uint8Array<ArrayBuffer> {
    const chunk=(kind:string,data:Buffer)=>{
        const payload=Buffer.concat([Buffer.from(kind),data]);let crc=0xffffffff
        for(const byte of payload){
            crc^=byte
            for(let bit=0;bit<8;bit++)crc=crc&1?(crc>>>1)^0xedb88320:crc>>>1
        }
        const size=Buffer.alloc(4), tail=Buffer.alloc(4);size.writeUInt32BE(data.length);tail.writeUInt32BE((crc^0xffffffff)>>>0)
        return Buffer.concat([size,payload,tail])
    }
    const header=Buffer.alloc(13);header.writeUInt32BE(1,0);header.writeUInt32BE(1,4);header[8]=8;header[9]=2
    return Uint8Array.from(Buffer.concat([Buffer.from([137,80,78,71,13,10,26,10]),chunk('IHDR',header),chunk('IDAT',deflateSync(Buffer.from([0,color,255-color,64]))),chunk('IEND',Buffer.alloc(0))]))
}
afterEach(()=>vi.unstubAllGlobals())

it('separates srcset descriptor commas from exact signed single URLs and performs one safe entity decoding',()=>{
    const base=new URL('https://fixture.invalid/path')
    expect(documentHttpUrl(photoA,base)).toBe(photoA)
    expect(documentSrcset(photoA+' 1x, '+photoB+' 2x',base).map(c=>[c.url,c.value])).toEqual([[photoA,1],[photoB,2]])
    expect(documentSrcset('/first,one.png, /next,two.png 2x',base).map(c=>c.url)).toEqual(['https://fixture.invalid/first,one.png','https://fixture.invalid/next,two.png'])
    expect(documentSrcset('javascript:alert(1) 2x, http://127.0.0.1/p.png 1x, '+photoA+' 2x',base).map(c=>c.url)).toEqual([photoA])
    expect(decodeDocumentEntities('&amp;amp; &#999999999; &constructor;')).toBe('&amp; � &constructor;')
    const legacy=extractWebDocumentFromHtml('https://fixture.invalid/catalog','<title>Catalog</title><meta name="description" content="Public photos of the listed equipment and its parts."><meta property="og:image" content="'+attr(photoA)+'"><img src="'+attr(photoB)+'">')
    expect(legacy?.images.map(i=>i.downloadUrl)).toEqual([photoA,photoB])
})
it('confirms one explicit body only, preserving text sections and image occurrence order without scripts, navigation or hidden content',()=>{
    const body=extractPublicDocumentBody(pageA,htmlA)
    expect(body).not.toBeNull();expect(body).not.toBe('restricted')
    if(!body||body==='restricted')throw new Error('expected proven body')
    expect(body.text).toContain('The actual first paragraph')
    expect(body.text).toContain('The final paragraph')
    expect(body.text).toContain('Part | Quantity')
    expect(body.text).toContain('Beam | 2')
    expect(body.text).toContain('Measure the base carefully')
    expect(body.text).not.toMatch(/HIDDEN SECRET|OUTSIDE NAV|OUTSIDE FOOTER|UNRELATED|FAKE TEMPLATE|UNSAFE_SCRIPT|not actual body/)
    expect(body.markdown).toContain('# Public assembly guide')
    expect(body.markdown).toContain('| Beam | 2 |')
    expect(body.markdown).not.toMatch(/<script>|<iframe>|<img /)
    expect(body.markdown).toContain('&lt;script&gt;')
    expect(body.images).toEqual([photoA,photoB,photoC])
    for(const source of body.images) expect(body.markdown.split('\n').some(line=>line.startsWith('![')&&line.endsWith('(<'+source+'>)'))).toBe(true)
    const controls=extractPublicDocumentBody(pageB,`<main><h1>Visible static help page</h1><p>The page contains honest public text and multiple notes for careful verification.</p>
    <div class="layout hidden">HIDDEN CLASS <img src="/hidden-class.png"></div><p class="d-none">HIDDEN BOOTSTRAP</p>
    <span class="sr-only">HIDDEN SR</span><span class="visually-hidden">HIDDEN VISUAL</span>
    <details>CLOSED RAW <summary>Visible summary chosen by the page.</summary><p>CLOSED SECRET <img src="/closed.png"></p><summary>CLOSED EXTRA</summary></details>
    <details open><summary>Expanded section</summary><p>Visible open detail contains useful information.</p></details><p class="not-hidden">Visible trailing text belongs in the extraction.</p></main>`)
    if(!controls||controls==='restricted')throw new Error('expected public static body')
    expect(controls.text).toContain('Visible summary chosen by the page.')
    expect(controls.text).toContain('Visible open detail contains useful information.')
    expect(controls.text).toContain('Visible trailing text')
    expect(controls.text).not.toMatch(/HIDDEN (?:CLASS|BOOTSTRAP|SR|VISUAL)|CLOSED (?:RAW|SECRET|EXTRA)/)
    expect(controls.images).toEqual([])
    expect(extractPublicDocumentBody(pageC,htmlC)).toBeNull()
    expect(extractPublicDocumentBody(pageB,'<script>const a="<article>Hidden text in script never becomes body.</article>"</script><main hidden><p>Private contents must not become a semantic body.</p><p>Second private paragraph with words enough to fool naive extraction.</p></main>')).toBeNull()
    expect(extractPublicDocumentBody(pageB,'<main><p>Substantial paragraph that is intentionally left unclosed as an incomplete document.</p><p>Another paragraph that should never be reconstructed as a complete body.</p>')).toBeNull()
})
it('keeps existing access boundaries: explicit paywall or visible login gate is terminal and partial HTML is never accepted as a complete body',async()=>{
    const bodies=[
        '<script type="application/ld+json">{"isAccessibleForFree":false}</script>'+htmlA,
        '<main class="subscription-wall">'+htmlA+'</main>',
        '<main><p>Sign in to continue reading this article and its full contents.</p><p>Another paragraph which would otherwise appear substantive.</p></main>',
    ]
    for(const html of bodies){
        const mock=vi.fn(async()=>new Response(html,{headers:{'content-type':'text/html'}}))
        vi.stubGlobal('fetch',mock)
        const payload=await jsonBody(pageA)
        expect(payload).toMatchObject({success:false,code:'AUTH_REQUIRED',status:401})
        expect(mock).toHaveBeenCalledTimes(1)
    }
    vi.stubGlobal('fetch',vi.fn(async()=>new Response(htmlA,{status:206,headers:{'content-type':'text/html','content-range':'bytes 0-100/200'}})))
    expect((await jsonBody(pageA)).success).toBe(false)
})
it('never archives explicit external access gates, concealed images, or unverified hydration text as a public summary',async()=>{
    const visibleGate='<div role="dialog"><p>Sign in to <strong>continue reading</strong> this article.</p></div>'
    for(const html of [visibleGate+htmlA,htmlA+'<form><p>Inicia sesión para continuar leyendo.</p></form>','<div class="login-overlay">Gate</div>'+htmlA]){
        const mock=vi.fn(async()=>new Response(html,{headers:{'content-type':'text/html'}}))
        vi.stubGlobal('fetch',mock)
        expect(await jsonBody(pageA)).toMatchObject({success:false,code:'AUTH_REQUIRED',status:401})
        expect(mock).toHaveBeenCalledTimes(1)
    }
    const hiddenGate='<div class="login-overlay" hidden><p>Sign in to continue reading this article.</p></div>'
    const clean=extractPublicDocumentBody(pageA,hiddenGate+htmlA.replace('The final paragraph confirms','<span style="display:none/**/;">CONCEALED STYLE <img src="/concealed-style.png"></span><span style="visibility:collapse">CONCEALED COLLAPSE</span>The final paragraph confirms'))
    if(!clean||clean==='restricted')throw new Error('hidden login dialog cannot masquerade as a visible gate')
    expect(clean.images).toEqual([photoA,photoB,photoC])
    expect(clean.text).not.toMatch(/CONCEALED (?:STYLE|COLLAPSE)/)
    const fallback=`<title>Public teaser</title><meta name="description" content="${summary}"><meta property="og:image" content="${cover}">
      <script type="application/json">{"title":"PRIVATE HYDRATION TITLE","description":"PRIVATE HYDRATION DESCRIPTION","text":"PRIVATE HYDRATION BODY","images":["https://fixture.invalid/private-json.png"],"author":"PRIVATE AUTHOR"}</script>
      <script>const fake='<meta name="description" content="PRIVATE FAKE META"><img src="/private-fake.png">'</script>
      <main hidden><article><p>PRIVATE HIDDEN BODY</p><img src="/private-hidden.png"></article></main>
      <details><summary>Public note</summary><p>PRIVATE CLOSED BODY</p><img src="/private-closed.png"></details>`
    const parsed=extractWebDocumentFromHtml(pageC,fallback)
    expect(parsed).toMatchObject({title:'Public teaser',textContent:summary,textScope:'summary',images:[{downloadUrl:cover}]})
    expect(JSON.stringify(parsed)).not.toContain('PRIVATE')
    const omitted=extractWebDocumentFromHtml(pageC,fallback.replace(`<meta name="description" content="${summary}">`,''))
    expect(omitted?.textScope).toBe('summary')
    expect(omitted?.description).toBe('')
    expect(omitted?.textContent).toBe('')
    expect(omitted?.author).toBeUndefined()
})
it('keeps synthetic hidden media out of static collection and never requests those URLs during export',async()=>{
    const html=`<title>Static public article</title><meta name="description" content="${summary}"><meta property="og:image" content="${cover}">
        <script type="application/json">{"video_url":"https://fixture.invalid/private-hydration.mp4"}</script>
        <main><h1>Public static assembly guide</h1><p>Visible independent instructions describe how to assemble the equipment and verify its safety.</p>
        <p>The second paragraph is public and sufficient to recognize a static body.</p>
        <img src="${cover}"><div hidden><video src="https://fixture.invalid/private-hidden.mp4"></video></div>
        <details><summary>Closed note</summary><audio src="https://fixture.invalid/private-closed.mp3"></audio></details></main>`
    const requests:string[]=[]
    vi.stubGlobal('fetch',vi.fn(async(input:RequestInfo|URL)=>{
        const url=String(input);requests.push(url)
        if(url===pageA)return new Response(html,{headers:{'content-type':'text/html'}})
        if(new URL(url,'https://galaxy.invalid').searchParams.get('url')===cover)return new Response(png(180),{headers:{'content-type':'image/png'}})
        throw Error('Unexpected request, hidden source must not be fetched: '+url)
    }))
    const payload=await jsonBody(pageA)
    expect(payload.success).toBe(true)
    expect(payload.data).toMatchObject({textScope:'body',videos:[],downloadVideoUrl:null,downloadAudioUrl:null})
    const result=await buildCollectionArchive([{url:pageA,data:payload.data!}],{task:new AbortController(),copy:collectionLabels.en,locale:'en',setMessage:vi.fn(),media:true,subtitles:false})
    expect(result).toMatchObject({saved:1,failed:0,skipped:0})
    expect(requests).toHaveLength(2)
    expect(requests.join(' ')).not.toContain('private-')
    const zip=await JSZip.loadAsync(await result.blob.arrayBuffer())
    expect(Object.keys(zip.files).some(name=>/\.(?:mp4|mp3|webm)$/.test(name))).toBe(false)
})
it('keeps the genuine public Product schema media route but not hidden hydration, unrelated products, or restricted pages',async()=>{
    const direct='https://fixture.invalid/product,demonstration.mp4?sig=a%2Fb,keep'
    const product={"@type":"Product",video:{"@type":"VideoObject",contentUrl:direct}}
    const metadata=`<title>Public product</title><meta name="description" content="${summary}"><meta property="og:image" content="${cover}">`
    const script=(value:unknown,type='application/ld+json')=>'<script type="'+type+'">'+JSON.stringify(value)+'</script>'
    const positive=metadata+script({'@graph':[{'@type':'Organization'},product]})
    const parsed=extractWebDocumentFromHtml(pageA,positive)
    expect(parsed?.documentType).toBe('product')
    expect(parsed?.textScope).toBeUndefined()
    expect(parsed?.videos.map(v=>v.originDownloadVideoUrl)).toEqual([direct])
    for(const document of [
        metadata+script(product,'application/json'),metadata+'<div hidden>'+script(product)+'</div>',metadata+'<template>'+script(product)+'</template>',
        metadata+script({'@graph':[product,{'@type':'Product',video:{contentUrl:'https://fixture.invalid/other.mp4'}}]}),
        metadata+script({'@graph':[product,...Array.from({length:100},()=>({'@type':'Organization'})),product]}),
        metadata+script({'@type':'Product',related:{video:{contentUrl:direct}}}),
        metadata+script({'@type':'Product',video:{contentUrl:'http://127.0.0.1/private.mp4'}}),
        htmlA+script(product),
    ]){
        const candidate=extractWebDocumentFromHtml(pageA,document)
        expect(candidate?.videos??[]).toEqual([])
    }
    const mock=vi.fn(async()=>new Response(positive+'<div role="dialog">Login: Sign in to continue reading.</div>',{headers:{'content-type':'text/html'}}))
    vi.stubGlobal('fetch',mock)
    expect(await jsonBody(pageA)).toMatchObject({success:false,code:'AUTH_REQUIRED'})
    expect(mock).toHaveBeenCalledTimes(1)
})
it('collects three synthetic public pages through actual route and verifies body/summary, CSV, markdown image order, ZIP and every actual SHA256',async()=>{
    const htmls=new Map([[pageA,htmlA],[pageB,htmlB],[pageC,htmlC]])
    const expected=new Map([[photoA,png(20)],[photoB,png(70)],[photoC,png(120)],[cover,png(180)]])
    const requests:string[]=[]
    vi.stubGlobal('fetch',vi.fn(async(input:RequestInfo|URL)=>{
        const url=String(input)
        if(htmls.has(url))return new Response(htmls.get(url)!,{headers:{'content-type':'text/html; charset=utf-8'}})
        const target=new URL(url,'https://galaxy.invalid').searchParams.get('url')
        if(target&&expected.has(target)){
            requests.push(target)
            return new Response(expected.get(target)!,{headers:{'content-type':'image/png'}})
        }
        throw Error('Unexpected mock request: '+url)
    }))
    const rows:CollectionRow[]=[]
    for(const url of [pageA,pageB,pageC]){
        const payload=await jsonBody(url)
        expect(payload.success,payload.error).toBe(true)
        rows.push({url,data:payload.data!})
    }
    expect(rows.map(r=>r.data?.textScope)).toEqual(['body','body','summary'])
    expect(collectionText(rows[0]!.data!)).toContain('The actual first paragraph')
    expect(collectionText(rows[0]!.data!)).not.toContain('Only a short teaser')
    expect(collectionText(rows[1]!.data!)).toContain('The second paragraph is real body text')
    expect(collectionText(rows[2]!.data!)).toBe(summary)
    expect(rows[0]!.data?.images?.map(i=>typeof i==='string'?i:i.downloadUrl)).toEqual([photoA,photoB,photoC])
    const matrix=collectionMatrix(rows)
    expect(matrix[0]!.at(-1)).toBe('text_scope')
    expect(matrix.slice(1).map(row=>row.at(-1))).toEqual(['body','body','summary'])
    const copy=collectionLabels.zh
    const result=await buildCollectionArchive(rows,{task:new AbortController(),copy,locale:'zh',setMessage:vi.fn(),media:false,subtitles:false})
    expect(result).toMatchObject({saved:4,failed:0,skipped:0})
    expect(requests).toEqual([photoA,photoB,photoC,cover])
    const zip=await JSZip.loadAsync(await result.blob.arrayBuffer())
    expect(await zip.file('001/caption.txt')!.async('string')).toContain('The final paragraph')
    expect(await zip.file('002/caption.txt')!.async('string')).toContain('Inspect all surfaces.')
    expect(await zip.file('003/caption.txt')!.async('string')).toBe(copy.documentSummaryScope+'\n\n'+summary)
    const md=await zip.file('001/caption.md')!.async('string')
    expect(md.indexOf('./image-001.png')).toBeLessThan(md.indexOf('./image-002.png'))
    expect(md.indexOf('./image-002.png')).toBeLessThan(md.indexOf('./image-003.png'))
    expect(md).toContain('| Beam | 2 |')
    expect(md).not.toContain(photoA)
    expect(md).not.toContain('<script>')
    expect(await zip.file('003/caption.md')!.async('string')).toContain(copy.documentSummaryScope)
    const csv=await zip.file('collection.csv')!.async('string')
    expect(csv).toContain('The actual first paragraph')
    expect(csv).toContain('The second paragraph is real body text')
    expect(csv).not.toContain('Unconfirmed card one')
    expect(csv).toContain('"text_scope"')
    expect(JSON.parse(await zip.file('003/metadata.json')!.async('string')).textScope).toBe('summary')
    const manifest=JSON.parse(await zip.file('integrity.json')!.async('string'))
    for(const member of manifest.files){
        const bytes=await zip.file(member.path)!.async('uint8array')
        expect(member.bytes).toBe(bytes.byteLength)
        expect(member.sha256).toBe(createHash('sha256').update(bytes).digest('hex'))
    }
    for(const [i,url] of [photoA,photoB,photoC].entries())expect(await zip.file('001/image-'+String(i+1).padStart(3,'0')+'.png')!.async('uint8array')).toEqual(expected.get(url))
    expect(await zip.file('003/image-001.png')!.async('uint8array')).toEqual(expected.get(cover))
    for(const locale of i18n.locales){
        const labels=collectionLabels[locale]
        const html=buildOfflineReader(rows.map(row=>({row,images:[],files:[],failures:0,failureDetails:[]})),locale,labels)
        expect(html).toContain(labels.documentBodyScope)
        expect(html).toContain(labels.documentSummaryScope)
        expect(html).not.toContain('<script>not executable')
    }
})
