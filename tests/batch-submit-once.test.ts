import {afterEach, describe, expect, it, vi} from 'vitest'
import {normalizeLocalEngineBatchSubmissionResult, submitLocalEngineBatchInput} from '../src/lib/local-engine-bridge'

const request = {input:'https://example.invalid/static.png'}
const health = () => Response.json({ok:true,version:'0.15.2',bridgeProtocol:5,batchDownloadReady:true})
const receipt = {ok:true,code:'BATCH_ACCEPTED',format:'txt',inputCount:1,inputIssueCount:0,attemptedCount:1,acceptedCount:1,rejectedCount:0,startedCount:1,queuedCount:0,remainingCount:0,issues:[],outcomes:[{row:1,accepted:true,status:202,code:'ACCEPTED'}]}

afterEach(()=>vi.unstubAllGlobals())

describe('non-idempotent batch submission', () => {
  it('may switch addresses during GET negotiation but sends only one POST to the working address, even after its reply is lost', async () => {
    vi.stubGlobal('window', {setTimeout,clearTimeout})
    const reads: string[] = [], writes: string[] = []
    vi.stubGlobal('fetch', vi.fn(async (url:string, opts:RequestInit) => {
      if (url.endsWith('/status')) {
        reads.push(url)
        if (reads.length === 1) throw Error('unavailable probe')
        return health()
      }
      writes.push(url)
      expect(opts.redirect).toBe('error')
      expect(opts.method).toBe('POST')
      throw Error('reply lost after queue admission')
    }))
    await expect(submitLocalEngineBatchInput(request)).rejects.toMatchObject({code:'BATCH_RECEIPT_UNKNOWN'})
    expect(reads).toHaveLength(2)
    expect(writes).toEqual([reads[1].replace('/status','/batch/download')])
  })

  it.each([200,202,500,502])('does not turn an incomplete %s receipt into a reason to resend', async status => {
    vi.stubGlobal('window', {setTimeout,clearTimeout})
    const posts: string[] = []
    vi.stubGlobal('fetch', async (url:string) => {
      if (url.endsWith('/status')) return health()
      posts.push(url)
      return Response.json({ok:false,code:'BATCH_CONTROL_FAILED'}, {status})
    })
    await expect(submitLocalEngineBatchInput(request)).rejects.toMatchObject({code:'BATCH_RECEIPT_UNKNOWN'})
    expect(posts).toHaveLength(1)
  })

  it('returns a complete accepted receipt and preserves the exact submitted payload', async () => {
    vi.stubGlobal('window', {setTimeout,clearTimeout})
    const posts: object[] = []
    vi.stubGlobal('fetch', async (url:string,opts:RequestInit) => {
      if (url.endsWith('/status')) return health()
      posts.push(JSON.parse(String(opts.body)))
      return Response.json(receipt,{status:202})
    })
    expect(await submitLocalEngineBatchInput(request)).toMatchObject({code:'BATCH_ACCEPTED',acceptedCount:1})
    expect(posts).toEqual([{input:request.input,format:'auto',options:{}}])
  })
})

describe('lossless receipt bounds', () => {
  it.each([1.9, true, '1', null])('rejects an ambiguous row number instead of displaying it as a different row (%j)', row => {
    expect(normalizeLocalEngineBatchSubmissionResult({...receipt,outcomes:[{...receipt.outcomes[0],row}]},202)).toBeNull()
  })
  it('rejects a truncated issue array instead of exporting a partial set as complete', () => {
    const issues=Array.from({length:2001},(_,i)=>({row:i,code:'INVALID_URL',message:'bad URL'}))
    expect(normalizeLocalEngineBatchSubmissionResult({...receipt,inputIssueCount:2000,issues},202)).toBeNull()
  })
})

describe('coherent admission receipt', () => {
  const yes = {row:1,accepted:true,status:202,code:'ACCEPTED'}
  const good = {...receipt,inputCount:2,attemptedCount:2,acceptedCount:2,startedCount:2,outcomes:[yes,{...yes,row:2}]}
  it('accepts two real admissions',()=>expect(normalizeLocalEngineBatchSubmissionResult(good,202)).toMatchObject({acceptedCount:2}))
  it.each([
    ['same row twice',{...good,outcomes:[yes,yes]},202],
    ['swapped started and queued counts',{...good,startedCount:0,queuedCount:2},202],
    ['wrong HTTP and success flag',{...good,ok:false},400],
    ['contradictory partial status',{...good,code:'BATCH_PARTIAL'},202],
    ['individual accepted outcome claims an error',{...good,outcomes:[{...yes,status:403},{...yes,row:2}]},202],
    ['stop code on accepted outcome',{...good,stoppedCode:'QUEUE_FULL'},202],
  ] as const)('treats %s as unconfirmed and never POSTs again',async(_name,bad,status)=>{
    expect(normalizeLocalEngineBatchSubmissionResult(bad,status)).toBeNull()
    vi.stubGlobal('window',{setTimeout,clearTimeout})
    const posts:string[]=[]
    vi.stubGlobal('fetch',async(url:string)=>{
      if(url.endsWith('/status'))return health()
      posts.push(url);return Response.json(bad,{status})
    })
    await expect(submitLocalEngineBatchInput(request)).rejects.toMatchObject({code:'BATCH_RECEIPT_UNKNOWN'})
    expect(posts).toHaveLength(1)
  })
})
