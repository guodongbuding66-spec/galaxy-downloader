import { NextRequest } from 'next/server'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { publicParseSource } from '@/lib/parse-source'
import { requestUnifiedParse } from '@/lib/unified-parse'
import { GET as webDocument } from '@/app/api/web-document/route'
import { GET as localParse } from '@/app/api/local-parse/route'
import { API_ENDPOINTS } from '@/lib/config'
const valid='https://long-tail.fixture.invalid/media?auth=A%2FB&sig=one%2Btwo!'
const json=(data:unknown,status=200)=>new Response(JSON.stringify(data),{status,headers:{'Content-Type':'application/json'}})
afterEach(()=>vi.unstubAllGlobals())
describe('public parse input and fallback boundary',()=>{
    it.each([
        'http://127.0.0.1/status','http://2130706433/status','http://0x7f000001/status',
        'http://[::1]/status','http://[::ffff:127.0.0.1]/status','http://100.64.1.2/',
        'http://192.168.1.2/','http://printer.local/path','http://localhost./',
        'https://user:secret@example.invalid/path','file:///tmp/private','ftp://example.invalid',
        'https://example.invalid\\@127.0.0.1/path','https://127.0.0.1/path\nhttps://example.invalid/public',
        'share https://example.invalid/one https://example.invalid/two','not a link',
        'https://a.invalid/x，https://b.invalid/y',
        '分享：https://a.invalid/x；https://b.invalid/y',
        'https://a.invalid/x,https://b.invalid/y',
        'https://a.invalid/x?sig=Abc。复制后打开',
        'https://a.invalid/x。点击奇怪的额外文案',
    ])('blocks invalid, private, ambiguous or credential-bearing input before any parser %s',async raw=>{
        const fetchMock=vi.fn(async()=>json({}))
        vi.stubGlobal('fetch',fetchMock)
        expect(publicParseSource(raw)).toBeNull()
        await expect(requestUnifiedParse(raw)).rejects.toMatchObject({code:'BAD_REQUEST'})
        expect(fetchMock).not.toHaveBeenCalled()
    })
    it('preserves long-tail signed links in shared text without a platform allowlist, and qualified scheme-less addresses',()=>{
        expect(publicParseSource(valid)).toBe(valid)
        expect(publicParseSource('某平台分享：'+valid+' 复制后打开')).toBe(valid)
        expect(publicParseSource('www.fixture.invalid/watch?id=1')).toBe('https://www.fixture.invalid/watch?id=1')
        expect(publicParseSource('www.fixture.invalid:8443/watch?id=1')).toBe('https://www.fixture.invalid:8443/watch?id=1')
        expect(publicParseSource('share '+valid+' '+valid)).toBe(valid)
    })
    it('only strips unambiguous Chinese share suffixes and keeps signed/Chinese URLs intact',()=>{
        expect(publicParseSource('https://a.invalid/x。复制后打开')).toBe('https://a.invalid/x')
        expect(publicParseSource('分享：https://a.invalid/x，复制链接后打开')).toBe('https://a.invalid/x')
        const chinese='https://a.invalid/图片，测试。样例'
        expect(publicParseSource(chinese)).toBe(chinese)
        expect(publicParseSource('分享 '+chinese+' 查看')).toBe(chinese)
        const signed='https://a.invalid/x?signature=abc%2F%2B%EF%BC%8C!&redirect=https://b.invalid/y'
        expect(publicParseSource(signed)).toBe(signed)
        expect(publicParseSource('分享 '+signed+' 查看')).toBe(signed)
    })
    it('continues unknown valid hosts through normal generic fallback after specialized route declines',async()=>{
        const calls:string[]=[]
        const mock=vi.fn(async(input:RequestInfo|URL)=>{
            const url=String(input)
            if(url.includes('/api/site-stats'))return json({})
            calls.push(url)
            if(url.startsWith(API_ENDPOINTS.unified.documentParse+'?')||url.startsWith('/api/local-parse?')) {
                return json({success:false,code:'UNSUPPORTED_PLATFORM'},422)
            }
            return json({success:true,data:{title:'Synthetic long-tail clip metadata',platform:'generic',url:valid,
                kind:'video',downloadVideoUrl:'https://fixture.invalid/synthetic-video.mp4',downloadAudioUrl:null,
                mediaActions:{video:'direct-download',audio:'hide'}}})
        })
        vi.stubGlobal('fetch',mock)
        const result=await requestUnifiedParse('分享 '+valid+' 打开观看')
        expect(result.data.title).toBe('Synthetic long-tail clip metadata')
        expect(calls).toHaveLength(3)
        for(const url of calls)expect(new URL(url,'https://fixture.invalid').searchParams.get('url')).toBe(valid)
    })
    it.each([
        undefined, '', 'a share caption https://example.invalid/one',
        'file:///tmp/private', 'http://127.0.0.1/file', 'https://user:password@example.invalid/media',
    ])('retains the extracted public source URL if parser provides no valid canonical URL: %s',async backendUrl=>{
        const mock=vi.fn(async()=>json({success:true,data:{title:'Synthetic public source',platform:'generic',url:backendUrl}}))
        vi.stubGlobal('fetch',mock)
        const result=await requestUnifiedParse('分享 '+valid+' 打开观看')
        expect(result.data.url).toBe(valid)
    })
    it('preserves a genuinely valid public canonical source from the parser',async()=>{
        const canonical='https://different.fixture.invalid/canonical?sig=A%2FB'
        vi.stubGlobal('fetch',vi.fn(async()=>json({success:true,data:{title:'Canonical result',platform:'generic',url:canonical}})))
        expect((await requestUnifiedParse('分享 '+valid+' 打开观看')).data.url).toBe(canonical)
    })
    it('stops at the public boundary instead of passing blocked redirect to another parser',async()=>{
        const responseMock=vi.fn(async()=>new Response(null,{status:302,headers:{Location:'http://169.254.169.254/internal'}}))
        vi.stubGlobal('fetch',responseMock)
        const response=await webDocument(new NextRequest('https://fixture.invalid/api/web-document?url='+encodeURIComponent(valid)))
        expect(response.status).toBe(400)
        expect(responseMock).toHaveBeenCalledTimes(1)
        const payload=await response.json()
        expect(payload.code).toBe('BAD_REQUEST')
        const mock=vi.fn(async()=>json(payload,400))
        vi.stubGlobal('fetch',mock)
        await expect(requestUnifiedParse(valid)).rejects.toMatchObject({code:'BAD_REQUEST'})
        expect(mock).toHaveBeenCalledTimes(1)
    })
    it('does not dispatch a spoofed native domain or a private source to specialized parsers',async()=>{
        const mock=vi.fn(async()=>json({}))
        vi.stubGlobal('fetch',mock)
        for (const [raw,status] of [['https://notdailymotion.com/video/abc',422],['http://127.0.0.1/video/abc',400]] as const) {
            const response=await localParse(new NextRequest('https://fixture.invalid/api/local-parse?url='+encodeURIComponent(raw)))
            expect(response.status).toBe(status)
        }
        expect(mock).not.toHaveBeenCalled()
    })
})
