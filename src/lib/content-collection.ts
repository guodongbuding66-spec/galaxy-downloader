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
/** Pair the URL that is actually saved with its preview URL. Signed URLs are
 * opaque: never strip, decode or swap query parameters to guess identity. */
export function collectionImages(data: ContentData): {url: string; aliases: string[]}[] {
  const imageMap = new Map<string, Set<string>>()
  for (const input of data.images || []) {
    const item = repairSharedImageEntry(input)
    if (!item) continue
    const preview = collectionAssetUrl(typeof item === 'string' ? item : item.url)
    const url = (typeof item === 'object' && collectionAssetUrl(item.downloadUrl)) || preview
    if (!url) continue
    const aliases = imageMap.get(url) ?? new Set<string>()
    aliases.add(url)
    if (preview) aliases.add(preview)
    imageMap.set(url, aliases)
  }
  const cover = !isMislabelledSharedImageDownload(data.cover) && collectionAssetUrl(data.cover)
  if (!imageMap.size && cover) imageMap.set(cover, new Set([cover]))
  // If two downloads share a preview, the preview alone cannot identify the
  // correct file (even if only one download later succeeds).
  const owner = new Map<string,string | null>()
  for (const [url, aliases] of imageMap) for (const alias of aliases) {
    if (!owner.has(alias)) owner.set(alias, url)
    else if (owner.get(alias) !== url) owner.set(alias, null)
  }
  return Array.from(imageMap, ([url, aliases]) => ({url, aliases: [...aliases].filter(alias =>
    alias === url || !imageMap.has(alias) && owner.get(alias) === url)}))
}
export function imageSources(data: ContentData): string[] {
  return collectionImages(data).map(image => image.url)
}
export function collectionText(data: ContentData): string {
  return data.textContent?.trim() || data.desc?.trim() || data.markdownContent?.trim() || ''
}
function csvCell(value: unknown): string {
  let text = String(value ?? '')
  if (/^[\s\uFEFF]*[=+@-]/.test(text) || /^[\t\r\n]/.test(text)) text = "'" + text
  return '"' + text.replace(/"/g, '""') + '"'
}
export const COLLECTION_COLUMNS = ['source','platform','title','author','published','caption','images','video','status','error','text_scope'] as const
export function collectionMatrix(rows: CollectionRow[]): unknown[][] {
  return [
    [...COLLECTION_COLUMNS],
    ...rows.map(({url,data,error}) => [url,data?.platform,data?.title,data?.author,data?.publishedAt,data ? collectionText(data) : '',data ? imageSources(data).length : 0,data?.downloadVideoUrl || data?.originDownloadVideoUrl || '',data ? 'ok' : 'failed',error,data?.textScope || '']),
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
