import {createHash} from 'node:crypto'
import JSZip from 'jszip'
import {collectionLabels} from '../src/lib/collection-labels'
import {afterEach, expect, it, vi} from 'vitest'
import {buildCollectionArchive} from '../src/lib/collection-archive-builder'
import type {ContentData} from '../src/lib/content-collection'

const options = () => ({task:new AbortController(),copy:collectionLabels.en,setMessage:vi.fn(),subtitles:true,media:false})
afterEach(() => vi.unstubAllGlobals())
it('writes the original reports and subtitle formats and records failed rows without discarding successful ones',async()=>{
  const request=vi.fn(async()=>new Response('WEBVTT\n\n00:00:00.000 --> 00:00:01.000\nFixture sentence.\n'))
  vi.stubGlobal('fetch',request)
  const fixture={title:'Fixture',platform:'other',textContent:'Synthetic text',subtitles:[{url:'https://fixture.invalid/caption.vtt',language:'en'}]} as ContentData
  const result=await buildCollectionArchive([{url:'https://fixture.invalid/post',data:fixture},{url:'https://fixture.invalid/missing',error:'missing'}],options())
  expect(request).toHaveBeenCalledTimes(1)
  const zip=await JSZip.loadAsync(await result.blob.arrayBuffer())
  expect(await zip.file('001/caption.txt')?.async('text')).toBe('Synthetic text')
  for (const ext of ['srt','vtt','txt']) expect(await zip.file('001/subtitle-01-en.'+ext)?.async('text')).toContain('Fixture sentence.')
  for (const file of ['collection.csv','collection.xlsx','001/metadata.json']) expect(zip.file(file)).not.toBeNull()
  expect(JSON.parse(await zip.file('archive-report.json')!.async('text'))).toMatchObject({savedAssets:3,savedSubtitleTracks:1,failures:['https://fixture.invalid/missing: missing']})
  expect([result.saved,result.failed]).toEqual([3,1])
  const manifest=JSON.parse(await zip.file('integrity.json')!.async('string'))
  expect(manifest.files.map((file:{path:string})=>file.path)).toEqual(Object.values(zip.files).filter(file=>!file.dir&&!['integrity.json','SHA256SUMS'].includes(file.name)).map(file=>file.name).sort())
  for(const item of manifest.files) {
    const actual=await zip.file(item.path)!.async('uint8array')
    expect(item.bytes).toBe(actual.byteLength)
    expect(item.sha256).toBe(createHash('sha256').update(actual).digest('hex'))
  }
})
it('never emits a completed archive for a cancelled request',async()=>{
 const opt=options();opt.task.abort()
 await expect(buildCollectionArchive([],opt)).rejects.toMatchObject({name:'AbortError'})
})
