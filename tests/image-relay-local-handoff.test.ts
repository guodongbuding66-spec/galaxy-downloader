import { afterEach, describe, expect, it, vi } from 'vitest'

import {
  fetchImageBlobCandidates,
  ImageRelayLimitError,
  ImageAccessError,
} from '@/components/downloader/result-card-utils'

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('oversized image relay handoff', () => {
  it('stops fallback candidates when the bounded public relay returns 413', async () => {
    const fetchMock = vi.fn(async () => new Response(
      JSON.stringify({ error: 'Image exceeds 32 MiB proxy limit' }),
      {
        status: 413,
        headers: { 'Content-Type': 'application/json' },
      },
    ))
    vi.stubGlobal('fetch', fetchMock)

    await expect(fetchImageBlobCandidates([
      '/api/proxy-image?url=https%3A%2F%2Fcdn.example%2Foriginal.jpg&mode=download',
      'https://cdn.example/original.jpg',
    ])).rejects.toBeInstanceOf(ImageRelayLimitError)

    expect(fetchMock).toHaveBeenCalledTimes(1)
  })

  it('hands an unknown-length bounded stream failure to Local Engine without direct fallback', async () => {
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(new Uint8Array([0xff, 0xd8, 0xff, 0xe0]))
        controller.error(new Error('bounded relay stream terminated'))
      },
    })
    const fetchMock = vi.fn(async () => new Response(body, {
      status: 200,
      headers: {
        'Content-Type': 'image/jpeg',
        'X-Galaxy-Max-Image-Bytes': String(32 * 1024 * 1024),
      },
    }))
    vi.stubGlobal('fetch', fetchMock)

    await expect(fetchImageBlobCandidates([
      '/api/proxy-image?url=https%3A%2F%2Fcdn.example%2Fchunked.jpg&mode=download',
      'https://cdn.example/chunked.jpg',
    ])).rejects.toBeInstanceOf(ImageRelayLimitError)

    expect(fetchMock).toHaveBeenCalledTimes(1)
  })

  it('keeps ordinary retry behavior for non-limit upstream failures', async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(new Response('temporary failure', { status: 502 }))
      .mockResolvedValueOnce(new Response(new Uint8Array([0xff, 0xd8, 0xff, 0xd9]), {
        status: 200,
        headers: { 'Content-Type': 'image/jpeg' },
      }))
    vi.stubGlobal('fetch', fetchMock)

    const result = await fetchImageBlobCandidates([
      '/api/proxy-image?url=https%3A%2F%2Fcdn.example%2Fphoto.jpg&mode=download',
      'https://cdn.example/photo.jpg',
    ])

    expect(result.blob.type).toBe('image/jpeg')
    expect(fetchMock).toHaveBeenCalledTimes(2)
  })
})

it.each([401,403,429] as const)('does not work around explicit image denial/rate-limit %s using alternate/browser direct URLs',async status=>{
  const fetchMock=vi.fn(async()=>new Response('denied',{status}))
  vi.stubGlobal('fetch',fetchMock)
  await expect(fetchImageBlobCandidates([
    '/api/proxy-image?url=https%3A%2F%2Fcdn.example%2Fphoto.jpg&mode=download',
    'https://cdn.example/photo.jpg',
  ])).rejects.toMatchObject({name:ImageAccessError.name,status})
  expect(fetchMock).toHaveBeenCalledOnce()
})
