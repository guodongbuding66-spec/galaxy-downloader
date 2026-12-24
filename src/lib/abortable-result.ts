/** The underlying request must receive the same signal. This extra guard also
 * detaches a consumer promptly if a transport/body reader returns late or
 * ignores cancellation; its eventual rejection is still handled. */
export function abortableResult<T>(promise: Promise<T>, signal?: AbortSignal | null): Promise<T> {
    if (!signal) return promise
    return new Promise<T>((resolve, reject) => {
        const clean = () => signal.removeEventListener('abort', onAbort)
        const onAbort = () => {
            clean()
            reject(signal.reason ?? new DOMException('Cancelled','AbortError'))
        }
        promise.then(
            value => { clean(); if (signal.aborted) onAbort(); else resolve(value) },
            error => { clean(); if (signal.aborted) onAbort(); else reject(error) },
        )
        if (signal.aborted) onAbort()
        else signal.addEventListener('abort', onAbort, {once: true})
    })
}
