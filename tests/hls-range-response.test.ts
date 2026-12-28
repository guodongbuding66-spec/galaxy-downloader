import { describe, expect, it } from 'vitest'
import { parseHlsMediaPlaylist } from '../src/lib/hls-browser-download'
import { readHlsRange, readWholeHlsResource } from '../src/lib/hls-range-response'
import { IncompleteMediaError } from '../src/lib/whole-media-response'

const range = { start: 3, end: 5 }
const mk = (status = 206, interval: string | null = 'bytes 3-5/6', payload = [1,2,3], headers = {}) =>
    new Response(new Uint8Array(payload), { status, headers: { ...(interval === null ? {} : { 'Content-Range': interval }), ...headers } })

describe('HLS exact range', () => {
    it.each(['bytes 3-5/6','bytes 3-5/*'])('preserves exactly the requested bytes: %s',async interval => {
        expect(Array.from(await readHlsRange(mk(206,interval),range))).toEqual([1,2,3])
    })
    for (const [name, make] of Object.entries({
        'ignored HTTP 200': () => mk(200,null), 'concealed header': () => mk(206,null),
        'equal sized but different offset': () => mk(206,'bytes 0-2/6'),
        'end beyond complete size': () => mk(206,'bytes 3-5/5'),
        'bad complete size': () => mk(206,'bytes 3-5/9007199254740993'),
        'too few body bytes': () => mk(206,'bytes 3-5/6',[1,2]),
        'too many body bytes': () => mk(206,'bytes 3-5/6',[1,2,3,4]),
        'wrong declared size': () => mk(206,'bytes 3-5/6',[1,2,3],{'content-length':'2'}),
        'non-identity coding': () => mk(206,'bytes 3-5/6',[1,2,3],{'content-encoding':'gzip'}),
        'error document': () => mk(206,'bytes 3-5/6',[1,2,3],{'content-type':'text/html'}),
    })) it('rejects '+name,async()=>{ await expect(readHlsRange(make(),range)).rejects.toBeInstanceOf(IncompleteMediaError) })
    it('stops reading as soon as a chunk exceeds the promised interval', async () => {
        let cancelled = false
        const body = new ReadableStream<Uint8Array>({
            pull(controller) {controller.enqueue(Uint8Array.of(1,2))},
            cancel(){cancelled = true},
        })
        await expect(readHlsRange(new Response(body,{status:206,headers:{'Content-Range':'bytes 3-5/6'}}),range)).rejects.toThrow(IncompleteMediaError)
        expect(cancelled).toBe(true)
    })
})

describe('explicit HLS range cannot degrade to a whole-file request', () => {
    const parse = (tags: string) => parseHlsMediaPlaylist('#EXTM3U\n#EXT-X-VERSION:4\n#EXT-X-TARGETDURATION:3\n#EXTINF:3,\n'+tags+'\n#EXT-X-ENDLIST\n','https://example.invalid/playlist.m3u8')
    it.each(['0@8','4@-1','5.5@3','3@9007199254740991','3@0x8','3@null','3@@8','3@8junk','3@1e2'])('rejects invalid %s', value => {
        expect(()=>parse('#EXT-X-BYTERANGE:'+value+'\na.ts')).toThrow(IncompleteMediaError)
    })
    it.each(['"3@8junk"','"3@null"','3@8','"3@1e2"'])('rejects malformed MAP interval %s', value => {
        expect(()=>parse('#EXT-X-MAP:URI="init,one.mp4",BYTERANGE='+value+'\na.ts')).toThrow(IncompleteMediaError)
    })
    it('does not misinterpret an attribute-like string within a quoted map URI', () => {
        expect(parse('#EXT-X-MAP:URI="init,BYTERANGE=bad.mp4",BYTERANGE="3@8"\na.ts').mapByterange).toEqual({start:8,end:10})
    })
    it('keeps implicit offsets across contiguous parts of the same resource', () => {
        expect(parse('#EXT-X-BYTERANGE:3@5\na.ts\n#EXTINF:3,\n#EXT-X-BYTERANGE:3\na.ts').segments.map(s=>s.byterange))
            .toEqual([{start:5,end:7},{start:8,end:10}])
    })
})

describe('ordinary HLS bytes must be a complete unrequested-range response',()=>{
    for (const [label, init] of Object.entries<ResponseInit>({
        opaqueRange:{status:206},partial:{status:206,headers:{'content-range':'bytes 0-1/4'}},
        unknownTotal:{status:206,headers:{'content-range':'bytes 0-1/*'}},
        unexpectedRange:{status:200,headers:{'content-range':'bytes 0-1/4'}},
        encoded206:{status:206,headers:{'content-range':'bytes 0-1/2','content-encoding':'gzip'}},
        html:{status:200,headers:{'content-type':'text/html'}},
        multipart:{status:206,headers:{'content-range':'bytes 0-1/2','content-type':'multipart/byteranges'}},
    })) it('cancels '+label+' without accepting any body',async()=>{
        let cancelled=false;
        const body=new ReadableStream<Uint8Array>({cancel(){cancelled=true}});
        await expect(readWholeHlsResource(new Response(body,init))).rejects.toBeInstanceOf(IncompleteMediaError);
        expect(cancelled).toBe(true);
    });
    it('cancels a stalled read immediately when the user cancels', async()=>{
        const stop=new AbortController(); let cancelled=false;
        const body=new ReadableStream<Uint8Array>({cancel(){cancelled=true}});
        const read=readWholeHlsResource(new Response(body),stop.signal);
        stop.abort();
        await expect(read).rejects.toMatchObject({name:'AbortError'});
        expect(cancelled).toBe(true);
    });
    it('cancels on first overrun, without waiting for EOF',async()=>{
        let cancelled=false;
        const body=new ReadableStream<Uint8Array>({pull(c){c.enqueue(Uint8Array.of(9,8,7))},cancel(){cancelled=true}});
        await expect(readWholeHlsResource(new Response(body,{headers:{'content-length':'2'}}))).rejects.toBeInstanceOf(IncompleteMediaError);
        expect(cancelled).toBe(true);
    });
    it('rejects empty and short whole payloads',async()=>{
        await expect(readWholeHlsResource(new Response(null))).rejects.toBeInstanceOf(IncompleteMediaError);
        await expect(readWholeHlsResource(new Response(Uint8Array.of(1),{headers:{'content-length':'2'}}))).rejects.toBeInstanceOf(IncompleteMediaError);
    });
    it('preserves full-entity 206 and unknown-length HTTP 200 bytes',async()=>{
        for(const r of [new Response(Uint8Array.of(9,8),{status:206,headers:{'content-range':'bytes 0-1/2'}}),new Response(Uint8Array.of(9,8))]){
            expect([...await readWholeHlsResource(r)]).toEqual([9,8]);
        }
    });
});
