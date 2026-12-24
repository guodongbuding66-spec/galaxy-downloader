import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import en from '@/lib/i18n/dictionaries/en.json'
import catalog from '@/lib/platform-extractor-catalog.json'
import { getPlatformSupportItems } from '@/components/downloader/platform-support'
import type { Dictionary } from '@/lib/i18n/types'
import { i18n } from '@/lib/i18n/config'
import { getPlatformDirectoryCopy } from '@/lib/platform-directory-copy'
import {
    EXTRA_PLATFORM_EVIDENCE, PLATFORM_DIRECTORY_CATEGORIES, PLATFORM_DIRECTORY_STATUSES,
    featuredPlatformDirectoryEntry, filterPlatformDirectory, mergePlatformDirectory,
    type DirectoryFilters, type PlatformExtractorCatalog, type PlatformDirectoryEntry,
} from '@/lib/platform-directory'

const featured = getPlatformSupportItems(en as unknown as Pick<Dictionary,'guide'>).map(featuredPlatformDirectoryEntry)
const curated = [...featured,...EXTRA_PLATFORM_EVIDENCE]
const index = catalog as unknown as PlatformExtractorCatalog
const all = mergePlatformDirectory(curated,index.items,index.curatedMatchingExtractors)
const query = (query:string, filter:Partial<DirectoryFilters>={})=>filterPlatformDirectory(all,{query,category:'all',status:'all',...filter})

describe('platform directory evidence boundaries',()=>{
    it('preserves the existing 33 entries and status of only actual scoped observations',()=>{
        expect(featured).toHaveLength(33)
        expect(curated).toHaveLength(40)
        expect(featured.filter(item=>item.status==='downloadVerified').map(item=>item.key)).toEqual([
            'douyin','generic','xiaohongshu','pinterest','applePodcasts','bluesky','imgur',
        ])
        expect(featured.filter(item=>item.status==='parseVerified').map(item=>item.key)).toEqual([
            'niconico','dailymotion','streamable','twitch','kuaishou','rumble','coub','odysee','rutube',
        ])
        expect(curated.find(item=>item.key==='bluesky')?.evidence?.scope).toBe('thumbnailImage')
        expect(curated.find(item=>item.key==='the-met-open-access')?.evidence?.scope).toBe('directImageOnly')
        expect(curated.find(item=>item.key==='project-gutenberg')?.evidence?.scope).toBe('bookTextIllustration')
        expect(curated.filter(item=>item.status==='downloadVerified')).toHaveLength(14)
        for(const entry of curated) {
            if(entry.status==='attemptOnly')expect(entry.evidence).toBeUndefined()
            else expect(entry.evidence?.checkedAt).toBe('2026-12-24')
        }
    })
    it('never lets unverified extractor metadata grant a verified status',()=>{
        const liar = { key:'extractor-fictional',name:'Fictional',category:'video',aliases:[],status:'downloadVerified',
            evidence:{scope:'originalImage',checkedAt:'2027-01-01'} } as PlatformDirectoryEntry
        const duplicate = {...liar,key:'extractor-youtube',name:'YouTube'}
        const merged = mergePlatformDirectory(curated,[liar,duplicate])
        expect(merged.find(item=>item.name==='Fictional')).toMatchObject({status:'attemptOnly'})
        expect(merged.find(item=>item.name==='Fictional')?.evidence).toBeUndefined()
        expect(merged.filter(item=>item.key==='youtube')).toHaveLength(1)
        expect(merged.find(item=>item.key==='youtube')?.status).toBe('attemptOnly')
    })
    it('supports exact aliases and domains while preserving qualifying evidence scope',()=>{
        expect(query('https://www.pinterest.com/pin/142567144449130105/')[0]).toMatchObject({key:'pinterest',status:'downloadVerified'})
        expect(query('https://images.nasa.gov/details/GSFC_20171208_Archive_e001788')[0]).toMatchObject({key:'nasa-image-library',evidence:{scope:'staticImages'}})
        expect(query('https://www.loc.gov/item/2004664519/')[0]).toMatchObject({key:'library-of-congress',evidence:{scope:'staticImages'}})
        expect(query('https://www.clevelandart.org/art/1974.1')[0]).toMatchObject({key:'cleveland-museum-of-art',evidence:{scope:'staticImages'}})
        expect(query('RedNote')[0]).toMatchObject({key:'xiaohongshu',evidence:{scope:'staticImages'}})
        expect(query('b23.tv')[0]?.key).toBe('bilibili')
        expect(query('PinterestCollection')[0]?.key).toBe('pinterest')
        expect(query('TED').some(item=>item.name==='TED' && item.status==='attemptOnly')).toBe(true)
        expect(query('https://absent-example.zz-invalid.test/no-match')).toEqual([])
        expect(query('',{status:'downloadVerified'})).toHaveLength(14)
        expect(query('',{status:'parseVerified'})).toHaveLength(9)
        expect(query('',{category:'education'}).length).toBeGreaterThan(20)
        expect(query('',{category:'education',status:'downloadVerified'})).toEqual([])
    })
})
describe('versioned extractor index',()=>{
    it('corresponds to the exact configured container pin and conservative metadata counts',()=>{
        const pin = readFileSync('container-backend/requirements.txt','utf8').match(/^yt-dlp(?:\[[^\]]+\])?==(\S+)/m)?.[1]
        expect(pin).toBe('2026.8.19')
        expect(index.sourceVersion.replace(/\.0+/g,'.')).toBe(pin)
        expect(catalog.sourceUrl).toBe('https://github.com/yt-dlp/yt-dlp/blob/2026.08.19/supportedsites.md')
        expect(catalog.sourceExtractorCount).toBe(1751)
        expect(catalog.upstreamWorkingPublicDescriptionCount).toBe(1595)
        expect(index.groupCount).toBe(929)
        expect(index.items).toHaveLength(index.groupCount)
        expect(index.longtailExtractorCount).toBe(1121)
        expect(index.curatedMatchingExtractorCount).toBe(98)
        const excluded = Object.values(catalog.excludedCounts).reduce((a,b)=>a+b,0)
        expect(excluded+index.longtailExtractorCount+index.curatedMatchingExtractorCount).toBe(index.sourceExtractorCount)
        expect(catalog.excludedCounts).toMatchObject({upstream_broken:136,upstream_hidden:20,explicit_drm_path:78,age_restricted_examples:19})
        const names = index.items.flatMap(item=>item.extractorNames || [])
        expect(names).toHaveLength(index.longtailExtractorCount)
        expect(new Set(names.map(name=>name.toLowerCase())).size).toBe(names.length)
        expect(new Set(index.items.map(item=>item.key)).size).toBe(index.items.length)
        for (const item of index.items) {
            expect(item.status).toBe('attemptOnly')
            expect(item.evidence).toBeUndefined()
            expect(PLATFORM_DIRECTORY_CATEGORIES).toContain(item.category)
        }
        expect(Object.values(index.curatedMatchingExtractors).flat()).toHaveLength(98)
        expect(new Set(all.map(item=>item.key)).size).toBe(all.length)
        expect(all.length).toBeGreaterThan(900)
        expect(all.filter(item=>item.key.startsWith('extractor:')).every(item=>item.status==='attemptOnly')).toBe(true)
    })
    it('does not eagerly import the long-tail catalog in the home directory source',()=>{
        const source=readFileSync('src/components/downloader/PlatformDirectory.tsx','utf8')
        expect(source).toMatch(/import\(['"]@\/lib\/platform-extractor-catalog\.json['"]\)/)
        expect(source).not.toMatch(/from\s+['"]@\/lib\/platform-extractor-catalog\.json/)
        expect(readFileSync('vite.config.ts','utf8')).toContain('assets/platform-extractor-catalog-*.js')
    })
    it('localizes every status and classification in six languages',()=>{
        for (const locale of i18n.locales) {
            const copy=getPlatformDirectoryCopy(locale)
            for(const status of PLATFORM_DIRECTORY_STATUSES) {
                expect(copy.statusShort[status]).toBeTruthy()
                expect(copy.statusMeaning[status]).toBeTruthy()
            }
            for(const cat of PLATFORM_DIRECTORY_CATEGORIES)expect(copy.categories[cat]).toBeTruthy()
            for(const entry of curated) if(entry.evidence)expect(copy.scopes[entry.evidence.scope]).toBeTruthy()
            expect(copy.engineScope).toContain('Gallery-dl')
            expect(copy.unknownHint).toBeTruthy()
        }
    })
})
