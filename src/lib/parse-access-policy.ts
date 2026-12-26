/** A refusal by the contacted route is terminal even if its body is HTML,
 * lacks an app error code, or wraps an upstream denial in HTTP 200. Do
 * not attribute an intermediary's HTTP status to an unobserved origin. */
const TERMINAL_PARSE_CODES = new Set([
    'BAD_REQUEST', 'AUTH_REQUIRED', 'DRM_PROTECTED', 'RATE_LIMITED',
    'ACCESS_DENIED', 'CONTENT_RESTRICTED', 'BROWSER_COOKIE_UNAVAILABLE',
])
function canonicalCode(value: unknown): string | undefined {
    if (typeof value !== 'string') return
    const code = value.trim().toUpperCase()
    if (code === 'TOO_MANY_REQUESTS') return 'RATE_LIMITED'
    if (code === 'CAPTCHA_REQUIRED') return 'ACCESS_DENIED'
    return TERMINAL_PARSE_CODES.has(code) ? code : undefined
}
export function isTerminalParseCode(value: unknown): boolean {
    return !!canonicalCode(value)
}
const statusCode = new Map([[401, 'AUTH_REQUIRED'], [403, 'ACCESS_DENIED'], [429, 'RATE_LIMITED'], [451, 'CONTENT_RESTRICTED']])
function object(value: unknown): Record<string, unknown> | undefined {
    return value && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : undefined
}
function deniedStatus(value: unknown): number | undefined {
    if (typeof value !== 'number' && !(typeof value === 'string' && /^\d{3}$/.test(value))) return
    const status = Number(value)
    return statusCode.has(status) ? status : undefined
}
export function terminalParseRefusal(httpStatus: number | undefined, payload: unknown): {code:string; status?:number} | undefined {
    const envelope = object(payload), data = object(envelope?.data)
    // Inspect protocol fields only, not user content, captions, assets, or URLs.
    const status = [httpStatus, envelope?.status, object(envelope?.details)?.upstreamStatus,
        data?.status, object(data?.details)?.upstreamStatus].map(deniedStatus).find(v => v !== undefined)
    const explicit = [envelope?.code, data?.code].map(canonicalCode).find(Boolean)
    const code = status === 429 ? 'RATE_LIMITED' : explicit ?? (status && statusCode.get(status))
    if (code) return {code, status:status ?? httpStatus}
}
