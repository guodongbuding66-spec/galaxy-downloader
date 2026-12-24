'use client'
import { useEffect, useRef, useState, useSyncExternalStore, type MouseEvent } from 'react'
import { useAppLocale } from '@/i18n/client'
import { IMAGE_COPY } from '@/lib/image-converter-copy'
import { checkBatch, convertLocalImage, DEFAULT_IMAGE_QUALITY, FORMATS, IMAGE_LIMITS, ImageConversionError, nextImageName, parseMaximumSide, type Failure, type ImageFormat } from '@/lib/local-image-converter'

const subscribeReady = () => () => {}
const clientReady = () => true
const serverReady = () => false
// Chromium limits bursts of native downloads on a frame. Leave enough time
// between explicit saves to respect that policy; saving a ZIP needs only one click.
const SAVE_COOLDOWN_MS = 150

type Row = { source: string; name?: string; url?: string; detail?: string; error?: Failure }
export function LocalImageConverter() {
    const locale = useAppLocale()
    const c = IMAGE_COPY[locale]
    const ready = useSyncExternalStore(subscribeReady, clientReady, serverReady)
    const [files, setFiles] = useState<File[]>([])
    const [format, setFormat] = useState<ImageFormat>('image/png')
    const [maximum, setMaximum] = useState('')
    const [quality, setQuality] = useState(DEFAULT_IMAGE_QUALITY)
    const maximumSide = parseMaximumSide(maximum)
    const [rows, setRows] = useState<Row[]>([])
    const [status, setStatus] = useState<''|'working'|'ready'|'cancelled'|'batch'|'zipError'>('')
    const [zip, setZip] = useState('')
    const [savePaused, setSavePaused] = useState(false)
    const saveTimer = useRef<ReturnType<typeof setTimeout> | null>(null)
    const task = useRef<AbortController | null>(null)
    const urls = useRef(new Set<string>())
    const busy = status === 'working'
    const clearOutputs = () => {
        for (const url of urls.current) URL.revokeObjectURL(url)
        urls.current.clear()
        setRows([]); setZip(''); setStatus('')
    }
    useEffect(() => {
        const held = urls.current
        return () => {
            task.current?.abort(); task.current = null
            if (saveTimer.current !== null) clearTimeout(saveTimer.current)
            saveTimer.current = null
            for (const url of held) URL.revokeObjectURL(url)
            held.clear()
        }
    }, [])
    const saveClick = (event: MouseEvent<HTMLAnchorElement>) => {
        if (saveTimer.current !== null) {
            event.preventDefault()
            return
        }
        // Keep the accepted link's normal browser action, never automate
        // a delayed download. A ref covers repeated clicks before React paints.
        setSavePaused(true)
        saveTimer.current = setTimeout(() => {
            saveTimer.current = null
            setSavePaused(false)
        }, SAVE_COOLDOWN_MS)
    }
    const keep = (blob: Blob) => { const url = URL.createObjectURL(blob); urls.current.add(url); return url }
    const select = (next: File[]) => {
        if (task.current) return
        clearOutputs()
        try { if (next.length) checkBatch(next); setFiles(next) }
        catch { setFiles([]); setStatus('batch') }
    }
    const start = async () => {
        if (task.current || !files.length || maximumSide === undefined) return
        clearOutputs()
        const controller = new AbortController()
        const {signal} = controller
        task.current = controller
        setStatus('working')
        const entries: {name:string; blob:Blob}[] = []
        const used = new Set<string>()
        let total = 0
        let zipped = false
        try {
            for (const file of files) {
                signal.throwIfAborted()
                let row: Row
                try {
                    const {blob, width, height} = await convertLocalImage(file, format, signal, {maximumSide, quality})
                    signal.throwIfAborted()
                    if (total + blob.size > IMAGE_LIMITS.batchBytes) throw new ImageConversionError('output')
                    total += blob.size
                    const name = nextImageName(file.name, format, used)
                    entries.push({name,blob})
                    row = {source:file.name, name, url:keep(blob), detail:width + ' × ' + height + ' px · ' + (blob.size < 1024 ? blob.size.toLocaleString(locale) + ' B' : (blob.size / 1024).toLocaleString(locale, {minimumFractionDigits: 1, maximumFractionDigits: 1}) + ' KiB')}
                } catch (e) {
                    signal.throwIfAborted()
                    row = {source:file.name, error:e instanceof ImageConversionError ? e.reason : 'invalid'}
                }
                setRows(prev => [...prev, row])
            }
            if (entries.length > 1) {
                zipped = true
                const {default: JSZip} = await import('jszip')
                signal.throwIfAborted()
                const archive = new JSZip()
                for (const e of entries) { signal.throwIfAborted(); archive.file(e.name, await e.blob.arrayBuffer()) }
                const blob = await archive.generateAsync({type:'blob', compression:'STORE'})
                signal.throwIfAborted()
                setZip(keep(blob))
            }
            setStatus('ready')
        } catch {
            // A stop invalidates all subsequent results; completed files remain downloadable.
            if (task.current === controller) setStatus(signal.aborted ? 'cancelled' : zipped ? 'zipError' : 'cancelled')
        } finally {
            if (task.current === controller) task.current = null
        }
    }
    const cls = 'rounded-md border px-3 py-2 text-sm focus-visible:outline-2 focus-visible:outline-ring disabled:opacity-50'
    return <main id="main-content" className="mx-auto w-full max-w-2xl space-y-5 px-4 py-8">
        <h1 className="text-2xl font-semibold">{c.title}</h1>
        <p className="text-sm text-muted-foreground">{c.intro}</p>
        <p className="text-xs text-muted-foreground">{c.limits}</p>
        <div className="grid min-w-0 gap-4 rounded-lg border bg-card p-4">
            <label className="grid min-w-0 gap-2 text-sm font-medium">{c.input}
                <input className={cls + ' block w-full min-w-0'} type="file" accept=".png,.jpg,.jpeg,.webp,.bmp,.gif,image/png,image/jpeg,image/webp,image/bmp,image/x-ms-bmp,image/gif" multiple disabled={!ready || busy} onChange={e => { select(Array.from(e.target.files ?? [])); e.target.value = '' }}/>
            </label>
            {files.length > 0 && <ul className="list-inside list-disc text-xs text-muted-foreground">{files.map((f,i)=><li className="break-all" key={i}>{f.name}</li>)}</ul>}
            <label className="grid gap-1 text-sm font-medium">{c.format}
                <select className={cls+' bg-background'} value={format} disabled={!ready || busy} onChange={e=>{clearOutputs();setFormat(e.target.value as ImageFormat)}}>{FORMATS.map(f=><option key={f} value={f}>{f.slice(6).toUpperCase()}</option>)}</select>
            </label>
            <div className="grid min-w-0 gap-2">
                <label htmlFor="image-maximum-side" className="text-sm font-medium">{c.maximumSide}</label>
                <input id="image-maximum-side" className={cls+' w-full min-w-0 bg-background'} type="text" inputMode="numeric"
                    placeholder={c.original} value={maximum} disabled={!ready || busy}
                    aria-invalid={maximumSide === undefined} aria-describedby={maximumSide === undefined ? 'image-size-error image-size-hint' : 'image-size-hint'}
                    onChange={e=>{clearOutputs();setMaximum(e.target.value)}}/>
                <p id="image-size-hint" className="text-xs text-muted-foreground">{c.sizeHint}</p>
                {maximumSide === undefined && <p id="image-size-error" role="alert" className="text-sm text-destructive">{c.sizeError}</p>}
            </div>
            {format === 'image/png' || format === 'image/bmp' ? <p className="text-sm text-muted-foreground">{format === 'image/png' ? c.lossless : c.bmpNote}</p> : <div className="grid min-w-0 gap-2">
                <label className="flex flex-wrap justify-between gap-2 text-sm font-medium" htmlFor="image-quality">{c.quality}<span aria-hidden="true">{quality}%</span></label>
                <input id="image-quality" type="range" className="w-full min-w-0 accent-primary" min={1} max={100} step={1}
                    disabled={!ready || busy} value={quality} aria-valuetext={quality+'%'} aria-describedby="image-quality-hint"
                    onChange={e=>{clearOutputs();setQuality(Number(e.target.value))}}/>
                <p id="image-quality-hint" className="text-xs text-muted-foreground">{c.qualityHint}</p>
            </div>}
            <button type="button" className={cls+' bg-primary text-primary-foreground'} disabled={!ready || busy || !files.length || maximumSide === undefined} onClick={()=>void start()}>{c.start}</button>
            {busy && <button type="button" className={cls} onClick={()=>task.current?.abort()}>{c.stop}</button>}
        </div>
        <p role="status" aria-live="polite" className="text-sm">{status && c[status]} {files.length > 0 && status && (status==='working'||status==='ready'||status==='cancelled') && rows.length + ' / ' + files.length}{rows.length > 0 && ' · '+c.ok+': '+rows.filter(r=>r.url).length+' · '+c.failed+': '+rows.filter(r=>r.error).length}</p>
        {rows.length > 0 && <ul className="divide-y rounded-md border px-3">{rows.map((r,i)=><li key={i} className="flex flex-wrap items-center justify-between gap-2 py-2 text-sm">
            <span className="min-w-0 break-all">{r.source}{r.error ? ' · '+c[r.error] : ' → '+r.name+' · '+r.detail}</span>
            {r.url && <a className={'font-medium underline'+(savePaused?' cursor-not-allowed opacity-50':'')}
                href={r.url} download={r.name} onClick={saveClick} aria-disabled={savePaused}
                aria-describedby="image-download-hint">{c.save}</a>}
        </li>)}</ul>}
        {zip && <a className={cls+' inline-block'+(savePaused?' cursor-not-allowed opacity-50':'')} href={zip}
            download="galaxy-images.zip" onClick={saveClick} aria-disabled={savePaused}
            aria-describedby="image-download-hint">{c.zip}</a>}
        {rows.some(r=>r.url) && <p id="image-download-hint" className="text-xs text-muted-foreground">
            {c.saveHint} <span aria-live="polite">{savePaused ? c.saveWait : ''}</span>
        </p>}
    </main>
}
