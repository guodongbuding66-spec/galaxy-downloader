import type { ByteRange } from './hls-browser-download'
import { IncompleteMediaError } from './whole-media-response'

/** A valid, decodable segment can still be the wrong part of the resource. */
export async function readHlsRange(response: Response, range: ByteRange): Promise<Uint8Array> {
    const { start, end } = range
    const expected = end - start + 1
    const h = response.headers
    const interval = /^bytes (\d+)-(\d+)\/(\d+|\*)$/i.exec(h.get('content-range') || '')
    const length = h.get('content-length')
    const encoding = h.get('content-encoding')?.toLowerCase()
    const mime = h.get('content-type')?.split(';')[0]?.trim().toLowerCase() || ''
    if (response.status !== 206 || !interval || !response.body ||
        !Number.isSafeInteger(start) || !Number.isSafeInteger(end) || !Number.isSafeInteger(expected) ||
        start < 0 || expected <= 0 || Number(interval[1]) !== start || Number(interval[2]) !== end ||
        (interval[3] !== '*' && (!Number.isSafeInteger(Number(interval[3])) || Number(interval[3]) <= end)) ||
        (length !== null && (!/^\d+$/.test(length) || Number(length) !== expected)) ||
        (encoding && encoding !== 'identity') || mime === 'text/html' || mime === 'application/xhtml+xml' ||
        mime === 'application/json' || mime.endsWith('+json')) {
        void response.body?.cancel().catch(() => undefined)
        throw new IncompleteMediaError()
    }

    const reader = response.body.getReader()
    const parts: Uint8Array[] = []
    let size = 0
    try {
        while (true) {
            const { done, value } = await reader.read()
            if (done) break
            size += value.byteLength
            if (size > expected) throw new IncompleteMediaError()
            parts.push(value)
        }
        if (size !== expected) throw new IncompleteMediaError()
        if (parts.length === 1) return parts[0]
        const joined = new Uint8Array(size)
        let offset = 0
        for (const part of parts) { joined.set(part, offset); offset += part.byteLength }
        return joined
    } catch (error) {
        void reader.cancel().catch(() => undefined)
        throw error
    } finally {
        reader.releaseLock()
    }
}
