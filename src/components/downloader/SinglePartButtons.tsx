import { Download, Headphones, MonitorPlay } from 'lucide-react';

import type { AudioExtractTask } from '@/components/audio-tool/types';
import type { HlsDownloadDialogRequest } from '@/components/hls-download-dialog';
import type { MediaPreviewRequest } from '@/components/downloader/media-preview';
import { useDictionary } from '@/i18n/client';
import { isHlsPlaylistUrl } from '@/lib/hls-playback';
import type { UnifiedParseResult } from '@/lib/types';
import { getProxiedDownloadUrl } from '@/lib/utils';

import { AdvancedDownloadOptions } from './AdvancedDownloadOptions';
import type { DownloadScope } from './collection-download-scope';
import { MediaActionIconButton } from './MediaActionIconButton';
import { canPreviewResultAudio, canPreviewResultVideo } from './media-preview';
import { getResultMediaActions } from './result-card-visibility';
import { AudioDownloadIcon, VideoDownloadIcon } from './CustomIcons';

function getActionRowClass(actionCount: number) {
    return actionCount >= 2 ? 'grid-cols-2' : 'grid-cols-1';
}

function toBrowserAbsoluteUrl(value: string): string {
    if (typeof window === 'undefined') return value;
    try {
        return new URL(value, window.location.origin).toString();
    } catch {
        return value;
    }
}

export function SinglePartButtons({
    result,
    downloadScope = 'result',
    previewItem,
    onOpenExtractAudio,
    onOpenHlsDownload,
    onRequestPreview,
}: {
    result: NonNullable<UnifiedParseResult['data']>;
    downloadScope?: DownloadScope;
    previewItem?: string;
    onOpenExtractAudio: (task: AudioExtractTask) => void;
    onOpenHlsDownload: (request: HlsDownloadDialogRequest) => void;
    onRequestPreview: (request: MediaPreviewRequest) => void;
}) {
    const dict = useDictionary();
    const previewSourceUrl = typeof result.url === 'string' ? result.url.trim() : '';
    const rawVideoDownloadUrl = result.downloadVideoUrl || result.originDownloadVideoUrl;
    const rawAudioDownloadUrl = result.downloadAudioUrl || result.originDownloadAudioUrl || null;
    const { videoAction, audioAction } = getResultMediaActions({
        videoAudioMode: result.videoAudioMode,
        mediaActions: result.mediaActions,
        videoDownloadUrl: rawVideoDownloadUrl,
        audioDownloadUrl: rawAudioDownloadUrl,
        originDownloadVideoUrl: result.originDownloadVideoUrl,
        originDownloadAudioUrl: result.originDownloadAudioUrl,
    });

    const isAudioOnly = result.kind === 'audio'
        || result.noteType === 'audio'
        || result.videoAudioMode === 'pure_music';
    const isImageWithAudio = result.noteType === 'image' && Boolean(rawAudioDownloadUrl);
    const showStandaloneAudioAction = isAudioOnly || isImageWithAudio;
    const isVideoResult = !isAudioOnly && result.noteType !== 'image';
    const showVideoPreview = isVideoResult && previewSourceUrl.length > 0 && canPreviewResultVideo(result);
    const showAudioPreview = previewSourceUrl.length > 0 && canPreviewResultAudio(result);
    const showBrowserHlsDownload = isVideoResult && (
        videoAction === 'browser-hls-download'
        || (videoAction === 'hide' && isHlsPlaylistUrl(result.originDownloadVideoUrl))
    );
    const showDirectVideoAction = Boolean(result.directFile) && isVideoResult
        && videoAction === 'direct-download' && Boolean(rawVideoDownloadUrl);
    const previewActionCount = Number(showVideoPreview) + Number(showAudioPreview);
    const previewTitle = result.title || result.desc || 'Media';

    const openBrowserHlsDownload = () => {
        const workerPlaylistUrl = result.downloadVideoUrl;
        if (!workerPlaylistUrl) return;
        const absolutePlaylistUrl = toBrowserAbsoluteUrl(workerPlaylistUrl);
        onOpenHlsDownload({
            sourceUrl: result.url || result.originDownloadVideoUrl || absolutePlaylistUrl,
            resolvedPlaylistUrl: absolutePlaylistUrl,
            title: result.title || result.desc || 'Media',
        });
    };

    const downloadDirect = (url: string) => {
        const anchor = document.createElement('a');
        anchor.href = getProxiedDownloadUrl(url);
        anchor.download = '';
        anchor.style.display = 'none';
        document.body.appendChild(anchor);
        anchor.click();
        anchor.remove();
    };

    const handleStandaloneAudioAction = () => {
        if (audioAction === 'extract-audio' && rawVideoDownloadUrl) {
            onOpenExtractAudio({
                action: 'extract-audio',
                title: result.title || result.desc || undefined,
                sourceUrl: result.url || null,
                videoUrl: getProxiedDownloadUrl(rawVideoDownloadUrl),
                audioUrl: rawAudioDownloadUrl ? getProxiedDownloadUrl(rawAudioDownloadUrl) : null,
                mediaActions: result.mediaActions,
            });
            return;
        }

        if (rawAudioDownloadUrl) downloadDirect(rawAudioDownloadUrl);
    };

    return (
        <div className="space-y-2.5">
            {previewActionCount > 0 && (
                <div className={`grid ${getActionRowClass(previewActionCount)} gap-1.5`}>
                    {showVideoPreview && (
                        <MediaActionIconButton
                            label={dict.result.playVideo}
                            icon={MonitorPlay}
                            variant="secondary"
                            className="h-auto min-h-11 w-full min-w-0 whitespace-normal text-[13px] sm:min-h-10 [&>span]:text-clip [&>span]:whitespace-normal [&>span]:break-words"
                            onClick={() => onRequestPreview({
                                mediaType: 'video',
                                sourceUrl: previewSourceUrl,
                                directUrl: result.directFile ? rawVideoDownloadUrl : undefined,
                                title: previewTitle,
                                item: previewItem,
                                autoplay: true,
                            })}
                        />
                    )}
                    {showAudioPreview && (
                        <MediaActionIconButton
                            label={dict.result.playAudio}
                            icon={Headphones}
                            variant="secondary"
                            className="h-auto min-h-11 w-full min-w-0 whitespace-normal text-[13px] sm:min-h-10 [&>span]:text-clip [&>span]:whitespace-normal [&>span]:break-words"
                            onClick={() => onRequestPreview({
                                mediaType: 'audio',
                                sourceUrl: previewSourceUrl,
                                directUrl: result.directFile ? rawAudioDownloadUrl : undefined,
                                title: previewTitle,
                                item: previewItem,
                                autoplay: true,
                            })}
                        />
                    )}
                </div>
            )}

            {showBrowserHlsDownload && (
                <MediaActionIconButton
                    label={dict.result.browserDownloadVideo}
                    icon={Download}
                    variant="outline"
                    className="h-auto min-h-11 w-full min-w-0 whitespace-normal text-[13px] sm:min-h-10 [&>span]:text-clip [&>span]:whitespace-normal [&>span]:break-words"
                    onClick={openBrowserHlsDownload}
                />
            )}

            {showStandaloneAudioAction && audioAction !== 'hide' && (
                <MediaActionIconButton
                    label={audioAction === 'extract-audio' ? dict.extractAudio.button : dict.result.downloadAudio}
                    icon={AudioDownloadIcon}
                    variant="default"
                    className="h-auto min-h-11 w-full min-w-0 whitespace-normal text-[13px] sm:min-h-10 [&>span]:text-clip [&>span]:whitespace-normal [&>span]:break-words"
                    onClick={handleStandaloneAudioAction}
                />
            )}

            {/* A verified direct file needs no fake quality selector or
                remote parser/FFmpeg round trip. Preserve the original bytes. */}
            {showDirectVideoAction && rawVideoDownloadUrl && (
                <MediaActionIconButton
                    label={dict.result.downloadVideo}
                    icon={VideoDownloadIcon}
                    variant="default"
                    className="h-auto min-h-11 w-full min-w-0 whitespace-normal text-[13px] sm:min-h-10 [&>span]:text-clip [&>span]:whitespace-normal [&>span]:break-words"
                    onClick={() => downloadDirect(rawVideoDownloadUrl)}
                />
            )}

            {isVideoResult && result.videoAudioMode === 'separate' && videoAction === 'merge-then-download' &&
                rawVideoDownloadUrl && rawAudioDownloadUrl && !showVideoPreview && (
                    <p data-separate-preview-notice className="text-xs leading-relaxed text-muted-foreground">{dict.result.separateTrackPreviewNotice}</p>
            )}
            {result.directFile?.rangeSupported === false && (
                <p className="text-xs text-muted-foreground">{dict.result.directFileFullOnly}</p>
            )}

            {isVideoResult && !result.directFile && (
                <div className="border-t pt-3">
                    <AdvancedDownloadOptions result={result} scope={downloadScope} />
                </div>
            )}
        </div>
    );
}
