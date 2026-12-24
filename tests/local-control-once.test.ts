import {afterEach,describe,expect,it,vi} from 'vitest'
import {
  cancelLocalEngineBridgeJob, cancelLocalEngineQueuedJob, discardLocalEngineResumeJob,
  getLocalEngineBridgeStatus, localizeLocalEngineSubmissionMessage, openLocalEngineDownloadFolder,
  pauseLocalEngineBridgeJob, resumeLocalEngineBridgeJob, submitLocalEngineBridgeJob,
} from '../src/lib/local-engine-bridge'

const cases: [string,()=> Promise<unknown>][] = [
  ['/download',()=>submitLocalEngineBridgeJob({sourceUrl:'https://example.invalid/synthetic.png'})],
  ['/cancel', cancelLocalEngineBridgeJob],
  ['/queue/cancel',()=>cancelLocalEngineQueuedJob('queue123')],
  ['/pause',pauseLocalEngineBridgeJob],
  ['/resume',()=>resumeLocalEngineBridgeJob('pause123')],
  ['/resume/discard',()=>discardLocalEngineResumeJob('pause123')],
  ['/open-folder',openLocalEngineDownloadFolder],
]

afterEach(()=>vi.unstubAllGlobals())

describe('mutating local controls never replay a lost response',()=>{
  it.each(cases)('only sends one %s POST even if the first action already took effect',async (endpoint,action)=>{
    vi.stubGlobal('window',{setTimeout,clearTimeout})
    const writes:{path:string,redirect?:RequestRedirect}[]=[]
    vi.stubGlobal('fetch',async(raw:string,init:RequestInit)=>{
      const path=new URL(raw).pathname
      if(path==='/status')return Response.json({ok:true,version:'0.15.2',bridgeProtocol:5,batchDownloadReady:true,busy:endpoint==='/pause',canPause:true})
      writes.push({path,redirect:init.redirect})
      throw new TypeError('lost response')
    })
    await getLocalEngineBridgeStatus()
    const error=await action().then(()=>null,e=>e)
    expect(writes.map(x=>x.path)).toEqual([endpoint])
    expect(writes[0].redirect).toBe('error')
    expect(error).toMatchObject({code:'CONTROL_RECEIPT_UNKNOWN'})
  })

  it('explains indeterminate controls in all six languages',()=>{
    const labels=['en','zh','zh-tw','ja','es','ru'].map(locale=>localizeLocalEngineSubmissionMessage('CONTROL_RECEIPT_UNKNOWN','fallback',locale))
    expect(labels).not.toContain('fallback')
    expect(new Set(labels).size).toBe(6)
  })
})
