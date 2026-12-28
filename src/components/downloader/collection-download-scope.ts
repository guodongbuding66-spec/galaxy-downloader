import type { EmbeddedVideoInfo, PageInfo, UnifiedParseResult } from '@/lib/types';
import type { LocalEngineCollectionMode } from '@/lib/local-engine';
import { isMediaDownloadJob, parsedMediaUrl, type MediaDownloadType } from '@/lib/media-download-options';

type ResultData = NonNullable<UnifiedParseResult['data']>;
export type DownloadScope = 'result' | 'pages' | 'season';

// Selection has already been decided by the visible list. Project only that
// item's media, quality and subtitles; the original result still owns the
// list, preview and sharing state. Never fill a missing track from its parent.
export function buildPageScopedResult(result: ResultData, page: PageInfo): ResultData {
    return {
        ...result,
        title: page.part || result.title,
        duration: page.duration,
        downloadVideoUrl: page.downloadVideoUrl ?? null,
        downloadAudioUrl: page.downloadAudioUrl ?? null,
        originDownloadVideoUrl: page.downloadVideoUrl ?? null,
        originDownloadAudioUrl: page.downloadAudioUrl ?? null,
        qualityOptions: page.qualityOptions,
        subtitles: page.subtitles,
        videoAudioMode: page.videoAudioMode,
        mediaActions: undefined,
        directFile: undefined,
        currentPage: page.page,
        currentItemId: undefined,
        videos: undefined,
        // Keep this source's pages for the existing local multi-part batch.
    };
}

export function buildVideoScopedResult(result: ResultData, video: EmbeddedVideoInfo): ResultData {
    return {
        ...result,
        title: video.title || result.title,
        cover: video.cover ?? null,
        duration: video.duration,
        downloadVideoUrl: video.downloadVideoUrl ?? video.originDownloadVideoUrl ?? null,
        downloadAudioUrl: video.downloadAudioUrl ?? video.originDownloadAudioUrl ?? null,
        originDownloadVideoUrl: video.originDownloadVideoUrl ?? video.downloadVideoUrl ?? null,
        originDownloadAudioUrl: video.originDownloadAudioUrl ?? video.downloadAudioUrl ?? null,
        qualityOptions: video.qualityOptions,
        subtitles: video.subtitles,
        videoAudioMode: video.videoAudioMode,
        mediaActions: video.mediaActions,
        directFile: undefined,
        isMultiPart: false,
        currentPage: undefined,
        pages: undefined,
        currentItemId: video.id,
        videos: undefined,
    };
}

/** The source-aware resolver/native single-item handoff needs an exact source,
 * never a parent collection page guessed from an opaque embedded-item ID. */
export function scopedDownloadSourceUrl(result: ResultData, scope: DownloadScope): string | null {
    const sourceUrl = typeof result.url === 'string' ? result.url.trim() : '';
    if (!sourceUrl) return null;
    const bili = result.platform === 'bili' || result.platform === 'bilibili';
    if (scope === 'season') {
        const id = result.currentItemId?.trim() || '';
        if (bili && (/^BV[A-Za-z0-9]{10}$/.test(id) || /^av[1-9]\d{0,19}$/i.test(id))) {
            return `https://www.bilibili.com/video/${id}/`;
        }
        // Other embedded items may still have exact parser-supplied media
        // URLs, but their ID alone is not a source URL for a new resolver job.
        return null;
    }
    if (scope === 'pages' && !bili) return null;
    if (bili && result.currentPage) {
        try {
            const url = new URL(sourceUrl);
            url.searchParams.set('p', String(result.currentPage));
            return url.toString();
        } catch {
            return scope === 'pages' ? null : sourceUrl;
        }
    }
    return scope === 'pages' ? null : sourceUrl;
}

/** A parser-supplied source-aware job is not a direct stream. A scoped export
 * can reuse it only when its complete, unambiguous resolver contract identifies
 * the selected source and track. Otherwise resolve afresh for that exact item
 * (if known), rather than following the stale job. */
export function scopedParsedMediaUrl(value: string | null | undefined, mediaContextSource: string, scope: DownloadScope, resolverSourceUrl: string | null, type: MediaDownloadType): string | null {
    const url = parsedMediaUrl(value, mediaContextSource);
    if (!url || scope === 'result') return url;
    try {
        const base = 'https://app.example.invalid';
        let parsed = new URL(url, base);
        if (isMediaDownloadJob(url)) {
            if (!resolverSourceUrl) return null;
            // Match the source-aware job builder's fields. Unknown selectors or
            // duplicate parameters could override the selected item or track.
            const fields = new Set(['url', 'type', 'quality', 'formatId']);
            for (const key of parsed.searchParams.keys()) {
                if (!fields.has(key) || parsed.searchParams.getAll(key).length !== 1) return null;
            }
            const source = parsed.searchParams.get('url');
            return source && parsed.searchParams.get('type') === type
                && new URL(source).href === new URL(resolverSourceUrl).href ? url : null;
        }
        // A raw proxy may point to direct media, but must not conceal a
        // source-aware job in its target (including nested proxy wrappers).
        const relayPaths = new Set(['/api/download', '/api/proxy-media', '/api/hls-proxy']);
        for (let depth = 0; relayPaths.has(parsed.pathname); ++depth) {
            const targets = parsed.searchParams.getAll('url');
            if (depth >= 4 || targets.length !== 1 || !targets[0]) return null;
            parsed = new URL(targets[0], base);
            if (isMediaDownloadJob(parsed.href)) return null;
        }
        return url;
    } catch {
        return null;
    }
}

export function localEngineScopedResult(result: ResultData, scope: DownloadScope, resolverSourceUrl: string | null): ResultData {
    if (scope === 'result') return result;
    // Exact Bilibili multipart pages retain the original same-source batch
    // URL; an unknown scoped source cannot dispatch a parent collection.
    const url = scope === 'season' || !resolverSourceUrl ? resolverSourceUrl || '' : result.url;
    return url === result.url ? result : { ...result, url };
}

export interface LocalCollectionSelection {
    identity: string;
    mode: LocalEngineCollectionMode;
    items: number[];
}

// Render and dispatch immediately from the new selection, not from a previous
// collection's state while React's reset effect is still pending.
export function currentLocalCollectionSelection(previous: LocalCollectionSelection, identity: string, currentItem: number, hasCollection: boolean): LocalCollectionSelection {
    return previous.identity === identity && hasCollection
        ? previous
        : { identity, mode: 'single', items: [currentItem] };
}
