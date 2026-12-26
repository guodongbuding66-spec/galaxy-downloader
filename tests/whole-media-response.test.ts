import { describe, expect, it } from 'vitest'
import { wholeMediaLength, verifyWholeMediaSize, IncompleteMediaError, MediaSizeLimitError, readCompleteMediaBlob } from '../src/lib/whole-media-response'

const get = (status: number, headers: Record<string,string> = {}, type: ResponseType = 'basic') => {
    const r = new Response(null, {status, headers}); Object.defineProperty(r,'type',{value:type}); return r
}
describe('whole-file GET integrity', () => {
    it.each(['bytes 0-1/3','bytes 1-2/3','bytes 0-1/*','bytes 0-9/3','bytes 0-0/0','bytes 0-9999999999999999/10000000000000000', ''])('refuses an unverified range: %s', range => {
        expect(() => wholeMediaLength(get(206,range ? {'content-range':range} : {}))).toThrow(IncompleteMediaError)
    })
    it('refuses range on a 200 and mismatched length on a 206', () => {
        expect(() => wholeMediaLength(get(200,{'content-range':'bytes 0-0/2'}))).toThrow(IncompleteMediaError)
        expect(() => wholeMediaLength(get(206,{'content-range':'bytes 0-1/2','content-length':'1'}))).toThrow(IncompleteMediaError)
    })
    it('accepts a verifiably complete 206 and verifies the observed body', () => {
        const n = wholeMediaLength(get(206,{'content-range':'bytes 0-9/10'},'cors'))
        expect(n).toBe(10); expect(() => verifyWholeMediaSize(9,n)).toThrow(IncompleteMediaError)
        expect(() => verifyWholeMediaSize(10,n)).not.toThrow()
    })
    it.each(['text/html; charset=utf-8','application/json','application/problem+json','application/xhtml+xml'])('rejects %s instead of a media file', mime => {
        expect(() => wholeMediaLength(get(200,{'content-type':mime}))).toThrow(IncompleteMediaError)
    })
    it.each([200,206])('refuses multipart/byteranges even when outer lengths look complete (%i)', status => {
        expect(() => wholeMediaLength(get(status,{'content-type':'multipart/byteranges; boundary=fixture','content-length':'10',...(status===206?{'content-range':'bytes 0-9/10'}:{})}))).toThrow(IncompleteMediaError)
    })
    it('does not treat compressed wire length as decoded size for a 200', () => {
        expect(wholeMediaLength(get(200,{'content-length':'5','content-encoding':'br'}))).toBeNull()
        expect(wholeMediaLength(get(200,{'content-length':'5'},'cors'))).toBeNull()
        expect(wholeMediaLength(get(200,{'content-length':'5','content-encoding':'identity'},'cors'))).toBe(5)
        expect(wholeMediaLength(get(200,{'content-length':'5'}))).toBe(5)
        expect(wholeMediaLength(get(200,{'content-type':'text/vtt'}))).toBeNull()
        expect(() => verifyWholeMediaSize(0,null)).toThrow(IncompleteMediaError)
    })
})

describe('bounded complete media tool reads',()=>{
    it('rejects a partial response before consuming or publishing progress', async()=>{
        const r=new Response(Uint8Array.of(1,2),{status:206,headers:{'content-range':'bytes 0-1/4','content-length':'2'}})
        const seen:number[]=[]
        await expect(readCompleteMediaBlob(r,10,undefined,n=>seen.push(n))).rejects.toBeInstanceOf(IncompleteMediaError)
        expect(seen).toEqual([])
    })
    it('accepts full 206, exact bytes, preserves MIME',async()=>{
        const r=new Response(Uint8Array.of(4,3,2,1),{status:206,headers:{'content-range':'bytes 0-3/4','content-length':'4','content-type':'video/mp2t'}})
        const b=await readCompleteMediaBlob(r,4)
        expect(b.type).toBe('video/mp2t')
        expect([...new Uint8Array(await b.arrayBuffer())]).toEqual([4,3,2,1])
    })
    it('rejects header and streaming size excess, cancels read',async()=>{
        const r=new Response(Uint8Array.of(1,2),{headers:{'content-length':'2'}})
        await expect(readCompleteMediaBlob(r,1)).rejects.toBeInstanceOf(MediaSizeLimitError)
        let cancelled=false
        const stream=new ReadableStream<Uint8Array>({start(c){c.enqueue(Uint8Array.of(1,2));c.enqueue(Uint8Array.of(3,4))},cancel(){cancelled=true}})
        await expect(readCompleteMediaBlob(new Response(stream),3)).rejects.toBeInstanceOf(MediaSizeLimitError)
        expect(cancelled).toBe(true)
    })
    it('rejects wrong length after read, empty data and cancellation',async()=>{
        await expect(readCompleteMediaBlob(new Response(Uint8Array.of(1),{headers:{'content-length':'2'}}),4)).rejects.toBeInstanceOf(IncompleteMediaError)
        await expect(readCompleteMediaBlob(new Response(new Uint8Array()),4)).rejects.toBeInstanceOf(IncompleteMediaError)
        const a=new AbortController()
        let cancelled=false
        const stream=new ReadableStream<Uint8Array>({start(c){c.enqueue(Uint8Array.of(1))},cancel(){cancelled=true}})
        await expect(readCompleteMediaBlob(new Response(stream),4,a.signal,()=>a.abort())).rejects.toMatchObject({name:'AbortError'})
        expect(cancelled).toBe(true)
    })
})
