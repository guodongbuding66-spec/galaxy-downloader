import {afterEach,expect,it,vi} from 'vitest'
import JSZip from 'jszip'
import {packImageOutputs} from '../src/lib/local-image-zip'
afterEach(()=>vi.unstubAllGlobals())
it('pre-cancelled jobs do not allocate any reader',async()=>{
  const ctor=vi.fn()
  vi.stubGlobal('FileReader',ctor)
  const c=new AbortController();c.abort()
  await expect(packImageOutputs([{name:'a.png',blob:new Blob(['test'])}],c.signal,()=>{})).rejects.toMatchObject({name:'AbortError'})
  expect(ctor).not.toHaveBeenCalled()
})
it('stops active blob reading, never reads another image and can retry identical completed outputs',async()=>{
  let began!:()=>void
  const reading=new Promise<void>(r=>{began=r})
  let aborts=0,reads=0
  class Pending {abort(){aborts++}readAsArrayBuffer(){reads++;began()}}
  vi.stubGlobal('FileReader',Pending)
  const c=new AbortController(),p=vi.fn()
  const entries=[{name:'a.bmp',blob:new Blob(['a'])},{name:'b.bmp',blob:new Blob(['b'])}]
  const first=packImageOutputs(entries,c.signal,p);await reading;c.abort()
  await expect(first).rejects.toMatchObject({name:'AbortError'})
  expect(reads).toBe(1);expect(aborts).toBe(1);expect(p).not.toHaveBeenCalled()
  class Ready {
    result?:ArrayBuffer
    onload?:()=>void
    async readAsArrayBuffer(blob:Blob){this.result=await blob.arrayBuffer();this.onload?.()}
  }
  vi.stubGlobal('FileReader',Ready)
  const samples:number[]=[]
  const zip=await packImageOutputs(entries,new AbortController().signal,n=>samples.push(n))
  expect(samples.at(-1)).toBe(100)
  const decoded=await JSZip.loadAsync(await zip.arrayBuffer(),{checkCRC32:true})
  expect(Object.keys(decoded.files)).toEqual(['a.bmp','b.bmp'])
  expect(await decoded.file('b.bmp')!.async('text')).toBe('b')
})
it('reports an asynchronous reader failure without trying the next file or producing a ZIP',async()=>{
  let reads=0
  class Fails {error=new Error('read failed');onerror?:()=>void;readAsArrayBuffer(){reads++;queueMicrotask(()=>this.onerror?.())}}
  vi.stubGlobal('FileReader',Fails)
  await expect(packImageOutputs([{name:'a.bmp',blob:new Blob()},{name:'b.bmp',blob:new Blob()}],new AbortController().signal,()=>{})).rejects.toThrow('read failed')
  expect(reads).toBe(1)
})
