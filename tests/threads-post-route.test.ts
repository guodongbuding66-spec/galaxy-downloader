import {afterEach,expect,it,vi} from 'vitest'
import {NextRequest} from 'next/server'
import {GET} from '@/app/api/web-document/route'
afterEach(()=>vi.unstubAllGlobals())
it('accepts a matching structured short text post without inserting image or video placeholders',async()=>{
 const source='https://www.threads.com/@nasa/post/DeaX_rOGaz-'
 const html='<script type="application/json">'+JSON.stringify({code:'DeaX_rOGaz-',caption:{text:'Threads'}})+'</script>'
 vi.stubGlobal('fetch',vi.fn(async()=>new Response(html,{headers:{'Content-Type':'text/html'}})))
 const req=new URL('https://galaxy.invalid/api/web-document');req.searchParams.set('url',source)
 const response=await GET(new NextRequest(req));const data=await response.json()
 expect(response.status,JSON.stringify(data)).toBe(200)
 expect(data.data.textContent).toBe('Threads')
 expect(data.data.images).toEqual([])
 expect(data.data.videos).toEqual([])
})
