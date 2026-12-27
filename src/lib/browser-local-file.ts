import { assertMediaAccess, fetchMediaResource } from '@/lib/media-download-access';

import { verifyWholeMediaSize, wholeMediaLength } from './whole-media-response';

export interface BrowserLocalDownloadProgress {
  loaded: number
  total: number
}

export interface BrowserLocalFile {
  file: File
  storage: 'opfs' | 'memory'
  /** Actual response declaration, not filename-derived stored File.type. */
  contentType: string
  cleanup: () => Promise<void>
}

interface DownloadToLocalFileOptions {
  url: string
  filename: string
  contentType?: string
  signal?: AbortSignal
  headers?: HeadersInit
  onProgress?: (progress: BrowserLocalDownloadProgress) => void
  selectedMedia?: boolean
}

function hasOpfs(): boolean {
  return typeof navigator !== 'undefined'
    && typeof navigator.storage?.getDirectory === 'function'
}

function randomToken(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID()
  }
  return `${Date.now()}-${Math.random().toString(36).slice(2)}`
}

function copyBytesToArrayBuffer(bytes: Uint8Array): ArrayBuffer {
  const buffer = new ArrayBuffer(bytes.byteLength)
  new Uint8Array(buffer).set(bytes)
  return buffer
}

async function streamResponseToOpfs(
  response: Response,
  filename: string,
  signal?: AbortSignal,
  onProgress?: (progress: BrowserLocalDownloadProgress) => void,
): Promise<BrowserLocalFile> {
  const root = await navigator.storage.getDirectory()
  const directory = await root.getDirectoryHandle('galaxy-downloader', { create: true })
  const storageName = `${randomToken()}-${filename}`
  const handle = await directory.getFileHandle(storageName, { create: true })
  const writable = await handle.createWritable()
  const total = Number(response.headers.get('content-length') || '0')
  let loaded = 0

  try {
    if (!response.body) {
      const buffer = await response.arrayBuffer()
      if (signal?.aborted) throw new DOMException('Download aborted', 'AbortError')
      await writable.write(buffer)
      loaded = buffer.byteLength
      onProgress?.({ loaded, total: total || loaded })
    } else {
      const reader = response.body.getReader()
      try {
        while (true) {
          if (signal?.aborted) {
            await reader.cancel().catch(() => undefined)
            throw new DOMException('Download aborted', 'AbortError')
          }

          const { done, value } = await reader.read()
          if (done) break
          if (!value) continue
          await writable.write(value)
          loaded += value.byteLength
          onProgress?.({ loaded, total })
        }
      } finally {
        reader.releaseLock()
      }
    }

    await writable.close()
    const stored = await handle.getFile()

    return {
      // Keep the OPFS-backed File directly. Its generated prefix does not
      // matter to ffmpeg and retaining it avoids wrapping the large file in a
      // second Blob/File object. The original filename (and extension) remains
      // at the end of storageName.
      file: stored,
      storage: 'opfs',
      contentType: response.headers.get('content-type') || '',
      cleanup: async () => {
        await directory.removeEntry(storageName).catch(() => undefined)
      },
    }
  } catch (error) {
    await writable.abort().catch(() => undefined)
    await directory.removeEntry(storageName).catch(() => undefined)
    throw error
  }
}

async function streamResponseToMemory(
  response: Response,
  filename: string,
  contentType?: string,
  signal?: AbortSignal,
  onProgress?: (progress: BrowserLocalDownloadProgress) => void,
): Promise<BrowserLocalFile> {
  const total = Number(response.headers.get('content-length') || '0')
  const chunks: ArrayBuffer[] = []
  let loaded = 0

  if (!response.body) {
    const bytes = new Uint8Array(await response.arrayBuffer())
    chunks.push(copyBytesToArrayBuffer(bytes))
    loaded = bytes.byteLength
  } else {
    const reader = response.body.getReader()
    try {
      while (true) {
        if (signal?.aborted) {
          await reader.cancel().catch(() => undefined)
          throw new DOMException('Download aborted', 'AbortError')
        }
        const { done, value } = await reader.read()
        if (done) break
        if (!value) continue
        chunks.push(copyBytesToArrayBuffer(value))
        loaded += value.byteLength
        onProgress?.({ loaded, total })
      }
    } finally {
      reader.releaseLock()
    }
  }

  const blob = new Blob(chunks, {
    type: response.headers.get('content-type') || contentType || undefined,
  })
  const file = new File([blob], filename, { type: blob.type })
  onProgress?.({ loaded: file.size, total: total || file.size })
  return {
    file,
    storage: 'memory',
    contentType: response.headers.get('content-type') || '',
    cleanup: async () => undefined,
  }
}

export async function downloadToBrowserLocalFile({
  url,
  filename,
  contentType,
  signal,
  headers,
  onProgress,
  selectedMedia = false,
}: DownloadToLocalFileOptions): Promise<BrowserLocalFile> {
  const request = selectedMedia ? fetchMediaResource : fetch;
  const response = await request(url, {
    method: 'GET',
    cache: 'no-store',
    signal,
    headers,
  })

  assertMediaAccess(response);
  if (!response.ok) {
    throw new Error(`Download failed with HTTP ${response.status}`)
  }

  const expected = wholeMediaLength(response)
  let local: BrowserLocalFile | undefined
  if (hasOpfs()) {
    try {
      local = await streamResponseToOpfs(response, filename, signal, onProgress)
    } catch (error) {
      if (error instanceof DOMException && error.name === 'AbortError') throw error
      console.warn('[Galaxy Local] OPFS streaming failed, falling back to memory:', error)
    }
  }

  if (local) {
    try {
      signal?.throwIfAborted()
      verifyWholeMediaSize(local.file.size, expected)
      return local
    } catch (error) {
      await local.cleanup()
      throw error
    }
  }

  if (response.bodyUsed) {
    const retry = await request(url, {
      method: 'GET',
      cache: 'no-store',
      signal,
      headers,
    })
    assertMediaAccess(retry);
    if (!retry.ok) throw new Error(`Download retry failed with HTTP ${retry.status}`)
    const retryExpected = wholeMediaLength(retry)
    const memory = await streamResponseToMemory(retry, filename, contentType, signal, onProgress)
    signal?.throwIfAborted()
    verifyWholeMediaSize(memory.file.size, retryExpected)
    return memory
  }

  const memory = await streamResponseToMemory(response, filename, contentType, signal, onProgress)
  signal?.throwIfAborted()
  verifyWholeMediaSize(memory.file.size, expected)
  return memory
}
