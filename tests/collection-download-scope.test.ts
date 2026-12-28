import { describe, expect, it } from 'vitest';
import type { UnifiedParseResult } from '../src/lib/types';
import { buildPageScopedResult, buildVideoScopedResult, currentLocalCollectionSelection, localEngineScopedResult, scopedDownloadSourceUrl, scopedParsedMediaUrl } from '../src/components/downloader/collection-download-scope';

type Result = NonNullable<UnifiedParseResult['data']>;
const rootUrl = 'https://www.bilibili.com/video/BV1R143OWNED/?p=1';
const parent: Result = {
    title: 'Parent', platform: 'bili', kind: 'picker', url: rootUrl,
    downloadVideoUrl: 'https://fixture.invalid/parent.mp4', originDownloadVideoUrl: 'https://fixture.invalid/parent-origin.mp4',
    downloadAudioUrl: 'https://fixture.invalid/parent.m4a', originDownloadAudioUrl: 'https://fixture.invalid/parent-origin.m4a',
    cover: 'https://fixture.invalid/parent.png', duration: 99,
    videoAudioMode: 'muxed', directFile: {contentType:'video/mp4',extension:'mp4',sizeBytes:100},
    qualityOptions: [{quality:'1080',downloadUrl:'https://fixture.invalid/parent-quality.mp4'}],
    subtitles: [{language:'en',url:'https://fixture.invalid/parent.vtt'}],
    currentPage: 1, currentItemId: 'BV1S1OWNED12', isMultiPart: true,
    pages: [
        {page:1,cid:'p1',part:'P1',duration:3,downloadVideoUrl:'https://fixture.invalid/p1.mp4',downloadAudioUrl:'https://fixture.invalid/p1.m4a'},
        {page:2,cid:'p2',part:'P2',duration:3,downloadVideoUrl:'https://fixture.invalid/p2.mp4',downloadAudioUrl:'https://fixture.invalid/p2.m4a',videoAudioMode:'separate',qualityOptions:[{quality:'720',downloadUrl:'https://fixture.invalid/p2-quality.mp4'}],subtitles:[{language:'zh',url:'https://fixture.invalid/p2.vtt'}]},
    ],
    videos: [
        {id:'BV1S1OWNED12',title:'S1',duration:3,downloadVideoUrl:'https://fixture.invalid/s1.mp4',downloadAudioUrl:'https://fixture.invalid/s1.m4a'},
        {id:'BV1S2OWNED12',title:'S2',duration:3,downloadVideoUrl:'https://fixture.invalid/s2.mp4',downloadAudioUrl:'https://fixture.invalid/s2.m4a',cover:'https://fixture.invalid/s2.png',qualityOptions:[{quality:'480'}],subtitles:[{language:'ja'}]},
    ],
};

describe('explicit collection download identity', () => {
    it('projects only active P2 and retains same-source page batch without mutating the original collection', () => {
        const before = structuredClone(parent); const page = parent.pages![1];
        const result = buildPageScopedResult(parent,page);
        expect(result).toMatchObject({title:'P2',currentPage:2,downloadVideoUrl:page.downloadVideoUrl,originDownloadVideoUrl:page.downloadVideoUrl,downloadAudioUrl:page.downloadAudioUrl,originDownloadAudioUrl:page.downloadAudioUrl,qualityOptions:page.qualityOptions,subtitles:page.subtitles,videoAudioMode:page.videoAudioMode});
        expect(result.currentItemId).toBeUndefined(); expect(result.videos).toBeUndefined(); expect(result.directFile).toBeUndefined();
        expect(result.pages).toBe(parent.pages); expect(parent).toEqual(before);
        expect(scopedDownloadSourceUrl(result,'pages')).toBe('https://www.bilibili.com/video/BV1R143OWNED/?p=2');
    });
    it('does not fill missing selected video, audio, quality or subtitles from the parent/season', () => {
        const page = {...parent.pages![1],downloadVideoUrl:null,downloadAudioUrl:null,qualityOptions:undefined,subtitles:undefined};
        const result = buildPageScopedResult(parent,page);
        expect([result.downloadVideoUrl,result.originDownloadVideoUrl,result.downloadAudioUrl,result.originDownloadAudioUrl]).toEqual([null,null,null,null]);
        expect(result.qualityOptions).toBeUndefined(); expect(result.subtitles).toBeUndefined();
        expect(scopedDownloadSourceUrl(result,'pages')).toBe('https://www.bilibili.com/video/BV1R143OWNED/?p=2');
    });
    it('projects selected S2, removes stale page state, and resolves its exact Bilibili identity', () => {
        const before = structuredClone(parent); const video = parent.videos![1];
        const result = buildVideoScopedResult(parent,video);
        expect(result).toMatchObject({title:'S2',currentItemId:video.id,isMultiPart:false,downloadVideoUrl:video.downloadVideoUrl,downloadAudioUrl:video.downloadAudioUrl,cover:video.cover,qualityOptions:video.qualityOptions,subtitles:video.subtitles});
        expect(result.currentPage).toBeUndefined(); expect(result.pages).toBeUndefined(); expect(result.videos).toBeUndefined(); expect(result.directFile).toBeUndefined(); expect(parent).toEqual(before);
        expect(result.url).toBe(rootUrl); // unchanged preview/share identity
        expect(scopedDownloadSourceUrl(result,'season')).toBe('https://www.bilibili.com/video/BV1S2OWNED12/');
    });
    it('never guesses a source for an opaque embedded ID or a non-Bilibili page', () => {
        const generic = {...parent,platform:'generic',url:'https://fixture.invalid/article'};
        const item = {id:'opaque',title:'Embedded',downloadVideoUrl:'https://fixture.invalid/embedded.mp4'};
        const result = buildVideoScopedResult(generic,item);
        expect(result.downloadVideoUrl).toBe(item.downloadVideoUrl); expect(result.downloadAudioUrl).toBeNull(); expect(result.cover).toBeNull(); expect(result.qualityOptions).toBeUndefined(); expect(result.subtitles).toBeUndefined();
        expect(scopedDownloadSourceUrl(result,'season')).toBeNull();
        expect(scopedDownloadSourceUrl(buildVideoScopedResult(parent,item),'season')).toBeNull();
        expect(scopedDownloadSourceUrl(buildPageScopedResult(generic,generic.pages![1]),'pages')).toBeNull();
    });
    it('cannot dispatch a stale all/selected mode while the new selection reset is pending', () => {
        const old = {identity:'pages:P1',mode:'all' as const,items:[1,2]};
        expect(currentLocalCollectionSelection(old,'pages:P1',1,true)).toBe(old);
        expect(currentLocalCollectionSelection(old,'season:S2',1,false)).toEqual({identity:'season:S2',mode:'single',items:[1]});
        expect(currentLocalCollectionSelection({...old,mode:'selected'},'pages:P2',2,true)).toEqual({identity:'pages:P2',mode:'single',items:[2]});
        expect(currentLocalCollectionSelection(old,'pages:P1',1,false)).toEqual({identity:'pages:P1',mode:'single',items:[1]});
    });
    it('preserves the standalone source contract without inferring an inactive list', () => {
        const normal = {...parent,platform:'generic',url:'https://fixture.invalid/one',currentPage:undefined,currentItemId:undefined};
        expect(scopedDownloadSourceUrl(normal,'result')).toBe(normal.url);
        expect(scopedDownloadSourceUrl(parent,'result')).toBe(rootUrl);
    });
});


describe('scoped source-aware resolver and local handoff boundaries', () => {
    const page = buildPageScopedResult(parent,parent.pages![1]);
    const source = scopedDownloadSourceUrl(page,'pages')!;
    const season = buildVideoScopedResult(parent,parent.videos![1]);
    const seasonSource = scopedDownloadSourceUrl(season,'season')!;
    const generic = {...parent,platform:'generic',url:'https://fixture.invalid/article'};
    const opaque = buildVideoScopedResult(generic,{id:'opaque',title:'Embedded',downloadVideoUrl:'https://fixture.invalid/embedded.mp4'});
    const job = (url: string, type = 'video') => '/api/download?'+new URLSearchParams({url,type,quality:'best'}).toString();
    const rawProxy = (url: string, path = '/api/download') => path+'?'+new URLSearchParams({url}).toString();
    const acceptPageVideo = (value: string) => scopedParsedMediaUrl(value,source,'pages',source,'video');

    it('reuses only source-aware jobs which identify the exact selected source and matching track', () => {
        expect(acceptPageVideo(job(source))).toBe(job(source));
        expect(acceptPageVideo(job(rootUrl))).toBeNull();
        expect(acceptPageVideo(job(seasonSource))).toBeNull();
        expect(acceptPageVideo(job(source,'audio'))).toBeNull();
        expect(scopedParsedMediaUrl(job(source,'audio'),source,'pages',source,'audio')).toBe(job(source,'audio'));
        expect(scopedParsedMediaUrl(job(seasonSource),seasonSource,'season',seasonSource,'video')).toBe(job(seasonSource));
        expect(scopedParsedMediaUrl(job(rootUrl),seasonSource,'season',seasonSource,'video')).toBeNull();
    });
    it('discards ambiguous or contradictory parser job selectors before any resolver request', () => {
        expect(acceptPageVideo(job(source)+'&url='+encodeURIComponent(rootUrl))).toBeNull();
        expect(acceptPageVideo(job(source)+'&type=audio')).toBeNull();
        expect(acceptPageVideo(job(source)+'&item=1')).toBeNull();
        expect(acceptPageVideo('/api/download?type=video')).toBeNull();
        expect(acceptPageVideo(job(source)+'&formatId=123')).toBe(job(source)+'&formatId=123');
    });
    it('never resolves unknown item source jobs, while preserving direct and ordinary raw proxy media', () => {
        const direct = opaque.downloadVideoUrl!;
        expect(scopedParsedMediaUrl(job(generic.url),generic.url,'season',null,'video')).toBeNull();
        expect(scopedParsedMediaUrl(job(generic.url),generic.url,'pages',null,'video')).toBeNull();
        expect(scopedParsedMediaUrl(direct,generic.url,'season',null,'video')).toBe(direct);
        expect(scopedParsedMediaUrl(rawProxy(direct),generic.url,'pages',null,'video')).toBe(rawProxy(direct));
        expect(acceptPageVideo(rawProxy(page.downloadVideoUrl!))).toBe(rawProxy(page.downloadVideoUrl!));
        expect(acceptPageVideo(rawProxy(page.downloadVideoUrl!,'/api/proxy-media'))).toBe(rawProxy(page.downloadVideoUrl!,'/api/proxy-media'));
    });
    it('does not treat raw wrappers around source-aware jobs as direct tracks', () => {
        const nested = rawProxy('https://api.fixture.invalid'+job(rootUrl));
        expect(acceptPageVideo(nested)).toBeNull();
        expect(acceptPageVideo(rawProxy('https://api.fixture.invalid'+nested,'/api/hls-proxy'))).toBeNull();
        expect(scopedParsedMediaUrl(nested,generic.url,'season',null,'video')).toBeNull();
        expect(acceptPageVideo(rawProxy(page.downloadVideoUrl!)+'&url='+encodeURIComponent(rootUrl))).toBeNull();
    });
    it('preserves exact page batch and season handoffs but never substitutes parent for an unresolved scope', () => {
        expect(localEngineScopedResult(page,'pages',source)).toBe(page);
        expect(localEngineScopedResult(season,'season',seasonSource)).toMatchObject({url:seasonSource,pages:undefined,currentPage:undefined});
        const genericPage = buildPageScopedResult(generic,generic.pages![1]);
        expect(localEngineScopedResult(genericPage,'pages',scopedDownloadSourceUrl(genericPage,'pages')).url).toBe('');
        expect(localEngineScopedResult(opaque,'season',scopedDownloadSourceUrl(opaque,'season')).url).toBe('');
        expect(localEngineScopedResult(generic,'result',generic.url)).toBe(generic);
    });
});
