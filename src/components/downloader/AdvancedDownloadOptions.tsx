'use client';

import { useEffect, useId, useMemo, useRef, useState } from 'react';
import { usePathname } from 'next/navigation';
import { CircleAlert, Check, Loader2, PackageCheck, X } from 'lucide-react';

import { Button } from '@/components/ui/button';
import { Progress } from '@/components/ui/progress';
import {
    Select,
    SelectContent,
    SelectItem,
    SelectTrigger,
    SelectValue,
} from '@/components/ui/select';
import { toast } from '@/lib/deferred-toast';
import {
    AUDIO_QUALITY_PRESETS,
    buildSourceMediaDownloadUrl,
    getSubtitleDisplayName,
    normalizeQualityOptions,
    isMediaDownloadJob,
    parsedMediaUrl,
    preservesMuxedAudio,
    resolveSourceMediaDownloadUrl,
    resolveSubtitleUrl,
    type QualityChoice,
} from '@/lib/media-download-options';
// This button is explicitly browser fallback. Import its local-storage/WorkerFS
// implementation directly: build-level aliases can resolve to the unified
// auto-desktop facade instead, silently submitting an unrelated local job.
import {
    createFinalMediaFile,
    RelatedMediaDurationError,
    VideoSourceTypeError,
    type FinalMediaProgress,
    type FinalMediaStage,
} from '@/lib/final-media-export-local';
import type { SubtitleTrack, UnifiedParseResult, VideoQualityOption } from '@/lib/types';
import { MediaAccessRestrictionError } from '@/lib/media-download-access';
import { HlsAudioRenditionError } from '@/lib/hls-browser-download';
import { IncompleteMediaError } from '@/lib/whole-media-response';
import { EngineStartupError } from '@/lib/ffmpeg';
import { formatBytes, sanitizeFilename } from '@/lib/utils';

import { LocalEngineDownloadCard } from './LocalEngineDownloadCard';

type ResultData = NonNullable<UnifiedParseResult['data']>;
const EMPTY_SUBTITLES: SubtitleTrack[] = [];

type Copy = {
    title: string;
    intro: string;
    videoQuality: string;
    audioQuality: string;
    best: string;
    includeAudio: string;
    originalAudio: string;
    accessDenied: string;
    incompleteMedia: string;
    audioRendition: string;
    wrongVideoSource: string;
    durationMismatch: string;
    durationUnverified: string;
    includeSubtitle: string;
    subtitleTrack: string;
    noSubtitle: string;
    includeCover: string;
    coverUnavailable: string;
    browserAction: string;
    cancel: string;
    completed: string;
    failed: string;
    fallback: string;
    finalOnly: string;
    engineFailure: string;
    stages: Record<FinalMediaStage, string>;
};

const COPY: Record<string, Copy> = {
    zh: {
        title: '下载设置',
        intro: '默认使用最佳画质和最佳音频。',
        videoQuality: '画质',
        audioQuality: '音质',
        best: '最佳可用',
        includeAudio: '合并音频',
        includeSubtitle: '内嵌字幕',
        subtitleTrack: '字幕轨道',
        noSubtitle: '无可用字幕',
        includeCover: '内嵌封面',
        coverUnavailable: '无可用封面',
        browserAction: '浏览器备用下载',
        cancel: '取消处理',
        completed: '最终视频已生成',
        failed: '生成最终视频失败',
        fallback: '所选媒体流不可用，已自动切换到解析结果中的可用流。',
        finalOnly: '只保存最终成品。',
        originalAudio: '保留视频原音轨',
        durationUnverified: '无法核实独立视频与音频的时长是否一致。保留两轨完整内容，不自动截短，请检查成品。',
        incompleteMedia: '来源未返回完整的媒体文件，已停止合成。未保存成品。',
        audioRendition: "此播放列表无法确定唯一的默认音轨，未保存视频。",
        wrongVideoSource: '视频来源返回了图片，不是视频流。已停止合成，未保存视频。',
        durationMismatch: '无法确认视频和音频时长一致。为避免文件被截短，已停止合成，请重新解析。',
        accessDenied: '无法访问媒体或确认访问权限，已停止下载。请检查原链接及权限。',
        engineFailure: '浏览器合成引擎未能启动。请重试，或使用本机引擎。',
        stages: {
            resolving: '解析媒体流',
            'downloading-video': '获取视频轨',
            'downloading-audio': '获取音频轨',
            'downloading-subtitle': '获取字幕',
            'downloading-cover': '获取封面',
            'loading-ffmpeg': '启动合成引擎',
            assembling: '封装最终视频',
            saving: '保存文件',
            completed: '完成',
        },
    },
    'zh-tw': {
        title: '下載設定', intro: '預設使用最佳畫質和最佳音訊。', videoQuality: '畫質', audioQuality: '音質', best: '最佳可用', includeAudio: '合併音訊', includeSubtitle: '內嵌字幕', subtitleTrack: '字幕軌道', noSubtitle: '無可用字幕', includeCover: '內嵌封面', coverUnavailable: '無可用封面', browserAction: '瀏覽器備用下載', cancel: '取消處理', completed: '最終影片已產生', failed: '產生最終影片失敗', fallback: '所選媒體流不可用，已切換到可用串流。', finalOnly: '只保存最終成品。',
        originalAudio: '保留影片原始音軌',
        durationUnverified: '無法核實獨立影片與音訊的長度是否一致。保留兩軌完整內容，不自動截短，請檢查成品。',
        incompleteMedia: '來源未傳回完整的媒體檔案，已停止合成。未儲存成品。',
        audioRendition: "無法從此播放清單確定唯一的預設音軌，未儲存影片。",
        wrongVideoSource: '影片來源傳回了圖片，不是影片串流。已停止合成，未儲存影片。',
        durationMismatch: '無法確認影片和音訊長度一致。為避免檔案被截短，已停止合成，請重新解析。',
        accessDenied: '無法存取媒體或確認存取權限，已停止下載。請確認原始連結及權限。',
        engineFailure: '瀏覽器合成引擎未能啟動。請重試，或使用本機引擎。',
        stages: { resolving: '解析媒體', 'downloading-video': '取得影片', 'downloading-audio': '取得音訊', 'downloading-subtitle': '取得字幕', 'downloading-cover': '取得封面', 'loading-ffmpeg': '啟動引擎', assembling: '封裝影片', saving: '儲存檔案', completed: '完成' },
    },
    en: {
        title: 'Download settings', intro: 'Best video and best audio are selected by default.', videoQuality: 'Video quality', audioQuality: 'Audio quality', best: 'Best available', includeAudio: 'Merge audio', includeSubtitle: 'Embed subtitles', subtitleTrack: 'Subtitle track', noSubtitle: 'No subtitles', includeCover: 'Embed cover', coverUnavailable: 'No cover', browserAction: 'Browser fallback', cancel: 'Cancel', completed: 'Finished video created', failed: 'Failed to build video', fallback: 'The selected stream was unavailable; an available parsed stream was used instead.', finalOnly: 'Only the finished file is saved.',
        originalAudio: 'Keep original video audio',
        durationUnverified: 'Separate video/audio durations could not be verified. Both complete tracks are retained without trimming; check the finished file.',
        incompleteMedia: 'The source did not return a complete media file. Export stopped; no file was saved.',
        audioRendition: "This playlist does not identify a single default audio track. No video was saved.",
        wrongVideoSource: 'The video source returned an image instead of a video stream. Export stopped; no video was saved.',
        durationMismatch: 'Video and audio durations could not be matched. Export stopped to prevent truncation. Parse the link again.',
        accessDenied: 'Media access failed or could not be confirmed. Download stopped. Check the original link and its permissions.',
        engineFailure: 'The browser media engine could not start. Retry or use the local engine.',
        stages: { resolving: 'Resolving media', 'downloading-video': 'Fetching video', 'downloading-audio': 'Fetching audio', 'downloading-subtitle': 'Fetching subtitles', 'downloading-cover': 'Fetching cover', 'loading-ffmpeg': 'Starting engine', assembling: 'Muxing final video', saving: 'Saving file', completed: 'Completed' },
    },
    ja: {
        title: 'ダウンロード設定', intro: '既定では最高画質と最高音質を選択します。', videoQuality: '画質', audioQuality: '音質', best: '最高品質', includeAudio: '音声を結合', includeSubtitle: '字幕を埋め込む', subtitleTrack: '字幕', noSubtitle: '字幕なし', includeCover: 'カバーを埋め込む', coverUnavailable: 'カバーなし', browserAction: 'ブラウザー予備保存', cancel: 'キャンセル', completed: '完成動画を生成しました', failed: '動画生成に失敗しました', fallback: '選択したストリームが使えないため利用可能なストリームへ切り替えました。', finalOnly: '完成ファイルだけを保存します。',
        originalAudio: '元の動画音声を保持',
        durationUnverified: '動画と音声の再生時間を確認できません。両トラックを切り詰めず保持します。完成ファイルを確認してください。',
        incompleteMedia: '完全なメディアファイルを取得できませんでした。生成を中止し、ファイルは保存していません。',
        audioRendition: "このプレイリストでは既定の音声トラックを一つに決められません。動画は保存されていません。",
        wrongVideoSource: '動画の取得元から動画ではなく画像が返されました。処理を中止し、動画は保存していません。',
        durationMismatch: '動画と音声の再生時間の一致を確認できません。切り詰めを防ぐため生成を停止しました。リンクを再解析してください。',
        accessDenied: 'メディアにアクセスできないか権限を確認できません。ダウンロードを停止しました。元のリンクと権限を確認してください。',
        engineFailure: 'ブラウザーの合成エンジンを起動できませんでした。再試行するか、ローカルエンジンを使用してください。',
        stages: { resolving: '解析中', 'downloading-video': '動画を取得', 'downloading-audio': '音声を取得', 'downloading-subtitle': '字幕を取得', 'downloading-cover': 'カバーを取得', 'loading-ffmpeg': 'エンジン起動', assembling: '動画を生成', saving: '保存中', completed: '完了' },
    },
    es: {
        title: 'Ajustes de descarga', intro: 'Se seleccionan el mejor vídeo y audio de forma predeterminada.', videoQuality: 'Calidad de vídeo', audioQuality: 'Calidad de audio', best: 'Mejor disponible', includeAudio: 'Combinar audio', includeSubtitle: 'Integrar subtítulos', subtitleTrack: 'Subtítulos', noSubtitle: 'Sin subtítulos', includeCover: 'Integrar portada', coverUnavailable: 'Sin portada', browserAction: 'Descarga alternativa', cancel: 'Cancelar', completed: 'Vídeo final creado', failed: 'No se pudo crear el vídeo', fallback: 'El flujo seleccionado no estaba disponible; se usó otro disponible.', finalOnly: 'Solo se guarda el archivo final.',
        originalAudio: 'Conservar audio original',
        durationUnverified: 'No se pudieron verificar las duraciones. Se conservan ambas pistas completas sin recortes; revisa el archivo final.',
        incompleteMedia: 'El origen no devolvió un archivo multimedia completo. La exportación se detuvo sin guardar el archivo.',
        audioRendition: "La lista no identifica una única pista de audio predeterminada. No se guardó el vídeo.",
        wrongVideoSource: 'La fuente de vídeo devolvió una imagen en lugar de un flujo de vídeo. Se detuvo la exportación; no se guardó ningún vídeo.',
        durationMismatch: 'No se pudo verificar que el vídeo y el audio tengan la misma duración. Se detuvo la exportación para evitar recortes. Vuelve a analizar el enlace.',
        accessDenied: 'No se pudo acceder al medio o confirmar el permiso de acceso. Se detuvo la descarga. Comprueba el enlace original y sus permisos.',
        engineFailure: 'No se pudo iniciar el motor del navegador. Reintenta o usa el motor local.',
        stages: { resolving: 'Resolviendo', 'downloading-video': 'Obteniendo vídeo', 'downloading-audio': 'Obteniendo audio', 'downloading-subtitle': 'Obteniendo subtítulos', 'downloading-cover': 'Obteniendo portada', 'loading-ffmpeg': 'Iniciando motor', assembling: 'Creando vídeo', saving: 'Guardando', completed: 'Completado' },
    },
    ru: {
        title: 'Настройки загрузки', intro: 'По умолчанию выбираются лучшее видео и лучший звук.', videoQuality: 'Качество видео', audioQuality: 'Качество аудио', best: 'Лучшее доступное', includeAudio: 'Объединить аудио', includeSubtitle: 'Встроить субтитры', subtitleTrack: 'Субтитры', noSubtitle: 'Нет субтитров', includeCover: 'Встроить обложку', coverUnavailable: 'Нет обложки', browserAction: 'Резервная загрузка', cancel: 'Отмена', completed: 'Итоговое видео создано', failed: 'Не удалось создать видео', fallback: 'Выбранный поток недоступен; использован доступный поток.', finalOnly: 'Сохраняется только итоговый файл.',
        originalAudio: 'Сохранить исходную аудиодорожку',
        durationUnverified: 'Не удалось проверить длительность дорожек. Обе сохраняются полностью без обрезки; проверьте итоговый файл.',
        incompleteMedia: 'Источник не вернул полный медиафайл. Экспорт остановлен, файл не сохранён.',
        audioRendition: "Невозможно определить единственную аудиодорожку по умолчанию. Видео не сохранено.",
        wrongVideoSource: 'Источник видео вернул изображение вместо видеопотока. Экспорт остановлен, видео не сохранено.',
        durationMismatch: 'Не удалось подтвердить совпадение длительности видео и аудио. Экспорт остановлен во избежание обрезки. Повторите разбор ссылки.',
        accessDenied: 'Не удалось получить доступ к медиа или подтвердить разрешение. Загрузка остановлена. Проверьте исходную ссылку и права доступа.',
        engineFailure: 'Не удалось запустить обработку в браузере. Повторите попытку или используйте локальный движок.',
        stages: { resolving: 'Разбор', 'downloading-video': 'Загрузка видео', 'downloading-audio': 'Загрузка аудио', 'downloading-subtitle': 'Загрузка субтитров', 'downloading-cover': 'Загрузка обложки', 'loading-ffmpeg': 'Запуск движка', assembling: 'Сборка видео', saving: 'Сохранение', completed: 'Готово' },
    },
};

function copyFor(pathname: string | null): Copy {
    const locale = pathname?.split('/').filter(Boolean)[0] || 'en';
    return COPY[locale] || COPY.en;
}

function resolveScopedCapabilities(result: ResultData): {
    qualityOptions?: VideoQualityOption[];
    subtitles?: SubtitleTrack[];
    videoUrl?: string | null;
    audioUrl?: string | null;
    cover?: string | null;
} {
    const currentPage = result.pages?.find((page) => page.page === result.currentPage);
    const currentVideo = result.videos?.find((video) => video.id === result.currentItemId);

    return {
        qualityOptions: currentVideo?.qualityOptions?.length
            ? currentVideo.qualityOptions
            : currentPage?.qualityOptions?.length
                ? currentPage.qualityOptions
                : result.qualityOptions,
        subtitles: currentVideo?.subtitles?.length
            ? currentVideo.subtitles
            : currentPage?.subtitles?.length
                ? currentPage.subtitles
                : result.subtitles,
        videoUrl: currentVideo?.downloadVideoUrl
            || currentVideo?.originDownloadVideoUrl
            || currentPage?.downloadVideoUrl
            || result.downloadVideoUrl
            || result.originDownloadVideoUrl,
        audioUrl: currentVideo?.downloadAudioUrl
            || currentVideo?.originDownloadAudioUrl
            || currentPage?.downloadAudioUrl
            || result.downloadAudioUrl
            || result.originDownloadAudioUrl,
        cover: currentVideo?.cover || result.cover,
    };
}

function resolveScopedSourceUrl(result: ResultData): string {
    const sourceUrl = typeof result.url === 'string' ? result.url.trim() : '';
    if (!sourceUrl) return '';

    if ((result.platform === 'bili' || result.platform === 'bilibili') && result.currentPage) {
        try {
            const url = new URL(sourceUrl);
            url.searchParams.set('p', String(result.currentPage));
            return url.toString();
        } catch {
            return sourceUrl;
        }
    }

    return sourceUrl;
}

function subtitleKey(track: SubtitleTrack, index: number): string {
    return track.id || `${track.language}-${index}`;
}

function qualityLabel(option?: QualityChoice | null): string {
    if (!option) return '—';
    return [option.label || option.quality, option.filesize ? formatBytes(option.filesize) : null]
        .filter(Boolean)
        .join(' · ');
}

function CompactToggle({
    checked,
    disabled,
    label,
    onChange,
}: {
    checked: boolean;
    disabled?: boolean;
    label: string;
    onChange: (value: boolean) => void;
}) {
    return (
        <label data-download-toggle className={`flex min-h-11 min-w-0 items-center gap-2 rounded-md border px-2 py-1.5 text-[13px] leading-5 motion-safe:transition-colors motion-safe:duration-120 sm:min-h-10 ${checked ? 'border-border bg-card font-medium text-foreground' : 'border-transparent text-muted-foreground'} ${disabled ? 'cursor-not-allowed opacity-50' : 'cursor-pointer hover:bg-card hover:text-foreground'}`}>
            <input
                type="checkbox"
                checked={checked}
                disabled={disabled}
                onChange={(event) => onChange(event.target.checked)}
                className="h-4 w-4 shrink-0 accent-foreground"
            />
            <span className="min-w-0 break-words [overflow-wrap:anywhere]">{label}</span>
        </label>
    );
}

export function AdvancedDownloadOptions({ result }: { result: ResultData }) {
    const pathname = usePathname();
    const copy = copyFor(pathname);
    const capabilities = resolveScopedCapabilities(result);
    const qualityOptions = useMemo(() => normalizeQualityOptions(capabilities.qualityOptions), [capabilities.qualityOptions]);
    const parserBest = qualityOptions.find((option) => option.source === 'parser') || null;
    const subtitles = capabilities.subtitles ?? EMPTY_SUBTITLES;
    const firstSubtitleKey = subtitles[0] ? subtitleKey(subtitles[0], 0) : '';
    const sourceUrl = resolveScopedSourceUrl(result);

    const [videoQuality, setVideoQuality] = useState('best');
    const [audioQuality, setAudioQuality] = useState('best');
    const [includeAudio, setIncludeAudio] = useState(true);
    const [includeSubtitle, setIncludeSubtitle] = useState(false);
    const [subtitleId, setSubtitleId] = useState(firstSubtitleKey);
    const [includeCover, setIncludeCover] = useState(false);
    const [progress, setProgress] = useState<FinalMediaProgress | null>(null);
    const [failure, setFailure] = useState('');
    const failureId = useId();
    const [warning, setWarning] = useState('');
    const [running, setRunning] = useState(false);
    const abortRef = useRef<AbortController | null>(null);

    useEffect(() => () => {
        abortRef.current?.abort();
        abortRef.current = null;
    }, []);

    const selectedQuality = qualityOptions.find((option) => option.quality === videoQuality) || qualityOptions[0];
    const effectiveVideoQuality = videoQuality === 'best' && parserBest ? parserBest : selectedQuality;
    const keepsOriginalAudio = preservesMuxedAudio(result.videoAudioMode, effectiveVideoQuality);
    const effectiveSubtitleId = subtitles.some((track, index) => subtitleKey(track, index) === subtitleId)
        ? subtitleId
        : firstSubtitleKey;
    const selectedSubtitle = subtitles.find((track, index) => subtitleKey(track, index) === effectiveSubtitleId) || null;
    const canComposeVideo = result.kind !== 'audio'
        && result.noteType !== 'audio'
        && result.noteType !== 'image'
        && result.videoAudioMode !== 'pure_music';

    if (!sourceUrl || !canComposeVideo) return null;

    const resolveParsedUrl = async (url: string, signal: AbortSignal) =>
        isMediaDownloadJob(url) ? await resolveSourceMediaDownloadUrl(url, signal) : url;

    const resolveVideoUrl = async (signal: AbortSignal): Promise<{ url: string; usedFallback: boolean }> => {
        const selectedUrl = parsedMediaUrl(effectiveVideoQuality?.downloadUrl, sourceUrl);
        const parsedUrl = parsedMediaUrl(capabilities.videoUrl, sourceUrl);
        if (selectedUrl) return { url: await resolveParsedUrl(selectedUrl, signal), usedFallback: false };
        // Best already-selected parser URL should not be sent to another extraction
        // job. It may already contain the exact video and original audio tracks.
        if (videoQuality === 'best' && parsedUrl && !parserBest) {
            return { url: await resolveParsedUrl(parsedUrl, signal), usedFallback: false };
        }
        try {
            const requestUrl = buildSourceMediaDownloadUrl({
                sourceUrl,
                type: 'video',
                quality: effectiveVideoQuality?.quality || 'best',
                formatId: effectiveVideoQuality?.formatId,
            });
            return { url: await resolveSourceMediaDownloadUrl(requestUrl, signal), usedFallback: false };
        } catch (error) {
            signal.throwIfAborted();
            if (error instanceof MediaAccessRestrictionError) throw error;
            if (parsedUrl && !isMediaDownloadJob(parsedUrl)) {
                console.warn('Falling back to parsed video URL:', error);
                return { url: parsedUrl, usedFallback: true };
            }
            throw error;
        }
    };

    const resolveAudioUrl = async (signal: AbortSignal): Promise<{ url: string | null; usedFallback: boolean }> => {
        if (!includeAudio || keepsOriginalAudio) return { url: null, usedFallback: false };
        const parsedUrl = parsedMediaUrl(capabilities.audioUrl, sourceUrl);
        if (audioQuality === 'best' && parsedUrl) {
            return { url: await resolveParsedUrl(parsedUrl, signal), usedFallback: false };
        }
        try {
            const requestUrl = buildSourceMediaDownloadUrl({ sourceUrl, type: 'audio', quality: audioQuality });
            return { url: await resolveSourceMediaDownloadUrl(requestUrl, signal), usedFallback: false };
        } catch (error) {
            signal.throwIfAborted();
            if (error instanceof MediaAccessRestrictionError) throw error;
            if (parsedUrl && !isMediaDownloadJob(parsedUrl)) {
                console.warn('Falling back to parsed audio URL:', error);
                return { url: parsedUrl, usedFallback: true };
            }
            if (result.videoAudioMode === 'separate' || effectiveVideoQuality?.acodec?.toLowerCase() === 'none') throw error;
            console.warn('No separate audio stream available; preserving video audio if present:', error);
            return { url: null, usedFallback: true };
        }
    };

    const startFinalExport = async () => {
        if (abortRef.current) return;
        const controller = new AbortController();
        abortRef.current = controller;
        setRunning(true);
        setFailure('');
        setWarning('');
        setProgress({ stage: 'resolving', progress: 1 });

        try {
            const video = await resolveVideoUrl(controller.signal);
            const audio = await resolveAudioUrl(controller.signal);
            controller.signal.throwIfAborted();
            if (video.usedFallback || audio.usedFallback) toast.message(copy.fallback);
            await createFinalMediaFile({
                title: sanitizeFilename(result.title || 'media'),
                videoUrl: video.url,
                audioUrl: audio.url,
                allowHlsExternalAudio: keepsOriginalAudio || includeAudio,
                subtitleUrl: includeSubtitle && selectedSubtitle ? resolveSubtitleUrl(selectedSubtitle) : null,
                subtitleLanguage: selectedSubtitle?.language || null,
                subtitleFormat: selectedSubtitle?.format || null,
                coverUrl: includeCover ? capabilities.cover || null : null,
                sourceUrl,
                signal: controller.signal,
                onWarning: () => { if (abortRef.current === controller) setWarning(copy.durationUnverified); },
                onProgress: (next) => { if (abortRef.current === controller) setProgress(next); },
            });
            if (abortRef.current === controller) toast.success(copy.completed);
        } catch (error) {
            if (abortRef.current !== controller || controller.signal.aborted) return;
            setProgress(null);
            setWarning('');
            const message = error instanceof EngineStartupError ? copy.engineFailure
                : error instanceof MediaAccessRestrictionError ? copy.accessDenied
                : error instanceof VideoSourceTypeError ? copy.wrongVideoSource
                : error instanceof HlsAudioRenditionError ? copy.audioRendition
                : error instanceof IncompleteMediaError ? copy.incompleteMedia
                : error instanceof RelatedMediaDurationError ? copy.durationMismatch : copy.failed;
            setFailure(message);
            // The persistent live region next to the affected action is the
            // only failure notice. A second toast would repeat the same text
            // and cover unrelated controls on narrow screens.
            console.error('Final media export failed:', error);
        } finally {
            if (abortRef.current === controller) {
                abortRef.current = null;
                setRunning(false);
            }
        }
    };

    const cancel = () => {
        abortRef.current?.abort();
        abortRef.current = null;
        setRunning(false);
        setProgress(null);
        setWarning('');
    };

    const selectedAudioLabel = audioQuality === 'best' ? copy.best : AUDIO_QUALITY_PRESETS.find((item) => item.quality === audioQuality)?.label || audioQuality;
    const localEnginePlan = {
        videoSelection: effectiveVideoQuality
            ? { quality: effectiveVideoQuality.quality, label: effectiveVideoQuality.label, height: effectiveVideoQuality.height }
            : null,
        audioQuality,
        includeAudio: keepsOriginalAudio || includeAudio,
        includeSubtitle: includeSubtitle && Boolean(selectedSubtitle),
        subtitleLanguage: selectedSubtitle?.language || null,
        includeCover: includeCover && Boolean(capabilities.cover),
    };
    const planSummary = [
        videoQuality === 'best' ? copy.best : qualityLabel(effectiveVideoQuality || qualityOptions[0]),
        keepsOriginalAudio ? copy.originalAudio : includeAudio ? selectedAudioLabel : null,
        includeSubtitle && selectedSubtitle ? getSubtitleDisplayName(selectedSubtitle) : null,
        includeCover && capabilities.cover ? copy.includeCover : null,
    ].filter(Boolean).join(' · ');

    return (
        <section data-download-settings className="min-w-0 space-y-3">
            <div className="flex min-w-0 flex-col gap-2 sm:flex-row sm:items-start sm:justify-between sm:gap-4">
                <div className="min-w-0">
                    <h3 className="text-base font-semibold leading-6 tracking-tight">{copy.title}</h3>
                    <p className="mt-0.5 text-[13px] leading-5 text-muted-foreground">{copy.intro}</p>
                </div>
                {planSummary ? (
                    <span data-download-plan-summary className="min-w-0 self-start rounded-md bg-muted px-2 py-1 text-xs leading-5 text-muted-foreground [overflow-wrap:anywhere] sm:max-w-[46%]">
                        {planSummary}
                    </span>
                ) : null}
            </div>

            <div className="grid min-w-0 gap-3 sm:grid-cols-2">
                <label data-download-quality-field className="min-w-0 space-y-1.5 text-[13px] font-medium leading-5">
                    <span>{copy.videoQuality}</span>
                    <Select value={videoQuality} onValueChange={setVideoQuality} disabled={running}>
                        <SelectTrigger data-download-quality-trigger className="h-auto min-h-11 min-w-0 whitespace-normal bg-background px-3 text-left text-[13px] leading-5 sm:min-h-10 [&>span]:text-left [&>span]:line-clamp-none [&>span]:min-w-0 [&>span]:break-words [&>span]:[overflow-wrap:anywhere] [&>svg]:shrink-0"><SelectValue placeholder={copy.best} /></SelectTrigger>
                        <SelectContent>
                            {qualityOptions.map((option) => <SelectItem key={option.quality} value={option.quality}>{option.quality === 'best' ? copy.best : qualityLabel(option)}</SelectItem>)}
                        </SelectContent>
                    </Select>
                </label>
                <label data-download-quality-field className="min-w-0 space-y-1.5 text-[13px] font-medium leading-5">
                    <span>{copy.audioQuality}</span>
                    <Select value={keepsOriginalAudio ? 'best' : audioQuality} onValueChange={setAudioQuality} disabled={running || !includeAudio || keepsOriginalAudio}>
                        <SelectTrigger data-download-quality-trigger className="h-auto min-h-11 min-w-0 whitespace-normal bg-background px-3 text-left text-[13px] leading-5 sm:min-h-10 [&>span]:text-left [&>span]:line-clamp-none [&>span]:min-w-0 [&>span]:break-words [&>span]:[overflow-wrap:anywhere] [&>svg]:shrink-0"><SelectValue placeholder={copy.best} /></SelectTrigger>
                        <SelectContent>
                            {AUDIO_QUALITY_PRESETS.map((option) => <SelectItem key={option.quality} value={option.quality}>{option.quality === 'best' ? keepsOriginalAudio ? copy.originalAudio : copy.best : option.label}</SelectItem>)}
                        </SelectContent>
                    </Select>
                </label>
            </div>

            <div className="grid grid-cols-2 gap-1 rounded-lg bg-muted/55 p-1 sm:grid-cols-3">
                <CompactToggle checked={keepsOriginalAudio || includeAudio} disabled={running || keepsOriginalAudio} onChange={setIncludeAudio} label={keepsOriginalAudio ? copy.originalAudio : copy.includeAudio} />
                <CompactToggle checked={includeSubtitle && subtitles.length > 0} disabled={running || subtitles.length === 0} onChange={setIncludeSubtitle} label={subtitles.length ? copy.includeSubtitle : copy.noSubtitle} />
                <CompactToggle checked={includeCover && Boolean(capabilities.cover)} disabled={running || !capabilities.cover} onChange={setIncludeCover} label={capabilities.cover ? copy.includeCover : copy.coverUnavailable} />
            </div>

            {includeSubtitle && subtitles.length > 0 ? (
                <label data-download-quality-field className="block min-w-0 space-y-1.5 text-[13px] font-medium leading-5">
                    <span>{copy.subtitleTrack}</span>
                    <Select value={effectiveSubtitleId} onValueChange={setSubtitleId} disabled={running}>
                        <SelectTrigger data-download-quality-trigger className="h-auto min-h-11 min-w-0 whitespace-normal bg-background px-3 text-left text-[13px] leading-5 sm:min-h-10 [&>span]:text-left [&>span]:line-clamp-none [&>span]:min-w-0 [&>span]:break-words [&>span]:[overflow-wrap:anywhere] [&>svg]:shrink-0"><SelectValue /></SelectTrigger>
                        <SelectContent>
                            {subtitles.map((track, index) => (
                                <SelectItem key={subtitleKey(track, index)} value={subtitleKey(track, index)}>
                                    {getSubtitleDisplayName(track)}{track.format ? ` · ${track.format.toUpperCase()}` : ''}
                                </SelectItem>
                            ))}
                        </SelectContent>
                    </Select>
                </label>
            ) : null}

            <LocalEngineDownloadCard result={result} plan={localEnginePlan} disabled={running} />

            {warning ? <p role="status" className="border-t pt-3 text-xs text-muted-foreground">{warning}</p> : null}
            <p id={failureId} role="alert" aria-atomic="true" data-browser-export-error={failure ? '' : undefined}
                className={failure ? 'flex min-w-0 items-start gap-2 border-t pt-3 text-[13px] leading-5 text-destructive' : 'sr-only'}>
                {failure && <><CircleAlert className="mt-0.5 size-4 shrink-0" aria-hidden="true" /><span className="min-w-0 [overflow-wrap:anywhere]">{failure}</span></>}
            </p>
            {progress ? (
                <div className="space-y-2 border-t pt-3" role="status" aria-live="polite">
                    <div className="flex items-center justify-between gap-3 text-xs">
                        <span className="flex min-w-0 items-center gap-1.5 font-medium">
                            {running ? <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin" aria-hidden="true" /> : <Check className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />}
                            <span className="truncate">{copy.stages[progress.stage]}</span>
                        </span>
                        <span className="tabular-nums text-muted-foreground">{progress.stage === 'loading-ffmpeg' ? (progress.loaded ? formatBytes(progress.loaded) : null) : Math.round(progress.progress) + '%'}</span>
                    </div>
                    {progress.stage !== 'loading-ffmpeg' ? <Progress value={progress.progress} className="h-1" /> : null}
                    {progress.loaded && progress.total ? <div className="text-[10px] tabular-nums text-muted-foreground">{formatBytes(progress.loaded)} / {formatBytes(progress.total)}</div> : null}
                </div>
            ) : null}

            <div className="border-t pt-2">
                {running ? (
                    <Button type="button" variant="destructive" size="sm" className="h-auto min-h-11 w-full whitespace-normal sm:min-h-10" onClick={cancel}>
                        <X className="h-4 w-4" aria-hidden="true" />{copy.cancel}
                    </Button>
                ) : (
                    <Button type="button" variant="ghost" size="sm" className="h-auto min-h-11 w-full whitespace-normal text-muted-foreground hover:text-foreground sm:min-h-10" aria-describedby={failure ? failureId : undefined} onClick={startFinalExport}>
                        <PackageCheck className="h-4 w-4" aria-hidden="true" />{copy.browserAction}
                    </Button>
                )}
            </div>
        </section>
    );
}
