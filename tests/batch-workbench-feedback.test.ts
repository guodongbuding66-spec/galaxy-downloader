import { describe, expect, it } from 'vitest'

import {batchReceiptCsv, buildBatchReceipt, filterBatchReceipt, receiptPage, type ReceiptRow} from '../src/components/downloader/batch-receipt'
import {batchReceiptCopy, issueHint} from '../src/components/downloader/batch-receipt-copy'
import type { LocalEngineBatchSubmissionResult } from '../src/lib/local-engine-bridge'

function result(overrides: Partial<LocalEngineBatchSubmissionResult> = {}): LocalEngineBatchSubmissionResult {
  return {
    ok: true,
    httpStatus: 202,
    code: 'BATCH_PARTIAL',
    format: 'txt',
    inputCount: 3,
    inputIssueCount: 1,
    attemptedCount: 2,
    acceptedCount: 1,
    rejectedCount: 1,
    startedCount: 1,
    queuedCount: 0,
    remainingCount: 1,
    stoppedCode: 'QUEUE_FULL',
    issues: [{ row: 2, code: 'INVALID_URL', message: 'Invalid URL' }],
    outcomes: [
      { row: 1, accepted: true, status: 202, code: 'ACCEPTED' },
      { row: 3, accepted: false, status: 400, code: 'BAD_REQUEST' },
    ],
    ...overrides,
  }
}

describe('read-only batch admission receipt', () => {
  it('preserves original row numbers and records submitted, rejected and input events without inventing remaining rows', () => {
    expect(buildBatchReceipt(result())).toEqual([
      {row:1, kind:'accepted', code:'ACCEPTED', http:202},
      {row:2, kind:'issue', code:'INVALID_URL', http:null},
      {row:3, kind:'rejected', code:'BAD_REQUEST', http:400},
    ])
  })

  it('does not conflate input diagnostics with outcomes, or collapse distinct original rows', () => {
    const rows = buildBatchReceipt(result({
      issues:[{row:3,code:'BAD_REQUEST',message:'source URL withheld'}],
      outcomes:[{row:3,accepted:false,status:400,code:'BAD_REQUEST'},{row:4,accepted:false,status:400,code:'BAD_REQUEST'}],
    }))
    expect(rows.map(r => [r.row, r.kind])).toEqual([[3,'issue'],[3,'rejected'],[4,'rejected']])
    expect(new Set(rows.map(r => r.code))).toEqual(new Set(['BAD_REQUEST']))
  })

  it('shows every one of 2,000 issues and 500 outcomes, with at most 20 records per page', () => {
    const rows = buildBatchReceipt(result({
      issues:Array.from({length:2000},(_,i) => ({row:i+1, code:'INVALID_URL', message:'unused'})),
      outcomes:Array.from({length:500},(_,i) => ({row:i+1, accepted:true,status:202,code:'QUEUED'})),
    }))
    const pages = Array.from({length:125}, (_,i)=>receiptPage(rows,i).visible)
    expect(pages.flat()).toEqual(rows)
    expect(pages.every(p => p.length === 20)).toBe(true)
    expect(rows).toHaveLength(2500)
    expect(receiptPage(rows,999)).toMatchObject({first:2481,last:2500,page:124})
    expect(receiptPage(rows,-3.4)).toMatchObject({first:1,last:20,page:0})
    expect(receiptPage(rows,NaN)).toMatchObject({page:0})
    expect(receiptPage([],1)).toMatchObject({first:0,last:0,pages:0,visible:[]})
  })

  it('filters the complete receipt BEFORE paging, with exact row numbers and case-insensitive code substrings', () => {
    const rows = buildBatchReceipt(result({issues:Array.from({length:121},(_,i)=>({row:i,code:'INVALID_URL',message:'invalid'}))}))
    expect(filterBatchReceipt(rows,'issue',' 99 ')).toMatchObject([{row:99}])
    expect(filterBatchReceipt(rows,'all','001')).toHaveLength(2)
    expect(filterBatchReceipt(rows,'issue','0')).toMatchObject([{row:0}])
    expect(filterBatchReceipt(rows,'issue','InValId')).toHaveLength(121)
    expect(filterBatchReceipt(rows,'accepted','bad')).toHaveLength(0)
    expect(filterBatchReceipt(rows,'accepted','')).toHaveLength(1)
  })

  it('exports only stable machine fields, never raw input, diagnostic messages, source links or spreadsheet formula strings', () => {
    const rows = buildBatchReceipt(result({issues:[
      {row:2,code:'https://example.invalid/?token=private',message:'PRIVATE'},
      {row:0,code:'=HYPERLINK("x")',message:'PRIVATE'},
      {row:4,code:'INVALID_URL',message:'https://example.invalid/?token=private'},
    ]}))
    const csv = batchReceiptCsv(rows)
    expect(csv).toMatch(/^\uFEFFrow,state,code,http_status\r\n/)
    expect(csv).toContain('0,issue,UNKNOWN,\r\n')
    expect(csv).toContain('4,issue,INVALID_URL,\r\n')
    expect(csv).toContain('3,rejected,BAD_REQUEST,400\r\n')
    expect(csv).not.toMatch(/example|private|token|hyperlink/i)
    expect(batchReceiptCsv([{row:1,kind:'issue',code:'=A1',http:null} as ReceiptRow])).not.toContain('=')
  })

  it.each(['zh','zh-tw','en','ja','es','ru'])('uses complete local labels and canonical issue hints for %s', locale => {
    const copy = batchReceiptCopy('/'+locale)
    expect(Object.values(copy).every(v=>v.trim().length>0)).toBe(true)
    for (const code of ['MISSING_URL_COLUMN','INPUT_TOO_LARGE','ROW_LIMIT','ITEM_LIMIT','INVALID_URL','INVALID_CSV','INVALID_CSV_ROW']) {
      expect(issueHint(code,copy)).not.toBe('')
    }
    expect(issueHint('OTHER',copy)).toBe('')
    if (locale !== 'en') expect(copy.note).not.toBe(batchReceiptCopy('/en').note)
  })

  it('uses English for unknown paths without reading inherited object properties', () => {
    expect(batchReceiptCopy('/toString')).toBe(batchReceiptCopy('/en'))
    expect(batchReceiptCopy(null)).toBe(batchReceiptCopy('/en'))
  })
})
