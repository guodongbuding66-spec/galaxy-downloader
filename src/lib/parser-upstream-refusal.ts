import {terminalParseRefusal} from './parse-access-policy'

/** A refusal from the actual HTTP response, never inferred from a message. */
export class ParserUpstreamRefusal extends Error {
    constructor(readonly status:number, readonly code:string) {
        super(`Upstream declined this request (HTTP ${status})`)
        this.name='ParserUpstreamRefusal'
    }
}
export function consumeUpstreamRefusal(response:Response): ParserUpstreamRefusal | undefined {
    const denial=terminalParseRefusal(response.status, undefined)
    if (!denial) return
    void response.body?.cancel().catch(()=>undefined)
    return new ParserUpstreamRefusal(response.status,denial.code)
}

export function stopOnUpstreamRefusal(response:Response): void {
    const refusal = consumeUpstreamRefusal(response)
    if (refusal) throw refusal
}
