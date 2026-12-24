import type JSZip from 'jszip'
import { collectionAssetUrl, collectionCsv, collectionImages, collectionText, imageSources, MAX_ARCHIVE_BYTES, readArchiveAsset, type CollectionRow, type ContentData } from '@/lib/content-collection'
import { resolveImageDownloadSrc, resolveImageDownloadExtension } from '@/components/downloader/result-card-utils'
import { parseCues, serializeCues } from './subtitle-export'

import type { CollectionLabels } from './collection-labels'
import type { Locale } from './i18n/config'
import { buildOfflineReader, offlineCollectionMarkdown, type ReaderEntry } from './collection-offline-reader'
import { matchesArchiveRasterEnvelope } from './archive-raster-envelope'
type Status = (value: string) => void
type ArchiveOptions = {
  task: AbortController
  copy: CollectionLabels
  locale?: Locale
  setMessage: Status
  media: boolean
  subtitles: boolean
}
type ArchiveStats = { used: number; saved: number; savedSubtitles: number; failures: string[] }
type ArchiveItem = Pick<ArchiveOptions, 'task' | 'copy' | 'setMessage'> & {
  data: ContentData
  row: CollectionRow
  n: number
  total: number
  folder: JSZip
  entry: ReaderEntry
  stats: ArchiveStats
}

async function archiveImages({ data, row, n, total, folder, task, entry, stats, copy, setMessage }: ArchiveItem) {
  for (const [index, {url, aliases}] of collectionImages(data).entries()) {
    if (task.signal.aborted) throw new DOMException('Cancelled','AbortError')
    if(index>=50){stats.failures.push(row.url+': image count exceeds 50');break}
    setMessage(copy.archivingImages + ' ' + (n+1) + '/' + total)
    try {
      const signal=AbortSignal.any([task.signal,AbortSignal.timeout(45000)])
      const response=await fetch(resolveImageDownloadSrc(url,row.url),{credentials:'omit',signal})
      const type=response.headers.get('content-type') || ''
      if (response.status !== 200 || response.headers.has('content-range')) {
        void response.body?.cancel().catch(() => undefined)
        throw new Error('Image unavailable or incomplete: HTTP '+response.status)
      }
      if(!/^image\/(?:jpeg|jpg|png|webp|gif|avif|bmp|tiff)(?:;|$)/i.test(type)) throw new Error('Not a supported image')
      const bytes=await readArchiveAsset(response,Math.min(32*1024*1024,MAX_ARCHIVE_BYTES-stats.used),signal)
      const mime = type.split(';')[0]!.trim().toLowerCase()
      // Do not add a 206 preview, HTML error or different file to the offline
      // reader as a saved photograph merely because it carries image/*.
      const declaredLength = response.headers.get('content-length')
      const encoding = response.headers.get('content-encoding')
      const identityLength = (!encoding || encoding.toLowerCase() === 'identity') && declaredLength !== null
      if ((identityLength && Number(declaredLength) !== bytes.byteLength) || !matchesArchiveRasterEnvelope(bytes, mime, identityLength)) {
        throw new Error('Not a complete matching raster response')
      }
      const filename = 'image-'+String(index+1).padStart(3,'0')+'.'+resolveImageDownloadExtension(url,type)
      folder.file(filename,bytes)
      entry.images.push({filename, aliases})
      entry.files.push(filename)
      stats.used+=bytes.byteLength; stats.saved++
    } catch(error) { stats.failures.push('Item '+(n+1)+' image '+(index+1)+': '+String(error)) }
  }
}

async function archiveSubtitles({ data, n, total, folder, task, entry, stats, copy, setMessage }: ArchiveItem) {
  const tracks=(data.subtitles||[]).slice(0,10)
  if((data.subtitles||[]).length>10)stats.failures.push('Item '+(n+1)+': subtitle track count exceeds 10')
  for(const [index,track] of tracks.entries()) {
    if(task.signal.aborted)throw new DOMException('Cancelled','AbortError')
    const source=collectionAssetUrl(track.downloadUrl)||collectionAssetUrl(track.url)
    if(!source){stats.failures.push('Item '+(n+1)+' subtitle '+(index+1)+': source unavailable');continue}
    try {
      setMessage(copy.archivingSubtitles+' '+(n+1)+'/'+total)
      const signal=AbortSignal.any([task.signal,AbortSignal.timeout(30000)])
      const response=await fetch(source,{credentials:'omit',signal})
      const bytes=await readArchiveAsset(response,Math.min(5*1024*1024,MAX_ARCHIVE_BYTES-stats.used),signal)
      const cues=parseCues(new TextDecoder().decode(bytes))
      const name='subtitle-'+String(index+1).padStart(2,'0')+'-'+String(track.language||'und').replace(/[^a-z0-9_-]/gi,'_').slice(0,30)
      const files=(['srt','vtt','txt'] as const).map(format=>({format,text:serializeCues(cues,format)}))
      const size=files.reduce((total,file)=>total+new TextEncoder().encode(file.text).byteLength,0)
      if(stats.used+size>MAX_ARCHIVE_BYTES)throw new Error('Archive byte limit reached')
      for(const file of files){folder.file(name+'.'+file.format,file.text);entry.files.push(name+'.'+file.format)}
      stats.used+=size;stats.savedSubtitles++;stats.saved+=files.length
    }catch(error){stats.failures.push('Item '+(n+1)+' subtitle '+(index+1)+': '+String(error))}
  }
}

async function archiveVideo({ data, n, folder, task, entry, stats }: ArchiveItem, media: boolean) {
  if(media && data.videoAudioMode==='muxed' && (data.originDownloadVideoUrl || data.downloadVideoUrl)) {
    try {
      const url=new URL((data.originDownloadVideoUrl || data.downloadVideoUrl)!,location.origin)
      if(!/^https?:$/.test(url.protocol)||url.username||url.password)throw new Error('Invalid video URL')
      const signal=AbortSignal.any([task.signal,AbortSignal.timeout(120000)])
      const response=await fetch(url.href,{credentials:'omit',signal})
      const type=response.headers.get('content-type') || ''
      if(!/^video\/(?:mp4|webm)(?:;|$)/i.test(type))throw new Error('Not a direct MP4/WebM file')
      const bytes=await readArchiveAsset(response,MAX_ARCHIVE_BYTES-stats.used,signal)
      const filename=type.includes('webm')?'video.webm':'video.mp4'
      folder.file(filename,bytes);entry.files.push(filename);stats.used+=bytes.byteLength;stats.saved++
    }catch(error){stats.failures.push('Item '+(n+1)+' video: '+String(error))}
  }else if(media){stats.failures.push('Item '+(n+1)+': no direct muxed video; use Local Engine for separate streams or HLS')}
}

export async function buildCollectionArchive(rows: CollectionRow[], options: ArchiveOptions) {
  const {task,copy,setMessage,media,subtitles}=options
  const {default:JSZip} = await import('jszip')
  const zip = new JSZip()
  const stats: ArchiveStats = {used:0, saved:0, savedSubtitles:0, failures:[]}
  const entries: ReaderEntry[] = []
  zip.file('collection.csv',collectionCsv(rows))
  const {collectionXlsx}=await import('@/lib/collection-xlsx')
  zip.file('collection.xlsx',await (await collectionXlsx(rows)).arrayBuffer())
  for (let n=0;n<rows.length;n++) {
    if (task.signal.aborted) throw new DOMException('Cancelled','AbortError')
    const row=rows[n]!, data=row.data
    const entry: ReaderEntry = {row, images: [], files: [], failures: 0, failureDetails: []}
    entries.push(entry)
    const priorFailures = stats.failures.length
    if (!data) { const detail=row.url + ': ' + (row.error || copy.failed); stats.failures.push(detail); entry.failures=1; entry.failureDetails=[detail]; continue }
    const folder=zip.folder(String(n+1).padStart(3,'0'))!
    folder.file('caption.txt',collectionText(data))
    folder.file('metadata.json',JSON.stringify({title:data.title,author:data.author,publishedAt:data.publishedAt,source:row.url,platform:data.platform,images:imageSources(data),video:data.downloadVideoUrl || data.originDownloadVideoUrl,watermarkStatus:'unverified'},null,2))
    entry.files.push('caption.txt','caption.md','metadata.json')
    const item = {entry, row, n, total: rows.length, data, folder, task, stats, copy, setMessage}
    await archiveImages(item)
    if (subtitles) await archiveSubtitles(item)
    await archiveVideo(item, media)
    folder.file('caption.md',data.markdownContent ? offlineCollectionMarkdown(data.markdownContent,entry.images) : ('# '+data.title+'\n\n'+collectionText(data)))
    entry.failureDetails=stats.failures.slice(priorFailures)
    entry.failures=entry.failureDetails.length
  }
  if(task.signal.aborted)throw new DOMException('Cancelled','AbortError')
  zip.file('index.html',buildOfflineReader(entries,options.locale || 'en',copy))
  zip.file('archive-report.json',JSON.stringify({savedAssets:stats.saved,savedSubtitleTracks:stats.savedSubtitles,bytes:stats.used,failures:stats.failures},null,2))
  const blob=await zip.generateAsync({type:'blob',compression:'STORE'})
  if(task.signal.aborted)throw new DOMException('Cancelled','AbortError')
  return {blob, saved:stats.saved, failed:stats.failures.length}
}
