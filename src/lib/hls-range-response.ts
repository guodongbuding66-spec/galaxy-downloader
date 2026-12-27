import type { ByteRange } from './hls-browser-download'
import { IncompleteMediaError, verifyWholeMediaSize, wholeMediaLength } from './whole-media-response'

/** A valid, decodable segment can still be the wrong part of the resource. */
export async function readHlsRange(response: Response, range: ByteRange, signal?: AbortSignal): Promise<Uint8Array> {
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

    return readCheckedBody(response, expected, signal)
}

/** No Range was requested. A decodable prefix, or a partial playlist with
 * valid segment lines, is not evidence of a complete HLS resource. */
export async function readWholeHlsResource(response: Response, signal?: AbortSignal): Promise<Uint8Array> {
    return readCheckedBody(response, wholeMediaLength(response), signal)
}

async function readCheckedBody(response: Response, expected: number | null, signal?: AbortSignal): Promise<Uint8Array> {
    if (!response.body) throw new IncompleteMediaError()
    const reader = response.body.getReader()
    const stop = () => { void reader.cancel().catch(() => undefined) }
    signal?.addEventListener('abort', stop, {once:true})
    const parts: Uint8Array[] = []
    let size = 0
    try {
        while (true) {
            signal?.throwIfAborted()
            const { done, value } = await reader.read()
            signal?.throwIfAborted()
            if (done) break
            size += value.byteLength
            if (expected !== null && size > expected) throw new IncompleteMediaError()
            parts.push(value)
        }
        verifyWholeMediaSize(size, expected)
        if (parts.length === 1) return parts[0]
        const joined = new Uint8Array(size)
        let offset = 0
        for (const part of parts) { joined.set(part, offset); offset += part.byteLength }
        return joined
    } catch (error) {
        void reader.cancel().catch(() => undefined)
        throw error
    } finally {
        signal?.removeEventListener('abort', stop)
        reader.releaseLock()
    }
}
