import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

describe('local browser processing headers', () => {
  it('keeps the Worker cross-origin isolated with a compatibility fallback path', () => {
    const source = readFileSync(resolve(process.cwd(), 'worker/index.ts'), 'utf8')

    expect(source).toContain('Cross-Origin-Opener-Policy')
    expect(source).toContain('same-origin')
    expect(source).toContain('Cross-Origin-Embedder-Policy')
    expect(source).toContain('credentialless')
    expect(source).toContain('Origin-Agent-Cluster')
  })

  it('applies matching COEP to asset-first module workers and the service worker', () => {
    const staticHeaders = readFileSync(resolve(process.cwd(), 'public/_headers'), 'utf8')
    expect(staticHeaders).toMatch(/\/assets\/\*\n  Cache-Control: public, max-age=31536000, immutable\n  Cross-Origin-Embedder-Policy: credentialless/)
    expect(staticHeaders).toMatch(/\/sw\.js\n  Cross-Origin-Embedder-Policy: credentialless/)
  })

  it('does not precache worker entry points under the bundled asset directory', () => {
    const vite = readFileSync(resolve(process.cwd(), 'vite.config.ts'), 'utf8')
    const serviceWorker = readFileSync(resolve(process.cwd(), 'src/sw.ts'), 'utf8')
    expect(vite).toContain('assets/*worker*.js')
    expect(serviceWorker).toContain('request.destination === "worker"')
  })
})
