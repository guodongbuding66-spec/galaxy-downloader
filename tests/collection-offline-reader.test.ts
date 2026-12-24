import JSZip from 'jszip'
import {afterEach, expect, it, vi} from 'vitest'
import {buildCollectionArchive} from '@/lib/collection-archive-builder'
import {collectionLabels} from '@/lib/collection-labels'
import {collectionImages, type ContentData} from '@/lib/content-collection'
import {offlineCollectionMarkdown} from '@/lib/collection-offline-reader'

const png=Uint8Array.from(Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+ip1sAAAAASUVORK5CYII=','base64'))
const url='https://sample.invalid/1'
const preview='https://pic.invalid/photo,p(1).png?token=XYZ%2F1'
const src='https://pic.invalid/original.png?token=0%2F1'
const failed='https://pic.invalid/missing.png'
const title='Example <tag> & "text"'
afterEach(()=>vi.unstubAllGlobals())
const options=()=>({task:new AbortController(),copy:collectionLabels.zh,locale:'zh' as const,setMessage:vi.fn(),subtitles:false,media:false})
it('packages an offline reading index for successful, partial and failed rows, referencing only existing local images',async()=>{
  const original=(target:string)=>new URL(target,'https://galaxy.invalid').searchParams.get('url')
  const request=vi.fn(async(input:string)=>original(input)===src ? new Response(png,{headers:{'content-type':'image/png'}}):new Response(null,{status:404}))
  vi.stubGlobal('fetch',request)
  const sourceMd='![step]('+preview+')\n![missing]('+failed+')\n[source]('+preview+')\n'+preview
  const data={title,platform:'generic',textContent:'A <b>literal</b> label.',markdownContent:sourceMd,images:[{url:preview,downloadUrl:src},failed]} as ContentData
  const {blob,saved,failed:failures}=await buildCollectionArchive([{url,data},{url:url+'?2',error:'Offline & not parsed'}],options())
  const zip=await JSZip.loadAsync(await blob.arrayBuffer())
  expect([saved,failures],await zip.file('archive-report.json')!.async('string')+' / '+JSON.stringify(request.mock.calls)).toEqual([1,2])
  expect(request.mock.calls.map(([target])=>original(target))).toEqual([src,failed])
  expect(await zip.file('001/image-001.png')!.async('uint8array')).toEqual(png)
  expect(await zip.file('001/caption.md')!.async('string')).toBe(sourceMd.replace('![step]('+preview+')','![step](./image-001.png)').replace('![missing](', '[missing]('))
  const html=await zip.file('index.html')!.async('string')
  expect(html).toContain('离线图文集')
  expect(html).toContain('Example &lt;tag&gt; &amp; &quot;text&quot;')
  expect(html).toContain('A &lt;b&gt;literal&lt;/b&gt; label.')
  expect(html).toContain('Offline &amp; not parsed')
  expect(html).toContain('src="./001/image-001.png"')
  expect(html).not.toMatch(/(?:src|href)="https?:/i)
  for (const match of html.matchAll(/(?:src|href)="([^"#]+)"/g)) expect(zip.file(match[1]!.replace(/^\.\//,''))).not.toBeNull()
  expect(html).not.toContain('image-002')
})
it.each([
 ['HTML with a PNG label',()=>new Response('Not a picture',{headers:{'content-type':'image/png'}})],
 ['only the first 20 bytes of a PNG without content length',()=>new Response(png.subarray(0,20),{headers:{'content-type':'image/png'}})],
 ['damaged PNG checksum',()=>{const damaged=png.slice();damaged[damaged.length-1]^=1;return new Response(damaged,{headers:{'content-type':'image/png'}})}],
 ['partial raster',()=>new Response(png,{status:206,headers:{'content-type':'image/png','content-range':'bytes 0-1/30'}})],
 ['wrong raster MIME',()=>new Response(png,{headers:{'content-type':'image/webp'}})],
 ['truncated declared file',()=>new Response(png,{headers:{'content-type':'image/png','content-length':String(png.length+20)}})],
] as const)('does not add %s to the ZIP or offline reader',async(_case,factory)=>{
 vi.stubGlobal('fetch',vi.fn(factory))
 const {blob,saved,failed}=await buildCollectionArchive([{url,data:{title:'Fixture',platform:'generic',images:[src]} as ContentData}],options())
 expect([saved,failed]).toEqual([0,1])
 const zip=await JSZip.loadAsync(await blob.arrayBuffer())
 expect((await zip.file('index.html')!.async('string'))).not.toContain('<img ')
 expect(Object.keys(zip.files).some(name=>name.includes('image-'))).toBe(false)
})
it('does not rebind a shared thumbnail or change signed URLs, normal links, prose and fenced code',()=>{
 const second=src+'x'
 const imgs=collectionImages({images:[{url:preview,downloadUrl:src},{url:preview,downloadUrl:second}]} as ContentData)
 expect(imgs.map(i=>i.aliases)).toEqual([[src],[second]])
 const md='![1]('+src+')\n![2]('+second+')\n![3]('+preview+')\n[source]('+src+')\n```md\n![1]('+src+')\n```'
 const got=offlineCollectionMarkdown(md,[{filename:'1.png',aliases:imgs[0]!.aliases}])
 expect(got).toBe(md.replace('![1]('+src+')','![1](./1.png)').replace('![2](','[2](').replace('![3](','[3]('))
})
