import {ParserUpstreamRefusal, stopOnUpstreamRefusal} from '@/lib/parser-upstream-refusal';
import { NextRequest, NextResponse } from 'next/server';

import { isSafePublicHttpUrl } from '@/lib/public-url';
import { DAILYMOTION_HLS_USER_AGENT, DailymotionHlsAccessError, dailymotionHlsAccessError, fetchDailymotionHlsResource, readDailymotionHlsPlaylist, safeDailymotionTarget, selectDailymotionHlsTarget } from '@/lib/dailymotion-hls';
import type { PodcastEpisodeInfo, UnifiedParseResult, VideoQualityOption } from '@/lib/types';
import { applePodcastSource, fetchAppleEpisodePage, fetchApplePodcastLookup, isOfficialAppleEpisode, type AppleLookupItem, type ApplePodcastSource } from '@/lib/apple-podcast';

const USER_AGENT =
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36';

const JSON_HEADERS = {
    Accept: 'application/json,text/plain,*/*',
    'Accept-Language': 'en-US,en;q=0.9',
    'User-Agent': USER_AGENT,
};

const HTML_HEADERS = {
    Accept: 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
    'Accept-Language': 'en-US,en;q=0.9',
    'User-Agent': USER_AGENT,
};

type VimeoProgressive = {
    url?: string;
    quality?: string;
    width?: number;
    height?: number;
    fps?: number;
    mime?: string;
};

type VimeoConfig = {
    video?: {
        title?: string;
        duration?: number;
        thumbs?: Record<string, string>;
        thumb?: string;
        files?: { progressive?: VimeoProgressive[] };
    };
    request?: {
        files?: { progressive?: VimeoProgressive[] };
    };
};

type VimeoOEmbed = {
    title?: string;
    thumbnail_url?: string;
    duration?: number;
    html?: string;
};

type DailymotionSource = {
    type?: string;
    url?: string;
};

type DailymotionMetadata = {
    title?: string;
    duration?: number;
    posters?: Record<string, string>;
    qualities?: Record<string, DailymotionSource[]>;
};

function noStoreJson(payload: UnifiedParseResult, status = 200) {
    const response = NextResponse.json(payload, { status });
    response.headers.set('Cache-Control', 'no-store');
    response.headers.set('X-Robots-Tag', 'noindex, nofollow, noarchive');
    return response;
}

function unsupported(sourceUrl: string) {
    return noStoreJson({
        success: false,
        code: 'UNSUPPORTED_PLATFORM',
        status: 422,
        error: 'First-party parser does not handle this platform',
        url: sourceUrl,
    }, 422);
}

function upstreamFailure(sourceUrl: string, platform: string, error: unknown) {
    if (error instanceof DailymotionHlsAccessError || error instanceof ParserUpstreamRefusal) {
        return noStoreJson({
            success: false, code: error.code, status: error.status, error: error.message,
            details: { platform, parser: 'galaxy-local' }, url: sourceUrl,
        }, error.status);
    }
    const message = error instanceof Error ? error.message : String(error);
    console.warn('First-party parser failed', { platform, sourceUrl, error: message });
    return noStoreJson({
        success: false,
        code: 'UPSTREAM_ERROR',
        status: 502,
        error: message,
        details: { platform, parser: 'galaxy-local' },
        url: sourceUrl,
    }, 502);
}

function parseUrl(raw: string): URL | null {
    try {
        const url = new URL(raw);
        return isSafePublicHttpUrl(url) ? url : null;
    } catch {
        return null;
    }
}

function highestPoster(posters?: Record<string, string>): string | null {
    if (!posters) return null;
    return Object.entries(posters)
        .filter(([, value]) => typeof value === 'string' && value.length > 0)
        .sort(([a], [b]) => Number(b) - Number(a))[0]?.[1] || null;
}

function localMediaUrl(params: Record<string, string | number | undefined>): string {
    const query = new URLSearchParams();
    for (const [key, value] of Object.entries(params)) {
        if (value !== undefined && String(value).length > 0) query.set(key, String(value));
    }
    return `/api/local-media?${query.toString()}`;
}

function extractVimeoId(url: URL): string | null {
    if (!/(^|\.)vimeo\.com$/i.test(url.hostname)) return null;
    return url.pathname.match(/(?:video\/)?(\d{5,})/)?.[1] || null;
}

function extractDailymotionId(url: URL): string | null {
    const hostname = url.hostname.toLowerCase();
    if (hostname === 'dai.ly') return url.pathname.split('/').filter(Boolean)[0] || null;
    if (hostname !== 'dailymotion.com' && !hostname.endsWith('.dailymotion.com')) return null;
    return url.pathname.match(/(?:video|embed\/video)\/([a-zA-Z0-9]+)/)?.[1] || null;
}

function decodeHtml(value: string): string {
    return value
        .replace(/&amp;/g, '&')
        .replace(/&quot;/g, '"')
        .replace(/&#39;/g, "'")
        .replace(/\\u0026/gi, '&')
        .replace(/\\\//g, '/');
}

function extractBalancedJson(text: string, marker: RegExp): unknown | null {
    const match = marker.exec(text);
    if (!match) return null;
    const start = text.indexOf('{', match.index + match[0].length);
    if (start < 0) return null;

    let depth = 0;
    let inString = false;
    let escaped = false;
    for (let index = start; index < text.length; index += 1) {
        const char = text[index];
        if (inString) {
            if (escaped) escaped = false;
            else if (char === '\\') escaped = true;
            else if (char === '"') inString = false;
            continue;
        }
        if (char === '"') {
            inString = true;
            continue;
        }
        if (char === '{') depth += 1;
        else if (char === '}') {
            depth -= 1;
            if (depth === 0) {
                try {
                    return JSON.parse(text.slice(start, index + 1));
                } catch {
                    return null;
                }
            }
        }
    }
    return null;
}

async function fetchJson<T>(url: string, headers: HeadersInit = JSON_HEADERS): Promise<T> {
    const response = await fetch(url, { headers, redirect: 'follow', cache: 'no-store' });
    stopOnUpstreamRefusal(response);
    if (!response.ok) throw new Error(`Metadata request failed (${response.status})`);
    return response.json() as Promise<T>;
}

function iframeSrc(html: string | undefined): string | null {
    if (!html) return null;
    const value = html.match(/<iframe[^>]+src=["']([^"']+)["']/i)?.[1];
    return value ? decodeHtml(value) : null;
}

async function getVimeoEmbedUrl(id: string): Promise<{ url: string; oembed: VimeoOEmbed }> {
    const endpoint = new URL('https://vimeo.com/api/oembed.json');
    endpoint.searchParams.set('url', `https://vimeo.com/${id}`);
    const oembed = await fetchJson<VimeoOEmbed>(endpoint.toString(), {
        ...JSON_HEADERS,
        Referer: 'https://vimeo.com/',
    });
    const src = iframeSrc(oembed.html);
    if (!src) throw new Error('Vimeo oEmbed did not return an iframe URL');
    const embed = parseUrl(src);
    if (!embed || embed.hostname !== 'player.vimeo.com' || !embed.pathname.startsWith(`/video/${id}`)) {
        throw new Error('Vimeo oEmbed returned an unexpected iframe URL');
    }
    return { url: embed.toString(), oembed };
}

async function fetchVimeoConfig(id: string): Promise<{ config: VimeoConfig; oembed: VimeoOEmbed }> {
    const { url: embedUrl, oembed } = await getVimeoEmbedUrl(id);
    const page = await fetch(embedUrl, {
        headers: { ...HTML_HEADERS, Referer: `https://vimeo.com/${id}` },
        redirect: 'follow',
        cache: 'no-store',
    });

    stopOnUpstreamRefusal(page);
    if (page.ok) {
        const html = await page.text();
        for (const marker of [/\bplayerConfig\s*=\s*/i, /\bvimeo\.config\s*=\s*/i, /\bconfig\s*=\s*/i]) {
            const value = extractBalancedJson(html, marker);
            if (value && typeof value === 'object') return { config: value as VimeoConfig, oembed };
        }
        const configValue = html.match(/\bdata-config-url=["']([^"']+)["']/i)?.[1]
            || html.match(/["']config_url["']\s*:\s*["']([^"']+)["']/i)?.[1];
        if (configValue) {
            const config = await fetchJson<VimeoConfig>(decodeHtml(configValue), {
                ...JSON_HEADERS,
                Referer: embedUrl,
                Origin: 'https://player.vimeo.com',
            });
            return { config, oembed };
        }
    }

    const configUrl = new URL(embedUrl);
    configUrl.pathname = `${configUrl.pathname.replace(/\/$/, '')}/config`;
    const config = await fetchJson<VimeoConfig>(configUrl.toString(), {
        ...JSON_HEADERS,
        Referer: embedUrl,
        Origin: 'https://player.vimeo.com',
    });
    return { config, oembed };
}

function vimeoProgressive(config: VimeoConfig): VimeoProgressive[] {
    return (config.video?.files?.progressive || config.request?.files?.progressive || [])
        .filter((item) => typeof item.url === 'string' && item.url.length > 0)
        .sort((a, b) => (b.height || 0) - (a.height || 0));
}

async function parseVimeo(sourceUrl: string, id: string): Promise<UnifiedParseResult> {
    const { config, oembed } = await fetchVimeoConfig(id);
    const formats = vimeoProgressive(config);
    if (!formats.length) throw new Error('Vimeo did not expose a progressive media stream');

    const qualityOptions: VideoQualityOption[] = formats.map((format, index) => {
        const height = format.height || Number.parseInt(format.quality || '', 10) || undefined;
        return {
            quality: height ? String(height) : format.quality || String(index),
            label: height ? `${height}p` : format.quality,
            width: format.width,
            height,
            fps: format.fps,
            ext: format.mime?.includes('mp4') ? 'mp4' : undefined,
            downloadUrl: localMediaUrl({
                platform: 'vimeo',
                id,
                quality: height ? String(height) : format.quality || 'best',
            }),
        };
    });
    const best = qualityOptions[0]?.downloadUrl || localMediaUrl({ platform: 'vimeo', id, quality: 'best' });

    return {
        success: true,
        data: {
            title: config.video?.title || oembed.title || `Vimeo ${id}`,
            cover: highestPoster(config.video?.thumbs) || config.video?.thumb || oembed.thumbnail_url || null,
            platform: 'vimeo',
            downloadAudioUrl: null,
            downloadVideoUrl: best,
            originDownloadAudioUrl: null,
            originDownloadVideoUrl: best,
            videoAudioMode: 'muxed',
            mediaActions: { video: 'direct-download', audio: 'extract-audio' },
            qualityOptions,
            url: sourceUrl,
            duration: config.video?.duration || oembed.duration,
            kind: 'video',
        },
    };
}

function dailymotionMp4Formats(metadata: DailymotionMetadata): Array<{ quality: string; url: string }> {
    const formats: Array<{ quality: string; url: string }> = [];
    for (const [quality, sources] of Object.entries(metadata.qualities || {})) {
        if (!Array.isArray(sources)) continue;
        const source = sources.find((item) =>
            typeof item?.url === 'string'
            && item.url.length > 0
            && (item.type?.includes('mp4') || item.url.includes('.mp4'))
        );
        if (source?.url) formats.push({ quality, url: source.url });
    }
    return formats.sort((a, b) => Number.parseInt(b.quality, 10) - Number.parseInt(a.quality, 10));
}

async function parseDailymotion(sourceUrl: string, id: string, signal: AbortSignal): Promise<UnifiedParseResult> {
    const response = await fetchDailymotionHlsResource({
        id, target: new URL(`https://www.dailymotion.com/player/metadata/video/${encodeURIComponent(id)}`),
        userAgent: DAILYMOTION_HLS_USER_AGENT, signal,
    });
    if (!response.ok) {
        void response.body?.cancel().catch(() => undefined);
        throw dailymotionHlsAccessError(response.status) || new Error(`Metadata request failed (${response.status})`);
    }
    const metadata = await response.json() as DailymotionMetadata;
    const formats = dailymotionMp4Formats(metadata);
    if (formats.length) {
        const qualityOptions: VideoQualityOption[] = formats.map(({ quality }) => {
            const height = Number.parseInt(quality, 10) || undefined;
            return {
                quality,
                label: height ? `${height}p` : quality,
                height,
                ext: 'mp4',
                downloadUrl: localMediaUrl({ platform: 'dailymotion', id, quality }),
            };
        });
        const best = qualityOptions[0]?.downloadUrl || localMediaUrl({ platform: 'dailymotion', id, quality: 'best' });
        return {
            success: true,
            data: {
                title: metadata.title || `Dailymotion ${id}`,
                cover: highestPoster(metadata.posters),
                platform: 'dailymotion',
                downloadAudioUrl: null,
                downloadVideoUrl: best,
                originDownloadAudioUrl: null,
                originDownloadVideoUrl: best,
                videoAudioMode: 'muxed',
                mediaActions: { video: 'direct-download', audio: 'extract-audio' },
                qualityOptions,
                url: sourceUrl,
                duration: metadata.duration,
                kind: 'video',
            },
        };
    }

    const master = selectDailymotionHlsTarget(metadata.qualities);
    if (!master) throw new Error('Dailymotion did not expose an allowed HLS stream');
    // Metadata can refer to a manifest that the provider refuses to serve.
    // Inspect only the manifest itself, never children, media bytes or keys,
    // before advertising its HLS action.
    const playlist = await fetchDailymotionHlsResource({
        id, target: master, userAgent: DAILYMOTION_HLS_USER_AGENT, signal,
    });
    if (!playlist.ok) {
        void playlist.body?.cancel();
        const denial = dailymotionHlsAccessError(playlist.status);
        if (denial) throw denial;
        throw new Error(`Dailymotion HLS manifest returned ${playlist.status}`);
    }
    const finalTarget = safeDailymotionTarget(playlist.url || master.toString());
    if (!finalTarget) {
        void playlist.body?.cancel().catch(() => undefined);
        throw new Error('Dailymotion HLS final target is not allowed');
    }
    await readDailymotionHlsPlaylist(playlist, finalTarget);
    const relay = localMediaUrl({ platform: 'dailymotion', id, mode: 'hls' });
    return {
        success: true,
        data: {
            title: metadata.title || `Dailymotion ${id}`,
            cover: highestPoster(metadata.posters),
            platform: 'dailymotion',
            downloadAudioUrl: null,
            downloadVideoUrl: relay,
            originDownloadAudioUrl: null,
            originDownloadVideoUrl: relay,
            videoAudioMode: 'muxed',
            mediaActions: { video: 'browser-hls-download', audio: 'extract-audio' },
            url: sourceUrl,
            duration: metadata.duration,
            kind: 'video',
        },
    };
}

function toPodcastEpisode(showId: string, item: AppleLookupItem): PodcastEpisodeInfo | null {
    if (!isOfficialAppleEpisode(item, showId) || !item.trackId) return null;
    const localAudio = localMediaUrl({ platform: 'apple_podcasts', showId, episodeId: item.trackId });
    return {
        id: String(item.trackId),
        title: item.trackName || `Episode ${item.trackId}`,
        cover: item.artworkUrl600 || item.artworkUrl100 || null,
        duration: item.trackTimeMillis ? Math.round(item.trackTimeMillis / 1000) : undefined,
        releaseDate: item.releaseDate,
        downloadAudioUrl: localAudio,
        originDownloadAudioUrl: localAudio,
    };
}

async function parseApplePodcasts(
    sourceUrl: string,
    source: ApplePodcastSource,
    signal: AbortSignal,
): Promise<UnifiedParseResult> {
    const { showId, episodeId: requestedEpisodeId } = source;
    if (requestedEpisodeId) {
        const pageEpisode = await fetchAppleEpisodePage(source, { headers: HTML_HEADERS, signal });
        if (pageEpisode?.streamUrl) {
            const localAudio = localMediaUrl({
                platform: 'apple_podcasts',
                source: sourceUrl,
                episodeId: requestedEpisodeId,
            });
            return {
                success: true,
                data: {
                    title: pageEpisode.title || `Apple Podcasts ${requestedEpisodeId}`,
                    duration: pageEpisode.duration,
                    cover: pageEpisode.cover || null,
                    platform: 'apple_podcasts',
                    downloadAudioUrl: localAudio,
                    downloadVideoUrl: null,
                    originDownloadAudioUrl: pageEpisode.streamUrl,
                    originDownloadVideoUrl: null,
                    videoAudioMode: 'pure_music',
                    mediaActions: { video: 'hide', audio: 'direct-download' },
                    url: sourceUrl,
                    kind: 'audio',
                    noteType: 'audio',
                    currentEpisodeId: requestedEpisodeId,
                },
            };
        }
    }

    const lookup = await fetchApplePodcastLookup(showId, { headers: {
        Accept: 'application/json,*/*',
        'Accept-Language': 'en-US,en;q=0.9',
        'User-Agent': 'iTunes/12.13.2 (Windows; Microsoft Windows 10 x64) AppleWebKit/7606.3.2.30005.1',
    }, signal });
    const items = Array.isArray(lookup.results) ? lookup.results : [];
    const show = items.find((item) => item && !isOfficialAppleEpisode(item, showId) && (String(item.collectionId || item.trackId || '') === showId));
    const episodes = items
        .map((item) => toPodcastEpisode(showId, item))
        .filter((item): item is PodcastEpisodeInfo => Boolean(item));
    if (!episodes.length) throw new Error('Apple lookup returned no downloadable podcast episodes');

    const requestedEpisode = requestedEpisodeId
        ? episodes.find((episode) => episode.id === requestedEpisodeId)
        : null;
    if (requestedEpisode) {
        return {
            success: true,
            data: {
                title: requestedEpisode.title,
                cover: requestedEpisode.cover || show?.artworkUrl600 || show?.artworkUrl100 || null,
                platform: 'apple_podcasts',
                downloadAudioUrl: requestedEpisode.downloadAudioUrl || null,
                downloadVideoUrl: null,
                originDownloadAudioUrl: requestedEpisode.originDownloadAudioUrl || null,
                originDownloadVideoUrl: null,
                videoAudioMode: 'pure_music',
                mediaActions: { video: 'hide', audio: 'direct-download' },
                url: sourceUrl,
                duration: requestedEpisode.duration,
                kind: 'audio',
                noteType: 'audio',
                currentEpisodeId: requestedEpisode.id,
            },
        };
    }

    if (requestedEpisodeId) throw new Error('Requested Apple podcast episode not found');
    return {
        success: true,
        data: {
            title: show?.collectionName || show?.trackName || episodes[0]?.title || `Apple Podcasts ${showId}`,
            desc: show?.artistName,
            cover: show?.artworkUrl600 || show?.artworkUrl100 || episodes[0]?.cover || null,
            platform: 'apple_podcasts',
            downloadAudioUrl: null,
            downloadVideoUrl: null,
            originDownloadAudioUrl: null,
            originDownloadVideoUrl: null,
            videoAudioMode: 'not_applicable',
            mediaActions: { video: 'hide', audio: 'hide' },
            url: sourceUrl,
            kind: 'picker',
            episodes,
        },
    };
}

export async function GET(request: NextRequest) {
    const sourceUrl = request.nextUrl.searchParams.get('url')?.trim() || '';
    if (!sourceUrl) {
        return noStoreJson({ success: false, code: 'BAD_REQUEST', status: 400, error: 'Missing url parameter' }, 400);
    }

    const parsed = parseUrl(sourceUrl);
    if (!parsed) {
        return noStoreJson({ success: false, code: 'BAD_REQUEST', status: 400, error: 'Invalid source URL', url: sourceUrl }, 400);
    }

    const vimeoId = extractVimeoId(parsed);
    const dailymotionId = extractDailymotionId(parsed);
    const appleIds = applePodcastSource(parsed);

    try {
        if (vimeoId) return noStoreJson(await parseVimeo(sourceUrl, vimeoId));
        if (dailymotionId) return noStoreJson(await parseDailymotion(sourceUrl, dailymotionId, request.signal));
        if (appleIds) return noStoreJson(await parseApplePodcasts(sourceUrl, appleIds, request.signal));
        return unsupported(sourceUrl);
    } catch (error) {
        const platform = vimeoId ? 'vimeo' : dailymotionId ? 'dailymotion' : appleIds ? 'apple_podcasts' : 'unknown';
        return upstreamFailure(sourceUrl, platform, error);
    }
}
