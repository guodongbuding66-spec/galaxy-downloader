'use client'
import { usePathname } from 'next/navigation'

const messages: Record<string,string> = {
  zh: '图片来自平台返回的资源，优先保存原始文件；是否无水印取决于源图，未进行水印检测或移除。',
  'zh-tw': '圖片來自平台回傳的資源，優先儲存原始檔案；是否無浮水印取決於來源，未進行浮水印偵測或移除。',
  en: 'Images come from the available source assets. Original files are preferred; watermark status is not verified and no watermark is removed.',
  ja: '取得可能な元画像を優先します。透かしの有無は未確認で、除去処理は行いません。',
  es: 'Se priorizan los archivos de origen disponibles. No se verifica ni elimina ninguna marca de agua.',
  ru: 'Предпочтение отдаётся исходным файлам. Наличие водяных знаков не проверяется; они не удаляются.',
}
const catalogMessages: Record<string,string> = {
  zh: '保存目录提供的可下载图片版本（非馆藏原始母版）；未进行水印检测或移除。',
  'zh-tw': '儲存目錄提供的可下載圖片版本（非館藏原始母版）；未進行浮水印偵測或移除。',
  en: 'Save an available catalog image rendition, not the archival master. Watermarks are not checked or removed.',
  ja: '目録が提供する画像版を保存します（保存用マスターではありません）。透かしの確認・除去は行いません。',
  es: 'Se guarda una versión disponible del catálogo, no el máster de archivo. No se verifica ni elimina ninguna marca de agua.',
  ru: 'Сохраняется доступная версия изображения из каталога, не архивный мастер. Водяные знаки не проверяются и не удаляются.',
}
export function ImageSourceNotice({catalogRendition = false}: {catalogRendition?: boolean}) {
  const locale = (usePathname() || '').split('/').filter(Boolean)[0] || 'en'
  return <p className="text-xs leading-5 text-muted-foreground">{catalogRendition ? (catalogMessages[locale] || catalogMessages.en) : (messages[locale] || messages.en)}</p>
}
