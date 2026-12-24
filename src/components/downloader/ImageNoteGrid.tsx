import { useRef, useState } from 'react';
import { Download, Loader2, Package } from 'lucide-react';
import Image from 'next/image';

import { Button } from '@/components/ui/button';
import { useDictionary } from '@/i18n/client';
import { toast } from '@/lib/deferred-toast';
import { buildDocumentArchiveMarkdown, type ArchiveImageFile } from '@/lib/document-archive';
import { LOCAL_ENGINE_REQUIRED_VERSION } from '@/lib/local-engine';
import { canUseWebImageFallback, localImageSubmissionError, submitLocalImageDownload } from '@/lib/local-image-engine';
import { sanitizeFilename } from '@/lib/utils';
import { repairSharedImageEntry } from '@/lib/image-download-source';

import { shouldHideSingleImagePreview } from './result-card-visibility';
import {
    createInitialImageStates,
    fetchImageBlobCandidates,
    exactRasterLimitMessage,
    ImageRelayLimitError,
    ImageAccessError,
    prepareImageDownloadBlob,
    replaceTemplate,
    resolveImageDownloadSrc,
    resolveImageSrc,
    triggerBlobDownload,
    type ImageLoadState,
} from './result-card-utils';

const LOCAL_ENGINE_BATCH_THRESHOLD = 20;
const LOCAL_ENGINE_LABEL = `Galaxy Local Engine ${LOCAL_ENGINE_REQUIRED_VERSION}+`;

type ArchiveMetadata = {
    description?: string | null;
    markdownContent?: string | null;
    author?: string | null;
    publishedAt?: string | null;
    sourceUrl?: string | null;
};

function pageLanguage(): string {
    return typeof document === 'undefined' ? 'en' : document.documentElement.lang.toLowerCase();
}

function oversizedImageMessage(): string {
    const language = pageLanguage();
    if (language.startsWith('zh')) return `原图超过服务器中转上限。请下载安装并启动 Galaxy Local Engine ${LOCAL_ENGINE_REQUIRED_VERSION}+ 后重试，原图会直接下载到你的电脑。`;
    if (language.startsWith('ja')) return `元画像がサーバー中継上限を超えています。Galaxy Local Engine ${LOCAL_ENGINE_REQUIRED_VERSION}+ を起動して再試行してください。`;
    if (language.startsWith('es')) return `La imagen original supera el límite del servidor. Inicia Galaxy Local Engine ${LOCAL_ENGINE_REQUIRED_VERSION}+ y vuelve a intentarlo.`;
    if (language.startsWith('ru')) return `Оригинал превышает лимит серверного прокси. Запустите Galaxy Local Engine ${LOCAL_ENGINE_REQUIRED_VERSION}+ и повторите попытку.`;
    return `The original image exceeds the server relay limit. Start Galaxy Local Engine ${LOCAL_ENGINE_REQUIRED_VERSION}+ and retry for a direct local download.`;
}

function largeBatchMessage(count: number): string {
    const language = pageLanguage();
    if (language.startsWith('zh')) return `本次包含 ${count} 张原图。为避免占用服务器带宽和浏览器内存，超过 ${LOCAL_ENGINE_BATCH_THRESHOLD} 张的批量下载必须使用 Galaxy Local Engine ${LOCAL_ENGINE_REQUIRED_VERSION}+。`;
    if (language.startsWith('ja')) return `${count} 枚の原画像があります。${LOCAL_ENGINE_BATCH_THRESHOLD} 枚を超える一括保存には Galaxy Local Engine ${LOCAL_ENGINE_REQUIRED_VERSION}+ が必要です。`;
    if (language.startsWith('es')) return `Este lote contiene ${count} imágenes. Los lotes de más de ${LOCAL_ENGINE_BATCH_THRESHOLD} imágenes requieren Galaxy Local Engine ${LOCAL_ENGINE_REQUIRED_VERSION}+.`;
    if (language.startsWith('ru')) return `В наборе ${count} изображений. Для пакетов больше ${LOCAL_ENGINE_BATCH_THRESHOLD} изображений требуется Galaxy Local Engine ${LOCAL_ENGINE_REQUIRED_VERSION}+.`;
    return `This batch contains ${count} originals. Batches over ${LOCAL_ENGINE_BATCH_THRESHOLD} images require Galaxy Local Engine ${LOCAL_ENGINE_REQUIRED_VERSION}+ to avoid server bandwidth and browser-memory pressure.`;
}

export function ImageNoteGrid({
    images,
    downloadImages,
    title,
    singleImageMode = false,
    description,
    markdownContent,
    author,
    publishedAt,
    sourceUrl,
    exactRasterType,
}: {
    images: string[];
    downloadImages?: string[];
    title: string;
    singleImageMode?: boolean;
    description?: string | null;
    markdownContent?: string | null;
    author?: string | null;
    publishedAt?: string | null;
    sourceUrl?: string | null;
    exactRasterType?: string | null;
}) {
    // Guard the final component boundary as well as parsed result models:
    // older/persisted callers must not fall back to a shared video endpoint.
    // Preserve each preview/download pair when discarding an unsafe entry.
    const safePairs = images.map((url, index) => repairSharedImageEntry({ url, downloadUrl: downloadImages?.[index] }))
        .filter((item): item is NonNullable<typeof item> => Boolean(item?.url))
    const safePreviews = safePairs.map(item => item.url)
    const safeDownloads = safePairs.map(item => item.downloadUrl || item.url)
    const preserveExact = safePairs.length === 1 && safePreviews[0] === sourceUrl
        && safeDownloads[0] === sourceUrl ? exactRasterType : null;
    const imageSetKey = safePairs.map((item) => resolveImageSrc(item.url, sourceUrl) + '\u0001' + (item.downloadUrl || '')).join('\u0000') + (preserveExact || '');

    return (
        <ImageNoteGridContent
            key={imageSetKey}
            images={safePreviews}
            downloadImages={safeDownloads}
            title={title}
            singleImageMode={singleImageMode}
            description={description}
            markdownContent={markdownContent}
            author={author}
            publishedAt={publishedAt}
            sourceUrl={sourceUrl}
            exactRasterType={preserveExact}
        />
    );
}

function archiveText(title: string, metadata: ArchiveMetadata): string {
    return [
        title.trim(),
        metadata.author ? `Author: ${metadata.author}` : '',
        metadata.publishedAt ? `Published: ${metadata.publishedAt}` : '',
        metadata.sourceUrl ? `Source: ${metadata.sourceUrl}` : '',
        '',
        metadata.description?.trim() || '',
    ].filter((line, index, lines) => line || (index > 0 && lines[index - 1])).join('\n').trim();
}

function ImageNoteGridContent({
    images,
    downloadImages,
    title,
    singleImageMode = false,
    description,
    markdownContent,
    author,
    publishedAt,
    sourceUrl,
    exactRasterType,
}: {
    images: string[];
    downloadImages?: string[];
    title: string;
    singleImageMode?: boolean;
    description?: string | null;
    markdownContent?: string | null;
    author?: string | null;
    publishedAt?: string | null;
    sourceUrl?: string | null;
    exactRasterType?: string | null;
}) {
    const dict = useDictionary();
    const [imageStates, setImageStates] = useState<ImageLoadState[]>(() => createInitialImageStates(images, sourceUrl));
    const [isPackaging, setIsPackaging] = useState(false);
    const [savingIndex, setSavingIndex] = useState<number | null>(null);
    const [saveMessage, setSaveMessage] = useState('');
    const saveBusy = useRef(false);
    const [packagingProgress, setPackagingProgress] = useState(0);

    const updateImageState = (index: number, updater: (state: ImageLoadState) => ImageLoadState) => {
        setImageStates((previous) => previous.map((state, currentIndex) => (
            currentIndex === index ? updater(state) : state
        )));
    };

    const handleImageLoad = (index: number) => {
        updateImageState(index, (state) => ({ ...state, loading: false, error: false }));
    };

    const handleImageError = (index: number, originalUrl: string) => {
        updateImageState(index, (state) => {
            const downloadProxy = resolveImageDownloadSrc(originalUrl, sourceUrl);
            if (!state.usedFallback && state.src !== downloadProxy) {
                return {
                    ...state,
                    loading: true,
                    error: false,
                    src: downloadProxy,
                    usedFallback: true,
                };
            }
            if (!state.usedDirectFallback && state.src !== originalUrl) {
                return {
                    ...state,
                    loading: true,
                    error: false,
                    src: originalUrl,
                    usedFallback: true,
                    usedDirectFallback: true,
                };
            }
            return { ...state, loading: false, error: true };
        });
    };

    const downloadCandidates = (index: number, originalUrl: string): string[] => {
        const state = imageStates[index];
        const preferred = downloadImages?.[index] || originalUrl;
        if (exactRasterType) return [resolveImageDownloadSrc(originalUrl, sourceUrl)];
        return [
            resolveImageDownloadSrc(preferred, sourceUrl),
            preferred,
            resolveImageDownloadSrc(originalUrl, sourceUrl),
            state?.src || '',
            resolveImageSrc(originalUrl, sourceUrl),
            originalUrl,
        ];
    };

    const handleDownload = async (index: number, originalUrl: string) => {
        if (saveBusy.current) return;
        saveBusy.current = true;
        setSavingIndex(index);
        setSaveMessage('');
        try {
            const local = exactRasterType ? { outcome: 'unavailable' as const, available: false, accepted: false, busy: false } : await submitLocalImageDownload({
                images: [downloadImages?.[index] || originalUrl],
                title: `${sanitizeFilename(title)}-${singleImageMode ? 'cover' : index + 1}`,
                sourceUrl,
                package: false,
            });
            if (local.accepted) {
                toast.success('Galaxy Local Engine', {
                    description: dict.result.downloadImage,
                });
                return;
            }
            if (!canUseWebImageFallback(local)) {
                const message = localImageSubmissionError(local, dict.errors);
                setSaveMessage(message);
                toast.error('Galaxy Local Engine', { description: message });
                return;
            }

            const { blob } = await fetchImageBlobCandidates(downloadCandidates(index, originalUrl));
            const prepared = await prepareImageDownloadBlob(blob, originalUrl, exactRasterType);
            const filenameSuffix = singleImageMode ? 'cover' : String(index + 1);
            triggerBlobDownload(
                prepared.blob,
                `${sanitizeFilename(title)}-${filenameSuffix}.${prepared.extension}`,
            );
        } catch (error) {
            console.error(`Failed to download image ${index}:`, error);
            if (error instanceof ImageAccessError) {
                setSaveMessage(dict.errors.api[error.status === 429 ? 'RATE_LIMITED' : error.status === 401 ? 'AUTH_REQUIRED' : 'ACCESS_DENIED']);
                return;
            }
            if (error instanceof ImageRelayLimitError) {
                const message = exactRasterType ? exactRasterLimitMessage(pageLanguage()) : oversizedImageMessage();
                setSaveMessage(message);
                toast.error(exactRasterType ? dict.errors.downloadFailed : LOCAL_ENGINE_LABEL, { description: message });
                return;
            }
            setSaveMessage(dict.errors.downloadError);
            toast.error(dict.errors.downloadError);
        } finally {
            saveBusy.current = false;
            setSavingIndex(null);
        }
    };

    const handlePackageDownload = async () => {
        if (saveBusy.current) return;
        saveBusy.current = true;
        setSaveMessage('');
        setIsPackaging(true);
        setPackagingProgress(0);

        try {
            const local = exactRasterType ? { outcome: 'unavailable' as const, available: false, accepted: false, busy: false } : await submitLocalImageDownload({
                images: images.map((url,index)=>downloadImages?.[index] || url),
                title: sanitizeFilename(title),
                sourceUrl,
                package: true,
                description,
                markdownContent,
                author,
                publishedAt,
            });
            if (local.accepted) {
                toast.success('Galaxy Local Engine', {
                    description: dict.result.packageDownload,
                });
                return;
            }
            if (!canUseWebImageFallback(local)) {
                const message = localImageSubmissionError(local, dict.errors);
                setSaveMessage(message);
                toast.error('Galaxy Local Engine', { description: message });
                return;
            }
            if (images.length > LOCAL_ENGINE_BATCH_THRESHOLD) {
                const message = largeBatchMessage(images.length);
                setSaveMessage(message);
                toast.error(LOCAL_ENGINE_LABEL, { description: message });
                return;
            }

            const { default: JSZip } = await import('jszip');
            const zip = new JSZip();
            let successCount = 0;
            const failedIndices: number[] = [];
            const archiveImages: ArchiveImageFile[] = [];
            const safeTitle = sanitizeFilename(title);

            for (let index = 0; index < images.length; index++) {
                const originalUrl = images[index]!;
                try {
                    const { blob } = await fetchImageBlobCandidates(downloadCandidates(index, originalUrl));
                    const prepared = await prepareImageDownloadBlob(blob, originalUrl, exactRasterType);
                    const filename = `${safeTitle}-${index + 1}.${prepared.extension}`;
                    zip.file(filename, prepared.blob);
                    archiveImages.push({ sourceUrl: originalUrl, filename });
                    successCount++;
                } catch (error) {
                    if (error instanceof ImageRelayLimitError || error instanceof ImageAccessError) throw error;
                    failedIndices.push(index + 1);
                    console.error(`Failed to add image ${index} to zip:`, error);
                }
                setPackagingProgress(Math.round(((index + 1) / images.length) * 100));
            }

            if (successCount === 0) {
                setSaveMessage(dict.errors.allImagesLoadFailed);
                toast.error(dict.errors.allImagesLoadFailed);
                return;
            }

            if (failedIndices.length) {
                const partialMessage = dict.errors.confirmPartialDownload.replace('{failCount}', String(failedIndices.length)).replace('{successCount}', String(successCount));
                setSaveMessage(partialMessage);
                if (!window.confirm(partialMessage)) { setSaveMessage(''); return; }
                zip.file('galaxy-image-report.json', JSON.stringify({ complete:false, requested:images.length, saved:successCount, failedIndices },null,2));
            }
            const metadata = { description, markdownContent, author, publishedAt, sourceUrl };
            const text = archiveText(title, metadata);
            if (text) zip.file(`${safeTitle}.txt`, text);
            zip.file(`${safeTitle}.md`, buildDocumentArchiveMarkdown(title, metadata, archiveImages));

            const zipBlob = await zip.generateAsync({ type: 'blob' });
            triggerBlobDownload(zipBlob, `${safeTitle}.zip`);
            if (failedIndices.length) setSaveMessage(dict.result.partialPackageSaved.replace('{successCount}',String(successCount)).replace('{total}',String(images.length)));
        } catch (error) {
            console.error('Failed to package images:', error);
            if (error instanceof ImageAccessError) {
                setSaveMessage(dict.errors.api[error.status === 429 ? 'RATE_LIMITED' : error.status === 401 ? 'AUTH_REQUIRED' : 'ACCESS_DENIED']);
                return;
            }
            if (error instanceof ImageRelayLimitError) {
                const message = exactRasterType ? exactRasterLimitMessage(pageLanguage()) : oversizedImageMessage();
                setSaveMessage(message);
                toast.error(exactRasterType ? dict.errors.downloadFailed : LOCAL_ENGINE_LABEL, { description: message });
                return;
            }
            setSaveMessage(dict.errors.packageFailed);
            toast.error(dict.errors.packageFailed);
        } finally {
            saveBusy.current = false;
            setIsPackaging(false);
            setPackagingProgress(0);
        }
    };

    const loadedCount = imageStates.filter((state) => !state.loading).length;
    const allLoaded = loadedCount === images.length;
    const singleImageState = singleImageMode ? imageStates[0] : undefined;
    const shouldHideSingleImage = shouldHideSingleImagePreview(singleImageMode, singleImageState);

    if (shouldHideSingleImage) return null;

    return (
        <div className="space-y-2">
            {!singleImageMode && (
                <div className="flex items-center justify-between gap-2">
                    <div className="min-w-0 text-xs text-muted-foreground">
                        <span className="font-medium text-foreground">{dict.result.imageNote}</span>
                        <span className="ms-1.5 tabular-nums">
                            {replaceTemplate(dict.result.imageCount, '{count}', String(images.length))}
                        </span>
                        {!allLoaded && (
                            <span className="ms-1.5 text-[10px]" role="status" aria-live="polite">
                                {dict.result.imageLoadingProgress.replace('{loaded}', String(loadedCount)).replace('{total}', String(images.length))}
                            </span>
                        )}
                    </div>
                    <Button
                        size="xs"
                        variant="outline"
                        disabled={isPackaging || savingIndex !== null || images.length === 0}
                        onClick={handlePackageDownload}
                        className="shrink-0"
                    >
                        {isPackaging ? <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" /> : <Package className="h-3.5 w-3.5" aria-hidden="true" />}
                        <span>{isPackaging ? `${dict.result.packaging} ${packagingProgress}%` : dict.result.packageDownload}</span>
                    </Button>
                </div>
            )}

            {saveMessage ? <p data-image-save-status role="status" aria-live="polite" className="break-words text-xs leading-5 text-muted-foreground">{saveMessage}</p> : null}
            <div className={`${singleImageMode ? 'grid grid-cols-1' : 'grid grid-cols-2'} max-h-[34rem] gap-2 overflow-y-auto pe-0.5`}>
                {images.map((imageUrl, index) => {
                    const state = imageStates[index];
                    const isLoading = state?.loading ?? true;
                    const hasError = state?.error ?? false;
                    const displaySrc = state?.src ?? resolveImageSrc(imageUrl, sourceUrl);

                    return (
                        <div
                            key={index}
                            className="group relative overflow-hidden rounded-md bg-muted outline outline-1 outline-black/10 dark:outline-white/10"
                        >
                            <div className={`${singleImageMode ? 'aspect-video' : 'aspect-square'} relative flex items-center justify-center bg-muted`}>
                                {!hasError && (
                                    <Image
                                        src={displaySrc}
                                        alt={singleImageMode ? (title || dict.result.coverLabel) : replaceTemplate(dict.result.imageAlt, '{index}', String(index + 1))}
                                        fill
                                        unoptimized
                                        sizes={singleImageMode ? '(max-width: 1024px) 100vw, 720px' : '(max-width: 768px) 50vw, 33vw'}
                                        className={`object-cover transition-opacity duration-150 ${isLoading ? 'opacity-0' : 'opacity-100'}`}
                                        onLoad={() => handleImageLoad(index)}
                                        onError={() => handleImageError(index, imageUrl)}
                                    />
                                )}
                                {isLoading && (
                                    <div className="absolute inset-0 flex items-center justify-center" role="status">
                                        <Loader2 className="h-5 w-5 animate-spin text-muted-foreground" aria-hidden="true" />
                                        <span className="sr-only">{dict.result.loading}</span>
                                    </div>
                                )}
                                {!isLoading && hasError && (
                                    <div className="absolute inset-0 flex flex-col items-center justify-center px-3 text-center text-[11px] text-muted-foreground">
                                        <span>{singleImageMode ? dict.result.coverLabel : replaceTemplate(dict.result.imageIndexLabel, '{index}', String(index + 1))}</span>
                                        <span className="mt-1 opacity-70">{dict.result.loadFailed}</span>
                                    </div>
                                )}
                            </div>

                            {!isLoading && (
                                <div className="absolute bottom-1.5 end-1.5">
                                    <Button
                                        size="icon"
                                        variant="secondary"
                                        className="h-11 w-11 rounded-md bg-background/95 backdrop-blur-sm"
                                        disabled={savingIndex !== null || isPackaging}
                                        aria-busy={savingIndex === index}
                                        onClick={() => void handleDownload(index, imageUrl)}
                                        aria-label={singleImageMode ? dict.result.downloadCover : dict.result.downloadImage}
                                    >
                                        {savingIndex === index ? <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" /> : <Download className="h-3.5 w-3.5" aria-hidden="true" />}
                                    </Button>
                                </div>
                            )}

                            {!singleImageMode && (
                                <div className="absolute end-1.5 top-1.5 rounded bg-black/60 px-1.5 py-0.5 text-[10px] font-medium tabular-nums text-white">
                                    {index + 1}
                                </div>
                            )}
                        </div>
                    );
                })}
            </div>
        </div>
    );
}
