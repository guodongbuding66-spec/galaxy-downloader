import { afterEach, describe, expect, it, vi } from 'vitest';

const SOURCE = 'https://www.bilibili.com/video/BV1R144OWNED/?p=1';
const P2 = 'https://www.bilibili.com/video/BV1R144OWNED/?p=2';
const S2 = 'https://www.bilibili.com/video/BV1S2OWNED12/';
const GENERIC = 'https://owned.invalid/article';
const PRIMARY = 'https://backend.owned.invalid';
const CONTAINER = 'https://container.owned.invalid';
const VIDEO = 'https://cdn.owned.invalid/p2.mp4';
const AUDIO = 'https://cdn.owned.invalid/p2.m4a';
const PAGE_ROW = {url:SOURCE, platform:'bili', currentPage:2, currentItemId:'BV1S1OWNED12'};
const SEASON_ROW = {url:SOURCE, platform:'bili', currentPage:1, currentItemId:'BV1S2OWNED12'};
const job = (url: string, type = 'video', endpoint = PRIMARY, quality = '720', formatId = '137') =>
    endpoint+'/api/download?'+new URLSearchParams({url,type,quality,formatId}).toString();
const proxy = (url: string, endpoint = PRIMARY, path = '/api/download') =>
    endpoint+path+'?'+new URLSearchParams({url}).toString();

afterEach(() => {
    vi.unstubAllEnvs();
    vi.resetModules();
});

async function load(container = '') {
    vi.stubEnv('NODE_ENV','production');
    vi.stubEnv('NEXT_PUBLIC_API_BASE_URL',PRIMARY);
    vi.stubEnv('NEXT_PUBLIC_CONTAINER_API_BASE_URL',container);
    vi.resetModules();
    const { scopedRowDownloadUrl } = await import('../src/components/downloader/collection-download-scope');
    const { getProxiedDownloadUrl } = await import('../src/lib/utils');
    return { scopedRowDownloadUrl, getProxiedDownloadUrl };
}

describe('clicked collection row source and track', () => {
    it('repairs a stale page job from its own row, never the selected season or previous page', async () => {
        const { scopedRowDownloadUrl, getProxiedDownloadUrl } = await load();
        const result=scopedRowDownloadUrl(job(SOURCE),PAGE_ROW,'pages','video');
        expect(result).toBe(PRIMARY+'/api/download?'+new URLSearchParams({url:P2,type:'video',quality:'best'}).toString());
        expect(getProxiedDownloadUrl(result!)).toBe(result);
        const audio=scopedRowDownloadUrl(job(SOURCE,'video'),PAGE_ROW,'pages','audio');
        expect(audio).toBe(PRIMARY+'/api/download?'+new URLSearchParams({url:P2,type:'audio',quality:'best'}).toString());
    });
    it('repairs a stale season job to the clicked independent item even when another page was selected', async () => {
        const { scopedRowDownloadUrl } = await load();
        expect(scopedRowDownloadUrl(job(SOURCE),SEASON_ROW,'season','video')).toBe(PRIMARY+'/api/download?'+new URLSearchParams({url:S2,type:'video',quality:'best'}).toString());
        expect(scopedRowDownloadUrl(job(P2,'audio'),SEASON_ROW,'season','audio')).toBe(PRIMARY+'/api/download?'+new URLSearchParams({url:S2,type:'audio',quality:'best'}).toString());
    });
    it('reuses valid absolute typed jobs and translates a valid relative typed job to the configured endpoint without losing selectors', async () => {
        const { scopedRowDownloadUrl, getProxiedDownloadUrl } = await load(CONTAINER);
        const exact=job(P2,'video');
        expect(scopedRowDownloadUrl(exact,PAGE_ROW,'pages','video')).toBe(exact);
        const relative=job(P2,'video','');
        expect(scopedRowDownloadUrl(relative,PAGE_ROW,'pages','video')).toBe(exact);
        const actual=new URL(getProxiedDownloadUrl(scopedRowDownloadUrl(relative,PAGE_ROW,'pages','video')!));
        expect(actual.origin).toBe(CONTAINER);
        expect(Object.fromEntries(actual.searchParams)).toEqual({url:P2,type:'video',quality:'720',formatId:'137'});
        const exactAudio=job(P2,'audio','', '128','140');
        expect(scopedRowDownloadUrl(exactAudio,PAGE_ROW,'pages','audio')).toBe(job(P2,'audio',PRIMARY,'128','140'));
    });
    it('repairs known stale typed jobs including a raw wrapper only through the exact clicked source', async () => {
        const { scopedRowDownloadUrl } = await load();
        const exact=PRIMARY+'/api/download?'+new URLSearchParams({url:P2,type:'video',quality:'best'}).toString();
        expect(scopedRowDownloadUrl(job(SOURCE) + '&url='+encodeURIComponent(P2),PAGE_ROW,'pages','video')).toBe(exact);
        expect(scopedRowDownloadUrl(job(P2,'audio'),PAGE_ROW,'pages','video')).toBe(exact);
        expect(scopedRowDownloadUrl(proxy(job(SOURCE)),PAGE_ROW,'pages','video')).toBe(exact);
        expect(scopedRowDownloadUrl(proxy(proxy(job(SOURCE),PRIMARY,'/api/hls-proxy')),PAGE_ROW,'pages','video')).toBe(exact);
    });
    it('keeps ordinary direct media and raw proxies, including direct HLS, on their existing download path', async () => {
        const { scopedRowDownloadUrl, getProxiedDownloadUrl } = await load();
        expect(scopedRowDownloadUrl(VIDEO,PAGE_ROW,'pages','video')).toBe(VIDEO);
        expect(scopedRowDownloadUrl(AUDIO,PAGE_ROW,'pages','audio')).toBe(AUDIO);
        expect(getProxiedDownloadUrl(scopedRowDownloadUrl(VIDEO,PAGE_ROW,'pages','video')!)).toBe(proxy(VIDEO));
        expect(scopedRowDownloadUrl(proxy(VIDEO),PAGE_ROW,'pages','video')).toBe(proxy(VIDEO));
        expect(scopedRowDownloadUrl(proxy(AUDIO,'','/api/proxy-media'),PAGE_ROW,'pages','audio')).toBe(proxy(AUDIO,'','/api/proxy-media'));
        const playlist='https://cdn.owned.invalid/clip.m3u8?token=owned';
        expect(scopedRowDownloadUrl(playlist,SEASON_ROW,'season','video')).toBe(playlist);
        expect(scopedRowDownloadUrl(proxy(playlist),SEASON_ROW,'season','video')).toBe(proxy(playlist));
    });
    it('blocks unknown-source jobs without dropping genuine direct tracks for opaque embedded or non-Bilibili pages', async () => {
        const { scopedRowDownloadUrl } = await load();
        const imageRow={url:GENERIC,platform:'generic',currentItemId:'owned-opaque'};
        const genericPage={url:GENERIC,platform:'generic',currentPage:2};
        for (const [row,scope] of [[imageRow,'season'],[genericPage,'pages']] as const) {
            expect(scopedRowDownloadUrl(job(GENERIC),row,scope,'video')).toBeNull();
            expect(scopedRowDownloadUrl(proxy(job(GENERIC)),row,scope,'video')).toBeNull();
            expect(scopedRowDownloadUrl(job(GENERIC,'audio'),row,scope,'audio')).toBeNull();
            expect(scopedRowDownloadUrl(VIDEO,row,scope,'video')).toBe(VIDEO);
            expect(scopedRowDownloadUrl(proxy(AUDIO),row,scope,'audio')).toBe(proxy(AUDIO));
        }
    });
    it('does not upgrade an invalid or ambiguous direct URL into any extraction job', async () => {
        const { scopedRowDownloadUrl } = await load();
        for (const invalid of ['#','', 'javascript:alert(1)','http://127.0.0.1/owned.mp4',P2,
            proxy(VIDEO)+'&url='+encodeURIComponent(AUDIO)]) {
            expect(scopedRowDownloadUrl(invalid,PAGE_ROW,'pages','video')).toBeNull();
        }
        for (const currentPage of [0,-1,2.5]) {
            expect(scopedRowDownloadUrl(job(SOURCE),{...PAGE_ROW,currentPage},'pages','video')).toBeNull();
        }
    });
    it('provides the explicit blocked-row feedback in all six supported website locales', async () => {
        const { getDictionary } = await import('../src/lib/i18n');
        const values=await Promise.all((['zh','zh-tw','en','ja','es','ru'] as const).map(async locale=>(await getDictionary(locale)).result.collectionDownloadSourceUnavailable));
        expect(values.every(value=>typeof value==='string' && value.length>10)).toBe(true);
        expect(new Set(values).size).toBe(6);
        expect(values[0]).toBe('无法确认此条目的下载来源，未发起下载。请重新解析原链接。');
    });
});
