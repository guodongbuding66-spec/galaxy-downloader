import { isTerminalParseCode } from '@/lib/parse-access-policy';

export class MediaAccessRestrictionError extends Error {
    constructor(readonly status: number, readonly code?: string) {
        super('Media access is restricted');
        this.name = 'MediaAccessRestrictionError';
    }
}

/** Explicit denials are terminal. Never switch to another media link/backend
 * or retry an HTTP access failure in an attempt to work around it. */
export function assertMediaAccess(response: Response, code?: unknown, upstreamStatus?: unknown): void {
    const deniedStatus = [401, 403, 429].includes(response.status) || [401, 403, 429].includes(Number(upstreamStatus));
    const deniedCode = typeof code === 'string' && ['RATE_LIMITED', 'TOO_MANY_REQUESTS', 'CAPTCHA_REQUIRED'].includes(code.trim().toUpperCase());
    if (deniedStatus || deniedCode || isTerminalParseCode(code)) {
        void response.body?.cancel().catch(() => undefined);
        throw new MediaAccessRestrictionError(response.status, typeof code === 'string' ? code : undefined);
    }
}

/** Keep the exact selected public media/relay URL. A browser transport failure
 * may hide an upstream denial; do not silently retry through another service. */
export async function fetchMediaResource(url: string, init?: RequestInit): Promise<Response> {
    let response: Response;
    try {
        response = await fetch(url, init);
    } catch {
        init?.signal?.throwIfAborted();
        throw new MediaAccessRestrictionError(0, 'TRANSPORT_UNVERIFIED');
    }
    assertMediaAccess(response);
    return response;
}
