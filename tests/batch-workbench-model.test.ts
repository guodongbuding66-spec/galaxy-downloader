import { describe, expect, it } from 'vitest'

import {
  BATCH_WORKBENCH_MAX_INPUT_CHARS,
  BATCH_WORKBENCH_MAX_ITEMS,
  BATCH_WORKBENCH_MAX_ROWS,
  batchWorkbenchCanContinue,
  buildBatchWorkbenchPreview,
  detectBatchWorkbenchFormat,
} from '../src/components/downloader/batch-workbench-model'

describe('Batch Workbench preview model', () => {
  it('detects plain text, ignores blanks/comments, and preserves duplicate candidates in counts', () => {
    const input = [
      '# note',
      'https://example.com/a',
      '',
      'https://example.com/a',
      'https://example.com/b',
    ].join('\n')

    expect(detectBatchWorkbenchFormat(input)).toBe('txt')
    expect(buildBatchWorkbenchPreview(input, 'auto')).toMatchObject({
      resolvedFormat: 'txt',
      totalRows: 5,
      meaningfulRows: 3,
      estimatedItems: 3,
      ignoredRows: 2,
      headerRow: null,
    })
  })

  it('detects CSV URL headers including BOM and Chinese headers', () => {
    expect(detectBatchWorkbenchFormat('\uFEFFurl,title\nhttps://example.com/a,Demo')).toBe('csv')
    expect(detectBatchWorkbenchFormat('链接,标题\nhttps://example.com/a,示例')).toBe('csv')
    expect(detectBatchWorkbenchFormat('sourceUrl,name\nhttps://example.com/a,Demo')).toBe('csv')
  })

  it('treats the first meaningful CSV row as the header for estimated items', () => {
    const preview = buildBatchWorkbenchPreview(
      '# exported list\nurl,title\nhttps://example.com/a,A\nhttps://example.com/b,B',
      'auto',
    )

    expect(preview).toMatchObject({
      resolvedFormat: 'csv',
      totalRows: 4,
      meaningfulRows: 3,
      estimatedItems: 2,
      ignoredRows: 1,
      headerRow: 2,
    })
    expect(batchWorkbenchCanContinue(preview)).toBe(true)
  })

  it('honors an explicit format instead of auto detection', () => {
    expect(buildBatchWorkbenchPreview('url,title\nhttps://example.com/a,A', 'txt')).toMatchObject({
      resolvedFormat: 'txt',
      estimatedItems: 2,
      headerRow: null,
    })
  })

  it('fails the continue gate when canonical input bounds are exceeded', () => {
    const characterLimited = buildBatchWorkbenchPreview(`https://example.com/a\n${'x'.repeat(BATCH_WORKBENCH_MAX_INPUT_CHARS)}`)
    expect(characterLimited.overCharacterLimit).toBe(true)
    expect(batchWorkbenchCanContinue(characterLimited)).toBe(false)

    const rowLimited = buildBatchWorkbenchPreview(
      Array.from({ length: BATCH_WORKBENCH_MAX_ROWS + 1 }, () => '# ignored').join('\n'),
    )
    expect(rowLimited.overRowLimit).toBe(true)
    expect(batchWorkbenchCanContinue(rowLimited)).toBe(false)

    const itemLimited = buildBatchWorkbenchPreview(
      Array.from({ length: BATCH_WORKBENCH_MAX_ITEMS + 1 }, (_, index) => `https://example.com/${index}`).join('\n'),
    )
    expect(itemLimited.overItemLimit).toBe(true)
    expect(batchWorkbenchCanContinue(itemLimited)).toBe(false)
  })

  it('does not consider comments-only input actionable', () => {
    const preview = buildBatchWorkbenchPreview('# one\n\n# two')
    expect(preview.estimatedItems).toBe(0)
    expect(batchWorkbenchCanContinue(preview)).toBe(false)
  })
})

describe('CSV record-based admission preview', () => {
  const row = 'https://example.invalid/a,"a ""quoted"" title,\r\n# paragraph"'
  it.each([1,300,500,501])('counts %i multiline records, not physical newlines', n => {
    const preview = buildBatchWorkbenchPreview('\uFEFFurl,title\r\n'+Array(n).fill(row).join('\r\n')+'\r\n')
    expect(preview).toMatchObject({resolvedFormat:'csv', estimatedItems:n, overItemLimit:n>500, inputProblem:null})
    expect(batchWorkbenchCanContinue(preview)).toBe(n<=500)
    expect(preview.sourceRows.at(-1)).toBe(2*n)
    expect(preview.preparedInput.split(row)).toHaveLength(n+1)
  })
  it('preserves the raw quoted record bytes and maps preamble, CR-only and ignored blanks to physical source rows', () => {
    const x=buildBatchWorkbenchPreview('\uFEFF# note\r\rtitle,source_url\r , ""\r#chapter,https://example.invalid/1\r', 'auto')
    // Space before a quoted field is malformed and must not post.
    expect(batchWorkbenchCanContinue(x)).toBe(false)
    const v=buildBatchWorkbenchPreview('# header\r\rtitle,source_url\r,""\r#chapter,https://example.invalid/1\r')
    expect(v).toMatchObject({headerRow:3, estimatedItems:1, ignoredRows:3, sourceRows:[3,5],
      preparedInput:'title,source_url\n#chapter,https://example.invalid/1'})
  })
  it.each([
    ['title,name\nA,B','missing'], ['url,source_url\na,b','ambiguous'],
    ['url,title\na,"xx\nb,yy','csv'], ['url,title\na,"title"extra','csv'],
  ])('rejects an ambiguous or malformed submission before any admission', (input, inputProblem) => {
    const v=buildBatchWorkbenchPreview(input,'csv')
    expect(v.inputProblem).toBe(inputProblem)
    expect(batchWorkbenchCanContinue(v)).toBe(false)
  })
  it('leaves a missing URL as an input issue for the native engine, and does not invent tasks for empty records', () => {
    const v=buildBatchWorkbenchPreview('url,title\n,\n"",""\n,missing\na,\n\n')
    expect(v).toMatchObject({estimatedItems:2, sourceRows:[1,4,5],preparedInput:'url,title\n,missing\na,'})
  })
})

describe('native CSV parser boundary', () => {
  it.each(['"unused\ncolumn",url\na,https://example.invalid/a','title,bad-url\nhttps://example.invalid/a'])('recognizes a pasted CSV header without accidentally sending TXT', input => {
    const preview=buildBatchWorkbenchPreview(input)
    expect(preview.resolvedFormat).toBe('csv')
    expect(preview.inputProblem).toBe(input.startsWith('"') ? null : 'missing')
  })
  it('does not mistake an HTTP URL containing commas for a header', () => {
    expect(detectBatchWorkbenchFormat('https://example.invalid/a,b\nhttps://example.invalid/2')).toBe('txt')
  })
  it.each([131071,131072,131073])('measures the native per-field limit using %i decoded Unicode characters', n => {
    const valid='😀'.repeat(n-4)+'""\r\nx'
    const preview=buildBatchWorkbenchPreview('url,title\nhttps://example.invalid/1,ok\nhttps://example.invalid/2,"'+valid+'"')
    expect(batchWorkbenchCanContinue(preview)).toBe(n<=131072)
    expect(preview.inputProblem).toBe(n>131072 ? 'fieldLimit' : null)
  })
  it('rejects excess data columns rather than silently losing an extra value', () => {
    const preview=buildBatchWorkbenchPreview('title,url\nfirst,https://example.invalid/1\nsecond,https://example.invalid/2,https://example.invalid/3')
    expect(batchWorkbenchCanContinue(preview)).toBe(false)
    expect(preview.inputProblem).toBe('extraColumns')
  })
})
