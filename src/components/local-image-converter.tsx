'use client'
import { useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore, type DragEvent, type MouseEvent } from 'react'
import { useAppLocale } from '@/i18n/client'
import { FolderOpen, Files, SlidersHorizontal, ArrowDownToLine, ArrowDown, ChevronRight, Download } from 'lucide-react'
import { IMAGE_WORKSPACE_COPY } from '@/lib/image-workspace-copy'
import { IMAGE_COPY } from '@/lib/image-converter-copy'
import { IMAGE_LAYOUT_COPY } from '@/lib/image-layout-copy'
import { IMAGE_TARGET_COPY } from '@/lib/image-target-copy'
import { IMAGE_QUEUE_COPY } from '@/lib/image-queue-copy'
import { BMP_DEPTH_COPY } from '@/lib/image-bmp-depth-copy'
import { TIFF_COPY } from '@/lib/image-tiff-copy'
import { IMAGE_BACKGROUND_COPY } from '@/lib/image-background-copy'
import { packImageOutputs, type ImageOutput } from '@/lib/local-image-zip'
import { admitImages } from '@/lib/local-image-queue'
import { convertLocalImage, DEFAULT_IMAGE_QUALITY, DEFAULT_MINIMUM_TARGET_QUALITY, FORMATS, IMAGE_LIMITS, ImageConversionError, nextImageName, parseMaximumSide, parseExactImageSize, parseSizeTargetKiB, parseTargetMinimumQuality, parseImageBackground, type Failure, type ImageFormat, type ImageConversionOptions } from '@/lib/local-image-converter'

const subscribeReady = () => () => {}
const clientReady = () => true
const serverReady = () => false
// Chromium limits bursts of native downloads on a frame. Leave enough time
// between explicit saves to respect that policy; saving a ZIP needs only one click.
const SAVE_COOLDOWN_MS = 150

type Row = { source: string; name?: string; url?: string; detail?: string; error?: Failure }
type QueuedFile = { id: number; file: File }
type ResizeMode = 'long-edge' | 'contain' | 'cover'
export function LocalImageConverter() {
    const locale = useAppLocale()
    const c = IMAGE_COPY[locale]
    const w = IMAGE_WORKSPACE_COPY[locale]
    const settingsHeading = useRef<HTMLHeadingElement>(null)
    const l = IMAGE_LAYOUT_COPY[locale]
    const t = IMAGE_TARGET_COPY[locale]
    const q = IMAGE_QUEUE_COPY[locale]
    const b = IMAGE_BACKGROUND_COPY[locale]
    const bmpCopy = BMP_DEPTH_COPY[locale]
    const tiffCopy = TIFF_COPY[locale]
    const ready = useSyncExternalStore(subscribeReady, clientReady, serverReady)
    const [files, setFiles] = useState<QueuedFile[]>([])
    const queue = useRef<QueuedFile[]>([])
    const nextId = useRef(0)
    const [queueMessage, setQueueMessage] = useState<''|'dropFilesOnly'|'dropLimit'|'orderChanged'>('')
    const [appendPicker, setAppendPicker] = useState(false)
    const [dragActive,setDragActive] = useState(false)
    const [removedName,setRemovedName] = useState('')
    const surface=useRef<HTMLElement>(null)
    const inputRef=useRef<HTMLInputElement>(null)
    const listRef=useRef<HTMLOListElement>(null)
    const pendingFocus=useRef<{id:number;action:'up'|'down'|'remove'}|'picker'|null>(null)
    useLayoutEffect(()=>{
        const wanted=pendingFocus.current
        if(!wanted)return
        pendingFocus.current=null
        if(wanted==='picker'){inputRef.current?.focus();return}
        const row=listRef.current?.querySelector<HTMLElement>(`[data-queue-id="${wanted.id}"]`)
        const preferred=row?.querySelector<HTMLButtonElement>(`[data-action="${wanted.action}"]:enabled`)
        const target=preferred??row?.querySelector<HTMLButtonElement>('button:enabled')??inputRef.current
        target?.focus()
    },[files])
    const [backgroundMode, setBackgroundMode] = useState<'default'|'solid'>('default')
    const [backgroundInput, setBackgroundInput] = useState('#ffffff')
    const parsedBackground = parseImageBackground(backgroundInput)
    const validBackground = backgroundMode === 'default' || parsedBackground !== undefined
    const [format, setFormat] = useState<ImageFormat>('image/png')
    const [bmpBits,setBmpBits]=useState<24|32>(24)
    const [tiffSamples,setTiffSamples]=useState<3|4>(4)
    const [maximum, setMaximum] = useState('')
    const [quality, setQuality] = useState(DEFAULT_IMAGE_QUALITY)
    const [resizeMode, setResizeMode] = useState<ResizeMode>('long-edge')
    const [targetWidth, setTargetWidth] = useState('')
    const [targetHeight, setTargetHeight] = useState('')
    const [allowUpscale, setAllowUpscale] = useState(false)
    const [sizeTarget, setSizeTarget] = useState('')
    const [minimumQualityInput, setMinimumQualityInput] = useState(String(DEFAULT_MINIMUM_TARGET_QUALITY))
    const maximumSide = parseMaximumSide(maximum)
    const exactSize = parseExactImageSize(targetWidth, targetHeight)
    const validSize = resizeMode === 'long-edge' ? maximumSide !== undefined : exactSize !== undefined
    const lossy = format === 'image/jpeg' || format === 'image/webp'
    const targetBytes = lossy ? parseSizeTargetKiB(sizeTarget) : null
    const minimumQuality = parseTargetMinimumQuality(minimumQualityInput)
    const targetActive = targetBytes !== null
    const validTargetQuality = minimumQuality !== undefined && minimumQuality <= quality
    const validTarget = targetBytes === null || (targetBytes !== undefined && validTargetQuality)
    const [rows, setRows] = useState<Row[]>([])
    const [status, setStatus] = useState<''|'working'|'ready'|'cancelled'|'zipStopped'|'zipError'>('')
    const [zip, setZip] = useState('')
    const [zipProgress,setZipProgress]=useState<number|null>(null)
    const retryEntries=useRef<ImageOutput[]|null>(null)
    const [savePaused, setSavePaused] = useState(false)
    const saveTimer = useRef<ReturnType<typeof setTimeout> | null>(null)
    const task = useRef<AbortController | null>(null)
    const urls = useRef(new Set<string>())
    const busy = status === 'working'
    const clearOutputs = () => {
        for (const url of urls.current) URL.revokeObjectURL(url)
        urls.current.clear()
        retryEntries.current=null;setZipProgress(null)
        setRows([]); setZip(''); setStatus('')
    }
    useEffect(() => {
        const held = urls.current
        // Dropping a file on the surrounding page chrome can otherwise navigate
        // away from an unsaved batch. Do not import files outside the workbench
        // or interfere with ordinary text drags in other controls.
        const outside=(event:globalThis.DragEvent)=>{
            if(event.target instanceof Node&&surface.current?.contains(event.target))return
            const transfer=event.dataTransfer
            if(!transfer||!transfer.types.some(type=>type==='Files'||type==='text/uri-list'))return
            event.preventDefault()
            transfer.dropEffect='none'
            setDragActive(false)
        }
        document.addEventListener('dragover',outside)
        document.addEventListener('drop',outside)
        return () => {
            document.removeEventListener('dragover',outside)
            document.removeEventListener('drop',outside)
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
    const replaceQueue = (next: QueuedFile[]) => {
        clearOutputs()
        queue.current = next
        setFiles(next)
        setQueueMessage('');setRemovedName('')
    }
    const select=(incoming:ArrayLike<File>,append:boolean)=>{
        if(task.current)return
        const decision=admitImages(queue.current.map(item=>item.file),incoming,append)
        if(decision.state==='empty')return
        if(decision.state!=='accepted'){setRemovedName('');setQueueMessage('dropLimit');return}
        const added=decision.added.map(file=>({id:nextId.current++,file}))
        replaceQueue(append?[...queue.current,...added]:added)
    }
    const dragOver = (event: DragEvent) => {
        // Prevent the browser navigating away on a dropped file or link.
        // Never dereference URL, text, HTML or other drag payloads.
        event.preventDefault()
        const active=ready && !task.current && event.dataTransfer.types.includes('Files')
        event.dataTransfer.dropEffect=active?'copy':'none'
        setDragActive(active)
    }
    const drop = (event: DragEvent) => {
        event.preventDefault();setDragActive(false)
        if (!ready || task.current) return
        const dropped=event.dataTransfer.files
        if(dropped.length + queue.current.length > IMAGE_LIMITS.files){setRemovedName('');setQueueMessage('dropLimit');return}
        // No directory recursion. Browser support for directory identification
        // varies; unidentified/non-raster files still fail static validation.
        const hasDirectory = Array.from(event.dataTransfer.items).some(item =>
            item.kind === 'file' && item.webkitGetAsEntry?.()?.isDirectory)
        if (!dropped.length || hasDirectory) { setRemovedName('');setQueueMessage('dropFilesOnly'); return }
        select(dropped,true)
    }
    const move = (id: number, offset: -1|1) => {
        if (task.current) return
        const next = [...queue.current]
        const index = next.findIndex(item => item.id === id)
        if (index < 0 || index+offset < 0 || index+offset >= next.length) return
        const removed = next.splice(index,1)
        next.splice(index+offset,0,removed[0]!)
        pendingFocus.current={id,action:offset<0?'up':'down'}
        replaceQueue(next)
        setQueueMessage('orderChanged')
    }
    const remove = (id: number) => {
        if (task.current) return
        const index=queue.current.findIndex(item=>item.id===id)
        if(index<0)return
        const name=queue.current[index]!.file.name
        const next=queue.current.filter(item=>item.id!==id)
        const nearest=next[Math.min(index,next.length-1)]
        pendingFocus.current=nearest?{id:nearest.id,action:'remove'}:'picker'
        replaceQueue(next);setRemovedName(name)
    }
    const buildZip=async(entries:ImageOutput[],signal:AbortSignal)=>{
        retryEntries.current=entries
        setZipProgress(0)
        const blob=await packImageOutputs(entries,signal,setZipProgress)
        signal.throwIfAborted();setZip(keep(blob));retryEntries.current=null
    }
    const retryZip=async()=>{
        const entries=retryEntries.current
        if(task.current||!entries)return
        const controller=new AbortController()
        task.current=controller;setStatus('working')
        try{await buildZip(entries,controller.signal);setStatus('ready')}
        catch{if(task.current===controller)setStatus(controller.signal.aborted?'zipStopped':'zipError')}
        finally{if(task.current===controller){task.current=null;setZipProgress(null)}}
    }
    const start = async () => {
        if (task.current || !queue.current.length || !validSize || !validTarget || !validBackground) return
        const selected = queue.current.map(item=>item.file)
        const options: ImageConversionOptions = resizeMode === 'long-edge'
            ? {maximumSide:maximumSide!,quality}
            : {maximumSide:null,quality,exact:{...exactSize!,mode:resizeMode,allowUpscale}}
        if (targetBytes !== null && targetBytes !== undefined && minimumQuality !== undefined) {
            options.target = {maximumBytes:targetBytes,minimumQuality}
        }
        if (backgroundMode === 'solid') options.background = parsedBackground!
        if(format==='image/bmp') options.bmpBits=bmpBits
        if(format==='image/tiff') options.tiffSamples=tiffSamples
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
            for (const file of selected) {
                signal.throwIfAborted()
                let row: Row
                try {
                    const {blob, width, height, qualityUsed} = await convertLocalImage(file, format, signal, options)
                    signal.throwIfAborted()
                    if (total + blob.size > IMAGE_LIMITS.batchBytes) throw new ImageConversionError('output')
                    total += blob.size
                    const name = nextImageName(file.name, format, used)
                    entries.push({name,blob})
                    const bytes = qualityUsed !== undefined || blob.size < 1024 ? blob.size.toLocaleString(locale) + ' B' :
                        (blob.size / 1024).toLocaleString(locale, {minimumFractionDigits: 1, maximumFractionDigits: 1}) + ' KiB'
                    const detail = width + ' × ' + height + ' px · ' + bytes +
                        (qualityUsed !== undefined ? ' · '+t.qualityUsed+': '+qualityUsed+'%' : '')
                    row = {source:file.name, name, url:keep(blob), detail}
                } catch (e) {
                    signal.throwIfAborted()
                    row = {source:file.name, error:e instanceof ImageConversionError ? e.reason : 'invalid'}
                    if(e instanceof ImageConversionError&&e.reason==='targetUnmet'&&e.smallestTestedBytes!==undefined) {
                        row.detail=t.smallestTested+': '+e.smallestTestedBytes.toLocaleString(locale)+' B'
                    }
                }
                setRows(prev => [...prev, row])
            }
            if (entries.length > 1) {
                zipped = true
                await buildZip(entries,signal)
            }
            setStatus('ready')
        } catch {
            // A stop invalidates all subsequent results; completed files remain downloadable.
            if (task.current === controller) setStatus(signal.aborted ? (zipped?'zipStopped':'cancelled') : zipped?'zipError':'cancelled')
        } finally {
            if (task.current === controller) { task.current = null;setZipProgress(null) }
        }
    }
    const cls = 'min-h-11 min-w-11 rounded-md border px-3 py-2 text-[15px] leading-5 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring disabled:opacity-50'
    const action = cls + ' inline-flex items-center justify-center gap-2 font-medium transition-colors duration-100 motion-reduce:transition-none'
    const secondary = action + ' bg-background hover:bg-muted active:bg-accent'
    const sectionTitle = 'flex min-w-0 items-center gap-2.5 text-lg font-semibold leading-6 tracking-tight'
    const glyph = 'size-[18px] shrink-0 text-muted-foreground'
    return <main ref={surface} id="main-content" data-image-workspace className="mx-auto w-full max-w-[78rem] space-y-6 px-4 py-6 sm:px-6 sm:py-8 lg:px-8" onDragOver={dragOver} onDrop={drop}
        onDragLeave={event=>{if(!(event.relatedTarget instanceof Node)||!event.currentTarget.contains(event.relatedTarget))setDragActive(false)}} onDragEnd={()=>setDragActive(false)}>
        <header className="space-y-2 border-b pb-5">
            <h1 className="text-[1.65rem] font-semibold leading-tight tracking-tight sm:text-3xl">{c.title}</h1>
            <p className="max-w-prose text-[15px] leading-6 text-muted-foreground">{w.lead}</p>
        </header>
        <div className="grid min-w-0 items-start gap-6 lg:grid-cols-[minmax(0,0.86fr)_minmax(0,1.14fr)] lg:gap-10">
        <section data-image-source-pane aria-labelledby="image-source-heading" className="grid min-w-0 content-start gap-4">
            <h2 id="image-source-heading" className={sectionTitle}><Files aria-hidden="true" className={glyph}/>{w.input}</h2>
            <div data-image-file-drop data-active={dragActive||undefined}
                className={'min-w-0 space-y-2 rounded-lg border border-dashed p-4 transition-colors duration-100 motion-reduce:transition-none '+(dragActive?'border-primary bg-accent':'border-border bg-muted/30')}>
                <label data-image-picker-label className="relative inline-flex min-h-12 max-w-full cursor-pointer items-center gap-2 rounded-md border bg-background px-3 py-2 text-sm font-medium transition-colors duration-100 hover:bg-muted has-[:disabled]:cursor-not-allowed has-[:disabled]:opacity-50 has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-ring motion-reduce:transition-none">
                    <FolderOpen aria-hidden="true" className="size-4 shrink-0"/><span data-image-picker-text>{c.input}</span>
                    <input ref={inputRef} className="absolute inset-0 block h-full min-h-11 w-full cursor-pointer opacity-0 disabled:cursor-not-allowed" type="file" accept=".png,.jpg,.jpeg,.webp,.bmp,.gif,.tif,.tiff,image/png,image/jpeg,image/webp,image/bmp,image/x-ms-bmp,image/gif,image/tiff" multiple disabled={!ready || busy} aria-describedby="image-file-drop-hint" onChange={e => { select(e.target.files??[],appendPicker); e.target.value = '' }}/>
                </label>
                <p id="image-file-drop-hint" className="break-words text-[13px] leading-5 text-muted-foreground">{dragActive?q.active:l.dropHint}</p>
                <label className="flex min-h-11 items-center gap-2 text-sm">
                    <input data-image-append-picker type="checkbox" checked={appendPicker} disabled={!ready||busy} onChange={e=>setAppendPicker(e.target.checked)}/>
                    {q.append}
                </label>
            </div>
            <p className="text-[13px] leading-5 text-muted-foreground">{c.limits}</p>
            {files.length > 0 && <button type="button" data-image-settings-jump aria-controls="image-settings-heading" className={secondary+' justify-self-start lg:hidden'}
                onClick={()=>{
                    const heading=settingsHeading.current
                    if (!heading) return
                    heading.focus({preventScroll:true})
                    heading.scrollIntoView({block:'start',inline:'nearest',behavior:'instant'})
                }}><ArrowDown aria-hidden="true" className="size-4"/>{w.jump}</button>}
            {queueMessage && <p role={queueMessage === 'orderChanged' ? 'status' : 'alert'} className="text-[13px] leading-5 text-muted-foreground">{l[queueMessage]}</p>}
            {removedName&&<p role="status" className="break-all text-[13px] leading-5 text-muted-foreground">{q.removed}: {removedName}</p>}
            {files.length > 0 && <section aria-label={l.queueTitle} className="min-w-0 space-y-1">
                <p className="pb-1 text-sm font-medium">{l.queueTitle} · {files.length}/{IMAGE_LIMITS.files}</p>
                <ol ref={listRef} data-image-file-queue className="min-w-0 divide-y rounded-md border px-2">
                    {files.map(({id,file},index)=><li className="flex min-w-0 flex-wrap items-center justify-between gap-x-2 gap-y-1 py-2 text-[13px] leading-5" key={id} data-image-queue-row data-queue-id={id}>
                        <div className="flex min-w-0 flex-1 basis-32 gap-2"><span className="shrink-0 tabular-nums">{index+1}.</span><span className="min-w-0 break-all" data-image-queue-name>{file.name}</span></div>
                        <div className="flex flex-wrap gap-1">
                            <button type="button" className="min-h-11 min-w-11 rounded px-2 font-medium hover:bg-muted active:bg-accent focus-visible:outline-2 focus-visible:outline-ring disabled:opacity-50 transition-colors duration-100 motion-reduce:transition-none" data-action="up" aria-label={l.moveUp+' · '+(index+1)+'. '+file.name} disabled={busy||index===0} onClick={()=>move(id,-1)}>{l.moveUp}</button>
                            <button type="button" className="min-h-11 min-w-11 rounded px-2 font-medium hover:bg-muted active:bg-accent focus-visible:outline-2 focus-visible:outline-ring disabled:opacity-50 transition-colors duration-100 motion-reduce:transition-none" data-action="down" aria-label={l.moveDown+' · '+(index+1)+'. '+file.name} disabled={busy||index===files.length-1} onClick={()=>move(id,1)}>{l.moveDown}</button>
                            <button type="button" className="min-h-11 min-w-11 rounded px-2 font-medium hover:bg-muted active:bg-accent focus-visible:outline-2 focus-visible:outline-ring disabled:opacity-50 transition-colors duration-100 motion-reduce:transition-none" data-action="remove" aria-label={l.remove+' · '+(index+1)+'. '+file.name} disabled={busy} onClick={()=>remove(id)}>{l.remove}</button>
                        </div>
                    </li>)}
                </ol>
            </section>}
            <details data-image-specs className="group/specs border-y text-[13px] leading-5 text-muted-foreground">
                <summary className="flex min-h-11 cursor-pointer list-none items-center gap-2 py-2 font-medium text-foreground focus-visible:outline-2 focus-visible:outline-ring [&::-webkit-details-marker]:hidden">
                    <ChevronRight data-image-specs-chevron aria-hidden="true" className="size-4 shrink-0 transition-transform duration-100 group-open/specs:rotate-90 motion-reduce:transition-none"/>{w.specs}
                </summary>
                <div className="space-y-2 pb-3"><p>{c.intro}</p><p data-image-tiff-scope>{tiffCopy.scope}</p></div>
            </details>
        </section>
        <div className="grid min-w-0 content-start gap-5">
        <section data-image-settings-pane aria-labelledby="image-settings-heading" className="grid min-w-0 gap-4 rounded-lg border bg-card p-4 sm:p-5">
            <h2 ref={settingsHeading} id="image-settings-heading" tabIndex={-1} className={sectionTitle+' scroll-mt-20 focus-visible:outline-2 focus-visible:outline-ring'}><SlidersHorizontal aria-hidden="true" className={glyph}/>{w.options}</h2>
            <label className="grid min-w-0 gap-1.5 text-sm font-medium">{c.format}
                <select className={cls+' bg-background'} value={format} disabled={!ready || busy} onChange={e=>{clearOutputs();setFormat(e.target.value as ImageFormat)}}>{FORMATS.map(f=><option key={f} value={f}>{f.slice(6).toUpperCase()}</option>)}</select>
            </label>
            {format==='image/bmp'&&<fieldset className="grid min-w-0 gap-2">
                <legend className="mb-1 text-sm font-medium">{bmpCopy.title}</legend>
                <div className="grid min-w-0 gap-2 sm:grid-cols-2">
                    {([24,32] as const).map(bits=><label key={bits} className="flex min-h-11 min-w-0 items-center gap-2 rounded-md border px-2 text-sm">
                        <input type="radio" name="image-bmp-depth" value={bits} checked={bmpBits===bits} disabled={!ready||busy}
                            onChange={()=>{clearOutputs();setBmpBits(bits)}}/>
                        <span className="min-w-0 break-words">{bits===24?bmpCopy.compatibility:bmpCopy.transparency}</span>
                    </label>)}
                </div>
            </fieldset>}
            {format==='image/tiff'&&<fieldset className="grid min-w-0 gap-2">
                <legend className="mb-1 text-sm font-medium">{tiffCopy.title}</legend>
                <div className="grid min-w-0 gap-2 sm:grid-cols-2">
                    {([4,3] as const).map(samples=><label key={samples} className="flex min-h-11 min-w-0 items-center gap-2 rounded-md border px-2 text-sm">
                        <input type="radio" name="image-tiff-samples" value={samples} checked={tiffSamples===samples} disabled={!ready||busy}
                            onChange={()=>{clearOutputs();setTiffSamples(samples)}}/>
                        <span className="min-w-0 break-words">{samples===4?tiffCopy.rgba:tiffCopy.rgb}</span>
                    </label>)}
                </div>
            </fieldset>}
            <fieldset className="grid min-w-0 gap-2">
                <legend className="mb-1 text-sm font-medium">{l.resizeMode}</legend>
                {(['long-edge','contain','cover'] as const).map(mode=><label key={mode} className="flex min-h-11 min-w-0 items-center gap-2 rounded-md border px-2 text-sm">
                    <input type="radio" name="image-resize-mode" value={mode} checked={resizeMode===mode} disabled={!ready||busy}
                        onChange={()=>{clearOutputs();setResizeMode(mode)}}/>
                    <span className="min-w-0 break-words">{mode==='long-edge'?l.longEdgeMode:mode==='contain'?l.containMode:l.coverMode}</span>
                </label>)}
            </fieldset>
            {resizeMode==='long-edge'?<div className="grid min-w-0 gap-2">
                <label htmlFor="image-maximum-side" className="text-sm font-medium">{c.maximumSide}</label>
                <input id="image-maximum-side" className={cls+' w-full min-w-0 bg-background'} type="text" inputMode="numeric"
                    placeholder={c.original} value={maximum} disabled={!ready || busy}
                    aria-invalid={maximumSide === undefined} aria-describedby={maximumSide === undefined ? 'image-size-error image-size-hint' : 'image-size-hint'}
                    onChange={e=>{clearOutputs();setMaximum(e.target.value)}}/>
                <p id="image-size-hint" className="text-[13px] leading-5 text-muted-foreground">{c.sizeHint}</p>
                {maximumSide === undefined && <p id="image-size-error" role="alert" className="text-sm text-destructive">{c.sizeError}</p>}
            </div>:<div className="grid min-w-0 gap-2">
                <div className="grid min-w-0 grid-cols-2 gap-2">
                    <label className="grid min-w-0 gap-1 text-sm font-medium" htmlFor="image-target-width">{l.width}
                        <input id="image-target-width" className={cls+' w-full min-w-0 bg-background'} type="text" inputMode="numeric" value={targetWidth}
                            disabled={!ready||busy} aria-invalid={!exactSize} aria-describedby="image-exact-hint image-exact-limit"
                            onChange={e=>{clearOutputs();setTargetWidth(e.target.value)}}/>
                    </label>
                    <label className="grid min-w-0 gap-1 text-sm font-medium" htmlFor="image-target-height">{l.height}
                        <input id="image-target-height" className={cls+' w-full min-w-0 bg-background'} type="text" inputMode="numeric" value={targetHeight}
                            disabled={!ready||busy} aria-invalid={!exactSize} aria-describedby="image-exact-hint image-exact-limit"
                            onChange={e=>{clearOutputs();setTargetHeight(e.target.value)}}/>
                    </label>
                </div>
                <p id="image-exact-limit" className={'text-xs '+(exactSize?'text-muted-foreground':'text-destructive')} role={!exactSize?'alert':undefined}>{l.exactLimit}</p>
                <p id="image-exact-hint" className="text-[13px] leading-5 text-muted-foreground">{resizeMode==='contain'?l.containHint:l.coverHint}</p>
                <label className="flex min-h-11 min-w-0 items-center gap-2 text-sm">
                    <input id="image-allow-upscale" type="checkbox" checked={allowUpscale} disabled={!ready||busy}
                        onChange={e=>{clearOutputs();setAllowUpscale(e.target.checked)}}/>
                    <span className="break-words">{l.allowUpscale}</span>
                </label>
            </div>}
            <fieldset className="grid min-w-0 gap-2">
                <legend className="mb-1 text-sm font-medium">{b.title}</legend>
                <div className="grid min-w-0 gap-2 sm:grid-cols-2">
                    <label className="flex min-h-11 min-w-0 items-center gap-2 rounded-md border px-2 text-sm">
                        <input type="radio" name="image-background-mode" value="default" checked={backgroundMode==='default'}
                            disabled={!ready||busy} onChange={()=>{clearOutputs();setBackgroundMode('default')}}/>
                        <span className="min-w-0 break-words">{format==='image/jpeg'||(format==='image/bmp'&&bmpBits===24)||(format==='image/tiff'&&tiffSamples===3)?b.white:b.transparent}</span>
                    </label>
                    <label className="flex min-h-11 min-w-0 items-center gap-2 rounded-md border px-2 text-sm">
                        <input type="radio" name="image-background-mode" value="solid" checked={backgroundMode==='solid'}
                            disabled={!ready||busy} onChange={()=>{clearOutputs();setBackgroundMode('solid')}}/>
                        <span className="min-w-0 break-words">{b.custom}</span>
                    </label>
                </div>
                {backgroundMode==='solid'&&<div className="grid min-w-0 gap-1">
                    <label htmlFor="image-background-hex" className="text-sm font-medium">{b.hex}</label>
                    <div className="flex min-w-0 items-center gap-2">
                        <input type="color" aria-label={b.picker} className="h-11 w-12 shrink-0 cursor-pointer rounded-md border bg-background p-1"
                            disabled={!ready||busy} value={parsedBackground??'#ffffff'}
                            onChange={e=>{clearOutputs();setBackgroundInput(e.target.value)}}/>
                        <input id="image-background-hex" className={cls+' h-11 w-full min-w-0 bg-background font-mono'} type="text"
                            maxLength={64} spellCheck={false} autoComplete="off" value={backgroundInput} placeholder="#RRGGBB" disabled={!ready||busy}
                            aria-invalid={!validBackground} aria-describedby={!validBackground?'image-background-error image-background-hint':'image-background-hint'}
                            onChange={e=>{clearOutputs();setBackgroundInput(e.target.value)}}/>
                    </div>
                    {!validBackground&&<p id="image-background-error" role="alert" className="text-xs text-destructive">{b.invalid}</p>}
                </div>}
                <p id="image-background-hint" className="text-[13px] leading-5 text-muted-foreground">{b.hint}</p>
            </fieldset>
            {!lossy ? <p className="text-sm text-muted-foreground">{format === 'image/png' ? c.lossless : format==='image/tiff'?tiffCopy.note:bmpBits===32?bmpCopy.note:c.bmpNote}</p> : <div className="grid min-w-0 gap-2">
                <label className="grid min-w-0 gap-1 text-sm font-medium" htmlFor="image-size-target">{t.size}
                    <input id="image-size-target" className={cls+' w-full min-w-0 bg-background'} type="text" inputMode="numeric" value={sizeTarget} placeholder={t.noTarget}
                        disabled={!ready||busy} aria-invalid={targetBytes===undefined} aria-describedby={targetBytes===undefined?'image-target-hint image-target-error':'image-target-hint'}
                        onChange={e=>{clearOutputs();setSizeTarget(e.target.value)}}/>
                </label>
                <p id="image-target-hint" className="text-[13px] leading-5 text-muted-foreground">{t.hint}</p>
                {targetBytes===undefined&&<p id="image-target-error" role="alert" className="text-xs text-destructive">{t.sizeError}</p>}
                <label className="flex flex-wrap justify-between gap-2 text-sm font-medium" htmlFor="image-quality">{targetActive?t.maximumQuality:c.quality}<span aria-hidden="true">{quality}%</span></label>
                <input id="image-quality" type="range" className="min-h-11 w-full min-w-0 accent-primary" min={1} max={100} step={1}
                    disabled={!ready || busy} value={quality} aria-valuetext={quality+'%'} aria-describedby="image-quality-hint"
                    onChange={e=>{clearOutputs();setQuality(Number(e.target.value))}}/>
                <p id="image-quality-hint" className="text-[13px] leading-5 text-muted-foreground">{c.qualityHint}</p>
                {targetActive&&<>
                    <label className="grid min-w-0 gap-1 text-sm font-medium" htmlFor="image-minimum-quality">{t.minimumQuality}
                        <input id="image-minimum-quality" className={cls+' w-full min-w-0 bg-background'} type="text" inputMode="numeric" value={minimumQualityInput}
                            disabled={!ready||busy} aria-invalid={!validTargetQuality} aria-describedby={!validTargetQuality?'image-target-bounds image-target-quality-error':'image-target-bounds'}
                            onChange={e=>{clearOutputs();setMinimumQualityInput(e.target.value)}}/>
                    </label>
                    {!validTargetQuality&&<p id="image-target-quality-error" role="alert" className="text-xs text-destructive">{t.qualityError}</p>}
                    <p id="image-target-bounds" className="text-[13px] leading-5 text-muted-foreground">{t.boundsHint}</p>
                </>}
            </div>}
            <button type="button" data-image-start className={action+' w-full bg-primary text-primary-foreground enabled:hover:bg-primary/90 enabled:active:bg-primary/80'} disabled={!ready || busy || !files.length || !validSize || !validTarget || !validBackground} onClick={()=>void start()}>{c.start}</button>
            {busy && <button data-image-stop type="button" className={secondary} onClick={()=>task.current?.abort()}>{c.stop}</button>}
        </section>
        <section data-image-results-pane aria-label={w.output} className="min-w-0 space-y-3 empty:hidden">
        {(status || rows.length > 0) && <h2 className={sectionTitle}><ArrowDownToLine aria-hidden="true" className={glyph}/>{w.output}</h2>}
        <p role="status" aria-live="polite" className="text-sm">{zipProgress!==null?q.packing:(status==='zipStopped'?c.cancelled:status&&c[status])} {files.length > 0 && status && (status==='working'||status==='ready'||status==='cancelled'||status==='zipStopped') && rows.length + ' / ' + files.length}{rows.length > 0 && ' · '+c.ok+': '+rows.filter(r=>r.url).length+' · '+c.failed+': '+rows.filter(r=>r.error).length}</p>
        {zipProgress!==null&&<div className="flex items-center gap-2 text-sm">
            <progress data-image-zip-progress aria-label={q.packing} className="min-w-0 flex-1 accent-primary" max={100} value={zipProgress}/>
            <span aria-hidden="true" className="tabular-nums">{zipProgress}%</span>
        </div>}
        {(status==='zipStopped'||status==='zipError')&&<button type="button" data-image-zip-retry className={cls} onClick={()=>void retryZip()}>{q.retry}</button>}
        {rows.length > 0 && <ul className="divide-y rounded-md border px-3">{rows.map((r,i)=><li key={i} className="flex flex-wrap items-center justify-between gap-2 py-2 text-sm">
            <span className="min-w-0 break-all">{r.source}{r.error ?
                ' · '+(r.error==='coverTooSmall'?l.coverTooSmall:r.error==='targetUnmet'?t.targetUnmet:c[r.error])+(r.detail?' · '+r.detail:'')
                : ' → '+r.name+' · '+r.detail}</span>
            {r.url && <a className={secondary+(savePaused?' cursor-not-allowed opacity-50':'')}
                href={r.url} download={r.name} onClick={saveClick} aria-disabled={savePaused}
                aria-describedby="image-download-hint"><Download aria-hidden="true" className="size-4"/>{c.save}</a>}
        </li>)}</ul>}
        {zip && <a className={secondary+(savePaused?' cursor-not-allowed opacity-50':'')} href={zip}
            download="galaxy-images.zip" onClick={saveClick} aria-disabled={savePaused}
            aria-describedby="image-download-hint">{c.zip}</a>}
        {rows.some(r=>r.url) && <p id="image-download-hint" className="text-[13px] leading-5 text-muted-foreground">
            {c.saveHint} <span aria-live="polite">{savePaused ? c.saveWait : ''}</span>
        </p>}
        </section>
        </div>
        </div>
    </main>
}
