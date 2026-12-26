// Full-file exports make GET requests without Range. An unsolicited partial
// response is not a complete track even when FFmpeg accepts the prefix.
export class IncompleteMediaError extends Error {
    constructor() { super('The source did not return a complete media file'); this.name = 'IncompleteMediaError'; }
}

function positiveDecimal(text: string | null): number | null {
    if (text === null) return null;
    const value = Number(text);
    if (!/^\d+$/.test(text) || !Number.isSafeInteger(value) || value <= 0) throw new IncompleteMediaError();
    return value;
}

export function wholeMediaLength(response: Response): number | null {
    const { headers, status } = response;
    const type = (headers.get('content-type') || '').split(';')[0].trim().toLowerCase();
    const range = headers.get('content-range');
    const encoding = headers.get('content-encoding')?.trim().toLowerCase();
    try {
        // Multipart is an envelope, not a complete single media stream. FFmpeg can
        // otherwise discover a partial TS inside the MIME framing and save a truncated result.
        if (type.startsWith('multipart/') || ['text/html','application/xhtml+xml','application/json'].includes(type) || type.endsWith('+json'))
            throw new IncompleteMediaError();
        const length = positiveDecimal(headers.get('content-length'));
        if (status === 206) {
            const match = /^bytes 0-(\d+)\/(\d+)$/i.exec(range || '');
            const size = match && positiveDecimal(match[2]);
            // Require proof of the complete byte interval. Do not accept a
            // fragment when the cross-origin Content-Range is unavailable.
            if (!size || Number(match![1]) !== size - 1 || (length !== null && length !== size) ||
                (encoding && encoding !== 'identity')) throw new IncompleteMediaError();
            return size;
        }
        if (status !== 200 || range !== null) throw new IncompleteMediaError();
        // A cross-origin response can expose Content-Length but conceal its
        // Content-Encoding; compressed wire bytes may differ from file bytes.
        return encoding === 'identity' || (!encoding && response.type !== 'cors' && response.type !== 'opaque')
            ? length : null;
    } catch (error) {
        void response.body?.cancel().catch(() => undefined);
        throw error;
    }
}

export function verifyWholeMediaSize(actual: number, expected: number | null): void {
    if (!Number.isSafeInteger(actual) || actual <= 0 || (expected !== null && actual !== expected))
        throw new IncompleteMediaError();
}

export class MediaSizeLimitError extends Error {
    constructor() { super('The media file exceeds the browser tool limit'); this.name = 'MediaSizeLimitError' }
}

/** Bounded complete-body read for remote tool inputs. Never hand a partial,
 * empty or over-limit media file to a decoder; progress is final only after
 * the stream and declared whole-file length were verified. */
export async function readCompleteMediaBlob(response: Response, maximumBytes: number, signal?: AbortSignal,
    onProgress?: (loaded: number, total: number | null) => void): Promise<Blob> {
    signal?.throwIfAborted()
    if (!Number.isSafeInteger(maximumBytes) || maximumBytes <= 0) throw new MediaSizeLimitError()
    const expected = wholeMediaLength(response)
    if (expected !== null && expected > maximumBytes) {
        void response.body?.cancel().catch(() => undefined)
        throw new MediaSizeLimitError()
    }
    const parts: BlobPart[] = []
    let loaded = 0
    const append = (chunk: Uint8Array<ArrayBuffer>) => {
        signal?.throwIfAborted()
        if (chunk.byteLength > maximumBytes - loaded) throw new MediaSizeLimitError()
        if (expected !== null && chunk.byteLength > expected - loaded) throw new IncompleteMediaError()
        parts.push(chunk)
        loaded += chunk.byteLength
    }
    const reader = response.body?.getReader()
    if (reader) {
        const stop = () => { void reader.cancel().catch(() => undefined) }
        signal?.addEventListener('abort', stop, {once:true})
        try {
            for (;;) {
                signal?.throwIfAborted()
                const {done,value}=await reader.read()
                signal?.throwIfAborted()
                if (done) break
                if (!value?.byteLength) continue
                append(value as Uint8Array<ArrayBuffer>)
                onProgress?.(loaded,expected)
            }
        } catch(error) {
            void reader.cancel().catch(() => undefined)
            throw error
        } finally {
            signal?.removeEventListener('abort', stop)
            reader.releaseLock()
        }
    } else append(new Uint8Array(await response.arrayBuffer()))
    signal?.throwIfAborted()
    verifyWholeMediaSize(loaded, expected)
    return new Blob(parts, {type:response.headers.get('content-type') || ''})
}
