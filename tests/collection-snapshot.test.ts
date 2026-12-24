import { describe, it, expect } from 'vitest'
import { collectionCsv, COLLECTION_COLUMNS, type ContentData } from '../src/lib/content-collection'
import { compareCollectionSnapshots as compare, parseCollectionSnapshot as parse, readCollectionSnapshot as read, MAX_SNAPSHOT_BYTES } from '../src/lib/collection-snapshot'
import { snapshotCopy } from '../src/lib/collection-snapshot-copy'
const url='https://fixture.invalid/a?sig=A%2Fb'
const data = (title='sample',caption='') => ({platform:'generic',title,textContent:caption,textScope:'body'} as ContentData)
const csv=(title='sample',caption='')=>collectionCsv([{url,data:data(title,caption)}])
const header=COLLECTION_COLUMNS.join(',')
const line=(source:string,status='ok')=>[source,'generic','T','','','',0,'',status,'',''].join(',')
describe('local collection snapshot comparison',()=>{
  it('reads the real exporter with BOM, quotes, commas, CRLF in data, unicode and safe literal prefixes', async()=>{
    const old=await read(new Blob([csv('Total, "Ω"','line 1\r\n中文🎁')]))
    const current=await read(new Blob([csv('=2,200','line 1\n中文🎁')]))
    expect(compare(old,current)).toEqual([{source:url,kind:'changed',statusBefore:'ok',statusAfter:'ok',fields:[
      {field:'title',before:'Total, "Ω"',after:"'=2,200"},{field:'caption',before:'line 1\r\n中文🎁',after:'line 1\n中文🎁'},
    ]}])
  })
  it('includes complete failure, success, omission and new source data, irrespective of row order',()=>{
    const aa=url, b='https://fixture.invalid/b', c='https://fixture.invalid/c', d='https://fixture.invalid/d'
    const one=parse(collectionCsv([{url:aa,data:data()},{url:b,error:'not accessible'},{url:c,data:data()}]))
    const two=parse(collectionCsv([{url:c,data:data()},{url:d,data:data()},{url:b,data:data()}]))
    const result=compare(one,two)
    expect(result.map(row=>[row.source,row.kind])).toEqual([[aa,'beforeOnly'],[b,'changed'],[c,'unchanged'],[d,'afterOnly']])
    expect(result[1]?.fields).toContainEqual({field:'status',before:'failed',after:'ok'})
    expect(result[1]?.fields).toContainEqual({field:'error',before:'not accessible',after:''})
    expect(result[0]?.fields).toHaveLength(10); expect(result[0]?.fields.every(f=>f.after===null)).toBe(true)
    expect(result[3]?.fields.every(f=>f.before===null)).toBe(true)
    expect(result[2]?.fields).toEqual([])
  })
  it('does not strip signed query differences or normalize unicode differences and matches a reordered batch',()=>{
    const a=collectionCsv([{url,data:data('é')},{url:url+'&n=2',data:data()}])
    const b=collectionCsv([{url:url+'&n=2',data:data()},{url,data:data('e\u0301')}])
    expect(compare(parse(a),parse(b)).map(row=>row.kind)).toEqual(['changed','unchanged'])
  })
  it.each(['\r','\n','\r\n'])('supports unquoted CSV and %j record separators',sep=>{
    expect(parse(header+sep+line(url)+sep).get(url)?.[8]).toBe('ok')
  })
  it.each(['', 'a,b,c',header+'\n\n',header+'\n"unfinished',header+'\n"x"x',header+'\n'+line(url)+',extra',
    header+'\n'+line(url).replace('generic','bad"quote'),header+'\n'+line(url,'unexpected'),header+'\n'+line('javascript:foo'),
    header+'\n'+line('https://u:p@example.org'),header+'\n'+line('https://'),header+'\n'+line('https://fixture.invalid/space here')])('rejects malformed input %j without producing partial rows',bad=>{
    expect(()=>parse(bad)).toThrow(expect.objectContaining({reason:'format'}))
  })
  it('rejects ambiguous sources, over-limit rows, oversized blobs before any reads, and invalid UTF-8',async()=>{
    expect(()=>parse([header,line(url),line(url)].join('\n'))).toThrow(expect.objectContaining({reason:'duplicate'}))
    const batch=Array.from({length:20},(_,i)=>line(url+'&i='+i))
    expect(parse([header,...batch].join('\n')).size).toBe(20)
    expect(()=>parse([header,...batch,line(url)].join('\n'))).toThrow(expect.objectContaining({reason:'format'}))
    let reads=0
    await expect(read({size:MAX_SNAPSHOT_BYTES+1,arrayBuffer(){reads++;throw Error()}} as unknown as Blob)).rejects.toMatchObject({reason:'size'})
    expect(reads).toBe(0)
    await expect(read(new Blob([new Uint8Array([0xff,0xfe])]))).rejects.toMatchObject({reason:'format'})
    await expect(read({size:100,arrayBuffer:async()=>new ArrayBuffer(0)} as Blob)).rejects.toMatchObject({reason:'read'})
  })
  it('handles headers only, long duplicate quotes and 4MiB values without recursion or loss',async()=>{
    expect(compare(parse(header),parse(header))).toEqual([])
    const quoted='a"b'.repeat(60000)
    expect(parse(csv('x',quoted)).get(url)?.[5]).toBe(quoted)
    const pad = MAX_SNAPSHOT_BYTES-new Blob([csv('t')]).size
    const exact=csv('t','a'.repeat(pad))
    expect(new Blob([exact]).size).toBe(MAX_SNAPSHOT_BYTES)
    expect((await read(new Blob([exact]))).get(url)?.[5]?.length).toBe(pad)
  })
  it('keeps all six comparison interfaces localized',()=>{
    expect(Object.values(snapshotCopy)).toHaveLength(6)
    for (const item of Object.values(snapshotCopy)){expect(item.labels).toHaveLength(11);expect(item.scope).toBeTruthy()}
  })
})
