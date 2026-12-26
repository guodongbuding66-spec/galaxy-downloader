export const BATCH_WORKBENCH_MAX_INPUT_CHARS = 1_000_000
export const BATCH_WORKBENCH_MAX_ROWS = 2_000
export const BATCH_WORKBENCH_MAX_ITEMS = 500
// Python csv.field_size_limit() in the supported native engine. Counts decoded code points.
export const BATCH_CSV_FIELD_LIMIT = 131_072
export const BATCH_WORKBENCH_MAX_FILE_BYTES = 4_200_000

export type BatchWorkbenchFormat = 'auto' | 'txt' | 'csv'
export type BatchWorkbenchResolvedFormat = 'txt' | 'csv'

const URL_HEADERS = new Set([
  'url',
  'sourceurl',
  'link',
  '网址',
  '链接',
])

export interface BatchWorkbenchPreview {
  resolvedFormat: BatchWorkbenchResolvedFormat
  totalRows: number
  meaningfulRows: number
  estimatedItems: number
  ignoredRows: number
  headerRow: number | null
  overCharacterLimit: boolean
  overRowLimit: boolean
  preparedInput: string
  // Native CSV row numbers are logical record ordinals; the UI shows physical source lines.
  sourceRows: number[]
  inputProblem: 'csv' | 'missing' | 'ambiguous' | 'fieldLimit' | 'extraColumns' | null
  overItemLimit: boolean
}

function parseCsvCells(line: string): string[] {
  const cells: string[] = []
  let value = ''
  let quoted = false

  for (let index = 0; index < line.length; index += 1) {
    const character = line[index]
    if (character === '"') {
      if (quoted && line[index + 1] === '"') {
        value += '"'
        index += 1
      } else {
        quoted = !quoted
      }
      continue
    }
    if (character === ',' && !quoted) {
      cells.push(value.trim())
      value = ''
      continue
    }
    value += character
  }
  cells.push(value.trim())
  return cells
}

// Iterate instead of splitting a newline-heavy paste into a million allocations.
function* physicalLines(text: string) {
  const parts = /[^\r\n]*(?:\r\n|\r|\n|$)/g
  let row = 0
  for (const part of text.matchAll(parts)) {
    if (!part[0]) break
    const start = part.index
    const line = part[0].replace(/[\r\n]+$/, '')
    yield {row: ++row, start, end: start + line.length, line, eolLength: part[0].length - line.length}
  }
}

function isUrlHeader(cell: string): boolean {
  return URL_HEADERS.has(cell.toLowerCase().replace(/[ _-]/g, ''))
}

export function detectBatchWorkbenchFormat(input: string): BatchWorkbenchResolvedFormat {
  for (const {line, row} of physicalLines(input.replace(/^\uFEFF/, ''))) {
    if (row > BATCH_WORKBENCH_MAX_ROWS) break
    if (!line.trim() || line.trimStart().startsWith('#')) continue
    if (/^https?:\/\//i.test(line.trimStart())) return 'txt'
    // A quoted (possibly multiline) or comma-separated header must not
    // silently become a TXT batch if an URL field is missing/misspelled.
    if (line.includes(',') || line.trimStart().startsWith('"')) return 'csv'
    return isUrlHeader(line.trim()) ? 'csv' : 'txt'
  }
  return 'txt'
}

export function buildBatchWorkbenchPreview(input: string, format: BatchWorkbenchFormat = 'auto'): BatchWorkbenchPreview {
  const normalized = input.replace(/^\uFEFF/, '')
  const overCharacterLimit = input.length > BATCH_WORKBENCH_MAX_INPUT_CHARS
  const resolvedFormat = format === 'auto' ? (overCharacterLimit ? 'txt' : detectBatchWorkbenchFormat(normalized)) : format
  const preview: BatchWorkbenchPreview = {
    resolvedFormat, totalRows: 0, meaningfulRows: 0, ignoredRows: 0, estimatedItems: 0, headerRow: null,
    overCharacterLimit, overItemLimit: false, overRowLimit: false, inputProblem: null,
    preparedInput: '', sourceRows: [],
  }
  if (overCharacterLimit) return preview
  if (resolvedFormat === 'txt') {
    // Match the native str.splitlines boundary set, including CR-only files.
    const text = normalized.replace(/\r\n|[\r\v\f\x1c-\x1e\x85\u2028\u2029]/gu, '\n')
    for (const {line} of physicalLines(text)) {
      preview.totalRows++
      if (preview.totalRows > BATCH_WORKBENCH_MAX_ROWS) break
      if (!line.trim() || line.trimStart().startsWith('#')) preview.ignoredRows++
    }
    preview.meaningfulRows = preview.estimatedItems = preview.totalRows - preview.ignoredRows
    preview.preparedInput = input
  } else {
    const records: string[] = []
    let quoted = false, fieldStart = true, closed = false
    let recordStart = -1, sourceRow = 0, columns = 0, recordColumns = 1, fieldLength = 0
    for (const {row, line, start, end, eolLength} of physicalLines(normalized)) {
      if (recordStart < 0) {
        preview.totalRows++
        if (preview.totalRows > BATCH_WORKBENCH_MAX_ROWS) break
        // Outside quoted fields only. "#item,https://..." is data when
        // the first column is a title. Never discard it as a comment.
        if (!line.trim() || (line.trimStart().startsWith('#') && (!records.length || !line.includes(',')))) {
          preview.ignoredRows++
          continue
        }
        sourceRow = row; recordStart = start; fieldStart = true; closed = false; recordColumns = 1; fieldLength = 0
      }
      for (let i = 0; i < line.length; i++) {
        const ch = line[i]
        if (quoted && ch === '"') {
          if (line[i+1] === '"') { fieldLength++; i++ }
          else { quoted = false; closed = true }
        } else if (!quoted && ch === ',') {
          recordColumns++; fieldLength = 0; fieldStart = true; closed = false
        } else if (!quoted && ch === '"' && fieldStart) {
          quoted = true; fieldStart = false
        } else {
          if (!quoted && (closed || ch === '"')) preview.inputProblem = 'csv'
          fieldStart = false
          fieldLength++
          if (line.codePointAt(i)! > 0xffff) i++
        }
        if (fieldLength > BATCH_CSV_FIELD_LIMIT) preview.inputProblem = 'fieldLimit'
      }
      if (quoted) {
        fieldLength += eolLength
        if (fieldLength > BATCH_CSV_FIELD_LIMIT) preview.inputProblem = 'fieldLimit'
        continue
      }
      const record = normalized.slice(recordStart, end)
      if (!records.length) {
        preview.headerRow = sourceRow
        const header = parseCsvCells(record)
        columns = header.length
        const urlColumns = header.filter(isUrlHeader).length
        if (!urlColumns) preview.inputProblem = 'missing'
        if (urlColumns > 1) preview.inputProblem = 'ambiguous'
      } else if (recordColumns > columns) {
        preview.inputProblem = 'extraColumns'
      } else if (/^[\s,"]*$/u.test(record)) {
        const cells = parseCsvCells(record)
        if (cells.length <= columns && cells.every(cell => !cell)) {
          preview.ignoredRows++
          recordStart = -1
          continue
        }
      }
      records.push(record)
      preview.sourceRows.push(sourceRow)
      recordStart = -1
    }
    if (quoted) preview.inputProblem = 'csv'
    preview.meaningfulRows = records.length
    preview.estimatedItems = Math.max(0, records.length - 1)
    preview.preparedInput = records.join('\n')
  }
  preview.overItemLimit = preview.estimatedItems > BATCH_WORKBENCH_MAX_ITEMS
  preview.overRowLimit = preview.totalRows > BATCH_WORKBENCH_MAX_ROWS
  return preview
}

export function batchWorkbenchCanContinue(preview: BatchWorkbenchPreview): boolean {
  return preview.estimatedItems > 0 && !preview.inputProblem && !preview.overCharacterLimit
    && !preview.overRowLimit && !preview.overItemLimit
}
