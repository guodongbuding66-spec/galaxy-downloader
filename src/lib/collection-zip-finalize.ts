import type JSZip from 'jszip'

/** Pack with the public JSZip stream interface, so Stop also stops the final
 * packaging phase (not only asset fetches). Keep chunks directly as Blob
 * parts instead of concatenating an additional full archive-sized Uint8Array.
 * JSZip schedules resume; a late first chunk after abort is paused/discarded. */
export async function packCollectionZip(zip: JSZip, signal: AbortSignal, progress: (percent: number) => void): Promise<Blob> {
  const abortError=()=>new DOMException('Cancelled','AbortError')
  if(signal.aborted)throw abortError()
  const stream=zip.generateInternalStream({type:'uint8array',compression:'STORE',streamFiles:true})
  return new Promise<Blob>((resolve,reject)=>{
    let parts: BlobPart[]=[]
    let finished=false, lastPercent=-1
    function cleanup(){signal.removeEventListener('abort',stop)}
    function fail(error:unknown){
      if(finished)return
      finished=true;stream.pause();parts=[];cleanup();reject(error)
    }
    function stop(){fail(abortError())}
    stream.on('data',(chunk,meta)=>{
      if(finished){stream.pause();return}
      if(signal.aborted){stop();return}
      try{
        // A normal Uint8Array is already a valid BlobPart. A shared backing
        // buffer cannot be used by Blob; copy only that uncommon case.
        parts.push(chunk.buffer instanceof ArrayBuffer ? chunk as Uint8Array<ArrayBuffer> : new Uint8Array(chunk))
        const percent=Math.max(lastPercent,Math.min(99,Math.floor(meta.percent||0)))
        if(percent!==lastPercent){lastPercent=percent;progress(percent)}
      }catch(error){fail(error)}
    }).on('error',fail).on('end',()=>{
      if(finished)return
      if(signal.aborted){stop();return}
      try{
        const blob=new Blob(parts,{type:'application/zip'})
        progress(100)
        if(finished || signal.aborted){stop();return}
        finished=true;parts=[];cleanup();resolve(blob)
      }catch(error){fail(error)}
    })
    signal.addEventListener('abort',stop,{once:true})
    if(signal.aborted){stop();return}
    stream.resume()
  })
}
