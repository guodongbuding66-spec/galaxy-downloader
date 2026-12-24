import {afterEach,expect,it,vi} from 'vitest'
import {requestUnifiedParse,resetUnifiedParseAttemptCountForTests} from '@/lib/unified-parse'
import {getLocalEngineBridgeStatus,parseWithLocalEngine} from '@/lib/local-engine-bridge'
import {API_ENDPOINTS} from '@/lib/config'

const source='https://fixture.invalid/public'
const json=(data:unknown,status=200)=>new Response(JSON.stringify(data),{status,headers:{'Content-Type':'application/json'}})
const success={success:true,data:{title:'Synthetic text',platform:'generic',kind:'image',url:source,textContent:'Local test caption'}}
const status={ok:true,version:'99.0.0',bridgeProtocol:99,ytDlpReady:true}
const unsupported=()=>json({success:false,code:'UNSUPPORTED_PLATFORM'},422)
const browserWindow=()=>vi.stubGlobal('window',{setTimeout,clearTimeout,location:{reload:vi.fn()},dispatchEvent:vi.fn()})
function deferred<T>() {
    let resolve!:(value:T)=>void, reject!:(reason?:unknown)=>void
    const promise=new Promise<T>((yes,no)=>{resolve=yes;reject=no})
    return {promise,resolve,reject}
}
afterEach(()=>{vi.unstubAllGlobals();resetUnifiedParseAttemptCountForTests()})

it('pre-aborted optional signal sends nothing',async()=>{
    const mock=vi.fn();vi.stubGlobal('fetch',mock)
    const controller=new AbortController();controller.abort()
    await expect(requestUnifiedParse(source,controller.signal)).rejects.toMatchObject({name:'AbortError'})
    expect(mock).not.toHaveBeenCalled()
})
it.each([source,'https://vimeo.com/123456'])('stops native/document fetch even when a transport ignores abort and returns a late usable result: %s',async(url)=>{
    browserWindow()
    const gate=deferred<Response>(), seen:AbortSignal[]=[]
    const mock=vi.fn((_url:RequestInfo|URL,init?:RequestInit)=>{seen.push(init!.signal!);return gate.promise})
    vi.stubGlobal('fetch',mock)
    const controller=new AbortController(), pending=requestUnifiedParse(url,controller.signal)
    await vi.waitFor(()=>expect(mock).toHaveBeenCalledTimes(1))
    expect(seen[0]).toBe(controller.signal)
    controller.abort()
    await expect(pending).rejects.toMatchObject({name:'AbortError'})
    expect(seen[0]!.aborted).toBe(true)
    gate.resolve(json(success))
    await new Promise(resolve=>setTimeout(resolve,0))
    expect(mock).toHaveBeenCalledTimes(1) // no next provider or success-stat POST
})
it('cancels response body wait instead of treating it as a parser failure',async()=>{
    browserWindow()
    const gate=deferred<unknown>(), response=json(success)
    const body=vi.spyOn(response,'json').mockImplementation(()=>gate.promise)
    const mock=vi.fn(async()=>response);vi.stubGlobal('fetch',mock)
    const controller=new AbortController(), pending=requestUnifiedParse(source,controller.signal)
    await vi.waitFor(()=>expect(body).toHaveBeenCalledTimes(1))
    controller.abort()
    await expect(pending).rejects.toMatchObject({name:'AbortError'})
    gate.reject(new Error('late body failure'))
    await new Promise(resolve=>setTimeout(resolve,0))
    expect(mock).toHaveBeenCalledTimes(1)
})
it('stops later remote endpoints when the current fallback is cancelled',async()=>{
    const gate=deferred<Response>()
    const mock=vi.fn((url:RequestInfo|URL)=>String(url).startsWith(API_ENDPOINTS.unified.documentParse+'?')?Promise.resolve(unsupported()):gate.promise)
    vi.stubGlobal('fetch',mock)
    const controller=new AbortController(), pending=requestUnifiedParse(source,controller.signal)
    await vi.waitFor(()=>expect(mock).toHaveBeenCalledTimes(2))
    controller.abort()
    await expect(pending).rejects.toMatchObject({name:'AbortError'})
    gate.resolve(unsupported())
    await new Promise(resolve=>setTimeout(resolve,0))
    expect(mock).toHaveBeenCalledTimes(2)
})
it('local status cancellation stops alternate loopback addresses and late results',async()=>{
    browserWindow()
    const gate=deferred<Response>(), signals:AbortSignal[]=[]
    const mock=vi.fn((_url:RequestInfo|URL,init?:RequestInit)=>{signals.push(init!.signal!);return gate.promise})
    vi.stubGlobal('fetch',mock)
    const controller=new AbortController(), pending=getLocalEngineBridgeStatus(controller.signal)
    await vi.waitFor(()=>expect(mock).toHaveBeenCalledTimes(1))
    controller.abort()
    await expect(pending).rejects.toMatchObject({name:'AbortError'})
    expect(signals[0]!.aborted).toBe(true)
    gate.resolve(json(status))
    await new Promise(resolve=>setTimeout(resolve,0))
    expect(mock).toHaveBeenCalledTimes(1)
})
it('local parse/body cancellation ends the bridge without another address, browser, or remote fallback',async()=>{
    browserWindow()
    const gate=deferred<unknown>(), response=json(success)
    const body=vi.spyOn(response,'json').mockImplementation(()=>gate.promise)
    const calls:string[]=[], signals:AbortSignal[]=[]
    const mock=vi.fn(async(url:RequestInfo|URL,init?:RequestInit)=>{
        const target=String(url);calls.push(target)
        if(target.startsWith(API_ENDPOINTS.unified.documentParse+'?'))return unsupported()
        if(target.endsWith('/status'))return json(status)
        if(target.endsWith('/parse')){signals.push(init!.signal!);return response}
        throw Error('unexpected fallback')
    })
    vi.stubGlobal('fetch',mock)
    const controller=new AbortController(), pending=requestUnifiedParse(source,controller.signal)
    await vi.waitFor(()=>expect(body).toHaveBeenCalledTimes(1))
    controller.abort()
    await expect(pending).rejects.toMatchObject({name:'AbortError'})
    expect(signals[0]!.aborted).toBe(true)
    gate.resolve(success)
    await new Promise(resolve=>setTimeout(resolve,0))
    expect(calls).toHaveLength(3)
})
it('does not turn cancelled existing local authorization flow into a denial or retry other browsers',async()=>{
    browserWindow()
    const gate=deferred<Response>(), browsers:string[]=[], signals:AbortSignal[]=[]
    const mock=vi.fn(async(url:RequestInfo|URL,init?:RequestInit)=>{
        if(String(url).endsWith('/status'))return json(status)
        const browser=JSON.parse(String(init?.body)).browser
        browsers.push(browser)
        if(browser==='none')return json({success:false,code:'AUTH_REQUIRED'},401)
        signals.push(init!.signal!);return gate.promise
    })
    vi.stubGlobal('fetch',mock)
    const controller=new AbortController(), pending=parseWithLocalEngine(source,controller.signal)
    await vi.waitFor(()=>expect(browsers).toHaveLength(2))
    controller.abort()
    await expect(pending).rejects.toMatchObject({name:'AbortError'})
    expect(signals[0]!.aborted).toBe(true)
    gate.resolve(json({success:false,code:'AUTH_REQUIRED'},401))
    await new Promise(resolve=>setTimeout(resolve,0))
    expect(browsers).toHaveLength(2)
})
it.each(['AUTH_REQUIRED','DRM_PROTECTED','ACCESS_DENIED','CONTENT_RESTRICTED'])('optional signal does not bypass explicit %s',async code=>{
    browserWindow()
    const mock=vi.fn(async()=>json({success:false,code},403));vi.stubGlobal('fetch',mock)
    await expect(requestUnifiedParse(source,new AbortController().signal)).rejects.toMatchObject({code})
    expect(mock).toHaveBeenCalledTimes(1)
})
