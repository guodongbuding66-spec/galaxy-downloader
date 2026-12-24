import {describe, expect, it} from 'vitest'
import {decodeStaticGif} from '../src/lib/local-static-gif'
import {IMAGE_LIMITS} from '../src/lib/local-image-converter'

const limits=IMAGE_LIMITS
const le=(n:number)=>[n&255,(n>>8)&255]
const palette4=[255,0,0, 0,255,0, 0,0,255, 255,255,0]
const palette256=Array.from({length:768},(_,i)=>(i*37)&255)
const raw=(s:string)=>Array.from(s,x=>x.charCodeAt(0))
function pack(codes: [number,number][]) {
    const out:number[]=[];let bits=0, acc=0
    for(const [code,size] of codes){
        acc|=code<<bits;bits+=size
        while(bits>=8){out.push(acc&255);acc>>>=8;bits-=8}
    }
    if(bits)out.push(acc&255)
    return out
}
// Independent literal-stream fixture. It deliberately uses no compression
// dictionary references, but exercises width transitions and deferred clear.
function literals(indices:number[], min=2, resetAt=-1) {
    const clear=1<<min,end=clear+1
    const codes:[number,number][]=[[clear,min+1]]
    let width=min+1,next=end+1,previous=false
    for(let i=0;i<indices.length;i++){
        if(i===resetAt){codes.push([clear,width]);width=min+1;next=end+1;previous=false}
        codes.push([indices[i],width])
        if(previous && next<4096){++next;if(next===1<<width&&width<12)++width}
        previous=true
    }
    codes.push([end,width]);return pack(codes)
}
type Opts={w?:number;h?:number;frameW?:number;frameH?:number;left?:number;top?:number;version?:string
    global?:number[]|null;local?:number[];interlace?:boolean;before?:number[];after?:number[];min?:number
    data?:number[];noTrailer?:boolean;split?:number;packedBits?:number;bg?:number}
const gce=(idx:number,flags=1)=>[0x21,0xf9,4,flags,0,0,idx,0]
function gif(opts:Opts={}){
    const w=opts.w??1,h=opts.h??1,g=opts.global===undefined?palette4:opts.global
    const l=opts.local, min=opts.min??2
    const bits=(p:number[]|null|undefined)=>p?Math.log2(p.length/3)-1:0
    const header=[...raw(opts.version??'GIF89a'),...le(w),...le(h),g?128|bits(g):0,opts.bg??0,0,...(g??[])]
    const d=opts.data??literals(Array(w*h).fill(0),min)
    const blocks:number[]=[]
    for(let i=0;i<d.length;i+=(opts.split??255)){
        const b=d.slice(i,i+(opts.split??255));blocks.push(b.length,...b)
    }
    return Uint8Array.from([...header,...(opts.before??[]),44,...le(opts.left??0),...le(opts.top??0),
        ...le(opts.frameW??w),...le(opts.frameH??h),(l?128|bits(l):0)|(opts.interlace?64:0)|(opts.packedBits??0),
        ...(l??[]),min,...blocks,0,...(opts.after??[]),...(opts.noTrailer?[]:[59])])
}
const decode=(b:Uint8Array,signal=new AbortController().signal)=>decodeStaticGif(b,limits,signal)
const reject=(b:Uint8Array,reason:string)=>expect(decode(b)).rejects.toMatchObject({reason})
describe('strict full-screen still GIF decoder',()=>{
    it('real GIF87a/89a literal streams, both palette sources and transparent index',async()=>{
        const a=await decode(gif({version:'GIF87a',w:2,h:2,data:literals([0,1,2,3])}))
        expect([...a.indices]).toEqual([0,1,2,3]);expect([...a.palette]).toEqual(palette4)
        const b=await decode(gif({global:null,local:palette4,w:2,h:2,before:gce(1),data:literals([3,2,1,0])}))
        expect([...b.indices]).toEqual([3,2,1,0]);expect(b.transparent).toBe(1)
        const reversed=palette4.slice().reverse()
        const c=await decode(gif({global:palette4,local:reversed,before:[...gce(0),0x21,0xfe,3,65,66,67,0],after:[0x21,0xfe,0]}))
        expect([...c.palette]).toEqual(reversed);expect(c.transparent).toBe(0)
    })
    it('dictionary KwKwK and code width transition across subblock bit boundaries',async()=>{
        // clear,0,1,6(01),8(010),end: the decoder grows from 3 to 4 bits before code 8.
        const data=pack([[4,3],[0,3],[1,3],[6,3],[8,4],[5,4]])
        const d=await decode(gif({w:7,h:1,data,split:1}))
        expect([...d.indices]).toEqual([0,1,0,1,0,1,0])
    })
    it('deferred clear at 12-bit full dictionary, then reset and all values exact',async()=>{
        const indices=Array.from({length:8192},(_,i)=>(i*31+(i>>>4))&255)
        const d=await decode(gif({w:128,h:64,global:palette256,min:8,data:literals(indices,8,6000),split:17}))
        expect(d.indices).toEqual(Uint8Array.from(indices))
    })
    it('maps every interlaced pass to correct screen rows including small images',async()=>{
        for(const h of [1,2,3,4,5,9,17]){
            const w=3
            const rows=Array.from({length:h},(_,y)=>Array.from({length:w},(_,x)=>(y+x)&3))
            const coded:number[]=[]
            for(const [s,k] of [[0,8],[4,8],[2,4],[1,2]])for(let y=s;y<h;y+=k)coded.push(...rows[y])
            const d=await decode(gif({w,h,interlace:true,data:literals(coded)}))
            for(let y=0;y<h;y++)expect([...d.indices.slice(d.rowOffsets[y],d.rowOffsets[y]+w)]).toEqual(rows[y])
        }
    })
    it('rejects missing clear/end, premature EOI, excess pixels, invalid dictionary and absent palette index',async()=>{
        await reject(gif({data:pack([[0,3],[5,3]])}),'invalid')
        await reject(gif({data:pack([[4,3],[0,3]])}),'invalid')
        await reject(gif({w:2,data:literals([0])}),'invalid')
        await reject(gif({data:literals([0,1])}),'invalid')
        await reject(gif({data:pack([[4,3],[7,3],[5,3]])}),'invalid')
        await reject(gif({data:pack([[4,3],[0,3],[7,3],[5,3]])}),'invalid')
        await reject(gif({global:palette4.slice(0,6),data:literals([3])}),'invalid')
        await reject(gif({global:palette4.slice(0,6),before:gce(3)}),'invalid')
        await reject(gif({data:[...literals([0]),0]}),'invalid')
        await reject(gif({min:1,data:[0]}),'invalid')
        await reject(gif({min:9,data:[0]}),'invalid')
    })
    it('rejects multiple frames, loop/application/plain-text extensions, invalid GCE and partial screen',async()=>{
        const frame=[44,0,0,0,0,1,0,1,0,0,2,2,68,1,0]
        await reject(gif({after:frame}),'animated')
        await reject(gif({after:[...gce(0),...frame]}),'animated')
        await reject(gif({before:[0x21,255,11,...raw('NETSCAPE2.0'),3,1,0,0,0]}),'animated')
        await reject(gif({before:[0x21,255,11,...raw('OTHERAPP000'),0]}),'unsupported')
        await reject(gif({before:[0x21,1,0]}),'unsupported')
        await reject(gif({before:[0x21,0x99,0]}),'unsupported')
        await reject(gif({before:[...gce(0),...gce(1)]}),'invalid')
        await reject(gif({before:gce(0,0xe1)}),'invalid')
        await reject(gif({w:2,h:2,frameW:1,frameH:1,data:literals([0])}),'unsupported')
        await reject(gif({w:2,frameW:2,left:1}),'invalid')
        await reject(gif({packedBits:0x18}),'invalid')
    })
    it('rejects truncated container/table/subblocks/trailer and source limits',async()=>{
        const ok=gif()
        for(const cut of [0,8,13,20,ok.length-2,ok.length-1])await reject(ok.slice(0,cut),'invalid')
        await reject(Uint8Array.from([...ok,0]),'invalid')
        await reject(gif({global:null}),'invalid')
        await reject(gif({w:8193,data:literals([0])}),'large')
        await reject(gif({w:4000,h:4001,data:literals([0])}),'large')
        const spam: [number,number][] = Array.from({length:1100},()=>[4,3])
        await reject(gif({data:pack([...spam,[0,3],[5,3]])}),'complex')
        await expect(decodeStaticGif(ok,limits,new AbortController().signal,performance.now()-1)).rejects.toMatchObject({reason:'complex'})
    })
    it('yields and cancels large otherwise valid LZW streams before returning pixels',async()=>{
        const n=512*512, indices=Array(n).fill(0)
        const b=gif({w:512,h:512,data:literals(indices),split:255})
        const a=new AbortController()
        const promise=decode(b,a.signal);a.abort()
        await expect(promise).rejects.toMatchObject({name:'AbortError'})
    })
})
