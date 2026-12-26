'use client';

import type { LocalStorageUpdateResult } from '@/lib/local-storage-cell';

import { useEffect, useId, useMemo, useRef, useState } from 'react';
import { usePathname } from 'next/navigation';
import { Button } from '@/components/ui/button';
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible';
import {
    AlertDialog,
    AlertDialogAction,
    AlertDialogCancel,
    AlertDialogContent,
    AlertDialogDescription,
    AlertDialogFooter,
    AlertDialogHeader,
    AlertDialogTitle,
    AlertDialogTrigger,
} from '@/components/ui/alert-dialog';
import { Input } from '@/components/ui/input';
import { CheckCircle2, ChevronDown, Copy, ExternalLink, History, RotateCcw, Search, Trash2, AlertCircle } from 'lucide-react';
import { toast } from '@/lib/deferred-toast';
import { useDictionary } from '@/i18n/client';
import { Badge } from '@/components/ui/badge';
import { getPlatformBadge } from '@/lib/platforms';
import { filterRecentParseHistory, recentParseSourceLabel, recentParseSourceVariants, type RecentParseRecord } from '@/lib/recent-parse-history';
export type { RecentParseRecord } from '@/lib/recent-parse-history';

/** @deprecated Parse success, not download completion. Use RecentParseRecord. */
export type DownloadRecord = RecentParseRecord;

interface DownloadHistoryProps {
    downloadHistory: RecentParseRecord[];
    clearHistory: () => Promise<LocalStorageUpdateResult>;
    onRedownload?: (url: string) => void;
    defaultOpen?: boolean;
}

type RecentParseCopy = {
    title: string;
    cleared: string;
    notPersisted: string;
    uncoordinatedClear: string;
    searchPlaceholder: string;
    noSearchResults: string;
    clearDescription: string;
    copySource: string;
    copying: string;
    sourceCopied: string;
    sourceCopyFailed: string;
    expandTitle: string;
    collapseTitle: string;
    sourceVariant: string;
};

const RECENT_PARSE_COPY: Record<string, RecentParseCopy> = {
    zh: {
        title: '最近解析',
        cleared: '最近解析记录已清空',
        notPersisted: '当前页面已清空，但无法确认浏览器存储和其他标签页均已清空。',
        searchPlaceholder: '搜索标题或来源链接',
        copySource: '复制链接',
        copying: '正在复制链接…',
        sourceCopied: '已复制原始链接',
        sourceCopyFailed: '无法复制链接，请检查剪贴板权限。',
        expandTitle: '展开完整标题',
        collapseTitle: '收起标题',
        sourceVariant: '同址链接 {index}/{total}',
        noSearchResults: '没有匹配的最近解析记录',
        clearDescription: '这只会清除浏览器中的最近解析链接，不会删除已下载文件或 Local Engine 的去重记录。',
        uncoordinatedClear: '已清空浏览器存储，但无法安全协调其他标签页；请关闭其他旧页面后复查。',
    },
    'zh-tw': {
        title: '最近解析',
        cleared: '最近解析記錄已清除',
        notPersisted: '目前頁面已清除，但無法確認瀏覽器儲存空間與其他分頁均已清除。',
        searchPlaceholder: '搜尋標題或來源連結',
        copySource: '複製連結',
        copying: '正在複製連結…',
        sourceCopied: '已複製原始連結',
        sourceCopyFailed: '無法複製連結，請檢查剪貼簿權限。',
        expandTitle: '展開完整標題',
        collapseTitle: '收起標題',
        sourceVariant: '同址連結 {index}/{total}',
        noSearchResults: '沒有符合的最近解析記錄',
        clearDescription: '這只會清除瀏覽器中的最近解析連結，不會刪除已下載檔案或 Local Engine 的去重記錄。',
        uncoordinatedClear: '已清除瀏覽器儲存空間，但無法安全協調其他分頁；請關閉其他舊頁面後再確認。',
    },
    en: {
        title: 'Recent parses',
        cleared: 'Recent parse history cleared',
        notPersisted: 'Cleared here, but browser storage and other tabs could not be confirmed cleared.',
        searchPlaceholder: 'Search titles or URLs',
        copySource: 'Copy link',
        copying: 'Copying link…',
        sourceCopied: 'Original link copied',
        sourceCopyFailed: 'Could not copy the link. Check clipboard permissions.',
        expandTitle: 'Show full title',
        collapseTitle: 'Collapse title',
        sourceVariant: 'Source variant {index}/{total}',
        noSearchResults: 'No matching recent parses',
        clearDescription: 'This only clears parsed links stored in this browser. It does not delete downloaded files or the Local Engine download archive.',
        uncoordinatedClear: 'Browser storage cleared without cross-tab locking. Close other open pages and verify the history.',
    },
    ja: {
        title: '最近の解析',
        cleared: '最近の解析履歴を消去しました',
        notPersisted: 'このページの履歴は消去されましたが、ブラウザーストレージと他のタブの履歴が消去されたか確認できません。',
        searchPlaceholder: 'タイトル・URLを検索',
        copySource: 'リンクをコピー',
        copying: 'リンクをコピー中…',
        sourceCopied: '元のリンクをコピーしました',
        sourceCopyFailed: 'リンクをコピーできません。クリップボードの権限を確認してください。',
        expandTitle: 'タイトル全文を表示',
        collapseTitle: 'タイトルを折りたたむ',
        sourceVariant: '同じアドレス {index}/{total}',
        noSearchResults: '一致する解析履歴はありません',
        clearDescription: 'このブラウザーに保存された解析済みリンクだけを消去します。ダウンロード済みファイルや Local Engine の重複防止記録は削除しません。',
        uncoordinatedClear: 'ブラウザーストレージは消去されましたが、タブ間ロックは利用できません。他のページを閉じて確認してください。',
    },
    es: {
        title: 'Análisis recientes',
        cleared: 'Se borraron los análisis recientes',
        notPersisted: 'Se borró aquí, pero no se pudo confirmar el borrado del almacenamiento del navegador ni de las otras pestañas.',
        searchPlaceholder: 'Buscar título o enlace',
        copySource: 'Copiar enlace',
        copying: 'Copiando enlace…',
        sourceCopied: 'Enlace original copiado',
        sourceCopyFailed: 'No se pudo copiar el enlace. Revisa los permisos del portapapeles.',
        expandTitle: 'Ver título completo',
        collapseTitle: 'Contraer título',
        sourceVariant: 'Variante de origen {index}/{total}',
        noSearchResults: 'No hay análisis recientes que coincidan',
        clearDescription: 'Solo borra los enlaces analizados guardados en este navegador. No elimina archivos descargados ni el archivo de deduplicación del motor local.',
        uncoordinatedClear: 'Se borró el almacenamiento sin bloqueo entre pestañas. Cierra las demás páginas y comprueba el historial.',
    },
    ru: {
        title: 'Недавние разборы',
        cleared: 'История недавних разборов очищена',
        notPersisted: 'История здесь очищена, но очистка хранилища браузера и других вкладок не подтверждена.',
        searchPlaceholder: 'Найти заголовок или ссылку',
        copySource: 'Копировать ссылку',
        copying: 'Копирование ссылки…',
        sourceCopied: 'Исходная ссылка скопирована',
        sourceCopyFailed: 'Не удалось скопировать ссылку. Проверьте разрешения буфера обмена.',
        expandTitle: 'Показать весь заголовок',
        collapseTitle: 'Свернуть заголовок',
        sourceVariant: 'Вариант источника {index}/{total}',
        noSearchResults: 'Совпадающих недавних разборов нет',
        clearDescription: 'Удаляются только разобранные ссылки из этого браузера. Скачанные файлы и архив дедупликации Local Engine не удаляются.',
        uncoordinatedClear: 'Хранилище очищено без блокировки между вкладками. Закройте другие страницы и проверьте историю.',
    },
};

type CopyFeedback = { key: string; kind: 'pending' | 'status' | 'alert' };

const ROW_ACTION_CLASS = 'h-auto min-h-11 min-w-11 max-w-full flex-auto justify-start whitespace-normal rounded-md px-2 py-2 text-[13px] leading-snug text-muted-foreground [overflow-wrap:anywhere] @min-[800px]/history:flex-initial';

function HistoryRecordTitle({ title, copy }: { title: string; copy: RecentParseCopy }) {
    const headingRef = useRef<HTMLHeadingElement>(null);
    const headingId = useId();
    const [expanded, setExpanded] = useState(false);
    const [hasOverflow, setHasOverflow] = useState(false);

    useEffect(() => {
        const heading = headingRef.current;
        if (!heading || expanded) return;
        let active = true;
        const measure = () => {
            if (active) setHasOverflow(heading.scrollHeight > heading.clientHeight + 2);
        };
        // Measure the rendered text, not a guessed character count. CJK,
        // large font sizes, long unbroken words and container resizing differ.
        const frame = requestAnimationFrame(measure);
        const observer = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(measure) : null;
        observer?.observe(heading);
        window.addEventListener('resize', measure);
        void document.fonts?.ready.then(measure, () => {});
        return () => {
            active = false;
            cancelAnimationFrame(frame);
            observer?.disconnect();
            window.removeEventListener('resize', measure);
        };
    }, [expanded, title]);

    return (
        <div className="min-w-0">
            <h3
                id={headingId}
                ref={headingRef}
                className={`min-w-0 text-[14px] font-semibold leading-snug [overflow-wrap:anywhere] ${expanded ? '' : 'line-clamp-2'}`}
            >
                {title}
            </h3>
            {(expanded || hasOverflow) && (
                <Button
                    variant="ghost"
                    size="sm"
                    data-recent-title-toggle
                    aria-controls={headingId}
                    aria-expanded={expanded}
                    className="h-auto min-h-11 min-w-11 max-w-full justify-start whitespace-normal rounded-md px-2 py-2 text-xs leading-snug text-muted-foreground"
                    onClick={() => setExpanded(value => !value)}
                >
                    <ChevronDown className={`transition-transform duration-150 motion-reduce:transition-none ${expanded ? 'rotate-180' : ''}`} aria-hidden="true" />
                    {expanded ? copy.collapseTitle : copy.expandTitle}
                </Button>
            )}
        </div>
    );
}

export function DownloadHistory({
    downloadHistory,
    clearHistory,
    onRedownload,
    defaultOpen = false,
}: DownloadHistoryProps) {
    const dict = useDictionary();
    const pathname = usePathname();
    const candidateLocale = pathname?.split('/').filter(Boolean)[0] || 'en';
    const locale = Object.hasOwn(RECENT_PARSE_COPY, candidateLocale) ? candidateLocale : 'en';
    const copy = RECENT_PARSE_COPY[locale];
    const dateFormatter = useMemo(() => new Intl.DateTimeFormat(locale, {
        year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false,
    }), [locale]);
    const sourceVariants = useMemo(() => recentParseSourceVariants(downloadHistory), [downloadHistory]);
    const [isOpen, setIsOpen] = useState(defaultOpen);
    const [searchQuery, setSearchQuery] = useState('');
    const [copyFeedback, setCopyFeedback] = useState<CopyFeedback | null>(null);
    const copyInFlight = useRef(false);

    const handleCopySource = async (record: RecentParseRecord) => {
        // One explicit clipboard write at a time. A delayed write for row A
        // must not complete after a newly accepted copy for row B.
        if (copyInFlight.current) return;
        copyInFlight.current = true;
        const key = JSON.stringify([record.url, record.timestamp]);
        setCopyFeedback({ key, kind: 'pending' });
        try {
            await navigator.clipboard.writeText(record.url);
            setCopyFeedback({ key, kind: 'status' });
        } catch {
            setCopyFeedback({ key, kind: 'alert' });
        } finally {
            copyInFlight.current = false;
        }
    };

    const handleConfirmClearHistory = async () => {
        const result = await clearHistory();
        if (result === 'persisted') toast.success(copy.cleared);
        else if (result === 'uncoordinated-clear') toast.warning(copy.uncoordinatedClear);
        else toast.error(copy.notPersisted);
    };

    if (!downloadHistory || downloadHistory.length === 0) return null;

    const filteredHistory = filterRecentParseHistory(downloadHistory, searchQuery);

    return (
        <section className="@container/history min-w-0 border-t">
            <Collapsible open={isOpen} onOpenChange={setIsOpen}>
                <CollapsibleTrigger asChild>
                    <button
                        type="button"
                        data-recent-parse-trigger
                        className="flex min-h-11 w-full items-center gap-2 rounded-md px-1 py-2 text-left outline-none transition-colors hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
                    >
                        <History className="h-3.5 w-3.5 shrink-0 text-muted-foreground" aria-hidden="true" />
                        <span className="min-w-0 flex-1 text-sm font-semibold [overflow-wrap:anywhere]">{copy.title}</span>
                        <span className="text-xs tabular-nums text-muted-foreground">{downloadHistory.length}</span>
                        <ChevronDown className={`h-3.5 w-3.5 shrink-0 text-muted-foreground transition-transform duration-150 ${isOpen ? 'rotate-180' : ''}`} aria-hidden="true" />
                    </button>
                </CollapsibleTrigger>

                <CollapsibleContent>
                    <div className="min-w-0 pb-2 pt-1">
                        <div className="mb-3 flex flex-wrap items-center gap-2">
                            <div className="relative min-w-0 flex-1 @min-[640px]/history:max-w-80">
                                <Search className="pointer-events-none absolute start-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" aria-hidden="true" />
                                <Input
                                    value={searchQuery}
                                    onChange={(e) => setSearchQuery(e.target.value)}
                                    placeholder={copy.searchPlaceholder}
                                    aria-label={copy.searchPlaceholder}
                                    className="min-h-11 ps-8 text-[13px]"
                                />
                            </div>

                            <AlertDialog>
                                <AlertDialogTrigger asChild>
                                    <Button
                                        variant="ghost"
                                        size="sm"
                                        className="h-auto min-h-11 min-w-11 max-w-full whitespace-normal px-3 py-2 text-[13px] leading-snug text-muted-foreground hover:text-destructive"
                                    >
                                        <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                                        {dict.history.clear}
                                    </Button>
                                </AlertDialogTrigger>
                                <AlertDialogContent className="sm:max-w-md">
                                    <AlertDialogHeader>
                                        <AlertDialogTitle>{dict.history.clear} {copy.title}?</AlertDialogTitle>
                                        <AlertDialogDescription>{copy.clearDescription}</AlertDialogDescription>
                                    </AlertDialogHeader>
                                    <AlertDialogFooter>
                                        <AlertDialogCancel className="min-h-11">{dict.errors.cancel}</AlertDialogCancel>
                                        <AlertDialogAction
                                            className="min-h-11 bg-destructive text-destructive-foreground hover:bg-destructive/90"
                                            onClick={handleConfirmClearHistory}
                                        >
                                            {dict.history.clear}
                                        </AlertDialogAction>
                                    </AlertDialogFooter>
                                </AlertDialogContent>
                            </AlertDialog>
                        </div>

                        <div data-recent-parse-list className="min-w-0 border-y divide-y">
                            {filteredHistory.length === 0 ? (
                                <p role="status" className="px-3 py-8 text-center text-[13px] text-muted-foreground">
                                    {copy.noSearchResults}
                                </p>
                            ) : filteredHistory.map((record) => {
                                const key = JSON.stringify([record.url, record.timestamp]);
                                const source = recentParseSourceLabel(record.url);
                                const variant = sourceVariants.get(record.url);
                                const feedback = copyFeedback?.key === key ? copyFeedback : null;
                                return (
                                    <article
                                        key={key}
                                        className="grid min-w-0 gap-2 px-1 py-3 transition-colors hover:bg-muted/35 @min-[800px]/history:grid-cols-[minmax(0,1fr)_minmax(0,.72fr)] @min-[800px]/history:items-start"
                                    >
                                        <div className="min-w-0 space-y-1.5">
                                            <HistoryRecordTitle title={record.title || dict.history.unknownTitle} copy={copy} />
                                            <div className="flex min-w-0 flex-wrap items-baseline gap-x-2 gap-y-1">
                                                <p data-recent-parse-source className="min-w-0 text-xs leading-relaxed text-muted-foreground [overflow-wrap:anywhere]">
                                                    {source}
                                                </p>
                                                {variant && (
                                                    <span data-recent-source-variant className="min-w-0 text-xs font-medium tabular-nums leading-snug text-foreground [overflow-wrap:anywhere]">
                                                        {copy.sourceVariant.replace('{index}', String(variant.index)).replace('{total}', String(variant.total))}
                                                    </span>
                                                )}
                                            </div>
                                            <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
                                                <Badge variant="outline" className="min-w-0 max-w-full px-1.5 py-1 text-xs leading-snug [overflow-wrap:anywhere]">
                                                    {getPlatformBadge(record.platform, dict).text}
                                                </Badge>
                                                <time dateTime={new Date(record.timestamp).toISOString()} className="min-w-0 text-xs tabular-nums leading-snug text-muted-foreground [overflow-wrap:anywhere]">
                                                    {dateFormatter.format(new Date(record.timestamp))}
                                                </time>
                                            </div>
                                        </div>

                                        <div className="min-w-0">
                                            <div className="flex min-w-0 flex-wrap items-stretch gap-1 @min-[800px]/history:justify-end">
                                                <Button variant="ghost" size="sm" className={ROW_ACTION_CLASS} asChild>
                                                    <a href={record.url} target="_blank" rel="noopener noreferrer">
                                                        <ExternalLink aria-hidden="true" />
                                                        {dict.history.viewSource}
                                                    </a>
                                                </Button>
                                                <Button
                                                    variant="ghost"
                                                    size="sm"
                                                    className={ROW_ACTION_CLASS}
                                                    data-recent-copy-source
                                                    disabled={copyFeedback?.kind === 'pending'}
                                                    onClick={() => void handleCopySource(record)}
                                                >
                                                    <Copy aria-hidden="true" />
                                                    {copy.copySource}
                                                </Button>
                                                <Button
                                                    variant="ghost"
                                                    size="sm"
                                                    className={ROW_ACTION_CLASS}
                                                    onClick={() => onRedownload?.(record.url)}
                                                >
                                                    <RotateCcw aria-hidden="true" />
                                                    {dict.history.redownload}
                                                </Button>
                                            </div>
                                            {feedback && (
                                                <p
                                                    data-recent-copy-feedback
                                                    role={feedback.kind === 'alert' ? 'alert' : 'status'}
                                                    className={`flex min-w-0 items-start gap-2 px-2 pt-1 text-xs leading-relaxed [overflow-wrap:anywhere] ${feedback.kind === 'alert' ? 'font-medium text-foreground' : 'text-muted-foreground'}`}
                                                >
                                                    {feedback.kind === 'alert' ? <AlertCircle className="mt-0.5 size-4 shrink-0 text-destructive" aria-hidden="true" />
                                                        : feedback.kind === 'status' ? <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-[hsl(var(--success))]" aria-hidden="true" /> : null}
                                                    <span className="min-w-0">{feedback.kind === 'alert' ? copy.sourceCopyFailed : feedback.kind === 'pending' ? copy.copying : copy.sourceCopied}</span>
                                                </p>
                                            )}
                                        </div>
                                    </article>
                                );
                            })}
                        </div>
                    </div>
                </CollapsibleContent>
            </Collapsible>
        </section>
    );
}
