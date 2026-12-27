import {createHash} from 'node:crypto'
import {readFileSync} from 'node:fs'
import JSZip from 'jszip'
import {afterEach, expect, it, vi} from 'vitest'
import {buildCollectionArchive} from '@/lib/collection-archive-builder'
import {collectionLabels} from '@/lib/collection-labels'
import {collectionImages, type ContentData} from '@/lib/content-collection'
import {buildOfflineReader,offlineCollectionMarkdown} from '@/lib/collection-offline-reader'
import {buildIntegrityVerifier} from '@/lib/collection-integrity-verifier'
import {i18n} from '@/lib/i18n/config'
import {READER_SEARCH_SCRIPT,READER_SEARCH_SCRIPT_HASH} from '@/lib/collection-reader-search'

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
  const manifest=JSON.parse(await zip.file('integrity.json')!.async('string'))
  expect(manifest.files.map((file:{path:string})=>file.path)).toContain('001/image-001.png')
  expect(manifest.files.map((file:{path:string})=>file.path)).not.toContain('001/image-002.png')
  for(const file of manifest.files) {
    const actual=await zip.file(file.path)!.async('uint8array')
    expect(file.bytes).toBe(actual.byteLength)
    expect(file.sha256).toBe(createHash('sha256').update(actual).digest('hex'))
  }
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

it('keeps one fixed CSP-hashed script and escapes all per-row text across every locale',()=>{
  const payload='<script>document.body.dataset.fixture="oops"</script><img src="https://fixture.invalid/unsafe">'
  for (const locale of i18n.locales) {
    const copy=collectionLabels[locale]
    const html=buildOfflineReader([{row:{url, data:{title:payload,textContent:payload,author:payload,publishedAt:payload} as ContentData},images:[],files:['caption.md'],failures:1,failureDetails:[payload]}],locale,copy)
    const scripts=[...html.matchAll(/<script>([\s\S]*?)<\/script>/g)]
    expect(scripts).toHaveLength(1)
    expect(scripts[0]![1]).toBe(READER_SEARCH_SCRIPT)
    const digest='sha256-'+createHash('sha256').update(scripts[0]![1]!).digest('base64')
    expect(digest).toBe(READER_SEARCH_SCRIPT_HASH)
    expect(html).toContain('script-src &#39;'+digest+'&#39;')
    expect(html).toContain('connect-src &#39;none&#39;')
    expect(html).not.toContain(payload)
    expect(html).not.toContain('<img src=') // No active user-provided external image.
    expect(html).toContain('id="offline-filters" hidden') // A no-JS viewer stays readable.
    expect(html).toContain('id="offline-visible-count">1</span> / 1')
    expect(html).toContain('data-failed="true"')
    expect(html).toContain(copy.offlineSearch)
    expect(html).toContain(copy.offlineOnlyFailed)
  }
})

it('omits malformed optional author/date metadata without breaking the readable archive',()=>{
  const html=buildOfflineReader([{row:{url,data:{title:'Fixture',textContent:'Original text',author:{malformed:true},publishedAt:12345} as unknown as ContentData},images:[],files:[],failures:0,failureDetails:[]}],'en',collectionLabels.en)
  expect(html).toContain('Original text')
  expect(html).not.toContain('[object Object]')
  expect(html).not.toContain('12345')
})


it('uses the app multi-platform font stack in both stand-alone archive pages without loading fonts',()=>{
  const app=readFileSync(new URL('../src/app/globals.css',import.meta.url),'utf8')
  const declared=app.match(/font-family:\s*([^;]+);/)?.[1]
  expect(declared).toBeTruthy()
  const family=declared!.replace(/\s*,\s*/g,',')
  for(const locale of i18n.locales){
    const copy=collectionLabels[locale]
    for(const html of [buildOfflineReader([],locale,copy),buildIntegrityVerifier(locale,copy)]){
      const css=html.match(/<style>([\s\S]*?)<\/style>/)?.[1]
      expect(css).toContain('font:16px/1.6 '+family)
      expect(css).not.toMatch(/@font-face|url\(/i)
      expect(html).toContain('connect-src &#39;none&#39;')
    }
  }
})
