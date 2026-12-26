import {consumeUpstreamRefusal, ParserUpstreamRefusal, stopOnUpstreamRefusal} from '@/lib/parser-upstream-refusal';
import { NextRequest, NextResponse } from 'next/server';

import { DAILYMOTION_HLS_USER_AGENT, DailymotionHlsAccessError, dailymotionHlsAccessError, fetchDailymotionHlsResource, readDailymotionHlsPlaylist, safeDailymotionTarget, selectDailymotionHlsTarget, validatedDailymotionUri } from '@/lib/dailymotion-hls';
import { applePodcastSource, fetchAppleEpisodePage, fetchApplePodcastLookup, fetchApplePublisherMedia, isApplePodcastId, isOfficialAppleEpisode } from '@/lib/apple-podcast';
import { normalizeSingleByteRange, validPartialRange } from '@/lib/http-range';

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
    height?: number;
};

type VimeoConfig = {
    video?: { files?: { progressive?: VimeoProgressive[] } };
    request?: { files?: { progressive?: VimeoProgressive[] } };
};

type VimeoOEmbed = { html?: string };

type DailymotionSource = {
    type?: string;
    url?: string;
};

type DailymotionMetadata = {
    qualities?: Record<string, DailymotionSource[]>;
};

type ResolvedMedia = {
    url: string;
    referer?: string;
    origin?: string;
    filename: string;
};

function failure(message: string, status: number, code?: string) {
    const response = NextResponse.json({
        success: false,
        code: code || (status === 400 || status === 403 ? 'BAD_REQUEST' : 'UPSTREAM_ERROR'),
        status,
        error: message,
    }, { status });
    response.headers.set('Cache-Control', 'no-store');
    response.headers.set('X-Robots-Tag', 'noindex, nofollow, noarchive');
    return response;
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

function requestedQuality(request: NextRequest): string {
    return request.nextUrl.searchParams.get('quality')?.trim() || 'best';
}

function iframeSrc(html: string | undefined): string | null {
    if (!html) return null;
    const value = html.match(/<iframe[^>]+src=["']([^"']+)["']/i)?.[1];
    return value ? decodeHtml(value) : null;
}

async function getVimeoEmbedUrl(id: string): Promise<string> {
    const endpoint = new URL('https://vimeo.com/api/oembed.json');
    endpoint.searchParams.set('url', `https://vimeo.com/${id}`);
    const payload = await fetchJson<VimeoOEmbed>(endpoint.toString(), {
        ...JSON_HEADERS,
        Referer: 'https://vimeo.com/',
    });
    const src = iframeSrc(payload.html);
    if (!src) throw new Error('Vimeo oEmbed did not return an iframe URL');
    const embed = new URL(src);
    if (embed.hostname !== 'player.vimeo.com' || !embed.pathname.startsWith(`/video/${id}`)) {
        throw new Error('Unexpected Vimeo embed URL');
    }
    return embed.toString();
}

async function fetchVimeoConfig(id: string): Promise<{ config: VimeoConfig; embedUrl: string }> {
    const embedUrl = await getVimeoEmbedUrl(id);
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
            if (value && typeof value === 'object') return { config: value as VimeoConfig, embedUrl };
        }
        const configValue = html.match(/\bdata-config-url=["']([^"']+)["']/i)?.[1]
            || html.match(/["']config_url["']\s*:\s*["']([^"']+)["']/i)?.[1];
        if (configValue) {
            const config = await fetchJson<VimeoConfig>(decodeHtml(configValue), {
                ...JSON_HEADERS,
                Referer: embedUrl,
                Origin: 'https://player.vimeo.com',
            });
            return { config, embedUrl };
        }
    }

    const configUrl = new URL(embedUrl);
    configUrl.pathname = `${configUrl.pathname.replace(/\/$/, '')}/config`;
    const config = await fetchJson<VimeoConfig>(configUrl.toString(), {
        ...JSON_HEADERS,
        Referer: embedUrl,
        Origin: 'https://player.vimeo.com',
    });
    return { config, embedUrl };
}

function pickVimeoProgressive(config: VimeoConfig, quality: string): VimeoProgressive | null {
    const formats = (config.video?.files?.progressive || config.request?.files?.progressive || [])
        .filter((item) => typeof item.url === 'string' && item.url.length > 0)
        .sort((a, b) => (b.height || 0) - (a.height || 0));
    if (!formats.length) return null;
    if (quality === 'best') return formats[0];
    const height = Number.parseInt(quality, 10);
    if (Number.isFinite(height)) {
        return formats.find((item) => item.height === height)
            || formats.find((item) => (item.height || 0) <= height)
            || formats[formats.length - 1];
    }
    return formats.find((item) => item.quality === quality) || formats[0];
}

async function resolveVimeo(request: NextRequest): Promise<ResolvedMedia> {
    const id = request.nextUrl.searchParams.get('id')?.trim();
    if (!id || !/^\d{5,}$/.test(id)) throw new Error('Invalid Vimeo id');
    const { config, embedUrl } = await fetchVimeoConfig(id);
    const selected = pickVimeoProgressive(config, requestedQuality(request));
    if (!selected?.url) throw new Error('Vimeo progressive stream not available');
    return {
        url: selected.url,
        referer: embedUrl,
        origin: 'https://player.vimeo.com',
        filename: `vimeo-${id}.mp4`,
    };
}

function dailymotionMetadataUrl(id: string): string {
    const url = new URL(`https://www.dailymotion.com/player/metadata/video/${encodeURIComponent(id)}`);
    url.searchParams.set('app', 'com.dailymotion.neon');
    return url.toString();
}

async function fetchDailymotionMetadata(id: string): Promise<DailymotionMetadata> {
    const response = await fetchDailymotionHlsResource({
        id, target: new URL(dailymotionMetadataUrl(id)), userAgent: DAILYMOTION_HLS_USER_AGENT,
    });
    if (!response.ok) {
        void response.body?.cancel().catch(() => undefined);
        throw dailymotionHlsAccessError(response.status) || new Error(`Metadata request failed (${response.status})`);
    }
    return response.json() as Promise<DailymotionMetadata>;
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

function dailymotionMasterHls(metadata: DailymotionMetadata): URL | null {
    return selectDailymotionHlsTarget(metadata.qualities);
}

async function resolveDailymotion(request: NextRequest): Promise<ResolvedMedia> {
    const id = request.nextUrl.searchParams.get('id')?.trim();
    if (!id || !/^[a-zA-Z0-9]+$/.test(id)) throw new Error('Invalid Dailymotion id');
    const metadata = await fetchDailymotionMetadata(id);
    const formats = dailymotionMp4Formats(metadata);
    if (!formats.length) throw new Error('Dailymotion progressive stream not available');
    const quality = requestedQuality(request);
    const target = quality === 'best'
        ? formats[0]
        : formats.find((item) => item.quality === quality) || formats[0];
    return {
        url: target.url,
        referer: `https://www.dailymotion.com/video/${id}`,
        filename: `dailymotion-${id}.mp4`,
    };
}

function dailymotionRelayUrl(request: NextRequest, id: string, target: string): string {
    const url = new URL('/api/local-media', request.nextUrl.origin);
    url.searchParams.set('platform', 'dailymotion');
    url.searchParams.set('mode', 'hls');
    url.searchParams.set('id', id);
    url.searchParams.set('target', target);
    return `${url.pathname}?${url.searchParams.toString()}`;
}

function rewriteDailymotionUri(base: URL, raw: string, request: NextRequest, id: string): string {
    return dailymotionRelayUrl(request, id, validatedDailymotionUri(base, raw).toString());
}

function rewriteDailymotionPlaylist(text: string, base: URL, request: NextRequest, id: string): string {
    return text
        .split(/\r?\n/)
        .map((line) => {
            const trimmed = line.trim();
            if (!trimmed) return line;
            if (!trimmed.startsWith('#')) return rewriteDailymotionUri(base, trimmed, request, id);
            return line.replace(/URI="([^"]+)"/g, (_match, uri: string) =>
                `URI="${rewriteDailymotionUri(base, uri, request, id)}"`
            );
        })
        .join('\n');
}

function isHlsPlaylist(target: URL, response: Response): boolean {
    const contentType = response.headers.get('content-type')?.toLowerCase() || '';
    return target.pathname.toLowerCase().endsWith('.m3u8')
        || contentType.includes('mpegurl')
        || contentType.includes('vnd.apple.mpegurl');
}

function copyHeader(from: Headers, to: Headers, name: string) {
    const value = from.get(name);
    if (value) to.set(name, value);
}

async function handleDailymotionHls(request: NextRequest, headOnly: boolean) {
    const id = request.nextUrl.searchParams.get('id')?.trim() || '';
    if (!/^[a-zA-Z0-9]+$/.test(id)) return failure('Invalid Dailymotion id', 400);

    let target: URL | null = null;
    const requestedTarget = request.nextUrl.searchParams.get('target')?.trim();
    if (requestedTarget) {
        target = safeDailymotionTarget(requestedTarget);
        if (!target) return failure('Dailymotion relay target is not allowed', 403);
    } else {
        try {
            target = dailymotionMasterHls(await fetchDailymotionMetadata(id));
        } catch (error) {
            if (error instanceof DailymotionHlsAccessError) return failure(error.message, error.status, error.code);
            return failure(error instanceof Error ? error.message : 'Unable to resolve Dailymotion HLS', 502);
        }
        if (!target) return failure('Dailymotion HLS stream not available', 502);
    }

    let range: string | null;
    try {
        range = normalizeSingleByteRange(request.headers.get('range'));
    } catch {
        return failure('Invalid Dailymotion byte range', 416);
    }
    let upstream: Response;
    try {
        upstream = await fetchDailymotionHlsResource({
            id,
            target,
            range,
            userAgent: DAILYMOTION_HLS_USER_AGENT,
            signal: request.signal,
        });
    } catch (error) {
        const detail = error instanceof Error ? error.message : 'Unable to fetch Dailymotion HLS resource';
        return failure(detail, 502);
    }

    if (!upstream.ok || !upstream.body) {
        void upstream.body?.cancel();
        const denial = dailymotionHlsAccessError(upstream.status);
        if (denial) return failure(denial.message, denial.status, denial.code);
        return failure(`Dailymotion HLS resource returned ${upstream.status}`, 502);
    }

    const responseHeaders = new Headers();
    responseHeaders.set('Cache-Control', 'private, no-store');
    responseHeaders.set('Cross-Origin-Resource-Policy', 'same-origin');
    responseHeaders.set('X-Robots-Tag', 'noindex, nofollow, noarchive');

    // Relative manifest entries belong to the actual allowed final CDN
    // destination after a redirect, not the initial metadata URL.
    const finalTarget = safeDailymotionTarget(upstream.url || target.toString());
    if (!finalTarget) {
        void upstream.body.cancel();
        return failure('Dailymotion HLS final target is not allowed', 403);
    }
    if (isHlsPlaylist(finalTarget, upstream)) {
        try {
            const text = await readDailymotionHlsPlaylist(upstream, finalTarget);
            const rewritten = rewriteDailymotionPlaylist(text, finalTarget, request, id);
            responseHeaders.set('Content-Type', 'application/vnd.apple.mpegurl; charset=utf-8');
            responseHeaders.set('Content-Length', String(new TextEncoder().encode(rewritten).byteLength));
            return new NextResponse(headOnly ? null : rewritten, { status: 200, headers: responseHeaders });
        } catch (error) {
            if (error instanceof DailymotionHlsAccessError) return failure(error.message, error.status, error.code);
            return failure(error instanceof Error ? error.message : 'Invalid Dailymotion HLS playlist', 502);
        }
    }

    if (upstream.status === 206 && (!range || !validPartialRange(range, upstream.headers.get('content-range'), upstream.headers.get('content-length')))) {
        void upstream.body.cancel().catch(() => undefined);
        return failure('Invalid Dailymotion partial response', 502);
    }
    const contentType = upstream.headers.get('content-type')?.toLowerCase() || '';
    if (contentType.includes('json') || contentType.includes('html') || contentType.startsWith('text/')) {
        void upstream.body.cancel().catch(() => undefined);
        return failure('Dailymotion HLS resource returned non-media content', 502);
    }
    for (const name of ['content-type', 'content-length', 'content-range', 'accept-ranges', 'etag', 'last-modified']) {
        copyHeader(upstream.headers, responseHeaders, name);
    }
    if (headOnly) {
        void upstream.body.cancel();
        return new NextResponse(null, { status: upstream.status, headers: responseHeaders });
    }
    return new NextResponse(upstream.body, { status: upstream.status, headers: responseHeaders });
}

const MAX_PODCAST_BYTES = 8 * 1024 ** 3;
const PODCAST_MIME_EXTENSIONS = new Map([
    ['audio/mpeg', 'mp3'], ['audio/mp3', 'mp3'], ['audio/x-mp3', 'mp3'],
    ['audio/mp4', 'm4a'], ['audio/m4a', 'm4a'], ['audio/x-m4a', 'm4a'],
    ['audio/aac', 'aac'], ['audio/aacp', 'aac'], ['audio/ogg', 'ogg'],
    ['audio/opus', 'opus'], ['audio/wav', 'wav'], ['audio/x-wav', 'wav'],
    ['audio/wave', 'wav'], ['audio/flac', 'flac'], ['audio/x-flac', 'flac'],
    ['audio/webm', 'webm'],
]);

async function resolveApplePodcast(request: NextRequest): Promise<{ url: string; episodeId: string }> {
    const query = request.nextUrl.searchParams;
    const sourceValue = query.get('source');
    const episodeId = query.get('episodeId');
    let showId = query.get('showId');
    if (!isApplePodcastId(episodeId) || (showId !== null && !isApplePodcastId(showId))
        || ['source', 'episodeId', 'showId'].some(key => query.getAll(key).length > 1)) {
        throw new Error('Invalid Apple Podcasts identifiers');
    }
    if (sourceValue !== null) {
        const source = applePodcastSource(sourceValue);
        if (!source || source.episodeId !== episodeId || (showId !== null && showId !== source.showId)) {
            throw new Error('Invalid Apple Podcasts episode source');
        }
        showId = source.showId;
        const page = await fetchAppleEpisodePage(source, { headers: HTML_HEADERS, signal: request.signal });
        if (page) return { url: page.streamUrl, episodeId };
    }
    if (!isApplePodcastId(showId)) throw new Error('Invalid Apple podcast show ID');
    const payload = await fetchApplePodcastLookup(showId, { headers: {
        Accept: 'application/json,*/*',
        'Accept-Language': 'en-US,en;q=0.9',
        'User-Agent': 'iTunes/12.13.2 (Windows; Microsoft Windows 10 x64) AppleWebKit/7606.3.2.30005.1',
    }, signal: request.signal });
    const candidates = (Array.isArray(payload.results) ? payload.results : []).filter(item =>
        isOfficialAppleEpisode(item, showId) && String(item.trackId) === episodeId);
    const urls = new Set(candidates.map(item => item.episodeUrl));
    const url = urls.size === 1 ? urls.values().next().value : null;
    if (!url) throw new Error('Apple podcast episode media not found');
    return { url, episodeId };
}

/** Stream without buffering while enforcing declared and absolute byte limits. */
function checkedPodcastBody(body: ReadableStream<Uint8Array>, expectedBytes: number | null): ReadableStream<Uint8Array> {
    const reader = body.getReader();
    let bytes = 0;
    let released = false;
    const release = () => { if (!released) { reader.releaseLock(); released = true; } };
    return new ReadableStream<Uint8Array>({
        async pull(controller) {
            try {
                const { done, value } = await reader.read();
                if (done) {
                    if (!bytes || (expectedBytes !== null && bytes !== expectedBytes)) {
                        throw new Error('Podcast media content length mismatch');
                    }
                    controller.close();
                    release();
                    return;
                }
                bytes += value.byteLength;
                if (bytes > MAX_PODCAST_BYTES || (expectedBytes !== null && bytes > expectedBytes)) {
                    throw new Error('Podcast media exceeds declared or allowed size');
                }
                controller.enqueue(value);
            } catch (error) {
                if (!released) await reader.cancel(error).catch(() => undefined);
                release();
                controller.error(error);
            }
        },
        async cancel(reason) {
            if (!released) await reader.cancel(reason).catch(() => undefined);
            release();
        },
    });
}

async function handleApplePodcastMedia(request: NextRequest, headOnly: boolean) {
    let range: string | null;
    try {
        range = normalizeSingleByteRange(request.headers.get('range'));
    } catch {
        return failure('Invalid podcast byte range', 416);
    }
    let media: Awaited<ReturnType<typeof resolveApplePodcast>>;
    try {
        media = await resolveApplePodcast(request);
    } catch (error) {
        if (error instanceof ParserUpstreamRefusal) return failure(error.message,error.status,error.code);
        return failure(error instanceof Error ? error.message : 'Unable to resolve Apple podcast', 400);
    }
    const headers = new Headers({
        Accept: 'audio/*,application/octet-stream;q=0.5',
        'Accept-Encoding': 'identity',
        'User-Agent': USER_AGENT,
    });
    if (range) {
        headers.set('Range', range);
        const ifRange = request.headers.get('if-range');
        if (ifRange && ifRange.length <= 256) headers.set('If-Range', ifRange);
    }
    let upstream: Response;
    try {
        ({ response: upstream } = await fetchApplePublisherMedia(media.url, { headers, signal: request.signal }));
    } catch {
        return failure('Unable to fetch resolved podcast media', 502);
    }
    const refusal = consumeUpstreamRefusal(upstream);
    if (refusal) return failure(refusal.message, refusal.status, refusal.code);
    const reject = (message: string, status: number) => {
        void upstream.body?.cancel();
        return failure(message, status);
    };
    const rawRange = upstream.headers.get('content-range');
    if (upstream.status === 416) {
        const response = reject('Podcast byte range is not satisfiable', 416);
        if (range && rawRange && /^bytes \*\/\d{1,16}$/.test(rawRange)) response.headers.set('Content-Range', rawRange);
        return response;
    }
    if (![200, 206].includes(upstream.status) || !upstream.body) return reject('Podcast media unavailable', 502);
    const mime = upstream.headers.get('content-type')?.split(';')[0].trim().toLowerCase() || '';
    const extension = PODCAST_MIME_EXTENSIONS.get(mime);
    if (!extension) return reject('Publisher returned unsupported podcast audio type', 415);
    const encoding = upstream.headers.get('content-encoding')?.trim().toLowerCase();
    if (encoding && encoding !== 'identity') return reject('Unexpected podcast content encoding', 502);
    const rawLength = upstream.headers.get('content-length');
    let expectedBytes = rawLength === null ? null : Number(rawLength);
    if (rawLength !== null && (!/^\d{1,16}$/.test(rawLength) || !Number.isSafeInteger(expectedBytes)
        || expectedBytes! <= 0 || expectedBytes! > MAX_PODCAST_BYTES)) {
        return reject('Invalid or oversized podcast content length', 502);
    }
    if (upstream.status === 206) {
        if (!range || !validPartialRange(range, rawRange, rawLength)) return reject('Invalid podcast partial response', 502);
        const match = rawRange!.match(/^bytes (\d+)-(\d+)\//i)!;
        expectedBytes = Number(match[2]) - Number(match[1]) + 1;
        if (expectedBytes > MAX_PODCAST_BYTES) return reject('Podcast range exceeds size limit', 502);
    }
    const responseHeaders = new Headers({
        'Content-Type': mime,
        'Content-Disposition': `attachment; filename="apple-podcast-${media.episodeId}.${extension}"`,
        'Cache-Control': 'private, no-store',
        'Cross-Origin-Resource-Policy': 'same-origin',
        'X-Content-Type-Options': 'nosniff',
        'X-Robots-Tag': 'noindex, nofollow, noarchive',
    });
    if (expectedBytes !== null) responseHeaders.set('Content-Length', String(expectedBytes));
    if (upstream.status === 206) responseHeaders.set('Content-Range', rawRange!);
    for (const name of ['accept-ranges', 'etag', 'last-modified']) copyHeader(upstream.headers, responseHeaders, name);
    if (headOnly) {
        void upstream.body.cancel();
        return new NextResponse(null, { status: upstream.status, headers: responseHeaders });
    }
    return new NextResponse(checkedPodcastBody(upstream.body, expectedBytes), { status: upstream.status, headers: responseHeaders });
}

async function resolveMedia(request: NextRequest): Promise<ResolvedMedia> {
    const platform = request.nextUrl.searchParams.get('platform')?.trim();
    if (platform === 'vimeo') return resolveVimeo(request);
    if (platform === 'dailymotion') return resolveDailymotion(request);
    throw new Error('Unsupported local media platform');
}

async function handleDirectMedia(request: NextRequest, headOnly: boolean) {
    let media: ResolvedMedia;
    try {
        media = await resolveMedia(request);
    } catch (error) {
        if (error instanceof ParserUpstreamRefusal) return failure(error.message,error.status,error.code);
        return failure(error instanceof Error ? error.message : 'Unable to resolve local media', 400);
    }

    const headers = new Headers({
        Accept: '*/*',
        'User-Agent': USER_AGENT,
    });
    const range = request.headers.get('range');
    if (range) headers.set('Range', range);
    if (media.referer) headers.set('Referer', media.referer);
    if (media.origin) headers.set('Origin', media.origin);

    let upstream: Response;
    try {
        upstream = await fetch(media.url, {
            method: 'GET',
            headers,
            redirect: 'follow',
            cache: 'no-store',
        });
    } catch (error) {
        console.warn('Local media upstream fetch failed', {
            url: media.url,
            error: error instanceof Error ? error.message : String(error),
        });
        return failure('Unable to fetch resolved media', 502);
    }

    const refusal = consumeUpstreamRefusal(upstream);
    if (refusal) return failure(refusal.message, refusal.status, refusal.code);
    if (!upstream.ok || !upstream.body) {
        void upstream.body?.cancel();
        return failure(`Resolved media returned ${upstream.status}`, 502);
    }

    const responseHeaders = new Headers();
    for (const name of ['content-type', 'content-length', 'content-range', 'accept-ranges', 'etag', 'last-modified']) {
        copyHeader(upstream.headers, responseHeaders, name);
    }
    responseHeaders.set('Cache-Control', 'private, no-store');
    responseHeaders.set('Content-Disposition', `attachment; filename="${media.filename}"`);
    responseHeaders.set('Cross-Origin-Resource-Policy', 'same-origin');
    responseHeaders.set('X-Robots-Tag', 'noindex, nofollow, noarchive');

    if (headOnly) {
        void upstream.body.cancel();
        return new NextResponse(null, { status: upstream.status, headers: responseHeaders });
    }
    return new NextResponse(upstream.body, { status: upstream.status, headers: responseHeaders });
}

async function handle(request: NextRequest, headOnly: boolean) {
    const platform = request.nextUrl.searchParams.get('platform')?.trim();
    const mode = request.nextUrl.searchParams.get('mode')?.trim();
    if (platform === 'apple_podcasts') return handleApplePodcastMedia(request, headOnly);
    if (platform === 'dailymotion' && mode === 'hls') {
        return handleDailymotionHls(request, headOnly);
    }
    return handleDirectMedia(request, headOnly);
}

export async function GET(request: NextRequest) {
    return handle(request, false);
}

export async function HEAD(request: NextRequest) {
    return handle(request, true);
}