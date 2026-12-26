/** Deliberately restricted, standalone Classic TIFF 6.0 raster codec.
 * RGB / unassociated RGBA, 8 bits per sample, contiguous rows, one page,
 * top-left orientation. Uncompressed output; uncompressed or MSB-first TIFF
 * LZW (early change), optional horizontal differencing input. No native TIFF
 * decoder, profiles, alternate color spaces, external references or tags
 * affecting rendering outside this explicitly validated subset.
 */
export type TiffFailure = 'invalid' | 'large' | 'unsupported' | 'complex' | 'output'
export class TiffError extends Error {
    constructor(readonly reason:TiffFailure){ super(reason) }
}
function fail(reason:TiffFailure):never {throw new TiffError(reason)}
type Limits={fileBytes:number;side:number;pixels:number}
export const TIFF_BUDGET_MS=15000
const WORK_CHUNK=131072
const MAX_TAGS=64
type Samples=3|4
type Area={start:number;end:number}
type TiffInfo={width:number;height:number;samples:Samples;compression:1|5;predictor:1|2;rowsPerStrip:number;strips:Area[]}
export type DecodedTiff={width:number;height:number;samples:Samples;pixels:Uint8Array}
const WHITE_POINT=[3127,3290]
const PRIMARIES=[6400,3300,3000,6000,1500,600]
export function isClassicTiff(bytes:Uint8Array){
    return bytes.length>=4 && ((bytes[0]===73&&bytes[1]===73&&bytes[2]===42&&bytes[3]===0)||
        (bytes[0]===77&&bytes[1]===77&&bytes[2]===0&&bytes[3]===42))
}
function imageBytes(w:number,h:number,samples:Samples,limits:Limits){
    if(!Number.isSafeInteger(w)||!Number.isSafeInteger(h)||w<=0||h<=0||![3,4].includes(samples))fail('invalid')
    if(w>limits.side||h>limits.side||w*h>limits.pixels)fail('large')
    return w*h*samples
}
function check(signal:AbortSignal,deadline:number){
    signal.throwIfAborted()
    if(performance.now()>deadline)fail('complex')
}
class WorkBudget {
    private pending=0
    constructor(readonly signal:AbortSignal,readonly deadline:number){}
    check(){check(this.signal,this.deadline)}
    add(work:number){this.pending+=work;return this.pending>=WORK_CHUNK}
    async yield(){this.check();this.pending=0;await new Promise<void>(resolve=>setTimeout(resolve,0));this.check()}
}

// Only these known tags are interpreted. No generic IFD/EXIF/private-tag traversal.
const scalarShort=new Set([259,262,266,274,277,284,296,317])
const scalarInteger=new Set([256,257,278])
const integerArrays=new Set([273,279])
function validTagShape(tag:number,type:number,count:number,limits:Limits){
    if(scalarShort.has(tag))return type===3&&count===1
    if(scalarInteger.has(tag))return (type===3||type===4)&&count===1
    if(integerArrays.has(tag))return (type===3||type===4)&&count>=1&&count<=limits.side
    if(tag===258||tag===339)return type===3&&(count===3||count===4)
    if(tag===338)return type===3&&count===1
    if(tag===297)return type===3&&count===2
    if(tag===282||tag===283)return type===5&&count===1
    if(tag===318)return type===5&&count===2
    if(tag===319)return type===5&&count===6
    return false
}

/** Validate geometry, tags, complete strip coverage and non-overlapping ranges
 * before allocating decoded pixels. Decoded sample bytes also observe the
 * single-file budget, rather than trusting a compressed input's small size. */
export function inspectTiff(bytes:Uint8Array,limits:Limits):TiffInfo{
    if(bytes.length>limits.fileBytes)fail('large')
    if(bytes.length<14||!isClassicTiff(bytes))fail('invalid')
    const le=bytes[0]===73,v=new DataView(bytes.buffer,bytes.byteOffset,bytes.byteLength)
    const ifd=v.getUint32(4,le)
    if(ifd<8||ifd%2!==0||ifd>bytes.length-2)fail('invalid')
    const n=v.getUint16(ifd,le),end=ifd+2+n*12+4
    if(n===0||n>MAX_TAGS||end>bytes.length)fail('invalid')
    if(v.getUint32(end-4,le)!==0)fail('unsupported') // no additional pages
    const areas:Area[]=[{start:0,end:8},{start:ifd,end}]
    const claim=(start:number,size:number,aligned:boolean)=>{
        if(start<8||size<1||size>bytes.length-start||(aligned&&start%2!==0))fail('invalid')
        const area={start,end:start+size};areas.push(area);return area
    }
    const tags=new Map<number,number[]>()
    let previous=0
    for(let i=0;i<n;i++){
        const p=ifd+2+i*12,tag=v.getUint16(p,le),type=v.getUint16(p+2,le),count=v.getUint32(p+4,le)
        if(tag<=previous)fail('invalid')
        previous=tag
        if(!validTagShape(tag,type,count,limits))fail('unsupported')
        const size=(type===3?2:type===4?4:8)*count
        let start=p+8
        if(size>4){start=v.getUint32(start,le);claim(start,size,true)}
        const values:number[]=[]
        for(let j=0;j<count;j++){
            if(type===3)values.push(v.getUint16(start+2*j,le))
            else if(type===4)values.push(v.getUint32(start+4*j,le))
            else{
                const a=v.getUint32(start+8*j,le),b=v.getUint32(start+8*j+4,le)
                if(!b)fail('invalid')
                values.push(a/b)
            }
        }
        tags.set(tag,values)
    }
    const val=(tag:number,fallback?:number)=>{
        const entry=tags.get(tag)
        if(!entry){if(fallback===undefined)fail('invalid');return fallback}
        if(entry.length!==1)fail('invalid')
        return entry[0]!
    }
    const same=(tag:number,expected:readonly number[])=>{
        const a=tags.get(tag)
        return !!a&&a.length===expected.length&&a.every((x,i)=>x===expected[i])
    }
    const width=val(256),height=val(257),samples=val(277)
    if(samples!==3&&samples!==4)fail('unsupported')
    const decodedBytes=imageBytes(width,height,samples,limits)
    if(decodedBytes>limits.fileBytes)fail('large')
    if(!same(258,Array(samples).fill(8))||val(262)!==2||val(284,1)!==1||val(274,1)!==1||val(266,1)!==1||
        (samples===4?!same(338,[2]):tags.has(338))||(tags.has(339)&&!same(339,Array(samples).fill(1)))||
        (tags.has(297)&&!same(297,[0,1])))fail('unsupported')
    for(const [tag,expected] of [[318,WHITE_POINT],[319,PRIMARIES]] as const){
        const a=tags.get(tag)
        if(a&&a.some((x,i)=>Math.abs(x-expected[i]!/10000)>0.00015))fail('unsupported')
    }
    // These optional physical resolution fields never affect pixel geometry.
    for(const tag of [282,283])if(tags.has(tag)&&val(tag)<=0)fail('invalid')
    if(tags.has(296)&&![1,2,3].includes(val(296)))fail('unsupported')
    const compression=val(259,1),predictor=val(317,1)
    if((compression!==1&&compression!==5)||(predictor!==1&&predictor!==2)||(compression===1&&predictor!==1))fail('unsupported')
    const rowsPerStrip=val(278),offsets=tags.get(273),counts=tags.get(279)
    if(rowsPerStrip<1||!offsets||!counts||offsets.length!==counts.length||offsets.length!==Math.ceil(height/rowsPerStrip))fail('invalid')
    const strips=offsets.map((offset,i)=>{
        const count=counts[i]!,rows=Math.min(rowsPerStrip,height-i*rowsPerStrip)
        if(compression===1&&count!==width*rows*samples)fail('invalid')
        return claim(offset,count,false)
    })
    // Sort once, rather than quadratic overlap checks for one-row strips.
    areas.sort((a,b)=>a.start-b.start)
    let last=0
    for(const a of areas){
        if(a.start<last)fail('invalid')
        // Strict subset permits one zero alignment byte only. No unexplained
        // opaque payload or unseen IFDs in gaps or after validated strips/tags.
        if(a.start-last>1||(a.start!==last&&bytes[last]!==0))fail('unsupported')
        last=a.end
    }
    if(bytes.length-last>1||(bytes.length!==last&&bytes[last]!==0))fail('unsupported')
    return {width,height,samples,compression,predictor,rowsPerStrip,strips}
}

/** TIFF's MSB-first LZW differs from GIF's bit order and width growth.
 * One fixed dictionary and stack; no unbounded per-entry byte arrays. */
async function decodeLzw(data:Uint8Array,out:Uint8Array,budget:WorkBudget){
    const prefix=new Uint16Array(4096),suffix=new Uint8Array(4096),stack=new Uint8Array(4096)
    let pos=0,bits=0,buffer=0,width=9,next=258,previous=-1,first=0,written=0,codes=0
    function read(){
        while(bits<width){
            if(pos>=data.length)fail('invalid')
            buffer=(buffer<<8)|data[pos++]!;bits+=8
        }
        bits-=width
        const code=(buffer>>>bits)&((1<<width)-1)
        buffer&=(1<<bits)-1
        return code
    }
    budget.check()
    if(read()!==256)fail('invalid')
    for(;;){
        if(++codes>out.length*2+1024)fail('complex')
        if(budget.add(1))await budget.yield()
        const code=read()
        if(code===256){width=9;next=258;previous=-1;continue}
        if(code===257){
            if(written!==out.length||pos!==data.length||bits>=8||buffer!==0)fail('invalid')
            break
        }
        if(previous===-1){
            if(code>=256||written>=out.length)fail('invalid')
            out[written++]=first=code;previous=code
            continue
        }
        let at=code,depth=0
        if(at===next&&next<4096){stack[depth++]=first;at=previous}
        else if(at>=next)fail('invalid')
        while(at>=258){
            if(at>=next||depth>=stack.length)fail('invalid')
            stack[depth++]=suffix[at]!
            const parent=prefix[at]!
            if(parent>=at)fail('invalid')
            at=parent
        }
        if(at>=256||depth>=stack.length)fail('invalid')
        stack[depth++]=first=at
        if(depth>out.length-written)fail('invalid')
        if(budget.add(depth))await budget.yield()
        while(depth)out[written++]=stack[--depth]!
        if(next<4096){
            prefix[next]=previous;suffix[next]=first;++next
            if(width<12&&next===(1<<width)-1)++width
        }
        previous=code
    }
    budget.check()
}

export async function decodeTiff(bytes:Uint8Array,limits:Limits,signal:AbortSignal,deadline=performance.now()+TIFF_BUDGET_MS):Promise<DecodedTiff>{
    const budget=new WorkBudget(signal,deadline)
    budget.check()
    const info=inspectTiff(bytes,limits),{width,height,samples,rowsPerStrip,strips}=info
    budget.check()
    const stride=width*samples,pixels=new Uint8Array(stride*height)
    for(let i=0;i<strips.length;i++){
        const strip=strips[i]!,y=i*rowsPerStrip,rows=Math.min(rowsPerStrip,height-y),out=pixels.subarray(y*stride,(y+rows)*stride)
        const data=bytes.subarray(strip.start,strip.end)
        if(info.compression===5)await decodeLzw(data,out,budget)
        else for(let p=0;p<out.length;p+=WORK_CHUNK){
            const piece=data.subarray(p,p+WORK_CHUNK);out.set(piece,p)
            if(budget.add(piece.length))await budget.yield()
        }
        if(info.predictor===2)for(let row=0;row<rows;row++){
            const start=row*stride,end=start+stride
            for(let p=start+samples;p<end;p++)out[p]=(out[p]!+out[p-samples]!)&255
            if(budget.add(stride))await budget.yield()
        }
        // Many tiny strips remain interruptible too.
        if(budget.add(32))await budget.yield()
    }
    budget.check()
    return {width,height,samples,pixels}
}

/** A canonical uncompressed container with explicit standard primaries and
 * white point. RGB24 is opaque, RGBA32 uses unassociated alpha. */
function outputGeometry(width:number,height:number,samples:Samples,limits:Limits){
    const pixelBytes=imageBytes(width,height,samples,limits),entries=samples===4?15:14
    const pixelOffset=8+2+entries*12+4+samples*2+16+48
    const total=pixelOffset+pixelBytes
    if(total>limits.fileBytes)fail('output')
    return {pixelBytes,entries,pixelOffset,total}
}
export function validateTiffOutput(width:number,height:number,samples:Samples,limits:Limits){outputGeometry(width,height,samples,limits)}
export function allocateTiff(width:number,height:number,samples:Samples,limits:Limits){
    const {pixelBytes,entries,pixelOffset,total}=outputGeometry(width,height,samples,limits)
    const bytes=new Uint8Array(total),v=new DataView(bytes.buffer)
    bytes.set([73,73,42,0]);v.setUint32(4,8,true);v.setUint16(8,entries,true)
    let p=10,tail=8+2+entries*12+4
    function field(tag:number,type:3|4|5,values:number[]){
        v.setUint16(p,tag,true);v.setUint16(p+2,type,true);v.setUint32(p+4,values.length,true)
        const size=values.length*(type===3?2:type===4?4:8),start=size>4?tail:p+8
        if(size>4){v.setUint32(p+8,tail,true);tail+=size}
        values.forEach((value,i)=>{
            if(type===3)v.setUint16(start+2*i,value,true)
            else if(type===4)v.setUint32(start+4*i,value,true)
            else{v.setUint32(start+8*i,value,true);v.setUint32(start+8*i+4,10000,true)}
        })
        p+=12
    }
    field(256,4,[width]);field(257,4,[height]);field(258,3,Array(samples).fill(8))
    field(259,3,[1]);field(262,3,[2]);field(266,3,[1]);field(273,4,[pixelOffset])
    field(274,3,[1]);field(277,3,[samples]);field(278,4,[height]);field(279,4,[pixelBytes]);field(284,3,[1])
    field(318,5,WHITE_POINT);field(319,5,PRIMARIES)
    if(samples===4)field(338,3,[2])
    if(tail!==pixelOffset)fail('output')
    return {bytes,pixels:bytes.subarray(pixelOffset)}
}

export async function canonicalTiff(decoded:DecodedTiff,limits:Limits,signal:AbortSignal,deadline:number,samples:Samples=decoded.samples){
    const budget=new WorkBudget(signal,deadline);budget.check()
    const {width,height,samples:sourceSamples}=decoded,{bytes,pixels}=allocateTiff(width,height,samples,limits)
    if(decoded.pixels.length!==width*height*sourceSamples||sourceSamples>samples)fail('invalid')
    if(sourceSamples===samples){
        for(let p=0;p<pixels.length;p+=WORK_CHUNK){
            const piece=decoded.pixels.subarray(p,p+WORK_CHUNK);pixels.set(piece,p)
            if(budget.add(piece.length))await budget.yield()
        }
    }else{
        // Opaque RGB -> RGBA without canvas conversion.
        for(let src=0,dst=0;src<decoded.pixels.length;){
            pixels[dst++]=decoded.pixels[src++]!;pixels[dst++]=decoded.pixels[src++]!;pixels[dst++]=decoded.pixels[src++]!;pixels[dst++]=255
            if(budget.add(4))await budget.yield()
        }
    }
    budget.check();inspectTiff(bytes,limits)
    return new Blob([bytes],{type:'image/tiff'})
}

export async function paintTiff(canvas:HTMLCanvasElement,decoded:DecodedTiff,signal:AbortSignal,deadline:number){
    const budget=new WorkBudget(signal,deadline);budget.check()
    const {width,height,samples,pixels}=decoded
    canvas.width=width;canvas.height=height
    const ctx=canvas.getContext('2d')
    if(!ctx)fail('unsupported')
    const stripe=Math.min(128,Math.max(1,Math.floor(WORK_CHUNK/(width*samples))))
    for(let y=0;y<height;y+=stripe){
        const rows=Math.min(stripe,height-y),image=ctx.createImageData(width,rows)
        const from=y*width*samples,to=from+rows*width*samples
        if(samples===4)image.data.set(pixels.subarray(from,to))
        else for(let src=from,dst=0;src<to;src+=3){image.data[dst++]=pixels[src]!;image.data[dst++]=pixels[src+1]!;image.data[dst++]=pixels[src+2]!;image.data[dst++]=255}
        ctx.putImageData(image,0,y)
        if(budget.add(to-from))await budget.yield()
    }
    budget.check()
}

export async function encodeTiff(ctx:CanvasRenderingContext2D,width:number,height:number,samples:Samples,limits:Limits,signal:AbortSignal,deadline=performance.now()+TIFF_BUDGET_MS){
    const budget=new WorkBudget(signal,deadline);budget.check()
    const {bytes,pixels}=allocateTiff(width,height,samples,limits)
    const stripe=Math.min(128,Math.max(1,Math.floor(WORK_CHUNK/(width*4))))
    for(let y=0;y<height;y+=stripe){
        const rows=Math.min(stripe,height-y),rgba=ctx.getImageData(0,y,width,rows).data,from=y*width*samples
        if(samples===4)pixels.set(rgba,from)
        else for(let src=0,dst=from;src<rgba.length;src+=4){pixels[dst++]=rgba[src]!;pixels[dst++]=rgba[src+1]!;pixels[dst++]=rgba[src+2]!}
        if(budget.add(rgba.length))await budget.yield()
    }
    budget.check();inspectTiff(bytes,limits)
    return new Blob([bytes],{type:'image/tiff'})
}
