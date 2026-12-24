import { afterEach, describe, expect, it, vi } from 'vitest'

import { GET } from '../src/app/api/local-engine/download/route'
import {
  LOCAL_ENGINE_GITHUB_URL,
  LOCAL_ENGINE_REQUIRED_VERSION,
} from '../src/lib/local-engine'

describe('Local Engine release relay', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('rejects a release version that does not match the running website', async () => {
    const upstream = vi.fn()
    vi.stubGlobal('fetch', upstream)

    const response = await GET(new Request('https://galaxy.example/api/local-engine/download?version=0.7.0'))
    expect(response.status).toBe(400)
    expect(upstream).not.toHaveBeenCalled()
    await expect(response.json()).resolves.toMatchObject({
      success: false,
      requiredVersion: LOCAL_ENGINE_REQUIRED_VERSION,
    })
  })

  it('proxies only the exact pinned GitHub release asset', async () => {
    const upstream = vi.fn(async (_url: string, _init?: RequestInit) => new Response('zip-data', {
      status: 200,
      headers: {
        'content-type': 'application/zip',
        'content-length': '8',
        etag: '"galaxy-test"',
      },
    }))
    vi.stubGlobal('fetch', upstream)

    const response = await GET(new Request(
      `https://galaxy.example/api/local-engine/download?version=${LOCAL_ENGINE_REQUIRED_VERSION}`,
    ))

    expect(response.status).toBe(200)
    expect(upstream).toHaveBeenCalledTimes(1)
    expect(upstream.mock.calls[0]?.[0]).toBe(LOCAL_ENGINE_GITHUB_URL)
    expect(LOCAL_ENGINE_GITHUB_URL).not.toContain('/releases/latest/')
    expect(response.headers.get('x-galaxy-local-engine-version')).toBe(LOCAL_ENGINE_REQUIRED_VERSION)
    expect(response.headers.get('content-disposition')).toContain('GalaxyLocalEngine-Windows.zip')
    expect(await response.text()).toBe('zip-data')
  })
  it('does not return an HTML error page as a successful installer', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response('<html>Error</html>', { headers: { 'Content-Type': 'text/html' } })))
    const res = await GET(new Request('https://galaxy.example/api/local-engine/download'))
    expect(res.status).toBe(502)
    expect(res.headers.get('content-disposition')).toBeNull()
  })

  it('rejects absent content type or a zero-length installer', async () => {
    const upstream = vi.fn()
      .mockResolvedValueOnce(new Response(new Uint8Array([1, 2])))
      .mockResolvedValueOnce(new Response(new Uint8Array(), { headers: { 'Content-Type': 'application/zip', 'Content-Length': '0' } }))
    vi.stubGlobal('fetch', upstream)
    const request = new Request('https://galaxy.example/api/local-engine/download')
    expect((await GET(request)).status).toBe(502)
    expect((await GET(request)).status).toBe(502)
  })

  it('supports safe resumed transfers with exact Range and If-Range', async () => {
    const upstream = vi.fn(async (_url: string, _init?: RequestInit) => new Response('89', {
      status: 206,
      headers: { 'Content-Type': 'application/octet-stream', 'Content-Range': 'bytes 8-9/10', 'Content-Length': '2' },
    }))
    vi.stubGlobal('fetch', upstream)
    const request = new Request('https://galaxy.example/api/local-engine/download', { headers: { Range: 'bytes=8-', 'If-Range': '"tag"' } })
    const res = await GET(request)
    const init = upstream.mock.calls[0][1]!
    expect(new Headers(init.headers).get('Range')).toBe('bytes=8-')
    expect(new Headers(init.headers).get('If-Range')).toBe('"tag"')
    expect(init.signal).toBe(request.signal)
    expect(res.status).toBe(206)
    expect(res.headers.get('Content-Range')).toBe('bytes 8-9/10')
    expect(await res.text()).toBe('89')
  })

  it('rejects multipart and wrong upstream offsets rather than corrupting the installer', async () => {
    const upstream = vi.fn(async () => new Response('89', {
      status: 206, headers: { 'Content-Range': 'bytes 8-9/10', 'Content-Type': 'application/zip' },
    }))
    vi.stubGlobal('fetch', upstream)
    const bad = await GET(new Request('https://galaxy.example/api/local-engine/download', { headers: { Range: 'bytes=8-,1-2' } }))
    expect(bad.status).toBe(400)
    expect(upstream).not.toHaveBeenCalled()
    const wrong = await GET(new Request('https://galaxy.example/api/local-engine/download', { headers: { Range: 'bytes=5-' } }))
    expect(wrong.status).toBe(502)
  })

  it('keeps a full response full when Range was ignored and preserves 416', async () => {
    const upstream = vi.fn()
      .mockResolvedValueOnce(new Response('full', { headers: { 'Content-Type': 'application/zip' } }))
      .mockResolvedValueOnce(new Response(null, { status: 416, headers: { 'Content-Range': 'bytes */10' } }))
    vi.stubGlobal('fetch', upstream)
    const request = new Request('https://galaxy.example/api/local-engine/download', { headers: { Range: 'bytes=10-' } })
    expect((await GET(request)).status).toBe(200)
    const rejected = await GET(request)
    expect(rejected.status).toBe(416)
    expect(rejected.headers.get('Content-Range')).toBe('bytes */10')
  })

})
