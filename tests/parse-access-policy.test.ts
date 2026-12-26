import { NextRequest } from 'next/server'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { requestUnifiedParse, resetUnifiedParseAttemptCountForTests } from '@/lib/unified-parse'
import { GET as webDocument } from '@/app/api/web-document/route'
import { API_ENDPOINTS } from '@/lib/config'
import { parseWithLocalEngine } from '@/lib/local-engine-bridge'
import { isTerminalParseCode } from '@/lib/parse-access-policy'

vi.mock('@/lib/config', async importOriginal => {
    const actual = await importOriginal<typeof import('@/lib/config')>()
    return { ...actual, API_ENDPOINT_CANDIDATES: {
        ...actual.API_ENDPOINT_CANDIDATES,
        unified: { ...actual.API_ENDPOINT_CANDIDATES.unified,
            parse: ['/api/local-parse','https://shared.fixture.invalid/api/parse','https://optional.fixture.invalid/api/parse'],
        },
    }}
})
const source='https://fixture.invalid/public'
const json=(data:unknown,status=200)=>new Response(JSON.stringify(data),{status,headers:{'Content-Type':'application/json'}})
const success={success:true,data:{title:'Public synthetic result',platform:'generic',url:source,kind:'video',downloadVideoUrl:'https://fixture.invalid/synthetic.mp4'}}
afterEach(()=>{vi.unstubAllGlobals(); resetUnifiedParseAttemptCountForTests()})
describe('explicit terminal parse access policy',()=>{
    it.each(['BAD_REQUEST','AUTH_REQUIRED','DRM_PROTECTED','ACCESS_DENIED','CONTENT_RESTRICTED','BROWSER_COOKIE_UNAVAILABLE'])('does not pass the same request to another parser after %s',async code=>{
        expect(isTerminalParseCode(code)).toBe(true)
        const mock=vi.fn(async()=>json({success:false,code,error:'Explicit synthetic denial'},403))
        vi.stubGlobal('fetch',mock)
        await expect(requestUnifiedParse(source)).rejects.toMatchObject({code})
        expect(mock).toHaveBeenCalledTimes(1)
    })
    it.each([
        [429,null,'RATE_LIMITED'], [403,null,'ACCESS_DENIED'], [401,{success:false,code:'UNKNOWN'},'AUTH_REQUIRED'],
        [451,{success:false},'CONTENT_RESTRICTED'], [429,{success:false,status:200,code:'PARSE_FAILED'},'RATE_LIMITED'],
        [200,{success:false,code:' too_many_requests '},'RATE_LIMITED'], [200,{success:false,code:'CAPTCHA_REQUIRED'},'ACCESS_DENIED'],
        [200,{success:false,details:{upstreamStatus:429}},'RATE_LIMITED'],
        [200,{success:true,data:{...success.data,details:{upstreamStatus:'429'}}},'RATE_LIMITED'],
        [200,{success:true,data:{...success.data,code:' access_denied '}},'ACCESS_DENIED'],
    ] as const)('does not retry or accept a refusal envelope %#',async(status,body,code)=>{
        const mock=vi.fn(async()=>body ? json(body,status) : new Response('<html>Refused</html>',{status}))
        vi.stubGlobal('fetch',mock)
        await expect(requestUnifiedParse(source)).rejects.toMatchObject({code})
        expect(mock).toHaveBeenCalledOnce()
    })
    it('real first-party challenge classification is terminal, without contacting local/shared',async()=>{
        vi.stubGlobal('fetch',vi.fn(async()=>new Response('<html>Verify you are human</html>',{headers:{'Content-Type':'text/html'}})))
        const response=await webDocument(new NextRequest('https://fixture.invalid/api/web-document?url='+encodeURIComponent(source)))
        expect(response.status).toBe(401)
        const payload=await response.json()
        expect(payload.code).toBe('AUTH_REQUIRED')
        const mock=vi.fn(async()=>json(payload,401))
        vi.stubGlobal('fetch',mock)
        await expect(requestUnifiedParse(source)).rejects.toMatchObject({code:'AUTH_REQUIRED'})
        expect(mock).toHaveBeenCalledTimes(1)
    })
    it('stops later remote fallback when one endpoint explicitly declares DRM',async()=>{
        const calls:string[]=[]
        vi.stubGlobal('fetch',vi.fn(async(input:RequestInfo|URL)=>{
            const url=String(input); calls.push(url)
            if(url.startsWith(API_ENDPOINTS.unified.documentParse+'?')||url.startsWith('/api/local-parse?'))return json({success:false,code:'UNSUPPORTED_PLATFORM'},422)
            return json({success:false,code:'DRM_PROTECTED'},403)
        }))
        await expect(requestUnifiedParse(source)).rejects.toMatchObject({code:'DRM_PROTECTED'})
        expect(calls).toHaveLength(3)
        expect(calls.some(url=>url.includes('optional.fixture.invalid'))).toBe(false)
    })
    it('normal unsupported, ordinary upstream failure and unavailable backend still use configured fallback',async()=>{
        const calls:string[]=[]
        vi.stubGlobal('fetch',vi.fn(async(input:RequestInfo|URL)=>{
            const url=String(input)
            if(url.includes('/api/site-stats'))return json({})
            calls.push(url)
            if(url.startsWith(API_ENDPOINTS.unified.documentParse+'?'))return json({success:false,code:'UPSTREAM_ERROR'},502)
            if(url.startsWith('/api/local-parse?'))return json({success:false,code:'UNSUPPORTED_PLATFORM'},422)
            if(url.includes('shared.fixture.invalid'))return json({success:false,error:'Temporary service outage'},503)
            return json(success)
        }))
        expect((await requestUnifiedParse(source)).data.title).toBe(success.data.title)
        expect(calls).toHaveLength(4)
    })
    it('Vimeo explicit authentication refusal is not sent to the document or shared parser',async()=>{
        const mock=vi.fn(async(_input:RequestInfo|URL)=>json({success:false,code:'AUTH_REQUIRED'},401))
        vi.stubGlobal('fetch',mock)
        await expect(requestUnifiedParse('https://vimeo.com/123456')).rejects.toMatchObject({code:'AUTH_REQUIRED'})
        expect(mock).toHaveBeenCalledTimes(1)
        expect(String(mock.mock.calls[0]?.[0])).toContain('/api/vimeo-native')
    })
    it('local web parsing never tries another browser identity after DRM or auth refusal',async()=>{
        vi.stubGlobal('window',{setTimeout,clearTimeout})
        const status={ok:true,version:'99.0.0',bridgeProtocol:99,ytDlpReady:true}
        const attempts:string[]=[]
        const mock=vi.fn(async(input:RequestInfo|URL,init?:RequestInit)=>{
            const url=String(input)
            if(url.endsWith('/status'))return json(status)
            const body=JSON.parse(String(init?.body)); attempts.push(body.browser)
            return json({success:false,code:'DRM_PROTECTED'},403)
        })
        vi.stubGlobal('fetch',mock)
        expect(await parseWithLocalEngine(source)).toMatchObject({success:false,code:'DRM_PROTECTED'})
        expect(attempts).toEqual(['none'])
        attempts.length=0
        mock.mockImplementation(async(input:RequestInfo|URL,init?:RequestInit)=>{
            const url=String(input)
            if(url.endsWith('/status'))return json(status)
            const body=JSON.parse(String(init?.body)); attempts.push(body.browser)
            return body.browser==='none'?json({success:false,code:'AUTH_REQUIRED'},401):json(success)
        })
        expect(await parseWithLocalEngine(source)).toMatchObject({success:false,code:'AUTH_REQUIRED'})
        expect(attempts).toEqual(['none'])
    })
    it('after a local login refusal, no additional local or remote parser is attempted',async()=>{
        vi.stubGlobal('window',{setTimeout,clearTimeout})
        const calls:string[]=[]
        vi.stubGlobal('fetch',vi.fn(async(input:RequestInfo|URL,init?:RequestInit)=>{
            const url=String(input); calls.push(url)
            if(url.startsWith(API_ENDPOINTS.unified.documentParse+'?'))return json({success:false,code:'UNSUPPORTED_PLATFORM'},422)
            if(url.endsWith('/status'))return json({ok:true,version:'99.0.0',bridgeProtocol:99,ytDlpReady:true})
            if(url.endsWith('/parse')&&init?.method==='POST'){
                const body=JSON.parse(String(init.body))
                // A public authorization wall followed by a local upstream
                // failure cannot become permission to retry another backend.
                return body.browser==='none'?json({success:false,code:'AUTH_REQUIRED'},401):json({success:false,code:'UPSTREAM_ERROR'},502)
            }
            throw Error('Unexpected cross-backend attempt')
        }))
        await expect(requestUnifiedParse(source)).rejects.toMatchObject({code:'AUTH_REQUIRED'})
        expect(calls.some(url=>url.includes('shared.fixture.invalid')||url.includes('optional.fixture.invalid'))).toBe(false)
        expect(calls).toHaveLength(3)
    })
})

describe('direct origin status vs unclassified intermediary errors',()=>{
    it.each([[401,'AUTH_REQUIRED'],[403,'ACCESS_DENIED'],[404,'NOT_FOUND'],[410,'NOT_FOUND'],[429,'RATE_LIMITED'],[451,'CONTENT_RESTRICTED']] as const)(
        'preserves direct source %s and stops other parsers',async(status,code)=>{
        const sourceFetch=vi.fn(async()=>new Response('Unavailable',{status}))
        vi.stubGlobal('fetch',sourceFetch)
        const res=await webDocument(new NextRequest('https://fixture.invalid/api/web-document?url='+encodeURIComponent(source)))
        expect(res.status).toBe(status)
        const payload=await res.json()
        expect(payload).toMatchObject({code,status,details:{parser:'web-document',upstreamStatus:status,noFallback:true}})
        expect(sourceFetch).toHaveBeenCalledOnce()
        const request=vi.fn(async()=>json(payload,status))
        vi.stubGlobal('fetch',request)
        await expect(requestUnifiedParse(source)).rejects.toMatchObject({code,status})
        expect(request).toHaveBeenCalledOnce()
    })
    it('does not mark a source outage as access denial',async()=>{
        vi.stubGlobal('fetch',vi.fn(async()=>new Response('Outage',{status:503})))
        const res=await webDocument(new NextRequest('https://fixture.invalid/api/web-document?url='+encodeURIComponent(source)))
        expect(res.status).toBe(502)
        expect((await res.json()).details.noFallback).toBeUndefined()
    })
})
