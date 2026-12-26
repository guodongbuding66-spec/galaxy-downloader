// Chrome's older Private Network Access enum calls loopback "local"; the
// newer Local Network Access enum has a dedicated "loopback" value.
// See https://developer.chrome.com/blog/private-network-access-preflight/
// and https://developer.chrome.com/blog/local-network-access.
type LoopbackSpace = 'loopback' | 'local'
export type LoopbackRequestInit = RequestInit & { targetAddressSpace?: LoopbackSpace }

/** Choose the supported loopback hint before dispatching any network request.
 * A Request constructor is a pure capability probe, not a fetch. Browsers
 * without this dictionary member keep their normal network permission model.
 * Never call this in response to a denied/ambiguous network request to retry
 * with weaker options. All callers independently restrict URLs to loopback.
 */
export function loopbackAddressSpaceHint(): {targetAddressSpace?: LoopbackSpace} {
  if (typeof Request !== 'function') return {}
  for (const targetAddressSpace of ['loopback', 'local'] as const) {
    try {
      const init: LoopbackRequestInit = {targetAddressSpace}
      const probe = new Request('http://127.0.0.1/', init) as Request & {targetAddressSpace?: string}
      if (probe.targetAddressSpace === targetAddressSpace) return {targetAddressSpace}
      // An unknown dictionary member is silently ignored. No legacy enum is
      // available in this case, so omit the unsupported advisory member.
      return {}
    } catch (error) {
      // An older enum can reject the new value synchronously. Only construction
      // errors are inspected here; no actual fetch is retried or downgraded.
      if (!(error instanceof TypeError)) return {}
    }
  }
  return {}
}
