import { IMAGE_LIMITS, checkBatch } from './local-image-converter'

export type QueueAdmission =
    | {state:'empty'|'overLimit'}
    | {state:'accepted'; added:File[]}

/** Never consume an unrelated huge FileList merely to decide it cannot fit.
 * This is only batch admission. The actual converter validates image bytes. */
export function admitImages(previous:readonly File[], incoming:ArrayLike<File>, append:boolean): QueueAdmission {
    if(!incoming.length)return {state:'empty'}
    if(incoming.length+(append?previous.length:0)>IMAGE_LIMITS.files)return {state:'overLimit'}
    const added=Array.from(incoming)
    try{checkBatch(append?[...previous,...added]:added)}catch{return {state:'overLimit'}}
    return {state:'accepted',added}
}
