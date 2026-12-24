import type { Dictionary } from '@/lib/i18n/types'

export type CanonicalPlatform =
    | 'bilibili'
    | 'bilibili_tv'
    | 'dailymotion'
    | 'douyin'
    | 'kuaishou'
    | 'newgrounds'
    | 'okru'
    | 'pinterest'
    | 'reddit'
    | 'soundcloud'
    | 'streamable'
    | 'twitch'
    | 'tumblr'
    | 'youtube'
    | 'telegram'
    | 'threads'
    | 'vk'
    | 'vimeo'
    | 'wechat'
    | 'niconico'
    | 'weibo'
    | 'xiaohongshu'
    | 'tiktok'
    | 'instagram'
    | 'x'
    | 'apple_podcasts'
    | 'zhihu'
    | 'bluesky'
    | 'rumble'
    | 'snapchat'
    | 'coub'
    | 'imgur'
    | 'odysee'
    | 'rutube'
    | 'generic'
    | 'unknown'

const PLATFORM_ALIASES: Record<string, CanonicalPlatform> = {
    bili: 'bilibili',
    bilibili: 'bilibili',
    bilibili_tv: 'bilibili_tv',
    dailymotion: 'dailymotion',
    douyin: 'douyin',
    kuaishou: 'kuaishou',
    newgrounds: 'newgrounds',
    okru: 'okru',
    pinterest: 'pinterest',
    reddit: 'reddit',
    soundcloud: 'soundcloud',
    streamable: 'streamable',
    twitch: 'twitch',
    tumblr: 'tumblr',
    youtube: 'youtube',
    telegram: 'telegram',
    threads: 'threads',
    vk: 'vk',
    vimeo: 'vimeo',
    wechat: 'wechat',
    niconico: 'niconico',
    nico: 'niconico',
    weibo: 'weibo',
    xiaohongshu: 'xiaohongshu',
    tiktok: 'tiktok',
    instagram: 'instagram',
    ins: 'instagram',
    x: 'x',
    twitter: 'x',
    generic: 'generic',
    unknown: 'unknown',
    apple_podcasts: 'apple_podcasts',
    applepodcasts: 'apple_podcasts',
    applepodcast: 'apple_podcasts',
    zhihu: 'zhihu',
    bluesky: 'bluesky',
    rumble: 'rumble',
    snapchat: 'snapchat',
    coub: 'coub',
    imgur: 'imgur',
    odysee: 'odysee',
    lbry: 'odysee',
    rutube: 'rutube',
}

const AUDIO_EXTRACTION_PLATFORMS = new Set<CanonicalPlatform>([
    'douyin',
    'threads',
    'weibo',
    'xiaohongshu',
    'tiktok',
    'instagram',
    'x',
])

export function normalizePlatform(platform?: string | null): CanonicalPlatform {
    if (!platform) {
        return 'unknown'
    }

    const key = platform.trim().toLowerCase()
    return Object.hasOwn(PLATFORM_ALIASES, key) ? PLATFORM_ALIASES[key] : 'unknown'
}

export function getPlatformLabel(
    platform: string | null | undefined,
    dict: Pick<Dictionary, 'history' | 'guide'>
): string {
    const canonical = normalizePlatform(platform)
    switch (canonical) {
        case 'bilibili':
            return dict.history.platforms.bilibili
        case 'bilibili_tv':
            return dict.history.platforms.bilibiliTv
        case 'dailymotion':
            return dict.history.platforms.dailymotion
        case 'douyin':
            return dict.history.platforms.douyin
        case 'kuaishou':
            return dict.history.platforms.kuaishou
        case 'newgrounds':
            return dict.history.platforms.newgrounds
        case 'okru':
            return dict.history.platforms.okru
        case 'pinterest':
            return dict.history.platforms.pinterest
        case 'reddit':
            return dict.history.platforms.reddit
        case 'soundcloud':
            return dict.history.platforms.soundcloud
        case 'streamable':
            return dict.history.platforms.streamable
        case 'twitch':
            return dict.history.platforms.twitch
        case 'tumblr':
            return dict.history.platforms.tumblr
        case 'youtube':
            return dict.history.platforms.youtube
        case 'telegram':
            return dict.history.platforms.telegram
        case 'threads':
            return dict.history.platforms.threads
        case 'vk':
            return dict.history.platforms.vk
        case 'vimeo':
            return dict.history.platforms.vimeo
        case 'wechat':
            return dict.history.platforms.wechat
        case 'niconico':
            return dict.history.platforms.niconico
        case 'weibo':
            return dict.history.platforms.weibo
        case 'xiaohongshu':
            return dict.history.platforms.xiaohongshu
        case 'tiktok':
            return dict.history.platforms.tiktok
        case 'instagram':
            return dict.history.platforms.instagram
        case 'x':
            return dict.history.platforms.x
        case 'apple_podcasts':
            return dict.guide.platformSupport.applePodcasts.name
        case 'zhihu':
        case 'bluesky':
        case 'rumble':
        case 'snapchat':
        case 'coub':
        case 'imgur':
        case 'odysee':
        case 'rutube':
            return dict.guide.platformSupport[canonical].name
        case 'generic':
            return dict.history.platforms.generic
        default:
            return dict.history.platforms.unknown
    }
}

export function getPlatformBadge(
    platform: string | null | undefined,
    dict: Pick<Dictionary, 'history' | 'guide'>
) {
    return {
        text: getPlatformLabel(platform, dict),
    }
}

export function supportsAudioExtraction(platform: string | null | undefined): boolean {
    return AUDIO_EXTRACTION_PLATFORMS.has(normalizePlatform(platform))
}
