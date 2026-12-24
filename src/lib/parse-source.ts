import { isSafePublicHttpUrl } from '@/lib/public-url'

const MAX_LINK_LENGTH = 16 * 1024
const MAX_SHARE_TEXT_LENGTH = 64 * 1024

/** A parser-provided canonical URL must already be an explicit, public
 * HTTP(S) link. A share caption, private address or other scheme is not a
 * trusted result URL. */
export function explicitPublicParseLink(value: unknown): string | null {
    if (typeof value !== 'string') return null
    const raw = value.trim()
    if (!/^https?:\/\//i.test(raw) || raw.length > MAX_LINK_LENGTH
        || /[\s\\\u0000-\u001f\u007f]/u.test(raw)) return null
    try {
        return isSafePublicHttpUrl(new URL(raw)) ? raw : null
    } catch {
        return null
    }
}

const CHINESE_SHARE_START = /[，。！？；、](?:复制|点击|打开|长按|扫码|查看|搜索)/u
const KNOWN_SHARE_TAIL = /[，。！？；、]+(?:复制后打开|复制链接后打开|复制此链接后打开|复制该链接后打开|复制链接(?:，|。)?打开(?:抖音|快手|小红书|哔哩哔哩)(?:观看|查看)?|点击链接(?:后)?打开|打开(?:抖音|快手|小红书|哔哩哔哩)(?:观看|查看))[。！!]*$/u

function publicShareToken(token: string): string | null {
    // A Chinese separator followed by another URL is clearly multiple links,
    // even when a messaging app omitted whitespace. An ASCII delimiter before
    // query/fragment is similarly ambiguous. Keep ASCII signed/redirect query
    // values and legitimate Chinese paths unchanged.
    if (/[，。！？；、：】]https?:\/\//iu.test(token)) return null
    const pathPart = token.split(/[?#]/, 1)[0]!
    if (/[,;]https?:\/\//i.test(pathPart)) return null

    const tail = KNOWN_SHARE_TAIL.exec(token)
    if (tail) {
        const url = token.slice(0, tail.index)
        // A raw apparent share suffix inside a query or fragment may actually
        // be part of the signed URI. Do not guess; ask for the single link.
        if (/[?#]/.test(url)) return null
        return explicitPublicParseLink(url)
    }
    if (CHINESE_SHARE_START.test(token)) return null
    return explicitPublicParseLink(token)
}

/** Interpret one explicit HTTP(S) link or one link embedded in shared text.
 * Preserve the original signed URL bytes instead of rewriting its query/URI.
 * This is a literal browser/edge boundary, not a DNS/redirect/egress guarantee. */
export function publicParseSource(raw: string): string | null {
    const input = raw.trim()
    if (!input || input.length > MAX_SHARE_TEXT_LENGTH) return null

    // Do not reinterpret a different explicit URI scheme as harmless shared
    // text, nor strip punctuation from an exact URL (signed queries matter).
    if (/^[a-z][a-z0-9+.-]*:\/\//i.test(input) && !/^https?:\/\//i.test(input)) return null
    if (/^(?:file|ftp|data|javascript|blob|mailto):/i.test(input)) return null
    if (/^https?:\/\//i.test(input) && !/\s/u.test(input)) return publicShareToken(input)

    // A common clipboard value has no scheme, but is still a qualified URL.
    // No single-label names, credentials, file paths or search-engine guesses.
    if (!/\s/u.test(input) && /^[^/@:?#]+\.[^/@:?#]+(?::\d+)?(?:[/?#].*)?$/u.test(input)) {
        return publicShareToken('https://' + input)
    }

    // Shared text may surround a URL with quotes or punctuation. Do not
    // silently choose a different destination when a user provides multiple
    // distinct links; they can paste each separately or use batch input.
    const found = input.match(/https?:\/\/[^\s<>"'“”‘’「」『』【】]+/giu) || []
    // Validate each token, retaining legitimate Chinese punctuation rather
    // than cutting a real path at the first comma/full stop.
    const candidates = found.map(publicShareToken)
    if (candidates.some(value => value === null)) return null
    const distinct = [...new Set(candidates)]
    return distinct.length === 1 ? distinct[0]! : null
}
