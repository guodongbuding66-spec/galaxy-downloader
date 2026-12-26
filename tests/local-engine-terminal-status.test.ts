import {describe, expect, it} from 'vitest'
import {normalizeLocalEngineBridgeStatusPayload as normalize} from '@/lib/local-engine-bridge'

const base = {ok: true, version: '1.7.0', bridgeProtocol: 5}

describe('local engine verified output and truthful progress contract', () => {
  it('keeps failed as terminal while preserving the explicit partial receipt', () => {
    expect(normalize({...base, state: 'failed', busy: false, progress: 50,
      progressDeterminate: false, progressScope: 'job', outputOutcome: 'partial',
      verifiedOutputCount: 1, verifiedItemCount: 1, expectedItemCount: 2,
      detail: 'One of two files confirmed',
    })).toMatchObject({state:'failed', busy:false, progress:50,
      progressDeterminate:false, progressScope:'job', outputOutcome:'partial',
      verifiedOutputCount:1, verifiedItemCount:1, expectedItemCount:2,
      detail:'One of two files confirmed'})
  })

  it.each(['archive-skip','archive-unverified','no-output','partial','complete'])('accepts only recognized output outcome %s', outputOutcome => {
    expect(normalize({...base, outputOutcome})?.outputOutcome).toBe(outputOutcome)
  })

  it('fails optional metadata closed, without changing the state to success', () => {
    expect(normalize({...base, state:'failed', progress:100, progressScope:'unknown',
      outputOutcome:'fake-complete', progressDeterminate:'true',
      verifiedOutputCount:-1, verifiedItemCount:'2', expectedItemCount:Infinity,
    })).toMatchObject({state:'failed', progress:99, progressScope:undefined,
      outputOutcome:undefined, progressDeterminate:undefined, verifiedOutputCount:undefined,
      verifiedItemCount:undefined, expectedItemCount:undefined})
  })

  it('keeps unknown totals distinct from zero', () => {
    const status = normalize({...base, expectedItemCount:null, verifiedOutputCount:0})
    expect(status?.expectedItemCount).toBeNull()
    expect(status?.verifiedOutputCount).toBe(0)
    expect(normalize(base)?.expectedItemCount).toBeUndefined()
  })

  it('never normalizes a non-completed snapshot to 100 percent', () => {
    for (const state of ['downloading','processing','failed','cancelled','ready']) {
      expect(normalize({...base, state, progress:100})?.progress).toBe(99)
    }
    expect(normalize({...base,state:'completed',progress:100})?.progress).toBe(100)
  })

  it('requires actual finite numeric progress before preserving a determinate flag', () => {
    for (const progress of ['100', undefined, NaN, Infinity]) {
      const status = normalize({...base,state:'downloading',progress,progressDeterminate:true,progressScope:'file'})
      expect(status?.progressDeterminate).not.toBe(true)
      expect(Number.isFinite(status?.progress)).toBe(true)
    }
  })

  it('does not invent scope, determinate progress or output verification for a legacy engine', () => {
    const status=normalize({...base,state:'completed',progress:100})
    expect(status?.progressScope).toBeUndefined()
    expect(status?.progressDeterminate).toBeUndefined()
    expect(status?.outputOutcome).toBeUndefined()
    expect(status?.verifiedOutputCount).toBeUndefined()
  })
})
