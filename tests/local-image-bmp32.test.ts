import {describe,expect,it,vi} from 'vitest'
import {readFileSync} from 'node:fs'
import {createHash} from 'node:crypto'
import {allocateBmp32, inspectBmp32, inspectLocalImage, convertLocalImage, imageBackground, IMAGE_LIMITS} from '../src/lib/local-image-converter'
import {BMP_DEPTH_COPY} from '../src/lib/image-bmp-depth-copy'

// Independently constructed BITMAPV5HEADER envelope (not the product allocator).
function fixture(width=3,height=2,topDown=false){
    const b=new Uint8Array(138+4*width*height),v=new DataView(b.buffer)
    b.set([66,77]);v.setUint32(2,b.length,true);v.setUint32(10,138,true)
    v.setUint32(14,124,true);v.setInt32(18,width,true);v.setInt32(22,topDown?-height:height,true)
    v.setUint16(26,1,true);v.setUint16(28,32,true);v.setUint32(30,3,true);v.setUint32(34,width*height*4,true)
    for(const [offset,mask] of [[54,0xff0000],[58,0xff00],[62,0xff],[66,0xff000000],[70,0x73524742],[122,4]])v.setUint32(offset,mask,true)
    return b
}
describe('bounded BITMAPV5HEADER 32-bit BGRA',()=>{
    it('validates explicit masks, sRGB, exact complete rows and both storage directions',()=>{
        expect(inspectBmp32(fixture())).toEqual({width:3,height:2,topDown:false,offset:138,stride:12})
        expect(inspectBmp32(fixture(3,2,true))).toEqual({width:3,height:2,topDown:true,offset:138,stride:12})
        expect(inspectLocalImage(fixture())).toEqual({mime:'image/bmp',width:3,height:2,bmp32:true})
    })
    it('admits the verified official Filee output with its standard V5 sRGB header',()=>{
        const bytes=readFileSync(new URL('../fixtures/filee-2.8.0-alpha-bmp32.bmp',import.meta.url))
        expect(createHash('sha256').update(bytes).digest('hex')).toBe('66e55930789f1e382f0c39653784d93c16d4f502894a15c58354fecead3a094e')
        expect(inspectBmp32(bytes)).toEqual({width:32,height:4,topDown:false,offset:138,stride:128})
        expect(inspectLocalImage(bytes)).toEqual({mime:'image/bmp',width:32,height:4,bmp32:true})
    })
    it('rejects invalid envelopes, non-BGRA masks, color profile references, unsupported compression, and overflow',()=>{
        const invalid=[[2,161],[6,1],[10,137],[10,139],[18,0],[18,0xffffffff],[22,0],[34,0],[34,1],[46,1],[50,1],[54,0xff],[58,0xff0000],[62,0xff0000],[66,0],[66,0xff],[70,0],[122,0xffffffff],[126,1],[130,4],[134,1]]
        for(const [offset,value] of [...invalid,[30,0],[30,6]]) {
            const bytes=fixture();new DataView(bytes.buffer).setUint32(offset,value,true)
            expect(()=>inspectLocalImage(bytes),`offset ${offset}: ${value}`).toThrow()
        }
        for(const [offset,value] of [[26,0],[26,2],[28,24]]) {
            const bytes=fixture();new DataView(bytes.buffer).setUint16(offset,value,true)
            expect(()=>inspectLocalImage(bytes)).toThrow()
        }
        for(const [offset,value] of [[18,8193],[22,-2147483648],[18,8192]]) {
            const bytes=fixture();const v=new DataView(bytes.buffer);v.setInt32(offset,value,true)
            if(offset===18&&value===8192)v.setInt32(22,8192,true)
            expect(()=>inspectLocalImage(bytes)).toThrow('large')
        }
        for(const delta of [-1,1]){
            const src=fixture(),bad=new Uint8Array(src.length+delta)
            bad.set(src.subarray(0,bad.length));new DataView(bad.buffer).setUint32(2,bad.length,true)
            expect(()=>inspectLocalImage(bad)).toThrow('invalid')
        }
    })
    it('allocates canonical V5 and refuses an output above the re-import cap before allocation',()=>{
        const {bytes,stride}=allocateBmp32(3,2)
        const independentlyMade=fixture()
        expect(bytes).toEqual(independentlyMade);expect(stride).toBe(12)
        expect(()=>allocateBmp32(8193,1)).toThrow('large')
        expect(()=>allocateBmp32(4096,1024)).toThrow('output') // 16 MiB pixels + 138-byte header
        expect(()=>allocateBmp32(4096,1023)).not.toThrow()
        expect(bytes.length).toBe(162)
    })
    it('keeps legacy defaults and rejects an invalid or misplaced depth before reading file',async()=>{
        expect(imageBackground('image/bmp')).toBe('#ffffff')
        expect(imageBackground('image/bmp',undefined,32)).toBeNull()
        expect(imageBackground('image/bmp','#204060',32)).toBe('#204060')
        const read=vi.fn(),file={size:1,arrayBuffer:read} as unknown as File
        for(const options of [{bmpBits:16},{bmpBits:32}]) {
            const format=options.bmpBits===16?'image/bmp':'image/png'
            await expect(convertLocalImage(file,format,new AbortController().signal,{quality:92,maximumSide:null,...options} as never)).rejects.toThrow('settings')
        }
        expect(read).not.toHaveBeenCalled()
        expect(Object.keys(BMP_DEPTH_COPY)).toHaveLength(6)
    })
})
