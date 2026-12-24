import {createHash} from 'node:crypto'
import JSZip from 'jszip'
import {expect,it,vi} from 'vitest'
import {packCollectionZip} from '@/lib/collection-zip-finalize'

it('packs real multi-file ZIP with stable progress and exact byte identity',async()=>{
  const zip=new JSZip(); const bytes=Uint8Array.from({length:2*1024*1024},(_,i)=>i%251)
  zip.file('a.bin',bytes);zip.file('folder/文.txt','hello');zip.file('empty','')
  const progress:number[]=[]
  const blob=await packCollectionZip(zip,new AbortController().signal,n=>progress.push(n))
  expect(blob.type).toBe('application/zip');expect(progress.at(-1)).toBe(100)
  expect(progress).toEqual([...new Set(progress)].sort((a,b)=>a-b))
  const unpacked=await JSZip.loadAsync(await blob.arrayBuffer(),{checkCRC32:true})
  expect(await unpacked.file('folder/文.txt')?.async('string')).toBe('hello')
  expect(await unpacked.file('empty')?.async('string')).toBe('')
  expect(createHash('sha256').update(await unpacked.file('a.bin')!.async('uint8array')).digest('hex')).toBe(createHash('sha256').update(bytes).digest('hex'))
})
it('stops real JSZip data flow mid-pack and retry produces a complete archive',async()=>{
  const bytes=new Uint8Array(8*1024*1024);const task=new AbortController();const original=new JSZip();original.file('sample.bin',bytes)
  const generate=original.generateInternalStream.bind(original);let chunks=0
  vi.spyOn(original,'generateInternalStream').mockImplementation(options=>{
    const stream=generate(options);stream.on('data',()=>{chunks++});return stream
  })
  const updates:number[]=[]
  await expect(packCollectionZip(original,task.signal,p=>{updates.push(p);if(p>=2)task.abort()})).rejects.toMatchObject({name:'AbortError'})
  expect(updates.at(-1)).toBeLessThan(100);const count=chunks
  await new Promise(resolve=>setTimeout(resolve,50));expect(chunks).toBe(count)
  const retry=new JSZip();retry.file('sample.bin',bytes)
  const blob=await packCollectionZip(retry,new AbortController().signal,()=>{})
  const unpacked=await JSZip.loadAsync(await blob.arrayBuffer(),{checkCRC32:true})
  expect((await unpacked.file('sample.bin')!.async('uint8array')).byteLength).toBe(bytes.length)
})
it('pre-abort and abort before scheduled JSZip resume never publish a Blob',async()=>{
  const task=new AbortController();task.abort();const zip=new JSZip();zip.file('test','abc');const spy=vi.spyOn(zip,'generateInternalStream')
  await expect(packCollectionZip(zip,task.signal,()=>{})).rejects.toMatchObject({name:'AbortError'});expect(spy).not.toHaveBeenCalled()
  const immediate=new AbortController();const live=new JSZip();live.file('test',new Uint8Array(1024*1024));const updates=vi.fn()
  const promise=packCollectionZip(live,immediate.signal,updates);immediate.abort()
  await expect(promise).rejects.toMatchObject({name:'AbortError'});await new Promise(resolve=>setTimeout(resolve,20));expect(updates).not.toHaveBeenCalled()
})
