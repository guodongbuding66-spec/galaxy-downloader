import {describe,expect,it} from 'vitest'
import {inspectLocalImage,pngExifOrientation} from '../src/lib/local-image-converter'
function tiff(orientation:number,little=true){
    const bytes=new Uint8Array(26),v=new DataView(bytes.buffer)
    bytes.fill(little?0x49:0x4d,0,2);v.setUint16(2,42,little);v.setUint32(4,8,little)
    v.setUint16(8,1,little);v.setUint16(10,0x112,little);v.setUint16(12,3,little);v.setUint32(14,1,little);v.setUint16(18,orientation,little)
    return bytes
}
function png(...profiles:Uint8Array[]){
    const sig=Uint8Array.of(137,80,78,71,13,10,26,10)
    const ihdr=new Uint8Array(13),v=new DataView(ihdr.buffer)
    v.setUint32(0,3);v.setUint32(4,2);ihdr[8]=8;ihdr[9]=6
    function chunk(name:string,bytes:Uint8Array){
        const out=new Uint8Array(bytes.length+12),view=new DataView(out.buffer)
        view.setUint32(0,bytes.length);out.set(new TextEncoder().encode(name),4);out.set(bytes,8)
        let crc=0xffffffff
        for(const b of out.subarray(4,-4)){crc^=b;for(let i=0;i<8;i++)crc=(crc>>>1)^(crc&1?0xedb88320:0)}
        view.setUint32(out.length-4,(crc^0xffffffff)>>>0)
        return out
    }
    // Envelope-only synthetic IDAT; real compressed raster tested in Chromium.
    return Uint8Array.from([sig,chunk('IHDR',ihdr),...profiles.map(profile=>chunk('eXIf',profile)),chunk('IDAT',Uint8Array.of(1)),chunk('IEND',new Uint8Array())].flatMap(a=>[...a]))
}

describe('PNG EXIF orientation preflight',()=>{
    it('only authorizes a dimension swap for valid orientations 5–8 in either TIFF byte order',()=>{
        for(const little of [true,false])for(let n=0;n<=9;n++){
            expect(pngExifOrientation(tiff(n,little))).toBe(n>=1&&n<=8?n:undefined)
            const info=inspectLocalImage(png(tiff(n,little)))
            expect('pngExif' in info && info.pngExif?.orientation).toBe(n>=1&&n<=8?n:1)
        }
        expect(inspectLocalImage(png())).toEqual({mime:'image/png',width:3,height:2})
    })
    it('does not authorize swaps from malformed profile lengths, offsets, identifiers, type or count',()=>{
        const base=tiff(6)
        for(const bytes of [base.slice(0,25),base.slice(0,8),new Uint8Array(26)])expect(pngExifOrientation(bytes)).toBeUndefined()
        for(const [offset,value,width] of [[2,43,2],[4,1,4],[4,0xffffffff,4],[8,65535,2],[12,4,2],[14,2,4]]){
            const bytes=base.slice(),v=new DataView(bytes.buffer)
            if(width===2)v.setUint16(offset,value,true)
            else v.setUint32(offset,value,true)
            expect(pngExifOrientation(bytes)).toBeUndefined()
            expect(inspectLocalImage(png(bytes))).toMatchObject({mime:'image/png',width:3,height:2,pngExif:{start:33,end:71,orientation:1}})
        }
    })
    it('rejects odd or malformed IFD chains without rejecting a valid following table',()=>{
        const base=tiff(6),odd=new Uint8Array(27)
        odd.set(base.subarray(0,8));odd.set(base.subarray(8),9);new DataView(odd.buffer).setUint32(4,9,true)
        expect(pngExifOrientation(odd)).toBeUndefined()
        for(const next of [1,7,8,9,10,24,0xffffffff]){
            const bytes=base.slice();new DataView(bytes.buffer).setUint32(22,next,true)
            expect(pngExifOrientation(bytes)).toBeUndefined()
        }
        const valid=new Uint8Array(32);valid.set(base);new DataView(valid.buffer).setUint32(22,26,true)
        expect(pngExifOrientation(valid)).toBe(6) // next IFD has zero tags
        new DataView(valid.buffer).setUint32(28,26,true)
        expect(pngExifOrientation(valid)).toBeUndefined()
    })
    it('rejects multiple eXIf chunks and refuses duplicated orientation tags',()=>{
        expect(()=>inspectLocalImage(png(tiff(6),tiff(1)))).toThrow('invalid')
        const a=tiff(6),two=new Uint8Array(38)
        two.set(a.subarray(0,22));two.set(a.subarray(10,22),22);new DataView(two.buffer).setUint16(8,2,true)
        expect(pngExifOrientation(two)).toBeUndefined()
    })
})
