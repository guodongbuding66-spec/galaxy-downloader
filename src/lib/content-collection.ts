import { repairSharedImageEntry, isMislabelledSharedImageDownload } from '@/lib/image-download-source'
import type { UnifiedParseResult } from '@/lib/types'
export type ContentData = NonNullable<UnifiedParseResult['data']>
export type CollectionRow = { url: string; data?: ContentData; error?: string }
export const MAX_COLLECTION_LINKS = 20
export const MAX_ARCHIVE_BYTES = 128 * 1024 * 1024
export class CollectionInputError extends Error {
  constructor(readonly reason: 'length' | 'count', message: string) { super(message) }
}
export function parseCollectionLinks(input: string): string[] {
  if (input.length > 100_000) throw new CollectionInputError('length', 'Input exceeds 100,000 characters')
  const urls = new Set<string>()
  for (const match of input.matchAll(/https?:\/\/[^\s<>"，。；、]+/gi)) {
    try {
      const url = new URL(match[0].replace(/[),.;]+$/, ''))
      if (url.username || url.password) continue
      url.hash = ''
      urls.add(url.href)
    } catch { /* ignore malformed URLs */ }
  }
  if (urls.size > MAX_COLLECTION_LINKS) throw new CollectionInputError('count', 'Maximum 20 unique links per collection')
  return [...urls]
}
export function collectionAssetUrl(value: unknown): string | null {
  if (typeof value !== 'string' || !value.trim()) return null
  const raw = value.trim()
  try {
    // Preserve exact, signed upstream URLs. Only known same-origin media
    // relays may be represented as relative paths.
    if (raw.startsWith('/') && !raw.startsWith('//')) {
      const url = new URL(raw, 'https://galaxy.invalid')
      if (url.origin === 'https://galaxy.invalid' && ['/api/proxy-image','/api/proxy-media'].includes(url.pathname)) return raw
      return null
    }
    const url = new URL(raw)
    if (!['http:','https:'].includes(url.protocol) || url.username || url.password) return null
    return raw
  } catch { return null }
}
export function imageSources(data: ContentData): string[] {
  const images = (data.images || []).map(repairSharedImageEntry).map(x => !x ? null : typeof x === 'string' ? collectionAssetUrl(x) : collectionAssetUrl(x.downloadUrl) || collectionAssetUrl(x.url)).filter((x): x is string => Boolean(x))
  // The cover may be a resized copy of the first gallery image.
  const cover = isMislabelledSharedImageDownload(data.cover) ? null : collectionAssetUrl(data.cover)
  return [...new Set(images.length ? images : cover ? [cover] : [])]
}
export function collectionText(data: ContentData): string {
  return data.textContent?.trim() || data.desc?.trim() || data.markdownContent?.trim() || ''
}
function csvCell(value: unknown): string {
  let text = String(value ?? '')
  if (/^[\s\uFEFF]*[=+@-]/.test(text) || /^[\t\r\n]/.test(text)) text = "'" + text
  return '"' + text.replace(/"/g, '""') + '"'
}
export function collectionMatrix(rows: CollectionRow[]): unknown[][] {
  return [
    ['source','platform','title','author','published','caption','images','video','status','error'],
    ...rows.map(({url,data,error}) => [url,data?.platform,data?.title,data?.author,data?.publishedAt,data ? collectionText(data) : '',data ? imageSources(data).length : 0,data?.downloadVideoUrl || data?.originDownloadVideoUrl || '',data ? 'ok' : 'failed',error]),
  ]
}
export function collectionCsv(rows: CollectionRow[]): string {
  return '\uFEFF' + collectionMatrix(rows).map(row => row.map(csvCell).join(',')).join('\r\n')
}
export async function readArchiveAsset(response: Response, limit: number, signal?: AbortSignal): Promise<Uint8Array<ArrayBuffer>> {
  if (!response.ok || !response.body) throw new Error('Asset unavailable: HTTP ' + response.status)
  if (Number(response.headers.get('content-length')) > limit) throw new Error('Archive byte limit reached')
  const reader = response.body.getReader()
  const parts: Uint8Array[] = []
  let size = 0
  try {
    for (;;) {
      if (signal?.aborted) throw new DOMException('Cancelled','AbortError')
      const {done,value} = await reader.read()
      if (done) break
      size += value.byteLength
      if (size > limit) throw new Error('Archive byte limit reached')
      parts.push(value)
    }
  } catch (error) {
    await reader.cancel().catch(() => undefined)
    throw error
  } finally { reader.releaseLock() }
  if (!size) throw new Error('Empty asset')
  const bytes = new Uint8Array(size)
  let offset = 0
  for (const part of parts) { bytes.set(part, offset); offset += part.byteLength }
  return bytes
}
