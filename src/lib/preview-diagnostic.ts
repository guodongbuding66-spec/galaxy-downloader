// Only finite, explicitly allowlisted fields. Never store or return raw URLs,
// request headers, response bodies, cookies, UA strings or other user data.
declare const __GALAXY_PREVIEW_REVISION__: string
const revision = typeof __GALAXY_PREVIEW_REVISION__ === 'string' && /^[a-f0-9]{40}$/.test(__GALAXY_PREVIEW_REVISION__)
    ? __GALAXY_PREVIEW_REVISION__ : 'UNVERIFIED'

export type PreviewMime = 'html' | 'json' | 'text' | 'video' | 'audio' | 'playlist' | 'other' | 'unknown'
export type PreviewEvidence = { httpStatus?: number; mime?: PreviewMime }

export function classifyPreviewMime(value: unknown): PreviewMime {
    if (typeof value !== 'string' || !value) return 'unknown'
    const mime = value.split(';')[0]?.trim().toLowerCase()
    if (mime === 'text/html' || mime === 'application/xhtml+xml') return 'html'
    if (mime === 'application/json' || mime.endsWith('+json')) return 'json'
    if (mime === 'application/vnd.apple.mpegurl' || mime === 'application/x-mpegurl') return 'playlist'
    if (mime.startsWith('video/')) return 'video'
    if (mime.startsWith('audio/')) return 'audio'
    if (mime.startsWith('text/')) return 'text'
    return 'other'
}
export function observedHTTPStatus(value: unknown): number | undefined {
    return typeof value === 'number' && Number.isInteger(value) && value >= 100 && value <= 599
        ? value : undefined
}

const reasons = new Set(['MEDIA_ABORTED','MEDIA_NETWORK','MEDIA_DECODE','MEDIA_UNSUPPORTED','MEDIA_UNKNOWN',
    'HLS_NETWORK','HLS_DECODE','HLS_UNKNOWN','HTTP_401','HTTP_403','HTTP_429','RESOLVER','CANCELLED','TIMEOUT',
    'AUTH_REQUIRED','ACCESS_DENIED','RATE_LIMITED','NOT_FOUND','CONTENT_RESTRICTED','DRM_PROTECTED','BROWSER_COOKIE_UNAVAILABLE'])
const mimes = new Set(['html','json','text','video','audio','playlist','other','unknown'])

export function formatPreviewDiagnostic(input: {
    stage: 'resolver' | 'media'; route: 'direct' | 'job'; playback: 'native' | 'hls' | 'pending'; mediaType: 'video' | 'audio'
    reason: string; evidence?: PreviewEvidence
}): string {
    const reason = reasons.has(input.reason) ? input.reason : 'UNKNOWN'
    // Never infer the native element's response from an earlier resolver fetch
    // or a MediaError code, including when the media is an HLS playlist.
    const observesResolver = input.stage === 'resolver' && input.route === 'job' && input.playback === 'pending'
    const observesHls = input.stage === 'media' && input.playback === 'hls' && /^(?:HLS_|HTTP_)/.test(reason)
    const status = observesResolver || observesHls ? observedHTTPStatus(input.evidence?.httpStatus) : undefined
    const mime = observesResolver ? input.evidence?.mime : undefined
    return [
        'Galaxy playback diagnostic v1',
        'build=' + revision,
        'stage=' + (input.stage === 'resolver' ? 'resolver' : 'media'),
        'route=' + (input.route === 'job' ? 'job' : 'direct'),
        'playback=' + (input.playback === 'pending' || input.playback === 'hls' ? input.playback : 'native'),
        'media=' + (input.mediaType === 'audio' ? 'audio' : 'video'),
        'error=' + reason,
        'httpStatusSource=' + (status === undefined ? 'NOT_OBSERVED' : observesResolver ? 'RESOLVER' : 'HLS_LOADER'),
        'httpStatus=' + (status ?? 'NOT_OBSERVED'),
        'responseType=' + (mime && mimes.has(mime) ? mime : 'unknown'),
    ].join('\n')
}
