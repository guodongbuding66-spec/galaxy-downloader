import type { DirectMediaType } from './direct-media-file'

/** A bounded prefix is sufficient to validate the logical Ogg streams'
 * identification headers, subsequent codec headers, and initial data packets.
 * It is not a decoder or a promise that every later frame is intact.
 */
export const OGG_PREFIX_BYTES = 256 * 1024
export const OGG_PREFIX_PROBE_LIMITS = { maxReads: 4_096, maxReadTimeMs: 8_000 }
const MAX_BOS_STREAMS = 16
const MAX_OGG_PAGES = 512
const PACKET_PREFIX_BYTES = 64

type Codec = 'theora' | 'vorbis' | 'opus' | 'skeleton'
type LogicalStream = {
    codec: Codec
    sequence: number
    nextHeader: number
    partial: boolean
    packetLength: number
    packetPrefix: number[]
    dataSeen: boolean
    ended: boolean
}

const CRC_TABLE = new Uint32Array(256)
for (let index = 0; index < CRC_TABLE.length; index += 1) {
    let value = index << 24
    for (let bit = 0; bit < 8; bit += 1) {
        value = (value & 0x80000000) ? (value << 1) ^ 0x04c11db7 : value << 1
    }
    CRC_TABLE[index] = value >>> 0
}

function matches(bytes: ArrayLike<number>, text: string, offset = 0): boolean {
    if (bytes.length - offset < text.length) return false
    for (let index = 0; index < text.length; index += 1) {
        if (bytes[offset + index] !== text.charCodeAt(index)) return false
    }
    return true
}

function u16be(bytes: ArrayLike<number>, offset: number): number {
    return (bytes[offset] << 8) | bytes[offset + 1]
}

function u24be(bytes: ArrayLike<number>, offset: number): number {
    return (bytes[offset] << 16) | (bytes[offset + 1] << 8) | bytes[offset + 2]
}

function u32le(bytes: ArrayLike<number>, offset: number): number {
    return (bytes[offset] | (bytes[offset + 1] << 8) | (bytes[offset + 2] << 16) | (bytes[offset + 3] << 24)) >>> 0
}

function u32be(bytes: ArrayLike<number>, offset: number): number {
    return ((bytes[offset] << 24) | (bytes[offset + 1] << 16) | (bytes[offset + 2] << 8) | bytes[offset + 3]) >>> 0
}

function pageChecksum(bytes: Uint8Array, start: number, end: number): number {
    let crc = 0
    for (let offset = start; offset < end; offset += 1) {
        const byte = offset >= start + 22 && offset < start + 26 ? 0 : bytes[offset]
        crc = ((crc << 8) ^ CRC_TABLE[((crc >>> 24) ^ byte) & 0xff]) >>> 0
    }
    return crc
}

function identifyCodec(packet: Uint8Array): Codec | null {
    if (packet.length === 42 && matches(packet, '\x80theora')) {
        // Theora identification header: version 3, nonzero frame/picture
        // dimensions within the coded frame, and meaningful frame rate.
        const frameWidth = u16be(packet, 10) * 16
        const frameHeight = u16be(packet, 12) * 16
        const pictureWidth = u24be(packet, 14)
        const pictureHeight = u24be(packet, 17)
        if (packet[7] === 3 && pictureWidth > 0 && pictureHeight > 0
            && pictureWidth <= frameWidth && pictureHeight <= frameHeight
            && u32be(packet, 22) > 0 && u32be(packet, 26) > 0) return 'theora'
        return null
    }
    if (packet.length === 30 && matches(packet, '\x01vorbis')) {
        const blockSize0 = packet[28] & 0x0f
        const blockSize1 = packet[28] >>> 4
        if (u32le(packet, 7) === 0 && packet[11] > 0 && u32le(packet, 12) > 0
            && blockSize0 >= 6 && blockSize0 <= blockSize1 && blockSize1 <= 13
            && packet[29] === 1) return 'vorbis'
        return null
    }
    if (packet.length >= 19 && matches(packet, 'OpusHead')) {
        const channels = packet[9]
        const mapping = packet[18]
        if (packet[8] < 1 || packet[8] > 15 || channels < 1) return null
        if (mapping === 0) return packet.length === 19 && channels <= 2 ? 'opus' : null
        if ((mapping !== 1 && mapping !== 255) || packet.length !== 21 + channels) return null
        const streams = packet[19]
        const coupled = packet[20]
        if (streams === 0 || coupled > streams || streams + coupled > channels) return null
        for (const channel of packet.subarray(21)) {
            if (channel !== 255 && channel >= streams + coupled) return null
        }
        return 'opus'
    }
    if (packet.length >= 64 && matches(packet, 'fishead\0')) {
        // Skeleton is metadata, not evidence of audio/video. Allow the
        // recognized companion stream but never a Skeleton-only resource.
        const major = packet[8] | (packet[9] << 8)
        if ((major === 3 || major === 4)
            && (u32le(packet, 20) !== 0 || u32le(packet, 24) !== 0)
            && (u32le(packet, 36) !== 0 || u32le(packet, 40) !== 0)) return 'skeleton'
    }
    return null
}

function validPacket(stream: LogicalStream): boolean {
    const prefix = stream.packetPrefix
    const length = stream.packetLength
    if (stream.codec === 'skeleton') return true
    if (stream.codec === 'theora' && stream.nextHeader < 3) {
        const signature = stream.nextHeader === 1 ? '\x81theora' : '\x82theora'
        if (length < 8 || !matches(prefix, signature)) return false
        stream.nextHeader += 1
        return true
    }
    if (stream.codec === 'vorbis' && stream.nextHeader < 3) {
        const signature = stream.nextHeader === 1 ? '\x03vorbis' : '\x05vorbis'
        if (length < 8 || !matches(prefix, signature)) return false
        stream.nextHeader += 1
        return true
    }
    if (stream.codec === 'opus' && stream.nextHeader < 2) {
        if (length < 16 || !matches(prefix, 'OpusTags')) return false
        if (u32le(prefix, 8) > length - 16) return false
        stream.nextHeader += 1
        return true
    }
    if (length === 0) return stream.codec === 'theora' && stream.dataSeen
    if (stream.codec === 'theora' && (prefix[0] & 0x80) !== 0) return false
    if (stream.codec === 'vorbis' && (prefix[0] & 1) !== 0) return false
    stream.dataSeen = true
    return true
}

/**
 * Classify generic application/ogg only after validating actual Ogg framing,
 * CRCs, complete BOS identification packets, logical stream continuity and
 * the initial data packet of each recognized media stream. Unknown streams,
 * malformed headers, and metadata-only resources fail closed. For a small
 * complete file also require end-of-stream for every logical stream.
 */
export function identifyOggMedia(prefix: Uint8Array, complete = false): DirectMediaType | null {
    if (prefix.length === 0 || prefix.length > OGG_PREFIX_BYTES) return null
    const streams = new Map<number, LogicalStream>()
    let bosFinished = false
    let offset = 0
    let pages = 0

    const result = (): DirectMediaType | null => {
        const media = [...streams.values()].filter(stream => stream.codec !== 'skeleton')
        if (media.length === 0 || !media.every(stream => stream.dataSeen)) return null
        if (media.some(stream => stream.codec === 'theora')) {
            return { kind: 'video', type: 'video/ogg', extension: 'ogv' }
        }
        return {
            kind: 'audio',
            type: 'audio/ogg',
            extension: media.every(stream => stream.codec === 'opus') ? 'opus' : 'ogg',
        }
    }

    while (offset < prefix.length) {
        if (++pages > MAX_OGG_PAGES || prefix.length - offset < 27
            || !matches(prefix, 'OggS', offset) || prefix[offset + 4] !== 0) return null
        const flags = prefix[offset + 5]
        if ((flags & ~7) !== 0) return null
        const continuing = (flags & 1) !== 0
        const bos = (flags & 2) !== 0
        const eos = (flags & 4) !== 0
        const serial = u32le(prefix, offset + 14)
        const sequence = u32le(prefix, offset + 18)
        const checksum = u32le(prefix, offset + 22)
        const segments = prefix[offset + 26]
        const tableStart = offset + 27
        const bodyStart = tableStart + segments
        if (bodyStart > prefix.length) return null
        let payloadLength = 0
        for (let index = tableStart; index < bodyStart; index += 1) payloadLength += prefix[index]
        const end = bodyStart + payloadLength
        if (end > prefix.length || pageChecksum(prefix, offset, end) !== checksum) return null

        if (bos) {
            // All supported mappings place their complete identification packet
            // (and only that packet) on the BOS page.
            if (bosFinished || continuing || eos || sequence !== 0 || segments === 0
                || streams.has(serial) || streams.size >= MAX_BOS_STREAMS
                || u32le(prefix, offset + 6) !== 0 || u32le(prefix, offset + 10) !== 0) return null
            for (let index = tableStart; index < bodyStart - 1; index += 1) {
                if (prefix[index] !== 255) return null
            }
            if (prefix[bodyStart - 1] === 255) return null
            const codec = identifyCodec(prefix.subarray(bodyStart, end))
            if (!codec) return null
            streams.set(serial, {
                codec, sequence: 1, nextHeader: 1, partial: false,
                packetLength: 0, packetPrefix: [], dataSeen: false, ended: false,
            })
        } else {
            bosFinished = true
            const stream = streams.get(serial)
            if (!stream || stream.ended || sequence !== stream.sequence || continuing !== stream.partial) return null
            stream.sequence = (sequence + 1) >>> 0
            let position = bodyStart
            for (let index = tableStart; index < bodyStart; index += 1) {
                const length = prefix[index]
                stream.packetLength += length
                const capture = Math.min(length, PACKET_PREFIX_BYTES - stream.packetPrefix.length)
                for (let byte = 0; byte < capture; byte += 1) stream.packetPrefix.push(prefix[position + byte])
                position += length
                stream.partial = length === 255
                if (!stream.partial) {
                    if (!validPacket(stream)) return null
                    stream.packetLength = 0
                    stream.packetPrefix = []
                }
            }
            if (eos) {
                if (stream.partial || (stream.codec !== 'skeleton' && !stream.dataSeen)) return null
                stream.ended = true
            }
            if (!complete) {
                const identified = result()
                if (identified) return identified
            }
        }
        offset = end
    }

    if (!bosFinished || (complete && ![...streams.values()].every(stream => stream.ended && !stream.partial))) return null
    return result()
}
