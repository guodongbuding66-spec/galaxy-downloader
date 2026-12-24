export class ByteLimitExceededError extends Error {
    readonly maxBytes: number

    constructor(maxBytes: number) {
        super(`Response body exceeds ${maxBytes} byte limit`)
        this.name = 'ByteLimitExceededError'
        this.maxBytes = maxBytes
    }
}

export function declaredContentLength(headers: Headers): number | null {
    const raw = headers.get('content-length')?.trim()
    if (!raw) return null
    const value = Number(raw)
    return Number.isSafeInteger(value) && value >= 0 ? value : null
}

function limitedStreamFromReader(
    reader: ReadableStreamDefaultReader<Uint8Array>,
    maxBytes: number,
    initialChunks: Uint8Array[] = [],
    initialBytes = 0,
): ReadableStream<Uint8Array> {
    let totalBytes = initialBytes
    let queuedChunks = initialChunks.slice()

    return new ReadableStream<Uint8Array>({
        start(controller) {
            for (const chunk of queuedChunks) controller.enqueue(chunk)
            queuedChunks = []
        },
        async pull(controller) {
            try {
                const { done, value } = await reader.read()
                if (done) {
                    controller.close()
                    return
                }

                totalBytes += value.byteLength
                if (totalBytes > maxBytes) {
                    await reader.cancel('response body byte limit exceeded').catch(() => undefined)
                    controller.error(new ByteLimitExceededError(maxBytes))
                    return
                }

                controller.enqueue(value)
            } catch (error) {
                controller.error(error)
            }
        },
        async cancel(reason) {
            await reader.cancel(reason).catch(() => undefined)
        },
    })
}

export function limitReadableStream(
    body: ReadableStream<Uint8Array>,
    maxBytes: number,
): ReadableStream<Uint8Array> {
    if (!Number.isSafeInteger(maxBytes) || maxBytes <= 0) {
        throw new TypeError('maxBytes must be a positive safe integer')
    }
    return limitedStreamFromReader(body.getReader(), maxBytes)
}

/**
 * Read only enough bytes to identify a generic binary response, then replay
 * those bytes into a size-limited stream. The rest of the upstream body is
 * never buffered in memory.
 */
export async function sniffPrefixAndLimitStream(
    body: ReadableStream<Uint8Array>,
    maxBytes: number,
    prefixBytes: number,
    limits: { maxReads?: number; maxReadTimeMs?: number } = {},
): Promise<{ prefix: Uint8Array; stream: ReadableStream<Uint8Array>; complete: boolean }> {
    if (!Number.isSafeInteger(maxBytes) || maxBytes <= 0) {
        throw new TypeError('maxBytes must be a positive safe integer')
    }
    if (!Number.isSafeInteger(prefixBytes) || prefixBytes <= 0) {
        throw new TypeError('prefixBytes must be a positive safe integer')
    }

    if (limits.maxReads !== undefined && (!Number.isSafeInteger(limits.maxReads) || limits.maxReads <= 0)) {
        throw new TypeError('maxReads must be a positive safe integer')
    }
    if (limits.maxReadTimeMs !== undefined && (!Number.isSafeInteger(limits.maxReadTimeMs) || limits.maxReadTimeMs <= 0)) {
        throw new TypeError('maxReadTimeMs must be a positive safe integer')
    }

    const reader = body.getReader()
    const initialChunks: Uint8Array[] = []
    let initialBytes = 0
    let complete = false
    let reads = 0
    let timer: ReturnType<typeof setTimeout> | undefined
    const timeout = limits.maxReadTimeMs === undefined ? null : new Promise<never>((_, reject) => {
        timer = setTimeout(() => reject(new Error('Response prefix probe timed out')), limits.maxReadTimeMs)
    })

    try {
        while (initialBytes < prefixBytes) {
            if (limits.maxReads !== undefined && ++reads > limits.maxReads) {
                throw new Error('Response prefix probe exceeded read limit')
            }
            const read = reader.read()
            const { done, value } = timeout ? await Promise.race([read, timeout]) : await read
            if (done) {
                complete = true
                break
            }

            initialBytes += value.byteLength
            if (initialBytes > maxBytes) {
                throw new ByteLimitExceededError(maxBytes)
            }
            initialChunks.push(value)
        }

        // The last upstream chunk may be much larger than the requested
        // prefix. Copy only the bounded prefix; replay the original chunks
        // without allocating another full-sized buffer.
        const prefix = new Uint8Array(Math.min(prefixBytes, initialBytes))
        let offset = 0
        for (const chunk of initialChunks) {
            const count = Math.min(chunk.byteLength, prefix.byteLength - offset)
            prefix.set(chunk.subarray(0, count), offset)
            offset += count
            if (offset === prefix.byteLength) break
        }
        return {
            prefix,
            stream: limitedStreamFromReader(reader, maxBytes, initialChunks, initialBytes),
            complete,
        }
    } catch (error) {
        // Initiate cancellation immediately even if a hostile/stalled source
        // never settles its cancellation promise.
        void reader.cancel(error).catch(() => undefined)
        throw error
    } finally {
        if (timer !== undefined) clearTimeout(timer)
    }
}
