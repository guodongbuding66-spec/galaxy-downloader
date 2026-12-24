import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { LOCAL_ENGINE_REQUIRED_VERSION } from '@/lib/local-engine'

const job = { images: ['https://fixture.invalid/synthetic.png'], title: 'fixture' }
const status = () => Response.json({ok: true, imageDownloads: true, version: LOCAL_ENGINE_REQUIRED_VERSION})
const accepted = () => Response.json({accepted: true}, {status: 202})

beforeEach(() => {
  vi.resetModules()
  vi.stubGlobal('window', { setTimeout, clearTimeout })
})
afterEach(() => vi.unstubAllGlobals())

describe('local image handoff at-most-once admission', () => {
  it('does not replay a mutating POST if an accepted submission loses its acknowledgment', async () => {
    const sent: string[]=[]
    const fetchMock=vi.fn(async (input: RequestInfo|URL, init?: RequestInit) => {
      const url=String(input)
      if(url.endsWith('/status')) return status()
      expect(init?.method).toBe('POST')
      sent.push(url)
      if(sent.length===1) throw new TypeError('synthetic lost reply after admission')
      return accepted()
    })
    vi.stubGlobal('fetch',fetchMock)
    const {submitLocalImageDownload}=await import('@/lib/local-image-engine')
    const result=await submitLocalImageDownload(job)
    expect(sent).toHaveLength(1)
    expect(result).toMatchObject({outcome:'unknown',available:true,accepted:false,busy:false})
  })
  it('still permits read-only GET fallback then submits exactly once to the confirmed hostname',async()=>{
    const fetchMock=vi.fn()
      .mockRejectedValueOnce(new TypeError('synthetic unreachable hostname'))
      .mockResolvedValueOnce(status())
      .mockResolvedValueOnce(accepted())
    vi.stubGlobal('fetch',fetchMock)
    const {submitLocalImageDownload}=await import('@/lib/local-image-engine')
    const result=await submitLocalImageDownload(job)
    expect(result.outcome).toBe('accepted')
    expect(fetchMock.mock.calls.map(call=>call[0])).toEqual([
      'http://localhost:17837/status','http://127.0.0.1:17837/status',
      'http://127.0.0.1:17837/download-images',
    ])
  })
  it('keeps a never-connected local engine eligible for ordinary web fallback',async()=>{
    const fetchMock=vi.fn(async (_input: RequestInfo|URL)=>{throw new TypeError('offline')})
    vi.stubGlobal('fetch',fetchMock)
    const {submitLocalImageDownload}=await import('@/lib/local-image-engine')
    expect(await submitLocalImageDownload(job)).toMatchObject({outcome:'unavailable',available:false})
    expect(fetchMock).toHaveBeenCalledTimes(2)
    expect(fetchMock.mock.calls.every(call=>String(call[0]).endsWith('/status'))).toBe(true)
  })
  it.each([401,403,429,409,400,500,408])('does not fallback after local POST HTTP %s',async(code)=>{
    const fetchMock=vi.fn().mockResolvedValueOnce(status()).mockResolvedValueOnce(Response.json({message:'synthetic refusal'},{status:code}))
    vi.stubGlobal('fetch',fetchMock)
    const {submitLocalImageDownload}=await import('@/lib/local-image-engine')
    const result=await submitLocalImageDownload(job)
    expect(result).toMatchObject({available:true,accepted:false,status:code,
      outcome:code===409?'busy':code>=500||code===408?'unknown':'rejected'})
    expect(fetchMock).toHaveBeenCalledTimes(2)
  })
  it('does not treat an invalid 2xx acknowledgment as a safe web fallback',async()=>{
    vi.stubGlobal('fetch',vi.fn().mockResolvedValueOnce(status()).mockResolvedValueOnce(new Response('not an ack')))
    const {submitLocalImageDownload}=await import('@/lib/local-image-engine')
    expect(await submitLocalImageDownload(job)).toMatchObject({outcome:'unknown',available:true,accepted:false})
  })
  it.each([401,403,429])('stops if GET probe explicitly refused access HTTP %s',async(code)=>{
    const fetchMock=vi.fn().mockResolvedValueOnce(new Response(null,{status:code}))
    vi.stubGlobal('fetch',fetchMock)
    const {submitLocalImageDownload}=await import('@/lib/local-image-engine')
    expect(await submitLocalImageDownload(job)).toMatchObject({outcome:'rejected',available:true,accepted:false,status:code})
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })
})
it('shares the mutating ACK slot across image, ZIP and CBZ controls without replaying offline fallback during an ambiguous pending admission', async()=>{
  let heldResolve!: (response: Response)=>void
  let startedResolve!: ()=>void
  const held=new Promise<Response>(resolve=>{heldResolve=resolve})
  const started=new Promise<void>(resolve=>{startedResolve=resolve})
  let posts=0
  let offline=false
  const f=vi.fn(async(input:RequestInfo|URL,init?:RequestInit)=>{
    if(String(input).endsWith('/status')){
      if(offline)throw new TypeError('offline fixture')
      return status()
    }
    expect(init?.method).toBe('POST')
    posts++
    if(posts===1){startedResolve();return held}
    return accepted()
  })
  vi.stubGlobal('fetch',f)
  const {submitLocalImageDownload,canUseWebImageFallback}=await import('@/lib/local-image-engine')
  const first=submitLocalImageDownload({...job,package:true,archiveFormat:'zip'})
  await started
  const other=await submitLocalImageDownload({...job,package:true,archiveFormat:'cbz'})
  expect(other.outcome).toBe('busy')
  expect(canUseWebImageFallback(other)).toBe(false)
  expect(posts).toBe(1)
  offline=true
  const offlineResult=await submitLocalImageDownload(job)
  expect(canUseWebImageFallback(offlineResult)).toBe(false)
  expect(posts).toBe(1)
  heldResolve(accepted())
  expect((await first).outcome).toBe('accepted')
  expect(canUseWebImageFallback(await submitLocalImageDownload(job))).toBe(true)
  offline=false
  const deliberateLater=await submitLocalImageDownload({...job,package:true,archiveFormat:'cbz'})
  expect(deliberateLater.outcome).toBe('accepted')
  expect(posts).toBe(2)
})
it('claims the admission before a slow GET, blocks every overlapping action, and releases after lost ACK',async()=>{
  let releaseProbe!: (value:Response)=>void
  let readyResolve!:()=>void
  const ready=new Promise<void>(r=>{readyResolve=r})
  let postStartedResolve!:()=>void
  const postStarted=new Promise<void>(r=>{postStartedResolve=r})
  let rejectPost!:(error:Error)=>void
  const waitingPost=new Promise<Response>((_,reject)=>{rejectPost=reject})
  let probes=0
  let posts=0
  let immediate=false
  vi.stubGlobal('fetch',vi.fn(async(input:RequestInfo|URL)=>{
    if(String(input).endsWith('/status')){
      probes++
      if(immediate)return status()
      return new Promise<Response>(resolve=>{releaseProbe=resolve;readyResolve()})
    }
    posts++
    if(posts===1){postStartedResolve();return waitingPost}
    return accepted()
  }))
  const {submitLocalImageDownload,canUseWebImageFallback}=await import('@/lib/local-image-engine')
  const a=submitLocalImageDownload(job)
  await ready
  expect((await submitLocalImageDownload({...job,package:true,archiveFormat:'cbz'})).outcome).toBe('busy')
  expect(probes).toBe(1)
  expect(posts).toBe(0)
  releaseProbe(status())
  await postStarted
  expect((await submitLocalImageDownload(job)).outcome).toBe('busy')
  expect(posts).toBe(1)
  rejectPost(new TypeError('lost acknowledgement'))
  const lost=await a
  expect(lost.outcome).toBe('unknown');expect(canUseWebImageFallback(lost)).toBe(false)
  immediate=true
  expect((await submitLocalImageDownload(job)).outcome).toBe('accepted')
  expect(posts).toBe(2)
})
