import { i18n, type Locale } from "@/lib/i18n/config"

export const PRODUCTION_SITE_URL = "https://galaxy-downloader.guodongbuding66.workers.dev"
const DEVELOPMENT_SITE_URL = "http://localhost:3010"

function normalizeSiteUrl(url: string | undefined): string | null {
    if (!url) return null

    try {
        return new URL(url).toString().replace(/\/$/, "")
    } catch {
        return null
    }
}

function normalizePath(path = ""): string {
    if (!path) return ""
    return path.startsWith("/") ? path : `/${path}`
}

const explicitIndexableFlag = process.env.SEO_INDEXABLE ?? process.env.NEXT_PUBLIC_SEO_INDEXABLE
const isVercel = typeof process.env.VERCEL_ENV === "string"
const defaultSiteUrl = process.env.NODE_ENV === "production"
    ? PRODUCTION_SITE_URL
    : DEVELOPMENT_SITE_URL

export const SITE_URL = normalizeSiteUrl(process.env.NEXT_PUBLIC_SITE_URL) ?? defaultSiteUrl
export const IS_INDEXABLE = explicitIndexableFlag
    ? explicitIndexableFlag === "true"
    : isVercel
      ? process.env.VERCEL_ENV === "production"
      : process.env.NODE_ENV === "production"

const PUBLIC_METADATA_COPY: Record<Locale, { description: string; features: string[] }> = {
    en: {
        description: "Free tools for public media links, images, documents and HLS streams. Search the platform directory and try compatible links; availability depends on the source and connected engine.",
        features: ["Searchable platform directory with sample verification status", "Public link and document parsing", "Selectable returned media formats", "Image and document export", "Browser-based media processing", "Optional local engine"],
    },
    zh: {
        description: "免费公开媒体、图片、文档与 HLS 串流工具。可检索平台目录并尝试解析兼容链接，实际可用性取决于来源和所连接引擎。",
        features: ["可检索平台目录及样例验证状态", "公开链接与文档解析", "选择解析返回的媒体格式", "图片与文档导出", "浏览器内媒体处理", "可选本地引擎"],
    },
    'zh-tw': {
        description: "免費公開媒體、圖片、文件與 HLS 串流工具。可搜尋平台目錄並嘗試解析相容連結，實際可用性取決於來源和所連接的引擎。",
        features: ["可搜尋平台目錄及樣本驗證狀態", "公開連結與文件解析", "選擇解析回傳的媒體格式", "圖片與文件匯出", "瀏覽器內媒體處理", "選用本機引擎"],
    },
    ja: {
        description: "公開メディア、画像、文書、HLS ストリーム向けの無料ツール。プラットフォームを検索して対応リンクの解析を試すことができます。利用可否は配信元と接続エンジンに依存します。",
        features: ["検索可能なプラットフォーム一覧とサンプル検証状況", "公開リンクと文書の解析", "解析されたメディア形式の選択", "画像と文書のエクスポート", "ブラウザー内のメディア処理", "オプションのローカルエンジン"],
    },
    es: {
        description: "Herramientas gratuitas para enlaces de medios públicos, imágenes, documentos y transmisiones HLS. Consulta el directorio y prueba enlaces compatibles; la disponibilidad depende de la fuente y del motor conectado.",
        features: ["Directorio de plataformas con búsqueda y estado de verificación de muestras", "Análisis de enlaces públicos y documentos", "Selección de formatos multimedia detectados", "Exportación de imágenes y documentos", "Procesamiento multimedia en el navegador", "Motor local opcional"],
    },
    ru: {
        description: "Бесплатные инструменты для общедоступных медиа, изображений, документов и потоков HLS. Поиск по каталогу платформ и анализ совместимых ссылок; доступность зависит от источника и подключённого движка.",
        features: ["Поиск по каталогу платформ со статусом проверки примеров", "Анализ общедоступных ссылок и документов", "Выбор обнаруженных медиаформатов", "Экспорт изображений и документов", "Обработка медиа в браузере", "Дополнительный локальный движок"],
    },
}

export function resolvePublicMetadataDescription(locale: Locale): string {
    return PUBLIC_METADATA_COPY[locale].description
}

export function resolvePublicFeatureList(locale: Locale): string[] {
    return [...PUBLIC_METADATA_COPY[locale].features]
}

export function localeToHrefLang(locale: Locale): string {
    if (locale === "zh") return "zh-CN"
    if (locale === "zh-tw") return "zh-TW"
    if (locale === "ja") return "ja-JP"
    if (locale === "es") return "es-ES"
    if (locale === "ru") return "ru-RU"
    return "en"
}

export function localeToOpenGraphLocale(locale: Locale): string {
    if (locale === "zh") return "zh_CN"
    if (locale === "zh-tw") return "zh_TW"
    if (locale === "ja") return "ja_JP"
    if (locale === "es") return "es_ES"
    if (locale === "ru") return "ru_RU"
    return "en_US"
}

export function localeToHtmlLang(locale: Locale): string {
    if (locale === "zh") return "zh-CN"
    if (locale === "zh-tw") return "zh-TW"
    if (locale === "ja") return "ja-JP"
    if (locale === "es") return "es-ES"
    if (locale === "ru") return "ru-RU"
    return "en"
}

export function resolveSiteAlternateName(_locale: Locale): string {
    return "sparkdownloader"
}

export function sanitizeStructuredDataTextList(values: string[]): string[] {
    const seen = new Set<string>()

    return values
        .map((value) => value.trim())
        .filter((value) => value.length > 0)
        .filter((value) => !/^[?？]+$/.test(value))
        .filter((value) => {
            if (seen.has(value)) {
                return false
            }

            seen.add(value)
            return true
        })
}

function normalizeHeaderToken(value: string): string {
    return value.trim().toLowerCase()
}

export function appendVaryHeader(headers: Headers, values: string[]): void {
    const existing = headers.get("Vary")
    const merged = new Map<string, string>()

    if (existing) {
        for (const value of existing.split(",")) {
            const trimmed = value.trim()
            if (!trimmed) continue
            merged.set(normalizeHeaderToken(trimmed), trimmed)
        }
    }

    for (const value of values) {
        const trimmed = value.trim()
        if (!trimmed) continue
        merged.set(normalizeHeaderToken(trimmed), trimmed)
    }

    if (merged.size > 0) {
        headers.set("Vary", Array.from(merged.values()).join(", "))
    }
}

export function setXRobotsTag(headers: Headers, directives: string[]): void {
    const sanitized = directives
        .map((directive) => directive.trim().toLowerCase())
        .filter((directive) => directive.length > 0)

    if (sanitized.length === 0) {
        headers.delete("X-Robots-Tag")
        return
    }

    headers.set("X-Robots-Tag", Array.from(new Set(sanitized)).join(", "))
}

export function buildLocaleUrl(locale: Locale, path = ""): string {
    return `${SITE_URL}/${locale}${normalizePath(path)}`
}

export function buildXDefaultUrl(path = ""): string {
    return buildLocaleUrl(i18n.defaultLocale, path)
}

export function buildLanguageAlternates(path = ""): Record<string, string> {
    const alternates: Record<string, string> = {}
    for (const locale of i18n.locales) {
        alternates[localeToHrefLang(locale)] = buildLocaleUrl(locale, path)
    }

    alternates["x-default"] = buildXDefaultUrl(path)
    return alternates
}

export function buildOpenGraphLocaleAlternates(locale: Locale): string[] {
    return i18n.locales
        .filter((item) => item !== locale)
        .map((item) => localeToOpenGraphLocale(item))
}
