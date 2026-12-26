import type { LocalEngineBridgeStatus } from '@/lib/local-engine-bridge'

export type LocalEngineStatusTone = 'success' | 'warning' | 'error' | 'neutral'

type TerminalStatus = Pick<LocalEngineBridgeStatus, 'busy' | 'state' | 'outputOutcome' | 'verifiedOutputCount'>

/** Legacy or uncertain receipts are never styled as verified success. */
export function localEngineTerminalTone(status: TerminalStatus): LocalEngineStatusTone {
  if (status.busy) return 'neutral'
  if (status.state === 'completed') {
    return status.outputOutcome === 'complete' && (status.verifiedOutputCount ?? 0) > 0
      ? 'success'
      : 'warning'
  }
  if (status.state === 'failed') {
    if (status.outputOutcome === 'partial' || status.outputOutcome === 'archive-unverified') return 'warning'
    if (status.outputOutcome === 'archive-skip') return 'neutral'
    return 'error'
  }
  return 'neutral'
}
