/** Public, ordinary media files only. Playlist/XML/HTML/JSON and ambiguous
 * application/ogg are deliberately not treated as video or audio just because a
 * URL happens to have a familiar suffix. No codec or track inspection is
 * implied by a MIME match.
 */
const VIDEO_TYPES = new Map([
    ['video/mp4', 'mp4'], ['video/webm', 'webm'], ['video/quicktime', 'mov'],
    ['video/x-m4v', 'm4v'], ['video/x-matroska', 'mkv'], ['video/mpeg', 'mpeg'],
    ['video/mp2t', 'ts'], ['video/ogg', 'ogv'], ['video/x-msvideo', 'avi'],
    ['video/3gpp', '3gp'], ['video/3gpp2', '3g2'], ['video/x-flv', 'flv'],
    ['video/x-ms-wmv', 'wmv'], ['video/x-ms-asf', 'asf'],
])
const AUDIO_TYPES = new Map([
    ['audio/mpeg', 'mp3'], ['audio/mp3', 'mp3'], ['audio/x-mpeg', 'mp3'], ['audio/x-mp3', 'mp3'],
    ['audio/mp4', 'm4a'], ['audio/x-m4a', 'm4a'], ['audio/aac', 'aac'], ['audio/x-aac', 'aac'],
    ['audio/wav', 'wav'], ['audio/wave', 'wav'], ['audio/x-wav', 'wav'],
    ['audio/ogg', 'ogg'], ['audio/opus', 'opus'], ['audio/webm', 'webm'],
    ['audio/flac', 'flac'], ['audio/x-flac', 'flac'], ['audio/aiff', 'aiff'], ['audio/x-aiff', 'aiff'],
    ['audio/3gpp', '3gp'], ['audio/3gpp2', '3g2'], ['audio/x-ms-wma', 'wma'],
])
const VIDEO_TYPES_BY_EXTENSION = new Map([...VIDEO_TYPES].map(([type, extension]) => [extension, type]))
const MEDIA_EXTENSIONS = new Set([...VIDEO_TYPES.values(), ...AUDIO_TYPES.values(), 'bin', 'mpg', 'aif'])
const BINARY_TYPES = new Set(['application/octet-stream', 'binary/octet-stream'])

export const MAX_MEDIA_BYTES = 8 * 1024 * 1024 * 1024

export type DirectMediaType = {
    kind: 'video' | 'audio'
    type: string
    extension: string
}

export function normalizedContentType(value: string): string {
    return value.split(';')[0]!.trim().toLowerCase()
}

export function declaredDirectMediaType(value: string): DirectMediaType | null {
    const type = normalizedContentType(value)
    const videoExtension = VIDEO_TYPES.get(type)
    if (videoExtension) return { kind: 'video', type, extension: videoExtension }
    const audioExtension = AUDIO_TYPES.get(type)
    if (audioExtension) return { kind: 'audio', type, extension: audioExtension }
    return null
}

function pathExtension(url: URL): string | undefined {
    return url.pathname.match(/\.([a-z0-9]{2,6})$/i)?.[1]?.toLowerCase()
}

export function hasKnownMediaPath(url: URL): boolean {
    const suffix = pathExtension(url)
    return Boolean(suffix && suffix !== 'bin' && MEDIA_EXTENSIONS.has(suffix))
}

export function stripKnownMediaSuffix(name: string): string {
    return name.replace(/\.([a-z0-9]{2,6})$/i, (suffix, extension: string) =>
        MEDIA_EXTENSIONS.has(extension.toLowerCase()) ? '' : suffix)
}

export function resolveMediaDownloadContainer(url: URL, declared: string): { type: string; extension: string } | null {
    const contentType = normalizedContentType(declared)
    const explicit = declaredDirectMediaType(contentType)
    if (explicit) return { type: explicit.type, extension: explicit.extension }
    // Keep the existing generic-binary video fallback for relay consumers.
    // It is not used to advertise a verified direct audio/video result.
    const suffix = pathExtension(url)
    const extension = suffix && VIDEO_TYPES_BY_EXTENSION.has(suffix) ? suffix : undefined
    if (!BINARY_TYPES.has(contentType) && (contentType || !extension)) return null
    return {
        type: (extension && VIDEO_TYPES_BY_EXTENSION.get(extension)) || 'application/octet-stream',
        extension: extension || 'bin',
    }
}
