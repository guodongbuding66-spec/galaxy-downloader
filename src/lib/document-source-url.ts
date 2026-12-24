import { isSafePublicHttpUrl } from './public-url'

/** HTML attributes and text are decoded once, never recursively. */
export function decodeDocumentEntities(value:string):string {
    const named:Record<string,string>={amp:'&',quot:'"',apos:"'",lt:'<',gt:'>',nbsp:' ',copy:'©',reg:'®',trade:'™',ndash:'–',mdash:'—',hellip:'…',euro:'€',pound:'£',yen:'¥'}
    return value.replace(/&(#(?:x[0-9a-f]+|\d+)|[a-z][a-z0-9]+);/gi,(whole,entity:string)=>{
        if(entity[0]!=='#')return Object.hasOwn(named,entity.toLowerCase())?named[entity.toLowerCase()]!:whole
        const number=entity[1]?.toLowerCase()==='x'?Number.parseInt(entity.slice(2),16):Number(entity.slice(1))
        return Number.isInteger(number)&&number>0&&number<=0x10ffff&&!(number>=0xd800&&number<=0xdfff)?String.fromCodePoint(number):'\ufffd'
    })
}

/** A single URL token is opaque: comma, signed query and escaped bytes are
 * never separated or decoded as srcset descriptors. Attributes have already
 * undergone their one HTML entity decoding; JSON strings are already parsed. */
export function documentHttpUrl(raw:string|undefined,base:URL):string|null {
    const value=raw?.trim()
    if(!value || /[\x00-\x1f\x7f]/.test(value))return null
    try{
        const url=new URL(value,base)
        if(!isSafePublicHttpUrl(url))return null
        url.hash=''
        return url.href
    }catch{return null}
}

export type DocumentSrcsetCandidate={url:string; descriptor?:'w'|'x'; value:number}

/** Bounded srcset tokenizer: URLs can contain commas within the URL token.
 * Only trailing token separators and descriptor commas split candidates. */
export function documentSrcset(raw:string|undefined,base:URL):DocumentSrcsetCandidate[]{
    if(!raw||raw.length>32768)return []
    const out:DocumentSrcsetCandidate[]=[]
    const space=(c:string|undefined)=>Boolean(c&&/[\t\n\f\r ]/.test(c))
    let p=0, count=0
    while(p<raw.length&&++count<=64){
        while(p<raw.length&&(space(raw[p])||raw[p]===','))p++
        if(p>=raw.length)break
        const start=p
        while(p<raw.length&&!space(raw[p]))p++
        let token=raw.slice(start,p)
        let descriptors=''
        if(/,+$/.test(token))token=token.replace(/,+$/,'')
        else {
            const from=p
            let depth=0
            while(p<raw.length){
                const c=raw[p]!
                if(c===','&&depth===0)break
                if(c==='(')depth++
                else if(c===')'&&depth>0)depth--
                p++
            }
            descriptors=raw.slice(from,p).trim()
            if(raw[p]===',')p++
        }
        const url=documentHttpUrl(token,base)
        if(!url)continue
        if(!descriptors){out.push({url,value:1});continue}
        const match=/^([0-9]+)w$|^(\d+(?:\.\d+)?|\.\d+)x$/.exec(descriptors)
        if(!match)continue
        const value=Number(match[1]??match[2])
        if(!Number.isFinite(value)||value<=0)continue
        out.push({url,descriptor:match[1]?'w':'x',value})
    }
    return out
}

/** Escape untrusted visible text, not generated Markdown structure. */
export function escapeDocumentMarkdownLiteral(text:string):string{
    return text.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/[\\`*_{}\[\]()#+.!|~\-]/g,'\\$&')
}
