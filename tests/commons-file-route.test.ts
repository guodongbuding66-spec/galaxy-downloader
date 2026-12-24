import { afterEach, expect, it, vi } from 'vitest'
import { NextRequest } from 'next/server'
import { GET } from '@/app/api/web-document/route'

afterEach(() => vi.unstubAllGlobals())

it('accepts a Commons raster File page as one verified original even without article text', async () => {
    const source = 'https://commons.wikimedia.org/wiki/File:Example.png'
    const original = 'https://upload.wikimedia.org/wikipedia/commons/a/ab/Example.png'
    const html = `<html><head><title>File:Example.png</title>
      <meta property="og:image" content="${source}"></head><body>
      <a href="${original}?utm_source=commons.wikimedia.org">Original</a>
      <img src="https://thumb.wikimedia.org/wikipedia/commons/thumb/a/ab/Example.png/960px-Example.png">
      <img src="https://thumb.wikimedia.org/wikipedia/commons/thumb/5/52/Cc-zero.svg/40px-Cc-zero.svg.png">
      </body></html>`
    const fetchMock = vi.fn(async (url: string | URL) => {
        expect(String(url)).toBe(source)
        return new Response(html, { headers: {'Content-Type': 'text/html'} })
    })
    vi.stubGlobal('fetch', fetchMock)
    const url = new URL('https://galaxy.invalid/api/web-document')
    url.searchParams.set('url', source)
    const response = await GET(new NextRequest(url))
    const result = await response.json()
    expect(response.status, JSON.stringify(result)).toBe(200)
    expect(result.success).toBe(true)
    expect(result.data.images).toEqual([{ index: 1, url: original, downloadUrl: original }])
    expect(result.data.cover).toBe(original)
    expect(fetchMock).toHaveBeenCalledOnce()
})
