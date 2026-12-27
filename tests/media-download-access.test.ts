import type { FFmpeg } from '@ffmpeg/ffmpeg';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { fetchMediaResource, MediaAccessRestrictionError } from '../src/lib/media-download-access';
import { isMediaDownloadJob, parsedMediaUrl, preservesMuxedAudio, resolveSourceMediaDownloadUrl } from '../src/lib/media-download-options';
import { buildFinalMediaFfmpegArgs, relatedMediaDurationsMatch, requireMatchingRelatedMedia, RelatedMediaDurationError } from '../src/lib/final-media-export';

afterEach(() => vi.unstubAllGlobals());

describe('parsed media integrity and access boundaries', () => {
    it('retains original muxed audio unless selected video is explicitly video-only', () => {
        expect(preservesMuxedAudio('muxed')).toBe(true);
        expect(preservesMuxedAudio('muxed', { quality: '1080', acodec: 'none' })).toBe(false);
        expect(preservesMuxedAudio('separate', { quality: 'best', acodec: 'aac' })).toBe(true);
        expect(preservesMuxedAudio('separate')).toBe(false);
    });
    it('only accepts valid exact selected URLs and distinguishes source-aware jobs', () => {
        const source = 'https://www.douyin.com/video/9999999999999999999';
        const media = 'https://cdn.example.invalid/synthetic.mp4?test=1';
        expect(parsedMediaUrl(media, source)).toBe(media);
        expect(parsedMediaUrl(source, source)).toBeNull();
        expect(parsedMediaUrl('http://127.0.0.1/private', source)).toBeNull();
        expect(parsedMediaUrl('//private.local/x', source)).toBeNull();
        expect(parsedMediaUrl('/api/local-media?platform=x', source)).toBe('/api/local-media?platform=x');
        expect(isMediaDownloadJob('/api/download?url=example&type=video')).toBe(true);
        expect(isMediaDownloadJob(media)).toBe(false);
    });
    it.each([401, 403, 429])('does not re-resolve or switch backends after HTTP %s', async status => {
        const request = vi.fn(async () => new Response(null, {status}));
        vi.stubGlobal('fetch', request);
        await expect(resolveSourceMediaDownloadUrl('/api/download?url=https%3A%2F%2Fexample.invalid%2Fwatch&type=video')).rejects.toBeInstanceOf(MediaAccessRestrictionError);
        expect(request).toHaveBeenCalledTimes(1);
        request.mockClear();
        await expect(fetchMediaResource('https://cdn.example.invalid/media.mp4')).rejects.toBeInstanceOf(MediaAccessRestrictionError);
        expect(request).toHaveBeenCalledTimes(1);
    });
    it('never switches to a media proxy for an unknown network/CORS failure', async () => {
        const request = vi.fn(async () => { throw new TypeError('Failed to fetch'); });
        vi.stubGlobal('fetch', request);
        await expect(resolveSourceMediaDownloadUrl('/api/download?url=x&type=video')).rejects.toBeInstanceOf(MediaAccessRestrictionError);
        expect(request).toHaveBeenCalledTimes(1);
        request.mockClear();
        await expect(fetchMediaResource('https://cdn.example.invalid/media.mp4')).rejects.toBeInstanceOf(MediaAccessRestrictionError);
        expect(request).toHaveBeenCalledTimes(1);
    });
    it('disallows source access restriction in a 502 wrapper JSON', async () => {
        const request = vi.fn()
          .mockResolvedValueOnce(new Response(null,{status:405}))
          .mockResolvedValueOnce(Response.json({success:false,details:{upstreamStatus:403}},{status:502}));
        vi.stubGlobal('fetch', request);
        await expect(resolveSourceMediaDownloadUrl('/api/download?url=x&type=video')).rejects.toBeInstanceOf(MediaAccessRestrictionError);
        expect(request).toHaveBeenCalledTimes(2);
    });
    it('uses the exact public direct media request when available', async () => {
        const url = 'https://cdn.example.invalid/synthetic.mp4';
        const request = vi.fn(async (_url: string) => new Response(new Uint8Array([1,2,3]), { headers:{'content-type':'video/mp4'} }));
        vi.stubGlobal('fetch', request);
        const result = await fetchMediaResource(url);
        expect(request).toHaveBeenCalledTimes(1);
        expect(request.mock.calls[0][0]).toBe(url);
        expect(await result.arrayBuffer()).toEqual(new Uint8Array([1,2,3]).buffer);
    });
    it('does not shorten media or accept unverifiable or wildly different durations', () => {
        expect(buildFinalMediaFfmpegArgs({videoInput:'video.mp4',audioInput:'audio.m4a'})).not.toContain('-shortest');
        expect(relatedMediaDurationsMatch(3,3)).toBe(true);
        expect(relatedMediaDurationsMatch(3,3.05)).toBe(true);
        expect(relatedMediaDurationsMatch(3,.7)).toBe(false);
        expect(relatedMediaDurationsMatch(3,7)).toBe(false);
        expect(relatedMediaDurationsMatch(3,NaN)).toBe(false);
    });
    it('accepts full ffprobe JSON from the shipped core even when its return state is unset (-1)', async () => {
        const probe = (video?: number, audio?: number) => ({
            ffprobe: vi.fn(async () => -1),
            readFile: vi.fn()
                .mockResolvedValueOnce(JSON.stringify({streams:[{codec_type:'video',duration:video}]}))
                .mockResolvedValueOnce(JSON.stringify({streams:[{codec_type:'audio',duration:audio}]})),
            deleteFile: vi.fn(async () => true),
        }) as unknown as FFmpeg;
        await expect(requireMatchingRelatedMedia(probe(3,3), 'v.mp4', 'a.m4a')).resolves.toBe(true);
        await expect(requireMatchingRelatedMedia(probe(3,.7), 'v.mp4', 'a.m4a')).rejects.toBeInstanceOf(RelatedMediaDurationError);
        await expect(requireMatchingRelatedMedia(probe(3), 'v.mp4', 'a.m4a')).resolves.toBe(false);
    });

    it('ignores attached artwork and timed thumbnails when comparing the selected primary timelines', async () => {
        const probe = {
            ffprobe: vi.fn(async () => -1),
            readFile: vi.fn()
                .mockResolvedValueOnce(JSON.stringify({streams:[
                    {codec_type:'video',duration:'0.04',disposition:{attached_pic:1}},
                    {codec_type:'video',duration:'0.25',disposition:{timed_thumbnails:1}},
                    {codec_type:'video',duration:'2',disposition:{attached_pic:0,timed_thumbnails:0}},
                ]}))
                .mockResolvedValueOnce(JSON.stringify({streams:[
                    {codec_type:'video',duration:'0.04',disposition:{attached_pic:1}},
                    {codec_type:'audio'},
                ],format:{duration:'2'}})),
            deleteFile: vi.fn(async () => true),
        } as unknown as FFmpeg;
        await expect(requireMatchingRelatedMedia(probe, 'v.mp4', 'a.mp3')).resolves.toBe(true);
    });

    it('stops on a GET transport error after an unsupported HEAD without switching backend', async () => {
        const fetch = vi.fn().mockResolvedValueOnce(new Response(null,{status:405}))
            .mockRejectedValueOnce(new TypeError('CORS'));
        vi.stubGlobal('fetch', fetch);
        await expect(resolveSourceMediaDownloadUrl('/api/download?url=x&type=video')).rejects.toBeInstanceOf(MediaAccessRestrictionError);
        expect(fetch).toHaveBeenCalledTimes(2);
    });
    it.each([
        'http://127.0.0.1/private.mp4', 'https://user:pass@cdn.example.invalid/source.mp4',
        'file:///private', '//cdn.example.invalid/source.mp4', 'https://www.douyin.com/video/9999999999999999999#fragment',
        'https://api.example.invalid/api/download?type=video&url=https%3A%2F%2Fexample.invalid%2Fwatch',
        'https://api.example.invalid/api/download?url=http%3A%2F%2F192.168.1.1%2Ffile',
        'https://api.example.invalid/api/download?url=https%3A%2F%2Fother.example.invalid%2Fapi%2Fdownload%3Furl%3Dx',
    ])('rejects unsafe resolver URLs without issuing a request to them: %s', async url => {
        const fetch = vi.fn().mockResolvedValueOnce(new Response(null,{status:405}))
            .mockResolvedValueOnce(Response.json({success:true,url}));
        vi.stubGlobal('fetch', fetch);
        await expect(resolveSourceMediaDownloadUrl('/api/download?url=https%3A%2F%2Fwww.douyin.com%2Fvideo%2F9999999999999999999&type=video'))
            .rejects.toBeInstanceOf(MediaAccessRestrictionError);
        expect(fetch).toHaveBeenCalledTimes(2);
    });
    it('does not follow a media URL bundled with a nested access denial', async () => {
        const fetch = vi.fn().mockResolvedValueOnce(new Response(null,{status:405}))
            .mockResolvedValueOnce(Response.json({success:true,data:{success:false,code:'ACCESS_DENIED',url:'https://cdn.example.invalid/test.mp4'}}));
        vi.stubGlobal('fetch', fetch);
        await expect(resolveSourceMediaDownloadUrl('/api/download?url=x&type=video')).rejects.toBeInstanceOf(MediaAccessRestrictionError);
        expect(fetch).toHaveBeenCalledTimes(2);
    });
    it.each([
        {success:true,code:' captcha_required ',url:'https://cdn.example.invalid/test.mp4'},
        {success:true,data:{code:' too_many_requests ',url:'https://cdn.example.invalid/test.mp4'}},
        {success:true,status:403,details:{upstreamStatus:200},url:'https://cdn.example.invalid/test.mp4'},
        {success:true,data:{status:429,details:{upstreamStatus:200},url:'https://cdn.example.invalid/test.mp4'}},
    ])('stops at either explicit denial even if the envelope advertises a URL: %j', async payload => {
        const job = '/api/download?url=https%3A%2F%2Fexample.invalid%2Fwatch&type=video';
        const fetch = vi.fn().mockResolvedValueOnce(new Response(null,{status:405}))
            .mockResolvedValueOnce(Response.json(payload));
        vi.stubGlobal('fetch', fetch);
        await expect(resolveSourceMediaDownloadUrl(job)).rejects.toBeInstanceOf(MediaAccessRestrictionError);
        expect(fetch).toHaveBeenCalledTimes(2);
        expect(fetch.mock.calls.map(call => call[0])).toEqual([job, job]);
    });

});
