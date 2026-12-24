import { afterEach, expect, it, vi } from 'vitest'
import { normalizeParserCapabilities } from '@/lib/parser-capabilities'
import { resolveResultDisplayImages, resolveResultDownloadImages } from '@/components/downloader/result-card-visibility'
import { fetchImageBlobCandidates, resolveImageDownloadSrc } from '@/components/downloader/result-card-utils'
import { imageSources } from '@/lib/content-collection'
import type { UnifiedParseResult } from '@/lib/types'

const incorrect = 'https://downloader-api.bhwa233.com/api/download?url=https%3A%2F%2Fexample.invalid%2Fpost&raw=false&type=video&index=0'
const raw = 'https://p26-sign.douyinpic.com/image/photo.webp?x-signature=preserve%2Fthis'
const rednote = 'http://sns-web-i10.rednotecdn.com/202612241406/example/abc!nd_dft_wlteh_webp_3'
afterEach(() => vi.unstubAllGlobals())

it('repairs only incorrectly labelled shared photo downloads; keeps top-level and embedded video/audio metadata in mixed posts', () => {
    const video = { id:'clip',title:'Video', downloadVideoUrl:incorrect }
    const input = {
        title:'Mixed post', platform:'douyin', kind:'image', noteType:'image',
        images:[{index:1,url:raw,downloadUrl:incorrect},{index:2,url:rednote,downloadUrl:incorrect}],
        downloadAudioUrl:'https://cdn.example.invalid/voice.mp3',
        downloadVideoUrl:'https://cdn.example.invalid/clip.mp4',
        videos:[video],
    }
    const result=normalizeParserCapabilities(input)
    expect(result.images.map(item=>item.downloadUrl)).toEqual([raw,rednote])
    expect(result.images.map(item=>item.url)).toEqual([raw,rednote])
    expect(result.downloadVideoUrl).toBe(input.downloadVideoUrl)
    expect(result.downloadAudioUrl).toBe(input.downloadAudioUrl)
    expect(result.videos).toEqual([video])
    expect(input.images[0].downloadUrl).toBe(incorrect)
    expect(imageSources(result as NonNullable<UnifiedParseResult['data']>)).toEqual([raw,rednote])
})

it('fails closed for absent or non-static originals and preserves unrelated image providers', () => {
    const safeProvider='https://cdn.example.invalid/custom-image-download?id=123'
    const parsed=normalizeParserCapabilities({images:[
        {url:'https://cdn.example.invalid/a.mp4',downloadUrl:incorrect},
        {url:'https://localhost/private.jpg',downloadUrl:incorrect},
        {url:'https://unknown.example.invalid/no-image-extension',downloadUrl:incorrect},
        {url:'https://cdn.example.invalid/photo.jpg',downloadUrl:safeProvider},
    ]})
    expect(parsed.images).toEqual([{url:'https://cdn.example.invalid/photo.jpg',downloadUrl:safeProvider}])
})

it('also protects direct image-panel/collection callers even if they bypass normalization', async () => {
    const records=[{index:1,url:raw,downloadUrl:incorrect},{index:2,url:incorrect,downloadUrl:incorrect}]
    const display=resolveResultDisplayImages({noteType:'image',images:records})
    expect(display).toEqual([raw])
    expect(resolveResultDownloadImages(display,records)).toEqual([raw])
    expect(imageSources({title:'Photo',platform:'douyin',images:records,cover:incorrect,url:'https://example.invalid/post',downloadAudioUrl:null,downloadVideoUrl:null,originDownloadVideoUrl:null})).toEqual([raw])
    expect(resolveImageDownloadSrc(incorrect)).toBe('')
    const fetchMock=vi.fn(async (url:string)=>new Response(new Uint8Array([0xff,0xd8,0xff,0xd9]),{headers:{'Content-Type':'image/jpeg'}}))
    vi.stubGlobal('fetch',fetchMock)
    await fetchImageBlobCandidates([incorrect,raw])
    expect(fetchMock).toHaveBeenCalledOnce()
    expect(fetchMock).toHaveBeenCalledWith(raw, { cache:'no-store' })
})
