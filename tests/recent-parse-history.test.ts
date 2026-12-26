import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import { filterRecentParseHistory, readRecentParseHistory, recentParseSourceLabel, recentParseSourceVariants } from '../src/lib/recent-parse-history'

import {
  DOWNLOAD_HISTORY_MAX_COUNT,
  DOWNLOAD_HISTORY_STORAGE_KEY,
  RECENT_PARSE_HISTORY_MAX_COUNT,
  RECENT_PARSE_HISTORY_STORAGE_KEY,
} from '../src/lib/constants'

describe('recent parse history semantics', () => {
  it('keeps the legacy browser storage key without claiming download completion', () => {
    expect(RECENT_PARSE_HISTORY_STORAGE_KEY).toBe('download-history')
    expect(DOWNLOAD_HISTORY_STORAGE_KEY).toBe(RECENT_PARSE_HISTORY_STORAGE_KEY)
    expect(DOWNLOAD_HISTORY_MAX_COUNT).toBe(RECENT_PARSE_HISTORY_MAX_COUNT)
  })

  it('labels parse-success records as recent parses in the visible workbench', () => {
    const source = readFileSync(
      resolve(process.cwd(), 'src/app/[locale]/download-history.tsx'),
      'utf8',
    )

    expect(source).toContain("title: '最近解析'")
    expect(source).toContain("title: 'Recent parses'")
    expect(source).toContain('does not delete downloaded files or the Local Engine download archive')
    expect(source).toContain('Parse success, not download completion')
  })
})

describe('local source identity and search', () => {
  const sourceA = 'https://source-a.invalid/same/path?signature=private-a#fragment'
  const sourceB = 'https://user:password@source-b.invalid:8443/other%20path?signature=private-b#other'
  const records = readRecentParseHistory([
    { url: sourceA, title: 'Same title', timestamp: 1700000000000, platform: 'generic' },
    { url: sourceB, title: 'Same title', timestamp: 1700000010000, platform: 'generic' },
  ])

  it('shows only origin and path, not credentials, query or fragment', () => {
    expect(recentParseSourceLabel(sourceA)).toBe('https://source-a.invalid/same/path')
    expect(recentParseSourceLabel(sourceB)).toBe('https://source-b.invalid:8443/other%20path')
    expect(recentParseSourceLabel('http://source-b.invalid:8080/')).toBe('http://source-b.invalid:8080/')
    expect(recentParseSourceLabel('javascript:alert(1)')).toBe('')
    expect(recentParseSourceLabel('not an URL')).toBe('')
  })

  it('looks up the exact stored source alongside the title without rewriting either', () => {
    expect(filterRecentParseHistory(records, ' source-b.INVALID ')).toEqual([records[1]])
    expect(filterRecentParseHistory(records, 'same title')).toEqual(records)
    expect(filterRecentParseHistory(records, sourceB)).toEqual([records[1]])
    expect(filterRecentParseHistory(records, 'no-match')).toEqual([])
    expect(filterRecentParseHistory(records, '  ')).toBe(records)
    expect(records.map(record => record.url)).toEqual([sourceA, sourceB])
  })
})

describe('same visible source variants', () => {
  const a = 'https://site.invalid/watch?v=owned-a&secret=one#one'
  const b = 'https://site.invalid/watch?v=owned-b&secret=two#two'
  const c = 'https://site.invalid/watch?v=owned-c&secret=three#three'
  const other = 'https://site.invalid/other?secret=four'
  const records = readRecentParseHistory([c, a, other, b].map(url => ({
    url, title: 'Same title', timestamp: 1700000000000, platform: 'generic',
  })))

  it('assigns variants only when distinct raw links share a safe shown address', () => {
    const markers = recentParseSourceVariants(records)
    expect(markers.get(a)).toEqual({ index: 1, total: 3 })
    expect(markers.get(b)).toEqual({ index: 2, total: 3 })
    expect(markers.get(c)).toEqual({ index: 3, total: 3 })
    expect(markers.has(other)).toBe(false)
    expect(recentParseSourceLabel(a)).toBe(recentParseSourceLabel(b))
    expect(recentParseSourceLabel(a)).not.toContain('secret')
    expect(records.map(record => record.url)).toEqual([c, a, other, b])
  })

  it('keeps a marker stable when the list is re-ordered, including an explicit reparse', () => {
    const markers = recentParseSourceVariants(records)
    const reordered = records.slice().reverse().map((record,index) => ({...record,timestamp:record.timestamp+index+1}))
    expect(recentParseSourceVariants(reordered)).toEqual(markers)
    const filtered = filterRecentParseHistory(records,b)
    expect(filtered.map(record => markers.get(record.url))).toEqual([{index:2,total:3}])
  })
})
