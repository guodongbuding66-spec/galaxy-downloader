'use client'
import { useRef, useState } from 'react'
import { useAppLocale } from '@/i18n/client'
import { collectionLabels } from '@/lib/collection-labels'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import { requestUnifiedParse } from '@/lib/unified-parse'
import { CollectionInputError, collectionCsv, collectionText, imageSources, parseCollectionLinks, type CollectionRow } from '@/lib/content-collection'

function save(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url; anchor.download = name; anchor.click()
  setTimeout(() => URL.revokeObjectURL(url), 30000)
}

export function ContentCollectionWorkbench() {
  const locale = useAppLocale()
  const copy = collectionLabels[locale]
  const [input,setInput] = useState('')
  const [rows,setRows] = useState<CollectionRow[]>([])
  const [busy,setBusy] = useState(false)
  const [message,setMessage] = useState('')
  const [media,setMedia] = useState(false)
  const [subtitles,setSubtitles] = useState(true)
  const controller = useRef<AbortController | null>(null)
  const running = useRef(false)
  async function run() {
    if (running.current) return
    let urls: string[]
    try { urls = parseCollectionLinks(input) }
    catch(error) { setMessage(error instanceof CollectionInputError ? (error.reason === 'count' ? copy.links : copy.tooLong) : String(error)); return }
    if (!urls.length) { setMessage(copy.valid); return }
    const task = new AbortController(); controller.current = task; running.current = true; setBusy(true); setRows([])
    const output: CollectionRow[] = []
    try {
      for (const url of urls) {
        if (task.signal.aborted) break
        setMessage(copy.parsing + ' ' + (output.length + 1) + '/' + urls.length)
        try { const result = await requestUnifiedParse(url); output.push({url,data:result.data}) }
        catch(error) { output.push({url,error:error instanceof Error ? error.message : String(error)}) }
        setRows([...output])
      }
      setMessage(copy.succeeded + ' ' + output.filter(row => row.data).length + '/' + urls.length + (task.signal.aborted ? copy.stopped : ''))
    } finally { running.current = false; controller.current = null; setBusy(false) }
  }
  async function spreadsheet() {
    if (running.current || !rows.length) return
    running.current=true;setBusy(true)
    try{const {collectionXlsx}=await import('@/lib/collection-xlsx');save(await collectionXlsx(rows),'galaxy-collection.xlsx');setMessage(copy.excelReady)}
    catch(error){setMessage(String(error))}
    finally{running.current=false;setBusy(false)}
  }
  async function archive() {
    if (running.current || !rows.length) return
    const task = new AbortController(); controller.current = task; running.current = true; setBusy(true)
    try {
      const {buildCollectionArchive} = await import('@/lib/collection-archive-builder')
      const {blob,saved,failed} = await buildCollectionArchive(rows,{task,copy,locale,setMessage,media,subtitles})
      save(blob,'galaxy-collection.zip')
      setMessage(copy.zipReady+' '+saved+' · '+copy.failed+' '+failed)
    }catch(error){setMessage(String(error))}
    finally{running.current=false;controller.current=null;setBusy(false)}
  }
  return <details className="rounded-lg border bg-card">
    <summary className="cursor-pointer px-3 py-3 text-sm font-medium">{copy.heading}</summary>
    <div className="space-y-3 border-t p-3">
      <label className="block text-xs font-medium" htmlFor="collection-links">{copy.links}</label>
      <Textarea id="collection-links" rows={5} value={input} maxLength={100000} disabled={busy} onChange={e=>setInput(e.target.value)} placeholder={copy.placeholder} />
      <div className="flex flex-wrap gap-2">
        <Button type="button" disabled={busy||!input.trim()} onClick={()=>void run()}>{copy.collect}</Button>
        <Button type="button" variant="outline" disabled={!busy} onClick={()=>controller.current?.abort()}>{copy.stop}</Button>
        <Button type="button" variant="outline" disabled={busy||!rows.length} onClick={()=>save(new Blob([collectionCsv(rows)],{type:'text/csv;charset=utf-8'}),'galaxy-collection.csv')}>CSV</Button>
        <Button type="button" variant="outline" disabled={busy||!rows.length} onClick={()=>void spreadsheet()}>Excel (.xlsx)</Button>
        <Button type="button" variant="outline" disabled={busy||!rows.length} onClick={()=>void archive()}>{copy.zip}</Button>
      </div>
      <label className="flex items-center gap-2 text-xs"><input type="checkbox" checked={media} disabled={busy} onChange={e=>setMedia(e.target.checked)} />{copy.media}</label>
      <label className="flex items-center gap-2 text-xs"><input type="checkbox" checked={subtitles} disabled={busy} onChange={e=>setSubtitles(e.target.checked)} />{copy.subtitles}</label>
      <p className="text-xs text-muted-foreground">{copy.notice} {copy.offlineHint}</p>
      <p role="status" aria-live="polite" className="text-xs">{message}</p>
      <div className="max-h-80 overflow-auto divide-y">{rows.map(row=><div key={row.url} className="py-2 text-xs"><p className="font-medium break-all">{row.data?.title || row.url}</p><p className="break-words text-muted-foreground whitespace-pre-wrap line-clamp-3">{row.data ? collectionText(row.data) || copy.noCaption : row.error}</p>{row.data && <p>{imageSources(row.data).length} {copy.images}</p>}</div>)}</div>
    </div>
  </details>
}
