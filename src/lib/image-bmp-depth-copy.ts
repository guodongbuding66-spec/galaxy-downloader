import type { Locale } from './i18n/config'

type Copy={ title:string; compatibility:string; transparency:string; note:string }
export const BMP_DEPTH_COPY:Record<Locale,Copy>={
    en:{title:'BMP color depth',compatibility:'24-bit · opaque (default)',transparency:'32-bit · supports transparency',note:'Uncompressed 32-bit sRGB BMP includes alpha; a solid background makes it opaque. Output is limited to 16 MiB so you can open it here again.'},
    zh:{title:'BMP 色彩位深',compatibility:'24 位 · 不透明（默认）',transparency:'32 位 · 支持透明',note:'未压缩的 32 位 sRGB BMP 包含透明通道；使用纯色背景将变为不透明。输出不超过 16 MiB，以便在此再次导入。'},
    'zh-tw':{title:'BMP 色彩位元深度',compatibility:'24 位元 · 不透明（預設）',transparency:'32 位元 · 支援透明',note:'未壓縮的 32 位元 sRGB BMP 包含透明通道；使用純色背景將變為不透明。輸出不超過 16 MiB，以便在此再次匯入。'},
    ja:{title:'BMP の色深度',compatibility:'24 ビット · 不透明（既定）',transparency:'32 ビット · 透明に対応',note:'非圧縮の32ビット sRGB BMP は透明度を含みます。単色の背景を選ぶと不透明になります。再読み込みできるよう出力は16 MiBまでです。'},
    es:{title:'Profundidad de color BMP',compatibility:'24 bits · opaco (predeterminado)',transparency:'32 bits · admite transparencia',note:'BMP sRGB de 32 bits sin comprimir con canal alfa. Un fondo sólido lo vuelve opaco. El resultado se limita a 16 MiB para poder volver a abrirlo aquí.'},
    ru:{title:'Глубина цвета BMP',compatibility:'24 бита · непрозрачный (по умолчанию)',transparency:'32 бита · поддержка прозрачности',note:'Несжатый 32-битный BMP sRGB содержит альфа-канал. Сплошной фон делает его непрозрачным. Размер результата до 16 МиБ для повторного открытия здесь.'},
}
