import { PreviewAudio } from '@/components/preview-video';
import type { AudioExtractTask } from '@/components/audio-tool/types';
import { useDictionary } from '@/i18n/client';
import { toast } from '@/lib/deferred-toast';
import type { UnifiedParseResult } from '@/lib/types';

import { DocumentTextActions } from './DocumentTextActions';
import { SubtitleExportPanel } from './SubtitleExportPanel';
import { ImageNoteGrid } from './ImageNoteGrid';
import {
    buildMediaPreviewUrl,
    buildPrimaryResultPreview,
    canSharePlayResult,
    type MediaPreviewRequest,
} from './media-preview';
import { ResultCardHeader } from './ResultCardHeader';
import { resolveCoverSrc } from './result-card-utils';
import { SinglePartButtons } from './SinglePartButtons';

type ResultData = NonNullable<UnifiedParseResult['data']>;

interface AudioResultPanelProps {
    result: ResultData;
    onClose: () => void;
    onOpenExtractAudio: (task: AudioExtractTask) => void;
    onRequestPreview: (request: MediaPreviewRequest) => void;
    activePreview?: MediaPreviewRequest | null;
}

export function AudioResultPanel({
    result,
    onClose,
    onOpenExtractAudio,
    onRequestPreview,
    activePreview,
}: AudioResultPanelProps) {
    const dict = useDictionary();
    const shareSourceUrl = typeof result.url === 'string' ? result.url.trim() : '';
    const canSharePlayLink = shareSourceUrl.length > 0 && canSharePlayResult(result);
    const primaryPreview = buildPrimaryResultPreview(result, { autoplay: false, preferAudio: true });
    const isActivePreviewForResult = Boolean(
        activePreview
        && primaryPreview
        && activePreview.mediaType === primaryPreview.mediaType
        && activePreview.sourceUrl === primaryPreview.sourceUrl
        && activePreview.item === primaryPreview.item
    );
    const playerPreview = isActivePreviewForResult && primaryPreview
        ? {
              ...primaryPreview,
              autoplay: activePreview?.autoplay ?? primaryPreview.autoplay,
              origin: activePreview?.origin ?? primaryPreview.origin,
          }
        : null;
    const playerUrl = playerPreview ? buildMediaPreviewUrl(playerPreview) : null;
    const coverUrl = typeof result.cover === 'string' ? result.cover.trim() : '';
    const coverSrc = coverUrl ? resolveCoverSrc(coverUrl) : '';

    const handleCopySharePlayLink = async () => {
        if (!canSharePlayLink) return;
        try {
            if (typeof window === 'undefined' || !navigator.clipboard?.writeText) {
                throw new Error('Clipboard API unavailable');
            }
            const pathnameSegments = window.location.pathname.split('/').filter((s) => s.length > 0);
            const localePrefix = pathnameSegments[0] ? `/${pathnameSegments[0]}` : '';
            const shareUrl = new URL(`${window.location.origin}${localePrefix}/play`);
            shareUrl.searchParams.set('play', shareSourceUrl);
            shareUrl.searchParams.set('autoplay', '1');
            shareUrl.searchParams.set('type', 'audio');
            await navigator.clipboard.writeText(shareUrl.toString());
            toast.success(dict.result.sharePlayLinkCopied);
        } catch (error) {
            console.error('Failed to copy share-play link:', error);
            toast.error(dict.errors.clipboardFailed, { description: dict.errors.clipboardPermission });
        }
    };

    return (
        <section className="overflow-hidden rounded-lg border bg-card">
            <ResultCardHeader
                title={result.title}
                duration={result.duration}
                canSharePlayLink={canSharePlayLink}
                onCopyShareLink={() => void handleCopySharePlayLink()}
                onClose={onClose}
            />
            <div className="space-y-2 p-2 sm:p-2.5">
                <DocumentTextActions key={result.url} title={result.title} text={result.textContent || result.desc} markdown={result.markdownContent} textScope={result.textScope} author={result.author} publishedAt={result.publishedAt} sourceUrl={result.url} />
                <SubtitleExportPanel key={`subtitles:${result.url}`} tracks={result.subtitles} title={result.title} />
                <div className={coverSrc ? 'grid gap-2.5 lg:grid-cols-[minmax(0,1fr)_minmax(300px,380px)] lg:items-start' : 'space-y-2.5'}>
                    <div className="min-w-0 space-y-2">
                        {playerPreview && playerUrl ? (
                            <div className="overflow-hidden rounded-md bg-black outline outline-1 outline-black/10 dark:outline-white/10">
                                <PreviewAudio
                                    key={`${playerUrl}:${activePreview?.attempt ?? 0}`}
                                    src={playerUrl}
                                    sourceUrl={playerPreview.sourceUrl}
                                    autoPlay={playerPreview.autoplay}
                                    className="w-full"
                                />
                            </div>
                        ) : coverSrc ? (
                            <ImageNoteGrid images={[coverSrc]} title={result.title} singleImageMode />
                        ) : null}
                    </div>
                    <aside className="min-w-0 lg:sticky lg:top-2.5">
                        <SinglePartButtons
                            result={result}
                            onOpenExtractAudio={onOpenExtractAudio}
                            onOpenHlsDownload={() => {}}
                            onRequestPreview={onRequestPreview}
                        />
                    </aside>
                </div>
            </div>
        </section>
    );
}