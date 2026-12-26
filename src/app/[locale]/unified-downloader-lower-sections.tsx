'use client';

import type { LocalStorageUpdateResult } from '@/lib/local-storage-cell';

import type { ReactNode, RefObject } from 'react';
import dynamic from 'next/dynamic';
import type { AudioExtractTask } from '@/components/audio-tool/types';
import type { MediaPreviewRequest } from '@/components/downloader/media-preview';
import type { UnifiedParseResult } from '@/lib/types';
import { ResultCard } from '@/components/downloader/ResultCard';
import { useDictionary } from '@/i18n/client';
import type { RecentParseRecord } from './download-history';

const DownloadHistory = dynamic(
    () => import('./download-history').then((m) => m.DownloadHistory),
    { ssr: false }
);

interface UnifiedDownloaderLowerSectionsProps {
    parseResult: UnifiedParseResult['data'] | null;
    onCloseParseResult: () => void;
    onOpenExtractAudio: (task: AudioExtractTask) => void;
    onRequestPreview: (request: MediaPreviewRequest) => void;
    onClearPreview: () => void;
    onReparse?: (source: string) => void;
    activePreview?: MediaPreviewRequest | null;
    batchWorkbench?: ReactNode;
    mobileAd?: ReactNode;
    mobileGuides?: ReactNode;
    downloadHistory: RecentParseRecord[];
    clearHistory: () => Promise<LocalStorageUpdateResult>;
    onRedownload: (url: string) => void;
    historyRef: RefObject<HTMLDivElement | null>;
    historyHydrated: boolean;
}

export function UnifiedDownloaderLowerSections({
    parseResult,
    onCloseParseResult,
    onOpenExtractAudio,
    onRequestPreview,
    onClearPreview,
    onReparse,
    activePreview,
    batchWorkbench,
    mobileAd,
    mobileGuides,
    downloadHistory,
    clearHistory,
    onRedownload,
    historyRef,
    historyHydrated,
}: UnifiedDownloaderLowerSectionsProps) {
    // These records are created when parsing succeeds. Keep the prop/storage
    // shape stable for compatibility, but never treat them as proof that a file
    // was downloaded; Local Engine download archive owns that responsibility.
    const hasRecentParses = downloadHistory.length > 0;
    const dict = useDictionary();

    return (
        <div className="space-y-3">
            {parseResult && (
                <section aria-live="polite">
                    <ResultCard
                        result={parseResult}
                        onClose={onCloseParseResult}
                        onOpenExtractAudio={onOpenExtractAudio}
                        onRequestPreview={onRequestPreview}
                        onClearPreview={onClearPreview}
                        onReparse={onReparse}
                        activePreview={activePreview}
                    />
                </section>
            )}

            {batchWorkbench}

            <section ref={historyRef} tabIndex={-1} aria-label={dict.history.title} className="scroll-mt-20 rounded-md outline-none focus-visible:ring-2 focus-visible:ring-ring">
                {hasRecentParses ? (
                    <DownloadHistory
                        downloadHistory={downloadHistory}
                        clearHistory={clearHistory}
                        onRedownload={onRedownload}
                    />
                ) : !historyHydrated ? (
                    <div className="min-h-[48px]" aria-hidden />
                ) : null}
            </section>

            {mobileAd && (
                <div data-mobile-ad-region className="lg:hidden overflow-hidden rounded-lg has-[[data-ad-slot-collapsed=true]]:hidden">
                    {mobileAd}
                </div>
            )}

            {mobileGuides && <div className="flex flex-col gap-3 lg:hidden">{mobileGuides}</div>}
        </div>
    );
}
