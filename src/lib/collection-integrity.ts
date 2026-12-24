import type JSZip from 'jszip'
import {createArchiveSha256} from './collection-sha256'

export const INTEGRITY_FILE = 'integrity.json'
export const SHA256_SUMS_FILE = 'SHA256SUMS'
export const INTEGRITY_SCHEMA = 'galaxy-archive-integrity-v1'
export const INTEGRITY_EXCLUDED = [INTEGRITY_FILE, SHA256_SUMS_FILE] as const
export type IntegrityEntry = {path: string; bytes: number; sha256: string}

export function hexDigest(bytes: Uint8Array): string {
  return Array.from(bytes, value => value.toString(16).padStart(2,'0')).join('')
}

export async function hashArchiveBytes(bytes: Uint8Array, signal: AbortSignal): Promise<string> {
  const hash=createArchiveSha256()
  // Views of existing bytes, no whole-file copy. Yield for cancellation
  // during large inputs; each update reuses its 64-byte block/schedule.
  const step=4*1024*1024
  signal.throwIfAborted()
  for(let p=0;p<bytes.length;p+=step){
    hash.update(bytes.subarray(p,p+step))
    if(p+step<bytes.length) await new Promise(resolve=>setTimeout(resolve,0))
    signal.throwIfAborted()
  }
  return hexDigest(hash.digest())
}

export function createIntegrityWriter(zip: JSZip, signal: AbortSignal) {
  const files: IntegrityEntry[]=[]
  const paths=new Set<string>()
  let pending=0, finished=false
  const add=async(path:string,data:string|Uint8Array|ArrayBuffer)=>{
    signal.throwIfAborted()
    if(finished)throw new Error('Archive integrity already finalized')
    if(!/^[A-Za-z0-9._/-]+$/.test(path)||path.split('/').some(part=>!part||part==='.'||part==='..')||
      (INTEGRITY_EXCLUDED as readonly string[]).includes(path)||paths.has(path)) throw new Error('Invalid archive integrity path')
    paths.add(path);pending++
    try {
      const bytes=typeof data==='string'?new TextEncoder().encode(data):data instanceof ArrayBuffer?new Uint8Array(data):data
      const sha256=await hashArchiveBytes(bytes,signal)
      // ZIP receives precisely the byte view that was hashed, including UTF-8.
      zip.file(path,bytes)
      files.push({path,bytes:bytes.byteLength,sha256})
    } catch(error) {
      paths.delete(path)
      throw error
    } finally { pending-- }
  }
  const finish=()=>{
    signal.throwIfAborted()
    if(finished||pending)throw new Error('Archive integrity cannot be finalized')
    finished=true
    const sorted=[...files].sort((a,b)=>a.path<b.path?-1:a.path>b.path?1:0)
    zip.file(INTEGRITY_FILE,JSON.stringify({schema:INTEGRITY_SCHEMA,algorithm:'SHA-256',scope:'listed-files-only',zipContainerExcluded:true,excluded:INTEGRITY_EXCLUDED,files:sorted},null,2)+'\n')
    zip.file(SHA256_SUMS_FILE,sorted.map(({sha256,path})=>sha256+' *'+path).join('\n')+'\n')
  }
  return {add,finish}
}
export type IntegrityWriter=ReturnType<typeof createIntegrityWriter>
