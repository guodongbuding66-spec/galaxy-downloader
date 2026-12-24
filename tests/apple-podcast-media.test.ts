import { NextRequest } from 'next/server';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { GET as parse } from '@/app/api/local-parse/route';
import { GET as media, HEAD as mediaHead } from '@/app/api/local-media/route';
import { applePodcastSource, extractAppleEpisodeOffer } from '@/lib/apple-podcast';

const SHOW = '741316174';
const EPISODE = '1000541851917';
const SOURCE = `https://podcasts.apple.com/us/podcast/fixture/id${SHOW}?i=${EPISODE}`;
const PUBLISHER = 'https://publisher.fixture.invalid/without-file-extension';
const CDN = 'https://cdn.fixture.invalid/no-extension';
const OTHER = 'https://wrong.fixture.invalid/unrelated';
const LOOKUP = `https://itunes.apple.com/lookup?id=${SHOW}&entity=podcastEpisode&limit=200`;
const BODY = Uint8Array.from([0x49, 0x44, 0x33, 4, 0, 0, 0, 0, 0, 0, 123, 4]); // Synthetic bytes, never a playable recording.
const request = (data: Record<string, string> = {}, headers?: HeadersInit) => new NextRequest(
    'https://galaxy.fixture.invalid/api/local-media?' + new URLSearchParams({
        platform: 'apple_podcasts', source: SOURCE, episodeId: EPISODE, ...data,
    }), { headers },
);
const parseRequest = (source = SOURCE) => new NextRequest(
    'https://galaxy.fixture.invalid/api/local-parse?url=' + encodeURIComponent(source),
);
const offer = (partial: Record<string, unknown> = {}) => ({
    contentId: EPISODE, storeUrl: SOURCE, title: 'Spoken-word fixture',
    mediaType: 'audio', showOffer: { adamId: SHOW }, duration: 73, streamUrl: PUBLISHER,
    ...partial,
});
const html = (...offers: unknown[]) => new Response(
    '<script id="serialized-server-data" type="application/json">' + JSON.stringify(offers) + '</script>',
    { headers: { 'Content-Type': 'text/html' } },
);
function audio(type = 'audio/mpeg', status = 200, headers: HeadersInit = {}, bytes = BODY) {
    const responseHeaders = new Headers({ 'Content-Type': type, 'Content-Length': String(bytes.length) });
    new Headers(headers).forEach((value, key) => responseHeaders.set(key, value));
    return new Response(bytes, { status, headers: responseHeaders });
}
function mockFetch(factory: (url: string, init?: RequestInit) => Response | Promise<Response>) {
    const spy = vi.fn((url: RequestInfo | URL, init?: RequestInit) => factory(String(url), init));
    vi.stubGlobal('fetch', spy);
    return spy;
}
const calls = (spy: ReturnType<typeof mockFetch>) => spy.mock.calls.map(([url]) => String(url));
const redirect = (location: string) => new Response(null, { status: 302, headers: { location } });
const lookup = (...results: unknown[]) => Response.json({ results });
const item = (partial: Record<string, unknown> = {}) => ({
    wrapperType: 'podcastEpisode', kind: 'podcast-episode', trackId: Number(EPISODE), collectionId: Number(SHOW),
    trackName: 'Lookup speech fixture', episodeUrl: PUBLISHER, ...partial,
});
afterEach(() => vi.unstubAllGlobals());

describe('Apple podcast parsing and download share the exact episode identity', () => {
    it('ignores an unrelated first stream, wrong episode, wrong show, and video; passes exact metadata and downloads redirected bytes', async () => {
        const spy = mockFetch((url, init) => {
            expect(init?.redirect).toBe('manual');
            expect(init?.credentials).toBe('omit');
            if (url === SOURCE) return html(
                { streamUrl: OTHER },
                offer({ contentId: '1000541851918', streamUrl: OTHER }),
                offer({ showOffer: { adamId: '741316175' }, streamUrl: OTHER }),
                offer({ mediaType: 'video', streamUrl: OTHER }),
                offer(),
            );
            if (url === PUBLISHER) return redirect(CDN);
            if (url === CDN) return audio();
            throw new Error('Unexpected mock URL: ' + url);
        });
        const parsed = await parse(parseRequest());
        expect(parsed.status).toBe(200);
        const payload = await parsed.json();
        expect(payload).toMatchObject({ success: true, data: {
            title: 'Spoken-word fixture', duration: 73, currentEpisodeId: EPISODE, originDownloadAudioUrl: PUBLISHER,
        }});
        const response = await media(new NextRequest('https://galaxy.fixture.invalid' + payload.data.downloadAudioUrl));
        expect(response.status).toBe(200);
        expect(response.headers.get('content-disposition')).toBe(`attachment; filename="apple-podcast-${EPISODE}.mp3"`);
        expect(response.headers.get('content-type')).toBe('audio/mpeg');
        expect(response.headers.get('content-length')).toBe(String(BODY.length));
        expect(response.headers.get('x-content-type-options')).toBe('nosniff');
        expect(new Uint8Array(await response.arrayBuffer())).toEqual(BODY);
        expect(calls(spy)).toEqual([SOURCE, SOURCE, PUBLISHER, CDN]);
    });
    it('ambiguous same-ID streams use official exact-ID lookup instead of guessing', async () => {
        const spy = mockFetch(url => {
            if (url === SOURCE) return html(offer(), offer({ streamUrl: OTHER }));
            if (url === LOOKUP) return lookup(item({ trackId: Number(EPISODE)+1, episodeUrl: OTHER }),
                item({ collectionId: Number(SHOW)+1, episodeUrl: OTHER }), item());
            if (url === PUBLISHER) return audio('audio/mp4');
            throw new Error('Unexpected mock URL: ' + url);
        });
        const response = await media(request());
        expect(response.status).toBe(200);
        expect(response.headers.get('content-disposition')).toContain('.m4a"');
        await response.arrayBuffer();
        expect(calls(spy)).toEqual([SOURCE, LOOKUP, PUBLISHER]);
    });
    it('missing exact episode is not silently replaced by another show episode', async () => {
        const spy = mockFetch(url => {
            if (url === SOURCE) return html({ streamUrl: OTHER });
            if (url === LOOKUP) return lookup(item({ trackId: Number(EPISODE)+1, episodeUrl: OTHER }));
            throw new Error('Unexpected mock URL: ' + url);
        });
        expect((await (await parse(parseRequest())).json()).success).toBe(false);
        expect((await media(request())).status).toBe(400);
        expect(calls(spy)).toEqual([SOURCE, LOOKUP, SOURCE, LOOKUP]);
    });
    it('ordinary show picker still resolves verified episodes', async () => {
        const spy = mockFetch(url => {
            expect(url).toBe(LOOKUP);
            return lookup({ wrapperType: 'track', kind: 'podcast', trackId: Number(SHOW), trackName: 'Fixture show' },
                item(), item({ collectionId: Number(SHOW)+1, episodeUrl: OTHER }));
        });
        const r = await parse(parseRequest(SOURCE.split('?')[0]));
        expect(r.status).toBe(200);
        expect(await r.json()).toMatchObject({ success: true, data: { title: 'Fixture show', kind: 'picker', episodes: [{ id: EPISODE }] }});
        expect(calls(spy)).toEqual([LOOKUP]);
    });
    it('same record must prove episode AND show; unbound streams do not match', async () => {
        const source = applePodcastSource(SOURCE)!;
        const result = await html({ streamUrl: OTHER }, offer({ storeUrl: undefined, showOffer: undefined })).text();
        expect(extractAppleEpisodeOffer(result, source)).toBeNull();
    });
});

describe('Apple metadata and publisher URLs are checked before each request', () => {
    it.each([
        { source: 'https://untrusted.fixture.invalid/page' },
        { source: SOURCE.replace('podcasts.apple.com','podcasts.apple.com.fixture.invalid') },
        { source: SOURCE.replace('https://','https://untrusted@') },
        { source: SOURCE.replace('podcasts.apple.com','podcasts.apple.com:444') },
        { source: SOURCE.replace(EPISODE, '1000541851918') },
        { source: SOURCE + '&i=' + EPISODE },
        { showId: '741316175' },
    ])('rejects mismatched or arbitrary source before any fetch: %j', async data => {
        const spy = mockFetch(() => { throw new Error('Fetch must not occur'); });
        expect((await media(request(Object.fromEntries(Object.entries(data).filter((entry): entry is [string, string] => typeof entry[1] === 'string'))))).status).toBe(400);
        expect(spy).not.toHaveBeenCalled();
    });
    it.each([OTHER, 'https://127.0.0.1/mock-only', SOURCE.replace(EPISODE,'1000541851918'),
        SOURCE.replace('https://','http://')])('refuses unsafe metadata redirect without requesting target %s', async target => {
        const spy = mockFetch(() => redirect(target));
        expect((await media(request())).status).toBe(400);
        expect(calls(spy)).toEqual([SOURCE]);
    });
    it.each(['http://127.0.0.1/mock-only','http://[::1]/mock-only','https://169.254.169.254/mock-only',
        'https://private.internal/mock-only','https://credential@cdn.fixture.invalid/x','http://cdn.fixture.invalid/x'])
    ('refuses unsafe publisher redirect before target fetch %s', async target => {
        const spy = mockFetch(url => {
            if (url === SOURCE) return html(offer());
            if (url === PUBLISHER) return redirect(target);
            throw new Error('Forbidden mock target');
        });
        expect((await media(request())).status).toBe(502);
        expect(calls(spy)).toEqual([SOURCE,PUBLISHER]);
    });
    it('rejects literal private publisher and mismatched lookup show without touching either', async () => {
        const spy = mockFetch(url => url === SOURCE
            ? html(offer({streamUrl:'https://127.0.0.1/mock-only'}))
            : lookup(item({ collectionId: Number(SHOW)+1 }), item({ episodeUrl: 'https://127.0.0.1/mock-only' })));
        expect((await media(request())).status).toBe(400);
        expect(calls(spy)).toEqual([SOURCE,LOOKUP]);
    });
    it('bounds publisher redirect loops', async () => {
        const spy = mockFetch(url => url === SOURCE ? html(offer()) : redirect(PUBLISHER));
        expect((await media(request())).status).toBe(502);
        expect(calls(spy)).toEqual([SOURCE,...Array(6).fill(PUBLISHER)]);
    });
});

describe('Apple podcast audio response contract', () => {
    it('forwards one verified range and returns exact bytes with a truthful filename', async () => {
        const spy=mockFetch((url, init) => {
            if (url === SOURCE) return html(offer());
            expect(new Headers(init?.headers).get('range')).toBe('bytes=2-5');
            expect(new Headers(init?.headers).get('if-range')).toBe('"fixture-v1"');
            return audio('audio/mpeg',206,{'Content-Range':'bytes 2-5/12'},BODY.slice(2,6));
        });
        const response=await media(request({}, {'Range':'BYTES=2-5','If-Range':'"fixture-v1"'}));
        expect(response.status).toBe(206);
        expect(response.headers.get('content-range')).toBe('bytes 2-5/12');
        expect(response.headers.get('content-length')).toBe('4');
        expect(new Uint8Array(await response.arrayBuffer())).toEqual(BODY.slice(2,6));
        expect(calls(spy)).toEqual([SOURCE,PUBLISHER]);
    });
    it.each(['bytes=1-3,6-8','bytes=-0','bytes=7-1','pixels=1-2'])('rejects invalid range without fetch %s',async range=>{
        const spy=mockFetch(()=>{throw new Error('Fetch must not occur');});
        expect((await media(request({}, {'Range':range}))).status).toBe(416);
        expect(spy).not.toHaveBeenCalled();
    });
    it.each([
        ['bytes 3-6/12','4'],['bytes 2-5/12','3'],['bytes 2-12/12','11'],['junk','4'],
    ])('rejects invalid upstream partial response %s',async (contentRange, length)=>{
        mockFetch(url=>url===SOURCE?html(offer()):audio('audio/mpeg',206,
            {'Content-Range':contentRange,'Content-Length':length},BODY.slice(2,6)));
        expect((await media(request({}, {'Range':'bytes=2-5'}))).status).toBe(502);
    });
    it('does not accept unsolicited 206',async()=>{
        mockFetch(url=>url===SOURCE?html(offer()):audio('audio/mpeg',206,{'Content-Range':'bytes 2-5/12'},BODY.slice(2,6)));
        expect((await media(request())).status).toBe(502);
    });
    it('200 full response remains valid when the server ignores Range', async () => {
        mockFetch(url=>url===SOURCE?html(offer()):audio('audio/mpeg',200,{'Content-Range':'bytes 2-5/12'}));
        const response=await media(request({}, {'Range':'bytes=2-5'}));
        expect(response.status).toBe(200);
        expect(response.headers.get('content-range')).toBeNull();
        expect(new Uint8Array(await response.arrayBuffer())).toEqual(BODY);
    });
    it('propagates a valid upstream 416 range total', async()=>{
        mockFetch(url=>url===SOURCE?html(offer()):new Response(null,{status:416,headers:{'Content-Range':'bytes */12'}}));
        const response=await media(request({}, {'Range':'bytes=24-'}));
        expect(response.status).toBe(416);
        expect(response.headers.get('content-range')).toBe('bytes */12');
    });
    it('HEAD sends actual audio type/filename/length without a body',async()=>{
        mockFetch(url=>url===SOURCE?html(offer()):audio('audio/mp4'));
        const response=await mediaHead(request());
        expect(response.status).toBe(200);
        expect(response.headers.get('content-disposition')).toContain('.m4a"');
        expect(response.headers.get('content-length')).toBe('12');
        expect(response.body).toBeNull();
    });
    it.each(['text/html','application/json','video/mp4','application/vnd.apple.mpegurl'])('rejects explicit non-audio type %s',async mime=>{
        mockFetch(url=>url===SOURCE?html(offer()):audio(mime));
        expect((await media(request())).status).toBe(415);
    });
    it.each(['0','-1','1e2','9999999999999999','8589934593'])('rejects invalid or oversized content-length %s',async length=>{
        mockFetch(url=>url===SOURCE?html(offer()):audio('audio/mpeg',200,{'Content-Length':length}));
        expect((await media(request())).status).toBe(502);
    });
    it.each(['1','15'])('truncated and excessive bodies surface a stream error, not a successful file (%s)',async length=>{
        mockFetch(url=>url===SOURCE?html(offer()):audio('audio/mpeg',200,{'Content-Length':length}));
        const response=await media(request());
        expect(response.status).toBe(200);
        await expect(response.arrayBuffer()).rejects.toThrow(/length|size/);
    });
    it('rejects incompatible content-encoding',async()=>{
        mockFetch(url=>url===SOURCE?html(offer()):audio('audio/mpeg',200,{'Content-Encoding':'gzip'}));
        expect((await media(request())).status).toBe(502);
    });
    it('cancels publisher body when client aborts',async()=>{
        const cancelled=vi.fn();
        const upstream=new ReadableStream<Uint8Array>({pull(controller){controller.enqueue(BODY);},cancel:cancelled});
        mockFetch(url=>url===SOURCE?html(offer()):new Response(upstream,{headers:{'Content-Type':'audio/mpeg'}}));
        const response=await media(request());
        const reader=response.body!.getReader();
        expect((await reader.read()).done).toBe(false);
        await reader.cancel('fixture abort');
        expect(cancelled).toHaveBeenCalledOnce();
    });
});
