import {describe,it,expect,vi} from 'vitest'
import {readFileSync} from 'node:fs'
import {createHash} from 'node:crypto'
import {allocateTiff,decodeTiff,inspectTiff,isClassicTiff,validateTiffOutput,canonicalTiff} from '../src/lib/local-tiff'
import {IMAGE_LIMITS,inspectLocalImage,convertLocalImage,imageBackground,nextImageName} from '../src/lib/local-image-converter'
import {sniffRasterType} from '../src/lib/raster-image-file'
const limits=IMAGE_LIMITS
const digest=(b:Uint8Array)=>createHash('sha256').update(b).digest('hex')
const fixture=(filename:string)=>new Uint8Array(readFileSync(new URL('../fixtures/'+filename,import.meta.url)))
const signal=()=>new AbortController().signal
function field(bytes:Uint8Array,tag:number){
    const v=new DataView(bytes.buffer,bytes.byteOffset,bytes.byteLength),le=bytes[0]===73,ifd=v.getUint32(4,le)
    for(let i=0;i<v.getUint16(ifd,le);i++){
        const p=ifd+2+i*12
        if(v.getUint16(p,le)===tag)return {v,p,le}
    }
    throw Error('tag absent')
}
// Independent bounded fixture assembler: IFD follows strip bytes, metadata
// arrays are big- or little-endian, every strip has its own clear/EOI and
// independent row prediction. All test codes remain at 9 bits.
function smallTiff(le:boolean,samples:3|4,lzw:boolean,predictor:boolean){
    const width=5,height=3,stride=width*samples,raw=Uint8Array.from({length:stride*height},(_,i)=>(i*23+7)%256)
    const compress=(row:Uint8Array)=>{
        if(!lzw)return row
        const sequence=[256,...row,257],out=new Uint8Array(Math.ceil(sequence.length*9/8))
        let p=0
        for(const code of sequence)for(let bit=8;bit>=0;bit--){if(code&(1<<bit))out[p>>3]|=1<<(7-(p&7));++p}
        return out
    }
    const strips=Array.from({length:height},(_,y)=>{
        const row=raw.slice(y*stride,(y+1)*stride)
        if(predictor)for(let i=row.length-1;i>=samples;i--)row[i]=(row[i]-row[i-samples])&255
        return compress(row)
    })
    const offsets:number[]=[],counts=strips.map(a=>a.length)
    let pos=8
    for(const a of strips){offsets.push(pos);pos+=a.length;if(pos%2)++pos}
    const ifd=pos
    const tags:[number,3|4,number[]][]=[
        [256,3,[width]],[257,3,[height]],[258,3,Array(samples).fill(8)],[259,3,[lzw?5:1]],
        [262,3,[2]],[273,4,offsets],[277,3,[samples]],[278,3,[1]],[279,4,counts],[284,3,[1]],
    ]
    if(predictor)tags.push([317,3,[2]])
    if(samples===4)tags.push([338,3,[2]])
    pos=ifd+2+tags.length*12+4
    const data=new Uint8Array(pos+tags.reduce((total,[,t,a])=>total+(a.length*(t===3?2:4)>4?a.length*(t===3?2:4):0),0))
    const v=new DataView(data.buffer)
    data.set(le?[73,73,42,0]:[77,77,0,42]);v.setUint32(4,ifd,le)
    strips.forEach((a,i)=>data.set(a,offsets[i]))
    v.setUint16(ifd,tags.length,le)
    tags.forEach(([tag,type,values],i)=>{
        const at=ifd+2+i*12,bytes=values.length*(type===3?2:4)
        v.setUint16(at,tag,le);v.setUint16(at+2,type,le);v.setUint32(at+4,values.length,le)
        const start=bytes>4?pos:at+8
        if(bytes>4){v.setUint32(at+8,pos,le);pos+=bytes}
        values.forEach((x,j)=>type===3?v.setUint16(start+j*2,x,le):v.setUint32(start+j*4,x,le))
    })
    expect(pos).toBe(data.length)
    return {data,raw,width,height,samples}
}
describe('strict bounded single-page local TIFF',()=>{
    it('round-trips canonical RGB and unassociated RGBA without losing hidden samples',async()=>{
        for(const samples of [3,4] as const){
            const {bytes,pixels}=allocateTiff(5,4,samples,limits)
            pixels.forEach((_,i)=>pixels[i]=i*53%256)
            expect(isClassicTiff(bytes)).toBe(true);expect(sniffRasterType(bytes)).toBeUndefined()
            const info=inspectTiff(bytes,limits)
            expect(info).toMatchObject({width:5,height:4,samples,compression:1,predictor:1})
            const decoded=await decodeTiff(bytes,limits,signal())
            expect(decoded.pixels).toEqual(pixels)
            const out=await canonicalTiff(decoded,limits,signal(),performance.now()+1000)
            expect(new Uint8Array(await out.arrayBuffer())).toEqual(bytes)
        }
    })
    it('imports verified Filee alpha and RGB LZW/predictor2 plus actual 12-bit dictionary reset sample',async()=>{
        for(const [name,sha,w,h,samples,rawSha] of [
            ['filee-2.8.0-alpha.tiff','54c3d30a095f53a9f3d5be8d4f262f79852802c381a1a9a8542848c5e4db9fb1',32,4,4,'73513e52e1bb901d44c4d5f6a091ef2b3825ae27332e96e016382e5b170e7e21'],
            ['filee-2.8.0-random.tiff','552c9bd33b4d8e62cf05a1af4ce7d16d1802d493fd1255e81661bcaa5808718e',96,90,4,'3aab38934635b1eb3e5fd0a97c7701d855c8b8151c2d2c7ac312dc955beb0f73'],
            ['filee-2.8.0-rgb.tiff','198a8dd992df764aab3d56ae4c0750c65a7ceb6cc343ac9ba11de6dda439f44a',9,5,3,'4917a42d164e1ac34bf0dbb5d9223709dc11a3d6fea41f891278ffdad2f5d2b3'],
        ] as const){
            const bytes=fixture(name);expect(digest(bytes)).toBe(sha)
            expect(inspectTiff(bytes,limits)).toMatchObject({width:w,height:h,samples,compression:5,predictor:2})
            const decoded=await decodeTiff(bytes,limits,signal())
            expect(digest(decoded.pixels)).toBe(rawSha)
        }
    })
    it('decodes independent three-strip II/MM RGB/RGBA data, resetting LZW and prediction per strip/row',async()=>{
        for(const le of [true,false])for(const samples of [3,4] as const)for(const compression of [1,5])for(const predictor of [false,true]){
            if(compression===1&&predictor)continue
            const f=smallTiff(le,samples,compression===5,predictor)
            expect(inspectTiff(f.data,limits).strips).toHaveLength(3)
            expect((await decodeTiff(f.data,limits,signal())).pixels).toEqual(f.raw)
            const invalid=f.data.slice(),{v,p}=field(invalid,273),offset=v.getUint32(p+8,le)
            v.setUint32(offset+4,v.getUint32(offset,le),le)
            expect(()=>inspectTiff(invalid,limits)).toThrow('invalid')
        }
    })
    it('keeps TIFF local-only and rejects TIFF-specific settings/malformed dimensions before reading',async()=>{
        const f=fixture('filee-2.8.0-alpha.tiff')
        expect(inspectLocalImage(f)).toEqual({mime:'image/tiff',width:32,height:4})
        expect(sniffRasterType(f)).toBeUndefined()
        expect(imageBackground('image/tiff')).toBeNull()
        expect(imageBackground('image/tiff',undefined,24,3)).toBe('#ffffff')
        expect(imageBackground('image/tiff','#123456')).toBe('#123456')
        const seen=new Set<string>()
        expect(nextImageName('a.tif','image/tiff',seen)).toBe('a.tiff')
        expect(nextImageName('a.TIFF','image/tiff',seen)).toBe('a (2).tiff')
        const read=vi.fn(),fake={size:1,arrayBuffer:read} as unknown as File
        for(const [format,extra] of [['image/png',{tiffSamples:3}],['image/tiff',{tiffSamples:2}],['image/tiff',{bmpBits:32}],['image/tiff',{target:{minimumQuality:60,maximumBytes:1024}}]] as const){
            await expect(convertLocalImage(fake,format,signal(),{quality:92,maximumSide:null,...extra} as never)).rejects.toThrow('settings')
        }
        expect(read).not.toHaveBeenCalled()
    })
    it('rejects oversized output before allocation, and aborts/limits work',async()=>{
        expect(()=>validateTiffOutput(4096,1024,4,limits)).toThrow('output')
        expect(()=>validateTiffOutput(8193,1,3,limits)).toThrow('large')
        expect(()=>validateTiffOutput(0,1,3,limits)).toThrow('invalid')
        const bytes=fixture('filee-2.8.0-alpha.tiff'),c=new AbortController();c.abort()
        await expect(decodeTiff(bytes,limits,c.signal)).rejects.toMatchObject({name:'AbortError'})
        await expect(decodeTiff(bytes,limits,signal(),performance.now()-1)).rejects.toThrow('complex')
        const big=allocateTiff(1024,1024,4,limits).bytes,controller=new AbortController()
        setTimeout(()=>controller.abort(),0)
        await expect(decodeTiff(big,limits,controller.signal)).rejects.toMatchObject({name:'AbortError'})
    })
    it('rejects malformed and unsupported tags, geometry, overlaps and undocumented gaps',()=>{
        for(const [tag,offset,size,value] of [[256,8,4,0],[257,8,4,0xffffffff],[258,4,4,0xffffffff],[259,8,2,8],[262,8,2,5],[266,8,2,2],[273,8,4,8],[274,8,2,6],[277,8,2,5],[278,8,4,0],[279,8,4,1],[284,8,2,2],[338,8,2,1],[318,8,4,4],[319,2,2,4]]){
            const {bytes}=allocateTiff(4,3,4,limits),{v,p}=field(bytes,tag!)
            if(size===2)v.setUint16(p+offset!,value!,true);else v.setUint32(p+offset!,value!,true)
            expect(()=>inspectTiff(bytes,limits),String(tag)).toThrow()
        }
        const original=allocateTiff(4,3,4,limits).bytes
        for(const candidate of [original.subarray(0,-1),new Uint8Array([...original,1]),new Uint8Array([...original,0,0])]){
            expect(()=>inspectTiff(candidate,limits)).toThrow()
        }
        for(const mutate of [
            (b:Uint8Array)=>new DataView(b.buffer).setUint32(4,9,true),
            (b:Uint8Array)=>new DataView(b.buffer).setUint16(22,256,true),
            (b:Uint8Array)=>new DataView(b.buffer).setUint32(10+15*12,8,true),
            (b:Uint8Array)=>{const {v,p}=field(b,319);v.setUint16(p,34675,true)},
            (b:Uint8Array)=>{const {v,p}=field(b,318);v.setUint32(v.getUint32(p+8,true)+4,0,true)},
        ]){
            const b=original.slice();mutate(b);expect(()=>inspectTiff(b,limits)).toThrow()
        }
    })
    it('rejects corrupt LZW before returning any decoded result',async()=>{
        for(const mutate of [
            (b:Uint8Array)=>{b[8]=0},
            (b:Uint8Array)=>{b[9]=255;b[10]=255},
            (b:Uint8Array)=>{b[97]=255},
            (b:Uint8Array)=>{const {v,p}=field(b,279);v.setUint32(p+8,89,true)},
        ]){
            const b=fixture('filee-2.8.0-alpha.tiff');mutate(b)
            await expect(decodeTiff(b,limits,signal())).rejects.toThrow()
        }
    })
})
