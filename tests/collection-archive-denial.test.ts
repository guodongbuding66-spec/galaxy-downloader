import JSZip from 'jszip'
import {createHash} from 'node:crypto'
import {afterEach,expect,it,vi} from 'vitest'
import {buildCollectionArchive} from '@/lib/collection-archive-builder'
import {collectionLabels} from '@/lib/collection-labels'
import type {CollectionRow, ContentData} from '@/lib/content-collection'

const png=Uint8Array.from(Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+ip1sAAAAASUVORK5CYII=','base64'))
const image=(name:string)=>'https://pic.invalid/'+name+'.png'
const ok=image('ok'), rate=image('rate'), later=image('later'), other='https://other.invalid/next.png', deny401=image('deny401'), deny403=image('deny403')
const options=()=>({task:new AbortController(),copy:collectionLabels.en,locale:'en' as const,setMessage:vi.fn(),media:false,subtitles:false})
const row=(id:number,images:ContentData['images']):CollectionRow=>({url:'https://fixture.invalid/post'+id,data:{title:'Fixture '+id,platform:'generic',textContent:'Synthetic caption',images} as ContentData})
const target=(input:RequestInfo|URL)=>new URL(String(input),'https://galaxy.invalid').searchParams.get('url')!
const picture=()=>new Response(png,{headers:{'content-type':'image/png'}})
afterEach(()=>vi.unstubAllGlobals())

async function inspect(blob:Blob) {
  const zip=await JSZip.loadAsync(await blob.arrayBuffer())
  const report=JSON.parse(await zip.file('archive-report.json')!.async('string'))
  const manifest=JSON.parse(await zip.file('integrity.json')!.async('string'))
  const names=manifest.files.map((f:{path:string})=>f.path)
  expect(names).toEqual(Object.values(zip.files).filter(f=>!f.dir&&!['integrity.json','SHA256SUMS'].includes(f.name)).map(f=>f.name).sort())
  for(const f of manifest.files){
    const bytes=await zip.file(f.path)!.async('uint8array')
    expect(f.bytes).toBe(bytes.byteLength)
    expect(f.sha256).toBe(createHash('sha256').update(bytes).digest('hex'))
  }
  return {zip,report,names}
}
it('stops all further image requests on HTTP429 in one archive even across rows and origins; keeps previous saved bytes and accurately records skipped',async()=>{
  const rows=[row(1,[ok,rate,later]),row(2,[other,rate,image('extra')])]
  const fetchMock=vi.fn(async(input:RequestInfo|URL)=>target(input)===rate?new Response(null,{status:429,headers:{'retry-after':'60'}}):picture())
  vi.stubGlobal('fetch',fetchMock)
  const result=await buildCollectionArchive(rows,options())
  expect(fetchMock.mock.calls.map(([input])=>target(input))).toEqual([ok,rate])
  expect(result).toMatchObject({saved:1,failed:1,skipped:4,imageRateLimited:true})
  const {zip,report,names}=await inspect(result.blob)
  expect(report).toMatchObject({savedAssets:1,skippedAssets:4,imageRateLimited:true})
  expect(report.failures).toHaveLength(1)
  expect(report.failures[0]).toContain('HTTP 429')
  expect(report.skipped).toHaveLength(4)
  expect(report.skipped.every((detail:string)=>detail.includes('Not requested after an earlier HTTP 429'))).toBe(true)
  expect(names.filter((name:string)=>name.endsWith('.png'))).toEqual(['001/image-001.png'])
  expect(await zip.file('001/image-001.png')!.async('uint8array')).toEqual(png)
  const html=await zip.file('index.html')!.async('string')
  expect(html).toContain('id="entry-2" tabindex="-1" data-failed="true"')
  expect(html).toContain('Not attempted: 3')
  expect(html).toContain('Only entries with failures or unattempted files')
  expect(html).not.toContain('src="./002/image-')
  // Only a fresh, explicitly requested export can try the images again.
  fetchMock.mockClear();fetchMock.mockImplementation(async()=>picture())
  const retry=await buildCollectionArchive(rows,options())
  expect(retry).toMatchObject({saved:6,failed:0,skipped:0,imageRateLimited:false})
  expect(fetchMock).toHaveBeenCalledTimes(6)
})
it('does not re-request an explicitly denied exact original across rows; unrelated images still save',async()=>{
  const first=row(1,[deny401,deny403,ok])
  const next=row(2,[{url:image('preview'),downloadUrl:deny401},deny403,other])
  const fetchMock=vi.fn(async(input:RequestInfo|URL)=>{
    const source=target(input)
    return source===deny401?new Response(null,{status:401}):source===deny403?new Response(null,{status:403}):picture()
  })
  vi.stubGlobal('fetch',fetchMock)
  const result=await buildCollectionArchive([first,next],options())
  expect(fetchMock.mock.calls.map(([input])=>target(input))).toEqual([deny401,deny403,ok,other])
  expect(result).toMatchObject({saved:2,failed:2,skipped:2,imageRateLimited:false})
  const {names,report,zip}=await inspect(result.blob)
  expect(names.filter((name:string)=>name.endsWith('.png'))).toEqual(['001/image-003.png','002/image-003.png'])
  expect(report.failures).toHaveLength(2)
  expect(report.skipped).toEqual([
    expect.stringContaining('Same image URL was already denied; not requested again (HTTP 401)'),
    expect.stringContaining('Same image URL was already denied; not requested again (HTTP 403)'),
  ])
  const html=await zip.file('index.html')!.async('string')
  expect(html).toContain('id="entry-2" tabindex="-1" data-failed="true"')
  expect(html).toContain('Not attempted: 2')
})
