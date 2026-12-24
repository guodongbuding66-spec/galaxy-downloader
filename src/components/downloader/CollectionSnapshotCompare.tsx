'use client'
import {useEffect, useId, useRef, useState} from 'react'
import {useAppLocale} from '@/i18n/client'
import {Button} from '@/components/ui/button'
import {COLLECTION_COLUMNS} from '@/lib/content-collection'
import {snapshotCopy} from '@/lib/collection-snapshot-copy'
import {compareCollectionSnapshots, MAX_SNAPSHOT_BYTES, readCollectionSnapshot, SnapshotError, type SnapshotChange} from '@/lib/collection-snapshot'

const kinds = ['changed','beforeOnly','afterOnly','unchanged'] as const
function excerpts(a: string | null, b: string | null) {
  let first = 0
  if (a && b) {
    const length = Math.min(a.length, b.length)
    while (first < length && a.charCodeAt(first) === b.charCodeAt(first)) first++
  }
  return [a,b].map(value => {
    if (value === null || value.length <= 480) return value
    let from = Math.max(0, first - 100), end = Math.min(value.length, from + 480)
    // Avoid cutting a UTF-16 surrogate pair at an excerpt boundary.
    if (from && /[\uDC00-\uDFFF]/u.test(value[from] || '')) from--
    if (end < value.length && /[\uD800-\uDBFF]/u.test(value[end-1]!)) end++
    return (from ? '…' : '') + value.slice(from,end) + (end < value.length ? '…' : '')
  })
}

export function CollectionSnapshotCompare() {
  const copy = snapshotCopy[useAppLocale()]
  const id = useId()
  const [files,setFiles] = useState<[File|null, File|null]>([null,null])
  const [result,setResult] = useState<SnapshotChange[]|null>(null)
  const [issue,setIssue] = useState<{side:0|1; code: SnapshotError['reason']}|null>(null)
  const [busy,setBusy] = useState(false)
  const [reset,setReset] = useState(0)
  const reportRef=useRef<{result:SnapshotChange[]; url:string}|null>(null)
  useEffect(() => () => {
    const report=reportRef.current
    if (report && report.result===result) {
      reportRef.current=null
      // Let a download clicked just before clearing the results acquire the
      // Blob. Repeated saves of an unchanged report share a single object URL.
      setTimeout(() => URL.revokeObjectURL(report.url),100)
    }
  },[result])
  const ticket = useRef(0)
  const inFlight = useRef<object|null>(null)
  const firstInput = useRef<HTMLInputElement>(null)
  const clearFocus = useRef(false)
  useEffect(() => () => { ticket.current++; inFlight.current=null }, [])
  useEffect(() => { if (clearFocus.current) { clearFocus.current = false; firstInput.current?.focus() } }, [reset])
  function select(side: 0|1, file: File|null) {
    ticket.current++
    setResult(null)
    setIssue(null)
    setFiles(previous => side === 0 ? [file, previous[1]] : [previous[0],file])
  }
  function clear() {
    ticket.current++; setResult(null); setIssue(null); setFiles([null,null])
    clearFocus.current=true; setReset(value => value+1)
  }
  async function compare() {
    if (inFlight.current || !files[0] || !files[1]) return
    const task = {}; inFlight.current=task; setBusy(true); setResult(null); setIssue(null)
    const version=++ticket.current
    let side: 0|1=0
    try {
      const before=await readCollectionSnapshot(files[0])
      if (version !== ticket.current) return
      side=1
      const after=await readCollectionSnapshot(files[1])
      if (version === ticket.current) setResult(compareCollectionSnapshots(before,after))
    } catch (error) {
      if (version === ticket.current) setIssue({side, code:error instanceof SnapshotError ? error.reason : 'read'})
    } finally {
      if (inFlight.current===task) { inFlight.current=null; setBusy(false) }
    }
  }
  function exportReport() {
    if (result === null) return
    if (reportRef.current?.result !== result) {
      const data={schema:'galaxy-collection-comparison/1', key:'source', scope:'exported CSV fields only', entries:result}
      reportRef.current={result,url:URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}))}
    }
    const a=document.createElement('a'); a.href=reportRef.current.url; a.download='galaxy-collection-comparison.json'; a.click()
  }
  const oversized=files.findIndex(file=>file && file.size>MAX_SNAPSHOT_BYTES)
  const problem=oversized < 0 ? issue : {side:oversized as 0|1,code:'size' as const}
  const validPair=files.every(file => file !== null && file.size <= MAX_SNAPSHOT_BYTES)
  const counts = result ? Object.fromEntries(kinds.map(kind => [kind,result.filter(row => row.kind===kind).length])) : null
  const label=(side:0|1)=>side===0?copy.before:copy.after
  const status=(value:string|null)=>value==='ok'?copy.ok:value==='failed'?copy.failed:'—'
  const displaySource=(url:string)=>url.length<=120?url:url.slice(0,80)+'…'+url.slice(-28)
  return <details className="min-w-0 rounded-lg border bg-card" data-snapshot-compare>
    <summary className="cursor-pointer px-3 py-3 text-sm font-medium">{copy.heading}</summary>
    <div className="min-w-0 space-y-3 border-t p-3 text-sm">
      <p className="text-muted-foreground">{copy.intro}</p>
      <div className="grid min-w-0 gap-3 sm:grid-cols-2">{([0,1] as const).map(side=><label className="min-w-0 font-medium" key={side} htmlFor={id+'-'+side}>{label(side)}
        <input ref={side===0?firstInput:undefined} id={id+'-'+side} key={reset} type="file" accept=".csv,text/csv" disabled={busy}
          onChange={event => select(side,event.target.files?.[0]??null)} className="mt-1 block min-h-11 w-full min-w-0 max-w-full truncate rounded-md border p-2 text-xs" />
      </label>)}</div>
      <div className="flex flex-wrap gap-2">
        <Button className="h-auto min-h-9 max-w-full whitespace-normal" type="button" disabled={!validPair||busy} onClick={()=>void compare()}>{copy.compare}</Button>
        <Button className="h-auto min-h-9 max-w-full whitespace-normal" type="button" variant="outline" disabled={!files.some(Boolean)||busy} onClick={clear}>{copy.clear}</Button>
        {result!==null&&<Button className="h-auto min-h-9 max-w-full whitespace-normal" type="button" variant="outline" onClick={exportReport}>{copy.report}</Button>}
      </div>
      <p className="text-xs text-muted-foreground">{copy.scope}</p>
      <p role="status" aria-live="polite" aria-atomic="true" className="break-words">{busy?copy.working:problem?label(problem.side)+': '+copy[problem.code]:counts?kinds.map(k=>copy[k]+': '+counts[k]).join(' · '):''}</p>
      {result!==null&&<div className="space-y-2"><p className="text-xs text-muted-foreground">{copy.preview}</p>
        {result.map((row,index)=><details key={row.source} className="min-w-0 rounded-md border p-2" data-snapshot-kind={row.kind}>
          <summary className="cursor-pointer break-all font-medium">{index+1}. {copy[row.kind]} · <bdi>{displaySource(row.source)}</bdi></summary>
          {row.source.length>120&&<label className="mt-2 block text-xs">{copy.labels[0]}<textarea rows={2} readOnly value={row.source} className="block w-full min-w-0 rounded border p-1" /></label>}
          <p className="my-2 text-xs">{copy.labels[8]}: {status(row.statusBefore)} → {status(row.statusAfter)}</p>
          {(row.statusBefore==='failed'||row.statusAfter==='failed')&&<p className="mb-2 text-xs text-muted-foreground">{copy.failureScope}</p>}
          {row.fields.map(f=><div key={f.field} className="mb-2 min-w-0"><strong>{copy.labels[COLLECTION_COLUMNS.indexOf(f.field)]}</strong>
            <dl className="grid min-w-0 gap-2 sm:grid-cols-2">{excerpts(f.before,f.after).map((value,side)=><div key={side} className="min-w-0 rounded border p-2">
              <dt className="text-xs font-semibold">{label(side as 0|1)}</dt><dd className="whitespace-pre-wrap break-all">{value===null?'—':value||copy.empty}</dd>
            </div>)}</dl></div>)}
        </details>)}</div>}
    </div>
  </details>
}
