/**
 * AdSense reports fill separately from its internal processing status.
 * Only an explicit unfilled slot, or a failed script with no visible ad,
 * is eligible to relinquish reserved layout space.
 */
export type AdSlotPresentation = 'pending' | 'filled' | 'optimized' | 'unfilled' | 'unavailable'

export function adSlotPresentation(
  adStatus: string | null,
  scriptState: string | null,
): AdSlotPresentation {
  switch (adStatus) {
    case 'filled': return 'filled'
    case 'unfill-optimized': return 'optimized'
    case 'unfilled': return 'unfilled'
    default: return scriptState === 'error' ? 'unavailable' : 'pending'
  }
}

/** Reserve space until a definitive empty result is outside the viewport. */
export function shouldCollapseAdSlot(
  presentation: AdSlotPresentation,
  intersectsViewport: boolean,
  alreadyCollapsed: boolean,
): boolean {
  if (presentation !== 'unfilled' && presentation !== 'unavailable') return false
  return alreadyCollapsed || !intersectsViewport
}
