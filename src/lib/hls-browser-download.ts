import { parse as parseHls } from 'hls-parser'
import { isSafePublicHttpUrl } from './public-url'
import { IncompleteMediaError } from './whole-media-response'

export type HlsAudioRendition = { kind: 'in-band' | 'undetermined' } | { kind: 'external'; url: string }

export class HlsAudioRenditionError extends Error {
    constructor() { super('Cannot select a complete HLS audio rendition'); this.name = 'HlsAudioRenditionError' }
}

export interface VariantCandidate {
    audio?: HlsAudioRendition
    bandwidth: number
    url: string
}

export interface ByteRange {
    start: number
    end: number
}

export interface HlsSegment {
    url: string
    keyUrl?: string
    iv?: Uint8Array
    byterange?: ByteRange
}

export interface ParsedHlsMediaPlaylist {
    mapUrl: string | null
    mapByterange?: ByteRange
    segments: HlsSegment[]
    encrypted: boolean
}

export const NON_STREAMING_BROWSER_MAX_SEGMENTS = 800

interface HlsPlaylistBase {
    isMasterPlaylist: boolean
}

interface HlsVariant {
    isIFrameOnly?: boolean
    audio?: { uri?: string; isDefault?: boolean; autoselect?: boolean }[]
    uri: string
    bandwidth?: number
}

interface HlsMasterPlaylist extends HlsPlaylistBase {
    isMasterPlaylist: true
    variants?: HlsVariant[]
}

interface HlsKey {
    method?: string
    uri?: string
    iv?: ArrayBuffer
}

interface HlsMap {
    uri?: string
    byterange?: {
        length: number
        offset?: number
    }
}

interface HlsPlaylistSegment {
    uri: string
    mediaSequenceNumber?: number
    byterange?: {
        length: number
        offset?: number
    }
    key?: HlsKey
    map?: HlsMap
}

interface HlsMediaPlaylist extends HlsPlaylistBase {
    isMasterPlaylist: false
    segments?: HlsPlaylistSegment[]
}

export function buildSequenceIv(sequence: number): Uint8Array {
    const iv = new Uint8Array(16)
    const view = new DataView(iv.buffer)
    view.setUint32(12, sequence >>> 0)
    return iv
}

function toByteRange(value?: { length: number, offset?: number }): ByteRange | undefined {
    if (!value) return undefined
    // A malformed explicit interval must not silently become a full-file GET.
    const start = value.offset ?? 0
    const end = start + (value.length - 1)
    if (!Number.isSafeInteger(start) || start < 0 || !Number.isSafeInteger(value.length) ||
        value.length <= 0 || !Number.isSafeInteger(end)) throw new IncompleteMediaError()
    return { start, end }
}

function normalizeIv(iv?: ArrayBuffer): Uint8Array | undefined {
    return iv ? new Uint8Array(iv) : undefined
}

export function parsePlaylist(value: string): HlsMasterPlaylist | HlsMediaPlaylist {
    return parseHls(value) as HlsMasterPlaylist | HlsMediaPlaylist
}

// The parser drops the group identifier when it cannot resolve the AUDIO
// reference. Inspect only the selected normal variant; quoted commas (for
// example in CODECS) are not delimiters. Duplicate matching declarations are
// conservative: silence cannot be accepted if any of them requires audio.
function selectedDeclaresAudio(text: string, selected: HlsVariant): boolean {
    let attrs: string[] | null = null
    for (const raw of text.split(/\r?\n/)) {
        const line = raw.trim()
        if (line.startsWith('#EXT-X-STREAM-INF:')) {
            const rest = line.slice('#EXT-X-STREAM-INF:'.length)
            attrs = []
            let quoted = false, start = 0
            for (let i = 0; i <= rest.length; i++) {
                if (rest[i] === '"') quoted = !quoted
                if (i === rest.length || (!quoted && rest[i] === ',')) {
                    attrs.push(rest.slice(start, i).trim())
                    start = i + 1
                }
            }
        } else if (attrs && line && !line.startsWith('#')) {
            const bandwidth = attrs.find(a => /^BANDWIDTH\s*=/.test(a))?.split('=')[1]
            if (line === selected.uri && Number(bandwidth || 0) === Number(selected.bandwidth || 0) &&
                attrs.some(a => /^AUDIO(?:\s*=|$)/.test(a))) return true
            attrs = null
        }
    }
    return false
}

export function pickBestVariant(playlistText: string, playlistUrl: string): VariantCandidate | null {
    const parsed = parsePlaylist(playlistText)
    if (!parsed.isMasterPlaylist) {
        return null
    }

    const variants = (parsed.variants || [])
        .filter((variant) => !variant.isIFrameOnly && typeof variant.uri === 'string' && variant.uri.length > 0)
        .sort((left, right) => Number(right.bandwidth || 0) - Number(left.bandwidth || 0))
    const best = variants[0]
    if (!best) return null
    const result: VariantCandidate = { bandwidth: Number(best.bandwidth || 0), url: new URL(best.uri, playlistUrl).toString() }
    // hls-parser associates only this variant's AUDIO group. RFC 8216:
    // DEFAULT=YES is the author's default; an absent URI means in-band.
    const group = best.audio || []
    if (group.length) {
        const defaults = group.filter(r => r.isDefault)
        const choice = defaults.length === 1 ? defaults[0] : !defaults.length && group.length === 1 ? group[0] : undefined
        if (!choice) result.audio = {kind:'undetermined'}
        else if (choice.uri === undefined) result.audio = {kind:'in-band'}
        else {
            try {
                const url = new URL(choice.uri, playlistUrl)
                result.audio = choice.uri.trim() && isSafePublicHttpUrl(url) ? {kind:'external',url:url.href} : {kind:'undetermined'}
            } catch { result.audio = {kind:'undetermined'} }
        }
    } else if (selectedDeclaresAudio(playlistText, best)) {
        result.audio = {kind:'undetermined'}
    }
    return result
}

// hls-parser accepts parseFloat-style prefixes (e.g. "3@8junk") and can
// turn malformed offsets into zero. Validate the original tokens first.
function validateDeclaredRanges(raw: string) {
    const valid = (s: string) => /^\d+(?:@\d+)?$/.test(s)
    for (const line of raw.split(/\r?\n/)) {
        const tag = line.trim()
        if (tag === '#EXT-X-BYTERANGE' ||
            (tag.startsWith('#EXT-X-BYTERANGE:') && !valid(tag.slice('#EXT-X-BYTERANGE:'.length))))
            throw new IncompleteMediaError()
        if (!tag.startsWith('#EXT-X-MAP:')) continue
        const attrs = tag.slice('#EXT-X-MAP:'.length)
        let quoted = false, found = false, from = 0
        // Commas within quoted URI values are data, not attribute separators.
        for (let i = 0; i <= attrs.length; i++) {
            if (attrs[i] === '"') quoted = !quoted
            if (i !== attrs.length && (attrs[i] !== ',' || quoted)) continue
            const attr = attrs.slice(from,i).trim()
            from = i+1
            if (!/^BYTERANGE(?:\s*=|$)/.test(attr)) continue
            const value = /^BYTERANGE="([^"]*)"$/.exec(attr)
            if (found || !value || !valid(value[1])) throw new IncompleteMediaError()
            found = true
        }
        if (quoted) throw new IncompleteMediaError()
    }
}

export function parseHlsMediaPlaylist(
    playlistText: string,
    playlistUrl: string
): ParsedHlsMediaPlaylist {
    validateDeclaredRanges(playlistText)
    const parsed = parsePlaylist(playlistText)
    if (parsed.isMasterPlaylist) {
        throw new Error('Expected an HLS media playlist but received a master playlist')
    }

    const segments = (parsed.segments || [])
        .filter((segment) => typeof segment.uri === 'string' && segment.uri.length > 0)
        .map((segment) => {
            const method = segment.key?.method
            if (method && method !== 'AES-128' && method !== 'NONE') {
                throw new Error(`Unsupported HLS key method: ${method}`)
            }

            return {
                url: new URL(segment.uri, playlistUrl).toString(),
                keyUrl: method === 'AES-128' && segment.key?.uri
                    ? new URL(segment.key.uri, playlistUrl).toString()
                    : undefined,
                iv: method === 'AES-128'
                    ? (normalizeIv(segment.key?.iv) || buildSequenceIv(segment.mediaSequenceNumber || 0))
                    : undefined,
                byterange: toByteRange(segment.byterange),
            } satisfies HlsSegment
        })

    if (segments.length === 0) {
        throw new Error('The resolved playlist does not contain downloadable segments')
    }

    const firstMap = parsed.segments?.find((segment) => segment.map?.uri)?.map
    return {
        mapUrl: firstMap?.uri ? new URL(firstMap.uri, playlistUrl).toString() : null,
        mapByterange: toByteRange(firstMap?.byterange),
        segments,
        encrypted: segments.some((segment) => Boolean(segment.keyUrl)),
    }
}

// HLS fragmented MP4 requires an initialization map. Without a map the
// raw video compatibility path expects MPEG-TS. URI suffixes on Worker
// resources are not evidence of a file type; validate received bytes below.
export type HlsOutputExtension = 'mp4' | 'ts'

export function inferHlsOutputExtension(mapUrl: string | null): HlsOutputExtension {
    return mapUrl ? 'mp4' : 'ts'
}

export class HlsContainerError extends Error {
    constructor() {
        super('The raw media container did not match the expected HLS output')
        this.name = 'HlsContainerError'
    }
}

/** Validate the top-level ISO BMFF box boundaries without trusting filenames. */
function mp4Boxes(bytes: Uint8Array): Set<string> | null {
    const names = new Set<string>()
    const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength)
    let i = 0
    while (i < bytes.byteLength) {
        if (bytes.byteLength - i < 8) return null
        const type = String.fromCharCode(...bytes.subarray(i+4,i+8))
        let size = view.getUint32(i), header = 8
        if (size === 1) {
            if (bytes.byteLength - i < 16) return null
            size = view.getUint32(i+8)*0x100000000 + view.getUint32(i+12)
            header = 16
        } else if (size === 0) {
            size = bytes.byteLength - i
        }
        if (!Number.isSafeInteger(size) || size < header || size > bytes.byteLength-i) return null
        names.add(type)
        i += size
    }
    return names
}

/** Container-level validation, not a claim of full codec/frame integrity. */
export function assertHlsOutputContainer(bytes: Uint8Array, extension: HlsOutputExtension, isMap: boolean): void {
    if (extension === 'ts') {
        if (!isMap && bytes.length >= 188 && bytes.length % 188 === 0) {
            let aligned = true
            for (let i = 0; i < bytes.length; i += 188) {
                // Check packet sync and that the adaptation-control field is legal.
                if (bytes[i] !== 0x47 || (bytes[i+3] & 0x30) === 0) {
                    aligned = false
                    break
                }
            }
            if (aligned) return
        }
    } else {
        const names = mp4Boxes(bytes)
        if (isMap ? names?.has('ftyp') && names.has('moov') : names?.has('moof') && names.has('mdat')) return
    }
    throw new HlsContainerError()
}

export function shouldBlockLargeHlsDownloadWithoutStreamingSave(
    segmentCount: number,
    supportsStreamingSave: boolean
): boolean {
    return !supportsStreamingSave && segmentCount > NON_STREAMING_BROWSER_MAX_SEGMENTS
}

export function sliceHlsSegments(segments: HlsSegment[], limit?: number): HlsSegment[] {
    if (!limit || limit <= 0 || limit >= segments.length) {
        return [...segments]
    }

    return segments.slice(0, limit)
}

export function buildRangeHeader(byterange?: ByteRange): string | undefined {
    if (!byterange) {
        return undefined
    }

    return `bytes=${byterange.start}-${byterange.end}`
}

function toCryptoBytes(value: Uint8Array): Uint8Array<ArrayBuffer> {
    return new Uint8Array(value)
}

export async function importAes128Key(rawKey: Uint8Array): Promise<CryptoKey> {
    return crypto.subtle.importKey('raw', toCryptoBytes(rawKey), { name: 'AES-CBC' }, false, ['decrypt'])
}

export async function decryptAes128Cbc(
    encrypted: Uint8Array,
    cryptoKey: CryptoKey,
    iv: Uint8Array
): Promise<Uint8Array> {
    const decrypted = await crypto.subtle.decrypt(
        {
            name: 'AES-CBC',
            iv: toCryptoBytes(iv),
        },
        cryptoKey,
        toCryptoBytes(encrypted)
    )

    return new Uint8Array(decrypted)
}
