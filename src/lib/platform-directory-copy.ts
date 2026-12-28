import type { Locale } from '@/lib/i18n/config'
import type { PlatformDirectoryCategory, PlatformDirectoryStatus, PlatformEvidenceScope } from './platform-directory'

export interface PlatformDirectoryCopy {
    title: string
    openWorkspace: string
    closeWorkspace: string
    workspaceHint: string
    evidenceGuide: string
    intro: string
    quickIntro: string
    preparing: string
    engineScope: string
    featured: string
    searchLabel: string
    searchPlaceholder: string
    browse: string
    back: string
    category: string
    status: string
    all: string
    filtersReset: string
    loading: string
    loadFailed: string
    retry: string
    empty: string
    unknownHint: string
    count: string
    range: string
    previous: string
    next: string
    source: string
    sampleDate: string
    engineEntry: string
    statusShort: Record<PlatformDirectoryStatus,string>
    statusMeaning: Record<PlatformDirectoryStatus,string>
    categories: Record<PlatformDirectoryCategory,string>
    scopes: Record<PlatformEvidenceScope,string>
}

const COPY: Record<Locale, PlatformDirectoryCopy> = {
    zh: {
        openWorkspace:'打开平台目录', closeWorkspace:'收起目录', workspaceHint:'查找平台、引擎入口与样例验收状态。', evidenceGuide:'样例验收说明',
        title:'平台目录', intro:'查找平台与引擎入口，查看实际样例验收状态。单个样例通过不代表整个平台的所有内容均可下载。',
        quickIntro:'样例状态只限已验类型；扩展索引供本地或已配置引擎尝试，不保证线上下载。', preparing:'正在准备搜索…',
        engineScope:'扩展索引只供已连接的本地或已配置引擎参考，并非正式站线上支持清单。Gallery-dl 是可选桌面工具，需另行安装后尝试图库。',
        featured:'常用入口（33）', searchLabel:'搜索平台、域名或引擎入口', searchPlaceholder:'例如 YouTube、b23.tv',
        browse:'浏览扩展引擎索引', back:'返回常用入口', category:'类别', status:'验收状态', all:'全部', filtersReset:'清空筛选',
        loading:'正在加载扩展引擎目录…', loadFailed:'扩展目录加载失败，常用入口仍可搜索。', retry:'重新加载',
        empty:'没有符合条件的目录入口。', unknownHint:'不在目录内的公开链接也可以尝试解析，但不代表已支持或保证下载；请仅处理有权获取的内容。',
        count:'{count} 个目录入口', range:'第 {from}–{to} 项，共 {total} 项', previous:'上一页', next:'下一页',
        source:'yt-dlp {version} 参考索引：{groups} 个名称组 / {extractors} 个长尾提取器入口；{mapped} 个入口归入常用项。不是已支持网站数。', sampleDate:'样例验收：{date}', engineEntry:'引擎入口 · 未验证',
        statusShort:{downloadVerified:'文件已验',parseVerified:'仅验解析',attemptOnly:'尝试 / 未验'},
        statusMeaning:{downloadVerified:'至少一项指定类型的真实完整文件已验证。',parseVerified:'真实样例解析通过，未验收完整下载。',attemptOnly:'仅提供引擎尝试，可能受平台或访问限制。'},
        categories:{video:'视频',audio:'音频',social:'社交 / 图文',image:'图片',document:'文档 / 文章',web:'网页 / 直链',news:'新闻',education:'教育',other:'其他'},
        scopes:{directMedia:'直链媒体',spokenAudio:'公开朗读音频',originalImage:'原始图片',staticImages:'静态图片',thumbnailImage:'仅缩略图',directImageOnly:'仅图片直链',videoMetadata:'视频信息',audioMetadata:'音频信息',bookText:'书籍正文',bookTextIllustration:'正文解析 + 插图样本'},
    },
    'zh-tw': {
        openWorkspace:'開啟平台目錄', closeWorkspace:'收起目錄', workspaceHint:'尋找平台、引擎入口與樣本驗收狀態。', evidenceGuide:'樣本驗收說明',
        title:'平台目錄', intro:'尋找平台與引擎入口，查看實際樣本驗收狀態。單一樣本通過不代表整個平台的所有內容均可下載。',
        quickIntro:'樣本狀態僅限已驗類型；延伸索引供本機或已設定引擎嘗試，不保證線上下載。', preparing:'正在準備搜尋…',
        engineScope:'延伸索引只供已連接的本機或已設定引擎參考，並非正式站線上支援清單。Gallery-dl 為選用桌面工具，須另行安裝後嘗試圖庫。',
        featured:'常用入口（33）', searchLabel:'搜尋平台、網域或引擎入口', searchPlaceholder:'例如 YouTube、b23.tv',
        browse:'瀏覽延伸引擎索引', back:'返回常用入口', category:'類別', status:'驗收狀態', all:'全部', filtersReset:'清除篩選',
        loading:'正在載入擴充引擎目錄…', loadFailed:'擴充目錄載入失敗，常用入口仍可搜尋。', retry:'重新載入',
        empty:'沒有符合條件的目錄入口。', unknownHint:'不在目錄內的公開連結也可以嘗試解析，但不代表已支援或保證下載；請僅處理有權取得的內容。',
        count:'{count} 個目錄入口', range:'第 {from}–{to} 項，共 {total} 項', previous:'上一頁', next:'下一頁',
        source:'yt-dlp {version} 參考索引：{groups} 個名稱群組 / {extractors} 個長尾擷取器入口；{mapped} 個入口歸入常用項。並非已支援網站數。', sampleDate:'樣本驗收：{date}', engineEntry:'引擎入口 · 未驗證',
        statusShort:{downloadVerified:'檔案已驗',parseVerified:'僅驗解析',attemptOnly:'嘗試 / 未驗'},
        statusMeaning:{downloadVerified:'至少一項指定類型的真實完整檔案已驗證。',parseVerified:'真實樣本解析通過，未驗收完整下載。',attemptOnly:'僅提供引擎嘗試，可能受平台或存取限制。'},
        categories:{video:'影片',audio:'音訊',social:'社群 / 圖文',image:'圖片',document:'文件 / 文章',web:'網頁 / 直接連結',news:'新聞',education:'教育',other:'其他'},
        scopes:{directMedia:'直接媒體連結',spokenAudio:'公開朗讀音訊',originalImage:'原始圖片',staticImages:'靜態圖片',thumbnailImage:'僅縮圖',directImageOnly:'僅圖片直接連結',videoMetadata:'影片資訊',audioMetadata:'音訊資訊',bookText:'書籍正文',bookTextIllustration:'正文解析 + 插圖樣本'},
    },
    en: {
        openWorkspace:'Open platform directory', closeWorkspace:'Close directory', workspaceHint:'Find platforms, extractor entries and sample checks.', evidenceGuide:'How to read sample checks',
        title:'Platform directory', intro:'Find platforms and extractor entries, with the status of real sample checks. One passing sample never verifies every item or format on a site.',
        quickIntro:'Checks cover only the stated sample types. The extended index is for local/configured engine attempts, not guaranteed web downloads.', preparing:'Preparing search…',
        engineScope:'The extended index is a reference for a connected local or configured engine, not the live website’s support list. Gallery-dl is an optional desktop tool that must be installed separately to try galleries.',
        featured:'Common entries (33)', searchLabel:'Search names, domains or extractors', searchPlaceholder:'e.g. YouTube, b23.tv',
        browse:'Browse the extended engine index', back:'Back to common entries', category:'Category', status:'Verification', all:'All', filtersReset:'Clear filters',
        loading:'Loading the extended engine index…', loadFailed:'The extended index could not load. Common entries remain searchable.', retry:'Retry loading',
        empty:'No directory entries match your filters.', unknownHint:'You can try public links outside the directory. That does not guarantee support or a download; only process content you are authorized to access.',
        count:'{count} directory entries', range:'Entries {from}–{to} of {total}', previous:'Previous page', next:'Next page',
        source:'yt-dlp {version} reference: {groups} name groups / {extractors} additional extractor entries; {mapped} map to common entries. Not a count of verified websites.', sampleDate:'Sample checked: {date}', engineEntry:'Extractor entry · unverified',
        statusShort:{downloadVerified:'File verified',parseVerified:'Parse only',attemptOnly:'Try / unverified'},
        statusMeaning:{downloadVerified:'At least one complete real file of the stated type was verified.',parseVerified:'A real sample parsed; a complete file was not verified.',attemptOnly:'Engine attempt only; availability and access may vary.'},
        categories:{video:'Video',audio:'Audio',social:'Social / posts',image:'Images',document:'Documents / articles',web:'Web / direct links',news:'News',education:'Education',other:'Other'},
        scopes:{directMedia:'Direct media files',spokenAudio:'Public spoken audio',originalImage:'Original image',staticImages:'Static images',thumbnailImage:'Thumbnail only',directImageOnly:'Direct image only',videoMetadata:'Video metadata',audioMetadata:'Audio metadata',bookText:'Book text',bookTextIllustration:'Book text + sample illustration'},
    },
    ja: {
        openWorkspace:'プラットフォーム一覧を開く', closeWorkspace:'一覧を閉じる', workspaceHint:'プラットフォーム、抽出エンジン、サンプルの検証状況を検索できます。', evidenceGuide:'サンプル検証の見方',
        title:'プラットフォーム一覧', intro:'プラットフォームや処理エンジンの項目と、実際のサンプル検証状況を確認できます。1件の成功ですべてのコンテンツや形式が保証されるわけではありません。',
        quickIntro:'検証は表示されたサンプルの種類に限ります。拡張索引はローカル・設定済みエンジンの試行用で、ウェブのダウンロードを保証しません。', preparing:'検索を準備中…',
        engineScope:'拡張索引は接続済みローカルまたは設定済みエンジンの参考情報であり、公開サイトの対応一覧ではありません。Gallery-dl は別途インストールしてギャラリーを試す任意のデスクトップツールです。',
        featured:'主な項目（33）', searchLabel:'名前・ドメイン・エンジン項目を検索', searchPlaceholder:'例：YouTube、b23.tv',
        browse:'拡張エンジン索引を見る', back:'主な項目へ戻る', category:'カテゴリー', status:'検証状況', all:'すべて', filtersReset:'絞り込みを解除',
        loading:'拡張エンジン一覧を読み込み中…', loadFailed:'拡張一覧の読み込みに失敗しました。主な項目は引き続き検索できます。', retry:'再読み込み',
        empty:'条件に一致する項目がありません。', unknownHint:'一覧にない公開リンクも解析を試せますが、対応やダウンロードを保証しません。取得する権限のあるコンテンツのみ処理してください。',
        count:'{count} 件の項目', range:'全 {total} 件中 {from}～{to} 件', previous:'前のページ', next:'次のページ',
        source:'yt-dlp {version} 参考索引：名前グループ {groups} 件、拡張エクストラクター {extractors} 件、主な項目に対応する入口 {mapped} 件。検証済みサイト数ではありません。', sampleDate:'サンプル検証：{date}', engineEntry:'エンジン項目・未検証',
        statusShort:{downloadVerified:'保存確認済',parseVerified:'解析のみ',attemptOnly:'試行・未検証'},
        statusMeaning:{downloadVerified:'表示された種類の実ファイルを少なくとも1件、完全に取得して確認済みです。',parseVerified:'実サンプルの解析のみ確認済みで、完全な取得は未確認です。',attemptOnly:'エンジンによる試行のみ。利用可否やアクセス条件は異なります。'},
        categories:{video:'動画',audio:'音声',social:'SNS・投稿',image:'画像',document:'文書・記事',web:'ウェブ・直接リンク',news:'ニュース',education:'教育',other:'その他'},
        scopes:{directMedia:'直接メディアファイル',spokenAudio:'公開朗読音声',originalImage:'元画像',staticImages:'静止画像',thumbnailImage:'サムネイルのみ',directImageOnly:'画像の直接リンクのみ',videoMetadata:'動画メタデータ',audioMetadata:'音声メタデータ',bookText:'書籍本文',bookTextIllustration:'本文解析＋挿絵1点'},
    },
    es: {
        openWorkspace:'Abrir directorio de plataformas', closeWorkspace:'Cerrar directorio', workspaceHint:'Busca plataformas, extractores y el estado de las muestras.', evidenceGuide:'Cómo interpretar las comprobaciones',
        title:'Directorio de plataformas', intro:'Busca plataformas y entradas del motor, y consulta las pruebas con muestras reales. Una muestra correcta no garantiza todos los contenidos ni formatos del sitio.',
        quickIntro:'Las pruebas solo cubren los tipos indicados. El índice ampliado sirve para intentos del motor local o configurado, sin garantizar descargas web.', preparing:'Preparando búsqueda…',
        engineScope:'El índice ampliado sirve de referencia para un motor local conectado o configurado, no es la lista de compatibilidad del sitio web. Gallery-dl es una herramienta de escritorio opcional que se instala por separado para probar galerías.',
        featured:'Entradas habituales (33)', searchLabel:'Buscar nombres, dominios o extractores', searchPlaceholder:'Ej.: YouTube, b23.tv',
        browse:'Explorar el índice ampliado', back:'Volver a entradas habituales', category:'Categoría', status:'Verificación', all:'Todas', filtersReset:'Borrar filtros',
        loading:'Cargando el índice ampliado del motor…', loadFailed:'No se pudo cargar el índice ampliado. Las entradas habituales siguen disponibles.', retry:'Reintentar',
        empty:'Ninguna entrada coincide con los filtros.', unknownHint:'Puedes probar enlaces públicos fuera del directorio. No se garantiza la compatibilidad ni la descarga; procesa solo contenido que tengas permiso para obtener.',
        count:'{count} entradas del directorio', range:'Entradas {from}–{to} de {total}', previous:'Página anterior', next:'Página siguiente',
        source:'Referencia yt-dlp {version}: {groups} grupos de nombres y {extractors} extractores adicionales; {mapped} se asocian a entradas habituales. No es un recuento de sitios verificados.', sampleDate:'Muestra comprobada: {date}', engineEntry:'Extractor · sin verificar',
        statusShort:{downloadVerified:'Archivo verificado',parseVerified:'Solo análisis',attemptOnly:'Prueba / sin verificar'},
        statusMeaning:{downloadVerified:'Se verificó al menos un archivo real completo del tipo indicado.',parseVerified:'Se analizó una muestra real; no se verificó el archivo completo.',attemptOnly:'Solo intento del motor; la disponibilidad y el acceso pueden variar.'},
        categories:{video:'Vídeo',audio:'Audio',social:'Redes / publicaciones',image:'Imágenes',document:'Documentos / artículos',web:'Web / enlaces directos',news:'Noticias',education:'Educación',other:'Otros'},
        scopes:{directMedia:'Archivos de medios directos',spokenAudio:'Audio hablado público',originalImage:'Imagen original',staticImages:'Imágenes estáticas',thumbnailImage:'Solo miniatura',directImageOnly:'Solo enlace directo a imagen',videoMetadata:'Metadatos de vídeo',audioMetadata:'Metadatos de audio',bookText:'Texto del libro',bookTextIllustration:'Texto y una ilustración de muestra'},
    },
    ru: {
        openWorkspace:'Открыть каталог платформ', closeWorkspace:'Закрыть каталог', workspaceHint:'Поиск платформ, экстракторов и статуса проверки образцов.', evidenceGuide:'Как читать результаты проверок',
        title:'Каталог платформ', intro:'Найдите платформы и записи движка и посмотрите результаты проверок реальных образцов. Успех одного образца не гарантирует загрузку всех материалов и форматов сайта.',
        quickIntro:'Проверены только указанные типы образцов. Расширенный индекс — для попыток локального или настроенного движка, без гарантии загрузки с сайта.', preparing:'Подготовка поиска…',
        engineScope:'Расширенный индекс — справочник для подключённого локального или настроенного движка, а не список поддержки сайта. Gallery-dl — дополнительный настольный инструмент, устанавливаемый отдельно для пробной обработки галерей.',
        featured:'Частые записи (33)', searchLabel:'Поиск названий, доменов и экстракторов', searchPlaceholder:'Напр.: YouTube, b23.tv',
        browse:'Открыть расширенный индекс движка', back:'К частым записям', category:'Категория', status:'Проверка', all:'Все', filtersReset:'Сбросить фильтры',
        loading:'Загрузка расширенного индекса движка…', loadFailed:'Не удалось загрузить расширенный индекс. Частые записи доступны для поиска.', retry:'Повторить загрузку',
        empty:'Нет записей, соответствующих фильтрам.', unknownHint:'Можно попробовать публичные ссылки вне каталога. Поддержка и загрузка не гарантируются; обрабатывайте только материалы, которые вам разрешено получать.',
        count:'Записей каталога: {count}', range:'Записи {from}–{to} из {total}', previous:'Предыдущая страница', next:'Следующая страница',
        source:'Справочник yt-dlp {version}: {groups} групп названий и {extractors} дополнительных записей экстракторов; {mapped} отнесены к частым записям. Это не число проверенных сайтов.', sampleDate:'Образец проверен: {date}', engineEntry:'Экстрактор · не проверен',
        statusShort:{downloadVerified:'Файл проверен',parseVerified:'Только разбор',attemptOnly:'Проба / не проверено'},
        statusMeaning:{downloadVerified:'Проверен как минимум один реальный полный файл указанного типа.',parseVerified:'Реальный образец разобран, полная загрузка не проверена.',attemptOnly:'Только попытка движка; доступность и условия доступа могут отличаться.'},
        categories:{video:'Видео',audio:'Аудио',social:'Соцсети / записи',image:'Изображения',document:'Документы / статьи',web:'Веб / прямые ссылки',news:'Новости',education:'Образование',other:'Прочее'},
        scopes:{directMedia:'Прямые медиафайлы',spokenAudio:'Публичная запись речи',originalImage:'Исходное изображение',staticImages:'Статичные изображения',thumbnailImage:'Только миниатюра',directImageOnly:'Только прямая ссылка на изображение',videoMetadata:'Метаданные видео',audioMetadata:'Метаданные аудио',bookText:'Текст книги',bookTextIllustration:'Текст и образец иллюстрации'},
    },
}

export const getPlatformDirectoryCopy = (locale: Locale): PlatformDirectoryCopy => COPY[locale]

export function directoryMessage(template: string, values: Record<string, string|number>): string {
    return template.replace(/\{(\w+)\}/g, (match,key) => key in values ? String(values[key]) : match)
}
