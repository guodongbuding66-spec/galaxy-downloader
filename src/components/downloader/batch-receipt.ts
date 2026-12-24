import type {LocalEngineBatchSubmissionResult} from '@/lib/local-engine-bridge'

export type ReceiptKind = 'issue' | 'rejected' | 'accepted'
export type ReceiptFilter = 'all' | ReceiptKind
export type ReceiptRow = Readonly<{row: number; kind: ReceiptKind; code: string; http: number | null}>
export const RECEIPT_PAGE_SIZE = 20

// A receipt reports admissions, NOT completed downloads. Unattempted items have
// a count but no row records in the protocol; never infer their identities.
export function receiptCode(code: string): string {
  return /^[A-Z][A-Z0-9_]{0,63}$/.test(code) ? code : 'UNKNOWN'
}

export function buildBatchReceipt(result: LocalEngineBatchSubmissionResult): ReceiptRow[] {
  const rows: ReceiptRow[] = [
    ...result.issues.map(({row, code}) => ({row, kind: 'issue' as const, code: receiptCode(code), http: null})),
    ...result.outcomes.map(({row, accepted, code, status}) => ({
      row, kind: accepted ? 'accepted' as const : 'rejected' as const, code: receiptCode(code), http: status,
    })),
  ]
  return rows.sort((left, right) => left.row - right.row)
}

export function filterBatchReceipt(rows: readonly ReceiptRow[], filter: ReceiptFilter, query: string): ReceiptRow[] {
  const search = query.trim().toUpperCase()
  const number = /^[0-9]+$/.test(search)
  return rows.filter(item => (filter === 'all' || item.kind === filter)
    && (!search || (number ? item.row === Number(search) : item.code.includes(search))))
}

export function receiptPage(rows: readonly ReceiptRow[], index: number) {
  const pages = Math.ceil(rows.length / RECEIPT_PAGE_SIZE)
  const page = Math.max(0, Math.min(pages - 1, Number.isFinite(index) ? Math.floor(index) : 0))
  const from = page * RECEIPT_PAGE_SIZE
  const visible = rows.slice(from, from + RECEIPT_PAGE_SIZE)
  return {page, pages, first: visible.length ? from + 1 : 0, last: from + visible.length, visible}
}

// Deliberately excludes source URLs, filenames, titles and free-form engine messages.
// Only normalized row/status integers, fixed states and sanitized machine codes.
export function batchReceiptCsv(rows: readonly ReceiptRow[]): string {
  return '\uFEFF' + ['row,state,code,http_status', ...rows.map(r =>
    [r.row, r.kind, receiptCode(r.code), r.http ?? ''].join(','))].join('\r\n') + '\r\n'
}
