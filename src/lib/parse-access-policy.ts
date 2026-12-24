/** Terminal only when a parser explicitly identifies a rejected source or
 * access-control condition. A bare HTTP 403 may be a temporary network/CDN
 * failure, so do not infer an authorization decision from status alone. */
const TERMINAL_PARSE_CODES = new Set([
    'BAD_REQUEST', 'AUTH_REQUIRED', 'DRM_PROTECTED',
    'ACCESS_DENIED', 'CONTENT_RESTRICTED', 'BROWSER_COOKIE_UNAVAILABLE',
])

export function isTerminalParseCode(value: unknown): boolean {
    return typeof value === 'string' && TERMINAL_PARSE_CODES.has(value.trim().toUpperCase())
}
