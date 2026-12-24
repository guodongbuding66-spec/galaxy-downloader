import { packCollectionZip } from './collection-zip-finalize'

export type ImageOutput = {name: string; blob: Blob}

// A Blob.arrayBuffer() read cannot be interrupted. FileReader releases its
// current read on Stop; at most one source blob is being read at a time.
function readPart(blob: Blob, signal: AbortSignal): Promise<ArrayBuffer> {
    signal.throwIfAborted()
    return new Promise((resolve,reject)=>{
        const reader=new FileReader()
        const cleanup=()=>signal.removeEventListener('abort',stop)
        const stop=()=>{reader.abort();cleanup();reject(new DOMException('Cancelled','AbortError'))}
        reader.onload=()=>{cleanup();if(signal.aborted)reject(signal.reason);else resolve(reader.result as ArrayBuffer)}
        reader.onerror=()=>{cleanup();reject(reader.error??new Error('Image read failed'))}
        signal.addEventListener('abort',stop,{once:true})
        try{reader.readAsArrayBuffer(blob)}catch(error){cleanup();reject(error)}
    })
}

export async function packImageOutputs(entries: readonly ImageOutput[],signal: AbortSignal,onPercent:(n:number)=>void) {
    signal.throwIfAborted()
    const {default:JSZip}=await import('jszip')
    signal.throwIfAborted()
    const zip=new JSZip()
    for(const {name,blob} of entries){
        const bytes=await readPart(blob,signal)
        signal.throwIfAborted()
        zip.file(name,bytes)
    }
    return packCollectionZip(zip,signal,onPercent)
}
