'use client'
import { useEffect, useRef, useState } from 'react'
import { useAppLocale } from '@/i18n/client'
import { collectionLabels } from '@/lib/collection-labels'
import { CollectionSnapshotCompare } from './CollectionSnapshotCompare'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import { requestUnifiedParse, UnifiedParseReloadError } from '@/lib/unified-parse'
import { CollectionInputError, collectionCsv, collectionText, imageSources, parseCollectionLinks, type CollectionRow } from '@/lib/content-collection'

function save(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url; anchor.download = name; anchor.click()
  setTimeout(() => URL.revokeObjectURL(url), 30000)
}

type Operation = 'parsing' | 'archive' | 'spreadsheet'
type Task = {kind: Operation; controller: AbortController | null}
type ParseMode = 'new' | 'continue' | 'retry'

export function ContentCollectionWorkbench() {
  const locale = useAppLocale()
  const copy = collectionLabels[locale]
  const [input,setInput] = useState('')
  const [batchUrls,setBatchUrls] = useState<string[]>([])
  const [rows,setRows] = useState<CollectionRow[]>([])
  const [operation,setOperation] = useState<Operation|null>(null)
  const [stopping,setStopping] = useState(false)
  const [message,setMessage] = useState('')
  const [media,setMedia] = useState(false)
  const [subtitles,setSubtitles] = useState(true)
  const active = useRef<Task|null>(null)
  const busy=operation!==null
  const canStop=operation==='parsing'||operation==='archive'
  const pending=batchUrls.length-rows.length
  const failedRows=rows.filter(row=>!row.data).length

  useEffect(()=>()=>{ const task=active.current; active.current=null; task?.controller?.abort() },[])

  function begin(kind:Operation):Task|null {
    if(active.current)return null
    const task:Task={kind,controller:kind==='spreadsheet'?null:new AbortController()}
    active.current=task
    setOperation(kind);setStopping(false)
    return task
  }
  function end(task:Task) {
    if(active.current!==task)return
    active.current=null
    setOperation(null);setStopping(false)
  }
  function stop() {
    const task=active.current
    if(!task?.controller || task.controller.signal.aborted)return
    setStopping(true);setMessage(copy.stopping)
    task.controller.abort()
  }
  async function run(mode:ParseMode) {
    if(active.current)return
    let urls=batchUrls
    if(mode==='new'){
      try { urls=parseCollectionLinks(input) }
      catch(error) { setMessage(error instanceof CollectionInputError ? (error.reason === 'count' ? copy.links : copy.tooLong) : String(error)); return }
      if(!urls.length){setMessage(copy.valid);return}
    }
    // Continue/retry always refer to the previous batch snapshot. Completed
    // rows (including previous failures during a retry) stay in original order.
    const output=new Map((mode==='new'?[]:rows).map(row=>[row.url,row]))
    const targets=mode==='new'?urls:urls.filter(url=>mode==='continue'?!output.has(url):output.has(url)&&!output.get(url)?.data)
    if(!targets.length)return
    const task=begin('parsing')
    if(!task)return
    const signal=task.controller!.signal
    if(mode==='new'){setBatchUrls(urls);setRows([])}
    const ordered=()=>urls.flatMap(url=>{const row=output.get(url);return row?[row]:[]})
    try {
      for(const [i,url] of targets.entries()){
        if(signal.aborted||active.current!==task)break
        setMessage(copy.parsing+' '+(i+1)+'/'+targets.length)
        let row:CollectionRow
        try {
          const result=await requestUnifiedParse(url,signal,{deferReload:true})
          if(signal.aborted||active.current!==task)break
          row={url,data:result.data}
        } catch(error) {
          // A cancellation/reload is not a parser failure nor a successful row.
          if(signal.aborted||active.current!==task||error instanceof UnifiedParseReloadError)break
          row={url,error:error instanceof Error?error.message:String(error)}
        }
        if(signal.aborted||active.current!==task)break
        output.set(url,row)
        setRows(ordered())
      }
      if(active.current===task){
        const completed=ordered(), successes=completed.filter(row=>row.data).length
        setMessage(copy.succeeded+' '+successes+'/'+urls.length+' · '+copy.failed+' '+(completed.length-successes)+' · '+copy.pending+' '+(urls.length-completed.length)+(signal.aborted?copy.stopped:''))
      }
    } finally {end(task)}
  }
  function csv() {
    if(active.current||!rows.length)return
    save(new Blob([collectionCsv(rows)],{type:'text/csv;charset=utf-8'}),'galaxy-collection.csv')
  }
  async function spreadsheet() {
    if(!rows.length)return
    const task=begin('spreadsheet')
    if(!task)return
    setMessage(copy.excelPreparing)
    try{
      const {collectionXlsx}=await import('@/lib/collection-xlsx')
      const blob=await collectionXlsx(rows)
      if(active.current!==task)return
      save(blob,'galaxy-collection.xlsx');setMessage(copy.excelReady)
    }catch(error){if(active.current===task)setMessage(String(error))}
    finally{end(task)}
  }
  async function archive() {
    if(!rows.length)return
    const task=begin('archive')
    if(!task)return
    const controller=task.controller!
    try {
      const {buildCollectionArchive}=await import('@/lib/collection-archive-builder')
      controller.signal.throwIfAborted()
      const {blob,saved,failed,skipped,imageRateLimited}=await buildCollectionArchive(rows,{task:controller,copy,locale,setMessage:value=>{if(active.current===task&&!controller.signal.aborted)setMessage(value)},media,subtitles})
      if(active.current!==task||controller.signal.aborted)return
      save(blob,'galaxy-collection.zip')
      setMessage(copy.zipReady+' '+saved+' · '+copy.failed+' '+failed+(skipped?' · '+copy.notAttempted+' '+skipped:'')+(imageRateLimited?' · '+copy.imageRateLimit:''))
    }catch(error){if(active.current===task)setMessage(controller.signal.aborted?copy.archiveStopped:String(error))}
    finally{if(active.current===task&&controller.signal.aborted)setMessage(copy.archiveStopped);end(task)}
  }
  return <><details className="rounded-lg border bg-card">
    <summary className="cursor-pointer px-3 py-3 text-sm font-medium">{copy.heading}</summary>
    <div className="space-y-3 border-t p-3">
      <label className="block text-xs font-medium" htmlFor="collection-links">{copy.links}</label>
      <Textarea id="collection-links" rows={5} value={input} maxLength={100000} disabled={busy} onChange={e=>setInput(e.target.value)} placeholder={copy.placeholder} />
      <div className="flex flex-wrap gap-2">
        <Button type="button" disabled={busy||!input.trim()} onClick={()=>void run('new')}>{batchUrls.length?copy.newCollection:copy.collect}</Button>
        {pending>0&&<Button type="button" variant="outline" disabled={busy} onClick={()=>void run('continue')}>{copy.continueCollection} ({pending})</Button>}
        {failedRows>0&&<Button type="button" variant="outline" disabled={busy} onClick={()=>void run('retry')}>{copy.retryCollection} ({failedRows})</Button>}
        <Button type="button" variant="outline" disabled={!canStop||stopping} onClick={stop}>{copy.stop}</Button>
        <Button type="button" variant="outline" disabled={busy||!rows.length} onClick={csv}>CSV</Button>
        <Button type="button" variant="outline" disabled={busy||!rows.length} onClick={()=>void spreadsheet()}>Excel (.xlsx)</Button>
        <Button type="button" variant="outline" disabled={busy||!rows.length} onClick={()=>void archive()}>{copy.zip}</Button>
      </div>
      <label className="flex items-center gap-2 text-xs"><input type="checkbox" checked={media} disabled={busy} onChange={e=>setMedia(e.target.checked)} />{copy.media}</label>
      <label className="flex items-center gap-2 text-xs"><input type="checkbox" checked={subtitles} disabled={busy} onChange={e=>setSubtitles(e.target.checked)} />{copy.subtitles}</label>
      <p className="text-xs text-muted-foreground">{copy.notice} {copy.offlineHint}</p>
      {batchUrls.length>0&&<p className="text-xs text-muted-foreground">{copy.resumeHint}</p>}
      <p role="status" aria-live="polite" className="text-xs">{message}</p>
      <div className="max-h-80 overflow-auto divide-y">{rows.map(row=><div key={row.url} data-collection-row data-status={row.data?'success':'failed'} className="py-2 text-xs"><p className="font-medium break-all">{row.data?.title || row.url}</p>{row.data?.textScope&&<p className="text-muted-foreground">{row.data.textScope==='body'?copy.documentBodyScope:copy.documentSummaryScope}</p>}<p className="break-words text-muted-foreground whitespace-pre-wrap line-clamp-3">{row.data ? collectionText(row.data) || copy.noCaption : row.error}</p>{row.data && <p>{imageSources(row.data).length} {copy.images}</p>}</div>)}</div>
    </div>
  </details><CollectionSnapshotCompare /></>
}
