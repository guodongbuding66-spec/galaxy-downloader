import { describe, expect, it } from 'vitest'
import { localEngineTerminalTone } from '@/lib/local-engine-status-presentation'

describe('visual semantics remain faithful to the actual receipt', () => {
  it('styles only verified, nonempty completion as success', () => {
    expect(localEngineTerminalTone({ busy: false, state: 'completed', outputOutcome: 'complete', verifiedOutputCount: 2 })).toBe('success')
    expect(localEngineTerminalTone({ busy: false, state: 'completed' })).toBe('warning')
    expect(localEngineTerminalTone({ busy: false, state: 'completed', outputOutcome: 'complete', verifiedOutputCount: 0 })).toBe('warning')
    expect(localEngineTerminalTone({ busy: false, state: 'completed', outputOutcome: 'partial', verifiedOutputCount: 1 })).toBe('warning')
    expect(localEngineTerminalTone({ busy: true, state: 'completed', outputOutcome: 'complete', verifiedOutputCount: 1 })).toBe('neutral')
  })
  it('keeps partial and uncertain output distinct from failure and neutral cancellation or skip', () => {
    expect(localEngineTerminalTone({ busy: false, state: 'failed', outputOutcome: 'partial' })).toBe('warning')
    expect(localEngineTerminalTone({ busy: false, state: 'failed', outputOutcome: 'archive-unverified' })).toBe('warning')
    expect(localEngineTerminalTone({ busy: false, state: 'failed', outputOutcome: 'archive-skip' })).toBe('neutral')
    expect(localEngineTerminalTone({ busy: false, state: 'failed', outputOutcome: 'no-output' })).toBe('error')
    expect(localEngineTerminalTone({ busy: false, state: 'failed' })).toBe('error')
    expect(localEngineTerminalTone({ busy: false, state: 'cancelled' })).toBe('neutral')
    expect(localEngineTerminalTone({ busy: true, state: 'downloading' })).toBe('neutral')
  })
})
