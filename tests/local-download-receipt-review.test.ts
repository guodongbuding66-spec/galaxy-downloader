import {afterEach, describe, expect, it, vi} from 'vitest'
import {claimLocalDownloadReview, clearLocalDownloadReview, LOCAL_DOWNLOAD_REVIEW_KEY, readLocalDownloadReview} from '@/lib/local-download-receipt-review'
import {isDefiniteLocalDownloadRejection, readBoundedLocalDownloadReceipt, submitLocalEngineBridgeJob} from '@/lib/local-engine-bridge'

const a='a'.repeat(32), b='b'.repeat(32)
function storage() {
  const rows = new Map<string,string>()
  return { getItem:(key:string)=>rows.get(key)??null, setItem:(key:string,value:string)=>{rows.set(key,value)},removeItem:(key:string)=>{rows.delete(key)} }
}
afterEach(()=>vi.unstubAllGlobals())

describe('opaque same-tab local download acknowledgement review',()=>{
  it('claims one pending marker, survives remount/read, and only clears the matching ticket',()=>{
    const s=storage()
    expect(readLocalDownloadReview(s)).toEqual({kind:'ready'})
    expect(claimLocalDownloadReview(s,a)).toEqual({kind:'claimed',ticket:a})
    expect(s.getItem(LOCAL_DOWNLOAD_REVIEW_KEY)).toBe(a)
    expect(readLocalDownloadReview(s)).toEqual({kind:'review',ticket:a})
    expect(claimLocalDownloadReview(s,b)).toEqual({kind:'review',ticket:a})
    expect(clearLocalDownloadReview(s,b)).toEqual({kind:'review',ticket:a})
    expect(clearLocalDownloadReview(s,a)).toEqual({kind:'ready'})
    expect(claimLocalDownloadReview(s,b)).toEqual({kind:'claimed',ticket:b})
    expect(clearLocalDownloadReview(s,a)).toEqual({kind:'review',ticket:b})
  })
  it('fails closed on missing storage, rejected writes, no-op storage, and silent failed removal',()=>{
    expect(readLocalDownloadReview(null)).toEqual({kind:'unavailable'})
    const s=storage()
    expect(claimLocalDownloadReview({...s,setItem(){throw new Error('denied')}},a)).toEqual({kind:'unavailable'})
    expect(claimLocalDownloadReview({...s,setItem(){}},a)).toEqual({kind:'unavailable'})
    expect(claimLocalDownloadReview(s,'https://private.invalid/?token=secret')).toEqual({kind:'unavailable'})
    expect(claimLocalDownloadReview(s,a)).toEqual({kind:'claimed',ticket:a})
    expect(clearLocalDownloadReview({...s,removeItem(){}},a)).toEqual({kind:'unavailable'})
    expect(s.getItem(LOCAL_DOWNLOAD_REVIEW_KEY)).toBe(a)
  })
})

describe('single local job explicit acceptance and refusal receipts',()=>{
  function bridge(reply:()=>Response|Promise<Response>,connected=true) {
    vi.stubGlobal('window',{setTimeout,clearTimeout})
    const writes:string[]=[]
    vi.stubGlobal('fetch',async(raw:string,init:RequestInit)=>{
      const path=new URL(raw).pathname
      if(path==='/status')return Response.json(connected ? {ok:true,version:'1.7.0',bridgeProtocol:5} : {ok:false})
      writes.push(path)
      expect(init.redirect).toBe('error')
      return await reply()
    })
    return writes
  }
  const job={sourceUrl:'https://example.invalid/owned'}
  it.each([undefined,'ACCEPTED','QUEUED'])('preserves explicit current/legacy success %s',async code=>{
    const writes=bridge(()=>Response.json({ok:true,accepted:true,code,message:'accepted'},{status:202}))
    expect(await submitLocalEngineBridgeJob(job)).toBe('accepted')
    expect(writes).toEqual(['/download'])
  })
  it.each([[400,'BAD_REQUEST'],[403,'ORIGIN_NOT_ALLOWED'],[409,'QUEUE_FULL'],[409,'ENGINE_BUSY'],[503,'ENGINE_SHUTTING_DOWN']] as const)(
    'allows retry only after definite refusal %s %s',async(status,code)=>{
      const writes=bridge(()=>Response.json({ok:false,accepted:false,code},{status}))
      const error=await submitLocalEngineBridgeJob(job).then(()=>null,e=>e)
      expect(isDefiniteLocalDownloadRejection(error)).toBe(true)
      expect(writes).toEqual(['/download'])
    })
  it.each([
    [202,{ok:true}], [202,{ok:true,accepted:false}], [202,{ok:true,accepted:true,code:'QUEUE_FULL'}],
    [409,{ok:false}], [409,{ok:true,accepted:true,code:'ENGINE_BUSY'}],
    [504,{ok:false,accepted:false,code:'ENGINE_HANDOFF_TIMEOUT'}],
    [500,{ok:false,accepted:false,code:'INTERNAL_ERROR'}]
  ] as const)('does not infer a safe receipt from ambiguous response %s',async(status,payload)=>{
    const writes=bridge(()=>Response.json(payload,{status}))
    const error=await submitLocalEngineBridgeJob(job).then(()=>null,e=>e)
    expect(error).toMatchObject({code:'CONTROL_RECEIPT_UNKNOWN'})
    expect(isDefiniteLocalDownloadRejection(error)).toBe(false)
    expect(writes).toEqual(['/download'])
  })
  it('marks preflight failure as definitely not dispatched',async()=>{
    const writes=bridge(()=>Response.json({ok:true,accepted:true}),false)
    const error=await submitLocalEngineBridgeJob(job).then(()=>null,e=>e)
    expect(isDefiniteLocalDownloadRejection(error)).toBe(true)
    expect(writes).toEqual([])
  })
  it('bounds a header-only stalled receipt, cancels its reader and reports no acceptance',async()=>{
    let cancelled=false
    const stream=new ReadableStream({cancel(){cancelled=true}})
    expect(await readBoundedLocalDownloadReceipt(new Response(stream),20)).toBeNull()
    expect(cancelled).toBe(true)
    expect(await readBoundedLocalDownloadReceipt(new Response('x'.repeat(32769)),20)).toBeNull()
  })
})
