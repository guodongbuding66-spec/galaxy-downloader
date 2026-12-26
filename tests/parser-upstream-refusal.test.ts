import {NextRequest} from 'next/server'
import {afterEach, describe, expect, it, vi} from 'vitest'
import { GET as native } from '@/app/api/vimeo-native/route'
import { GET as local } from '@/app/api/local-parse/route'
import { GET as vimeoMedia } from '@/app/api/vimeo-media/route'
import { GET as localMedia } from '@/app/api/local-media/route'

// Dispatch real production route handlers with strictly synthetic upstream
// replies. No network, source identifiers, recordings or tokens are used.
const site='https://galaxy.fixture.invalid'
const id='123456', vimeo='https://vimeo.com/'+id
const player='https://player.vimeo.com/video/'+id
const episode='https://podcasts.apple.com/us/podcast/fixture/id123456?i=789012'
const query=(r:string)=>r+'?url='+encodeURIComponent(vimeo)
const media='?id='+id+'&mode=progressive&quality=best'
const rows = [
    ['native/oembed',native,query('/api/vimeo-native'),0],
    ['native/player',native,query('/api/vimeo-native'),1],
    ['first-party/oembed',local,query('/api/local-parse'),0],
    ['first-party/player',local,query('/api/local-parse'),1],
    ['native media/control',vimeoMedia,'/api/vimeo-media'+media,1],
    ['local media/control',localMedia,'/api/local-media'+media+'&platform=vimeo',1],
    ['Vimeo selected relay',vimeoMedia,'/api/vimeo-media?id='+id+'&mode=hls-resource&target='+encodeURIComponent('https://fixture.vimeocdn.com/placeholder'),0],
    ['podcast publisher return',localMedia,'/api/local-media?platform=apple_podcasts&episodeId=789012&showId=123456',1],
    ['podcast/episode',local,'/api/local-parse?url='+encodeURIComponent(episode),0],
    ['podcast/lookup',local,'/api/local-parse?url='+encodeURIComponent(episode.split('?')[0]),0],
    ['podcast media/control',localMedia,'/api/local-media?platform=apple_podcasts&source='+encodeURIComponent(episode)+'&episodeId=789012',0],
    ['Dailymotion/metadata',local,'/api/local-parse?url='+encodeURIComponent('https://www.dailymotion.com/video/xqa123'),0],
] as const
afterEach(()=>vi.unstubAllGlobals())
describe.each(rows)('%s',(_label,handler,path,setup)=>{
    it.each([[401,'AUTH_REQUIRED'],[403,'ACCESS_DENIED'],[429,'RATE_LIMITED'],[451,'CONTENT_RESTRICTED']] as const)(
        'preserves %s without asking for an alternative',async(status,code)=>{
        const calls:string[]=[]
        vi.stubGlobal('fetch',vi.fn(async(input:RequestInfo|URL)=>{
            calls.push(String(input))
            if (setup && calls.length===1 && _label==='podcast publisher return') return Response.json({results:[{kind:'podcast-episode',trackId:789012,collectionId:123456,episodeUrl:'https://audio.fixture.invalid/placeholder'}]})
            if (setup && calls.length===1) return Response.json({html:'<iframe src="'+player+'"></iframe>'})
            return new Response('synthetic refusal',{status})
        }))
        const r=await handler(new NextRequest(site+path))
        expect([r.status,(await r.json()).code,calls.length]).toEqual([status,code,setup+1])
    })
})

it('real loopback HTTP transport: 403 and 429 stop after one request each (no external network)',async()=>{
    const {createServer}=await import('node:http')
    const statuses:number[]=[]
    let status=403
    const server=createServer((_req,res)=>{
        statuses.push(status)
        res.writeHead(status,{'Content-Type':'text/html','Retry-After':'60'})
        res.end('<html>Fixture declined</html>')
    })
    await new Promise<void>((resolve,reject)=>{
        server.once('error',reject)
        server.listen(0,'127.0.0.1',resolve)
    })
    try {
        const address=server.address()
        if (!address || typeof address==='string')throw Error('Missing loopback listener')
        const transport=globalThis.fetch.bind(globalThis)
        // Replace only destination, never copy headers or query strings. The
        // real upstream HTTP packet cannot leave the local fixture machine.
        vi.stubGlobal('fetch',()=>transport('http://127.0.0.1:'+address.port+'/refused',{redirect:'error'}))
        for (const [s,code] of [[403,'ACCESS_DENIED'],[429,'RATE_LIMITED']] as const) {
            status=s
            const r=await native(new NextRequest(site+query('/api/vimeo-native')))
            expect([r.status,(await r.json()).code]).toEqual([status,code])
        }
        expect(statuses).toEqual([403,429])
    }finally{
        server.closeAllConnections()
        await new Promise<void>(resolve=>server.close(()=>resolve()))
    }
})
