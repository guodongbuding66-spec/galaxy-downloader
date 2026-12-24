const MAX_RANGE_HEADER_LENGTH = 128;
const MAX_SAFE_RANGE_VALUE = Number.MAX_SAFE_INTEGER;
const SINGLE_BYTE_RANGE_RE = /^bytes=(\d*)-(\d*)$/i;

/**
 * Normalize the browser Range forms used for progressive media playback while
 * rejecting multipart, malformed, or unreasonably large values before they are
 * forwarded to an upstream media host.
 */
export function normalizeSingleByteRange(value: string | null | undefined): string | null {
    if (value == null) return null;
    const candidate = value.trim();
    if (!candidate) return null;
    if (candidate.length > MAX_RANGE_HEADER_LENGTH || candidate.includes(',')) {
        throw new Error('Only one bytes range is allowed');
    }

    const match = candidate.match(SINGLE_BYTE_RANGE_RE);
    if (!match) throw new Error('Invalid Range header');
    const startRaw = match[1] || '';
    const endRaw = match[2] || '';
    if (!startRaw && !endRaw) throw new Error('Range cannot be empty');

    const parseBound = (raw: string): number | null => {
        if (!raw) return null;
        if (raw.length > 16) throw new Error('Range value is too large');
        const parsed = Number(raw);
        if (!Number.isSafeInteger(parsed) || parsed < 0 || parsed > MAX_SAFE_RANGE_VALUE) {
            throw new Error('Range value is invalid');
        }
        return parsed;
    };

    const start = parseBound(startRaw);
    const end = parseBound(endRaw);
    if (start === null && (end === null || end <= 0)) {
        throw new Error('Suffix range must be positive');
    }
    if (start !== null && end !== null && start > end) {
        throw new Error('Range start exceeds end');
    }
    return `bytes=${startRaw}-${endRaw}`;
}

/**
 * Only append a 206 that starts at the requested offset. A CDN may serve a
 * shorter prefix or omit an unknown total (RFC 9110 §§14.4 and 15.3.7).
 * For a suffix range the total is necessary to verify the starting offset.
 */
export function validPartialRange(requested: string, returned: string | null, length: string | null): boolean {
    const requestedMatch = requested.match(SINGLE_BYTE_RANGE_RE);
    const match = returned?.match(/^bytes (\d{1,16})-(\d{1,16})\/(\d{1,16}|\*)$/i);
    if (!requestedMatch || !match) return false;
    const [, left, right] = requestedMatch;
    if (!left && !right) return false;
    const start = Number(match[1]), end = Number(match[2]);
    const total = match[3] === '*' ? null : Number(match[3]);
    if (![start, end, end - start + 1].every(Number.isSafeInteger) || end < start) return false;
    if (total !== null && (!Number.isSafeInteger(total) || end >= total)) return false;
    if (length !== null && (!/^\d{1,16}$/.test(length) || Number(length) !== end - start + 1)) return false;
    if (left && !Number.isSafeInteger(Number(left)) || right && !Number.isSafeInteger(Number(right))) return false;
    if (left) return start === Number(left) && (!right || end <= Number(right));
    return total !== null && Number(right) > 0 && start === Math.max(0, total - Number(right));
}
