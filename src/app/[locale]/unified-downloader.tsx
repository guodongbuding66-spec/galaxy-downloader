'use client';

import { startTransition, useCallback, useEffect, useRef, useState, useSyncExternalStore, type ReactNode } from 'react';
import dynamic from 'next/dynamic';
import { usePathname, useSearchParams } from 'next/navigation';
import { Button } from '@/components/ui/button';
import { Textarea } from '@/components/ui/textarea';

import { toast } from '@/lib/deferred-toast';
import { DeferredAudioExtractDialog } from '@/components/deferred-audio-extract-dialog';
import { useTopBarActions } from '@/components/layout/top-bar-actions';
import type { AudioExtractTask } from '@/components/audio-tool/types';
import type { MediaPreviewRequest } from '@/components/downloader/media-preview';
import { buildResultPreviewForSelection } from '@/components/downloader/media-preview';
import { LocalEngineSetupHint } from '@/components/downloader/LocalEngineSetupHint';
import { BatchWorkbench } from '@/components/downloader/BatchWorkbench';
import {
    AlertCircle,
    ArrowUp,
    CheckCircle2,
    ChevronDown,
    ClipboardPaste,
    Info,
    Loader2,
    PackageCheck,
    X,
} from 'lucide-react';

import type { DownloadRecord } from './download-history';
import { useLocalStorageState } from '@/hooks/use-local-storage-state';
import { useInstallPrompt } from '@/hooks/use-install-prompt';
import type { UnifiedParseResult } from '@/lib/types';
import { readRecentParseHistory } from '@/lib/recent-parse-history';
import { DOWNLOAD_HISTORY_STORAGE_KEY } from '@/lib/constants';
import { useDictionary } from '@/i18n/client';
import { isApiRequestError, resolveApiErrorMessage } from '@/lib/api-errors';
import { normalizePlatform } from '@/lib/platforms';
import { getParsedResultStatus } from '@/lib/parse-result-label';
import { isUnifiedParseRefreshRequired, requestUnifiedParse } from '@/lib/unified-parse';

const ContentCollectionWorkbench = dynamic(() => import('@/components/downloader/ContentCollectionWorkbench').then(m => m.ContentCollectionWorkbench), { ssr: false });

const UnifiedDownloaderLowerSections = dynamic(
    () => import('./unified-downloader-lower-sections').then((m) => m.UnifiedDownloaderLowerSections),
    { ssr: false }
);

interface UnifiedDownloaderProps {
    leftRail?: ReactNode;
    rightRail?: ReactNode;
    mobileAd?: ReactNode;
    mobileGuides?: ReactNode;
    heroMeta?: ReactNode;
    footer?: ReactNode;
}

interface ActivePreview extends MediaPreviewRequest {
    origin: 'share' | 'result' | 'user';
}

type WorkbenchCopy = {
    inputLabel: string;
    clearInput: string;
    pageDescription: string;
    recoveryMessage: string;
    recoveryAction: string;
    helperTitle: string;
    helperDescription: string;
    helperPreparing: string;
    historyMemoryOnly: string;
};

const WORKBENCH_COPY: Record<string, WorkbenchCopy> = {
    zh: {
        inputLabel: '媒体链接或分享文本',
        clearInput: '清空链接',
        pageDescription: '直接粘贴公开链接即可尝试在线解析视频、音频、图文及 M3U8/HLS；部分平台和本机下载功能可配合 Galaxy Local Engine 使用。',
        recoveryMessage: '页面脚本正在加载。若长时间停在准备输入状态，请重新加载页面；无需先安装本地引擎。',
        recoveryAction: '重新加载页面',
        helperTitle: '工具与平台说明',
        helperDescription: '历史记录、平台说明和辅助工具按需展开。',
        helperPreparing: '正在准备工具与平台目录，加载完成后可展开。',
        historyMemoryOnly: '本次解析记录仅保存在当前页面会话中，浏览器无法安全同步持久化历史。',
    },
    'zh-tw': {
        inputLabel: '媒體連結或分享文字',
        clearInput: '清空連結',
        pageDescription: '直接貼上公開連結即可嘗試線上解析影片、音訊、圖文及 M3U8/HLS；部分平台與本機下載功能可搭配 Galaxy Local Engine 使用。',
        recoveryMessage: '頁面程式正在載入。若長時間停在準備輸入狀態，請重新載入頁面；無需先安裝本機引擎。',
        recoveryAction: '重新載入頁面',
        helperTitle: '工具與平台說明',
        helperDescription: '歷史記錄、平台說明與輔助工具按需展開。',
        helperPreparing: '正在準備工具與平台目錄，載入完成後可展開。',
        historyMemoryOnly: '本次解析記錄僅保存在目前頁面的工作階段中，瀏覽器無法安全同步持久化歷史。',
    },
    en: {
        inputLabel: 'Media URL or shared text',
        clearInput: 'Clear link',
        pageDescription: 'Paste a public link to try online parsing for video, audio, image posts, and M3U8/HLS. Galaxy Local Engine is available for platforms and downloads that need it.',
        recoveryMessage: 'The page is still loading. If the input stays unavailable, reload the page. You do not need to install Local Engine first.',
        recoveryAction: 'Reload page',
        helperTitle: 'Tools and platform notes',
        helperDescription: 'History, platform notes and secondary tools stay collapsed until needed.',
        helperPreparing: 'Preparing tools and the platform directory. Open when ready.',
        historyMemoryOnly: 'This parse history is saved in this page session only; safe persistent history synchronization is unavailable.',
    },
    ja: {
        inputLabel: 'メディアURLまたは共有テキスト',
        clearInput: 'リンクを消去',
        pageDescription: '公開リンクを貼り付けて動画・音声・画像投稿・M3U8/HLS をオンラインで解析できます。一部のサイトやローカル保存には Galaxy Local Engine を利用できます。',
        recoveryMessage: 'ページを読み込んでいます。入力欄が長時間使えない場合は、ページを再読み込みしてください。先に Local Engine をインストールする必要はありません。',
        recoveryAction: 'ページを再読み込み',
        helperTitle: 'ツールとプラットフォーム情報',
        helperDescription: '履歴や補助ツールは必要なときだけ展開できます。',
        helperPreparing: 'ツールとプラットフォーム一覧を準備中です。読み込み後に展開できます。',
        historyMemoryOnly: 'この解析履歴は現在のページのセッションにのみ保存されます。安全な履歴同期は利用できません。',
    },
    es: {
        inputLabel: 'URL del medio o texto compartido',
        clearInput: 'Borrar enlace',
        pageDescription: 'Pega un enlace público para intentar analizar vídeos, audio, publicaciones con imágenes y M3U8/HLS en línea. Puedes usar Galaxy Local Engine para los sitios y descargas que lo necesiten.',
        recoveryMessage: 'La página se está cargando. Si el campo sigue inactivo, vuelve a cargar la página. No tienes que instalar Local Engine primero.',
        recoveryAction: 'Recargar página',
        helperTitle: 'Herramientas y notas de plataformas',
        helperDescription: 'El historial y las herramientas secundarias permanecen plegados hasta que los necesites.',
        helperPreparing: 'Preparando herramientas y directorio. Podrás abrirlos cuando estén listos.',
        historyMemoryOnly: 'Este historial de análisis se guarda solo en la sesión de esta página; la sincronización persistente segura no está disponible.',
    },
    ru: {
        inputLabel: 'Ссылка на медиа или текст публикации',
        clearInput: 'Очистить ссылку',
        pageDescription: 'Вставьте общедоступную ссылку для онлайн-анализа видео, аудио, изображений и M3U8/HLS. Galaxy Local Engine доступен для платформ и загрузок, которым он нужен.',
        recoveryMessage: 'Страница загружается. Если поле долго недоступно, перезагрузите страницу. Предварительная установка Local Engine не нужна.',
        recoveryAction: 'Перезагрузить страницу',
        helperTitle: 'Инструменты и сведения о платформах',
        helperDescription: 'История и вспомогательные инструменты раскрываются только при необходимости.',
        helperPreparing: 'Подготовка инструментов и каталога. Их можно открыть после загрузки.',
        historyMemoryOnly: 'История этого разбора сохранена только в сеансе текущей страницы: безопасная синхронизация истории недоступна.',
    },
};

function resolveWorkbenchCopy(pathname: string | null): WorkbenchCopy {
    const locale = pathname?.split('/').filter(Boolean)[0] || 'en';
    return WORKBENCH_COPY[locale] || WORKBENCH_COPY.en;
}

// The server-rendered form is visible before its React event handlers exist.
// Keep it non-editable until this hydration snapshot changes on the client.
const subscribeToHydration = () => () => {};
const getClientSnapshot = () => true;
const getServerSnapshot = () => false;

// All deliberate page navigation uses the same motion policy and moves focus
// to the visible destination rather than leaving it on the initiating control.
function focusAndScrollPage(target: HTMLElement | null, top: number) {
    target?.focus({ preventScroll: true });
    const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    window.scrollTo({ top: Math.max(0, top), behavior: reducedMotion ? 'instant' : 'smooth' });
}


export function UnifiedDownloader({
    leftRail,
    rightRail,
    mobileAd,
    heroMeta,
    footer,
}: UnifiedDownloaderProps) {
    const dict = useDictionary();
    const { setActions: setTopBarActions } = useTopBarActions();
    const pathname = usePathname();
    const workbenchCopy = resolveWorkbenchCopy(pathname);
    const searchParams = useSearchParams();
    const formReady = useSyncExternalStore(subscribeToHydration, getClientSnapshot, getServerSnapshot);
    const [url, setUrl] = useState('');
    const [loading, setLoading] = useState(false);
    const [isCoolingDown, setIsCoolingDown] = useState(false);
    const [error, setError] = useState('');
    const [inputFeedback, setInputFeedback] = useState<{kind: 'status' | 'alert'; text: string; detail?: string} | null>(null);
    const lastParseTimeRef = useRef<number>(0);
    const [audioToolMounted, setAudioToolMounted] = useState(false);
    const [audioToolOpen, setAudioToolOpen] = useState(false);
    const [audioToolEntry, setAudioToolEntry] = useState<'toolbar' | 'result'>('toolbar');
    const [audioToolTask, setAudioToolTask] = useState<AudioExtractTask | null>(null);
    const [parseResult, setParseResult] = useState<UnifiedParseResult['data'] | null>(null);
    const [activePreview, setActivePreview] = useState<ActivePreview | null>(null);
    const [showBackToTop, setShowBackToTop] = useState(false);
    const historyRef = useRef<HTMLDivElement>(null);
    const pageHeadingRef = useRef<HTMLHeadingElement>(null);
    const urlInputRef = useRef<HTMLTextAreaElement>(null);
    const sharedRequest = useRef<{ key: string; promise: ReturnType<typeof requestUnifiedParse>; controller: AbortController; settled: boolean } | null>(null);
    const manualRequest = useRef<AbortController | null>(null);
    const inputRevision = useRef(0);
    const requestId = useRef(0);
    useEffect(() => () => {
        requestId.current += 1;
        manualRequest.current?.abort();
        manualRequest.current = null;
    }, []);

    // Editing, clearing or replacing a link is an explicit change of intent.
    // Invalidate before aborting so even an already-resolved stale response
    // cannot publish a different product, toast or history record.
    const replaceInput = useCallback((nextUrl: string) => {
        inputRevision.current += 1;
        requestId.current += 1;
        const manual = manualRequest.current;
        const shared = sharedRequest.current;
        if (manual || (shared && !shared.settled)) {
            manualRequest.current = null;
            manual?.abort();
            if (shared && !shared.settled) {
                shared.settled = true;
                shared.controller.abort();
            }
            setLoading(false);
        }
        setUrl(nextUrl);
        setError('');
        setInputFeedback(null);
        setParseResult(null);
        setActivePreview(null);
    }, []);

    const [downloadHistory, setDownloadHistory, historyHydrated] = useLocalStorageState<DownloadRecord[]>(DOWNLOAD_HISTORY_STORAGE_KEY, {
        defaultValue: [], decode: readRecentParseHistory
    });
    const { canPrompt, promptInstall, dismiss } = useInstallPrompt();
    const hasPromptedInstall = useRef(false);
    const historyMemoryNotice = useRef(false);
    const addToHistory = useCallback((record: DownloadRecord) => {
        void setDownloadHistory(prev => readRecentParseHistory([record, ...prev])).then(result => {
            if (result === 'persisted') historyMemoryNotice.current = false;
            else if (!historyMemoryNotice.current) {
                historyMemoryNotice.current = true;
                toast.warning(workbenchCopy.historyMemoryOnly);
            }
        });
    }, [setDownloadHistory, workbenchCopy.historyMemoryOnly]);

    const clearDownloadHistory = () => setDownloadHistory([], { clear: true });

    const openToolbarAudioTool = useCallback(() => {
        setAudioToolMounted(true);
        setAudioToolEntry('toolbar');
        setAudioToolTask(null);
        setAudioToolOpen(true);
    }, []);

    const openResultAudioExtract = (task: AudioExtractTask) => {
        setAudioToolMounted(true);
        setAudioToolEntry('result');
        setAudioToolTask(task);
        setAudioToolOpen(true);
    };

    const publishResult = useCallback((videoUrl: string, apiResult: Awaited<ReturnType<typeof requestUnifiedParse>>) => {
        const normalizedData = {
            ...apiResult.data,
            platform: normalizePlatform(apiResult.data.platform),
        };
        const platformCode = normalizedData.platform;
        const displayTitle = normalizedData.title || normalizedData.desc || dict.history.unknownTitle;
        const nextRecord: DownloadRecord = {
            url: normalizedData.url || videoUrl,
            title: displayTitle,
            timestamp: Date.now(),
            platform: platformCode
        };

        startTransition(() => {
            setParseResult(normalizedData);
            addToHistory(nextRecord);
        });

        if (canPrompt && !hasPromptedInstall.current) {
            hasPromptedInstall.current = true;
            toast(dict.toast.installTitle, {
                description: dict.toast.installDescription,
                duration: 10000,
                action: {
                    label: dict.toast.installAction,
                    onClick: promptInstall,
                },
                onDismiss: dismiss,
            });
        }
        return normalizedData;
    }, [addToHistory, canPrompt, dict, dismiss, promptInstall]);

    const closeParseResult = () => {
        setParseResult(null);
        setActivePreview(null);
    };

    const previewAttempt = useRef(0);
    const openResultPreview = useCallback((request: MediaPreviewRequest) => {
        setActivePreview({
            ...request,
            attempt: ++previewAttempt.current,
            autoplay: request.autoplay ?? false,
            origin: request.origin ?? 'result',
        });
    }, [setActivePreview]);

    const handleSubmit = async (e: React.FormEvent) => {
        e.preventDefault();
        await submitParse(url);
    };

    const submitParse = async (input: string) => {
        if (!formReady || loading || manualRequest.current) return;
        setInputFeedback(null);
        if (!input.trim()) {
            setError(dict.errors.emptyUrl);
            return;
        }

        if (isUnifiedParseRefreshRequired()) {
            setError(dict.errors.api.PAGE_PARSE_LIMIT);
            return;
        }

        const now = Date.now();
        if (now - lastParseTimeRef.current < 3000) {
            return;
        }
        lastParseTimeRef.current = now;
        setIsCoolingDown(true);
        setTimeout(() => setIsCoolingDown(false), 3000);

        setLoading(true);
        setError('');
        setParseResult(null);
        setActivePreview(null);

        inputRevision.current += 1;
        const turn = ++requestId.current;
        const controller = new AbortController();
        manualRequest.current = controller;
        try {
            const result = await requestUnifiedParse(input.trim(), controller.signal);
            if (turn !== requestId.current) return;
            publishResult(input.trim(), result);
            setUrl(current => current === input ? '' : current);
        } catch (err) {
            if (turn !== requestId.current) return;
            if (isApiRequestError(err)) {
                console.error('Unified parse request failed', {
                    code: err.code,
                    status: err.status,
                    requestId: err.requestId,
                    details: err.details,
                });
            }

            const errorMessage = resolveApiErrorMessage(err, dict);
            setError(errorMessage);
            toast.error(dict.errors.downloadFailed, {
                description: errorMessage
            });
        } finally {
            if (manualRequest.current === controller) {
                manualRequest.current = null;
                if (requestId.current === turn) setLoading(false);
            }
        }
    };

    const handleRedownload = (url: string) => {
        replaceInput(url);
        setInputFeedback({kind: 'status', text: dict.toast.linkFilledForRedownload, detail: dict.toast.clickToRedownloadDesc});
        focusAndScrollPage(urlInputRef.current, 0);
    };

    const sharedPlaySourceUrl = searchParams.get('play')?.trim() ?? '';
    const sharedAutoplayRequested = searchParams.get('autoplay') === '1';
    const sharedPlayItem = searchParams.get('item')?.trim() || undefined;
    const sharedPlayType = searchParams.get('type') === 'audio'
        ? 'audio'
        : searchParams.get('type') === 'video'
            ? 'video'
            : undefined;
    const hasDownloadHistory = downloadHistory.length > 0;
    const showHistoryShortcut = historyHydrated && hasDownloadHistory;
    const scrollToHistory = useCallback(() => {
        const section = historyRef.current;
        if (!section) return;
        // The actual header height includes the viewport's safe-area padding;
        // do not bury the destination under an assumed fixed offset. If the
        // lazy history component has not mounted, the named region is still
        // a keyboard destination and the next Tab reaches its trigger.
        const target = section.querySelector<HTMLElement>('[data-recent-parse-trigger]') ?? section;
        const headerBottom = document.querySelector<HTMLElement>('[data-app-top-bar]')?.getBoundingClientRect().bottom ?? 0;
        const top = target.getBoundingClientRect().top + window.scrollY - Math.max(0, headerBottom) - 12;
        focusAndScrollPage(target, top);
    }, []);

    useEffect(() => {
        setTopBarActions({
            showHistoryShortcut,
            onHistoryClick: scrollToHistory,
            showAudioTool: true,
            onAudioToolClick: openToolbarAudioTool,
        });

        return () => {
            setTopBarActions({});
        };
    }, [
        openToolbarAudioTool,
        scrollToHistory,
        setTopBarActions,
        showHistoryShortcut,
    ]);

    useEffect(() => {
        if (!sharedPlaySourceUrl) {
            if (sharedRequest.current) {
                const previous = sharedRequest.current;
                sharedRequest.current = null;
                if (!previous.settled) {
                    previous.settled = true;
                    previous.controller.abort();
                }
                if (!manualRequest.current) setLoading(false);
            }
            return;
        }

        const taskKey = [
            sharedPlaySourceUrl,
            sharedPlayItem ?? '',
            sharedPlayType ?? '',
            sharedAutoplayRequested ? '1' : '0',
        ].join('::');
        let task = sharedRequest.current;
        if (!task || task.key !== taskKey) {
            if (task && !task.settled) {
                task.settled = true;
                task.controller.abort();
            }
            manualRequest.current?.abort();
            manualRequest.current = null;
            const controller = new AbortController();
            task = { key: taskKey, promise: requestUnifiedParse(sharedPlaySourceUrl, controller.signal), controller, settled: false };
            inputRevision.current += 1;
            sharedRequest.current = task;
            setLoading(true);
            setError('');
            setParseResult(null);
            setUrl(sharedPlaySourceUrl);
            setActivePreview(null);
        } else if (task.settled) {
            return;
        }
        const currentTask = task;
        const turn = ++requestId.current;
        let cancelled = false;
        const runSharedPlayback = async () => {
            try {
                const result = await currentTask.promise;
                if (cancelled || turn !== requestId.current) return;
                const parsed = publishResult(sharedPlaySourceUrl, result);

                const sharePreview = buildResultPreviewForSelection(parsed, {
                    item: sharedPlayItem,
                    mediaType: sharedPlayType,
                    autoplay: sharedAutoplayRequested,
                });

                setActivePreview(sharePreview ? {
                    ...sharePreview,
                    origin: 'share',
                } : null);
            } catch (err) {
                if (cancelled || turn !== requestId.current) {
                    return;
                }

                if (isApiRequestError(err)) {
                    console.error('Shared playback parse failed', {
                        code: err.code,
                        status: err.status,
                        requestId: err.requestId,
                        details: err.details,
                    });
                }

                const errorMessage = resolveApiErrorMessage(err, dict);
                setError(errorMessage);
                toast.error(dict.errors.downloadFailed, {
                    description: errorMessage,
                });
            } finally {
                if (!cancelled && turn === requestId.current) {
                    currentTask.settled = true;
                    setLoading(false);
                }
            }
        };

        void runSharedPlayback();

        return () => {
            cancelled = true;
        };
    }, [
        dict,
        publishResult,
        sharedAutoplayRequested,
        sharedPlayItem,
        sharedPlaySourceUrl,
        sharedPlayType,
    ]);

    useEffect(() => {
        let idleId: number | null = null;
        let timerId: ReturnType<typeof setTimeout> | null = null;

        const preloadInteractiveChunks = () => {
            void import('./unified-downloader-lower-sections');
        };

        if (typeof window !== 'undefined' && 'requestIdleCallback' in window) {
            idleId = window.requestIdleCallback(() => {
                preloadInteractiveChunks();
            }, { timeout: 3000 });
        } else {
            timerId = setTimeout(() => {
                preloadInteractiveChunks();
            }, 1200);
        }

        return () => {
            if (idleId !== null && 'cancelIdleCallback' in window) {
                window.cancelIdleCallback(idleId);
            }
            if (timerId !== null) {
                clearTimeout(timerId);
            }
        };
    }, []);

    const returnToPageTop = useCallback(() => {
        // The floating control becomes hidden near the top. Move focus to an
        // actual visible destination first, then honor the user's motion
        // preference for the scroll itself (CSS alone does not override an
        // explicit smooth scrollTo call).
        focusAndScrollPage(pageHeadingRef.current, 0);
    }, []);

    useEffect(() => {
        let frame: number | null = null;

        const updateVisibility = () => {
            frame = null;
            const shouldShow = window.scrollY > 800;
            setShowBackToTop((prev) => (prev === shouldShow ? prev : shouldShow));
        };

        const handleScroll = () => {
            if (frame === null) frame = window.requestAnimationFrame(updateVisibility);
        };

        handleScroll();
        window.addEventListener('scroll', handleScroll, { passive: true });

        return () => {
            window.removeEventListener('scroll', handleScroll);
            if (frame !== null) window.cancelAnimationFrame(frame);
        };
    }, []);

    const parsedStatus = parseResult ? getParsedResultStatus(parseResult, dict) : null;

    return (
        <div className="min-h-screen flex flex-col bg-background">
            <DeferredAudioExtractDialog
                mounted={audioToolMounted}
                open={audioToolOpen}
                onOpenChange={(nextOpen) => {
                    setAudioToolOpen(nextOpen);
                    if (!nextOpen) {
                        setAudioToolTask(null);
                        setAudioToolEntry('toolbar');
                    }
                }}
                entry={audioToolEntry}
                autoExtractTask={audioToolTask}
            />

            <main id="main-content" className="flex-1 px-3 py-4 sm:px-6 lg:px-8">
                <div className="mx-auto grid w-full max-w-[1440px] min-w-0 gap-4 xl:grid-cols-[minmax(0,1fr)_300px] xl:items-start">
                    <div className="min-w-0 space-y-4">
                    <section data-link-intake className="rounded-xl border bg-card p-3 sm:p-5">
                        <div className="flex min-w-0 flex-col gap-2.5">
                            <div className="flex min-w-0 flex-col gap-1.5">
                                <h1 ref={pageHeadingRef} tabIndex={-1} className="break-words rounded-sm text-[22px] font-semibold leading-tight tracking-tight outline-none focus-visible:ring-2 focus-visible:ring-ring sm:text-[28px]">
                                    {dict.unified.pageTitle}
                                </h1>
                                <p className="min-w-0 max-w-3xl text-[13px] leading-5 text-muted-foreground sm:text-sm sm:leading-6">
                                    {workbenchCopy.pageDescription}
                                </p>
                            </div>
                        </div>

                        <form onSubmit={handleSubmit} aria-busy={!formReady} className="mt-4">
                            <label htmlFor="url" className="mb-1.5 block text-[13px] font-medium leading-5">
                                {workbenchCopy.inputLabel}
                            </label>
                            <div className="grid items-stretch gap-2 lg:grid-cols-[minmax(0,1fr)_auto]">
                                <div data-link-input-surface className="relative min-w-0 rounded-lg border border-input bg-background transition-[border-color,box-shadow] duration-120 focus-within:border-ring/60 focus-within:ring-2 focus-within:ring-ring/15 motion-reduce:transition-none">
                                    <Textarea
                                        id="url"
                                        ref={urlInputRef}
                                        value={url}
                                        disabled={!formReady}
                                        onChange={(e) => replaceInput(e.target.value)}
                                        placeholder={formReady ? dict.unified.placeholder : dict.form.preparing}
                                        required
                                        className="min-h-[56px] resize-none border-0 bg-transparent py-3 pe-14 ps-3 text-base leading-6 shadow-none focus-visible:ring-0 sm:pe-12 sm:text-sm"
                                    />
                                    <Button
                                        type="button"
                                        variant="ghost"
                                        size="icon"
                                        data-link-paste
                                        className="absolute end-1 top-1 h-11 w-11 rounded-md text-muted-foreground hover:text-foreground sm:end-1.5 sm:top-1.5 sm:h-9 sm:w-9"
                                        aria-label={dict.form.pasteButton}
                                        title={dict.form.pasteButton}
                                        disabled={!formReady}
                                        onClick={async () => {
                                            const revision = inputRevision.current;
                                            try {
                                                const text = await navigator.clipboard.readText();
                                                if (revision !== inputRevision.current) return;
                                                replaceInput(text);
                                                setInputFeedback({kind: 'status', text: dict.toast.linkFilled});
                                            } catch (err) {
                                                if (revision !== inputRevision.current) return;
                                                console.error('Failed to read clipboard:', err);
                                                setInputFeedback({kind: 'alert', text: dict.errors.clipboardFailed, detail: dict.errors.clipboardPermission});
                                            }
                                        }}
                                    >
                                        <ClipboardPaste className="h-4 w-4" aria-hidden="true" />
                                    </Button>
                                </div>
                                <div className="grid min-w-0 grid-cols-[minmax(0,1fr)_minmax(0,1.55fr)] gap-2 lg:grid-cols-[auto_auto]">
                                    <Button
                                        type="button"
                                        size="lg"
                                        variant="ghost"
                                        data-link-clear
                                        className="h-auto min-h-12 min-w-0 gap-1.5 whitespace-normal rounded-lg px-2 text-[13px] font-medium leading-4 text-muted-foreground hover:text-foreground lg:min-h-[56px]"
                                        disabled={!formReady || !url.length}
                                        onClick={() => {
                                            replaceInput('');
                                            urlInputRef.current?.focus();
                                        }}
                                    >
                                        <X className="h-4 w-4" aria-hidden="true" />
                                        {workbenchCopy.clearInput}
                                    </Button>
                                    <Button
                                        type="submit"
                                        size="lg"
                                        data-link-parse
                                        className="h-auto min-h-12 min-w-0 gap-2 whitespace-normal rounded-lg px-3 text-sm font-semibold leading-5 lg:min-h-[56px] lg:px-5"
                                        disabled={!formReady || loading || isCoolingDown || !url.trim()}
                                    >
                                        {(!formReady || loading) ? (
                                            <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                                        ) : (
                                            <PackageCheck className="h-4 w-4" aria-hidden="true" />
                                        )}
                                        {!formReady ? dict.form.preparing : loading ? dict.form.downloading : dict.form.downloadButton}
                                    </Button>
                                </div>
                            </div>

                            {inputFeedback ? (
                                <div data-link-paste-status role={inputFeedback.kind} className="mt-2 flex min-w-0 items-start gap-2 text-xs leading-5">
                                    {inputFeedback.kind === 'status' ? (
                                        <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-[hsl(var(--success))]" aria-hidden="true" />
                                    ) : (
                                        <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-destructive" aria-hidden="true" />
                                    )}
                                    <p className="min-w-0 break-words [overflow-wrap:anywhere]">
                                        {inputFeedback.text}{inputFeedback.detail ? ` · ${inputFeedback.detail}` : ''}
                                    </p>
                                </div>
                            ) : null}
                            <div className="mt-2.5 flex min-h-5 flex-col gap-1.5 sm:flex-row sm:items-start sm:justify-between sm:gap-4">
                                <div className="min-w-0 text-xs leading-[18px]">
                                    {error ? (
                                        <p role="alert" className="font-medium text-destructive">
                                            {error}
                                        </p>
                                    ) : (
                                        <p className="text-muted-foreground">
                                            {dict.page.copyrightBilibiliRestriction}
                                        </p>
                                    )}
                                </div>
                                {heroMeta ? (
                                    <div className="min-w-0 text-xs leading-[18px] text-muted-foreground">
                                        {heroMeta}
                                    </div>
                                ) : null}
                            </div>
                        </form>
                        {/* The link is the primary task. Keep the secondary engine
                            options visible, but never require scanning them first. */}
                        <LocalEngineSetupHint className="mt-3 border-t pt-3" />

                        {/* This SSR notice and ordinary anchor are functional even if
                            a critical client chunk failed or JavaScript is disabled.
                            An empty native href reloads the browser's current address:
                            the cached SSR searchParams may omit the actual query.
                            Never enable controls before their handlers are attached. */}
                        {!formReady && (
                            <div data-input-recovery className="mt-2 flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1 rounded-md border bg-muted/40 px-3 py-1 text-xs">
                                <p role="status" className="min-w-0 flex-1 text-muted-foreground">
                                    {workbenchCopy.recoveryMessage}
                                    {(leftRail || rightRail) && <span className="sr-only"> {workbenchCopy.helperPreparing}</span>}
                                </p>
                                <a href="" className="inline-flex min-h-11 items-center rounded-md px-2 font-medium text-foreground underline underline-offset-2">
                                    {workbenchCopy.recoveryAction}
                                </a>
                            </div>
                        )}

                    </section>

                    {/* Parse success belongs to the result flow, not a floating
                        overlay that conceals the next focusable/mobile control. */}
                    <div data-parse-success-status data-parse-status-kind={parsedStatus ? (parsedStatus.identified ? "identified" : "unconfirmed") : undefined} role="status" aria-live="polite" aria-atomic="true"
                        className={parseResult ? "flex min-w-0 items-start gap-2 px-1 text-[13px] font-medium leading-5 text-foreground" : "sr-only"}>
                        {parsedStatus ? <>
                            {parsedStatus.identified ? <CheckCircle2 data-parse-status-icon="success" className="mt-0.5 h-4 w-4 shrink-0 text-[hsl(var(--success))]" aria-hidden="true" />
                                : <Info data-parse-status-icon="info" className="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground" aria-hidden="true" />}
                            <span className="min-w-0 break-words">{parsedStatus.text}</span>
                        </> : ''}
                    </div>

                    <UnifiedDownloaderLowerSections
                        parseResult={parseResult}
                        onCloseParseResult={closeParseResult}
                        onOpenExtractAudio={openResultAudioExtract}
                        onRequestPreview={openResultPreview}
                        onClearPreview={() => setActivePreview(null)}
                        onReparse={!formReady || loading || isCoolingDown ? undefined : (source) => {
                            replaceInput(source);
                            void submitParse(source);
                        }}
                        activePreview={activePreview}
                        batchWorkbench={<><BatchWorkbench /><ContentCollectionWorkbench /></>}
                        mobileAd={mobileAd}
                        downloadHistory={downloadHistory}
                        clearHistory={clearDownloadHistory}
                        onRedownload={handleRedownload}
                        historyRef={historyRef}
                        historyHydrated={historyHydrated}
                    />

                    </div>
                    {(leftRail || rightRail) && (
                        <details
                            data-downloader-helper
                            aria-busy={!formReady}
                            className={`group min-w-0 rounded-xl border bg-card p-3 xl:sticky xl:top-20 xl:max-h-[calc(100dvh-6rem)] xl:overflow-auto ${!formReady ? 'cursor-wait' : ''}`}
                        >
                            {/* Native details can toggle before React attaches, then
                                lose that action if hydration replaces the SSR node.
                                As with the form, explicitly gate input until ready. */}
                            <summary
                                inert={!formReady}
                                aria-disabled={!formReady ? true : undefined}
                                tabIndex={formReady ? undefined : -1}
                                className={`flex list-none items-center justify-between gap-3 rounded-md px-1 py-2 text-sm outline-none ${formReady ? 'cursor-pointer transition-colors hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring' : 'cursor-wait'}`}
                            >
                                <div className="min-w-0">
                                    <span className="font-medium">{workbenchCopy.helperTitle}</span>
                                    <span data-helper-description className="mt-1 block text-xs font-normal text-muted-foreground">
                                        {formReady ? workbenchCopy.helperDescription : workbenchCopy.helperPreparing}
                                    </span>
                                </div>
                                {formReady ? (
                                    <ChevronDown className="h-4 w-4 shrink-0 text-muted-foreground transition-transform duration-150 group-open:rotate-180" aria-hidden="true" />
                                ) : (
                                    <Loader2 className="h-4 w-4 shrink-0 animate-spin text-muted-foreground motion-reduce:animate-none" aria-hidden="true" />
                                )}
                            </summary>
                            <div className="grid gap-3 pt-3 [&>*]:min-w-0">
                                {leftRail}
                                {rightRail}
                            </div>
                        </details>
                    )}
                </div>
                {/* A narrow viewport has no guaranteed exterior gutter. Keep
                    the full-size return action in the document flow instead
                    of covering an arbitrary field while the user scrolls. */}
                <div className="mx-auto mt-4 flex w-full max-w-[1440px] justify-end min-[1600px]:hidden">
                    <Button
                        type="button"
                        variant="outline"
                        className="min-h-11 max-w-full gap-2 whitespace-normal px-3 text-[13px] leading-snug"
                        onClick={returnToPageTop}
                    >
                        <ArrowUp className="h-4 w-4 shrink-0" aria-hidden="true" />
                        {dict.common.backToTop}
                    </Button>
                </div>
            </main>

            {footer}

            {/* The content is centered at max 1440px. At >=1600 CSS px the
                fixed 44px control begins 12px outside the content edge and
                still leaves at least 24px to the viewport boundary. */}
            <Button
                type="button"
                variant="outline"
                size="icon"
                className={`fixed bottom-[calc(1rem+env(safe-area-inset-bottom))] left-[calc(50%+732px)] z-30 hidden h-11 w-11 rounded-md bg-card transition-[opacity,transform] duration-150 min-[1600px]:inline-flex motion-reduce:transition-none ${
                    showBackToTop
                        ? 'pointer-events-auto opacity-100 translate-y-0'
                        : 'pointer-events-none opacity-0 translate-y-2'
                }`}
                tabIndex={showBackToTop ? 0 : -1}
                aria-hidden={!showBackToTop}
                aria-label={dict.common.backToTop}
                onClick={returnToPageTop}
            >
                <ArrowUp className="h-4 w-4" aria-hidden="true" />
            </Button>
        </div>
    );
}
