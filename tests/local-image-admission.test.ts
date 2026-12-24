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
