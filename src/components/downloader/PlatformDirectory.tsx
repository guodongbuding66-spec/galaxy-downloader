'use client'

import { useDeferredValue, useId, useMemo, useRef, useState, useSyncExternalStore } from 'react'
import { Search, ListFilter } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { useAppLocale, useDictionary } from '@/i18n/client'
import {
    EXTRA_PLATFORM_EVIDENCE, PLATFORM_DIRECTORY_CATEGORIES, PLATFORM_DIRECTORY_STATUSES,
    featuredPlatformDirectoryEntry, filterPlatformDirectory, mergePlatformDirectory,
    type DirectoryFilters, type PlatformExtractorCatalog,
} from '@/lib/platform-directory'
import { getPlatformDirectoryCopy, directoryMessage } from '@/lib/platform-directory-copy'
import { PlatformSupportGrid } from './PlatformSupportGrid'
import { getPlatformSupportItems } from './platform-support'
import { PlatformDirectoryStatus } from './PlatformDirectoryStatus'

const PAGE_SIZE = 12
const EMPTY_FILTERS: DirectoryFilters = { query: '', category: 'all', status: 'all' }
const FIELD_CLASS = 'block min-h-11 w-full min-w-0 max-w-full rounded-lg border border-input bg-background px-2.5 text-sm focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset'
const DATE = '2026-12-24'

const subscribeReady = () => () => {}
const clientReady = () => true
const serverReady = () => false

export function PlatformDirectory({ workspace = false }: { workspace?: boolean } = {}) {
    const locale = useAppLocale()
    const dict = useDictionary()
    // A controlled search must not accept text before hydration can preserve
    // it; the server-rendered directory itself remains visible and readable.
    const ready = useSyncExternalStore(subscribeReady,clientReady,serverReady)
    const copy = getPlatformDirectoryCopy(locale)
    const searchId = useId()
    const resultsId = useId()
    const [filters, setFilters] = useState<DirectoryFilters>(EMPTY_FILTERS)
    const [browsing, setBrowsing] = useState(false)
    const [page, setPage] = useState(1)
    const [catalog, setCatalog] = useState<PlatformExtractorCatalog | null>(null)
    const [phase, setPhase] = useState<'idle'|'loading'|'ready'|'error'>('idle')
    const requestRef = useRef<Promise<void> | null>(null)
    const searchRef = useRef<HTMLInputElement>(null)
    const resultRef = useRef<HTMLHeadingElement>(null)
    const featured = useMemo(() => getPlatformSupportItems(dict).map(featuredPlatformDirectoryEntry), [dict])
    const curated = useMemo(() => [...featured,...EXTRA_PLATFORM_EVIDENCE], [featured])
    const entries = useMemo(() => mergePlatformDirectory(curated,catalog?.items || [],catalog?.curatedMatchingExtractors), [curated,catalog])
    const deferredQuery = useDeferredValue(filters.query)
    const results = useMemo(() => filterPlatformDirectory(entries, { ...filters, query: deferredQuery }), [entries,filters,deferredQuery])
    const maxPage = Math.max(1, Math.ceil(results.length / PAGE_SIZE))
    const activePage = Math.min(page,maxPage)
    const offset = (activePage - 1) * PAGE_SIZE
    const visible = results.slice(offset,offset + PAGE_SIZE)

    function loadCatalog() {
        if (requestRef.current) return requestRef.current
        setPhase('loading')
        requestRef.current = import('@/lib/platform-extractor-catalog.json')
            .then(({default: payload}) => {
                // This generated, versioned index is metadata only. It is not
                // used by the parser and cannot grant a verified status.
                setCatalog(payload as unknown as PlatformExtractorCatalog)
                setPhase('ready')
            })
            .catch(() => {
                requestRef.current = null
                setPhase('error')
            })
        return requestRef.current
    }

    function openCatalog() {
        setBrowsing(true)
        setPage(1)
        void loadCatalog()
    }

    function updateFilters(next: Partial<DirectoryFilters>) {
        setFilters(current => ({...current,...next}))
        setBrowsing(true)
        setPage(1)
        void loadCatalog()
    }

    function resetFilters() {
        setFilters(EMPTY_FILTERS)
        setPage(1)
        searchRef.current?.focus()
    }

    function changePage(next: number) {
        setPage(next)
        resultRef.current?.focus()
    }

    return (
        <div data-platform-directory className="min-w-0 space-y-3">
            <p className="max-w-prose text-[13px] leading-5 text-muted-foreground">{browsing && !workspace ? copy.intro : copy.quickIntro}</p>
            <div className={workspace ? 'grid min-w-0 gap-2 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-end' : 'min-w-0 space-y-2'}>
                <div className="min-w-0 space-y-1.5">
                <label htmlFor={searchId} className="block text-sm font-medium leading-snug">{copy.searchLabel}</label>
                <div className="relative min-w-0">
                    <Search aria-hidden="true" className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
                    <Input
                        ref={searchRef}
                        id={searchId}
                        data-platform-directory-search
                        type="search"
                        disabled={!ready}
                        value={filters.query}
                        onChange={event => updateFilters({query:event.currentTarget.value})}
                        placeholder={ready ? copy.searchPlaceholder : copy.preparing}
                        className="h-11 min-w-0 ps-9 pe-2.5 text-sm"
                    />
                </div>
                </div>
                <Button
                    type="button" variant="outline" size="sm"
                    data-platform-directory-toggle
                    disabled={!ready}
                    aria-expanded={browsing}
                    aria-controls={resultsId}
                    onClick={() => {
                        if (browsing) {
                            resetFilters()
                            setBrowsing(false)
                        } else openCatalog()
                    }}
                    className="h-auto min-h-11 w-full min-w-0 whitespace-normal px-3 py-2 text-sm leading-snug [overflow-wrap:anywhere]"
                >
                    <ListFilter aria-hidden="true" />
                    {browsing ? copy.back : copy.browse}
                </Button>
            </div>
            {browsing && !workspace ? (
                <>
                    <p className="text-[13px] leading-5 text-muted-foreground" data-platform-directory-engine-scope>{copy.engineScope}</p>
                    <div className="space-y-2 border-y py-3 text-[13px] leading-5 text-muted-foreground">
                        {PLATFORM_DIRECTORY_STATUSES.map(status => (
                            <p key={status}><span className="text-sm font-semibold text-foreground">{copy.statusShort[status]}:</span> {copy.statusMeaning[status]}</p>
                        ))}
                        <p>{directoryMessage(copy.sampleDate,{date:DATE})}</p>
                    </div>
                </>
            ) : !browsing ? (
                <p className="text-[13px] leading-5 text-muted-foreground">{directoryMessage(copy.sampleDate,{date:DATE})}</p>
            ) : null}
            <div id={resultsId} className="min-w-0 space-y-3">
                {!browsing ? (
                    <>
                        <h3 className="text-sm font-semibold">{copy.featured}</h3>
                        <PlatformSupportGrid dict={dict} copy={copy} workspace={workspace} />
                    </>
                ) : (
                    <>
                        <div className="grid min-w-0 grid-cols-[repeat(auto-fit,minmax(min(100%,9rem),1fr))] gap-2">
                            <label className="min-w-0 space-y-1.5 text-sm font-medium">
                                <span>{copy.category}</span>
                                <select
                                    data-platform-directory-category
                                    value={filters.category}
                                    onChange={event=>updateFilters({category:event.currentTarget.value as DirectoryFilters['category']})}
                                    className={FIELD_CLASS}
                                >
                                    <option value="all">{copy.all}</option>
                                    {PLATFORM_DIRECTORY_CATEGORIES.map(category=><option key={category} value={category}>{copy.categories[category]}</option>)}
                                </select>
                            </label>
                            <label className="min-w-0 space-y-1.5 text-sm font-medium">
                                <span>{copy.status}</span>
                                <select
                                    data-platform-directory-filter-status
                                    value={filters.status}
                                    onChange={event=>updateFilters({status:event.currentTarget.value as DirectoryFilters['status']})}
                                    className={FIELD_CLASS}
                                >
                                    <option value="all">{copy.all}</option>
                                    {PLATFORM_DIRECTORY_STATUSES.map(status=><option key={status} value={status}>{copy.statusShort[status]}</option>)}
                                </select>
                            </label>
                        </div>
                        {(filters.query || filters.category !== 'all' || filters.status !== 'all') && (
                            <Button type="button" variant="ghost" size="sm" onClick={resetFilters}
                                data-platform-directory-reset className="h-auto min-h-11 whitespace-normal px-3 py-2 text-sm leading-snug">{copy.filtersReset}</Button>
                        )}
                        <div role="status" aria-live="polite" className="space-y-1.5 text-[13px] leading-5 text-muted-foreground">
                            {phase === 'loading' && <p>{copy.loading}</p>}
                            {phase === 'error' && <p>{copy.loadFailed}</p>}
                            {catalog && <p data-platform-directory-source>{directoryMessage(copy.source,{version:catalog.sourceVersion,groups:catalog.groupCount,extractors:catalog.longtailExtractorCount,mapped:catalog.curatedMatchingExtractorCount})}</p>}
                            <h3 ref={resultRef} tabIndex={-1} data-platform-directory-count className="text-sm font-semibold text-foreground">
                                {directoryMessage(copy.count,{count:results.length})}
                            </h3>
                        </div>
                        {phase === 'error' && (
                            <Button type="button" variant="outline" size="sm" onClick={() => void loadCatalog()}
                                className="h-auto min-h-11 w-full whitespace-normal py-2 text-sm">{copy.retry}</Button>
                        )}
                        {results.length === 0 ? (
                            <p className="py-3 text-[13px] leading-5 text-muted-foreground" data-platform-directory-empty>{copy.empty}</p>
                        ) : (
                            <>
                                <ul role="list" data-platform-directory-results className="divide-y">
                                    {visible.map(entry=>(
                                        <li key={entry.key} data-platform-directory-entry={entry.key}
                                            className={workspace
                                                ? 'flex min-w-0 flex-col gap-2 py-3 [overflow-wrap:anywhere] sm:grid sm:grid-cols-[minmax(0,1.15fr)_minmax(0,1fr)_minmax(0,0.85fr)] sm:items-start sm:gap-4'
                                                : 'flex min-w-0 flex-col gap-1.5 py-3 [overflow-wrap:anywhere]'}>
                                            <div className="flex min-w-0 flex-col gap-1">
                                                <span data-platform-directory-entry-name className="min-w-0 text-sm font-semibold">{entry.name}</span>
                                                <span className="text-[13px] leading-5 text-muted-foreground">{copy.categories[entry.category]}</span>
                                            </div>
                                            <PlatformDirectoryStatus entry={entry} copy={copy} className="items-start [&>span:first-child]:justify-start" />
                                            {(entry.evidence || entry.key.startsWith('extractor:')) && (
                                                <div className="flex min-w-0 flex-col gap-1">
                                                    {entry.evidence && <span className="text-[13px] leading-5 text-muted-foreground">{directoryMessage(copy.sampleDate,{date:entry.evidence.checkedAt})}</span>}
                                                    {entry.key.startsWith('extractor:') && <span className="text-[13px] leading-5 text-muted-foreground">{copy.engineEntry}</span>}
                                                </div>
                                            )}
                                        </li>
                                    ))}
                                </ul>
                                <div className={workspace ? 'flex min-w-0 flex-col gap-2 sm:flex-row sm:items-center sm:justify-between' : 'flex min-w-0 flex-col gap-1.5'}>
                                    <span className="text-[13px] leading-5 text-muted-foreground" data-platform-directory-range>
                                        {directoryMessage(copy.range,{from:offset+1,to:Math.min(offset+PAGE_SIZE,results.length),total:results.length})}
                                    </span>
                                    {maxPage>1 && (
                                        <div className="grid min-w-0 grid-cols-2 gap-1.5">
                                            <Button type="button" variant="outline" size="sm" disabled={activePage===1}
                                                data-platform-directory-previous onClick={()=>changePage(activePage-1)}
                                                className="h-auto min-h-11 min-w-0 whitespace-normal px-2 py-2 text-sm leading-snug [overflow-wrap:anywhere]">{copy.previous}</Button>
                                            <Button type="button" variant="outline" size="sm" disabled={activePage===maxPage}
                                                data-platform-directory-next onClick={()=>changePage(activePage+1)}
                                                className="h-auto min-h-11 min-w-0 whitespace-normal px-2 py-2 text-sm leading-snug [overflow-wrap:anywhere]">{copy.next}</Button>
                                        </div>
                                    )}
                                </div>
                            </>
                        )}
                    </>
                )}
            </div>
            {browsing && workspace && (
                <section className="min-w-0 space-y-2 border-t pt-4" data-platform-directory-evidence-guide>
                    <h3 className="text-sm font-semibold">{copy.evidenceGuide}</h3>
                    <p className="max-w-prose text-[13px] leading-5 text-muted-foreground">{copy.intro}</p>
                    <div className="grid min-w-0 gap-3 sm:grid-cols-3">
                        {PLATFORM_DIRECTORY_STATUSES.map(status => (
                            <p key={status} className="min-w-0 text-[13px] leading-5 text-muted-foreground [overflow-wrap:anywhere]">
                                <span className="block text-sm font-semibold text-foreground">{copy.statusShort[status]}</span>
                                {copy.statusMeaning[status]}
                            </p>
                        ))}
                    </div>
                    <p className="max-w-prose text-[13px] leading-5 text-muted-foreground" data-platform-directory-engine-scope>{copy.engineScope}</p>
                    <p className="text-[13px] leading-5 text-muted-foreground">{directoryMessage(copy.sampleDate,{date:DATE})}</p>
                </section>
            )}
            {browsing && <p className="max-w-prose text-[13px] leading-5 text-muted-foreground">{copy.unknownHint}</p>}
        </div>
    )
}
