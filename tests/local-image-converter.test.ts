import {describe, expect, it} from 'vitest'
import {allocateBmp24, checkBatch, IMAGE_LIMITS, inspectBmp24, inspectLocalImage, nextImageName, parseMaximumSide, scaledImageSize} from '../src/lib/local-image-converter'

const jpg = Uint8Array.from([255,216,255,224,0,4,1,2,255,194,0,11,8,0,17,0,31,1,1,17,0,255,218,0,8,1,1,0,0,63,0,67,255,0,255,217])
const png = (w:number,h:number,anim=false) => {
    const u32 = (n:number)=>[n>>>24,(n>>>16)&255,(n>>>8)&255,n&255]
    const chunk = (s:string,data:number[])=>{
        const bytes=[...[...s].map(c=>c.charCodeAt(0)),...data]
        let crc=-1
        for(const b of bytes) { crc^=b; for(let bit=0;bit<8;bit++) crc=(crc>>>1)^(crc&1?0xedb88320:0) }
        return [...u32(data.length), ...bytes, ...u32(~crc)]
    }
    return Uint8Array.from([137,80,78,71,13,10,26,10,...chunk('IHDR',[...u32(w),...u32(h),8,6,0,0,0]),...(anim?chunk('acTL',[0,0,0,2,0,0,0,0]):[]),...chunk('IDAT',[1]),...chunk('IEND',[])])
}
const webp = (tag:string, data:number[]) => {
    const enc = (s:string)=>[...s].map(c=>c.charCodeAt(0))
    const pad = data.length%2
    return Uint8Array.from([...enc('RIFF'),12+data.length+pad,0,0,0,...enc('WEBP'+tag),data.length,0,0,0,...data,...(pad?[0]:[])])
}
describe('local raster conversion preflight',()=>{
    it('reads PNG, baseline/progressive JPEG and both static WebP dimension headers',()=>{
        expect(inspectLocalImage(png(63,8))).toEqual({mime:'image/png',width:63,height:8})
        expect(inspectLocalImage(jpg)).toEqual({mime:'image/jpeg',width:31,height:17})
        expect(inspectLocalImage(webp('VP8L',[47,7,64,0,0]))).toEqual({mime:'image/webp',width:8,height:2})
        expect(inspectLocalImage(webp('VP8 ',[0,0,0,157,1,42,32,0,24,0]))).toEqual({mime:'image/webp',width:32,height:24})
    })
    it('refuses animation rather than silently flattening frames',()=>{
        expect(()=>inspectLocalImage(png(16,16,true))).toThrow('animated')
        expect(()=>inspectLocalImage(webp('VP8X',[2,0,0,0,0,0,0,0,0,0]))).toThrow('animated')
    })
    it('rejects corrupt, unsupported and excessive images before decode',()=>{
        expect(()=>inspectLocalImage(png(8193,1))).toThrow('large')
        expect(()=>inspectLocalImage(png(4000,4001))).toThrow('large')
        expect(()=>inspectLocalImage(png(0,5))).toThrow('invalid')
        expect(()=>inspectLocalImage(png(4,4).subarray(0,40))).toThrow('invalid')
        const corrupted = png(4,4); corrupted[corrupted.length-1]^=1
        expect(()=>inspectLocalImage(corrupted)).toThrow('invalid')
        expect(()=>inspectLocalImage(jpg.subarray(0,14))).toThrow('invalid')
        expect(()=>inspectLocalImage(jpg.subarray(0,-2))).toThrow('invalid')
        expect(()=>inspectLocalImage(webp('VP8L',[47,0]))).toThrow('invalid')
        expect(()=>inspectLocalImage(new TextEncoder().encode('This is not an image.'))).toThrow('unsupported')
        expect(()=>inspectLocalImage(new Uint8Array(IMAGE_LIMITS.fileBytes+1))).toThrow('large')
    })
    it('limits batches without truncating the selection',()=>{
        expect(()=>checkBatch([])).toThrow('batch')
        expect(()=>checkBatch(Array.from({length:9},()=>({size:1})))).toThrow('batch')
        expect(()=>checkBatch([{size:IMAGE_LIMITS.batchBytes+1}])).toThrow('batch')
        expect(()=>checkBatch([{size:IMAGE_LIMITS.batchBytes}])).not.toThrow()
    })
    it('assigns collision-free output basenames including case and Unicode equivalents',()=>{
        const names=new Set<string>()
        expect(nextImageName('a/b/photo.jpg','image/png',names)).toBe('photo.png')
        expect(nextImageName('Photo.webp','image/png',names)).toBe('Photo (2).png')
        expect(nextImageName('é.jpg','image/png',names)).toBe('é.png')
        expect(nextImageName('e\u0301.webp','image/png',names)).toBe('e\u0301 (2).png')
        expect(nextImageName('CON.jpg','image/png',names)).toBe('_CON.png')
        expect(nextImageName('x?.jpg','image/jpeg',names)).toBe('x-.jpg')
    })
})

describe('maximum long edge', () => {
    it('treats blank as unchanged and accepts only integer limits from 1 to 8192', () => {
        for (const value of ['', '  ']) expect(parseMaximumSide(value)).toBeNull()
        for (const value of ['1', '8192', ' 900 ']) expect(parseMaximumSide(value)).toBe(Number(value))
        for (const value of ['0', '8193', '-1', '1.5', '1e3', 'NaN', 'Infinity', '123x', '0x12']) expect(parseMaximumSide(value)).toBeUndefined()
    })
    it('limits the longer oriented edge without upscaling and rounds to nonzero pixel dimensions', () => {
        expect(scaledImageSize(31,17,null)).toEqual({width:31,height:17})
        expect(scaledImageSize(31,17,8192)).toEqual({width:31,height:17})
        expect(scaledImageSize(31,17,9)).toEqual({width:9,height:5})
        expect(scaledImageSize(17,31,9)).toEqual({width:5,height:9})
        expect(scaledImageSize(8192,1,1)).toEqual({width:1,height:1})
        expect(scaledImageSize(100,100,4)).toEqual({width:4,height:4})
    })
    it('rejects invalid limits and unsafe source dimensions, even with a small target', () => {
        for (const limit of [0,-1,1.5,8193,Infinity,NaN]) expect(()=>scaledImageSize(10,10,limit)).toThrow('settings')
        expect(()=>scaledImageSize(8193,1,1)).toThrow('large')
        expect(()=>scaledImageSize(4000,4001,8)).toThrow('large')
    })
})

describe('24-bit uncompressed BMP', () => {
    const fixture = (topDown=false, gap=0) => {
        // Independent 3-by-2 image: each nine-byte BGR row has three padding bytes.
        const bytes = new Uint8Array(54+gap+24)
        bytes.set([66,77])
        const view = new DataView(bytes.buffer)
        view.setUint32(2,bytes.length,true); view.setUint32(10,54+gap,true)
        view.setUint32(14,40,true); view.setInt32(18,3,true); view.setInt32(22,topDown?-2:2,true)
        view.setUint16(26,1,true); view.setUint16(28,24,true)
        view.setUint32(34,24,true)
        bytes.set([0,0,255,0,255,0,255,0,0,0,0,0, 255,255,255,255,0,255,255,255,0,0,0,0],54+gap)
        return bytes
    }
    it('accepts exact padded rows, both directions, bounded gaps, and optional image size field',()=>{
        expect(inspectBmp24(fixture())).toEqual({width:3,height:2,topDown:false,offset:54,stride:12})
        expect(inspectBmp24(fixture(true,7))).toEqual({width:3,height:2,topDown:true,offset:61,stride:12})
        const noSize=fixture(); new DataView(noSize.buffer).setUint32(34,0,true)
        expect(inspectLocalImage(noSize)).toEqual({mime:'image/bmp',width:3,height:2})
    })
    it('rejects malformed dimensions, header fields, overlapping offsets and partial/padded rows',()=>{
        for(const [offset,value] of [[2,77],[6,1],[10,53],[10,1000],[18,0],[18,0xffffffff],[22,0],[34,1]]) {
            const bytes=fixture(); new DataView(bytes.buffer).setUint32(offset,value,true)
            expect(()=>inspectLocalImage(bytes)).toThrow('invalid')
        }
        const planes=fixture(); new DataView(planes.buffer).setUint16(26,2,true)
        expect(()=>inspectLocalImage(planes)).toThrow('invalid')
        const truncated=fixture().slice(0,-1); new DataView(truncated.buffer).setUint32(2,truncated.length,true)
        expect(()=>inspectLocalImage(truncated)).toThrow('invalid')
        const extra=new Uint8Array(fixture().length+1); extra.set(fixture())
        new DataView(extra.buffer).setUint32(2,extra.length,true)
        expect(()=>inspectLocalImage(extra)).toThrow('invalid')
        const oversized=fixture(); new DataView(oversized.buffer).setInt32(18,8193,true)
        expect(()=>inspectLocalImage(oversized)).toThrow('large')
    })
    it('rejects unsupported DIB versions, palettes, depth, and compression instead of misdecoding',()=>{
        for (const [offset,value] of [[14,108],[28,32],[28,8],[30,1],[46,1]]) {
            const bytes=fixture(); const v=new DataView(bytes.buffer)
            if(offset===28) v.setUint16(offset,value,true); else v.setUint32(offset,value,true)
            expect(()=>inspectLocalImage(bytes)).toThrow('unsupported')
        }
    })
    it('allocates a canonical bottom-up BGR container including exact padding',()=>{
        const {bytes,stride}=allocateBmp24(3,2)
        const v=new DataView(bytes.buffer)
        expect(stride).toBe(12); expect(bytes.length).toBe(78)
        expect(v.getUint32(2,true)).toBe(78); expect(v.getUint32(10,true)).toBe(54)
        expect(v.getUint32(14,true)).toBe(40); expect(v.getInt32(18,true)).toBe(3)
        expect(v.getInt32(22,true)).toBe(2); expect(v.getUint16(26,true)).toBe(1)
        expect(v.getUint16(28,true)).toBe(24); expect(v.getUint32(30,true)).toBe(0)
        expect(v.getUint32(34,true)).toBe(24)
        expect(inspectBmp24(bytes)).toEqual({width:3,height:2,topDown:false,offset:54,stride:12})
        expect(bytes.subarray(54).every(n=>n===0)).toBe(true)
        expect(nextImageName('native.png','image/bmp',new Set())).toBe('native.bmp')
        expect(()=>allocateBmp24(8193,1)).toThrow('large')
    })
})

describe('GIF uses a separate full index decoder', () => {
    it('does not treat the native envelope inspector as a complete GIF validator', () => {
        const header=[71,73,70,56,57,97,1,0,1,0,128,0,0,0,0,0,255,255,255]
        const frame=[44,0,0,0,0,1,0,1,0,0,2,2,68,1,0]
        expect(()=>inspectLocalImage(Uint8Array.from([...header,...frame,59]))).toThrow('unsupported')
    })
})

describe('portable local image output names',()=>{
    it('limits UTF-8 bytes including an actual extension and duplicate suffix',()=>{
        const enc=new TextEncoder()
        const names=new Set<string>()
        for(const stem of ['货'.repeat(100),'😀'.repeat(100),'é'.repeat(100),'e\u0301'.repeat(100)]){
            for(let i=0;i<12;i++){
                const actual=nextImageName(stem+'.webp','image/png',names)
                expect(actual.endsWith('.png')).toBe(true)
                expect(enc.encode(actual).length).toBeLessThanOrEqual(255)
                expect(enc.encode(actual.normalize('NFD')).length).toBeLessThanOrEqual(255)
                expect(actual).not.toMatch(/[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/u)
            }
        }
        expect(names.size).toBe(48)
    })
})

it('avoids extended Windows device names with extension and superscript variants',()=>{
    for(const stem of ['CONIN$','conout$','COM¹','LPT²','com³','Con .extra','LPT9.txt']){
        expect(nextImageName(stem+'.webp','image/png',new Set())).toBe('_'+stem+'.png')
    }
    expect(nextImageName('COM10.webp','image/png',new Set())).toBe('COM10.png')
})
