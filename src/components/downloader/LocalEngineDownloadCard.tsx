'use client';

import { useCallback, useEffect, useId, useMemo, useRef, useState } from 'react';
import { usePathname } from 'next/navigation';
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  ChevronDown,
  CircleX,
  ExternalLink,
  FolderOpen,
  HardDriveDownload,
  Info,
  Loader2,
  Pause,
  Play,
  Trash2,
  X,
} from 'lucide-react';

import { Button } from '@/components/ui/button';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { toast } from '@/lib/deferred-toast';
import { localEngineTerminalTone, type LocalEngineStatusTone } from '@/lib/local-engine-status-presentation';
import {
  cancelLocalEngineBridgeJob,
  cancelLocalEngineQueuedJob,
  discardLocalEngineResumeJob,
  getLocalEngineBridgeStatus,
  isDefiniteLocalDownloadRejection,
  localizeLocalEngineSubmissionMessage,
  LocalEngineBridgeSubmissionError,
  openLocalEngineDownloadFolder,
  pauseLocalEngineBridgeJob,
  resumeLocalEngineBridgeJob,
  submitLocalEngineBridgeJob,
  type LocalEngineBridgeJob,
  type LocalEngineBridgeStatus,
} from '@/lib/local-engine-bridge';
import {
  LOCAL_ENGINE_GITHUB_URL,
  LOCAL_ENGINE_RELEASE_URL,
  LOCAL_ENGINE_REQUIRED_VERSION,
  launchLocalDesktopEngine,
  resolveLocalDesktopVideoQuality,
  type LocalDesktopVideoSelection,
  type LocalEngineBrowser,
  type LocalEngineCollectionMode,
} from '@/lib/local-engine';
import {
  claimLocalDownloadReview, clearLocalDownloadReview, readLocalDownloadReview, type ReceiptReview,
} from '@/lib/local-download-receipt-review';
import type { SubtitleTrack, UnifiedParseResult } from '@/lib/types';
import { currentLocalCollectionSelection, type DownloadScope, type LocalCollectionSelection } from './collection-download-scope';

import {
  LocalEngineAdvancedControls,
  type LocalEngineAdvancedOptions,
} from './LocalEngineAdvancedControls';

type ResultData = NonNullable<UnifiedParseResult['data']>;

type AdvancedBridgeStatus = LocalEngineBridgeStatus & {
  aria2Ready?: boolean;
  advancedMedia?: boolean;
};

export type LocalEngineDownloadPlan = {
  videoSelection?: LocalDesktopVideoSelection | null;
  audioQuality: string;
  includeAudio: boolean;
  includeSubtitle: boolean;
  subtitleLanguage?: string | null;
  includeCover: boolean;
};

type Copy = {
  title: string;
  connected: string;
  disconnected: string;
  cookieSource: string;
  noCookies: string;
  edge: string;
  chrome: string;
  firefox: string;
  collection: string;
  single: string;
  all: string;
  selected: string;
  selectedCount: string;
  selectAll: string;
  clear: string;
  skipDownloaded: string;
  skipDownloadedHint: string;
  launch: string;
  queueAction: string;
  queueStatus: string;
  currentQueue: string;
  idleQueue: string;
  queueFull: string;
  queueJobs: string;
  cancel: string;
  cancelQueued: string;
  queuedCancelled: string;
  openFolder: string;
  install: string;
  githubMirror: string;
  privacy: string;
  sent: string;
  queued: string;
  launchHint: string;
  setup: string;
  setupHint: string;
};

const COPY: Record<string, Copy> = {
  zh: {
    title: '本机下载',
    connected: '已连接',
    disconnected: '未连接',
    cookieSource: '登录状态',
    noCookies: '不读取 Cookie（默认）',
    edge: 'Edge 登录状态',
    chrome: 'Chrome 登录状态',
    firefox: 'Firefox 登录状态',
    collection: '合集范围',
    single: '当前一项',
    all: '整个合集',
    selected: '选择部分',
    selectedCount: '已选 {count} 项',
    selectAll: '全选',
    clear: '清空',
    skipDownloaded: '跳过已下载内容',
    skipDownloadedHint: '开启后，本地引擎会记录成功下载的媒体 ID；再次下载同一内容时自动跳过。默认关闭。',
    launch: '下载最终成品',
    queueAction: '加入下载队列',
    queueStatus: '队列 {count}/{capacity}',
    currentQueue: '当前任务 · 等待 {count} 项',
    idleQueue: '当前空闲 · 等待 {count} 项',
    queueFull: '下载队列已满',
    queueJobs: '等待队列',
    cancel: '取消当前任务',
    cancelQueued: '取消排队任务',
    queuedCancelled: '已从下载队列移除',
    openFolder: '打开文件夹',
    install: '安装本地引擎',
    githubMirror: 'GitHub 备用线路',
    privacy: '默认只保存最终视频；Cookie、可选下载记录与 FFmpeg 处理留在本机。',
    sent: '任务已发送到 Galaxy Local Engine',
    queued: '任务已加入 Galaxy Local Engine 下载队列',
    launchHint: '需要 Galaxy Local Engine v{version}+。请下载对应版本、完整解压并运行 install.cmd。',
    setup: '安装说明',
    setupHint: '完整解压 ZIP → 放到长期使用目录 → 运行 install.cmd → 保持本地引擎运行。',
  },
  'zh-tw': {
    title: '本機下載', connected: '已連線', disconnected: '未連線', cookieSource: '登入狀態', noCookies: '不讀取 Cookie（預設）', edge: 'Edge 登入狀態', chrome: 'Chrome 登入狀態', firefox: 'Firefox 登入狀態', collection: '合輯範圍', single: '目前一項', all: '整個合輯', selected: '選擇部分', selectedCount: '已選 {count} 項', selectAll: '全選', clear: '清空', skipDownloaded: '略過已下載內容', skipDownloadedHint: '開啟後，本機引擎會記錄成功下載的媒體 ID；再次下載相同內容時自動略過。預設關閉。', launch: '下載最終成品', queueAction: '加入下載佇列', queueStatus: '佇列 {count}/{capacity}', currentQueue: '目前工作 · 等待 {count} 項', idleQueue: '目前閒置 · 等待 {count} 項', queueFull: '下載佇列已滿', queueJobs: '等待佇列', cancel: '取消目前工作', cancelQueued: '取消排隊工作', queuedCancelled: '已從下載佇列移除', openFolder: '開啟資料夾', install: '安裝本機引擎', githubMirror: 'GitHub 備用線路', privacy: '預設只保存最終影片；Cookie、可選下載記錄與 FFmpeg 處理留在本機。', sent: '工作已傳送到 Galaxy Local Engine', queued: '工作已加入 Galaxy Local Engine 下載佇列', launchHint: '需要 Galaxy Local Engine v{version}+。請下載對應版本、完整解壓並執行 install.cmd。', setup: '安裝說明', setupHint: '完整解壓 ZIP → 放到長期使用目錄 → 執行 install.cmd → 保持本機引擎運行。',
  },
  en: {
    title: 'Local download', connected: 'Connected', disconnected: 'Offline', cookieSource: 'Login session', noCookies: 'No cookies (default)', edge: 'Edge session', chrome: 'Chrome session', firefox: 'Firefox session', collection: 'Collection range', single: 'Current item', all: 'Entire collection', selected: 'Choose items', selectedCount: '{count} selected', selectAll: 'Select all', clear: 'Clear', skipDownloaded: 'Skip previously downloaded', skipDownloadedHint: 'When enabled, the local engine records successfully downloaded media IDs and skips them next time. Off by default.', launch: 'Download finished file', queueAction: 'Add to download queue', queueStatus: 'Queue {count}/{capacity}', currentQueue: 'Current job · {count} waiting', idleQueue: 'Idle · {count} waiting', queueFull: 'Download queue is full', queueJobs: 'Waiting queue', cancel: 'Cancel current job', cancelQueued: 'Cancel queued job', queuedCancelled: 'Removed from the download queue', openFolder: 'Open folder', install: 'Install local engine', githubMirror: 'GitHub mirror', privacy: 'Only the finished video is saved by default. Cookies, the optional archive and FFmpeg stay on this device.', sent: 'Job sent to Galaxy Local Engine', queued: 'Job added to the Galaxy Local Engine download queue', launchHint: 'Galaxy Local Engine v{version}+ is required. Download the matching ZIP, extract it fully, and run install.cmd.', setup: 'Setup', setupHint: 'Extract ZIP → move it to a permanent folder → run install.cmd → keep the engine running.',
  },
  ja: {
    title: 'ローカル保存', connected: '接続済み', disconnected: '未接続', cookieSource: 'ログイン状態', noCookies: 'Cookie を使わない（既定）', edge: 'Edge セッション', chrome: 'Chrome セッション', firefox: 'Firefox セッション', collection: 'コレクション範囲', single: '現在の1件', all: 'すべて', selected: '選択', selectedCount: '{count} 件選択', selectAll: 'すべて選択', clear: 'クリア', skipDownloaded: 'ダウンロード済みをスキップ', skipDownloadedHint: '有効にすると、成功したメディア ID を端末内に記録し、次回は同じ内容をスキップします。既定はオフです。', launch: '完成ファイルを保存', queueAction: 'ダウンロード待ちに追加', queueStatus: '待ち {count}/{capacity}', currentQueue: '現在の処理 · 待ち {count} 件', idleQueue: '待機中 · 待ち {count} 件', queueFull: 'ダウンロード待ちが上限です', queueJobs: '待機中', cancel: '現在の処理をキャンセル', cancelQueued: '待機ジョブを取消', queuedCancelled: 'ダウンロード待ちから削除しました', openFolder: 'フォルダーを開く', install: 'ローカルエンジンを導入', githubMirror: 'GitHub ミラー', privacy: '既定では完成動画だけを保存します。Cookie、任意の履歴、FFmpeg 処理は端末内に留まります。', sent: 'ジョブを送信しました', queued: 'ジョブをダウンロード待ちに追加しました', launchHint: 'Galaxy Local Engine v{version}+ が必要です。対応 ZIP を完全に展開し install.cmd を実行してください。', setup: 'セットアップ', setupHint: 'ZIP を展開 → 保存場所へ移動 → install.cmd → エンジンを起動したまま使用。',
  },
  es: {
    title: 'Descarga local', connected: 'Conectado', disconnected: 'Sin conexión', cookieSource: 'Sesión', noCookies: 'Sin cookies (predeterminado)', edge: 'Sesión de Edge', chrome: 'Sesión de Chrome', firefox: 'Sesión Firefox', collection: 'Rango de colección', single: 'Elemento actual', all: 'Toda la colección', selected: 'Elegir elementos', selectedCount: '{count} seleccionados', selectAll: 'Seleccionar todo', clear: 'Limpiar', skipDownloaded: 'Omitir lo ya descargado', skipDownloadedHint: 'Al activarlo, el motor local guarda los ID descargados correctamente y los omite la próxima vez. Desactivado por defecto.', launch: 'Descargar archivo final', queueAction: 'Añadir a la cola', queueStatus: 'Cola {count}/{capacity}', currentQueue: 'Tarea actual · {count} en espera', idleQueue: 'Inactivo · {count} en espera', queueFull: 'La cola está llena', queueJobs: 'Cola de espera', cancel: 'Cancelar tarea actual', cancelQueued: 'Cancelar tarea en cola', queuedCancelled: 'Eliminada de la cola de descargas', openFolder: 'Abrir carpeta', install: 'Instalar motor local', githubMirror: 'Espejo de GitHub', privacy: 'Por defecto solo se guarda el vídeo final. Cookies, archivo opcional y FFmpeg permanecen en este dispositivo.', sent: 'Tarea enviada al motor local', queued: 'Tarea añadida a la cola del motor local', launchHint: 'Se requiere Galaxy Local Engine v{version}+. Descarga el ZIP correspondiente, extráelo y ejecuta install.cmd.', setup: 'Instalación', setupHint: 'Extrae ZIP → mueve la carpeta → ejecuta install.cmd → mantén el motor abierto.',
  },
  ru: {
    title: 'Локальная загрузка', connected: 'Подключено', disconnected: 'Не подключено', cookieSource: 'Сессия', noCookies: 'Без cookies (по умолчанию)', edge: 'Сессия Edge', chrome: 'Сессия Chrome', firefox: 'Сессия Firefox', collection: 'Диапазон коллекции', single: 'Текущий элемент', all: 'Вся коллекция', selected: 'Выбрать элементы', selectedCount: 'Выбрано: {count}', selectAll: 'Выбрать всё', clear: 'Очистить', skipDownloaded: 'Пропускать уже загруженное', skipDownloadedHint: 'Если включено, локальный движок хранит ID успешно загруженных медиа и пропускает их в следующий раз. По умолчанию выключено.', launch: 'Скачать итоговый файл', queueAction: 'Добавить в очередь', queueStatus: 'Очередь {count}/{capacity}', currentQueue: 'Текущая задача · ждут {count}', idleQueue: 'Свободно · ждут {count}', queueFull: 'Очередь загрузок заполнена', queueJobs: 'Ожидающие задачи', cancel: 'Отменить текущую задачу', cancelQueued: 'Отменить задачу в очереди', queuedCancelled: 'Удалено из очереди загрузок', openFolder: 'Открыть папку', install: 'Установить локальный движок', githubMirror: 'Зеркало GitHub', privacy: 'По умолчанию сохраняется только итоговое видео. Cookies, опциональный архив и FFmpeg остаются на устройстве.', sent: 'Задание отправлено', queued: 'Задание добавлено в очередь загрузок', launchHint: 'Требуется Galaxy Local Engine v{version}+. Скачайте соответствующий ZIP, распакуйте и запустите install.cmd.', setup: 'Установка', setupHint: 'Распаковать ZIP → переместить папку → запустить install.cmd → оставить движок запущенным.',
  },
};


type ResumeCopy = {
  pause: string;
  pausing: string;
  recoverable: string;
  resume: string;
  discard: string;
  continueMode: string;
  restartMode: string;
  paused: string;
  interrupted: string;
  resumeStarted: string;
  resumeDiscarded: string;
};

const RESUME_COPY: Record<string, ResumeCopy> = {
  zh: {
    pause: '暂停当前', pausing: '正在保存断点并暂停', recoverable: '可恢复任务', resume: '继续任务', discard: '放弃恢复',
    continueMode: '断点续传', restartMode: '重新开始', paused: '已暂停', interrupted: '意外中断',
    resumeStarted: '已开始继续任务', resumeDiscarded: '已放弃该任务的恢复状态',
  },
  'zh-tw': {
    pause: '暫停目前工作', pausing: '正在保存進度並暫停', recoverable: '可恢復工作', resume: '繼續工作', discard: '放棄恢復',
    continueMode: '斷點續傳', restartMode: '重新開始', paused: '已暫停', interrupted: '意外中斷',
    resumeStarted: '已開始繼續工作', resumeDiscarded: '已放棄此工作的恢復狀態',
  },
  en: {
    pause: 'Pause current', pausing: 'Saving progress and pausing', recoverable: 'Recoverable jobs', resume: 'Resume', discard: 'Discard recovery',
    continueMode: 'Continue from checkpoint', restartMode: 'Restart required', paused: 'Paused', interrupted: 'Interrupted',
    resumeStarted: 'Recovery started', resumeDiscarded: 'Recovery state discarded',
  },
  ja: {
    pause: '現在の処理を一時停止', pausing: '進捗を保存して停止中', recoverable: '再開可能なジョブ', resume: '再開', discard: '復旧状態を破棄',
    continueMode: 'チェックポイントから再開', restartMode: '最初から再開', paused: '一時停止', interrupted: '中断',
    resumeStarted: '再開を開始しました', resumeDiscarded: '復旧状態を破棄しました',
  },
  es: {
    pause: 'Pausar actual', pausing: 'Guardando progreso y pausando', recoverable: 'Tareas recuperables', resume: 'Reanudar', discard: 'Descartar recuperación',
    continueMode: 'Continuar desde punto guardado', restartMode: 'Reinicio requerido', paused: 'Pausada', interrupted: 'Interrumpida',
    resumeStarted: 'Recuperación iniciada', resumeDiscarded: 'Estado de recuperación descartado',
  },
  ru: {
    pause: 'Приостановить', pausing: 'Сохранение прогресса и остановка', recoverable: 'Восстанавливаемые задачи', resume: 'Продолжить', discard: 'Удалить восстановление',
    continueMode: 'Продолжить с контрольной точки', restartMode: 'Нужен перезапуск', paused: 'Приостановлено', interrupted: 'Прервано',
    resumeStarted: 'Восстановление запущено', resumeDiscarded: 'Состояние восстановления удалено',
  },
};

// The loopback engine reports the entire local queue, not necessarily the
// source currently displayed by this website. Never imply this result page's
// media was saved merely because the latest local job reached a terminal state.
type StatusCopy = {
  latest: string; complete: string; reportedComplete: string; partial: string;
  archive: string; archiveUnverified: string; noOutput: string; failed: string;
  cancelled: string; unknown: string; track: string; job: string; processing: string;
  files: string; items: string;
};

const STATUS_COPY: Record<string, StatusCopy> = {
  zh: { latest: '最近一次本机任务', complete: '核验完成', reportedComplete: '引擎报告完成', partial: '部分完成',
    archive: '归档跳过', archiveUnverified: '成品未核验', noOutput: '未生成最终文件', failed: '下载失败', cancelled: '已取消',
    unknown: '进度未知', track: '当前文件 / 轨道', job: '任务进度', processing: '正在处理 · 进度未知',
    files: '已确认 {count} 个文件', items: '已核验 {verified}/{expected} 项' },
  'zh-tw': { latest: '最近一次本機工作', complete: '核驗完成', reportedComplete: '引擎回報完成', partial: '部分完成',
    archive: '歸檔略過', archiveUnverified: '成品未核驗', noOutput: '未產生最終檔案', failed: '下載失敗', cancelled: '已取消',
    unknown: '進度未知', track: '目前檔案 / 軌道', job: '工作進度', processing: '正在處理 · 進度未知',
    files: '已確認 {count} 個檔案', items: '已核驗 {verified}/{expected} 項' },
  en: { latest: 'Latest local engine job', complete: 'Verified complete', reportedComplete: 'Engine reports completion', partial: 'Partial output',
    archive: 'Skipped by archive', archiveUnverified: 'Output unverified', noOutput: 'No final file produced', failed: 'Download failed', cancelled: 'Cancelled',
    unknown: 'Progress unknown', track: 'Current file / track', job: 'Job progress', processing: 'Processing · progress unknown',
    files: 'Confirmed files: {count}', items: '{verified}/{expected} verified items' },
  ja: { latest: '直近のローカルジョブ', complete: '確認済みの完了', reportedComplete: 'エンジンが完了を報告', partial: '一部のみ完成',
    archive: '履歴によりスキップ', archiveUnverified: '出力未確認', noOutput: '最終ファイルなし', failed: 'ダウンロード失敗', cancelled: 'キャンセル済み',
    unknown: '進捗不明', track: '現在のファイル / トラック', job: 'ジョブの進捗', processing: '処理中 · 進捗不明',
    files: '確認済みファイル {count} 件', items: '確認済み {verified}/{expected} 件' },
  es: { latest: 'Última tarea local', complete: 'Finalización verificada', reportedComplete: 'El motor informa de que ha terminado', partial: 'Resultado parcial',
    archive: 'Omitida por el historial', archiveUnverified: 'Resultado sin verificar', noOutput: 'Sin archivo final', failed: 'Descarga fallida', cancelled: 'Cancelada',
    unknown: 'Progreso desconocido', track: 'Archivo / pista actual', job: 'Progreso de la tarea', processing: 'Procesando · progreso desconocido',
    files: 'Archivos confirmados: {count}', items: '{verified}/{expected} elementos verificados' },
  ru: { latest: 'Последняя локальная задача', complete: 'Завершено и проверено', reportedComplete: 'Движок сообщает о завершении', partial: 'Частичный результат',
    archive: 'Пропущено по истории', archiveUnverified: 'Результат не проверен', noOutput: 'Итоговый файл не создан', failed: 'Ошибка загрузки', cancelled: 'Отменено',
    unknown: 'Ход выполнения неизвестен', track: 'Текущий файл / дорожка', job: 'Ход выполнения задачи', processing: 'Обработка · ход выполнения неизвестен',
    files: 'Подтверждено файлов: {count}', items: 'Проверено: {verified}/{expected}' },
};

const REVIEW_COPY: Record<string, {review: string; storage: string}> = {
  zh: {review: '我已核对本机任务，允许再次提交', storage: '无法保存本标签页的回执核对状态。为防止重复提交，请检查浏览器存储权限后刷新。'},
  'zh-tw': {review: '我已核對本機工作，允許再次提交', storage: '無法儲存本分頁的回執核對狀態。為防止重複提交，請檢查瀏覽器儲存權限後重新整理。'},
  en: {review: 'I checked Local Engine. Allow another submission', storage: 'This tab cannot save the receipt review state. To prevent a duplicate submission, check browser storage permissions and reload.'},
  ja: {review: 'ローカルエンジンの状態を確認しました。再送信を許可', storage: 'このタブの送信確認状態を保存できません。重複送信を避けるため、ブラウザーの保存権限を確認して再読み込みしてください。'},
  es: {review: 'He comprobado el motor local. Permitir otro envío', storage: 'No se puede guardar el estado de revisión en esta pestaña. Para evitar envíos duplicados, comprueba los permisos de almacenamiento y recarga.'},
  ru: {review: 'Я проверил локальный движок. Разрешить повторную отправку', storage: 'Не удалось сохранить статус проверки в этой вкладке. Чтобы избежать повтора, проверьте разрешения хранилища браузера и перезагрузите страницу.'},
};

function reviewStorage(): Storage | null {
  try { return window.sessionStorage; } catch { return null; }
}

const REVIEW_CHANGED = 'galaxy-local-download-review-changed';

function terminalLabel(status: LocalEngineBridgeStatus, copy: StatusCopy): string | null {
  if (status.state === 'failed') {
    switch (status.outputOutcome) {
      case 'partial': return copy.partial;
      case 'archive-skip': return copy.archive;
      case 'archive-unverified': return copy.archiveUnverified;
      case 'no-output': return copy.noOutput;
      default: return copy.failed;
    }
  }
  if (status.state === 'cancelled') return copy.cancelled;
  if (status.state === 'completed') {
    if (status.outputOutcome && status.outputOutcome !== 'complete') return copy.archiveUnverified;
    return status.outputOutcome === 'complete' && (status.verifiedOutputCount ?? 0) > 0
      ? copy.complete : copy.reportedComplete;
  }
  return null;
}

// One quiet semantic surface, with readable text and icon as well as color.
const STATUS_TONES: Record<LocalEngineStatusTone, { panel: string; icon: string; Indicator: typeof Info }> = {
  success: {
    panel: 'border-[hsl(var(--success)/0.3)] bg-[hsl(var(--success)/0.06)]',
    icon: 'text-[hsl(var(--success))]',
    Indicator: CheckCircle2,
  },
  warning: {
    panel: 'border-[hsl(var(--warning)/0.4)] bg-[hsl(var(--warning)/0.07)]',
    icon: 'text-[hsl(var(--warning))]',
    Indicator: AlertTriangle,
  },
  error: {
    panel: 'border-[hsl(var(--destructive)/0.35)] bg-[hsl(var(--destructive)/0.055)]',
    icon: 'text-destructive',
    Indicator: CircleX,
  },
  neutral: {
    panel: 'border-border bg-muted/30',
    icon: 'text-muted-foreground',
    Indicator: Info,
  },
};

function resumeCopyFor(pathname: string | null): ResumeCopy {
  const locale = pathname?.split('/').filter(Boolean)[0] || 'en';
  return RESUME_COPY[locale] || RESUME_COPY.en;
}

function copyFor(pathname: string | null): Copy {
  const locale = pathname?.split('/').filter(Boolean)[0] || 'en';
  return COPY[locale] || COPY.en;
}

function sleep(ms: number) {
  return new Promise((resolve) => window.setTimeout(resolve, ms));
}

function scopedSingleSourceUrl(result: ResultData): string {
  const source = typeof result.url === 'string' ? result.url.trim() : '';
  if (!source) return '';
  if ((result.platform === 'bili' || result.platform === 'bilibili') && result.currentPage) {
    try {
      const url = new URL(source);
      url.searchParams.set('p', String(result.currentPage));
      return url.toString();
    } catch {
      return source;
    }
  }
  return source;
}

function compactItemTitle(value: string, index: number): string {
  const title = value.trim();
  return title || `#${index}`;
}

function scopedSubtitles(result: ResultData): SubtitleTrack[] {
  const currentPage = result.pages?.find((page) => page.page === result.currentPage);
  if (currentPage?.subtitles?.length) return currentPage.subtitles;
  const currentVideo = result.videos?.find((video) => video.id === result.currentItemId);
  if (currentVideo?.subtitles?.length) return currentVideo.subtitles;
  return result.subtitles || [];
}

export function LocalEngineDownloadCard({
  result,
  plan,
  scope = 'result',
  disabled = false,
}: {
  result: ResultData;
  plan: LocalEngineDownloadPlan;
  scope?: DownloadScope;
  disabled?: boolean;
}) {
  const pathname = usePathname();
  const copy = copyFor(pathname);
  const resumeCopy = resumeCopyFor(pathname);
  const locale = pathname?.split('/').filter(Boolean)[0] || 'en';
  const statusCopy = STATUS_COPY[locale] || STATUS_COPY.en;
  const reviewCopy = REVIEW_COPY[locale] || REVIEW_COPY.en;
  const launchHint = copy.launchHint.replace('{version}', LOCAL_ENGINE_REQUIRED_VERSION);
  const collectionItems = useMemo(() => result.pages?.filter((page) => page.page > 0) || [], [result.pages]);
  const subtitleTracks = useMemo(() => scopedSubtitles(result), [result]);
  const hasCollection = collectionItems.length > 1;
  const currentItem = result.currentPage && collectionItems.some((item) => item.page === result.currentPage)
    ? result.currentPage
    : collectionItems[0]?.page || 1;

  const [browser, setBrowser] = useState<LocalEngineBrowser>('none');
  const [bridge, setBridge] = useState<LocalEngineBridgeStatus | null>(null);
  const [launching, setLaunching] = useState(false);
  const [receiptReview, setReceiptReview] = useState<ReceiptReview>({kind:'loading'});
  const [launchFeedback, setLaunchFeedback] = useState<{kind:'status'|'alert';text:string} | null>(null);
  const launchInFlight = useRef(false);
  const launchButton = useRef<HTMLButtonElement>(null);
  const receiptWarningId = useId();
  useEffect(() => {
    const restore = () => setReceiptReview(readLocalDownloadReview(reviewStorage()));
    const restoreFromCache = (event: PageTransitionEvent) => { if (event.persisted) restore(); };
    restore();
    window.addEventListener('pageshow', restoreFromCache);
    window.addEventListener(REVIEW_CHANGED, restore);
    return () => {
      window.removeEventListener('pageshow', restoreFromCache);
      window.removeEventListener(REVIEW_CHANGED, restore);
    };
  }, []);
  const [pausing, setPausing] = useState(false);
  const [controllingResumeJobId, setControllingResumeJobId] = useState<string | null>(null);
  const [cancellingQueuedJobId, setCancellingQueuedJobId] = useState<string | null>(null);
  const originalSourceUrl = typeof result.url === 'string' ? result.url.trim() : '';
  const collectionIdentity = JSON.stringify([scope, originalSourceUrl, currentItem, result.currentItemId, collectionItems.map(item => [item.page, item.cid])]);
  const [collectionSelection, setCollectionSelection] = useState<LocalCollectionSelection>(() => ({ identity: collectionIdentity, mode: 'single', items: [currentItem] }));
  const { mode: collectionMode, items: selectedItems } = currentLocalCollectionSelection(collectionSelection, collectionIdentity, currentItem, hasCollection);
  const setSelectedItems = (next: number[] | ((previous: number[]) => number[])) => setCollectionSelection(previous => {
    const current = currentLocalCollectionSelection(previous, collectionIdentity, currentItem, hasCollection);
    return { ...current, items: typeof next === 'function' ? next(current.items) : next };
  });
  const [skipPreviouslyDownloaded, setSkipPreviouslyDownloaded] = useState(false);
  const [advancedOptions, setAdvancedOptions] = useState<LocalEngineAdvancedOptions>(() => ({
    segmentStart: '',
    segmentEnd: '',
    splitChapters: false,
    subtitleMode: 'both',
    subtitleLanguages: [],
    audioLanguages: [],
    sponsorBlockCategories: [],
    useAria2c: false,
  }));

  const singleSourceUrl = scopedSingleSourceUrl(result);
  const sourceUrl = collectionMode === 'single' ? singleSourceUrl : originalSourceUrl;
  const supported = sourceUrl.startsWith('http://') || sourceUrl.startsWith('https://');

  useEffect(() => {
    setCollectionSelection({ identity: collectionIdentity, mode: 'single', items: [currentItem] });
    setLaunchFeedback(null);
  }, [collectionIdentity, currentItem]);

  const refreshBridge = useCallback(async () => {
    const next = await getLocalEngineBridgeStatus();
    setBridge(next);
    return next;
  }, []);

  useEffect(() => {
    if (!supported) return;
    let active = true;
    const refresh = async () => {
      const next = await getLocalEngineBridgeStatus();
      if (active) setBridge(next);
    };
    void refresh();
    const timer = window.setInterval(() => void refresh(), 2500);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [supported]);

  if (!supported) return null;

  const normalizedSelectedItems = selectedItems.length ? selectedItems : [currentItem];
  const engineCollectionMode: LocalEngineCollectionMode = collectionMode === 'single' && currentItem > 1
    ? 'selected'
    : collectionMode;
  const engineSelectedItems = engineCollectionMode === 'selected'
    ? (collectionMode === 'single' ? [currentItem] : normalizedSelectedItems)
    : undefined;
  const advancedBridge = bridge as AdvancedBridgeStatus | null;

  const localJob: LocalEngineBridgeJob & LocalEngineAdvancedOptions = {
    sourceUrl,
    displayTitle: typeof result.title === 'string' ? result.title : undefined,
    videoQuality: resolveLocalDesktopVideoQuality(plan.videoSelection),
    audioQuality: plan.audioQuality || 'best',
    includeAudio: plan.includeAudio,
    includeSubtitle: plan.includeSubtitle,
    subtitleLanguage: plan.includeSubtitle ? plan.subtitleLanguage || null : null,
    includeCover: plan.includeCover,
    skipPreviouslyDownloaded,
    browser,
    collectionMode: engineCollectionMode,
    selectedItems: engineSelectedItems,
    playlist: engineCollectionMode === 'all',
    ...advancedOptions,
    useAria2c: Boolean(advancedBridge?.aria2Ready && advancedOptions.useAria2c),
  };

  const finalLabel = bridge ? terminalLabel(bridge, statusCopy) : null;
  const finalTone = bridge ? localEngineTerminalTone(bridge) : 'neutral';
  const finalPresentation = STATUS_TONES[finalTone];
  const FinalIndicator = finalPresentation.Indicator;
  const feedbackTone: LocalEngineStatusTone = launchFeedback?.kind === 'alert' ? 'error' : 'neutral';
  const FeedbackIndicator = STATUS_TONES[feedbackTone].Indicator;
  const determinateProgress = bridge?.state === 'downloading' && bridge.progressDeterminate === true
    && (bridge.progressScope === 'job' || bridge.progressScope === 'file');
  const activePercent = determinateProgress ? Math.floor(Math.min(99, bridge.progress)) : null;
  const confirmedItems = bridge?.verifiedItemCount !== undefined && bridge.expectedItemCount != null
    && bridge.expectedItemCount > 0 && bridge.verifiedItemCount <= bridge.expectedItemCount
    ? statusCopy.items.replace('{verified}', String(bridge.verifiedItemCount)).replace('{expected}', String(bridge.expectedItemCount))
    : null;
  const launchBlocked = receiptReview.kind !== 'ready';
  const queueCapacity = bridge?.queueCapacity || 0;
  const queueLength = bridge?.queueLength || 0;
  const queuedJobs = bridge?.queuedJobs || [];
  const resumeJobs = bridge?.resumeJobs || [];
  const queueFull = Boolean(bridge?.busy && queueCapacity > 0 && queueLength >= queueCapacity);
  const queueStatus = copy.queueStatus
    .replace('{count}', String(queueLength))
    .replace('{capacity}', String(queueCapacity || '—'));
  const currentQueueText = (bridge?.busy ? copy.currentQueue : copy.idleQueue)
    .replace('{count}', queueCapacity > 0 ? `${queueLength}/${queueCapacity}` : String(queueLength));

  const setMode = (mode: LocalEngineCollectionMode) => {
    if (!hasCollection) return;
    setCollectionSelection(previous => {
      const current = currentLocalCollectionSelection(previous, collectionIdentity, currentItem, hasCollection);
      return { ...current, mode, items: mode === 'selected' && !current.items.length ? [currentItem] : current.items };
    });
  };

  const toggleItem = (page: number) => {
    setSelectedItems((previous) => previous.includes(page)
      ? previous.filter((item) => item !== page)
      : [...previous, page].sort((a, b) => a - b));
  };

  const handleLaunch = async () => {
    if (
      disabled || launchBlocked || launchInFlight.current || launching || queueFull
      || (collectionMode === 'selected' && selectedItems.length === 0)
    ) return;

    // Re-read the tab marker at the dispatch boundary. A restored card or a
    // previously unmounted request must not race a new submission.
    const current = readLocalDownloadReview(reviewStorage());
    if (current.kind !== 'ready') {
      setReceiptReview(current);
      return;
    }
    launchInFlight.current = true;
    setLaunching(true);
    setLaunchFeedback(null);
    try {
      if (bridge) {
        const wasBusy = bridge.busy;
        let ticket: string;
        try {
          ticket = Array.from(crypto.getRandomValues(new Uint32Array(4)), value => value.toString(16).padStart(8, '0')).join('');
        } catch {
          setReceiptReview({kind:'unavailable'});
          return;
        }
        const claimed = claimLocalDownloadReview(reviewStorage(), ticket);
        if (claimed.kind !== 'claimed') {
          setReceiptReview(claimed);
          return;
        }
        setReceiptReview({kind:'review',ticket});
        window.dispatchEvent(new Event(REVIEW_CHANGED));
        try {
          const message = await submitLocalEngineBridgeJob(localJob);
          const nextReview = clearLocalDownloadReview(reviewStorage(), ticket);
          setReceiptReview(nextReview);
          if (nextReview.kind !== 'unavailable') window.dispatchEvent(new Event(REVIEW_CHANGED));
          setLaunchFeedback({kind:'status',text:wasBusy ? `${copy.queued} · ${message}` : copy.sent});
        } catch (error) {
          if (isDefiniteLocalDownloadRejection(error)) {
            const nextReview = clearLocalDownloadReview(reviewStorage(), ticket);
            setReceiptReview(nextReview);
            if (nextReview.kind !== 'unavailable') window.dispatchEvent(new Event(REVIEW_CHANGED));
            setLaunchFeedback({kind:'alert',text:error instanceof Error ? error.message : String(error)});
          } else {
            // No reliable ACK. The marker remains for this tab, including
            // after a reparse or reload. Never retry or silently fall back.
            const observed = readLocalDownloadReview(reviewStorage());
            setReceiptReview(observed.kind === 'ready' ? {kind:'review',ticket} : observed);
          }
        }
        await refreshBridge();
        return;
      }

      launchLocalDesktopEngine(localJob);
      for (let attempt = 0; attempt < 10; attempt += 1) {
        await sleep(attempt === 0 ? 500 : 700);
        const next = await refreshBridge();
        if (next) {
          setLaunchFeedback({kind:'status',text:copy.sent});
          return;
        }
      }
      setLaunchFeedback({kind:'status',text:launchHint});
    } catch (error) {
      setLaunchFeedback({kind:'alert',text:error instanceof Error ? error.message : String(error)});
    } finally {
      launchInFlight.current = false;
      setLaunching(false);
    }
  };

  const handleReceiptReviewed = () => {
    if (launchInFlight.current || receiptReview.kind !== 'review') return;
    const next = clearLocalDownloadReview(reviewStorage(), receiptReview.ticket);
    setReceiptReview(next);
    if (next.kind !== 'unavailable') window.dispatchEvent(new Event(REVIEW_CHANGED));
    // This is an explicit review acknowledgement, not a retry. Keep keyboard
    // focus useful when the acknowledgement control disappears.
    if (next.kind === 'ready') window.requestAnimationFrame(() => launchButton.current?.focus());
  };

  const handleCancel = async () => {
    try {
      await cancelLocalEngineBridgeJob();
      await refreshBridge();
    } catch (error) {
      toast.error(copy.cancel, { description: error instanceof Error ? error.message : String(error) });
    }
  };

  const handlePause = async () => {
    if (pausing || !bridge?.canPause) return;
    setPausing(true);
    try {
      const message = await pauseLocalEngineBridgeJob();
      toast.message(resumeCopy.pausing, { description: message });
      await refreshBridge();
    } catch (error) {
      toast.error(resumeCopy.pause, { description: error instanceof Error ? error.message : String(error) });
    } finally {
      setPausing(false);
    }
  };

  const handleResume = async (jobId: string) => {
    if (controllingResumeJobId || bridge?.busy) return;
    setControllingResumeJobId(jobId);
    try {
      const message = await resumeLocalEngineBridgeJob(jobId);
      toast.success(resumeCopy.resumeStarted, { description: message });
      await refreshBridge();
    } catch (error) {
      await refreshBridge();
      toast.error(resumeCopy.resume, { description: error instanceof Error ? error.message : String(error) });
    } finally {
      setControllingResumeJobId(null);
    }
  };

  const handleDiscardResume = async (jobId: string) => {
    if (controllingResumeJobId) return;
    setControllingResumeJobId(jobId);
    try {
      const message = await discardLocalEngineResumeJob(jobId);
      toast.success(resumeCopy.resumeDiscarded, { description: message });
      await refreshBridge();
    } catch (error) {
      await refreshBridge();
      toast.error(resumeCopy.discard, { description: error instanceof Error ? error.message : String(error) });
    } finally {
      setControllingResumeJobId(null);
    }
  };


  const handleCancelQueued = async (jobId: string) => {
    if (cancellingQueuedJobId) return;
    setCancellingQueuedJobId(jobId);
    try {
      await cancelLocalEngineQueuedJob(jobId);
      await refreshBridge();
      toast.success(copy.queuedCancelled);
    } catch (error) {
      await refreshBridge();
      if (error instanceof LocalEngineBridgeSubmissionError && error.code === 'QUEUE_ITEM_NOT_FOUND') return;
      toast.error(copy.cancelQueued, { description: error instanceof Error ? error.message : String(error) });
    } finally {
      setCancellingQueuedJobId(null);
    }
  };

  const handleOpenFolder = async () => {
    try {
      await openLocalEngineDownloadFolder();
    } catch (error) {
      toast.error(copy.openFolder, { description: error instanceof Error ? error.message : String(error) });
    }
  };

  const modeButton = (mode: LocalEngineCollectionMode, label: string) => (
    <button
      type="button"
      aria-pressed={collectionMode === mode}
      disabled={disabled}
      onClick={() => setMode(mode)}
      className={`h-8 rounded-md px-2 text-[11px] font-medium outline-none transition-[background-color,color,transform] duration-150 active:scale-[0.96] focus-visible:ring-2 focus-visible:ring-ring ${
        collectionMode === mode
          ? 'bg-foreground text-background'
          : 'text-muted-foreground hover:bg-muted hover:text-foreground'
      }`}
    >
      {label}
    </button>
  );

  return (
    <section className="min-w-0 border-t pt-3">
      <div data-local-engine-header className="grid min-w-0 grid-cols-[minmax(0,1fr)_auto] items-center gap-x-2 gap-y-1 md:grid-cols-[auto_minmax(0,1fr)_auto] md:gap-x-3">
        <div className="flex min-w-0 items-start gap-2">
          <span
            className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${bridge ? 'bg-[hsl(var(--success))]' : 'bg-muted-foreground/35'}`}
            aria-hidden="true"
          />
          <span data-local-engine-heading className="min-w-0 break-words text-sm font-semibold leading-5 [overflow-wrap:anywhere]">
            {copy.title}
          </span>
        </div>
        <div className="col-span-2 row-start-2 flex min-w-0 flex-wrap items-center gap-x-2.5 gap-y-0.5 ps-4 text-xs leading-5 text-muted-foreground md:col-span-1 md:col-start-2 md:row-start-1 md:ps-0">
          <span data-local-engine-connection className="min-w-0 break-words [overflow-wrap:anywhere]">
            {bridge ? `${copy.connected} · v${bridge.version}` : copy.disconnected}
          </span>
          {bridge ? (
            <span data-local-engine-queue-status className="min-w-0 break-words tabular-nums [overflow-wrap:anywhere]">
              {currentQueueText}
            </span>
          ) : null}
        </div>
        {bridge ? (
          <Button type="button" variant="ghost" size="sm"
            className="col-start-2 row-start-1 h-auto min-h-11 max-w-[136px] gap-1.5 whitespace-normal px-2.5 text-xs leading-4 text-muted-foreground hover:text-foreground md:col-start-3 md:min-h-9 md:max-w-none"
            onClick={() => void handleOpenFolder()}>
            <FolderOpen className="h-4 w-4" aria-hidden="true" />
            <span className="min-w-0 break-words [overflow-wrap:anywhere]">{copy.openFolder}</span>
          </Button>
        ) : null}
      </div>

      {bridge && finalLabel ? (
        <div data-local-engine-terminal data-status-tone={finalTone} role="status" aria-live="polite"
          className={`mt-3 min-w-0 space-y-1.5 rounded-lg border px-3 py-2.5 ${finalPresentation.panel}`}>
          <p className="text-xs leading-4 text-muted-foreground">{statusCopy.latest}</p>
          <p className="flex min-w-0 items-start gap-2 text-sm font-semibold leading-5">
            <FinalIndicator className={`mt-0.5 h-4 w-4 shrink-0 ${finalPresentation.icon}`} aria-hidden="true" />
            <span className="min-w-0 break-words [overflow-wrap:anywhere]">{finalLabel}</span>
          </p>
          {bridge.verifiedOutputCount !== undefined || confirmedItems ? (
            <p className="break-words ps-6 text-[13px] font-medium leading-5 text-foreground tabular-nums">
              {[
                bridge.verifiedOutputCount !== undefined ? statusCopy.files.replace('{count}', String(bridge.verifiedOutputCount)) : null,
                confirmedItems,
              ].filter(Boolean).join(' · ')}
            </p>
          ) : null}
          {bridge.detail ? <p className="whitespace-pre-wrap break-words ps-6 text-[13px] leading-5 text-muted-foreground [overflow-wrap:anywhere]">{bridge.detail}</p> : null}
        </div>
      ) : bridge?.busy ? (
        <div data-local-engine-progress className="mt-3 min-w-0 space-y-1.5" role="status" aria-live="polite">
          <div className="flex flex-wrap items-center justify-between gap-1 text-xs text-muted-foreground">
            <span>{activePercent !== null
              ? (bridge.progressScope === 'file' ? statusCopy.track : statusCopy.job)
              : (bridge.state === 'processing' ? statusCopy.processing : statusCopy.unknown)}</span>
            {activePercent !== null ? <span className="shrink-0 tabular-nums">{activePercent}%</span> : null}
          </div>
          {activePercent !== null ? (
            <div role="progressbar" aria-label={bridge.progressScope === 'file' ? statusCopy.track : statusCopy.job}
              aria-valuemin={0} aria-valuemax={100} aria-valuenow={activePercent} className="h-1 overflow-hidden bg-muted">
              <div className="h-full bg-foreground transition-[width] duration-150 motion-reduce:transition-none motion-reduce:duration-0" style={{ width: `${activePercent}%` }} />
            </div>
          ) : null}
          <p className="break-words text-[13px] leading-5 text-muted-foreground [overflow-wrap:anywhere]">{bridge.detail || bridge.status}</p>
          <div className="flex flex-wrap justify-between gap-3 text-xs tabular-nums text-muted-foreground">
            <span>{bridge.speed}</span><span>{bridge.downloaded}</span><span>ETA {bridge.eta}</span>
          </div>
        </div>
      ) : null}

      {queuedJobs.length > 0 ? (
        <div className="mt-3 border-y" aria-label={copy.queueJobs}>
          <div className="flex min-h-8 items-center justify-between gap-2 px-1 text-[11px] font-medium">
            <span>{copy.queueJobs}</span>
            <span className="tabular-nums text-muted-foreground">{queueStatus}</span>
          </div>
          <div className="divide-y border-t">
            {queuedJobs.map((queuedJob) => {
              const cancelling = cancellingQueuedJobId === queuedJob.id;
              return (
                <div key={queuedJob.id} className="flex min-h-9 min-w-0 items-center gap-2 px-1 py-1">
                  <span className="w-6 shrink-0 text-[10px] tabular-nums text-muted-foreground">#{queuedJob.position}</span>
                  <div className="min-w-0 flex-1">
                    <div className="truncate text-xs font-medium" title={queuedJob.label}>{queuedJob.label}</div>
                    {queuedJob.sourceHost && queuedJob.sourceHost !== queuedJob.label ? (
                      <div className="truncate text-[10px] text-muted-foreground">{queuedJob.sourceHost}</div>
                    ) : null}
                  </div>
                  <button
                    type="button"
                    disabled={disabled || cancellingQueuedJobId !== null}
                    onClick={() => void handleCancelQueued(queuedJob.id)}
                    aria-label={`${copy.cancelQueued}: ${queuedJob.label}`}
                    title={copy.cancelQueued}
                    className="ui-pressable inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-md text-muted-foreground outline-none hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring disabled:pointer-events-none disabled:opacity-50"
                  >
                    {cancelling ? <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" /> : <X className="h-3.5 w-3.5" aria-hidden="true" />}
                  </button>
                </div>
              );
            })}
          </div>
        </div>
      ) : null}

      {resumeJobs.length > 0 ? (
        <div className="mt-3 border-y" aria-label={resumeCopy.recoverable}>
          <div className="flex min-h-8 items-center justify-between gap-2 px-1 text-[11px] font-medium">
            <span>{resumeCopy.recoverable}</span>
            <span className="tabular-nums text-muted-foreground">{resumeJobs.length}</span>
          </div>
          <div className="divide-y border-t">
            {resumeJobs.map((resumeJob) => {
              const controlling = controllingResumeJobId === resumeJob.id;
              const recoveryLabel = resumeJob.resumeMode === 'continue' ? resumeCopy.continueMode : resumeCopy.restartMode;
              const stateLabel = resumeJob.state === 'paused' ? resumeCopy.paused : resumeCopy.interrupted;
              return (
                <div key={resumeJob.id} className="flex min-h-11 min-w-0 items-center gap-2 px-1 py-1.5">
                  <div className="min-w-0 flex-1">
                    <div className="flex min-w-0 items-center gap-2">
                      <span className="truncate text-xs font-medium" title={resumeJob.label}>{resumeJob.label}</span>
                      <span className="shrink-0 rounded border px-1 py-0.5 text-[9px] text-muted-foreground">{recoveryLabel}</span>
                    </div>
                    <div className="mt-0.5 flex min-w-0 items-center gap-2 text-[10px] text-muted-foreground">
                      <span className="truncate">{resumeJob.sourceHost || stateLabel}</span>
                      <span className="shrink-0 tabular-nums">{Math.round(resumeJob.progress)}%</span>
                      <span className="shrink-0">{resumeJob.downloaded}</span>
                    </div>
                  </div>
                  <button
                    type="button"
                    disabled={disabled || Boolean(bridge?.busy) || controllingResumeJobId !== null}
                    onClick={() => void handleResume(resumeJob.id)}
                    aria-label={`${resumeCopy.resume}: ${resumeJob.label}`}
                    title={`${resumeCopy.resume} · ${recoveryLabel}`}
                    className="ui-pressable inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-md text-muted-foreground outline-none hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring disabled:pointer-events-none disabled:opacity-50"
                  >
                    {controlling ? <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" /> : <Play className="h-3.5 w-3.5" aria-hidden="true" />}
                  </button>
                  <button
                    type="button"
                    disabled={disabled || controllingResumeJobId !== null}
                    onClick={() => void handleDiscardResume(resumeJob.id)}
                    aria-label={`${resumeCopy.discard}: ${resumeJob.label}`}
                    title={resumeCopy.discard}
                    className="ui-pressable inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-md text-muted-foreground outline-none hover:bg-destructive/10 hover:text-destructive focus-visible:ring-2 focus-visible:ring-ring disabled:pointer-events-none disabled:opacity-50"
                  >
                    <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                  </button>
                </div>
              );
            })}
          </div>
        </div>
      ) : null}


      <div className={`mt-3 grid gap-2 ${hasCollection ? 'lg:grid-cols-[minmax(0,1fr)_minmax(0,1.25fr)]' : ''}`}>
        <label className="space-y-1.5 text-[11px] font-medium text-muted-foreground">
          <span>{copy.cookieSource}</span>
          <Select value={browser} onValueChange={(value) => setBrowser(value as LocalEngineBrowser)} disabled={disabled}>
            <SelectTrigger className="h-8 bg-background text-xs">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="none">{copy.noCookies}</SelectItem>
              <SelectItem value="edge">{copy.edge}</SelectItem>
              <SelectItem value="chrome">{copy.chrome}</SelectItem>
              <SelectItem value="firefox">{copy.firefox}</SelectItem>
            </SelectContent>
          </Select>
        </label>

        {hasCollection ? (
          <div className="space-y-1.5">
            <div className="text-[11px] font-medium text-muted-foreground">{copy.collection}</div>
            <div className="grid grid-cols-3 gap-0.5 rounded-md border bg-background p-0.5">
              {modeButton('single', copy.single)}
              {modeButton('all', copy.all)}
              {modeButton('selected', copy.selected)}
            </div>
          </div>
        ) : null}
      </div>

      <label className="mt-2 flex cursor-pointer items-start gap-2 border-y py-2 text-[11px] text-muted-foreground" title={copy.skipDownloadedHint}>
        <input
          type="checkbox"
          checked={skipPreviouslyDownloaded}
          disabled={disabled}
          onChange={(event) => setSkipPreviouslyDownloaded(event.target.checked)}
          className="mt-0.5 h-3.5 w-3.5 accent-foreground"
        />
        <span className="min-w-0">
          <span className="font-medium text-foreground">{copy.skipDownloaded}</span>
          <span className="ms-1.5 opacity-80">{copy.skipDownloadedHint}</span>
        </span>
      </label>

      {hasCollection && collectionMode === 'selected' ? (
        <div className="mt-2 border-t pt-2">
          <div className="mb-1.5 flex items-center justify-between gap-2">
            <span className="text-[11px] font-medium">{copy.selectedCount.replace('{count}', String(selectedItems.length))}</span>
            <div className="flex items-center gap-1 text-[11px]">
              <button type="button" disabled={disabled} className="rounded px-1.5 py-1 text-muted-foreground transition-colors hover:bg-muted hover:text-foreground disabled:pointer-events-none disabled:opacity-50" onClick={() => setSelectedItems(collectionItems.map((item) => item.page))}>{copy.selectAll}</button>
              <button type="button" disabled={disabled} className="rounded px-1.5 py-1 text-muted-foreground transition-colors hover:bg-muted hover:text-foreground disabled:pointer-events-none disabled:opacity-50" onClick={() => setSelectedItems([])}>{copy.clear}</button>
            </div>
          </div>
          <div className="max-h-36 divide-y overflow-y-auto border-y">
            {collectionItems.map((item, index) => {
              const checked = selectedItems.includes(item.page);
              return (
                <label key={`${item.page}-${item.cid}`} className="flex min-h-8 cursor-pointer items-center gap-2 px-1 py-1 text-xs hover:bg-muted/60">
                  <input type="checkbox" disabled={disabled} checked={checked} onChange={() => toggleItem(item.page)} className="h-3.5 w-3.5 accent-foreground" />
                  <span className="w-8 shrink-0 tabular-nums text-muted-foreground">#{item.page}</span>
                  <span className={`min-w-0 flex-1 truncate ${checked ? 'font-medium' : ''}`}>{compactItemTitle(item.part, index + 1)}</span>
                  {checked ? <Check className="h-3.5 w-3.5 shrink-0" aria-hidden="true" /> : null}
                </label>
              );
            })}
          </div>
        </div>
      ) : null}

      <LocalEngineAdvancedControls
        value={advancedOptions}
        onChange={setAdvancedOptions}
        disabled={disabled || launching}
        aria2Ready={Boolean(advancedBridge?.aria2Ready)}
        subtitles={subtitleTracks}
      />

      {receiptReview.kind === 'review' && !launching ? (
        <div data-local-engine-action-error data-status-tone="warning" role="alert"
          className={`mt-3 min-w-0 space-y-2 rounded-lg border p-3 text-[13px] leading-5 ${STATUS_TONES.warning.panel}`}>
          <div className="flex min-w-0 items-start gap-2">
            <AlertTriangle className={`mt-0.5 h-4 w-4 shrink-0 ${STATUS_TONES.warning.icon}`} aria-hidden="true" />
            <p id={receiptWarningId} className="min-w-0 flex-1 break-words font-medium [overflow-wrap:anywhere]">{localizeLocalEngineSubmissionMessage('CONTROL_RECEIPT_UNKNOWN', '', locale)}</p>
          </div>
          <button data-local-engine-review-uncertain type="button" onClick={handleReceiptReviewed}
            className="ui-pressable min-h-11 w-full max-w-full rounded-md border border-input bg-card px-3 py-2 text-left text-[13px] font-medium leading-5 hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring md:w-auto">
            {reviewCopy.review}
          </button>
        </div>
      ) : receiptReview.kind === 'unavailable' ? (
        <div data-local-engine-action-error data-status-tone="error" role="alert"
          className={`mt-3 flex min-w-0 items-start gap-2 rounded-lg border p-3 text-[13px] leading-5 ${STATUS_TONES.error.panel}`}>
          <CircleX className="mt-0.5 h-4 w-4 shrink-0 text-destructive" aria-hidden="true" />
          <p id={receiptWarningId} className="min-w-0 flex-1 break-words [overflow-wrap:anywhere]">{reviewCopy.storage}</p>
        </div>
      ) : launchFeedback ? (
        <div data-status-tone={feedbackTone} role={launchFeedback.kind}
          className={`mt-3 flex min-w-0 items-start gap-2 rounded-lg border px-3 py-2.5 text-[13px] leading-5 ${STATUS_TONES[feedbackTone].panel}`}>
          <FeedbackIndicator className={`mt-0.5 h-4 w-4 shrink-0 ${STATUS_TONES[feedbackTone].icon}`} aria-hidden="true" />
          <p className="min-w-0 flex-1 break-words [overflow-wrap:anywhere]">{launchFeedback.text}</p>
        </div>
      ) : null}

      <div className={`mt-3 grid gap-1.5 ${bridge?.busy ? 'sm:grid-cols-3' : 'sm:grid-cols-2'}`}>
        {bridge?.busy ? (
          <>
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="min-h-11 md:min-h-9"
              onClick={() => void handlePause()}
              disabled={disabled || pausing || !bridge.canPause}
            >
              {pausing ? <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" /> : <Pause className="h-4 w-4" aria-hidden="true" />}
              {resumeCopy.pause}
            </Button>
            <Button type="button" variant="destructive" size="sm" className="min-h-11 md:min-h-9" onClick={() => void handleCancel()}>
              <X className="h-4 w-4" aria-hidden="true" />{copy.cancel}
            </Button>
            <Button
              type="button"
              size="sm"
              className="min-h-11 md:min-h-9"
              onClick={() => void handleLaunch()}
              ref={launchButton}
              aria-describedby={launchBlocked && !launching && receiptReview.kind !== 'loading' ? receiptWarningId : undefined}
              disabled={disabled || launchBlocked || launching || queueFull || (collectionMode === 'selected' && selectedItems.length === 0)}
            >
              {launching ? <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" /> : <HardDriveDownload className="h-4 w-4" aria-hidden="true" />}
              {queueFull ? copy.queueFull : copy.queueAction}
            </Button>
          </>
        ) : (
          <Button
            type="button"
            size="sm"
            className={`min-h-11 md:min-h-9 ${bridge ? 'sm:col-span-2' : ''}`}
            onClick={() => void handleLaunch()}
            ref={launchButton}
            aria-describedby={launchBlocked && !launching && receiptReview.kind !== 'loading' ? receiptWarningId : undefined}
            disabled={disabled || launchBlocked || launching || (collectionMode === 'selected' && selectedItems.length === 0)}
          >
            {launching ? <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" /> : <HardDriveDownload className="h-4 w-4" aria-hidden="true" />}
            {copy.launch}
          </Button>
        )}

        {!bridge ? (
          <Button type="button" variant="outline" size="sm" className="min-h-11 md:min-h-9" asChild>
            <a href={LOCAL_ENGINE_RELEASE_URL}>{copy.install}</a>
          </Button>
        ) : null}
      </div>

      {!bridge ? (
        <details className="group mt-2 border-t pt-1 text-[11px] text-muted-foreground">
          <summary className="flex cursor-pointer list-none items-center gap-1.5 rounded-md px-0.5 py-1.5 outline-none transition-colors hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring">
            <ChevronDown className="h-3.5 w-3.5 transition-transform duration-150 group-open:rotate-180" aria-hidden="true" />
            {copy.setup}
          </summary>
          <div className="ms-1.5 mt-1 space-y-1.5 border-s ps-3 leading-5">
            <p>{copy.setupHint}</p>
            <a href={LOCAL_ENGINE_GITHUB_URL} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 underline underline-offset-4 hover:text-foreground">
              <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />{copy.githubMirror}
            </a>
            <p>{launchHint}</p>
          </div>
        </details>
      ) : null}

      <p className="mt-2 text-[10px] leading-4 text-muted-foreground">{copy.privacy}</p>
    </section>
  );
}
