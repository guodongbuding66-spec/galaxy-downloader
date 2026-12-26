'use client';

import { useEffect, useId, useMemo, useState } from 'react';
import { usePathname } from 'next/navigation';
import {
  ChevronDown,
  Gauge,
  RotateCcw,
  Scissors,
  Sparkles,
  Subtitles,
  Zap,
} from 'lucide-react';

import { NfoSidecarControl } from '@/components/downloader/NfoSidecarControl';
import { getBilibiliDanmakuFormatCapability } from '@/lib/bilibili-danmaku-capability';
import { getCoverSidecarCapability } from '@/lib/cover-sidecar-capability';
import { getNfoSidecarCapability } from '@/lib/nfo-sidecar-capability';
import {
  createDefaultLocalEngineAdvancedOptions,
  normalizeLocalEngineDanmakuFormats,
  type LocalEngineAdvancedOptions,
  type LocalEngineDanmakuFormat,
  type LocalEngineSubtitleMode,
  type SponsorBlockCategory,
} from '@/lib/local-engine';

export type { LocalEngineAdvancedOptions } from '@/lib/local-engine';
import type { SubtitleTrack } from '@/lib/types';

type Copy = {
  title: string;
  summary: string;
  segment: string;
  start: string;
  end: string;
  segmentHint: string;
  splitChapters: string;
  subtitleMode: string;
  manual: string;
  auto: string;
  both: string;
  subtitleLanguages: string;
  detected: string;
  manualShort: string;
  autoShort: string;
  audioLanguages: string;
  audioHint: string;
  danmaku: string;
  danmakuHint: string;
  danmakuFormats: string;
  danmakuXml: string;
  danmakuAss: string;
  danmakuJson: string;
  sponsorBlock: string;
  sponsor: string;
  selfPromo: string;
  interaction: string;
  aria2: string;
  aria2Ready: string;
  aria2Missing: string;
  offByDefault: string;
};

type ExtraCopy = {
  presets: string;
  standard: string;
  course: string;
  clean: string;
  fast: string;
  intro: string;
  outro: string;
  preview: string;
  musicOfftopic: string;
  filler: string;
  reset: string;
  active: string;
  standardHint: string;
  courseHint: string;
  cleanHint: string;
  fastHint: string;
};

type CoverCopy = {
  label: string;
  ready: string;
  checking: string;
  missing: string;
};

const COPY: Record<string, Copy> = {
  zh: {
    title: '高级本机下载',
    summary: '片段、章节、字幕/音轨、Bilibili 弹幕、SponsorBlock、aria2c',
    segment: '视频片段',
    start: '开始',
    end: '结束',
    segmentHint: '例如 01:20 → 03:45；两项都留空则下载完整视频。',
    splitChapters: '按章节拆分为多个文件',
    subtitleMode: '字幕来源',
    manual: '人工字幕',
    auto: '自动字幕',
    both: '人工 + 自动',
    subtitleLanguages: '字幕语言',
    detected: '已检测',
    manualShort: '人工',
    autoShort: '自动',
    audioLanguages: '音轨语言',
    audioHint: '留空由 yt-dlp 自动选择音轨。',
    danmaku: 'Bilibili 弹幕',
    danmakuHint: '先保存原生 XML；ASS / JSON 由本地引擎离线转换，不会嵌入视频。默认关闭。',
    danmakuFormats: '保存格式',
    danmakuXml: 'XML 原始',
    danmakuAss: 'ASS 字幕',
    danmakuJson: 'JSON 数据',
    sponsorBlock: 'SponsorBlock（默认关闭）',
    sponsor: '赞助内容',
    selfPromo: '自我推广',
    interaction: '互动提醒',
    aria2: 'aria2c 高速下载',
    aria2Ready: '已检测到 aria2c；yt-dlp 仍负责解析与调度。',
    aria2Missing: '本机未检测到 aria2c，安装后重新连接即可启用。',
    offByDefault: '这些功能均为可选项，不会改变默认下载行为。',
  },
  'zh-tw': {
    title: '進階本機下載', summary: '片段、章節、字幕/音軌、Bilibili 彈幕、SponsorBlock、aria2c', segment: '影片片段', start: '開始', end: '結束', segmentHint: '例如 01:20 → 03:45；兩項留空則下載完整影片。', splitChapters: '依章節拆分檔案', subtitleMode: '字幕來源', manual: '人工字幕', auto: '自動字幕', both: '人工 + 自動', subtitleLanguages: '字幕語言', detected: '已偵測', manualShort: '人工', autoShort: '自動', audioLanguages: '音軌語言', audioHint: '留空由 yt-dlp 自動選擇音軌。', danmaku: 'Bilibili 彈幕', danmakuHint: '先儲存原生 XML；ASS / JSON 由本機引擎離線轉換，不會嵌入影片。預設關閉。', danmakuFormats: '儲存格式', danmakuXml: 'XML 原始', danmakuAss: 'ASS 字幕', danmakuJson: 'JSON 資料', sponsorBlock: 'SponsorBlock（預設關閉）', sponsor: '贊助內容', selfPromo: '自我推廣', interaction: '互動提醒', aria2: 'aria2c 高速下載', aria2Ready: '已偵測 aria2c；yt-dlp 仍負責解析與調度。', aria2Missing: '本機未偵測到 aria2c，安裝後重新連線即可啟用。', offByDefault: '這些功能皆為選用，不會改變預設下載行為。',
  },
  en: {
    title: 'Advanced local download', summary: 'Clips, chapters, tracks, Bilibili danmaku, SponsorBlock and aria2c', segment: 'Video segment', start: 'Start', end: 'End', segmentHint: 'Example 01:20 → 03:45. Leave both empty for the full video.', splitChapters: 'Split into chapter files', subtitleMode: 'Subtitle source', manual: 'Manual', auto: 'Auto-generated', both: 'Manual + auto', subtitleLanguages: 'Subtitle languages', detected: 'Detected', manualShort: 'manual', autoShort: 'auto', audioLanguages: 'Audio languages', audioHint: 'Leave empty to let yt-dlp select audio tracks.', danmaku: 'Bilibili danmaku', danmakuHint: 'Native XML is saved first. ASS / JSON are converted locally and never embedded into the video. Off by default.', danmakuFormats: 'Save formats', danmakuXml: 'Native XML', danmakuAss: 'ASS subtitle', danmakuJson: 'JSON data', sponsorBlock: 'SponsorBlock (off by default)', sponsor: 'Sponsor', selfPromo: 'Self-promotion', interaction: 'Interaction reminder', aria2: 'aria2c acceleration', aria2Ready: 'aria2c detected. yt-dlp still handles extraction and orchestration.', aria2Missing: 'aria2c was not detected locally. Install it and reconnect to enable acceleration.', offByDefault: 'All advanced features are optional and do not change the default download behavior.',
  },
  ja: {
    title: '高度なローカル保存', summary: '区間・チャプター・字幕/音声・Bilibili 弾幕・SponsorBlock・aria2c', segment: '動画区間', start: '開始', end: '終了', segmentHint: '例 01:20 → 03:45。空欄なら全編を保存します。', splitChapters: 'チャプターごとに分割', subtitleMode: '字幕ソース', manual: '手動字幕', auto: '自動字幕', both: '手動 + 自動', subtitleLanguages: '字幕言語', detected: '検出', manualShort: '手動', autoShort: '自動', audioLanguages: '音声言語', audioHint: '空欄なら yt-dlp が音声を自動選択します。', danmaku: 'Bilibili 弾幕', danmakuHint: '元の XML を先に保存し、ASS / JSON はローカルで変換します。動画には埋め込みません。既定オフ。', danmakuFormats: '保存形式', danmakuXml: '元の XML', danmakuAss: 'ASS 字幕', danmakuJson: 'JSON データ', sponsorBlock: 'SponsorBlock（既定オフ）', sponsor: 'スポンサー', selfPromo: '自己宣伝', interaction: '操作案内', aria2: 'aria2c 高速化', aria2Ready: 'aria2c を検出。解析と制御は引き続き yt-dlp が担当します。', aria2Missing: 'aria2c が見つかりません。インストール後に再接続してください。', offByDefault: '高度な機能はすべて任意で、既定の保存動作は変わりません。',
  },
  es: {
    title: 'Descarga local avanzada', summary: 'Fragmentos, capítulos, pistas, danmaku de Bilibili, SponsorBlock y aria2c', segment: 'Fragmento', start: 'Inicio', end: 'Fin', segmentHint: 'Ejemplo 01:20 → 03:45. Déjalo vacío para descargar el vídeo completo.', splitChapters: 'Separar por capítulos', subtitleMode: 'Origen de subtítulos', manual: 'Manuales', auto: 'Automáticos', both: 'Manuales + automáticos', subtitleLanguages: 'Idiomas de subtítulos', detected: 'Detectados', manualShort: 'manual', autoShort: 'auto', audioLanguages: 'Idiomas de audio', audioHint: 'Déjalo vacío para que yt-dlp seleccione las pistas de audio.', danmaku: 'Danmaku de Bilibili', danmakuHint: 'Primero se guarda el XML nativo. ASS / JSON se convierten localmente y no se incrustan en el vídeo. Desactivado por defecto.', danmakuFormats: 'Formatos', danmakuXml: 'XML nativo', danmakuAss: 'Subtítulo ASS', danmakuJson: 'Datos JSON', sponsorBlock: 'SponsorBlock (apagado por defecto)', sponsor: 'Patrocinio', selfPromo: 'Autopromoción', interaction: 'Interacción', aria2: 'Aceleración aria2c', aria2Ready: 'aria2c detectado; yt-dlp sigue controlando la extracción.', aria2Missing: 'aria2c no está instalado o no fue detectado.', offByDefault: 'Todas estas opciones son voluntarias y no cambian la descarga predeterminada.',
  },
  ru: {
    title: 'Расширенная локальная загрузка', summary: 'Фрагменты, главы, дорожки, данмаку Bilibili, SponsorBlock и aria2c', segment: 'Фрагмент видео', start: 'Начало', end: 'Конец', segmentHint: 'Например 01:20 → 03:45. Оставьте поля пустыми для полного видео.', splitChapters: 'Разделять по главам', subtitleMode: 'Источник субтитров', manual: 'Ручные', auto: 'Автоматические', both: 'Ручные + авто', subtitleLanguages: 'Языки субтитров', detected: 'Найдено', manualShort: 'ручные', autoShort: 'авто', audioLanguages: 'Языки аудио', audioHint: 'Оставьте пустым для автоматического выбора дорожек yt-dlp.', danmaku: 'Данмаку Bilibili', danmakuHint: 'Сначала сохраняется исходный XML. ASS / JSON конвертируются локально и не встраиваются в видео. По умолчанию выключено.', danmakuFormats: 'Форматы', danmakuXml: 'Исходный XML', danmakuAss: 'Субтитры ASS', danmakuJson: 'Данные JSON', sponsorBlock: 'SponsorBlock (по умолчанию выключен)', sponsor: 'Реклама', selfPromo: 'Самореклама', interaction: 'Призывы', aria2: 'Ускорение aria2c', aria2Ready: 'aria2c обнаружен; yt-dlp по-прежнему управляет загрузкой.', aria2Missing: 'aria2c не обнаружен. Установите его и переподключите движок.', offByDefault: 'Все расширенные функции необязательны и не меняют поведение по умолчанию.',
  },
};

const EXTRA: Record<string, ExtraCopy> = {
  zh: {
    presets: '快捷方案', standard: '标准', course: '课程 / 播客', clean: '去赞助', fast: '高速', intro: '片头', outro: '片尾', preview: '预告 / 回顾', musicOfftopic: '离题音乐', filler: '填充片段', reset: '恢复默认', active: '项已启用', standardHint: '恢复完整视频与标准 yt-dlp 行为', courseHint: '按章节拆分，适合课程、播客和长视频', cleanHint: '移除赞助、自我推广和互动提醒', fastHint: '启用 aria2c，多连接下载由 yt-dlp 调度',
  },
  'zh-tw': {
    presets: '快速方案', standard: '標準', course: '課程 / Podcast', clean: '去贊助', fast: '高速', intro: '片頭', outro: '片尾', preview: '預告 / 回顧', musicOfftopic: '離題音樂', filler: '填充片段', reset: '恢復預設', active: '項已啟用', standardHint: '恢復完整影片與標準 yt-dlp 行為', courseHint: '依章節拆分，適合課程、Podcast 與長影片', cleanHint: '移除贊助、自我推廣與互動提醒', fastHint: '啟用 aria2c，由 yt-dlp 調度多連線下載',
  },
  en: {
    presets: 'Quick presets', standard: 'Standard', course: 'Course / podcast', clean: 'Remove sponsors', fast: 'Fast', intro: 'Intro', outro: 'Outro', preview: 'Preview / recap', musicOfftopic: 'Off-topic music', filler: 'Filler', reset: 'Reset defaults', active: 'active', standardHint: 'Full video with standard yt-dlp behavior', courseHint: 'Split chapters for courses, podcasts and long-form media', cleanHint: 'Remove sponsor, self-promo and interaction segments', fastHint: 'Enable aria2c while yt-dlp keeps orchestration',
  },
  ja: {
    presets: 'クイック設定', standard: '標準', course: '講座 / Podcast', clean: 'スポンサー除去', fast: '高速', intro: 'イントロ', outro: 'アウトロ', preview: '予告 / 振り返り', musicOfftopic: '無関係な音楽', filler: '埋め草', reset: '既定に戻す', active: '項目有効', standardHint: '全編を標準の yt-dlp 動作で保存', courseHint: '講座・Podcast・長編をチャプター分割', cleanHint: 'スポンサー・自己宣伝・操作案内を除去', fastHint: 'aria2c を有効化し、yt-dlp が制御',
  },
  es: {
    presets: 'Ajustes rápidos', standard: 'Estándar', course: 'Curso / podcast', clean: 'Quitar patrocinio', fast: 'Rápido', intro: 'Introducción', outro: 'Cierre', preview: 'Avance / resumen', musicOfftopic: 'Música ajena', filler: 'Relleno', reset: 'Restablecer', active: 'activos', standardHint: 'Vídeo completo con el comportamiento estándar de yt-dlp', courseHint: 'Divide capítulos para cursos, podcasts y vídeos largos', cleanHint: 'Elimina patrocinio, autopromoción e interacción', fastHint: 'Activa aria2c manteniendo yt-dlp como orquestador',
  },
  ru: {
    presets: 'Быстрые профили', standard: 'Стандарт', course: 'Курс / подкаст', clean: 'Убрать рекламу', fast: 'Быстро', intro: 'Интро', outro: 'Аутро', preview: 'Анонс / повтор', musicOfftopic: 'Посторонняя музыка', filler: 'Заполнитель', reset: 'Сбросить', active: 'включено', standardHint: 'Полное видео со стандартным поведением yt-dlp', courseHint: 'Разделение по главам для курсов, подкастов и длинных видео', cleanHint: 'Удалить рекламу, саморекламу и призывы', fastHint: 'Включить aria2c, сохранив управление за yt-dlp',
  },
};

const COVER_COPY: Record<string, CoverCopy> = {
  zh: {
    label: '保留独立封面文件',
    ready: '在视频旁保留独立 JPG / WebP 封面；与“嵌入封面”互不绑定。默认关闭。',
    checking: '正在确认本地引擎是否支持独立封面…',
    missing: '当前本地引擎未声明独立封面能力，请升级并保持本地引擎运行。',
  },
  'zh-tw': {
    label: '保留獨立封面檔',
    ready: '在影片旁保留獨立 JPG / WebP 封面；與「嵌入封面」互不綁定。預設關閉。',
    checking: '正在確認本機引擎是否支援獨立封面…',
    missing: '目前本機引擎未宣告獨立封面能力，請升級並保持本機引擎執行。',
  },
  en: {
    label: 'Keep cover sidecar',
    ready: 'Keep a separate JPG / WebP cover beside the media. This is independent from embedding the cover. Off by default.',
    checking: 'Checking Local Engine cover-sidecar support…',
    missing: 'The current Local Engine does not advertise cover-sidecar support. Upgrade it and keep it running.',
  },
  ja: {
    label: 'カバー画像を別ファイルで保存',
    ready: 'JPG / WebP のカバー画像を動画の横に保存します。カバー埋め込みとは独立した設定です。既定オフ。',
    checking: 'ローカルエンジンのカバー保存対応を確認中…',
    missing: '現在のローカルエンジンはカバー別保存に対応していません。更新して起動してください。',
  },
  es: {
    label: 'Conservar portada aparte',
    ready: 'Guarda una portada JPG / WebP junto al vídeo. Es independiente de incrustar la portada. Desactivado por defecto.',
    checking: 'Comprobando si el motor local admite portadas separadas…',
    missing: 'El motor local actual no anuncia soporte para portadas separadas. Actualízalo y mantenlo en ejecución.',
  },
  ru: {
    label: 'Сохранять обложку отдельно',
    ready: 'Сохранять отдельный JPG / WebP рядом с видео. Это не зависит от встраивания обложки. По умолчанию выключено.',
    checking: 'Проверяем поддержку отдельной обложки локальным движком…',
    missing: 'Текущий локальный движок не заявляет поддержку отдельной обложки. Обновите и запустите его.',
  },
};

function locale(pathname: string | null): string {
  return pathname?.split('/').filter(Boolean)[0] || 'en';
}

function listFromText(value: string): string[] {
  return [...new Set(value.split(/[\s,]+/).map((item) => item.trim()).filter(Boolean))].slice(0, 12);
}

function listText(values: string[]): string {
  return values.join(',');
}

const PANEL_COPY: Record<string, { presetNote: string; extraFiles: string; languageHint: string; fastUnavailable: string }> = {
  zh: { presetNote: '选择方案会替换全部高级设置。', extraFiles: '附加文件与加速', languageHint: '多个语言代码用逗号分隔，最多 12 个。', fastUnavailable: '未检测到 aria2c' },
  'zh-tw': { presetNote: '選擇方案會取代全部進階設定。', extraFiles: '附加檔案與加速', languageHint: '多個語言代碼以逗號分隔，最多 12 個。', fastUnavailable: '未偵測到 aria2c' },
  en: { presetNote: 'Selecting a preset replaces all advanced settings.', extraFiles: 'Extra files and acceleration', languageHint: 'Separate language codes with commas (up to 12).', fastUnavailable: 'aria2c unavailable' },
  ja: { presetNote: '設定を選ぶと、すべての高度な設定が置き換わります。', extraFiles: '追加ファイルと高速化', languageHint: '言語コードはカンマ区切りで最大 12 個。', fastUnavailable: 'aria2c 未検出' },
  es: { presetNote: 'Al elegir un ajuste se reemplazan todas las opciones avanzadas.', extraFiles: 'Archivos adicionales y aceleración', languageHint: 'Separa los códigos con comas (hasta 12).', fastUnavailable: 'aria2c no disponible' },
  ru: { presetNote: 'Выбор профиля заменяет все расширенные настройки.', extraFiles: 'Дополнительные файлы и ускорение', languageHint: 'Разделяйте коды запятыми (до 12).', fastUnavailable: 'aria2c недоступен' },
};

const FIELD_CLASS = 'h-11 w-full min-w-0 rounded-md border bg-background px-3 text-sm text-foreground outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:cursor-not-allowed';
const CHOICE_CLASS = 'ui-pressable min-h-11 min-w-0 rounded-md border px-2.5 py-2 text-[13px] font-medium leading-snug [overflow-wrap:anywhere] outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:cursor-not-allowed';
const CHECK_CLASS = 'h-4 w-4 shrink-0 accent-foreground focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50';
const ROW_CLASS = 'flex min-h-11 min-w-0 items-center gap-2.5 py-2 text-[13px] leading-snug [overflow-wrap:anywhere]';
const HELP_CLASS = 'block text-xs leading-relaxed text-muted-foreground [overflow-wrap:anywhere]';
const GROUP_HEADING = 'flex items-center gap-2 text-sm font-semibold leading-snug text-foreground';

// Keep the live editing buffer separate from the normalized array used in the
// job. Serializing on each keystroke used to delete commas/spaces and merge two
// distinct language codes. External selections/reset still win over the draft.
function LanguageListField({ values, onChange, resetRevision, label, hint, placeholder, disabled }: {
  values: string[];
  onChange: (next: string[]) => void;
  resetRevision: number;
  label: string;
  hint: string;
  placeholder: string;
  disabled: boolean;
}) {
  const hintId = useId();
  const canonical = listText(values);
  const [draft, setDraft] = useState({ canonical, text: canonical, resetRevision });
  if (draft.canonical !== canonical || draft.resetRevision !== resetRevision) {
    setDraft({ canonical, text: canonical, resetRevision });
  }
  return (
    <label className="block min-w-0 space-y-1.5 text-[13px] font-medium text-foreground">
      <span>{label}</span>
      <input
        type="text"
        value={draft.canonical === canonical && draft.resetRevision === resetRevision ? draft.text : canonical}
        disabled={disabled}
        placeholder={placeholder}
        autoCapitalize="none"
        autoComplete="off"
        spellCheck={false}
        aria-describedby={hintId}
        onChange={(event) => {
          const text = event.target.value;
          const next = listFromText(text);
          setDraft({ canonical: listText(next), text, resetRevision });
          onChange(next);
        }}
        onBlur={() => setDraft({ canonical, text: canonical, resetRevision })}
        className={FIELD_CLASS}
      />
      <span id={hintId} className={HELP_CLASS}>{hint}</span>
    </label>
  );
}

type PresetId = 'standard' | 'course' | 'clean' | 'fast';

function presetValues(preset: PresetId, aria2Ready: boolean): LocalEngineAdvancedOptions {
  const base = createDefaultLocalEngineAdvancedOptions();
  if (preset === 'course') return { ...base, splitChapters: true, subtitleMode: 'both' };
  if (preset === 'clean') return { ...base, sponsorBlockCategories: ['sponsor', 'selfpromo', 'interaction'] };
  if (preset === 'fast') return { ...base, useAria2c: aria2Ready };
  return base;
}

function samePreset(value: LocalEngineAdvancedOptions, preset: LocalEngineAdvancedOptions) {
  return Object.keys(preset).every((key) => {
    const field = key as keyof LocalEngineAdvancedOptions;
    const actual = value[field], expected = preset[field];
    return Array.isArray(expected)
      ? Array.isArray(actual) && actual.length === expected.length
        && expected.every((item) => (actual as unknown[]).includes(item))
      : (actual ?? false) === expected;
  });
}

function toggleCategory(values: SponsorBlockCategory[], category: SponsorBlockCategory): SponsorBlockCategory[] {
  return values.includes(category)
    ? values.filter((value) => value !== category)
    : [...values, category];
}

function isNativeDanmakuTrack(track: SubtitleTrack): boolean {
  return track.language?.trim().toLowerCase() === 'danmaku'
    && track.format?.trim().toLowerCase() === 'xml';
}

export function LocalEngineAdvancedControls({
  value,
  onChange,
  disabled = false,
  aria2Ready = false,
  subtitles = [],
}: {
  value: LocalEngineAdvancedOptions;
  onChange: (next: LocalEngineAdvancedOptions) => void;
  disabled?: boolean;
  aria2Ready?: boolean;
  subtitles?: SubtitleTrack[];
}) {
  const pathname = usePathname();
  const language = locale(pathname);
  const copy = COPY[language] || COPY.en;
  const extra = EXTRA[language] || EXTRA.en;
  const coverCopy = COVER_COPY[language] || COVER_COPY.en;
  const panelCopy = PANEL_COPY[language] || PANEL_COPY.en;
  const presetNoteId = useId();
  const [resetRevision, setResetRevision] = useState(0);
  const hasDanmakuTrack = useMemo(() => subtitles.some(isNativeDanmakuTrack), [subtitles]);
  const [availableDanmakuFormats, setAvailableDanmakuFormats] = useState<LocalEngineDanmakuFormat[]>(['xml']);
  const [coverSidecarCapability, setCoverSidecarCapability] = useState<boolean | null>(null);
  const [nfoSidecarCapability, setNfoSidecarCapability] = useState<boolean | null>(null);
  const selectedDanmakuFormats = useMemo(
    () => normalizeLocalEngineDanmakuFormats(value.danmakuFormats),
    [value.danmakuFormats],
  );

  useEffect(() => {
    if (!hasDanmakuTrack) return undefined;
    let cancelled = false;
    void getBilibiliDanmakuFormatCapability().then((formats) => {
      if (!cancelled) setAvailableDanmakuFormats(formats);
    });
    return () => {
      cancelled = true;
    };
  }, [hasDanmakuTrack]);

  useEffect(() => {
    let cancelled = false;
    void getCoverSidecarCapability().then((ready) => {
      if (!cancelled) setCoverSidecarCapability(ready);
    });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    let cancelled = false;
    void getNfoSidecarCapability().then((ready) => {
      if (!cancelled) setNfoSidecarCapability(ready);
    });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    const clearCoverSidecar = coverSidecarCapability === false && Boolean(value.keepCoverSidecar);
    const clearNfoSidecar = nfoSidecarCapability === false && Boolean(value.includeNfo);
    if (!clearCoverSidecar && !clearNfoSidecar) return;
    onChange({
      ...value,
      ...(clearCoverSidecar ? { keepCoverSidecar: false } : {}),
      ...(clearNfoSidecar ? { includeNfo: false } : {}),
    });
  }, [coverSidecarCapability, nfoSidecarCapability, onChange, value]);

  useEffect(() => {
    if (!value.includeDanmaku) return;
    const allowed = selectedDanmakuFormats.filter((format) => availableDanmakuFormats.includes(format));
    const safeFormats = allowed.length ? allowed : ['xml'] as LocalEngineDanmakuFormat[];
    const unchanged = safeFormats.length === selectedDanmakuFormats.length
      && safeFormats.every((format, index) => format === selectedDanmakuFormats[index]);
    if (unchanged) return;
    onChange({ ...value, danmakuFormats: safeFormats });
  }, [availableDanmakuFormats, onChange, selectedDanmakuFormats, value]);

  const detectedSubtitles = useMemo(() => {
    const unique = new Map<string, SubtitleTrack>();
    for (const track of subtitles) {
      if (isNativeDanmakuTrack(track)) continue;
      const trackLanguage = track.language?.trim();
      if (!trackLanguage) continue;
      const key = `${trackLanguage}:${track.isAutoGenerated ? 'auto' : 'manual'}`;
      if (!unique.has(key)) unique.set(key, track);
    }
    return [...unique.values()].slice(0, 12);
  }, [subtitles]);

  const activeCount = useMemo(() => {
    let count = 0;
    if (value.segmentStart || value.segmentEnd) count += 1;
    if (value.splitChapters) count += 1;
    if (value.subtitleLanguages.length) count += 1;
    if (value.audioLanguages.length) count += 1;
    if (value.sponsorBlockCategories.length) count += 1;
    if (value.useAria2c) count += 1;
    if (value.includeDanmaku) count += 1;
    if (value.keepCoverSidecar) count += 1;
    if (value.includeNfo) count += 1;
    return count;
  }, [value]);

  const update = (changes: Partial<LocalEngineAdvancedOptions>) => {
    onChange({ ...value, ...changes });
  };

  const applyPreset = (preset: PresetId) => {
    setResetRevision((revision) => revision + 1);
    onChange(presetValues(preset, aria2Ready));
  };

  const selectDetectedLanguage = (trackLanguage: string) => {
    if (!trackLanguage) return;
    const exists = value.subtitleLanguages.includes(trackLanguage);
    update({
      subtitleLanguages: exists
        ? value.subtitleLanguages.filter((item) => item !== trackLanguage)
        : [...value.subtitleLanguages, trackLanguage].slice(0, 12),
    });
  };

  const toggleDanmakuFormat = (format: LocalEngineDanmakuFormat) => {
    if (!availableDanmakuFormats.includes(format)) return;
    const selected = selectedDanmakuFormats.includes(format);
    if (selected && selectedDanmakuFormats.length === 1) return;
    update({
      danmakuFormats: selected
        ? selectedDanmakuFormats.filter((item) => item !== format)
        : [...selectedDanmakuFormats, format],
    });
  };

  const sponsorOptions: Array<[SponsorBlockCategory, string]> = [
    ['sponsor', copy.sponsor],
    ['selfpromo', copy.selfPromo],
    ['interaction', copy.interaction],
    ['intro', extra.intro],
    ['outro', extra.outro],
    ['preview', extra.preview],
    ['music_offtopic', extra.musicOfftopic],
    ['filler', extra.filler],
  ];

  const danmakuFormatOptions: Array<[LocalEngineDanmakuFormat, string]> = [
    ['xml', copy.danmakuXml],
    ['ass', copy.danmakuAss],
    ['json', copy.danmakuJson],
  ];

  const presetOptions: Array<{
    id: 'standard' | 'course' | 'clean' | 'fast';
    label: string;
    hint: string;
    disabled?: boolean;
  }> = [
    { id: 'standard', label: extra.standard, hint: extra.standardHint },
    { id: 'course', label: extra.course, hint: extra.courseHint },
    { id: 'clean', label: extra.clean, hint: extra.cleanHint },
    { id: 'fast', label: extra.fast, hint: extra.fastHint, disabled: !aria2Ready },
  ];

  const coverSidecarReady = coverSidecarCapability === true;
  const coverSidecarHint = coverSidecarCapability === null
    ? coverCopy.checking
    : coverSidecarReady
      ? coverCopy.ready
      : coverCopy.missing;

  return (
    <details
      className="group @container/advanced mt-2 min-w-0 rounded-xl border bg-card/40"
      onFocusCapture={(event) => {
        const control = event.target;
        // A sticky site header may obscure native keyboard scroll-to-focus.
        // Check after the browser's own focus scrolling and only correct an
        // actually obscured focus-visible control, without animated movement.
        if (!(control instanceof HTMLElement) || !control.matches(':focus-visible')) return;
        requestAnimationFrame(() => {
          if (document.activeElement !== control) return;
          const rect = control.getBoundingClientRect();
          const hit = document.elementFromPoint(rect.left + rect.width / 2, rect.top + rect.height / 2);
          if (!hit || !control.contains(hit)) control.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'instant' });
        });
      }}
    >
      <summary className="grid min-h-11 cursor-pointer list-none grid-cols-[auto_minmax(0,1fr)_auto] items-start gap-2.5 rounded-xl px-3 py-3 outline-none transition-colors hover:bg-muted/40 focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring">
        <Gauge className="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground" aria-hidden="true" />
        <span className="min-w-0">
          <span className="block text-sm font-semibold leading-snug [overflow-wrap:anywhere]">{copy.title}</span>
          <span className={`mt-1 ${HELP_CLASS}`}>{copy.summary}</span>
          {activeCount > 0 ? (
            <span className="mt-1 block text-xs font-medium tabular-nums text-foreground">{activeCount} {extra.active}</span>
          ) : null}
        </span>
        <ChevronDown className="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground transition-transform duration-150 group-open:rotate-180" aria-hidden="true" />
      </summary>

      <div className="space-y-5 border-t px-3 py-4">
        <section className="space-y-2.5">
          <div className="flex flex-wrap items-center justify-between gap-x-2">
            <h4 className={GROUP_HEADING}>
              <Sparkles className="h-4 w-4 shrink-0 text-muted-foreground" aria-hidden="true" />
              {extra.presets}
            </h4>
            <button
              type="button"
              disabled={disabled}
              onClick={() => applyPreset('standard')}
              className="ui-pressable inline-flex min-h-11 min-w-11 items-center gap-1.5 rounded-md px-2 text-[13px] font-medium text-muted-foreground outline-none hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring disabled:cursor-not-allowed"
            >
              <RotateCcw className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
              {extra.reset}
            </button>
          </div>
          <p id={presetNoteId} data-advanced-preset-note className={HELP_CLASS}>{panelCopy.presetNote}</p>
          <div className="grid min-w-0 grid-cols-1 gap-2 @min-[440px]/advanced:grid-cols-2 @min-[760px]/advanced:grid-cols-4">
            {presetOptions.map((preset) => {
              const selected = !preset.disabled && samePreset(value, presetValues(preset.id, aria2Ready));
              return (
                <button
                  key={preset.id}
                  type="button"
                  disabled={disabled || preset.disabled}
                  aria-pressed={selected}
                  aria-describedby={presetNoteId}
                  onClick={() => applyPreset(preset.id)}
                  title={preset.hint}
                  className={`ui-pressable min-h-11 min-w-0 rounded-md border px-3 py-2.5 text-left outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:cursor-not-allowed ${selected ? 'border-foreground bg-muted' : 'bg-background hover:border-foreground/40 hover:bg-muted/50'}`}
                >
                  <span className="block text-[13px] font-semibold leading-snug [overflow-wrap:anywhere]">{preset.label}</span>
                  <span className={`mt-1 ${HELP_CLASS}`}>{preset.hint}</span>
                  {preset.disabled ? <span className={`mt-1 ${HELP_CLASS}`}>{panelCopy.fastUnavailable}</span> : null}
                </button>
              );
            })}
          </div>
        </section>

        <div className="grid min-w-0 gap-5 @min-[760px]/advanced:grid-cols-2">
          <div className="min-w-0 space-y-5">
            <section className="min-w-0 space-y-2.5 border-t pt-4">
              <h4 className={GROUP_HEADING}>
                <Scissors className="h-4 w-4 shrink-0 text-muted-foreground" aria-hidden="true" />
                {copy.segment}
              </h4>
              <div className="grid min-w-0 grid-cols-2 gap-2.5">
                <label className="min-w-0 space-y-1.5 text-[13px] font-medium">
                  <span>{copy.start}</span>
                  <input type="text" inputMode="text" value={value.segmentStart} disabled={disabled} placeholder="01:20" onChange={(event) => update({ segmentStart: event.target.value })} className={`${FIELD_CLASS} tabular-nums`} />
                </label>
                <label className="min-w-0 space-y-1.5 text-[13px] font-medium">
                  <span>{copy.end}</span>
                  <input type="text" inputMode="text" value={value.segmentEnd} disabled={disabled} placeholder="03:45" onChange={(event) => update({ segmentEnd: event.target.value })} className={`${FIELD_CLASS} tabular-nums`} />
                </label>
              </div>
              <p className={HELP_CLASS}>{copy.segmentHint}</p>
              <label className={`${ROW_CLASS} cursor-pointer`}>
                <input type="checkbox" checked={value.splitChapters} disabled={disabled} onChange={(event) => update({ splitChapters: event.target.checked })} className={CHECK_CLASS} />
                <span>{copy.splitChapters}</span>
              </label>
            </section>

            <section className="min-w-0 space-y-3 border-t pt-4">
              <h4 className={GROUP_HEADING}>
                <Subtitles className="h-4 w-4 shrink-0 text-muted-foreground" aria-hidden="true" />
                {copy.subtitleMode}
              </h4>
              <div className="flex min-w-0 flex-wrap gap-2" role="group" aria-label={copy.subtitleMode}>
                {([
                  ['manual', copy.manual], ['auto', copy.auto], ['both', copy.both],
                ] as Array<[LocalEngineSubtitleMode, string]>).map(([mode, label]) => (
                  <button key={mode} type="button" disabled={disabled} aria-pressed={value.subtitleMode === mode} onClick={() => update({ subtitleMode: mode })}
                    className={`${CHOICE_CLASS} flex-[1_1_6rem] ${value.subtitleMode === mode ? 'border-foreground bg-foreground text-background' : 'bg-background hover:bg-muted'}`}>{label}</button>
                ))}
              </div>
              <LanguageListField values={value.subtitleLanguages} onChange={(subtitleLanguages) => update({ subtitleLanguages })} resetRevision={resetRevision} label={copy.subtitleLanguages} hint={panelCopy.languageHint} disabled={disabled} placeholder="zh-Hans,en" />
              {detectedSubtitles.length ? (
                <div className="flex min-w-0 flex-wrap gap-2" role="group" aria-label={copy.detected}>
                  {detectedSubtitles.map((track, index) => {
                    const selected = value.subtitleLanguages.includes(track.language);
                    return (
                      <button key={`${track.language}-${track.isAutoGenerated ? 'auto' : 'manual'}-${index}`} type="button" disabled={disabled} aria-pressed={selected} onClick={() => selectDetectedLanguage(track.language)}
                        className={`${CHOICE_CLASS} min-w-11 max-w-full ${selected ? 'border-foreground bg-foreground text-background' : 'bg-background hover:bg-muted'}`}>
                        {track.language} · {track.isAutoGenerated ? copy.autoShort : copy.manualShort}
                      </button>
                    );
                  })}
                </div>
              ) : null}
              <LanguageListField values={value.audioLanguages} onChange={(audioLanguages) => update({ audioLanguages })} resetRevision={resetRevision} label={copy.audioLanguages} hint={`${copy.audioHint} ${panelCopy.languageHint}`} disabled={disabled} placeholder="zh,en,ja" />
              {hasDanmakuTrack ? (
                <div className="min-w-0 border-t pt-2">
                  <label className={`${ROW_CLASS} cursor-pointer items-start`}>
                    <input type="checkbox" checked={Boolean(value.includeDanmaku)} disabled={disabled} onChange={(event) => {
                      const allowed = selectedDanmakuFormats.filter((format) => availableDanmakuFormats.includes(format));
                      update({ includeDanmaku: event.target.checked, ...(event.target.checked ? { danmakuFormats: allowed.length ? allowed : ['xml'] } : {}) });
                    }} className={`mt-0.5 ${CHECK_CLASS}`} />
                    <span className="min-w-0">
                      <span className="block font-medium text-foreground">{copy.danmaku}</span>
                      <span className={`mt-1 ${HELP_CLASS}`}>{copy.danmakuHint}</span>
                    </span>
                  </label>
                  {value.includeDanmaku ? (
                    <div className="mt-2 min-w-0 space-y-1.5">
                      <p className="text-[13px] font-medium">{copy.danmakuFormats}</p>
                      <div className="flex min-w-0 flex-wrap gap-2" role="group" aria-label={copy.danmakuFormats}>
                        {danmakuFormatOptions.filter(([format]) => availableDanmakuFormats.includes(format)).map(([format, label]) => {
                          const selected = selectedDanmakuFormats.includes(format);
                          const onlySelected = selected && selectedDanmakuFormats.length === 1;
                          return (
                            <button key={format} type="button" aria-pressed={selected} disabled={disabled || onlySelected} onClick={() => toggleDanmakuFormat(format)}
                              className={`${CHOICE_CLASS} flex-[1_1_6rem] ${selected ? 'border-foreground bg-foreground text-background' : 'bg-background hover:bg-muted'}`}>{label}</button>
                          );
                        })}
                      </div>
                    </div>
                  ) : null}
                </div>
              ) : null}
            </section>
          </div>

          <div className="min-w-0 space-y-5">
            <section className="min-w-0 space-y-2 border-t pt-4">
              <h4 className={GROUP_HEADING}>{copy.sponsorBlock}</h4>
              <div className="grid min-w-0 grid-cols-[repeat(auto-fit,minmax(min(100%,120px),1fr))] gap-x-2.5">
                {sponsorOptions.map(([category, label]) => (
                  <label key={category} className={`${ROW_CLASS} cursor-pointer`}>
                    <input type="checkbox" checked={value.sponsorBlockCategories.includes(category)} disabled={disabled} onChange={() => update({ sponsorBlockCategories: toggleCategory(value.sponsorBlockCategories, category) })} className={CHECK_CLASS} />
                    <span>{label}</span>
                  </label>
                ))}
              </div>
            </section>

            <section className="min-w-0 border-t pt-4">
              <h4 className={`mb-2 ${GROUP_HEADING}`}>{panelCopy.extraFiles}</h4>
              <div className="divide-y">
                <label className={`${ROW_CLASS} items-start ${coverSidecarReady ? 'cursor-pointer' : 'cursor-not-allowed'}`}>
                  <input type="checkbox" checked={coverSidecarReady && Boolean(value.keepCoverSidecar)} disabled={disabled || !coverSidecarReady} onChange={(event) => update({ keepCoverSidecar: event.target.checked })} className={`mt-0.5 ${CHECK_CLASS}`} />
                  <span className="min-w-0">
                    <span className="block font-medium text-foreground">{coverCopy.label}</span>
                    <span className={`mt-1 ${HELP_CLASS}`}>{coverSidecarHint}</span>
                  </span>
                </label>
                <NfoSidecarControl value={value} onChange={onChange} capability={nfoSidecarCapability} disabled={disabled} />
                <label className={`${ROW_CLASS} items-start ${aria2Ready ? 'cursor-pointer' : 'cursor-not-allowed'}`}>
                  <input type="checkbox" checked={aria2Ready && value.useAria2c} disabled={disabled || !aria2Ready} onChange={(event) => update({ useAria2c: event.target.checked })} className={`mt-0.5 ${CHECK_CLASS}`} />
                  <span className="min-w-0">
                    <span className="flex items-center gap-1.5 font-medium text-foreground"><Zap className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />{copy.aria2}</span>
                    <span className={`mt-1 ${HELP_CLASS}`}>{aria2Ready ? copy.aria2Ready : copy.aria2Missing}</span>
                  </span>
                </label>
              </div>
            </section>
          </div>
        </div>
        <p className={`border-t pt-3 ${HELP_CLASS}`}>{copy.offByDefault}</p>
      </div>
    </details>
  );
}
