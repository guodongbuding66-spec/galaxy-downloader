// Compare Galaxy CSV exports, not live pages. All field values remain inert
// strings; neither URLs nor spreadsheet formula prefixes are interpreted.
import { COLLECTION_COLUMNS, MAX_COLLECTION_LINKS } from './content-collection'

export const MAX_SNAPSHOT_BYTES = 4 * 1024 * 1024
type SnapshotProblem = 'size' | 'format' | 'duplicate' | 'read'
export class SnapshotError extends Error {
  constructor(readonly reason: SnapshotProblem) { super(reason) }
}
export type Snapshot = Map<string, readonly string[]>
export type SnapshotChangeKind = 'beforeOnly' | 'afterOnly' | 'changed' | 'unchanged'
export type SnapshotChange = {source: string; kind: SnapshotChangeKind; statusBefore: string | null; statusAfter: string | null; fields: {field: typeof COLLECTION_COLUMNS[number]; before: string | null; after: string | null}[]}

// Bounded, single forward scan. Quoted newlines retain their original bytes
// after UTF-8 decoding, including CRLF versus LF within a quoted caption.
export function parseCollectionSnapshot(input: string): Snapshot {
  const bad = () => { throw new SnapshotError('format') }
  if (input.length > MAX_SNAPSHOT_BYTES) throw new SnapshotError('size')
  const text = input.charCodeAt(0) === 0xfeff ? input.slice(1) : input
  const result: Snapshot = new Map()
  let start = 0, records = 0
  const special = /[",\r\n]/g
  while (start < text.length) {
    if (records > MAX_COLLECTION_LINKS) bad()
    const row: string[] = []
    for (;;) {
      if (row.length >= COLLECTION_COLUMNS.length) bad()
      let end: number, value: string
      if (text[start] === '"') {
        let q = start + 1, doubled = false
        for (;;) {
          q = text.indexOf('"', q)
          if (q < 0) bad()
          if (text[q + 1] !== '"') break
          q += 2; doubled = true
        }
        value = text.slice(start + 1, q)
        if (doubled) value = value.replace(/""/g, '"')
        end = q + 1
      } else {
        special.lastIndex = start
        const next = special.exec(text)
        end = next ? next.index : text.length
        value = text.slice(start, end)
      }
      row.push(value)
      const delimiter = text[end]
      if (delimiter === ',') { start = end + 1; continue }
      if (delimiter !== undefined && delimiter !== '\r' && delimiter !== '\n') bad()
      start = end + (delimiter === '\r' && text[end + 1] === '\n' ? 2 : 1)
      break
    }
    if (row.length !== COLLECTION_COLUMNS.length) bad()
    if (records++ === 0) {
      if (!COLLECTION_COLUMNS.every((column, i) => row[i] === column)) bad()
    } else {
      const source = row[0]!
      // The source is the original exact row key; do not drop signed search
      // parameters, canonicalize different links, or use batch row numbers.
      if (!/^https?:\/\//i.test(source) || /[\u0000-\u0020\u007f]/u.test(source)) bad()
      try {
        const url = new URL(source)
        if (!url.host || url.username || url.password) bad()
      } catch { bad() }
      if (row[8] !== 'ok' && row[8] !== 'failed') bad()
      if (result.has(source)) throw new SnapshotError('duplicate')
      result.set(source, row)
    }
  }
  if (!records) bad()
  return result
}

export async function readCollectionSnapshot(file: Blob): Promise<Snapshot> {
  if (file.size > MAX_SNAPSHOT_BYTES) throw new SnapshotError('size')
  let bytes: ArrayBuffer
  try { bytes = await file.arrayBuffer() } catch { throw new SnapshotError('read') }
  if (bytes.byteLength !== file.size) throw new SnapshotError('read')
  let value: string
  try { value = new TextDecoder('utf-8', {fatal: true}).decode(bytes) }
  catch { throw new SnapshotError('format') }
  return parseCollectionSnapshot(value)
}

export function compareCollectionSnapshots(before: Snapshot, after: Snapshot): SnapshotChange[] {
  return Array.from(new Set([...before.keys(), ...after.keys()]), source => {
    const old = before.get(source), now = after.get(source)
    const fields = COLLECTION_COLUMNS.flatMap((field, i) => {
      if (i === 0 || old?.[i] === now?.[i]) return []
      return [{field, before: old?.[i] ?? null, after: now?.[i] ?? null}]
    })
    return {source, statusBefore: old?.[8] ?? null, statusAfter: now?.[8] ?? null, kind: !old ? 'afterOnly' : !now ? 'beforeOnly' : fields.length ? 'changed' : 'unchanged', fields}
  })
}
