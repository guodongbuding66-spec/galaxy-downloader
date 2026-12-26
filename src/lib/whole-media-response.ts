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
        if (['text/html','application/xhtml+xml','application/json'].includes(type) || type.endsWith('+json'))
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
