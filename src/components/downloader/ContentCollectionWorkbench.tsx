'use client'
import { useRef, useState } from 'react'
import { usePathname } from 'next/navigation'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import { requestUnifiedParse } from '@/lib/unified-parse'
import { collectionAssetUrl, collectionCsv, collectionText, imageSources, MAX_ARCHIVE_BYTES, parseCollectionLinks, readArchiveAsset, type CollectionRow } from '@/lib/content-collection'
import { resolveImageDownloadSrc, resolveImageDownloadExtension } from './result-card-utils'
import { parseCues, serializeCues } from '@/lib/subtitle-export'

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
      const {default:JSZip} = await import('jszip')
      const zip = new JSZip()
      let used = 0, saved = 0
      const failures: string[] = []
      let savedSubtitles = 0
      zip.file('collection.csv',collectionCsv(rows))
      const {collectionXlsx}=await import('@/lib/collection-xlsx')
      zip.file('collection.xlsx',await (await collectionXlsx(rows)).arrayBuffer())
      for (let n=0;n<rows.length;n++) {
        if (task.signal.aborted) throw new DOMException('Cancelled','AbortError')
        const row=rows[n]!, data=row.data
        if (!data) { failures.push(row.url + ': ' + row.error); continue }
        const folder=zip.folder(String(n+1).padStart(3,'0'))!
        folder.file('caption.txt',collectionText(data))
        folder.file('caption.md',data.markdownContent || ('# '+data.title+'\n\n'+collectionText(data)))
        folder.file('metadata.json',JSON.stringify({title:data.title,author:data.author,publishedAt:data.publishedAt,source:row.url,platform:data.platform,images:imageSources(data),video:data.downloadVideoUrl || data.originDownloadVideoUrl,watermarkStatus:'unverified'},null,2))
        for (const [index,url] of imageSources(data).entries()) {
          if (task.signal.aborted) throw new DOMException('Cancelled','AbortError')
          if(index>=50){failures.push(row.url+': image count exceeds 50');break}
          setMessage(tx('正在归档图片','Archiving images') + ' ' + (n+1) + '/' + rows.length)
          try {
            const signal=AbortSignal.any([task.signal,AbortSignal.timeout(45000)])
            const response=await fetch(resolveImageDownloadSrc(url,row.url),{credentials:'omit',signal})
            const type=response.headers.get('content-type') || ''
            if(!/^image\/(?:jpeg|jpg|png|webp|gif|avif|bmp|tiff)(?:;|$)/i.test(type)) throw new Error('Not a supported image')
            const bytes=await readArchiveAsset(response,Math.min(32*1024*1024,MAX_ARCHIVE_BYTES-used),signal)
            folder.file('image-'+String(index+1).padStart(3,'0')+'.'+resolveImageDownloadExtension(url,type),bytes)
            used+=bytes.byteLength; saved++
          } catch(error) { failures.push('Item '+(n+1)+' image '+(index+1)+': '+String(error)) }
        }
        if(subtitles) {
          const tracks=(data.subtitles||[]).slice(0,10)
          if((data.subtitles||[]).length>10)failures.push('Item '+(n+1)+': subtitle track count exceeds 10')
          for(const [index,track] of tracks.entries()) {
            if(task.signal.aborted)throw new DOMException('Cancelled','AbortError')
            const source=collectionAssetUrl(track.downloadUrl)||collectionAssetUrl(track.url)
            if(!source){failures.push('Item '+(n+1)+' subtitle '+(index+1)+': source unavailable');continue}
            try {
              setMessage(tx('正在归档字幕','Archiving subtitles')+' '+(n+1)+'/'+rows.length)
              const signal=AbortSignal.any([task.signal,AbortSignal.timeout(30000)])
              const response=await fetch(source,{credentials:'omit',signal})
              const bytes=await readArchiveAsset(response,Math.min(5*1024*1024,MAX_ARCHIVE_BYTES-used),signal)
              const cues=parseCues(new TextDecoder().decode(bytes))
              const name='subtitle-'+String(index+1).padStart(2,'0')+'-'+String(track.language||'und').replace(/[^a-z0-9_-]/gi,'_').slice(0,30)
              const files=(['srt','vtt','txt'] as const).map(format=>({format,text:serializeCues(cues,format)}))
              const size=files.reduce((total,file)=>total+new TextEncoder().encode(file.text).byteLength,0)
              if(used+size>MAX_ARCHIVE_BYTES)throw new Error('Archive byte limit reached')
              for(const file of files)folder.file(name+'.'+file.format,file.text)
              used+=size;savedSubtitles++;saved+=files.length
            }catch(error){failures.push('Item '+(n+1)+' subtitle '+(index+1)+': '+String(error))}
          }
        }
        if(media && data.videoAudioMode==='muxed' && (data.originDownloadVideoUrl || data.downloadVideoUrl)) {
          try {
            const url=new URL((data.originDownloadVideoUrl || data.downloadVideoUrl)!,location.origin)
            if(!/^https?:$/.test(url.protocol)||url.username||url.password)throw new Error('Invalid video URL')
            const signal=AbortSignal.any([task.signal,AbortSignal.timeout(120000)])
            const response=await fetch(url.href,{credentials:'omit',signal})
            const type=response.headers.get('content-type') || ''
            if(!/^video\/(?:mp4|webm)(?:;|$)/i.test(type))throw new Error('Not a direct MP4/WebM file')
            const bytes=await readArchiveAsset(response,MAX_ARCHIVE_BYTES-used,signal)
            folder.file(type.includes('webm')?'video.webm':'video.mp4',bytes);used+=bytes.byteLength;saved++
          }catch(error){failures.push('Item '+(n+1)+' video: '+String(error))}
        }else if(media){failures.push('Item '+(n+1)+': no direct muxed video; use Local Engine for separate streams or HLS')}
      }
      if(task.signal.aborted)throw new DOMException('Cancelled','AbortError')
      zip.file('archive-report.json',JSON.stringify({savedAssets:saved,savedSubtitleTracks:savedSubtitles,bytes:used,failures},null,2))
      const blob=await zip.generateAsync({type:'blob',compression:'STORE'})
      if(task.signal.aborted)throw new DOMException('Cancelled','AbortError')
      save(blob,'galaxy-collection.zip')
      setMessage(tx('已生成 ZIP，资源数','ZIP generated, assets')+' '+saved+' · '+tx('失败','Failed')+' '+failures.length)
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
