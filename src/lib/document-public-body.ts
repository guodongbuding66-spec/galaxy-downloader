import { decodeDocumentEntities, documentHttpUrl, documentSrcset, escapeDocumentMarkdownLiteral } from './document-source-url'
import { layoutDocumentTable, type TableCellInput, type TableRowGroup } from './document-table-layout'

export type PublicDocumentBody={text:string;markdown:string;images:string[]}
type BodyNode={tag:string;attributes:Record<string,string>;children:(BodyNode|string)[];start:number;end?:number;tableUncertain?:boolean}
type Frame={tag:string;hidden:boolean;gateHidden:boolean;node?:BodyNode;closedDetails?:boolean;summarySeen?:boolean}
type StaticMetadata={summary:string;title:string;author?:string;publishedAt?:string;siteName?:string;images:string[];mediaDeclared:boolean;videoUrls:string[];typedVideoUrls:string[];productVideoUrls:string[]}
type StaticScan=StaticMetadata&{root:BodyNode|null}
export type PublicStaticDocument=StaticMetadata&{body:PublicDocumentBody|null}
const VOID=new Set(['area','base','br','col','embed','hr','img','input','link','meta','param','source','track','wbr'])
const RAW=new Set(['script','style','textarea','title','iframe','xmp','noembed','noframes','noscript'])
const EXCLUDED=new Set(['head','script','style','noscript','template','nav','aside','footer','form','dialog','iframe','object','embed','audio','video','svg','canvas','button','input','select','textarea','option','map'])
const HIDDEN_CLASS=new Set(['hidden','d-none','sr-only','visually-hidden','screen-reader-only','screen-reader-text','is-hidden','u-hidden','invisible'])
const BLOCK=new Set(['main','article','section','div','p','header','figure','figcaption','address','details','summary','dl','dt','dd','caption','tr','td','th','thead','tbody','tfoot'])
const MAX_NODES=24000
const MAX_TEXT=250000
const MAX_TOKEN_COUNT=250000
const GATE_ATTR=/(?:^|[\s_-])(?:pay[-_]?wall(?:ed)?|subscription[-_]?wall|subscribe[-_]?wall|login[-_]?required|login[-_]?overlay|login[-_]?wall|auth[-_]?wall|subscription[-_]?modal|subscriber[-_]?only|premium[-_]?only|metered[-_]?content)(?:$|[\s_-])/i
const GATE_TEXT=/(?:\b(?:sign|log) in to (?:continue reading|read the full)|\bsubscribe to (?:continue reading|read the full|unlock this article)|\bunlock the full article|(?:登[录錄]|登入|[订訂][阅閱])後?(?:后)?(?:查看|[阅閱][读讀])全文|ログインして続きを読む|購読して全文を読む|inicia sesión para continuar leyendo|suscríbete para continuar leyendo|(?:войдите|подпишитесь),? чтобы продолжить чтение)/i

function attributeMap(raw:string):Record<string,string>{
    const out:Record<string,string>=Object.create(null)
    const re=/([^\s=/>]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+)))?/g
    for(const m of raw.matchAll(re)){
        const key=m[1]!.toLowerCase()
        if(!(key in out))out[key]=decodeDocumentEntities(m[2]??m[3]??m[4]??'')
    }
    return out
}
function explicitlyHidden(a:Record<string,string>):boolean{
    // Recognize unequivocal inline hiding after removing CSS comments. This
    // is not a CSS cascade: unknown style sheets/JS are never executed.
    const style=(a.style||'').replace(/\/\*[\s\S]*?\*\//g,'')
    return 'hidden' in a||'inert' in a||a['aria-hidden']?.trim().toLowerCase()==='true'||
        (a.class||'').split(/\s+/).some(name=>HIDDEN_CLASS.has(name.toLowerCase()))||
        /(?:^|;)\s*(?:display\s*:\s*none|visibility\s*:\s*(?:hidden|collapse)|opacity\s*:\s*0(?:\.0+)?)(?:\s*!important)?\s*(?:;|$)/i.test(style)
}
function hidden(tag:string,a:Record<string,string>):boolean{
    const role=a.role?.trim().toLowerCase()
    return EXCLUDED.has(tag)||explicitlyHidden(a)||['navigation','complementary','contentinfo','dialog','search'].includes(role||'')
}
function restriction(a:Record<string,string>,invisible:boolean):boolean{
    return (!invisible&&GATE_ATTR.test([a.id,a.class,a['data-testid']].filter(Boolean).join(' ')))||
        Object.keys(a).some(key=>/^data-(?:paywall|locked-content|login-required|subscription-required)$/.test(key)&&!/^false$/i.test(a[key]!))||
        (a.itemprop?.toLowerCase()==='isaccessibleforfree'&&/^(?:false|0)$/i.test(a.content||a.value||''))
}

/** Read one quoted HTML tag without treating a > inside attributes as the
 * end. This is a conservative semantic subset, not a browser/JS renderer. */
function readTag(html:string,start:number):{name:string;closing:boolean;attributes:Record<string,string>;end:number}|null{
    const found=/^<(\/?)([A-Za-z][A-Za-z0-9:-]*)/.exec(html.slice(start,start+128))
    if(!found)return null
    const prefix=found[0].length
    if(!/[\s/>]/.test(html[start+prefix]||''))throw new Error('Malformed tag')
    let p=start+prefix,quote=''
    for(;p<html.length&&p-start<=32768;p++){
        const c=html[p]!
        if(quote){if(c===quote)quote='';continue}
        if(c==='"'||c==="'"){quote=c;continue}
        if(c==='<')throw new Error('Malformed tag')
        if(c==='>'){
            const attr=html.slice(start+prefix,p)
            return {name:found[2]!.toLowerCase(),closing:found[1]==='/',attributes:attributeMap(attr),end:p+1}
        }
    }
    throw new Error('Unclosed or oversized tag')
}

/** Product pages can carry stale structured records even when their actual
 * response is an access-denial overlay. Scan the complete bounded response,
 * not script configuration or only the first part of the body. A malformed
 * response is different from a proven gate, but neither authorizes capture. */
export type ProductAccessState='clear'|'challenge'|'unverified'
type ProductDocumentVisitor={
    script?:(attributes:Readonly<Record<string,string>>,body:string)=>void;
    tag?:(name:string,attributes:Readonly<Record<string,string>>)=>void;
}
export function productAccessState(html:string,visitor?:ProductDocumentVisitor):ProductAccessState{
    if(html.length>8*1024*1024)return 'unverified'
    const phrase=/\b(?:access (?:is |has been )?denied|request (?:was |is |has been )?blocked|verify (?:that )?you(?:['’]re| are) (?:a )?human|are you (?:a )?human|robot check|captcha challenge|human verification (?:required|challenge)|(?:complete|pass|verify) (?:the |a |this )?security check|security check (?:is )?required|unusual traffic|automated access (?:is |has been )?(?:denied|blocked|detected)|(?:detected|blocked|denied) (?:possible |suspected )?automated access|enter the characters you see below|press and hold to verify|(?:sign|log) in to (?:continue|proceed|view this (?:page|product)))\b/i
    const heading=/^\s*(?:(?:security|browser) check|human verification|captcha)\s*[.!:]?\s*$/i
    const blocks=new Set([...BLOCK,'html','head','body','h1','h2','h3','h4','h5','h6','li','ul','ol','dialog','form','br','hr','table','footer','nav','aside'])
    const promptTags=new Set(['h1','h2','h3','legend','dialog','form'])
    const implicitRules:[string[],string[],string[]][]=[
        [['p'],[...blocks],['template','table','svg','math']],
        [['li'],['li'],['ul','ol','template']],
        [['td','th'],['td','th','tr'],['table','tr','template']],
        [['tr'],['tr'],['table','tbody','thead','tfoot','template']],
        [['dt','dd'],['dt','dd'],['dl','template']],
        [['option'],['option'],['select','template']],
    ]
    // CSS visibility can be overridden on descendants and aria-hidden does
    // not imply visual hiding. Only the unambiguous static non-display
    // mechanisms and inert HTML templates suppress textual evidence.
    function nonDisplay(tag:string,a:Record<string,string>):boolean{
        const style=(a.style||'').replace(/\/\*[\s\S]*?\*\//g,'')
        // Conflicting/unknown declarations are not proof of non-display.
        // In particular display:none;display:block visibly overrides the
        // first declaration, and aria-hidden alone is not visual hiding.
        const declarations=style.split(';').map(value=>/^\s*(display|opacity)\s*:\s*(.*?)\s*$/i.exec(value)).filter((value):value is RegExpExecArray=>Boolean(value))
        const displays=declarations.filter(value=>value[1]?.toLowerCase()==='display').map(value=>value[2]||'')
        const opacities=declarations.filter(value=>value[1]?.toLowerCase()==='opacity').map(value=>value[2]||'')
        const hiddenDisplay=displays.length>0&&displays.every(value=>/^none(?:\s*!important)?$/i.test(value))
        const hiddenOpacity=opacities.length>0&&opacities.every(value=>/^0(?:\.0+)?(?:\s*!important)?$/i.test(value))
        return tag==='template'||hiddenDisplay||hiddenOpacity||('hidden' in a&&displays.length===0)
    }
    type ProductFrame={tag:string;suppressed:boolean;suppressRoot:boolean;prompt?:string}
    const stack:ProductFrame[]=[]
    let p=0,tail='',tokens=0
    function append(value:string){
        if(!value||stack.at(-1)?.suppressed)return false
        // Keep adjacent inline text fragments adjacent; add spaces only
        // for actual whitespace or block boundaries. A denial word can
        // itself be split across span/b elements.
        const decoded=decodeDocumentEntities(value)
        const text=(tail+decoded).replace(/\s+/gu,' ')
        tail=text.slice(-256)
        const active=stack.findLast(f=>f.prompt!==undefined)
        if(active&&active.prompt!.length<=300)active.prompt=(active.prompt!+decoded).slice(0,301)
        return phrase.test(text)
    }
    function close(name:string):ProductAccessState{
        const index=stack.findLastIndex(f=>f.tag===name)
        if(index<0)return 'clear'
        // Do not let a malformed/unclosed invisible container conceal later
        // text whose browser rendering cannot be inferred safely.
        if(stack.slice(index+1).some(f=>f.suppressRoot))return 'unverified'
        if(stack.slice(index).some(f=>!f.suppressed&&f.prompt!==undefined&&heading.test(f.prompt)))return 'challenge'
        stack.length=index
        return 'clear'
    }
    try{
        while(p<html.length){
            if(++tokens>MAX_TOKEN_COUNT||stack.length>2048)return 'unverified'
            const lt=html.indexOf('<',p)
            if(lt<0){if(append(html.slice(p)))return 'challenge';break}
            if(append(html.slice(p,lt)))return 'challenge'
            p=lt
            if(html.startsWith('<!--',p)){
                const end=html.indexOf('-->',p+4)
                if(end<0)return 'unverified'
                p=end+3;continue
            }
            if(html.startsWith('<!',p)||html.startsWith('<?',p)){
                const end=html.indexOf('>',p+2)
                if(end<0)return 'unverified'
                p=end+1;continue
            }
            const tag=readTag(html,p)
            if(!tag){if(append('<'))return 'challenge';p++;continue}
            const pos=p
            p=tag.end
            if(tag.closing){
                const closed=stack.findLast(f=>f.tag===tag.name)
                const state=close(tag.name)
                if(state!=='clear')return state
                if(!closed?.suppressed&&blocks.has(tag.name)&&append(' '))return 'challenge'
                continue
            }
            // Common implied end tags can make an allegedly hidden subtree
            // visually non-hidden, even through intervening inline elements.
            // Treat ambiguous hidden scope as unverified.
            for(const [oldTags,newTags,boundaries] of implicitRules){
                if(!newTags.includes(tag.name))continue
                for(let index=stack.length-1;index>=0;index--){
                    const frame=stack[index]!
                    if(boundaries.includes(frame.tag))break
                    if(!oldTags.includes(frame.tag))continue
                    if(stack.slice(index).some(f=>f.suppressRoot))return 'unverified'
                    stack.length=index;break
                }
            }
            const inherited=Boolean(stack.at(-1)?.suppressed)
            const ownHidden=nonDisplay(tag.name,tag.attributes)
            const suppressed=inherited||ownHidden
            if(!suppressed&&blocks.has(tag.name)&&append(' '))return 'challenge'
            if(!suppressed){
                if(tag.name==='iframe'&&/(?:captcha|challenge-platform|perimeterx|px-captcha)/i.test(tag.attributes.src||''))return 'challenge'
                if(/^(?:px-captcha|cf-challenge-running|challenge-form)$/i.test(tag.attributes.id||''))return 'challenge'
                const label=[tag.attributes['aria-label'],tag.attributes.title].filter(Boolean).join(' ')
                if(phrase.test(label)||((promptTags.has(tag.name)||tag.attributes.role==='dialog')&&heading.test(label)))return 'challenge'
                visitor?.tag?.(tag.name,tag.attributes)
            }
            if(RAW.has(tag.name)){
                const end=new RegExp('</'+tag.name+'\\s*>','ig')
                end.lastIndex=p
                const match=end.exec(html)
                if(!match)return 'unverified'
                if(tag.name==='title'&&!suppressed){
                    const title=decodeDocumentEntities(html.slice(p,match.index)).replace(/\s+/gu,' ')
                    if(phrase.test(title)||heading.test(title))return 'challenge'
                }
                // Inline content of a script with src is not executed. Raw
                // containers/comments/templates never yield child scripts.
                if(tag.name==='script'&&!suppressed&&!('src' in tag.attributes)&&!stack.some(f=>['svg','math','object'].includes(f.tag))&&visitor?.script)visitor.script(tag.attributes,html.slice(p,match.index))
                p=end.lastIndex;continue
            }
            const foreignSelfClose=html.slice(pos,p).endsWith('/>')&&(tag.name==='svg'||tag.name==='math'||stack.some(f=>f.tag==='svg'||f.tag==='math'))
            if(!VOID.has(tag.name)&&!foreignSelfClose){
                const prompt=promptTags.has(tag.name)||tag.attributes.role==='dialog'||tag.attributes.role==='alertdialog'
                stack.push({tag:tag.name,suppressed,suppressRoot:ownHidden&&!inherited,...(prompt&&!suppressed?{prompt:''}:{})})
            }
        }
    }catch{return 'unverified'}
    if(stack.some(f=>f.suppressRoot))return 'unverified'
    if(stack.some(f=>!f.suppressed&&f.prompt!==undefined&&heading.test(f.prompt)))return 'challenge'
    return 'clear'
}

export function hasProductAccessChallenge(html:string):boolean{
    return productAccessState(html)!=='clear'
}

// Preserve the established Product schema media route without scanning generic
// hydration JSON. Accept only a genuine, unique top-level/graph Product and
// its directly declared video.contentUrl; no nested search, player guesses,
// login fallback, HLS or invented file URL.
function productSchemaVideos(raw:string,base:URL):string[][]{
    if(raw.length>2_500_000)return [[],[]]
    let data:unknown
    try{data=JSON.parse(raw)}catch{return []}
    const row=(value:unknown):Record<string,unknown>|null=>value&&typeof value==='object'&&!Array.isArray(value)?value as Record<string,unknown>:null
    const objects=(value:unknown):unknown[]=>Array.isArray(value)?value:[value]
    const hasType=(value:unknown,type:string)=>objects(value).some(token=>token===type||token==='https://schema.org/'+type||token==='http://schema.org/'+type)
    const root=objects(data)
    if(root.length>100||root.some(value=>{const graph=row(value)?.['@graph'];return Array.isArray(graph)&&graph.length>100}))return [[],[]]
    const nodes=root.flatMap(value=>{const object=row(value);return object?[object,...(Array.isArray(object['@graph'])?object['@graph'].map(row).filter((node):node is Record<string,unknown>=>Boolean(node)):[])]:[]})
    return nodes.filter(node=>hasType(node['@type'],'Product')).map(product=>[
        ...new Set(objects(product.video).slice(0,20).flatMap(value=>{
            const video=row(value)
            if(!video||video['@type']!==undefined&&!hasType(video['@type'],'VideoObject')||typeof video.contentUrl!=='string')return []
            const url=documentHttpUrl(video.contentUrl,base)
            return url&&/\.(?:mp4|webm|m4v|mov)$/i.test(new URL(url).pathname)?[url]:[]
        })),
    ])
}

function semanticRoot(html:string,base:URL):StaticScan|'restricted'|null{
    if(html.length>8*1024*1024)return null
    if(/"isAccessibleForFree"\s*:\s*(?:false|"false")/i.test(html))return 'restricted'
    const stack:Frame[]=[]
    const candidates:BodyNode[]=[]
    const metas=new Map<string,string>(),mediaMeta=new Map<string,string[]>(),metadataImages=new Set<string>(),visibleImages=new Set<string>()
    const productSchemas:string[][]=[]
    let gateTail='',gated=false,htmlTitle=''
    let nodes=0,textSize=0,tokens=0,p=0
    function append(text:string){
        const frame=stack[stack.length-1]
        if(!text)return
        if(!frame?.gateHidden&&!frame?.closedDetails){
            gateTail=(gateTail+' '+decodeDocumentEntities(text)).replace(/\s+/gu,' ')
            if(GATE_TEXT.test(gateTail)){gated=true;return}
            gateTail=gateTail.slice(-256)
        }
        if(!frame?.node||frame.hidden||frame.closedDetails)return
        textSize+=text.length;if(textSize>MAX_TEXT)throw new Error('Body text limit')
        frame.node.children.push(text)
    }
    try{
        while(p<html.length){
            if(++tokens>MAX_TOKEN_COUNT)return null
            const lt=html.indexOf('<',p)
            if(lt<0){append(html.slice(p));if(gated)return 'restricted';break}
            if(lt>p){append(html.slice(p,lt));if(gated)return 'restricted'}
            p=lt
            if(html.startsWith('<!--',p)){
                const end=html.indexOf('-->',p+4);if(end<0)return null;p=end+3;continue
            }
            if(html.startsWith('<!',p)||html.startsWith('<?',p)){
                const end=html.indexOf('>',p+2);if(end<0)return null;p=end+1;continue
            }
            const tag=readTag(html,p)
            if(!tag){append('<');if(gated)return 'restricted';p++;continue}
            const pos=p;p=tag.end
            if(tag.closing){
                let i=stack.length-1
                while(i>=0&&stack[i]!.tag!==tag.name)i--
                if(i>=0){
                    const frame=stack[i]!
                    if(frame.node)frame.node.end=p
                    // A semantic candidate implicitly popped without its own
                    // closing tag remains unconfirmed, rather than repaired.
                    stack.length=i
                }
                continue
            }
            if(tag.name==='plaintext')return null
            const parent=stack[stack.length-1]
            // Closed details exposes only its first direct summary, never the
            // collapsed text/images, even though those bytes are in the HTML.
            const permittedSummary=parent?.closedDetails&&tag.name==='summary'&&!parent.summarySeen
            if(permittedSummary)parent.summarySeen=true
            const collapsed=Boolean(parent?.closedDetails&&!permittedSummary)
            const gateHidden=Boolean(parent?.gateHidden||collapsed||explicitlyHidden(tag.attributes)||tag.name==='template')
            if(restriction(tag.attributes,gateHidden))return 'restricted'
            if(RAW.has(tag.name)){
                const close=new RegExp('</'+tag.name+'\\s*>','ig');close.lastIndex=p
                const match=close.exec(html);if(!match)return null
                if(tag.name==='title'&&!gateHidden&&!htmlTitle)htmlTitle=decodeDocumentEntities(html.slice(p,match.index)).replace(/\s+/gu,' ').trim().slice(0,400)
                if(tag.name==='script'&&!gateHidden&&tag.attributes.type?.trim().toLowerCase()==='application/ld+json'&&productSchemas.length<2){
                    productSchemas.push(...productSchemaVideos(html.slice(p,match.index),base).slice(0,2))
                }
                p=close.lastIndex;continue
            }
            const invisible=Boolean(parent?.hidden||collapsed||hidden(tag.name,tag.attributes))
            // A hidden structural cell/row may still affect table coordinates
            // (e.g. visibility:hidden or a span crossing a concealed row).
            // Keep only visible text in such tables, not an invented grid.
            if(invisible&&['td','th','tr','thead','tbody','tfoot','colgroup','col'].includes(tag.name)){
                const table=stack.findLast(frame=>frame.tag==='table')?.node
                if(table)table.tableUncertain=true
            }
            // Only genuine meta tags outside inert/hidden subtrees can be
            // used as a summary or announced cover; JSON and script strings
            // are not static public text or evidence of a visible image.
            if(tag.name==='meta'&&!gateHidden){
                const a=tag.attributes,key=(a.property||a.name||a.itemprop||'').toLowerCase()
                if(['og:description','twitter:description','description','og:title','twitter:title','author','article:author','article:published_time','date','pubdate','og:site_name','application-name'].includes(key)&&a.content&&!metas.has(key)){
                    metas.set(key,a.content.replace(/\s+/gu,' ').trim().slice(0,key.endsWith('description')?20000:400))
                }
                if(['og:type','og:audio:type','og:video:type','twitter:player:stream:content_type','og:audio','og:audio:url','og:audio:secure_url','og:video','og:video:url','og:video:secure_url','twitter:player:stream'].includes(key)&&a.content){
                    const list=mediaMeta.get(key)||[]
                    if(list.length<20){list.push(a.content.trim());mediaMeta.set(key,list)}
                }
                if(['og:image','twitter:image','twitter:image:src'].includes(key)&&metadataImages.size<120){
                    const image=staticImageUrl(documentHttpUrl(a.content,base));if(image)metadataImages.add(image)
                }
            }
            if(tag.name==='img'&&!invisible&&visibleImages.size<120){
                const image=imageSource(tag.attributes,base);if(image)visibleImages.add(image)
            }
            let node:BodyNode|undefined
            if(!invisible&&(parent?.node||tag.name==='main'||tag.name==='article')){
                if(++nodes>MAX_NODES)return null
                node={tag:tag.name,attributes:tag.attributes,children:[],start:pos}
                parent?.node?.children.push(node)
                if(tag.name==='main'||tag.name==='article')candidates.push(node)
            }
            // In HTML a slash does not close ordinary main/article/div tags.
            if(!VOID.has(tag.name)){
                stack.push({tag:tag.name,hidden:invisible,gateHidden,node,closedDetails:tag.name==='details'&&!('open' in tag.attributes)})
                if(stack.length>256)return null
            }
        }
    }catch{return null}
    const mains=candidates.filter(n=>n.tag==='main'), articles=candidates.filter(n=>n.tag==='article')
    const unclosed=candidates.some(n=>n.end===undefined)
    const uncertain=unclosed||mains.length>1||articles.length>1||Boolean(articles.length&&mains.length&&!(mains[0]!.start<articles[0]!.start&&mains[0]!.end!>=articles[0]!.end!))
    const metadata=(keys:string[])=>keys.map(key=>metas.get(key)).find(Boolean)
    const mediaValues=(keys:string[])=>keys.flatMap(key=>mediaMeta.get(key)||[])
    const mediaUrls=(keys:string[])=>[...new Set(mediaValues(keys).map(value=>documentHttpUrl(value,base)).filter((url):url is string=>Boolean(url)))]
    const ogVideo=['og:video','og:video:url','og:video:secure_url'],twitterVideo=['twitter:player:stream']
    const mediaDeclared=mediaValues(['og:type']).some(value=>/^(?:music|audio|video)(?:[.:]|$)/i.test(value))||
        mediaValues(['og:audio:type','og:video:type','twitter:player:stream:content_type']).some(value=>/^(?:audio|video)\//i.test(value))||
        mediaUrls(['og:audio','og:audio:url','og:audio:secure_url']).length>0
    const typedVideoUrls=[...new Set([
        ...(mediaValues(['og:video:type']).some(value=>/^video\//i.test(value))?mediaUrls(ogVideo):[]),
        ...(mediaValues(['twitter:player:stream:content_type']).some(value=>/^video\//i.test(value))?mediaUrls(twitterVideo):[]),
    ])]
    return {
        root:uncertain?null:articles[0]||mains[0]||null,
        summary:metadata(['og:description','twitter:description','description'])||'',
        title:metadata(['og:title','twitter:title'])||htmlTitle,
        author:metadata(['author','article:author']),publishedAt:metadata(['article:published_time','date','pubdate']),siteName:metadata(['og:site_name','application-name']),
        images:[...new Set([...metadataImages,...(unclosed?[]:visibleImages)])].slice(0,120),
        mediaDeclared,videoUrls:mediaUrls([...ogVideo,...twitterVideo]),typedVideoUrls,productVideoUrls:productSchemas.length===1?productSchemas[0]!:[],
    }
}
const literal=escapeDocumentMarkdownLiteral
function clean(text:string):string{
    return text.replace(/[\t\f\v ]+/g,' ').replace(/ *\n */g,'\n').replace(/\n{3,}/g,'\n\n').trim()
}
function staticImageUrl(url:string|null):string|null{
    if(!url)return null
    // Do not expand body capture to playable media, active SVG, or executable
    // downloads masquerading as an image element. Extensionless candidates
    // still need the existing raster MIME/envelope gate at download time.
    return /\.(?:mp[34]|m4[av]|mov|webm|m3u8|mpd|ogg|opus|wav|flac|aac|svgz?|html?|pdf|zip|exe)$/i.test(new URL(url).pathname)?null:url
}
function imageSource(a:Record<string,string>,base:URL):string|null{
    for(const key of ['data-original','data-src','data-lazy-src','data-actualsrc']){
        const found=staticImageUrl(documentHttpUrl(a[key],base));if(found)return found
    }
    const choices=documentSrcset(a.srcset,base).filter(choice=>staticImageUrl(choice.url))
    const family=new Set(choices.map(c=>c.descriptor||'x'))
    if(choices.length&&family.size===1)return choices.reduce((best,c)=>c.value>best.value?c:best).url
    return staticImageUrl(documentHttpUrl(a.src,base))||choices[0]?.url||null
}
type Render={text:string;md:string}
function blank(value:Render):Render{return {text:'\n\n'+value.text+'\n\n',md:'\n\n'+value.md+'\n\n'}}
function prefixMarkdown(value:string,prefix:string):string{
    const lines=value.trim().split('\n')
    // An image must remain a standalone line even in a heading/list/quote.
    // This is the exact format recognized by the offline archive rebinder.
    // Generated table HTML also has to remain a block: a list/heading
    // prefix on its first tag would break Markdown's raw-table parsing.
    let table=false
    const first=lines.findIndex(line=>{
        const value=line.trim()
        if(value==='<table>'){table=true;return false}
        if(value==='</table>'){table=false;return false}
        // Generated GFM rows are also stand-alone blocks. Source literal
        // pipe chars are escaped, so these are not arbitrary source text.
        const gfmRow=value.startsWith('| ')&&value.endsWith(' |')
        return !table&&!gfmRow&&Boolean(value)&&!value.startsWith('![')
    })
    if(first>=0&&prefix)lines[first]=prefix+lines[first]
    return lines.join('\n')
}

function renderBody(root:BodyNode,base:URL):PublicDocumentBody|'restricted'|null{
    const images:string[]=[],seen=new Set<string>()
    let meaningfulBlocks=0
    const join=(children:(BodyNode|string)[],list=''):Render=>{
        let text='',md=''
        for(const child of children){const rendered=render(child,list);text+=rendered.text;md+=rendered.md}
        return {text,md}
    }
    const nested=(node:BodyNode,tag:string):boolean=>node.children.some(child=>typeof child!=='string'&&(child.tag===tag||nested(child,tag)))
    const tableModel=(node:BodyNode):Render|null=>{
        // Unlike optional cell/row endings, a table closing boundary is
        // required. An implicitly popped/unfinished table cannot establish
        // a trustworthy grid. Preserve visible text instead.
        if(node.tableUncertain||node.end===undefined)return null
        const groups:TableRowGroup[]=[]
        let caption='',hasCaption=false
        const directElements=(parent:BodyNode,allowed:string[]):BodyNode[]|null=>{
            if(parent.children.some(child=>typeof child==='string'?Boolean(child.trim()):!allowed.includes(child.tag)))return null
            return parent.children.filter((child):child is BodyNode=>typeof child!=='string')
        }
        const rowInput=(row:BodyNode):TableCellInput[]|null=>{
            const cells=directElements(row,['td','th'])
            // Unclosed/implied source cell endings can create nested cells in
            // this conservative scanner. Do not misread them as one column.
            if(!cells||cells.some(cell=>['td','th','tr','thead','tbody','tfoot'].some(tag=>nested(cell,tag))))return null
            return cells.map(cell=>({text:clean(join(cell.children).text),header:cell.tag==='th',
                rowspan:cell.attributes.rowspan,colspan:cell.attributes.colspan,scope:cell.attributes.scope?.trim().toLowerCase()}))
        }
        const children=directElements(node,['caption','colgroup','col','tr','thead','tbody','tfoot'])
        if(!children)return null
        for(const child of children){
            if(child.tag==='caption'){
                if(hasCaption||['td','th','tr'].some(tag=>nested(child,tag)))return null
                hasCaption=true;caption=clean(join(child.children).text);continue
            }
            if(child.tag==='col'||child.tag==='colgroup'){
                if(child.tag==='colgroup'&&!directElements(child,['col']))return null
                continue
            }
            if(child.tag==='tr'){
                const row=rowInput(child);if(!row)return null
                const previous=groups.at(-1)
                if(previous?.tag==='direct')previous.rows.push(row)
                else groups.push({tag:'direct',rows:[row]})
                continue
            }
            const rows=directElements(child,['tr']);if(!rows)return null
            const parsed=rows.map(rowInput);if(parsed.some(row=>!row))return null
            groups.push({tag:child.tag as 'thead'|'tbody'|'tfoot',rows:parsed as TableCellInput[][]})
        }
        return layoutDocumentTable(groups,caption)
    }
    function render(node:BodyNode|string,list=''):Render{
        if(typeof node==='string'){
            const text=decodeDocumentEntities(node).replace(/\s+/gu,' ')
            return {text,md:literal(text)}
        }
        if(node.tag==='br')return {text:'\n',md:'\n'}
        if(node.tag==='hr')return {text:'\n\n',md:'\n\n'}
        if(node.tag==='img'){
            const url=imageSource(node.attributes,base)
            if(!url)return {text:'',md:''}
            if(!seen.has(url)){
                if(images.length>=120)throw new Error('Body image limit')
                seen.add(url);images.push(url)
            }
            const alt=literal((node.attributes.alt||node.attributes.title||'image').replace(/[\[\]\\\r\n]/g,' ').trim()||'image')
            // Angle destination preserves literal comma, parentheses and signed
            // query; the archive rebinds it only by exact source identity.
            return {text:'\n',md:'\n\n!['+alt+'](<'+url+'>)\n\n'}
        }
        if(node.tag==='table'&&!nested(node,'img')&&!nested(node,'table')){
            const table=tableModel(node)
            if(table){meaningfulBlocks++;return blank(table)}
        }
        const children=join(node.children,node.tag==='ol'?'ol':node.tag==='ul'?'ul':list)
        const text=clean(children.text)
        if(/^(?:h[1-6])$/.test(node.tag)){
            if(text.length>=8)meaningfulBlocks++
            return blank({text,md:prefixMarkdown(children.md,'#'.repeat(Number(node.tag[1]))+' ')})
        }
        if(node.tag==='p'||node.tag==='blockquote'||node.tag==='li'||node.tag==='pre'){
            if(text.length>=12)meaningfulBlocks++
            const prefix=node.tag==='blockquote'?'> ':node.tag==='li'?(list==='ol'?'1. ':'- '):''
            return blank({text:text?prefix+text:'',md:prefixMarkdown(children.md,prefix)})
        }
        if((node.tag==='strong'||node.tag==='b')&&!nested(node,'img')&&!nested(node,'table'))return {text:children.text,md:'**'+children.md+'**'}
        if((node.tag==='em'||node.tag==='i')&&!nested(node,'img')&&!nested(node,'table'))return {text:children.text,md:'*'+children.md+'*'}
        if(node.tag==='table'||node.tag==='ul'||node.tag==='ol'||BLOCK.has(node.tag))return blank(children)
        // Non-allowlisted tags never survive; only their visible text/children.
        return children
    }
    try{
        const body=render(root),text=clean(body.text),markdown=body.md.replace(/\r/g,'').replace(/[ \t]+\n/g,'\n').replace(/\n{3,}/g,'\n\n').trim()
        if(GATE_TEXT.test(text))return 'restricted'
        if(text.length<40||(meaningfulBlocks<2&&text.length<100)||!markdown||markdown.length>1000000)return null
        return {text,markdown:markdown+'\n',images}
    }catch{return null}
}

/** One bounded static inspection, also supplying safe fallback metadata. */
export function inspectPublicStaticDocument(sourceUrl:string,html:string):PublicStaticDocument|'restricted'|null{
    let base:URL
    try{base=new URL(sourceUrl)}catch{return null}
    const scan=semanticRoot(html,base)
    if(!scan||scan==='restricted')return scan
    const body=scan.root?renderBody(scan.root,base):null
    if(body==='restricted')return body
    return {body,summary:scan.summary,title:scan.title,author:scan.author,publishedAt:scan.publishedAt,siteName:scan.siteName,images:scan.images,mediaDeclared:scan.mediaDeclared,videoUrls:scan.videoUrls,typedVideoUrls:scan.typedVideoUrls,productVideoUrls:scan.productVideoUrls}
}
export function extractPublicDocumentBody(sourceUrl:string,html:string):PublicDocumentBody|'restricted'|null{
    const result=inspectPublicStaticDocument(sourceUrl,html)
    return result==='restricted'?result:result?.body||null
}
