import {afterEach,describe,expect,it,vi} from 'vitest'
import {loopbackAddressSpaceHint, type LoopbackRequestInit} from '@/lib/loopback-address-space'
import {getLocalEngineBridgeStatus, submitLocalEngineBridgeJob} from '@/lib/local-engine-bridge'
import {getLocalImageEngineVersion, submitLocalImageDownload} from '@/lib/local-image-engine'
import {getCoverSidecarCapability} from '@/lib/cover-sidecar-capability'
import {getNfoSidecarCapability} from '@/lib/nfo-sidecar-capability'
import {getBilibiliDanmakuFormatCapability} from '@/lib/bilibili-danmaku-capability'

afterEach(()=>vi.unstubAllGlobals())

function emulate(mode:'modern'|'legacy'|'unsupported') {
  const constructs: string[]=[]
  vi.stubGlobal('Request',class {
    readonly targetAddressSpace?: string
    constructor(url:string,init:LoopbackRequestInit) {
      expect(url).toBe('http://127.0.0.1/')
      constructs.push(String(init.targetAddressSpace))
      if(mode==='unsupported')return
      if(mode==='legacy' && init.targetAddressSpace==='loopback')throw new TypeError('old enum')
      this.targetAddressSpace=init.targetAddressSpace
    }
  })
  return constructs
}

describe('loopback-only address hint compatibility',()=>{
  it.each([['modern','loopback'],['legacy','local'],['unsupported',undefined]] as const)(
    'uses the supported hint for %s without making network requests',(mode,expected)=>{
      const constructs=emulate(mode);const fetcher=vi.fn()
      vi.stubGlobal('fetch',fetcher)
      expect(loopbackAddressSpaceHint().targetAddressSpace).toBe(expected)
      expect(constructs).toEqual(mode==='legacy'?['loopback','local']:['loopback'])
      expect(fetcher).not.toHaveBeenCalled()
    })

  it.each([['modern','loopback'],['legacy','local'],['unsupported',undefined]] as const)(
    'all five local bridge consumers use the same %s hint and only loopback endpoints',async(mode,expected)=>{
      emulate(mode);vi.stubGlobal('window',{setTimeout,clearTimeout})
      const calls:{url:URL,init:LoopbackRequestInit}[]=[]
      const fetcher=async(raw:string,init:LoopbackRequestInit)=>{
        calls.push({url:new URL(raw),init})
        return Response.json({ok:true,version:'1.7.0',bridgeProtocol:5,
          coverSidecar:true,nfoSidecar:true,bilibiliDanmakuFormats:['xml','ass','json'],
          imageDownloads:true,mediaDownloads:true,accepted:true})
      }
      vi.stubGlobal('fetch',fetcher)
      expect(await getLocalEngineBridgeStatus()).not.toBeNull()
      expect(await getLocalImageEngineVersion()).toBe('1.7.0')
      expect(await getCoverSidecarCapability()).toBe(true)
      expect(await getNfoSidecarCapability()).toBe(true)
      expect(await getBilibiliDanmakuFormatCapability()).toEqual(['xml','ass','json'])
      expect(calls).toHaveLength(5)
      for(const {url,init} of calls) {
        expect(['localhost','127.0.0.1']).toContain(url.hostname)
        expect(['17836','17837']).toContain(url.port)
        expect(url.pathname).toBe('/status')
        expect(init.targetAddressSpace).toBe(expected)
      }
    })

  it.each(['modern','legacy'] as const)('preserves %s hint and never replays denied/ambiguous writes',async mode=>{
    emulate(mode);vi.stubGlobal('window',{setTimeout,clearTimeout})
    const writes: {path:string,hint?:string,redirect?:RequestRedirect}[]=[]
    vi.stubGlobal('fetch',async(raw:string,init:LoopbackRequestInit)=>{
      const path=new URL(raw).pathname
      if(path==='/status')return Response.json({ok:true,version:'1.7.0',bridgeProtocol:5,imageDownloads:true})
      writes.push({path,hint:init.targetAddressSpace,redirect:init.redirect})
      throw new TypeError('network response denied/unknown')
    })
    await expect(submitLocalEngineBridgeJob({sourceUrl:'https://example.invalid/owned'})).rejects.toBeDefined()
    const image=await submitLocalImageDownload({images:['https://example.invalid/owned.png'],title:'Owned fixture'})
    expect(image.outcome).toBe('unknown')
    expect(writes.map(({path})=>path)).toEqual(['/download','/download-images'])
    expect(writes.every(row=>row.hint===(mode==='modern'?'loopback':'local')&&row.redirect==='error')).toBe(true)
  })
})
