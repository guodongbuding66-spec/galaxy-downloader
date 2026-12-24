import { readFileSync } from 'node:fs'
import { expect, it } from 'vitest'

it('uses native current-document recovery, independent of potentially stale SSR query state', () => {
    const source = readFileSync('src/app/[locale]/unified-downloader.tsx', 'utf8')
    const recovery = source.match(/<div data-input-recovery[\s\S]*?<\/div>/)?.[0]
    expect(recovery).toContain('<a href=""')
    expect(recovery).not.toContain('onClick=')

    // Browsers resolve the native URL against the current document, not the
    // cached SSR render's URL. The browser regression additionally requires
    // that clicking the link loads a new document, not just changes a hash.
    const original = new URL('https://fixture.invalid/zh?play=https%3A%2F%2Fexample.invalid%2Fone&item=3&keep=Q%26A#main-content')
    const target = new URL('', original)
    expect(target.pathname).toBe(original.pathname)
    expect(target.search).toBe(original.search)
})
