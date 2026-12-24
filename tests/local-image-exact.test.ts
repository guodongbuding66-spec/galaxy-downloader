import { describe, expect, it, vi } from 'vitest'
import { convertLocalImage, exactImagePlacement, parseExactImageSize, type ExactImageLayout } from '../src/lib/local-image-converter'

function exact(width:number,height:number,mode:ExactImageLayout['mode'],allowUpscale=false):ExactImageLayout {
    return {width,height,mode,allowUpscale}
}

describe('strict output canvas bounds',()=>{
    it('requires two safe integer dimensions and caps the full output canvas',()=>{
        expect(parseExactImageSize(' 9 ', '7')).toEqual({width:9,height:7})
        expect(parseExactImageSize('4000','4000')).toEqual({width:4000,height:4000})
        expect(parseExactImageSize('8192','1')).toEqual({width:8192,height:1})
        for(const width of ['', '0', '-1','1.5','1e3','0x1','Infinity','8193','1x']) {
            expect(parseExactImageSize(width,'8')).toBeUndefined()
            expect(parseExactImageSize('8',width)).toBeUndefined()
        }
        expect(parseExactImageSize('4000','4001')).toBeUndefined()
        expect(parseExactImageSize('8192','8192')).toBeUndefined()
    })
    it('rejects conflicting, invalid and oversized target declarations before reading any source',async()=>{
        const read=vi.fn()
        const file={size:1,arrayBuffer:read} as unknown as File
        const signal=new AbortController().signal
        for(const options of [
            {maximumSide:20,quality:92,exact:exact(10,10,'contain')},
            {maximumSide:null,quality:92,exact:exact(8192,8192,'contain')},
            {maximumSide:null,quality:92,exact:exact(0,1,'cover')},
            {maximumSide:null,quality:92,exact:exact(1,NaN,'contain')},
            {maximumSide:null,quality:92,exact:{...exact(1,1,'contain'),allowUpscale:undefined as unknown as boolean}},
            {maximumSide:null,quality:92,exact:{...exact(1,1,'contain'),mode:'stretch' as 'contain'}},
        ]) await expect(convertLocalImage(file,'image/png',signal,options)).rejects.toThrow('settings')
        expect(read).not.toHaveBeenCalled()
    })
    it('does not weaken the source pixel limit',()=>{
        expect(()=>exactImagePlacement(8193,1,exact(1,1,'cover'))).toThrow('large')
        expect(()=>exactImagePlacement(4000,4001,exact(1,1,'contain'))).toThrow('large')
    })
})

describe('fit entire image',()=>{
    it('centers the full frame, biases an odd spare pixel right or bottom, and preserves aspect within a pixel',()=>{
        expect(exactImagePlacement(8,4,exact(6,6,'contain'))).toEqual({
            width:6,height:6,sx:0,sy:0,sw:8,sh:4,dx:0,dy:1,dw:6,dh:3,
        })
        expect(exactImagePlacement(4,8,exact(6,6,'contain'))).toEqual({
            width:6,height:6,sx:0,sy:0,sw:4,sh:8,dx:1,dy:0,dw:3,dh:6,
        })
        expect(exactImagePlacement(3,2,exact(8,7,'contain'))).toEqual({
            width:8,height:7,sx:0,sy:0,sw:3,sh:2,dx:2,dy:2,dw:3,dh:2,
        })
        expect(exactImagePlacement(3,2,exact(8,7,'contain',true))).toEqual({
            width:8,height:7,sx:0,sy:0,sw:3,sh:2,dx:0,dy:1,dw:8,dh:5,
        })
        expect(exactImagePlacement(8192,1,exact(1,8192,'contain'))).toMatchObject({dw:1,dh:1,dx:0,dy:4095})
    })
    it('never upscales by default, rounds bounded content to whole pixels, and never crops in contain mode',()=>{
        for(const [sw,sh] of [[1,1],[1,8192],[8192,1],[4000,4000],[321,777],[73,91],[8,5],[7,8]])
            for(const [width,height] of [[1,1],[3,9],[7,8],[25,8],[500,1200],[4000,4000],[1,8192]]) {
                for(const allow of [false,true]){
                    const p=exactImagePlacement(sw,sh,exact(width,height,'contain',allow))
                    expect(p).toMatchObject({width,height,sx:0,sy:0,sw,sh})
                    expect(p.dw>=1&&p.dw<=width&&p.dh>=1&&p.dh<=height).toBe(true)
                    expect(Number.isInteger(p.dx)&&Number.isInteger(p.dy)&&Number.isInteger(p.dw)&&Number.isInteger(p.dh)).toBe(true)
                    expect(width-p.dw-p.dx-p.dx).toBeLessThanOrEqual(1)
                    expect(height-p.dh-p.dy-p.dy).toBeLessThanOrEqual(1)
                    if(!allow)expect(p.dw<=sw&&p.dh<=sh).toBe(true)
                    const ratio=Math.min(width/sw,height/sh,allow?Infinity:1)
                    expect(Math.abs(p.dw-sw*ratio)).toBeLessThan(1)
                    expect(Math.abs(p.dh-sh*ratio)).toBeLessThan(1)
                }
            }
    })
})

describe('crop to fill',()=>{
    it('uses a centered source crop with exact destination dimensions and no intermediate oversized canvas',()=>{
        expect(exactImagePlacement(9,3,exact(3,3,'cover'))).toEqual({
            width:3,height:3,sx:3,sy:0,sw:3,sh:3,dx:0,dy:0,dw:3,dh:3,
        })
        expect(exactImagePlacement(3,9,exact(3,3,'cover'))).toEqual({
            width:3,height:3,sx:0,sy:3,sw:3,sh:3,dx:0,dy:0,dw:3,dh:3,
        })
        expect(exactImagePlacement(8192,1,exact(1,8192,'cover',true))).toMatchObject({
            width:1,height:8192,sw:1/8192,sh:1,dx:0,dy:0,dw:1,dh:8192,
        })
        expect(exactImagePlacement(4,2,exact(2,1,'cover'))).toMatchObject({sx:0,sy:0,sw:4,sh:2})
    })
    it('rejects cover that needs enlargement by default even if only one source dimension is short',()=>{
        for(const [sw,sh] of [[2,3],[3,2],[2,2],[2,8192],[8192,2]]) {
            expect(()=>exactImagePlacement(sw,sh,exact(3,3,'cover'))).toThrow('coverTooSmall')
            expect(exactImagePlacement(sw,sh,exact(3,3,'cover',true))).toMatchObject({dx:0,dy:0,dw:3,dh:3})
        }
    })
    it('preserves geometric scale and symmetric crop in both directions, including noninteger crops',()=>{
        for(const [sw,sh] of [[1,8192],[8192,1],[321,777],[73,91],[8,5],[7,8]])
            for(const [width,height] of [[1,1],[3,9],[7,8],[25,8],[500,1200],[4000,4000],[1,8192]]) {
                const p=exactImagePlacement(sw,sh,exact(width,height,'cover',true))
                expect(p).toMatchObject({width,height,dx:0,dy:0,dw:width,dh:height})
                expect(p.sw>0&&p.sw<=sw&&p.sh>0&&p.sh<=sh).toBe(true)
                expect(2*p.sx+p.sw).toBeCloseTo(sw,8)
                expect(2*p.sy+p.sh).toBeCloseTo(sh,8)
                expect(p.sw/p.sh).toBeCloseTo(width/height,8)
                expect(p.sw===sw||p.sh===sh).toBe(true)
            }
    })
})
