import { describe, expect, it } from 'vitest'

import {
    assertHlsOutputContainer, HlsContainerError,
    buildRangeHeader,
    inferHlsOutputExtension,
    NON_STREAMING_BROWSER_MAX_SEGMENTS,
    parseHlsMediaPlaylist,
    pickBestVariant,
    shouldBlockLargeHlsDownloadWithoutStreamingSave,
} from '../src/lib/hls-browser-download.ts'

describe('hls browser download helpers', () => {
    it('picks the highest bandwidth variant from a master playlist', () => {
        const playlist = [
            '#EXTM3U',
            '#EXT-X-STREAM-INF:BANDWIDTH=800000',
            'low/index.m3u8',
            '#EXT-X-STREAM-INF:BANDWIDTH=2400000',
            'high/index.m3u8',
        ].join('\n')

        expect(pickBestVariant(playlist, 'https://example.com/master.m3u8')).toEqual({
            bandwidth: 2400000,
            url: 'https://example.com/high/index.m3u8',
        })
    })

    it('parses media playlists with map, byte-range, and implicit AES sequence IV', () => {
        const playlist = [
            '#EXTM3U',
            '#EXT-X-VERSION:6',
            '#EXT-X-TARGETDURATION:4',
            '#EXT-X-MEDIA-SEQUENCE:7',
            '#EXT-X-MAP:URI="init.mp4",BYTERANGE="1000@0"',
            '#EXT-X-KEY:METHOD=AES-128,URI="enc.key"',
            '#EXTINF:4.0,',
            'seg-000.ts',
            '#EXT-X-BYTERANGE:200@1000',
            '#EXTINF:4.0,',
            'seg-001.ts',
        ].join('\n')

        const parsed = parseHlsMediaPlaylist(playlist, 'https://example.com/video/index.m3u8')
        expect(parsed.mapUrl).toBe('https://example.com/video/init.mp4')
        expect(parsed.mapByterange).toEqual({ start: 0, end: 999 })
        expect(parsed.encrypted).toBe(true)
        expect(parsed.segments).toHaveLength(2)
        expect(parsed.segments[0]).toMatchObject({
            url: 'https://example.com/video/seg-000.ts',
            keyUrl: 'https://example.com/video/enc.key',
        })
        expect(Array.from(parsed.segments[0].iv || [])).toEqual([
            0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 7,
        ])
        expect(parsed.segments[1].byterange).toEqual({ start: 1000, end: 1199 })
    })

    it('builds a valid HTTP Range header', () => {
        expect(buildRangeHeader({ start: 100, end: 299 })).toBe('bytes=100-299')
    })

    it('plans raw TS or fragmented MP4 using the presence of an initialization map, not proxy URL extensions', () => {
        expect(inferHlsOutputExtension(null)).toBe('ts')
        expect(inferHlsOutputExtension('https://example.com/api/hls-proxy?sig=signed')).toBe('mp4')
    })
    const box = (name: string, size = 8): number[] => [0,0,0,size,...name.split('').map(c=>c.charCodeAt(0)),...Array(Math.max(0,size-8)).fill(0)]
    const ts = new Uint8Array(376)
    ts[0] = ts[188] = 0x47; ts[3] = ts[191] = 0x10
    const init = Uint8Array.from([...box('ftyp'),...box('moov')])
    const fragment = Uint8Array.from([...box('styp'),...box('moof'),...box('mdat')])
    it('accepts aligned MPEG-TS packets but rejects mismatches or shifted packets', () => {
        expect(()=>assertHlsOutputContainer(ts,'ts',false)).not.toThrow()
        const corrupt = ts.slice(); corrupt[188] = 0x46
        for(const bad of [ts.subarray(1),corrupt,init,fragment])
            expect(()=>assertHlsOutputContainer(bad,'ts',false)).toThrow(HlsContainerError)
    })
    it('requires the initialization and media boxes appropriate for fragmented MP4', () => {
        expect(()=>assertHlsOutputContainer(init,'mp4',true)).not.toThrow()
        expect(()=>assertHlsOutputContainer(fragment,'mp4',false)).not.toThrow()
        for(const bad of [ts,fragment,init.subarray(0,init.length-1)])
            expect(()=>assertHlsOutputContainer(bad,'mp4',true)).toThrow(HlsContainerError)
        for(const bad of [ts,init,fragment.subarray(0,fragment.length-1)])
            expect(()=>assertHlsOutputContainer(bad,'mp4',false)).toThrow(HlsContainerError)
    })

    it('blocks oversized downloads when the browser cannot stream directly to disk', () => {
        expect(
            shouldBlockLargeHlsDownloadWithoutStreamingSave(
                NON_STREAMING_BROWSER_MAX_SEGMENTS,
                false
            )
        ).toBe(false)

        expect(
            shouldBlockLargeHlsDownloadWithoutStreamingSave(
                NON_STREAMING_BROWSER_MAX_SEGMENTS + 1,
                false
            )
        ).toBe(true)

        expect(
            shouldBlockLargeHlsDownloadWithoutStreamingSave(
                NON_STREAMING_BROWSER_MAX_SEGMENTS + 500,
                true
            )
        ).toBe(false)
    })
})

describe('audio belongs to the selected HLS variant',()=>{
    const base='https://owned.example.invalid/tree/master.m3u8';
    const AUDIO=(group:string,name:string,uri:string|undefined,yes=false)=>
        '#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="'+group+'",NAME="'+name+'",DEFAULT='+(yes?'YES':'NO')+',AUTOSELECT=YES'+(uri===undefined?'':',URI="'+uri+'"');
    const best=(group:string[])=>pickBestVariant([
        '#EXTM3U','#EXT-X-VERSION:3',AUDIO('low','Other','ignore.m3u8',true),...group,
        '#EXT-X-STREAM-INF:BANDWIDTH=1000,AUDIO="low"','low.m3u8',
        '#EXT-X-STREAM-INF:BANDWIDTH=2000,AUDIO="high"','best.m3u8',
    ].join('\n'),base);
    it('keeps the default and resolves it relative to the declaring master, not the video child',()=>{
        expect(best([AUDIO('high','Alt','other.m3u8'),AUDIO('high','Default','lang/default.m3u8',true)])?.audio)
            .toEqual({kind:'external',url:'https://owned.example.invalid/tree/lang/default.m3u8'});
    });
    it('retains an in-band default without fetching unrelated alternatives',()=>{
        expect(best([AUDIO('high','Embedded',undefined,true),AUDIO('high','Alternate','else.m3u8')])?.audio).toEqual({kind:'in-band'});
    });
    it('supports the single unlabelled default alternative but never guesses amongst two nondefaults',()=>{
        expect(best([AUDIO('high','Only','only.m3u8')])?.audio).toEqual({kind:'external',url:'https://owned.example.invalid/tree/only.m3u8'});
        expect(best([AUDIO('high','One','a.m3u8'),AUDIO('high','Two','b.m3u8')])?.audio).toEqual({kind:'undetermined'});
    });
});
it('an unresolved explicit audio group is not silently treated as no audio; other variants and quoted commas do not count',()=>{
    const pref='#EXTM3U\n#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="low",NAME="low",URI="a.m3u8"\n';
    const low='#EXT-X-STREAM-INF:BANDWIDTH=1,AUDIO="low"\nlow.m3u8\n';
    const base='https://owned.example.invalid/master.m3u8';
    expect(pickBestVariant(pref+low+'#EXT-X-STREAM-INF:BANDWIDTH=2,AUDIO="missing"\nhigh.m3u8',base)?.audio).toEqual({kind:'undetermined'});
    expect(pickBestVariant(pref+low+'#EXT-X-STREAM-INF:BANDWIDTH=2,CODECS="avc1,AUDIO=foo"\nhigh.m3u8',base)?.audio).toBeUndefined();
});
