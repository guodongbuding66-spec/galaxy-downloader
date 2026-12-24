import type { PlatformSupportItem, PlatformSupportKey } from '@/components/downloader/platform-support'

export const PLATFORM_DIRECTORY_CATEGORIES = ['video','audio','social','image','document','web','news','education','other'] as const
export type PlatformDirectoryCategory = typeof PLATFORM_DIRECTORY_CATEGORIES[number]
export const PLATFORM_DIRECTORY_STATUSES = ['downloadVerified','parseVerified','attemptOnly'] as const
export type PlatformDirectoryStatus = typeof PLATFORM_DIRECTORY_STATUSES[number]
export type PlatformEvidenceScope = 'directMedia' | 'spokenAudio' | 'originalImage' | 'staticImages' | 'thumbnailImage' | 'directImageOnly' | 'videoMetadata' | 'audioMetadata' | 'bookText' | 'bookTextIllustration'

export interface PlatformDirectoryEntry {
    key: string
    name: string
    aliases: string[]
    category: PlatformDirectoryCategory
    status: PlatformDirectoryStatus
    evidence?: { scope: PlatformEvidenceScope; checkedAt: string }
    extractorNames?: string[]
}

export interface PlatformExtractorCatalog {
    sourceVersion: string
    sourceExtractorCount: number
    longtailExtractorCount: number
    curatedMatchingExtractorCount: number
    groupCount: number
    curatedMatchingExtractors: Record<string,string[]>
    items: PlatformDirectoryEntry[]
}

type Metadata = Pick<PlatformDirectoryEntry,'category'|'status'|'aliases'|'evidence'>
const TESTED_ON = '2026-12-24'
const attempt = (category: PlatformDirectoryCategory, aliases: string[]): Metadata => ({
    category, aliases, status: 'attemptOnly',
})
const verified = (
    category: PlatformDirectoryCategory,
    aliases: string[],
    status: 'downloadVerified'|'parseVerified',
    scope: PlatformEvidenceScope,
): Metadata => ({ category, aliases, status, evidence: { scope, checkedAt: TESTED_ON } })

// These statuses refer to specific real public sample observations, not blanket
// platform support or every format. See docs/platform-directory-evidence.md.
const FEATURED: Record<PlatformSupportKey, Metadata> = {
    bilibili: attempt('video',['Bilibili','bilibili.com','b23.tv','哔哩哔哩','嗶哩嗶哩','B站']),
    douyin: verified('social',['Douyin','douyin.com','抖音'],'downloadVerified','staticImages'),
    generic: verified('web',['Generic','Web','HTML','HLS','Direct URL','MP4','WebM','MP3','OGV','网页','直链'],'downloadVerified','directMedia'),
    youtube: attempt('video',['YouTube','youtube.com','youtu.be','油管']),
    telegram: attempt('social',['Telegram','t.me','telegram.org']),
    threads: attempt('social',['Threads','threads.net','threads.com']),
    wechat: attempt('document',['WeChat','wechat.com','mp.weixin.qq.com','微信','微信公众号']),
    niconico: verified('video',['Niconico','NicoNico','nicovideo.jp','nico.ms'],'parseVerified','videoMetadata'),
    weibo: attempt('social',['Weibo','weibo.com','weibo.cn','微博']),
    xiaohongshu: verified('social',['Xiaohongshu','RedNote','xiaohongshu.com','xhslink.com','rednote.com','小红书','小紅書'],'downloadVerified','staticImages'),
    tiktok: attempt('social',['TikTok','tiktok.com']),
    instagram: attempt('social',['Instagram','instagram.com','instagr.am']),
    x: attempt('social',['X','Twitter','x.com','twitter.com']),
    vimeo: attempt('video',['Vimeo','vimeo.com']),
    dailymotion: verified('video',['Dailymotion','dailymotion.com','dai.ly'],'parseVerified','videoMetadata'),
    streamable: verified('video',['Streamable','streamable.com'],'parseVerified','videoMetadata'),
    reddit: attempt('social',['Reddit','reddit.com','redd.it']),
    tumblr: attempt('social',['Tumblr','tumblr.com']),
    pinterest: verified('image',['Pinterest','pinterest.com','pin.it'],'downloadVerified','originalImage'),
    vk: attempt('social',['VK','vk.com','vkvideo.ru','VKontakte']),
    okru: attempt('social',['OK.ru','ok.ru','Odnoklassniki']),
    twitch: verified('video',['Twitch','twitch.tv'],'parseVerified','videoMetadata'),
    soundcloud: attempt('audio',['SoundCloud','soundcloud.com']),
    applePodcasts: verified('audio',['Apple Podcasts','podcasts.apple.com','ApplePodcasts','iTunes Podcasts'],'downloadVerified','spokenAudio'),
    kuaishou: verified('social',['Kuaishou','kuaishou.com','Kwai','快手'],'parseVerified','videoMetadata'),
    zhihu: attempt('document',['Zhihu','zhihu.com','知乎']),
    bluesky: verified('social',['Bluesky','bsky.app'],'downloadVerified','thumbnailImage'),
    rumble: verified('video',['Rumble','rumble.com'],'parseVerified','videoMetadata'),
    snapchat: attempt('social',['Snapchat','snapchat.com']),
    coub: verified('video',['Coub','coub.com'],'parseVerified','videoMetadata'),
    imgur: verified('image',['Imgur','imgur.com'],'downloadVerified','originalImage'),
    odysee: verified('video',['Odysee','odysee.com','LBRY'],'parseVerified','audioMetadata'),
    rutube: verified('video',['Rutube','rutube.ru'],'parseVerified','videoMetadata'),
}

export function featuredPlatformDirectoryEntry(item: PlatformSupportItem): PlatformDirectoryEntry {
    return { key: item.key, name: item.name, ...FEATURED[item.key] }
}

export const EXTRA_PLATFORM_EVIDENCE: PlatformDirectoryEntry[] = [
    { key:'wikimedia-commons', name:'Wikimedia Commons',
      ...verified('image',['Wikimedia','Wikimedia Commons','commons.wikimedia.org'],'downloadVerified','originalImage') },
    { key:'pexels', name:'Pexels',
      ...verified('image',['Pexels','pexels.com'],'downloadVerified','originalImage') },
    { key:'project-gutenberg', name:'Project Gutenberg',
      ...verified('document',['Gutenberg','Project Gutenberg','gutenberg.org'],'downloadVerified','bookTextIllustration') },
    { key:'nasa-image-library', name:'NASA Image and Video Library',
      ...verified('image',['NASA','NASA Image Library','images.nasa.gov'],'downloadVerified','staticImages') },
    { key:'library-of-congress', name:'Library of Congress',
      ...verified('image',['LOC','Library of Congress','loc.gov','美国国会图书馆','美國國會圖書館'],'downloadVerified','staticImages') },
    { key:'cleveland-museum-of-art', name:'The Cleveland Museum of Art',
      ...verified('image',['CMA','Cleveland Museum of Art','clevelandart.org','克利夫兰艺术博物馆','克利夫蘭藝術博物館'],'downloadVerified','staticImages') },
    { key:'the-met-open-access', name:'The Met Open Access',
      ...verified('image',['Met','The Met','Metropolitan Museum','metmuseum.org','collectionapi.metmuseum.org'],'downloadVerified','directImageOnly') },
]

const normalize = (value: string) => value.normalize('NFKC').trim().toLowerCase()
const identity = (value: string) => normalize(value).replace(/[^\p{L}\p{N}]/gu, '')

export function mergePlatformDirectory(
    curated: PlatformDirectoryEntry[],
    extractors: PlatformDirectoryEntry[],
    curatedMatching: Record<string,string[]> = {},
): PlatformDirectoryEntry[] {
    const merged = curated.map(item => ({ ...item, aliases: [...new Set([...item.aliases,...(curatedMatching[item.key] || [])])] }))
    // Match exact names or explicit aliases only. An extractor title is not
    // necessarily a unique website, so never derive a hostname or conflate
    // partial name matches with the curated evidence.
    const known = new Map<string, number>()
    for (const [index, item] of merged.entries()) {
        for (const name of [item.key,item.name,...item.aliases]) {
            const key = identity(name)
            if (key && !known.has(key)) known.set(key,index)
        }
    }
    const extraKeys = new Set<string>()
    for (const item of extractors) {
        const key = normalize(item.key)
        if (!key || extraKeys.has(key)) continue
        const original = [item.key.replace(/^extractor[-:]/,''),item.name].map(identity).map(name=>known.get(name)).find(index=>index!==undefined)
        if (original !== undefined) {
            const entry = merged[original]
            entry.aliases = [...new Set([...entry.aliases,...item.aliases,...(item.extractorNames || []),item.name])]
            continue
        }
        extraKeys.add(key)
        // The upstream extractor index is not download or parse evidence.
        merged.push({
            key: 'extractor:' + item.key.replace(/^extractor[-:]/,''),
            name: item.name,
            aliases: [...item.aliases],
            category: PLATFORM_DIRECTORY_CATEGORIES.includes(item.category) ? item.category : 'other',
            status: 'attemptOnly',
            extractorNames: item.extractorNames ? [...item.extractorNames] : undefined,
        })
    }
    return merged
}

export type DirectoryFilters = {
    query: string
    category: PlatformDirectoryCategory | 'all'
    status: PlatformDirectoryStatus | 'all'
}

function searchTokens(query: string): string[] {
    let term = normalize(query)
    try {
        const url = new URL(term)
        if (['http:','https:'].includes(url.protocol)) term = url.hostname.replace(/^www\./,'')
    } catch { /* A normal name, alias, or hostname is also searchable. */ }
    return term.split(/\s+/).filter(Boolean)
}

export function filterPlatformDirectory(entries: PlatformDirectoryEntry[], filters: DirectoryFilters): PlatformDirectoryEntry[] {
    const tokens = searchTokens(filters.query)
    const matches = entries.filter(item => {
        if (filters.category !== 'all' && item.category !== filters.category) return false
        if (filters.status !== 'all' && item.status !== filters.status) return false
        if (!tokens.length) return true
        const text = normalize([item.name,item.key,...item.aliases,...(item.extractorNames || [])].join(' '))
        const compact = identity(text)
        return tokens.every(token => text.includes(token) || (identity(token) && compact.includes(identity(token))))
    })
    if (!tokens.length) return matches
    const term = tokens.join(' ')
    const ranking = (item: PlatformDirectoryEntry) => {
        const terms = [item.name,item.key,...item.aliases,...(item.extractorNames || [])].map(normalize)
        if (terms.some(value => value === term || identity(value) === identity(term))) return 0
        if (terms.some(value => value.startsWith(term))) return 1
        return 2
    }
    return matches.sort((a,b) => ranking(a)-ranking(b))
}
