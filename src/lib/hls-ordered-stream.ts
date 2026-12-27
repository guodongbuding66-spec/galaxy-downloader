/** Pull-driven, bounded ordered delivery to a browser file sink. A slow
 * segment must not allow a whole media file to accumulate behind it. */
export function createOrderedHlsStream<T>({
    items, concurrency, signal, load,
}: {
    items: readonly T[]
    concurrency: number
    signal: AbortSignal
    load: (item: T, index: number, signal: AbortSignal) => Promise<Uint8Array>
}): ReadableStream<Uint8Array> {
    const task = new AbortController()
    let stream: ReadableStreamDefaultController<Uint8Array>
    let finished = false
    let nextRequest = 0
    let nextWrite = 0
    const pending = new Map<number, Promise<Uint8Array | undefined>>()

    const dispose = () => {
        signal.removeEventListener('abort', abort)
        pending.clear()
    }
    const fail = (error: unknown) => {
        if (finished) return
        finished = true
        task.abort(error)
        dispose()
        stream.error(error)
    }
    const abort = () => fail(signal.reason)

    return new ReadableStream<Uint8Array>({
        start(controller) {
            stream = controller
            if (signal.aborted) abort()
            else signal.addEventListener('abort', abort, { once: true })
        },
        async pull(controller) {
            if (finished) return
            // Limit requested-but-not-delivered items, not just the requests
            // still on the network. The output reader advances this window.
            while (nextRequest < items.length && nextRequest - nextWrite < concurrency) {
                const index = nextRequest++
                const work = Promise.resolve().then(() => {
                    task.signal.throwIfAborted()
                    return load(items[index], index, task.signal)
                }).catch(error => {
                    fail(error)
                    return undefined
                })
                pending.set(index, work)
            }
            if (nextWrite < items.length) {
                const bytes = await pending.get(nextWrite)
                if (finished) return
                // Every resolved slot is complete or fail() has already
                // stopped the stream. No missing slot can be skipped.
                if (!bytes) {
                    fail(new Error('An ordered HLS resource is missing'))
                    return
                }
                pending.delete(nextWrite++)
                controller.enqueue(bytes)
            }
            if (nextWrite === items.length) {
                finished = true
                dispose()
                controller.close()
            }
        },
        cancel(reason) {
            if (finished) return
            finished = true
            task.abort(reason)
            dispose()
        },
    }, { highWaterMark: 0 })
}
