import { isMislabelledSharedImageDownload } from '@/lib/image-download-source';
import { preferredRasterFormat } from '@/lib/image-source';
import { declaredRasterType, MAX_RASTER_BYTES, RASTER_SNIFF_BYTES, rasterExtension, sniffRasterType } from '@/lib/raster-image-file';
import { downloadFile } from '@/lib/utils';

import { shouldUseFrontendImageProxy } from './result-card-visibility';

export type ImageLoadState = {
    loading: boolean;
    error: boolean;
    src: string;
    baseSrc: string;
    usedFallback: boolean;
    usedDirectFallback: boolean;
};

type ResolvedImageFetchResult = {
    blob: Blob;
    sourceUrl: string;
};

export type PreparedImageDownload = {
    blob: Blob;
    extension: string;
    converted: boolean;
};

export class ImageAccessError extends Error {
    constructor(readonly status: 401|403|429) {
        super('Image upstream denied access or rate limited the request');
        this.name='ImageAccessError';
    }
}

export class ImageRelayLimitError extends Error {
    constructor() {
        super('Image exceeds the public relay size limit and requires Local Engine');
        this.name = 'ImageRelayLimitError';
    }
}

export function exactRasterLimitMessage(locale: string): string {
    const language = locale.toLowerCase();
    if (language.startsWith('zh-tw') || language.startsWith('zh-hant')) return '原始檔案超過 32 MiB 線上中繼上限；未轉換檔案格式。';
    if (language.startsWith('zh')) return '原始文件超过 32 MiB 在线中转上限；未转换文件格式。';
    if (language.startsWith('ja')) return '元ファイルがオンライン中継の上限（32 MiB）を超えています。形式は変換していません。';
    if (language.startsWith('es')) return 'El archivo original supera el límite de 32 MiB de la transferencia en línea. No se ha convertido el formato.';
    if (language.startsWith('ru')) return 'Исходный файл превышает лимит онлайн-прокси 32 МиБ. Преобразование формата не выполнялось.';
    return 'The original file exceeds the 32 MiB online relay limit. No format conversion was performed.';
}

export function replaceTemplate(template: string, token: string, value: string): string {
    return template.replace(token, value);
}

function sourceOrigin(sourceUrl: string | null | undefined): string | null {
    if (!sourceUrl) return null;
    try {
        const parsed = new URL(sourceUrl);
        if (!['http:', 'https:'].includes(parsed.protocol)) return null;
        return `${parsed.origin}/`;
    } catch {
        return null;
    }
}

function buildImageProxyUrl(
    imageUrl: string,
    sourceUrl?: string | null,
    mode: 'preview' | 'download' = 'preview',
): string {
    const params = new URLSearchParams({ url: imageUrl });
    if (mode === 'download') params.set('mode', 'download');
    // When the user pasted the image file itself, relay that exact URL rather
    // than applying a photo-gallery CDN resolution rewrite.
    if (sourceUrl && imageUrl === sourceUrl) params.set('exact', '1');
    const referer = sourceOrigin(sourceUrl);
    if (referer) params.set('source', referer);
    return `/api/proxy-image?${params.toString()}`;
}

export function resolveCoverSrc(coverUrl: string, sourceUrl?: string | null): string {
    if (isMislabelledSharedImageDownload(coverUrl)) return '';
    if ((sourceUrl && coverUrl === sourceUrl) || shouldUseFrontendImageProxy(coverUrl)) {
        return buildImageProxyUrl(coverUrl, sourceUrl, 'preview');
    }
    return coverUrl;
}

export function resolveImageSrc(imageUrl: string, sourceUrl?: string | null): string {
    if (isMislabelledSharedImageDownload(imageUrl)) return '';
    if ((sourceUrl && imageUrl === sourceUrl) || shouldUseFrontendImageProxy(imageUrl)) {
        return buildImageProxyUrl(imageUrl, sourceUrl, 'preview');
    }
    return imageUrl;
}

export function resolveImageDownloadSrc(imageUrl: string, sourceUrl?: string | null): string {
    if (isMislabelledSharedImageDownload(imageUrl)) return '';
    if ((sourceUrl && imageUrl === sourceUrl) || shouldUseFrontendImageProxy(imageUrl)) {
        return buildImageProxyUrl(imageUrl, sourceUrl, 'download');
    }
    return imageUrl;
}

export function triggerBlobDownload(blob: Blob, filename: string) {
    const objectUrl = URL.createObjectURL(blob);
    downloadFile(objectUrl, filename);

    window.setTimeout(() => {
        URL.revokeObjectURL(objectUrl);
    }, 1000);
}

function dedupeUrls(urls: string[]): string[] {
    return Array.from(new Set(urls.filter((value) => value.length > 0)));
}

function isBoundedGalaxyImageDownload(candidate: string, response: Response): boolean {
    if (!response.headers.has('x-galaxy-max-image-bytes')) return false;
    try {
        const parsed = new URL(candidate, typeof window === 'undefined' ? 'https://galaxy.invalid' : window.location.origin);
        return parsed.pathname === '/api/proxy-image' && parsed.searchParams.get('mode') === 'download';
    } catch {
        return false;
    }
}

export function resolveImageDownloadExtension(sourceUrl: string, contentType: string | null | undefined): string {
    const normalizedContentType = contentType?.split(';')[0]?.trim().toLowerCase() ?? '';
    const contentTypeMap: Record<string, string> = {
        'image/jpeg': 'jpg',
        'image/jpg': 'jpg',
        'image/png': 'png',
        'image/webp': 'webp',
        'image/gif': 'gif',
        'image/svg+xml': 'svg',
        'image/avif': 'avif',
        'image/bmp': 'bmp',
        'image/tiff': 'tiff',
    };

    const mappedExtension = contentTypeMap[normalizedContentType];
    if (mappedExtension) {
        return mappedExtension;
    }

    try {
        const pathname = new URL(sourceUrl, window.location.origin).pathname;
        const match = pathname.match(/\.([a-z0-9]+)$/i);
        if (match?.[1]) {
            return match[1].toLowerCase();
        }
    } catch {
        // Ignore invalid urls and fall back to jpg.
    }

    return 'jpg';
}

export function createInitialImageStates(images: string[], sourceUrl?: string | null): ImageLoadState[] {
    return images.map((imageUrl) => {
        const baseSrc = resolveImageSrc(imageUrl, sourceUrl);
        return {
            loading: true,
            error: false,
            src: baseSrc,
            baseSrc,
            usedFallback: false,
            usedDirectFallback: false,
        };
    });
}

export async function fetchImageBlobCandidates(candidates: string[]): Promise<ResolvedImageFetchResult> {
    let lastError: unknown = null;

    for (const candidate of dedupeUrls(candidates)) {
        if (isMislabelledSharedImageDownload(candidate)) continue;
        let response: Response;
        try {
            response = await fetch(candidate, { cache: 'no-store' });
        } catch (error) {
            lastError = error;
            continue;
        }

        if (response.status === 401 || response.status === 403 || response.status === 429) {
            void response.body?.cancel().catch(() => undefined);
            throw new ImageAccessError(response.status);
        }
        if (response.status === 413) {
            // A declared-size overflow is known before the relay starts.
            throw new ImageRelayLimitError();
        }
        // 206 is "ok" to Fetch but not a complete image. Even an HTTP 200
        // with a Content-Range is ambiguous: never mark it saved or add it
        // to a supposedly complete archive. A later full 200 may still work.
        if (response.status !== 200 || response.headers.has('content-range')) {
            void response.body?.cancel().catch(() => undefined);
            lastError = new Error(`Incomplete or unavailable image: HTTP ${response.status}`);
            continue;
        }

        let blob: Blob;
        try {
            blob = await response.blob();
        } catch (error) {
            // For an unknown Content-Length the public relay can only discover
            // the 32 MiB overflow while streaming. At that point the 200 headers
            // are already committed and the browser observes a truncated/erroring
            // body rather than a later 413. Treat that bounded-relay stream failure
            // as a Local Engine handoff and never retry the original as a direct
            // browser download, which would defeat the server/browsing memory cap.
            if (isBoundedGalaxyImageDownload(candidate, response)) {
                throw new ImageRelayLimitError();
            }
            lastError = error;
            continue;
        }

        const declaredLength = response.headers.get('content-length');
        const encoding = response.headers.get('content-encoding')?.trim().toLowerCase();
        // CORS may expose Content-Length but conceal Content-Encoding;
        // don't mistake a successfully decoded compressed response for a
        // truncated identity transfer. Same-origin relay responses are identity.
        const identityLength = encoding === 'identity' || (!encoding && response.type !== 'cors' && response.type !== 'opaque');
        if (!blob.size || (identityLength && declaredLength !== null &&
            (!/^\d+$/.test(declaredLength) || Number(declaredLength) !== blob.size))) {
            lastError = new Error('Empty or incomplete image body');
            continue;
        }

        if (!blob.type.toLowerCase().startsWith('image/')) {
            lastError = new Error(`Unexpected image content type: ${blob.type || 'unknown'}`);
            continue;
        }

        return {
            blob,
            sourceUrl: candidate,
        };
    }

    throw lastError ?? new Error('Failed to fetch image');
}

async function decodeBlobToCanvas(blob: Blob): Promise<HTMLCanvasElement> {
    const canvas = document.createElement('canvas');

    if (typeof createImageBitmap === 'function') {
        const bitmap = await createImageBitmap(blob);
        try {
            canvas.width = bitmap.width;
            canvas.height = bitmap.height;
            const context = canvas.getContext('2d');
            if (!context) throw new Error('Canvas 2D context is unavailable');
            context.drawImage(bitmap, 0, 0);
            return canvas;
        } finally {
            bitmap.close();
        }
    }

    const objectUrl = URL.createObjectURL(blob);
    try {
        const image = document.createElement('img');
        image.src = objectUrl;
        await image.decode();
        canvas.width = image.naturalWidth;
        canvas.height = image.naturalHeight;
        const context = canvas.getContext('2d');
        if (!context) throw new Error('Canvas 2D context is unavailable');
        context.drawImage(image, 0, 0);
        return canvas;
    } finally {
        URL.revokeObjectURL(objectUrl);
    }
}

function canvasToBlob(canvas: HTMLCanvasElement, type: string, quality?: number): Promise<Blob> {
    return new Promise((resolve, reject) => {
        canvas.toBlob((blob) => {
            if (blob) resolve(blob);
            else reject(new Error(`Unable to encode ${type}`));
        }, type, quality);
    });
}

/**
 * Keep the upstream file byte-for-byte when it is already a common format.
 * WebP/AVIF are converted only as a final compatibility fallback after the
 * download proxy has first asked the CDN for the original/JPEG/PNG response.
 */
export async function prepareImageDownloadBlob(blob: Blob, originalUrl: string, exactContentType?: string | null): Promise<PreparedImageDownload> {
    const contentType = blob.type.split(';')[0]?.trim().toLowerCase() || '';
    if (exactContentType) {
        if (blob.size > MAX_RASTER_BYTES) throw new ImageRelayLimitError();
        const expected = declaredRasterType(exactContentType);
        const actual = declaredRasterType(contentType);
        const extension = actual && rasterExtension(actual);
        if (!expected || !actual || actual !== expected || !extension
            || sniffRasterType(new Uint8Array(await blob.slice(0, RASTER_SNIFF_BYTES).arrayBuffer())) !== actual) {
            throw new Error('Direct image no longer matches the verified original file type');
        }
        // Direct files are not gallery compatibility exports. Never decode
        // into a canvas, flatten animation, strip metadata or change bytes.
        return { blob, extension, converted: false };
    }
    if (contentType !== 'image/webp' && contentType !== 'image/avif') {
        return {
            blob,
            extension: resolveImageDownloadExtension(originalUrl, contentType),
            converted: false,
        };
    }

    const preferred = preferredRasterFormat(originalUrl);
    const targetType = preferred === 'jpg' ? 'image/jpeg' : 'image/png';
    try {
        const canvas = await decodeBlobToCanvas(blob);
        const convertedBlob = await canvasToBlob(canvas, targetType, preferred === 'jpg' ? 0.96 : undefined);
        return {
            blob: convertedBlob,
            extension: preferred,
            converted: true,
        };
    } catch (error) {
        console.warn('Image compatibility conversion failed; keeping the upstream format.', error);
        return {
            blob,
            extension: resolveImageDownloadExtension(originalUrl, contentType),
            converted: false,
        };
    }
}