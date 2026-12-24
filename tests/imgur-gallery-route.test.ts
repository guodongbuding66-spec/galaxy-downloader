import { afterEach, expect, it, vi } from 'vitest'
import { NextRequest } from 'next/server'
import { GET } from '@/app/api/web-document/route'

afterEach(() => vi.unstubAllGlobals())

it('returns an unsupported document signal for mixed Imgur albums so the normal media parser can continue', async () => {
    const source = 'https://imgur.com/a/NO4GBcn'
    const payload = { id:'NO4GBcn', media: [
        { id:'3fwPGji', type:'image', mime_type:'image/png', url:'https://i.imgur.com/3fwPGji.png', ext:'png' },
        { id:'abc1234', type:'video', mime_type:'video/mp4', url:'https://i.imgur.com/abc1234.mp4' },
    ] }
    const html = '<script>window.postDataJSON='+JSON.stringify(JSON.stringify(payload))+'</script>'
    const fetchMock = vi.fn(async (url: URL|string) => {
        expect(String(url)).toBe(source)
        return new Response(html, {headers:{'Content-Type':'text/html'}})
    })
    vi.stubGlobal('fetch', fetchMock)
    const url = new URL('https://galaxy.invalid/api/web-document')
    url.searchParams.set('url', source)
    const response = await GET(new NextRequest(url))
    const result = await response.json()
    expect(response.status, JSON.stringify(result)).toBe(422)
    expect(result).toMatchObject({success:false,code:'UNSUPPORTED_PLATFORM'})
    expect(fetchMock).toHaveBeenCalledOnce()
})
