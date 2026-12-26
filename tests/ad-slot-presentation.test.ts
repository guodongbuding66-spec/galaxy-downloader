import { describe, expect, it } from 'vitest'
import { adSlotPresentation, shouldCollapseAdSlot } from '@/lib/ad-slot-presentation'

describe('layout reservation for real advertising state', () => {
  it('never hides a pending, fulfilled, or provider-optimized ad', () => {
    expect(adSlotPresentation(null, null)).toBe('pending')
    expect(adSlotPresentation(null, 'loaded')).toBe('pending')
    expect(adSlotPresentation('filled', 'error')).toBe('filled')
    expect(adSlotPresentation('unfill-optimized', 'error')).toBe('optimized')
    for (const state of ['pending', 'filled', 'optimized'] as const) {
      for (const visible of [true, false]) {
        expect(shouldCollapseAdSlot(state, visible, false)).toBe(false)
        expect(shouldCollapseAdSlot(state, visible, true)).toBe(false)
      }
    }
  })

  it('waits for an explicit unfilled status or actual script failure', () => {
    expect(adSlotPresentation('unfilled', 'loaded')).toBe('unfilled')
    expect(adSlotPresentation(null, 'error')).toBe('unavailable')
    // data-adsbygoogle-status="done" is NOT an authoritative fill result.
    expect(adSlotPresentation('done', 'loaded')).toBe('pending')
    expect(adSlotPresentation('unknown', 'loading')).toBe('pending')
  })

  it('retains space in the visible viewport, collapses only when outside, and keeps that collapse stable', () => {
    for (const state of ['unfilled', 'unavailable'] as const) {
      expect(shouldCollapseAdSlot(state, true, false)).toBe(false)
      expect(shouldCollapseAdSlot(state, false, false)).toBe(true)
      expect(shouldCollapseAdSlot(state, true, true)).toBe(true)
    }
    expect(shouldCollapseAdSlot('filled', false, true)).toBe(false)
  })
})
