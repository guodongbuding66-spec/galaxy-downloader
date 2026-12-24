import {describe, expect, it} from 'vitest'
import {checkBatch, IMAGE_LIMITS, inspectLocalImage, nextImageName, parseMaximumSide, scaledImageSize} from '../src/lib/local-image-converter'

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
