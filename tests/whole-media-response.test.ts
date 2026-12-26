import { describe, expect, it } from 'vitest'
import { wholeMediaLength, verifyWholeMediaSize, IncompleteMediaError } from '../src/lib/whole-media-response'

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
    it('does not treat compressed wire length as decoded size for a 200', () => {
        expect(wholeMediaLength(get(200,{'content-length':'5','content-encoding':'br'}))).toBeNull()
        expect(wholeMediaLength(get(200,{'content-length':'5'},'cors'))).toBeNull()
        expect(wholeMediaLength(get(200,{'content-length':'5','content-encoding':'identity'},'cors'))).toBe(5)
        expect(wholeMediaLength(get(200,{'content-length':'5'}))).toBe(5)
        expect(wholeMediaLength(get(200,{'content-type':'text/vtt'}))).toBeNull()
        expect(() => verifyWholeMediaSize(0,null)).toThrow(IncompleteMediaError)
    })
})
