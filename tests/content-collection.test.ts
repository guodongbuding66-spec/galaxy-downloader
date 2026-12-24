import { describe, expect, it } from 'vitest'
import { collectionAssetUrl, collectionCsv, imageSources, parseCollectionLinks, readArchiveAsset, type ContentData } from '../src/lib/content-collection'
import { parseCues, serializeCues } from '../src/lib/subtitle-export'
describe('content collection',()=>{
 it('deduplicates shared links and rejects embedded credentials',()=>expect(parseCollectionLinks('https://example.com/a https://example.com/a#b https://u:p@example.com/a')).toEqual(['https://example.com/a']))
 it('escapes spreadsheet formula injection',()=>expect(collectionCsv([{url:'=1+1',error:'"bad"'}])).toContain('"\'=1+1"'))
 it('bounds streamed bytes',async()=>{await expect(readArchiveAsset(new Response(new Uint8Array([1,2])),1)).rejects.toThrow();expect(await readArchiveAsset(new Response(new Uint8Array([1,2])),2)).toEqual(new Uint8Array([1,2]))})
 it('converts SRT/VTT and text',()=>{const cues=parseCues('WEBVTT\n\n00:01.000 --> 00:02.500 align:start\n你好\n\n');expect(serializeCues(cues,'srt')).toContain('00:00:01,000 --> 00:00:02,500');expect(serializeCues(cues,'txt')).toBe('你好\n')})
})

import { collectionWorksheetXml } from '../src/lib/collection-xlsx'
it('writes inline text cells, escapes XML, and avoids formula cells',()=>{const sheet=collectionWorksheetXml([{url:'=1+1',error:'<error>&'}]);expect(sheet).toContain('t="inlineStr"');expect(sheet).toContain('&lt;error&gt;&amp;');expect(sheet).not.toContain('<f>')})

it('preserves signed source URLs, accepts only known relative relays and rejects credentialed links',()=>{
 const signed='https://img.xhscdn.com/image?sign=a%2Fb'
 expect(collectionAssetUrl(signed)).toBe(signed)
 expect(collectionAssetUrl('/api/proxy-image?url=abc')).toBe('/api/proxy-image?url=abc')
 for(const value of ['//example.com/image','/api/status','/\\example.com/image','https://u:p@example.com/a','javascript:alert(1)'])expect(collectionAssetUrl(value)).toBeNull()
})
it('prefers valid gallery originals and does not add a resized cover duplicate',()=>{
 const data={images:[{url:'https://example.com/preview',downloadUrl:'https://example.com/original?sig=1'},{url:'https://example.com/second',downloadUrl:'javascript:bad'}],cover:'https://example.com/cover'} as ContentData
 expect(imageSources(data)).toEqual(['https://example.com/original?sig=1','https://example.com/second'])
 expect(imageSources({...data,images:[]})).toEqual(['https://example.com/cover'])
})

it('provides stable localizable validation categories',()=>{
 const urls=Array.from({length:21},(_,i)=>'https://fixture.invalid/'+i).join('\n')
 expect(()=>parseCollectionLinks(urls)).toThrow(expect.objectContaining({reason:'count'}))
 expect(()=>parseCollectionLinks('x'.repeat(100_001))).toThrow(expect.objectContaining({reason:'length'}))
})
