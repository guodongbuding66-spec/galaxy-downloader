import type { DocumentTextScope, EmbeddedVideoInfo, UnifiedParseResultImage } from '@/lib/types'
import { decodeDocumentEntities, documentHttpUrl, documentSrcset } from './document-source-url'
import { inspectPublicStaticDocument } from './document-public-body'
import { extractGutenbergBookFragment, isGutenbergBookSource } from '@/lib/document-markdown'
import { extractPinterestPin, isPinterestSource } from '@/lib/pinterest-pin'
import { isTikTokPhotoPlaceholder } from '@/lib/tiktok-photo'
import { isKuaishouMarketingShell } from '@/lib/document-media-priority'
import { extractHomeDepotProduct, homeDepotProductId } from './home-depot-product'

export type WebDocumentType = 'post' | 'article' | 'product' | 'gallery' | 'webpage'

export interface ParsedWebDocument {
    title: string
    description: string
    textContent: string
    markdownContent?: string
    textScope?: DocumentTextScope
    publicBodyRestricted?: boolean
    author?: string
    publishedAt?: string
    siteName?: string
    platform: string
    documentType: WebDocumentType
    images: UnifiedParseResultImage[]
    videos: EmbeddedVideoInfo[]
}

const MAX_IMAGES = 120
const MAX_VIDEOS = 30
const MAX_JSON_NODES = 20_000

const IMAGE_KEY_RE = /(?:^|_)(?:image|images|imageurl|image_url|img|pic|picture|photo|photos|poster|thumbnail|cover|src)(?:$|_)/i
const VIDEO_KEY_RE = /(?:^|_)(?:video|videos|videourl|video_url|contenturl|content_url|playurl|play_url|playaddr|play_addr|streamurl|stream_url|src|url)(?:$|_)/i
const TEXT_KEY_RE = /^(?:description|desc|caption|content|content_text|text|summary)$/i
const TITLE_KEY_RE = /^(?:name|title|headline)$/i
const AUTHOR_KEY_RE = /^(?:author|authorname|author_name|nickname|user_name|username)$/i
const DATE_KEY_RE = /^(?:datepublished|date_published|publishdate|publish_date|publishedat|published_at|uploadDate)$/i
const IMAGE_EXT_RE = /\.(?:avif|bmp|gif|jpe?g|png|webp)(?:$|[?#])/i
const VIDEO_EXT_RE = /\.(?:m4v|mov|mp4|webm)(?:$|[?#])/i
const TRACKING_ASSET_RE = /(?:sprite|favicon|icon[-_/]|logo[-_/]|avatar[-_/]|badge|placeholder|loading|spacer|pixel)[^/]*\.(?:gif|jpe?g|png|webp)/i
const EXTENSIONLESS_IMAGE_HOST_RE = /(?:^|\.)(?:mmbiz\.qpic\.cn|qpic\.cn|douyinpic\.com|xhscdn\.com|alicdn\.com|shopifycdn\.net|fbcdn\.net|cdninstagram\.com|twimg\.com|redd\.it|pinimg\.com)$/i

function decodeHtml(value: string): string {
    return decodeDocumentEntities(value)
        .replace(/\\u0026/gi, '&')
        .replace(/\\u003d/gi, '=')
        .replace(/\\u002f/gi, '/')
        .replace(/\\\//g, '/')
}

function cleanText(value: string): string {
    return decodeHtml(value)
        .replace(/<br\s*\/?\s*>/gi, '\n')
        .replace(/<\/(?:p|div|section|article|li|h[1-6]|blockquote)>/gi, '\n')
        .replace(/<[^>]+>/g, ' ')
        .replace(/[\t\f\v ]+/g, ' ')
        .replace(/\s*\n\s*/g, '\n')
        .replace(/\n{3,}/g, '\n\n')
        .trim()
}

function attrMap(tag: string): Record<string, string> {
    const result: Record<string, string> = Object.create(null)
    const re = /([:\w-]+)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))/g
    for (const match of tag.matchAll(re)) {
        const key=match[1]!.toLowerCase()
        if(!(key in result))result[key] = decodeDocumentEntities(match[2] ?? match[3] ?? match[4] ?? '')
    }
    return result
}

function absoluteHttpUrl(raw: string | undefined, base: URL): string | null {
    return documentHttpUrl(raw, base)
}

function metaValues(html: string, key: string): string[] {
    const result: string[] = []
    for (const match of html.matchAll(/<meta\b[^>]*>/gi)) {
        const attrs = attrMap(match[0])
        const identity = (attrs.property || attrs.name || attrs.itemprop || '').toLowerCase()
        if (identity === key.toLowerCase() && attrs.content) result.push(attrs.content)
    }
    return result
}

function firstMeta(html: string, keys: string[]): string {
    for (const key of keys) {
        const value = metaValues(html, key)[0]
        if (value?.trim()) return cleanText(value)
    }
    return ''
}

function pageTitle(html: string): string {
    const meta = firstMeta(html, ['og:title', 'twitter:title'])
    if (meta) return meta
    return cleanText(html.match(/<title\b[^>]*>([\s\S]*?)<\/title>/i)?.[1] || '')
}

// OpenGraph audio/video types, typed streams and explicit audio source
// metadata distinguish a media page from an image/article thumbnail.
function declaresPlayableMedia(base: URL, html: string): boolean {
    if (metaValues(html, 'og:type').some(value => /^(?:music|audio|video)(?:[.:]|$)/i.test(value.trim()))) return true
    if (['og:audio:type', 'og:video:type', 'twitter:player:stream:content_type'].some(key =>
        metaValues(html, key).some(value => /^(?:audio|video)\//i.test(value.trim())))) return true
    return ['og:audio', 'og:audio:url', 'og:audio:secure_url'].some(key =>
        metaValues(html, key).some(value => absoluteHttpUrl(value, base) !== null))
}

// Odysee serves OpenGraph poster cards for audio and video claims too.
// When the page explicitly declares playable media, defer to the dedicated
// parser rather than returning only the poster as a successful image note.
// Image and text claims without a playback declaration still use documents.
function isOdyseePlaybackDocument(base: URL, html: string): boolean {
    if (!hostMatches(base.hostname.toLowerCase(), 'odysee.com')) return false
    if (declaresPlayableMedia(base, html)) return true
    // A real-duration Odysee player embed may declare only text/html.
    const player = metaValues(html, 'twitter:card').some(value => value.trim().toLowerCase() === 'player')
    const duration = metaValues(html, 'og:video:duration').some(value => /^\d+(?:\.\d+)?$/.test(value.trim()) && Number(value) > 0)
    const embed = ['og:video', 'og:video:url', 'og:video:secure_url', 'twitter:player'].some(key =>
        metaValues(html, key).some(value => {
            try {
                const url = new URL(value, base)
                return hostMatches(url.hostname.toLowerCase(), 'odysee.com') && /^\/\$\/embed\//.test(decodeURIComponent(url.pathname))
            } catch { return false }
        }))
    return player && duration && embed
}

function uniquePush(list: string[], seen: Set<string>, value: string | null, limit: number) {
    if (!value || list.length >= limit || seen.has(value)) return
    seen.add(value)
    list.push(value)
}

function looksLikeImage(url: string, key = ''): boolean {
    if (TRACKING_ASSET_RE.test(url)) return false
    if (VIDEO_EXT_RE.test(url)) return false
    if (IMAGE_EXT_RE.test(url)) return true
    try {
        if (EXTENSIONLESS_IMAGE_HOST_RE.test(new URL(url).hostname.toLowerCase())) return true
    } catch {
        // absoluteHttpUrl validates URLs before this helper is called.
    }
    return /(?:src|image|img|photo|pic|cover|poster|thumbnail)/i.test(key)
        && /(?:image|img|photo|pic|qpic|alicdn|cloudfront|cdn|media)/i.test(url)
}

function looksLikeVideo(url: string, key = ''): boolean {
    if (VIDEO_EXT_RE.test(url)) return true
    return VIDEO_KEY_RE.test(key) && /(?:video|vod|media|stream|play)/i.test(url) && !/\.(?:jpe?g|png|webp|gif)(?:$|[?#])/i.test(url)
}

function parseJsonCandidate(raw: string): unknown | null {
    const candidates = [raw.trim()]
    if (/%(?:7b|5b)/i.test(raw)) {
        try {
            candidates.push(decodeURIComponent(raw.trim()))
        } catch {
            // Ignore malformed percent-encoding.
        }
    }
    for (const candidate of candidates) {
        const normalized = candidate.replace(/^<!--|-->$/g, '').trim()
        if (!normalized || !/^[\[{]/.test(normalized)) continue
        try {
            return JSON.parse(normalized)
        } catch {
            // Some hydration payloads wrap JSON in one quoted string.
            try {
                const parsed = JSON.parse(`"${normalized.replace(/"/g, '\\"')}"`)
                if (typeof parsed === 'string') return JSON.parse(parsed)
            } catch {
                // Keep trying other script blocks.
            }
        }
    }
    return null
}

function parseHydrationAssignment(raw: string): unknown | null {
  // Only a single known assignment containing JSON (plus bare undefined values).
  // No evaluation, function calls, comments, arbitrary JS or property access.
  const match=raw.match(/^(?:window\.)?__(?:INITIAL_STATE|INITIAL_DATA)__\s*=\s*([\s\S]+?)\s*;?\s*$/);
  if(!match)return null;
  const body=match[1].trim();
  if(body.length>2500000||!body.startsWith("{"))return null;
  let quoted=false,escaped=false,start=0;
  const pieces: string[]=[];
  for(let i=0;i<body.length;i++){
    const c=body[i];
    if(quoted){if(escaped)escaped=false;else if(c==="\\")escaped=true;else if(c==='"')quoted=false;continue;}
    if(c==='"'){quoted=true;continue;}
    if(c==="u"&&body.startsWith("undefined",i)&&/[:\[,]\s*$/.test(body.slice(Math.max(0,i-128),i))&&/^\s*[,}\]]/.test(body.slice(i+9,i+137))){
      pieces.push(body.slice(start,i),"null");i+=8;start=i+1;
    }
  }
  pieces.push(body.slice(start));
  try{const value=JSON.parse(pieces.join(""));return value&&typeof value==="object"&&!Array.isArray(value)?value:null;}catch{return null;}
}

function scriptJsonValues(html: string): unknown[] {
    const result: unknown[] = []
    for (const match of html.matchAll(/<script\b([^>]*)>([\s\S]*?)<\/script>/gi)) {
        const attrs = attrMap(match[1] || '')
        const body = (match[2] || '').trim()
        if (!body || body.length > 2_500_000) continue
        if (result.length >= 30) break
        const assigned = parseHydrationAssignment(body)
        if (assigned !== null) { result.push(assigned); continue }
        const likelyJson = /json/i.test(attrs.type || '')
            || /(?:__next_data__|serialized-server-data|render_data|__initial_state__|__data__|product)/i.test(attrs.id || '')
            || /^[\[{]/.test(body)
            || /^%7b|^%5b/i.test(body)
        if (!likelyJson) continue
        const value = parseJsonCandidate(body)
        if (value !== null) result.push(value)
    }
    return result
}

function collectJsonData(
    value: unknown,
    base: URL,
    images: string[],
    imageSeen: Set<string>,
    videos: string[],
    videoSeen: Set<string>,
): { title: string; description: string; author: string; publishedAt: string } {
    let title = ''
    let description = ''
    let author = ''
    let publishedAt = ''
    const stack: Array<{ value: unknown; key: string }> = [{ value, key: '' }]
    let visited = 0

    while (stack.length && visited < MAX_JSON_NODES) {
        const current = stack.pop()!
        visited += 1
        if (typeof current.value === 'string') {
            const raw = current.value.trim()
            if (!raw) continue
            if (!title && TITLE_KEY_RE.test(current.key) && raw.length < 300) title = cleanText(raw)
            if (!description && TEXT_KEY_RE.test(current.key) && raw.length < 20_000) description = cleanText(raw)
            if (!author && AUTHOR_KEY_RE.test(current.key) && raw.length < 200) author = cleanText(raw)
            if (!publishedAt && DATE_KEY_RE.test(current.key) && raw.length < 100) publishedAt = cleanText(raw)
            const url = absoluteHttpUrl(raw, base)
            if (url && looksLikeImage(url, current.key)) uniquePush(images, imageSeen, url, MAX_IMAGES)
            if (url && looksLikeVideo(url, current.key)) uniquePush(videos, videoSeen, url, MAX_VIDEOS)
            continue
        }
        if (!current.value || typeof current.value !== 'object') continue
        if (Array.isArray(current.value)) {
            for (let index = current.value.length - 1; index >= 0; index -= 1) {
                stack.push({ value: current.value[index], key: current.key })
            }
            continue
        }
        for (const [key, child] of Object.entries(current.value as Record<string, unknown>)) {
            stack.push({ value: child, key })
        }
    }
    return { title, description, author, publishedAt }
}

function extractElementMedia(html: string, base: URL, images: string[], imageSeen: Set<string>, videos: string[], videoSeen: Set<string>) {
    for (const match of html.matchAll(/<(?:img|source)\b[^>]*>/gi)) {
        const attrs = attrMap(match[0])
        for (const key of ['data-src', 'data-original', 'data-lazy-src', 'data-actualsrc', 'src']) {
            const url = absoluteHttpUrl(attrs[key], base)
            if (url && looksLikeImage(url, key)) uniquePush(images, imageSeen, url, MAX_IMAGES)
        }
        const srcset = documentSrcset(attrs.srcset, base)[0]?.url
        if (srcset && looksLikeImage(srcset, 'srcset')) uniquePush(images, imageSeen, srcset, MAX_IMAGES)
    }
    for (const match of html.matchAll(/<(?:video|source|a)\b[^>]*>/gi)) {
        const attrs = attrMap(match[0])
        for (const key of ['src', 'data-src', 'href']) {
            const url = absoluteHttpUrl(attrs[key], base)
            if (url && looksLikeVideo(url, key)) uniquePush(videos, videoSeen, url, MAX_VIDEOS)
        }
    }
}

function wechatArticleText(html: string): string {
    const marker = html.search(/\bid=["']js_content["']/i)
    if (marker < 0) return ''
    const start = html.lastIndexOf('<', marker)
    if (start < 0) return ''
    const tail = html.slice(start)
    const endCandidates = [
        tail.search(/<script\b/i),
        tail.search(/\bid=["']js_toobar3["']/i),
        tail.search(/\bclass=["'][^"']*rich_media_tool/i),
    ].filter((value) => value > 0)
    const end = endCandidates.length ? Math.min(...endCandidates) : Math.min(tail.length, 2_000_000)
    return cleanText(tail.slice(0, end))
}

function hostMatches(host: string, domain: string): boolean {
    return host === domain || host.endsWith(`.${domain}`)
}

function classifyPlatform(base: URL, html: string): { platform: string; documentType: WebDocumentType } {
    const host = base.hostname.toLowerCase()
    if (hostMatches(host, 'xiaohongshu.com') || host === 'xhslink.com') return { platform: 'xiaohongshu', documentType: 'post' }
    if (hostMatches(host, 'douyin.com')) return { platform: 'douyin', documentType: 'post' }
    if (hostMatches(host, 'instagram.com')) return { platform: 'instagram', documentType: 'post' }
    if (hostMatches(host, 'tiktok.com')) return { platform: 'tiktok', documentType: 'post' }
    if (hostMatches(host, 'twitter.com') || hostMatches(host, 'x.com')) return { platform: 'x', documentType: 'post' }
    if (hostMatches(host, 'reddit.com') || hostMatches(host, 'redd.it')) return { platform: 'reddit', documentType: 'post' }
    if (hostMatches(host, 'pinterest.com') || hostMatches(host, 'pin.it')) return { platform: 'pinterest', documentType: 'post' }
    if (hostMatches(host, 'threads.net') || hostMatches(host, 'threads.com')) return { platform: 'threads', documentType: 'post' }
    if (hostMatches(host, 'tumblr.com')) return { platform: 'tumblr', documentType: 'post' }
    if (hostMatches(host, 'weibo.com') || hostMatches(host, 'weibo.cn')) return { platform: 'weibo', documentType: 'post' }
    if (hostMatches(host, 't.me') || hostMatches(host, 'telegram.me')) return { platform: 'telegram', documentType: 'post' }
    if (hostMatches(host, 'mp.weixin.qq.com') || hostMatches(host, 'weixin.qq.com')) return { platform: 'wechat', documentType: 'article' }
    if (/(^|\.)amazon\./.test(host) || host.includes('.amazon.')) return { platform: 'amazon', documentType: 'product' }
    if (/(^|\.)ebay\./.test(host) || host.includes('.ebay.')) return { platform: 'ebay', documentType: 'product' }
    if (/(^|\.)aliexpress\./.test(host) || host.includes('.aliexpress.')) return { platform: 'aliexpress', documentType: 'product' }
    if (hostMatches(host, 'alibaba.com')) return { platform: 'alibaba', documentType: 'product' }
    if (/shopify/i.test(html) || /cdn\.shopify\.com/i.test(html)) return { platform: 'shopify', documentType: 'product' }
    if (/<article\b/i.test(html)) return { platform: 'generic', documentType: 'article' }
    return { platform: 'generic', documentType: 'webpage' }
}

function pageDeclaresVideo(html: string, usefulVideos: string[]): boolean {
    if (usefulVideos.length > 0) return true
    const ogType = firstMeta(html, ['og:type']).toLowerCase()
    if (ogType.includes('video')) return true
    return /(?:"is_video"\s*:\s*true|"media_type"\s*:\s*2|"product_type"\s*:\s*"video"|"__typename"\s*:\s*"(?:GraphVideo|Video)")/i.test(html)
}

/** Commons File: pages describe one named asset, not a page-wide gallery.
 * Match only an actual link to its raster original on the upload host. Never
 * turn the HTML description URL, license icons, other filenames or srcset
 * thumbnails into downloadable items. Missing/unsupported originals fail
 * closed here instead of falling through to a noisy generic image scan. */
function commonsRasterFileName(base: URL): string | null {
    if (base.hostname.toLowerCase() !== 'commons.wikimedia.org') return null
    try {
        const path = decodeURIComponent(base.pathname)
        const title = path.startsWith('/wiki/') ? path.slice('/wiki/'.length)
            : path === '/w/index.php' ? base.searchParams.get('title') || '' : ''
        const match = title.match(/^File:(.+\.(?:avif|bmp|gif|jpe?g|png|webp))$/i)
        return match?.[1]?.replace(/ /g, '_') || null
    } catch {
        return null
    }
}

function extractCommonsRasterFile(base: URL, html: string, filename: string): ParsedWebDocument | null {
    let original: string | undefined
    for (const tag of html.matchAll(/<a\b[^>]*>/gi)) {
        const { href } = attrMap(tag[0])
        if (!href) continue
        // Unlike the generic srcset decoder, an original filename may contain
        // literal commas. Resolve the actual anchor without splitting it.
        try {
            const url = new URL(href, base)
            if (url.protocol !== 'https:' || url.hostname !== 'upload.wikimedia.org'
                || url.port || url.username || url.password) continue
            const path = url.pathname.match(/^\/wikipedia\/commons\/([a-f0-9])\/([a-f0-9]{2})\/([^/]+)$/i)
            if (!path || path[2]![0] !== path[1]) continue
            if (decodeURIComponent(path[3]!).replace(/ /g, '_') !== filename) continue
            // The named original is a public original file path. Exclude the
            // page's tracking parameters and thumbnail variations.
            url.search = ''
            url.hash = ''
            original = url.toString()
            break
        } catch {
            // Ignore malformed or unrelated anchors.
        }
    }
    if (!original) return null
    const description = firstMeta(html, ['og:description', 'twitter:description', 'description'])
    return {
        title: pageTitle(html) || filename.replace(/_/g, ' '),
        description,
        textContent: description,
        author: firstMeta(html, ['author', 'article:author']) || undefined,
        publishedAt: firstMeta(html, ['article:published_time', 'date', 'pubdate']) || undefined,
        siteName: firstMeta(html, ['og:site_name', 'application-name']) || 'Wikimedia Commons',
        platform: 'generic',
        documentType: 'gallery',
        images: [{ index: 1, url: original, downloadUrl: original }],
        videos: [],
    }
}

function pexelsPhotoId(base: URL): string | null {
    if (!['pexels.com', 'www.pexels.com'].includes(base.hostname.toLowerCase())) return null
    const match = base.pathname.match(/^\/(?:[a-z]{2}(?:-[a-z]{2})?\/)?photo\/(?:[^/]*-)?(\d+)\/?$/i)
    return match?.[1] || null
}

/** A Pexels photo page contains recommendations for many other photos.
 * Retain only explicitly exposed assets in the requested photo's CDN folder.
 * Prefer the unmodified original URL if present; otherwise keep the first
 * proven rendition instead of inventing an unadvertised source URL. */
export function selectPexelsPhotoSource(sourceUrl: string, candidates: string[]): string | null {
    let base: URL
    try { base = new URL(sourceUrl) } catch { return null }
    const id = pexelsPhotoId(base)
    if (!id) return null
    let rendition: string | null = null
    for (const candidate of candidates) {
        try {
            const image = new URL(candidate)
            if (image.protocol !== 'https:' || image.hostname !== 'images.pexels.com'
                || image.port || image.username || image.password) continue
            const path = image.pathname.match(/^\/photos\/(\d+)\/([^/]+\.(?:avif|bmp|gif|jpe?g|png|webp))$/i)
            if (!path || path[1] !== id || /[/\\]/.test(decodeURIComponent(path[2]!))) continue
            image.hash = ''
            if (!image.search) return image.toString()
            rendition ||= image.toString()
        } catch {
            // Ignore unrelated and malformed candidate URLs.
        }
    }
    return rendition
}

function extractGutenbergBook(base: URL, html: string): ParsedWebDocument | null {
    const fragment = extractGutenbergBookFragment(base.toString(), html)
    if (!fragment) return null
    const textContent = cleanText(fragment.replace(/<(?:script|style|noscript)\b[^>]*>[\s\S]*?<\/(?:script|style|noscript)>/gi, ''))
    if (textContent.length < 20) return null
    const images: string[] = []
    extractElementMedia(fragment, base, images, new Set(), [], new Set())
    return {
        title: pageTitle(html) || firstMeta(html, ['dc.title']) || base.hostname,
        description: firstMeta(html, ['og:description', 'description']) || textContent.slice(0, 1200),
        textContent,
        author: firstMeta(html, ['dc.creator', 'author']) || undefined,
        siteName: firstMeta(html, ['og:site_name']) || 'Project Gutenberg',
        platform: 'generic',
        documentType: 'article',
        images: images.map((url, index) => ({ index: index + 1, url, downloadUrl: url })),
        videos: [],
    }
}

function imgurGalleryId(base: URL): string | null {
    if (!['imgur.com', 'www.imgur.com'].includes(base.hostname.toLowerCase())) return null
    const match = base.pathname.match(/^\/(?:gallery|a)\/(?:[^/]+-)?([a-zA-Z0-9]{5,15})\/?$/)
    return match?.[1] || null
}

function recordValue(value: unknown): Record<string, unknown> | null {
    return value !== null && typeof value === 'object' && !Array.isArray(value)
        ? value as Record<string, unknown> : null
}

function stringValue(value: unknown): string {
    return typeof value === 'string' ? cleanText(value) : ''
}

/** Imgur gallery/album markup contains page-wide covers and recommended posts.
 * The public page's primary postDataJSON is the authoritative ordered gallery.
 * Parse the escaped JSON string strictly (never evaluate code), require its
 * current post ID, and expose only declared raster originals from the exact
 * Imgur CDN. Video records cannot masquerade as images: a mixed or
 * unverified gallery declines this image-only path so the normal media parser
 * can handle it instead of silently dropping entries. */
function extractImgurGallery(html: string, id: string): ParsedWebDocument | null {
    const rasterMime: Record<string, RegExp> = {
        'image/jpeg': /^jpe?g$/i, 'image/png': /^png$/i, 'image/gif': /^gif$/i,
        'image/webp': /^webp$/i, 'image/avif': /^avif$/i, 'image/bmp': /^bmp$/i,
    }
    for (const script of html.matchAll(/<script\b[^>]*>([\s\S]*?)<\/script>/gi)) {
        const raw = (script[1] || '').trim()
        if (!raw || raw.length > 2_500_000) continue
        const assignment = raw.match(/^window\.postDataJSON\s*=\s*("(?:\\.|[^"\\])*")\s*;?\s*$/)
        if (!assignment) continue
        let post: Record<string, unknown> | null
        try { post = recordValue(JSON.parse(JSON.parse(assignment[1]!))) } catch { continue }
        if (!post || post.id !== id || !Array.isArray(post.media) || post.privacy === 'private') continue
        if (!post.media.length || post.media.length > MAX_IMAGES) return null
        const images: UnifiedParseResultImage[] = []
        const seen = new Set<string>()
        const captions: string[] = []
        for (const entry of post.media) {
            const media = recordValue(entry)
            if (!media || media.type !== 'image' || typeof media.id !== 'string' || typeof media.url !== 'string'
                || !/^[a-zA-Z0-9]{5,15}$/.test(media.id)) return null
            const mime = typeof media.mime_type === 'string' ? media.mime_type.toLowerCase() : ''
            const extension = Object.prototype.hasOwnProperty.call(rasterMime, mime) ? rasterMime[mime] : undefined
            if (!extension) return null
            try {
                const url = new URL(media.url)
                const path = url.pathname.match(/^\/([a-zA-Z0-9]{5,15})\.([a-zA-Z0-9]{2,5})$/)
                if (url.protocol !== 'https:' || url.hostname !== 'i.imgur.com' || url.port || url.username || url.password
                    || !path || path[1] !== media.id || !extension.test(path[2]!)) return null
                if (typeof media.ext === 'string' && !extension.test(media.ext.replace(/^\./, ''))) return null
                if (seen.has(media.id)) continue
                url.hash = ''
                seen.add(media.id)
                const source = url.toString()
                images.push({ index: images.length + 1, url: source, downloadUrl: source })
                const description = stringValue(recordValue(media.metadata)?.description)
                if (description && !captions.includes(description)) captions.push(description)
            } catch {
                // Do not silently omit a malformed primary media entry.
                return null
            }
        }
        if (!images.length) return null
        const description = stringValue(post.description)
        const textContent = [...new Set([description, ...captions].filter(Boolean))].join('\n\n')
        return {
            title: stringValue(post.title) || pageTitle(html) || id,
            description: description || captions[0] || '',
            textContent,
            author: stringValue(recordValue(post.account)?.username) || undefined,
            publishedAt: stringValue(post.created_at) || undefined,
            siteName: 'Imgur',
            platform: 'generic',
            documentType: 'gallery',
            images,
            videos: [],
        }
    }
    return null
}

function threadsPostIdentity(url: URL): string | null {
    const host = url.hostname.toLowerCase()
    if (!['threads.com', 'www.threads.com', 'threads.net', 'www.threads.net'].includes(host)) return null
    const match = url.pathname.match(/^\/@([^/]+)\/post\/([a-zA-Z0-9_-]+)\/?$/)
    return match ? `${match[1]!.toLowerCase()}:${match[2]!}` : null
}

function isThreadsUiAsset(raw: string): boolean {
    try {
        const url = new URL(raw)
        const host = url.hostname.toLowerCase()
        return (host.startsWith('static.') && (hostMatches(host, 'cdninstagram.com') || hostMatches(host, 'fbcdn.net')))
            || /(?:^|\/)rsrc\.php(?:\/|$)/i.test(url.pathname)
            || url.pathname === '/' || /\.(?:css|js|mjs)(?:$|\/)/i.test(url.pathname)
            || Boolean(threadsPostIdentity(url))
            || TRACKING_ASSET_RE.test(raw)
    } catch {
        return true
    }
}

/** A login/error/marketing shell is not the requested social post. Require
 * explicit identity from canonical metadata or a matching post record, then
 * collect only that post's caption and media. In particular, never scan
 * page-wide UI assets or recommendations to manufacture a successful result. */
function extractThreadsPost(base: URL, html: string, identity: string): ParsedWebDocument | null {
    const samePost = (raw: unknown): boolean => {
        if (typeof raw !== 'string') return false
        try { return threadsPostIdentity(new URL(raw, base)) === identity } catch { return false }
    }
    const metadataIdentity = [...metaValues(html, 'og:url'), ...metaValues(html, 'twitter:url')].some(samePost)
        || [...html.matchAll(/<link\b[^>]*>/gi)].some(tag => {
            const attrs = attrMap(tag[0])
            return attrs.rel?.toLowerCase() === 'canonical' && samePost(attrs.href)
        })
    const shortcode = identity.slice(identity.indexOf(':') + 1)
    const images: string[] = []
    const videos: string[] = []
    const imageSeen = new Set<string>()
    const videoSeen = new Set<string>()
    let title = ''
    let description = ''
    let author = ''
    let publishedAt = ''
    let found = false
    const queue: unknown[] = scriptJsonValues(html)
    let visited = 0
    while (queue.length && visited++ < MAX_JSON_NODES) {
        const value = queue.pop()
        if (Array.isArray(value)) {
            for (const child of value) queue.push(child)
            continue
        }
        const post = recordValue(value)
        if (!post) continue
        const username = stringValue(recordValue(post.user)?.username)
        const requestedUser = identity.slice(0, identity.indexOf(':'))
        const directId = (post.shortcode === shortcode || post.code === shortcode)
            && (!username || username.toLowerCase() === requestedUser)
        const targetRecord = directId || [post.permalink, post.url].some(samePost)
        if (targetRecord) {
            found = true
            // A target object can itself include replies, related/recommended
            // posts and profile avatars. Read only explicit primary media
            // fields; never descend through the complete target record.
            collectJsonData({
                images: [post.image, post.images, post.image_versions2, post.display_url, post.thumbnail_url],
                videos: [post.video, post.videos, post.video_url, post.video_versions],
                media: [post.media, post.carousel_media],
            }, base, images, imageSeen, videos, videoSeen)
            const caption = recordValue(post.caption)
            title ||= stringValue(post.title)
            description ||= stringValue(caption?.text) || stringValue(post.text) || stringValue(post.description)
            author ||= username
            publishedAt ||= stringValue(post.created_at) || stringValue(post.published_at)
            continue
        }
        for (const child of Object.values(post)) queue.push(child)
    }
    if (!metadataIdentity && !found) return null
    if (metadataIdentity) {
        // These OG URLs refer to the verified current post, unlike page-wide
        // scripts, CSS, avatars and suggested posts in a discovery shell.
        for (const key of ['og:image', 'twitter:image', 'twitter:image:src']) {
            for (const raw of metaValues(html, key)) {
                const url = absoluteHttpUrl(raw, base)
                if (url && looksLikeImage(url, 'image')) uniquePush(images, imageSeen, url, MAX_IMAGES)
            }
        }
        for (const key of ['og:video', 'og:video:url', 'og:video:secure_url', 'twitter:player:stream']) {
            for (const raw of metaValues(html, key)) {
                const url = absoluteHttpUrl(raw, base)
                if (url && looksLikeVideo(url, key)) uniquePush(videos, videoSeen, url, MAX_VIDEOS)
            }
        }
        title ||= pageTitle(html)
        description ||= firstMeta(html, ['og:description', 'twitter:description', 'description'])
        author ||= firstMeta(html, ['author', 'article:author'])
        publishedAt ||= firstMeta(html, ['article:published_time'])
    }
    const validImages = images.filter(url => !isThreadsUiAsset(url))
    const validVideos = videos.filter(url => !isThreadsUiAsset(url) && VIDEO_EXT_RE.test(url))
    const placeholder = /^(?:threads(?: by instagram)?|instagram|log in|sign in|sign up|join threads|登录|登入|请登录|無標題|无标题)$/i
    if ((!found && placeholder.test(description.trim()))
        || (!found && !validImages.length && !validVideos.length
            && /^(?:say more with threads|join (?:the conversation on )?threads|welcome to threads|threads is (?:a|an) (?:app|platform|place)|log in (?:or sign up )?(?:to|for) threads|sign (?:in|up) (?:to|for) threads|create an account on threads)\b/i.test(description.trim()))) description = ''
    if (!validImages.length && !validVideos.length && !description.trim()) return null
    if (!title || placeholder.test(title.trim())) title = description.slice(0, 120) || 'Threads post'
    return {
        title,
        description,
        textContent: description,
        author: author || undefined,
        publishedAt: publishedAt || undefined,
        siteName: 'Threads',
        platform: 'threads',
        documentType: 'post',
        images: validImages.map((url, index) => ({ index: index + 1, url, downloadUrl: url })),
        videos: validVideos.map((url, index) => ({
            id: `threads-video-${index + 1}`,
            title: `${title} · ${index + 1}`,
            downloadVideoUrl: url, originDownloadVideoUrl: url,
            downloadAudioUrl: null, originDownloadAudioUrl: null,
            videoAudioMode: 'muxed',
            mediaActions: { video: 'direct-download', audio: 'extract-audio' },
        })),
    }
}

export function extractWebDocumentFromHtml(sourceUrl: string, html: string): ParsedWebDocument | null {
    let base: URL
    try {
        base = new URL(sourceUrl)
    } catch {
        return null
    }

    if (homeDepotProductId(base)) return extractHomeDepotProduct(base, html)
    if (isPinterestSource(base)) return extractPinterestPin(base, html)
    if (isOdyseePlaybackDocument(base, html)) return null
    const threadsIdentity = threadsPostIdentity(base)
    if (threadsIdentity) return extractThreadsPost(base, html, threadsIdentity)
    if (['threads.com', 'www.threads.com', 'threads.net', 'www.threads.net'].includes(base.hostname.toLowerCase())) return null

    const imgurId = imgurGalleryId(base)
    if (imgurId) return extractImgurGallery(html, imgurId)

    if (isGutenbergBookSource(sourceUrl)) return extractGutenbergBook(base, html)

    const commonsFile = commonsRasterFileName(base)
    if (commonsFile) return extractCommonsRasterFile(base, html, commonsFile)

    const images: string[] = []
    const videos: string[] = []
    const imageSeen = new Set<string>()
    const videoSeen = new Set<string>()

    for (const key of ['og:image', 'twitter:image', 'twitter:image:src']) {
        for (const raw of metaValues(html, key)) uniquePush(images, imageSeen, absoluteHttpUrl(raw, base), MAX_IMAGES)
    }
    for (const key of ['og:video', 'og:video:url', 'og:video:secure_url', 'twitter:player:stream']) {
        for (const raw of metaValues(html, key)) {
            const url = absoluteHttpUrl(raw, base)
            if (url && looksLikeVideo(url, key)) uniquePush(videos, videoSeen, url, MAX_VIDEOS)
        }
    }

    let jsonTitle = ''
    let jsonDescription = ''
    let jsonAuthor = ''
    let jsonPublishedAt = ''
    for (const payload of scriptJsonValues(html)) {
        const found = collectJsonData(payload, base, images, imageSeen, videos, videoSeen)
        jsonTitle ||= found.title
        jsonDescription ||= found.description
        jsonAuthor ||= found.author
        jsonPublishedAt ||= found.publishedAt
    }

    extractElementMedia(html, base, images, imageSeen, videos, videoSeen)

    const classification = classifyPlatform(base, html)
    let title = pageTitle(html) || jsonTitle || base.hostname
    const metaDescription = firstMeta(html, ['og:description', 'twitter:description', 'description'])
    let description = metaDescription || jsonDescription
    let author = firstMeta(html, ['author', 'article:author']) || jsonAuthor || undefined
    let publishedAt = firstMeta(html, ['article:published_time', 'date', 'pubdate']) || jsonPublishedAt || undefined
    let siteName = firstMeta(html, ['og:site_name', 'application-name']) || undefined
    const articleText = classification.platform === 'wechat' ? wechatArticleText(html) : ''
    // Scope the new extractor to generic pages, not social catalogs, product
    // metadata, Gutenberg, WeChat, or known media-specialized paths.
    const generic = classification.platform === 'generic'
        && (classification.documentType === 'article' || classification.documentType === 'webpage')
        && !pexelsPhotoId(base)
    const staticDocument = generic ? inspectPublicStaticDocument(base.toString(), html) : null
    if (staticDocument === 'restricted') {
        // Preserve a terminal indication for the route rather than treating a
        // login/paywall teaser or hidden content as a complete public article.
        return {
            title, description:metaDescription, textContent:'', author, publishedAt, siteName,
            platform:classification.platform, documentType:classification.documentType,
            publicBodyRestricted:true, images:[], videos:[],
        }
    }
    const publicBody=staticDocument?.body
    // Unconfirmed generic text can only be an explicitly announced public
    // meta summary. Never promote an opaque hydration content/text field.
    if(generic){
        description=staticDocument?.summary||''
        title=staticDocument?.title||base.hostname
        author=staticDocument?.author
        publishedAt=staticDocument?.publishedAt
        siteName=staticDocument?.siteName
    }
    const textContent = publicBody?.text || articleText || description
    // Static text/image collection never promotes generic hydrated/hidden
    // video guesses. Preserve the existing explicit media-first webpage path
    // only when actual public metadata declares it and no body was selected.
    const genericProduct=generic&&classification.documentType==='webpage'&&!publicBody&&Boolean(staticDocument?.productVideoUrls.length)
    const genericMedia=generic&&classification.documentType==='webpage'&&!publicBody&&Boolean(staticDocument?.mediaDeclared)
    const textScope:DocumentTextScope|undefined = generic&&!genericMedia&&!genericProduct ? (publicBody ? 'body' : 'summary') : undefined

    if (pexelsPhotoId(base)) {
        const photo = selectPexelsPhotoSource(base.toString(), images)
        if (!photo) return null
        return {
            title, description, textContent, author, publishedAt,
            siteName: siteName || 'Pexels',
            platform: 'generic',
            documentType: 'gallery',
            images: [{ index: 1, url: photo, downloadUrl: photo }],
            videos: [],
        }
    }

    const usefulImages = publicBody ? publicBody.images : (generic ? staticDocument?.images||[] : images).filter((url, index) => index === 0 || !TRACKING_ASSET_RE.test(url)).slice(0, MAX_IMAGES)
    const usefulVideos = (generic ? (genericProduct?staticDocument?.productVideoUrls||[]:genericMedia?staticDocument?.videoUrls||[]:[]) : videos).filter((url) => VIDEO_EXT_RE.test(url) || /(?:video|vod|media)/i.test(url)).slice(0, MAX_VIDEOS)

    if (isTikTokPhotoPlaceholder(base.toString(), { title, desc: description, textContent, images: usefulImages })) return null
    if (isKuaishouMarketingShell(base.toString(), { title, description, textContent, images: usefulImages, videos: usefulVideos })) return null

    // Unknown media-first hosts are not an allowlist problem. An explicitly
    // playable generic webpage with only a poster and no recognizable stream
    // must not steal the real media parse. Preserve genuine document pages,
    // product/galleries, and explicitly exposed direct video files.
    if (classification.platform === 'generic' && classification.documentType === 'webpage'
        && usefulImages.length <= 1 && declaresPlayableMedia(base, html)
        && !usefulVideos.some(url => VIDEO_EXT_RE.test(url))) {
        const typedStreamUrls = new Set(staticDocument?.typedVideoUrls||[])
        const hasTypedStream = usefulVideos.some(raw => {
            if (!typedStreamUrls.has(raw)) return false
            try {
                const candidate = new URL(raw)
                // A generic JSON candidate is not authenticated by an
                // unrelated typed OG field; the exact URL must match, and
                // ordinary player/HTML links still cannot count as streams.
                return candidate.href !== base.href && !/\.html?$/i.test(candidate.pathname)
                    && !/(?:^|\/)(?:embed|player)(?:\/|$)/i.test(candidate.pathname)
            } catch { return false }
        })
        if (!hasTypedStream) return null
    }

    // A post URL can contain either a gallery or a normal video. If the page
    // explicitly declares video and exposes no meaningful gallery, hand it back
    // to yt-dlp/the dedicated media parser instead of turning its poster into an
    // incorrect one-image document result. Mixed media carousels stay here.
    if (
        classification.documentType === 'post'
        && pageDeclaresVideo(html, usefulVideos)
        && usefulImages.length <= 1
    ) {
        return null
    }

    const hasDocumentSignal = Boolean(publicBody)||genericProduct || classification.documentType !== 'webpage'
        || usefulImages.length >= 2
        || (usefulImages.length >= 1 && textContent.length >= 20)
        || usefulVideos.length >= 1
    if (!hasDocumentSignal) return null

    return {
        title,
        description,
        textContent,
        ...(textScope ? {textScope} : {}),
        ...(publicBody ? {markdownContent:publicBody.markdown} : {}),
        author,
        publishedAt,
        siteName,
        platform: classification.platform,
        documentType: genericProduct?'product':classification.documentType,
        images: usefulImages.map((url, index) => ({ index: index + 1, url, downloadUrl: url })),
        videos: usefulVideos.map((url, index) => ({
            id: `document-video-${index + 1}`,
            title: `${title} · ${index + 1}`,
            downloadVideoUrl: url,
            originDownloadVideoUrl: url,
            downloadAudioUrl: null,
            originDownloadAudioUrl: null,
            videoAudioMode: 'muxed',
            mediaActions: { video: 'direct-download', audio: 'extract-audio' },
        })),
    }
}


/** Strict social gallery fallback: match the current post ID, not unrelated
 * feed recommendations, author avatars or a page-wide image scan. */
export function extractSocialPostFromHtml(sourceUrl: string, html: string): ParsedWebDocument | null {
    let base: URL
    try { base = new URL(sourceUrl) } catch { return null }
    const host = base.hostname.toLowerCase()
    const platform = hostMatches(host,'douyin.com') ? 'douyin' : hostMatches(host,'xiaohongshu.com') ? 'xiaohongshu' : ''
    if(!platform) return null
    const id = platform === 'douyin'
        ? base.pathname.match(/\/(?:note|video)\/(\d+)(?:\/|$)/)?.[1]
        : base.pathname.match(/\/(?:explore|discovery\/item)\/([a-f0-9]+)(?:\/|$)/i)?.[1]
    if(!id) return null
    const rec = (value: unknown): Record<string,unknown> | null => value && typeof value === 'object' && !Array.isArray(value) ? value as Record<string,unknown> : null
    const string = (value: unknown): string => typeof value === 'string' ? value.trim() : ''
    const asset = (value: unknown): string | null => {
        const raw=string(value)
        if(!raw || !/^https?:\/\//i.test(raw)) return null
        try {
            const url=new URL(raw)
            if(url.username||url.password)return null
            const h=url.hostname.toLowerCase()
            const allowed = platform==='douyin' ? ['douyinpic.com','douyincdn.com','byteimg.com','douyin.com'] : ['xhscdn.com','xiaohongshu.com']
            if(!allowed.some(domain=>hostMatches(h,domain)) || VIDEO_EXT_RE.test(url.pathname)) return null
            return url.href
        } catch { return null }
    }
    const list = (value: unknown): unknown[] => Array.isArray(value) ? value : value == null ? [] : [value]
    const getImage = (value: unknown): string | null => {
        if(typeof value==='string')return asset(value)
        const image=rec(value)
        if(!image)return null
        // Prefer an explicitly exposed original/source URL. Never synthesize a
        // CDN path, strip a signature, or claim watermark verification.
        const originalInfo: unknown[]=[]
        const defaultInfo: unknown[]=[]
        for(const info of list(image.infoList ?? image.info_list)){
            const item=rec(info)
            const scene=string(item?.imageScene ?? item?.image_scene)
            if(item && /^(?:original|origin)$/i.test(scene)) originalInfo.push(item.url)
            if(item && /^WB_DFT$/i.test(scene)) defaultInfo.push(item.url)
        }
        const candidates=[image.originalUrl,image.originUrl,image.origin_url,image.original_url,...originalInfo,...list(image.download_url_list),...list(image.downloadUrlList),image.urlDefault,image.url_default,...defaultInfo,...list(image.url_list),...list(image.urlList),image.url,image.urlPre]
        for(const candidate of candidates){const found=asset(candidate);if(found)return found}
        return null
    }
    const stack = scriptJsonValues(html).map(value=>({value,key:''}))
    let visited=0
    while(stack.length && visited++ < MAX_JSON_NODES){
        const {value,key}=stack.pop()!
        if(Array.isArray(value)){for(const child of value)stack.push({value:child,key:''});continue}
        const post=rec(value)
        if(!post)continue
        const explicitId=string(post.aweme_id ?? post.awemeId ?? post.noteId ?? post.note_id ?? post.id)
        const matched=explicitId===id || (!explicitId && key===id)
        const imageList=post.images ?? post.imageList ?? post.image_list
        if(matched && Array.isArray(imageList)){
            const images=[...new Set(imageList.slice(0,MAX_IMAGES).map(getImage).filter((x):x is string=>Boolean(x)))]
            if(images.length){
                const author=rec(post.author ?? post.user)
                const desc=string(post.desc ?? post.description ?? post.caption).slice(0,50000)
                const title=string(post.title ?? post.displayTitle ?? post.display_title).slice(0,300) || desc.slice(0,100) || pageTitle(html) || (platform==='douyin'?'Douyin post':'Xiaohongshu post')
                return {title,description:desc,textContent:desc,author:string(author?.nickname ?? author?.name)||undefined,platform,documentType:'post',images:images.map((url,index)=>({index:index+1,url,downloadUrl:url})),videos:[]}
            }
        }
        for(const [childKey,child] of Object.entries(post)) if(child && typeof child==='object')stack.push({value:child,key:childKey})
    }
    return null
}
