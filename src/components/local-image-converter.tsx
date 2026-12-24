'use client'
import { useEffect, useRef, useState, useSyncExternalStore } from 'react'
import { useAppLocale } from '@/i18n/client'
import { IMAGE_COPY } from '@/lib/image-converter-copy'
import { checkBatch, convertLocalImage, FORMATS, IMAGE_LIMITS, ImageConversionError, nextImageName, type Failure, type ImageFormat } from '@/lib/local-image-converter'

const subscribeReady = () => () => {}
const clientReady = () => true
const serverReady = () => false

type Row = { source: string; name?: string; url?: string; detail?: string; error?: Failure }
export function LocalImageConverter() {
    const c = IMAGE_COPY[useAppLocale()]
    const ready = useSyncExternalStore(subscribeReady, clientReady, serverReady)
    const [files, setFiles] = useState<File[]>([])
    const [format, setFormat] = useState<ImageFormat>('image/png')
    const [rows, setRows] = useState<Row[]>([])
    const [status, setStatus] = useState<''|'working'|'ready'|'cancelled'|'batch'|'zipError'>('')
    const [zip, setZip] = useState('')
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
            for (const url of held) URL.revokeObjectURL(url)
            held.clear()
        }
    }, [])
    const keep = (blob: Blob) => { const url = URL.createObjectURL(blob); urls.current.add(url); return url }
    const select = (next: File[]) => {
        if (task.current) return
        clearOutputs()
        try { if (next.length) checkBatch(next); setFiles(next) }
        catch { setFiles([]); setStatus('batch') }
    }
    const start = async () => {
        if (task.current || !files.length) return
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
                    const {blob, width, height} = await convertLocalImage(file, format, signal)
                    signal.throwIfAborted()
                    if (total + blob.size > IMAGE_LIMITS.batchBytes) throw new ImageConversionError('output')
                    total += blob.size
                    const name = nextImageName(file.name, format, used)
                    entries.push({name,blob})
                    row = {source:file.name, name, url:keep(blob), detail:width + ' × ' + height}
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
                <input className={cls + ' block w-full min-w-0'} type="file" accept=".png,.jpg,.jpeg,.webp,image/png,image/jpeg,image/webp" multiple disabled={!ready || busy} onChange={e => { select(Array.from(e.target.files ?? [])); e.target.value = '' }}/>
            </label>
            {files.length > 0 && <ul className="list-inside list-disc text-xs text-muted-foreground">{files.map((f,i)=><li className="break-all" key={i}>{f.name}</li>)}</ul>}
            <label className="grid gap-1 text-sm font-medium">{c.format}
                <select className={cls+' bg-background'} value={format} disabled={!ready || busy} onChange={e=>{clearOutputs();setFormat(e.target.value as ImageFormat)}}>{FORMATS.map(f=><option key={f} value={f}>{f.slice(6).toUpperCase()}</option>)}</select>
            </label>
            <button type="button" className={cls+' bg-primary text-primary-foreground'} disabled={busy || !files.length} onClick={()=>void start()}>{c.start}</button>
            {busy && <button type="button" className={cls} onClick={()=>task.current?.abort()}>{c.stop}</button>}
        </div>
        <p role="status" aria-live="polite" className="text-sm">{status && c[status]} {files.length > 0 && status && (status==='working'||status==='ready'||status==='cancelled') && rows.length + ' / ' + files.length}{rows.length > 0 && ' · '+c.ok+': '+rows.filter(r=>r.url).length+' · '+c.failed+': '+rows.filter(r=>r.error).length}</p>
        {rows.length > 0 && <ul className="divide-y rounded-md border px-3">{rows.map((r,i)=><li key={i} className="flex flex-wrap items-center justify-between gap-2 py-2 text-sm">
            <span className="min-w-0 break-all">{r.source}{r.error ? ' · '+c[r.error] : ' → '+r.name+' · '+r.detail}</span>
            {r.url && <a className="font-medium underline" href={r.url} download={r.name}>{c.save}</a>}
        </li>)}</ul>}
        {zip && <a className={cls+' inline-block'} href={zip} download="galaxy-images.zip">{c.zip}</a>}
    </main>
}
