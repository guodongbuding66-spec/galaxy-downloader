'use client'
import { useRef, useState } from 'react'
import { usePathname } from 'next/navigation'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import { requestUnifiedParse } from '@/lib/unified-parse'
import { collectionCsv, collectionText, imageSources, parseCollectionLinks, type CollectionRow } from '@/lib/content-collection'

function save(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url; anchor.download = name; anchor.click()
  setTimeout(() => URL.revokeObjectURL(url), 30000)
}

export function ContentCollectionWorkbench() {
  const zh = (usePathname() || '').startsWith('/zh')
  const tx = (cn: string, en: string) => zh ? cn : en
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
    try { urls = parseCollectionLinks(input); if (!urls.length) throw new Error(tx('请输入有效链接','Enter valid links')) }
    catch(error) { setMessage(String(error)); return }
    const task = new AbortController(); controller.current = task; running.current = true; setBusy(true); setRows([])
    const output: CollectionRow[] = []
    try {
      for (const url of urls) {
        if (task.signal.aborted) break
        setMessage(tx('正在解析','Parsing') + ' ' + (output.length + 1) + '/' + urls.length)
        try { const result = await requestUnifiedParse(url); output.push({url,data:result.data}) }
        catch(error) { output.push({url,error:error instanceof Error ? error.message : String(error)}) }
        setRows([...output])
      }
      setMessage(tx('成功','Succeeded') + ' ' + output.filter(row => row.data).length + '/' + urls.length + (task.signal.aborted ? tx(' · 已停止',' · stopped') : ''))
    } finally { running.current = false; controller.current = null; setBusy(false) }
  }
  async function spreadsheet() {
    if (running.current || !rows.length) return
    running.current=true;setBusy(true)
    try{const {collectionXlsx}=await import('@/lib/collection-xlsx');save(await collectionXlsx(rows),'galaxy-collection.xlsx');setMessage(tx('Excel 已生成','Excel workbook generated'))}
    catch(error){setMessage(String(error))}
    finally{running.current=false;setBusy(false)}
  }
  async function archive() {
    if (running.current || !rows.length) return
    const task = new AbortController(); controller.current = task; running.current = true; setBusy(true)
    try {
      const {buildCollectionArchive} = await import('@/lib/collection-archive-builder')
      const {blob,saved,failed} = await buildCollectionArchive(rows,{task,tx,setMessage,media,subtitles})
      save(blob,'galaxy-collection.zip')
      setMessage(tx('已生成 ZIP，资源数','ZIP generated, assets')+' '+saved+' · '+tx('失败','Failed')+' '+failed)
    }catch(error){setMessage(String(error))}
    finally{running.current=false;controller.current=null;setBusy(false)}
  }
  return <details className="rounded-lg border bg-card">
    <summary className="cursor-pointer px-3 py-3 text-sm font-medium">{tx('批量文案与图文采集','Batch captions & media collection')}</summary>
    <div className="space-y-3 border-t p-3">
      <label className="block text-xs font-medium" htmlFor="collection-links">{tx('每批最多 20 条作品链接','Up to 20 post links per batch')}</label>
      <Textarea id="collection-links" rows={5} value={input} maxLength={100000} disabled={busy} onChange={e=>setInput(e.target.value)} placeholder={tx('粘贴小红书、抖音等分享链接，每行一条','Paste post links, one per line')} />
      <div className="flex flex-wrap gap-2">
        <Button type="button" disabled={busy||!input.trim()} onClick={()=>void run()}>{tx('开始采集','Collect')}</Button>
        <Button type="button" variant="outline" disabled={!busy} onClick={()=>controller.current?.abort()}>{tx('停止','Stop')}</Button>
        <Button type="button" variant="outline" disabled={busy||!rows.length} onClick={()=>save(new Blob([collectionCsv(rows)],{type:'text/csv;charset=utf-8'}),'galaxy-collection.csv')}>CSV</Button>
        <Button type="button" variant="outline" disabled={busy||!rows.length} onClick={()=>void spreadsheet()}>Excel (.xlsx)</Button>
        <Button type="button" variant="outline" disabled={busy||!rows.length} onClick={()=>void archive()}>{tx('整套 ZIP 归档','Export ZIP')}</Button>
      </div>
      <label className="flex items-center gap-2 text-xs"><input type="checkbox" checked={media} disabled={busy} onChange={e=>setMedia(e.target.checked)} />{tx('归档时包含可直接保存的 MP4/WebM（总上限 128 MiB）','Include directly accessible MP4/WebM (128 MiB total cap)')}</label>
      <label className="flex items-center gap-2 text-xs"><input type="checkbox" checked={subtitles} disabled={busy} onChange={e=>setSubtitles(e.target.checked)} />{tx('归档平台字幕（SRT / VTT / TXT，最多 10 轨）','Include platform subtitles (SRT / VTT / TXT, up to 10 tracks)')}</label>
      <p className="text-xs text-muted-foreground">{tx('原图水印状态未验证；失败资源写入归档报告。停止采集会在当前解析请求返回后生效。','Source watermark status is unverified. Failures are recorded in the archive report. Stop takes effect after the current parse request.')}</p>
      <p role="status" aria-live="polite" className="text-xs">{message}</p>
      <div className="max-h-80 overflow-auto divide-y">{rows.map(row=><div key={row.url} className="py-2 text-xs"><p className="font-medium break-all">{row.data?.title || row.url}</p><p className="break-words text-muted-foreground whitespace-pre-wrap line-clamp-3">{row.data ? collectionText(row.data) || tx('未提供正文','No caption provided') : row.error}</p>{row.data && <p>{imageSources(row.data).length} {tx('张源图片','source images')}</p>}</div>)}</div>
    </div>
  </details>
}
