import { describe, expect, it, vi, afterEach } from 'vitest'
import { readFileSync, writeFileSync } from 'node:fs'
import { createHash } from 'node:crypto'
import { IncompleteMediaError } from '../src/lib/whole-media-response'
import { createStreamingDownloadResponse } from '../src/components/hls-browser-download-panel'
const tick=()=>new Promise<void>(r=>setTimeout(r,1))
const tsPacket=(index:number)=>{
  const bytes=new Uint8Array(188);bytes[0]=0x47;bytes[3]=0x10;bytes[10]=index;return bytes
}
const N=48
const urls=Array.from({length:N},(_,i)=>'https://owned-fixture.invalid/api/hls-proxy?segment='+i)
function setup({parts=urls.map((_,i)=>tsPacket(i)), failIndex=-1}: {parts?:Uint8Array[],failIndex?:number} = {}) {
  const selected=urls.slice(0,parts.length)
  const requests:number[]=[]
  const completions:number[]=[]
  const networkCancels:number[]=[]
  const abort=new AbortController()
  let releaseFirst!:()=>void
  const first=new Promise<void>(r=>{releaseFirst=r})
  vi.stubGlobal('fetch',async(input:RequestInfo|URL,init?:RequestInit)=>{
    const i=Number(new URL(String(input)).searchParams.get('segment'))
    if(!selected.includes(String(input)))throw Error('unexpected request')
    requests.push(i)
    if(i===0) {
      await new Promise<void>((resolve,reject)=>{
        if(init?.signal?.aborted){networkCancels.push(i);reject(init.signal.reason);return}
        const cancel=()=>{networkCancels.push(i);reject(init?.signal?.reason)}
        init?.signal?.addEventListener('abort',cancel,{once:true})
        first.then(()=>{init?.signal?.removeEventListener('abort',cancel);resolve()})
      })
    }
    init?.signal?.throwIfAborted()
    completions.push(i)
    const part=parts[i];
    return new Response(new Uint8Array(part),{status:200,headers:{'content-type':'video/mp2t','content-length':String(part.byteLength+(i===failIndex?1:0))}})
  })
  const targets=selected.map(url=>({url}))
  const r=createStreamingDownloadResponse({
    targets,resolution:{title:'owned',playlistUrl:'https://owned-fixture.invalid/list',variantCount:0,totalSegments:targets.length,selectedSegments:targets,mapUrl:null,encrypted:false},
    extension:'ts',mimeType:'video/mp2t',signal:abort.signal,onChunkDownloaded:()=>{},onFormatMismatch:()=>{},
  })
  return {r,requests,completions,abort,networkCancels,releaseFirst}
}
afterEach(()=>vi.unstubAllGlobals())
describe('R95 pull-driven ordered compatibility download',()=>{
  it('must not launch all later segments while index0 and consumer are blocked',async()=>{
    const t=setup(),reader=t.r.body!.getReader()
    const consumer=reader.read().catch(()=>undefined)
    try{
      for(let i=0;i<80 && t.completions.length<N-1;i++)await tick()
      console.log(JSON.stringify({case:'slow-first',requested:t.requests.length,completed:t.completions.length,delivered:0,sourceBytes:t.completions.length*188}))
      // The existing eight-request policy implies at most one eight-segment window
      // outstanding, not N-1 buffered chunks behind a stalled first segment.
      expect(t.requests.length).toBe(8);
      expect(t.completions.length).toBe(7)
    }finally{t.abort.abort();t.releaseFirst();await reader.cancel().catch(()=>{});await consumer;await tick()}
  })
  it('consumer cancellation must abort outstanding fetch and stop scheduling',async()=>{
    const t=setup(),reader=t.r.body!.getReader()
    const consumer=reader.read().catch(()=>undefined)
    try{
      for(let i=0;i<30&&t.requests.length<1;i++)await tick()
      const atCancel=t.requests.length;
      expect(atCancel).toBeGreaterThan(0)
      await reader.cancel('owned test cancelled consumer')
      await tick();await tick();await tick()
      console.log(JSON.stringify({case:'consumer-cancel',atCancel,afterCancel:t.requests.length,networkCancels:t.networkCancels,outerAborted:t.abort.signal.aborted}))
      expect(t.networkCancels).toContain(0)
      expect(t.requests.length).toBe(atCancel)
    }finally{t.abort.abort();t.releaseFirst();await consumer;await tick()}
  })
  it('does not fetch before a body consumer reads', async()=>{
    const t=setup()
    try{
      for(let i=0;i<5;i++)await tick()
      expect(t.requests).toEqual([])
    }finally{await t.r.body!.cancel();t.releaseFirst()}
  })
  it('bounds in-flight plus buffered segments behind a slow file sink, then produces the exact original media', async()=>{
    const original=readFileSync(new URL('../fixtures/video-source-real-hls.mpegts',import.meta.url))
    expect(original.byteLength%188).toBe(0)
    const parts=Array.from({length:original.byteLength/188},(_,i)=>new Uint8Array(original.subarray(i*188,(i+1)*188)))
    const t=setup({parts})
    let sinkRelease!:()=>void
    const slowSink=new Promise<void>(r=>{sinkRelease=r})
    const received:Uint8Array[]=[]
    let maximumAhead=0
    const sink=new WritableStream<Uint8Array>({
      async write(bytes){
        received.push(bytes)
        maximumAhead=Math.max(maximumAhead,t.requests.length-received.length)
        if(received.length===1)await slowSink
      },
    },{highWaterMark:1})
    const piping=t.r.body!.pipeTo(sink)
    try{
      for(let i=0;i<80&&t.completions.length<7;i++)await tick()
      expect(t.requests.length).toBe(8)
      t.releaseFirst()
      for(let i=0;i<80&&!received.length;i++)await tick()
      expect(received.length).toBe(1)
      for(let i=0;i<8;i++)await tick()
      expect(t.requests.length-received.length).toBeLessThanOrEqual(8)
      expect(t.requests.length).toBeLessThan(parts.length)
      sinkRelease()
      await piping
      const combined=Buffer.concat(received.map(b=>Buffer.from(b)))
      const digest=createHash('sha256').update(combined).digest('hex')
      expect(combined).toEqual(original)
      expect(digest).toBe('7b0d24ab9327efed387f6aabd58a385e1cd6e790c2059e9a31bb8677f0eab2fb')
      expect(received.length).toBe(parts.length)
      expect(new Set(t.requests).size).toBe(parts.length)
      expect(t.requests.length).toBe(parts.length)
      expect(maximumAhead).toBeLessThanOrEqual(8)
      console.log(JSON.stringify({case:'ordered-real-fixture',resources:parts.length,bytes:combined.length,sha256:digest,maximumAhead}))
      if(process.env.R95_EVIDENCE_OUTPUT)writeFileSync(process.env.R95_EVIDENCE_OUTPUT,combined,{flag:'wx'})
    }finally{sinkRelease();t.releaseFirst();t.abort.abort();await piping.catch(()=>undefined)}
  })
  it('aborts an earlier stalled fetch on any later hard failure, preserving the integrity error',async()=>{
    const t=setup({failIndex:3})
    const reader=t.r.body!.getReader()
    try{
      await expect(reader.read()).rejects.toBeInstanceOf(IncompleteMediaError)
      for(let i=0;i<5;i++)await tick()
      expect(t.networkCancels).toContain(0)
      expect(t.requests.length).toBeLessThanOrEqual(8)
      expect(t.requests).not.toContain(8)
      expect(t.abort.signal.aborted).toBe(false)
    }finally{t.abort.abort();t.releaseFirst();await reader.cancel().catch(()=>undefined)}
  })
  it('propagates outer user cancellation into an in-flight Segment GET',async()=>{
    const t=setup()
    const reader=t.r.body!.getReader()
    const reading=reader.read()
    try{
      for(let i=0;i<20&&!t.requests.length;i++)await tick()
      const before=t.requests.length
      t.abort.abort()
      await expect(reading).rejects.toMatchObject({name:'AbortError'})
      for(let i=0;i<5;i++)await tick()
      expect(t.networkCancels).toContain(0)
      expect(t.requests.length).toBe(before)
    }finally{t.releaseFirst();await reader.cancel().catch(()=>undefined)}
  })
  it('aborts the producer when a streaming disk writer rejects',async()=>{
    const t=setup()
    const diskError=new Error('Owned sink write rejected')
    let written=0
    // The first pending segment is released to invoke the actual pipeTo
    // sink. Stop all further admissions when the sink rejects.
    const saving=t.r.body!.pipeTo(new WritableStream<Uint8Array>({
      write(){written++;throw diskError},
    }))
    t.releaseFirst()
    try{
      await expect(saving).rejects.toBe(diskError)
      const stopped=t.requests.length
      for(let i=0;i<5;i++)await tick()
      expect(written).toBe(1)
      expect(stopped).toBeLessThanOrEqual(8)
      expect(t.requests.length).toBe(stopped)
    }finally{t.abort.abort();await saving.catch(()=>undefined)}
  })

  it('retains Blob fallback and shared AES-128 key decryption in ordered output',async()=>{
    const original=readFileSync(new URL('../fixtures/video-source-real-hls.mpegts',import.meta.url))
    const parts=Array.from({length:original.byteLength/188},(_,i)=>new Uint8Array(original.subarray(i*188,(i+1)*188)))
    const rawKey=new Uint8Array(16).fill(23), iv=new Uint8Array(16).fill(7)
    const secret=await crypto.subtle.importKey('raw',rawKey,'AES-CBC',false,['encrypt'])
    const encrypted=await Promise.all(parts.map(part=>crypto.subtle.encrypt({name:'AES-CBC',iv},secret,part)))
    const keyUrl='https://owned-fixture.invalid/api/hls-proxy?key=owned-test'
    const targets=urls.slice(0,parts.length).map(url=>({url,keyUrl,iv}))
    let keyRequests=0,partRequests=0
    vi.stubGlobal('fetch',async (input:RequestInfo|URL)=>{
      if(String(input)===keyUrl){keyRequests++;return new Response(rawKey)}
      const index=targets.findIndex(t=>t.url===String(input))
      if(index<0)throw new Error('Unexpected synthetic resource')
      partRequests++;return new Response(encrypted[index])
    })
    const abort=new AbortController()
    const response=createStreamingDownloadResponse({
      targets,resolution:{title:'owned',playlistUrl:'https://owned-fixture.invalid/list',variantCount:0,totalSegments:targets.length,selectedSegments:targets,mapUrl:null,encrypted:true},
      extension:'ts',mimeType:'video/mp2t',signal:abort.signal,onChunkDownloaded:()=>{},onFormatMismatch:()=>{},
    })
    try{
      const blob=await response.blob()
      expect(blob.type).toBe('video/mp2t')
      expect(Buffer.from(await blob.arrayBuffer())).toEqual(original)
      expect(keyRequests).toBe(1)
      expect(partRequests).toBe(parts.length)
      console.log(JSON.stringify({case:'blob-AES128',resources:partRequests,keyRequests,bytes:blob.size}))
    }finally{abort.abort()}
  })

})
