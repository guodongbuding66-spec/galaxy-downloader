import { describe, expect, it, vi } from 'vitest'
import {
    convertLocalImage, fitLossyImageSize, IMAGE_LIMITS, MAX_TARGET_ENCODINGS,
    parseSizeTargetKiB, parseTargetMinimumQuality, type ImageConversionOptions,
} from '../src/lib/local-image-converter'

const makeBlob = (bytes:number)=>new Blob([new Uint8Array(bytes)],{type:'image/jpeg'})
const fresh = ()=>new AbortController().signal

describe('bounded JPEG/WebP size targeting',()=>{
    it('uses integer KiB (1024 bytes), strict input ranges, and null for an unset target',()=>{
        for(const text of ['', '  '])expect(parseSizeTargetKiB(text)).toBeNull()
        expect(parseSizeTargetKiB('1')).toBe(1024)
        expect(parseSizeTargetKiB(' 246 ')).toBe(246*1024)
        expect(parseSizeTargetKiB('49152')).toBe(IMAGE_LIMITS.batchBytes)
        for(const text of ['0','-1','49153','1.5','0x2','1e2','Infinity','unlimited','NaN'])expect(parseSizeTargetKiB(text)).toBeUndefined()
        for(const text of ['1','60','100'])expect(parseTargetMinimumQuality(text)).toBe(Number(text))
        for(const text of ['','0','101','-1','1.5','0x5','1e2','NaN','Infinity'])expect(parseTargetMinimumQuality(text)).toBeUndefined()
    })
    it('refuses invalid ranges, non-lossy output targets, and cap overflow before reading the source',async()=>{
        const arrayBuffer=vi.fn()
        const file={size:1,arrayBuffer} as unknown as File
        const run=(format:'image/jpeg'|'image/png'|'image/bmp',options:ImageConversionOptions)=>convertLocalImage(file,format,fresh(),options)
        const base={maximumSide:null,quality:80,target:{minimumQuality:60,maximumBytes:4096}}
        for(const format of ['image/png','image/bmp'] as const) await expect(run(format,base)).rejects.toThrow('settings')
        for(const target of [
            {minimumQuality:81,maximumBytes:4096},{minimumQuality:0,maximumBytes:4096},{minimumQuality:1.5,maximumBytes:4096},
            {minimumQuality:60,maximumBytes:0},{minimumQuality:60,maximumBytes:Infinity},{minimumQuality:60,maximumBytes:1024.5},
            {minimumQuality:60,maximumBytes:IMAGE_LIMITS.batchBytes+1},
        ])await expect(run('image/jpeg',{...base,target})).rejects.toThrow('settings')
        expect(arrayBuffer).not.toHaveBeenCalled()
    })
    it('uses the selected maximum quality exactly once when already inside the cap, including equality',async()=>{
        const encoder=vi.fn(async(q:number)=>makeBlob(q*100))
        const result=await fitLossyImageSize(encoder,80,{minimumQuality:60,maximumBytes:8000},fresh())
        expect(result).toMatchObject({quality:80,attempts:1})
        expect(result.blob.size).toBe(8000)
        expect(encoder.mock.calls).toEqual([[80]])
    })
    it('searches a monotonic encoder without exceeding the cap or quality bounds and never repeats a quality',async()=>{
        for(const qualityCap of [1,2,4,23,50,73,96,99]){
            const encoder=vi.fn(async(q:number)=>makeBlob(q*100))
            const target={minimumQuality:1,maximumBytes:qualityCap*100+25}
            const result=await fitLossyImageSize(encoder,100,target,fresh())
            expect(result.quality).toBe(qualityCap)
            expect(result.blob.size).toBeLessThanOrEqual(target.maximumBytes)
            const tested=encoder.mock.calls.map(([value])=>value)
            expect(new Set(tested).size).toBe(tested.length)
            expect(tested.every(q=>q>=1&&q<=100)).toBe(true)
            expect(result.attempts).toBe(tested.length)
            expect(tested.length).toBeLessThanOrEqual(MAX_TARGET_ENCODINGS)
        }
    })
    it('never invents or overstates quality when actual encoder sizes are not monotonic',async()=>{
        const tested:Array<[number,number]>=[]
        const encode=async(q:number)=>{
            const size=q===49?450:q*10+((q%3)*45)
            tested.push([q,size]);return makeBlob(size)
        }
        const result=await fitLossyImageSize(encode,97,{minimumQuality:22,maximumBytes:490},fresh())
        expect(result.blob.size).toBeLessThanOrEqual(490)
        expect(result.quality).toBe(Math.max(...tested.filter(([,bytes])=>bytes<=490).map(([q])=>q)))
        expect(tested.find(([q])=>q===result.quality)?.[1]).toBe(result.blob.size)
        expect(result.attempts).toBeLessThanOrEqual(MAX_TARGET_ENCODINGS)
    })
    it('explicitly reports a target miss and smallest observed bytes without ever reducing below the quality floor',async()=>{
        const encode=vi.fn(async(q:number)=>makeBlob(q*100))
        await expect(fitLossyImageSize(encode,90,{minimumQuality:60,maximumBytes:1000},fresh()))
            .rejects.toMatchObject({reason:'targetUnmet',smallestTestedBytes:6000})
        expect(encode.mock.calls).toEqual([[90],[60]])
        encode.mockClear()
        await expect(fitLossyImageSize(encode,60,{minimumQuality:60,maximumBytes:5999},fresh()))
            .rejects.toMatchObject({reason:'targetUnmet',smallestTestedBytes:6000})
        expect(encode.mock.calls).toEqual([[60]])
    })
    it('stops after an in-flight encode returns, with no further encodes or result from an aborted search',async()=>{
        const ctrl=new AbortController()
        let complete:(blob:Blob)=>void=()=>{}
        const blocked=new Promise<Blob>(resolve=>{complete=resolve})
        const encode=vi.fn(async(q:number)=>q===90?makeBlob(9000):blocked)
        const converting=fitLossyImageSize(encode,90,{minimumQuality:30,maximumBytes:4000},ctrl.signal)
        const rejection=expect(converting).rejects.toMatchObject({name:'AbortError'})
        await vi.waitFor(()=>expect(encode).toHaveBeenCalledTimes(2))
        ctrl.abort()
        complete(makeBlob(3000))
        await rejection
        expect(encode.mock.calls).toEqual([[90],[30]])
    })
    it('invalid input and already-aborted work cannot start an encoder',async()=>{
        const encode=vi.fn(async()=>makeBlob(1))
        const ctrl=new AbortController();ctrl.abort()
        await expect(fitLossyImageSize(encode,90,{minimumQuality:10,maximumBytes:0},fresh())).rejects.toThrow('settings')
        await expect(fitLossyImageSize(encode,90,{minimumQuality:10,maximumBytes:4000},ctrl.signal)).rejects.toMatchObject({name:'AbortError'})
        expect(encode).not.toHaveBeenCalled()
    })
})
