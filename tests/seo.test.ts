import { describe, expect, it } from 'vitest'

import { appendVaryHeader, resolveSiteAlternateName, sanitizeStructuredDataTextList, setXRobotsTag } from '../src/lib/seo.ts'

describe('seo helpers', () => {
it('returns locale-specific alternate site names', () => {
    expect(resolveSiteAlternateName('zh')).toBe('sparkdownloader')
    expect(resolveSiteAlternateName('zh-tw')).toBe('sparkdownloader')
    expect(resolveSiteAlternateName('ja')).toBe('sparkdownloader')
    expect(resolveSiteAlternateName('en')).toBe('sparkdownloader')
    expect(resolveSiteAlternateName('es')).toBe('sparkdownloader')
    expect(resolveSiteAlternateName('ru')).toBe('sparkdownloader')
})

it('sanitizes structured data text lists', () => {
    expect(sanitizeStructuredDataTextList([
        ' 下载视频 ',
        '????????????????',
        '下載影片',
        '',
        '下载视频',
    ])).toEqual([
        '下载视频',
        '下載影片',
    ])
})

it('merges Vary headers without duplicates', () => {
    const headers = new Headers({ Vary: 'Accept-Encoding, Cookie' })
    appendVaryHeader(headers, ['Accept-Language', 'Cookie', 'User-Agent'])

    expect(headers.get('Vary')).toBe('Accept-Encoding, Cookie, Accept-Language, User-Agent')
})

it('sets normalized X-Robots-Tag directives', () => {
    const headers = new Headers()
    setXRobotsTag(headers, ['NoIndex', 'nofollow', 'noarchive', 'nofollow'])

    expect(headers.get('X-Robots-Tag')).toBe('noindex, nofollow, noarchive')
})
})

describe('public catalog metadata remains evidence-neutral', () => {
    it('uses the owner’s actual production origin, not the upstream fork origin', async () => {
        const { PRODUCTION_SITE_URL } = await import('../src/lib/seo.ts')
        expect(PRODUCTION_SITE_URL).toBe('https://galaxy-downloader.guodongbuding66.workers.dev')
    })

    it('uses the long-tail directory as discovery rather than a download guarantee in six languages', async () => {
        const { resolvePublicMetadataDescription, resolvePublicFeatureList } = await import('../src/lib/seo.ts')
        for (const locale of ['zh', 'zh-tw', 'en', 'ja', 'es', 'ru'] as const) {
            const features = resolvePublicFeatureList(locale)
            expect(features).toHaveLength(6)
            expect(new Set(features).size).toBe(features.length)
            expect(features.join(' ')).not.toMatch(/YouTube|Instagram|TikTok|Bilibili|Rumble|Snapchat|1595|1751/i)
            expect(resolvePublicMetadataDescription(locale)).not.toMatch(/YouTube|Instagram|TikTok|Bilibili|Rumble|Snapchat|1595|1751/i)
        }
        expect(resolvePublicMetadataDescription('ru')).toMatch(/[А-Яа-я]/)
    })
})
