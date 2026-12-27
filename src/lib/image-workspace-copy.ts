import type { Locale } from './i18n/config'

type WorkspaceCopy = { lead: string; input: string; options: string; output: string; specs: string; jump: string }
export const IMAGE_WORKSPACE_COPY: Record<Locale, WorkspaceCopy> = {
    en: {lead:'Convert and resize still images on this device. Your files stay in your browser.',input:'Source files',options:'Conversion settings',output:'Converted files',specs:'Format support and limits',jump:'Go to conversion settings'},
    zh: {lead:'在本机转换静态图片、调整尺寸，文件不会离开浏览器。',input:'源文件',options:'转换设置',output:'转换结果',specs:'支持格式与文件限制',jump:'前往转换设置'},
    'zh-tw': {lead:'在本機轉換靜態圖片、調整尺寸，檔案不會離開瀏覽器。',input:'來源檔案',options:'轉換設定',output:'轉換結果',specs:'支援格式與檔案限制',jump:'前往轉換設定'},
    ja: {lead:'この端末で静止画の形式とサイズを変更します。ファイルは外部に送信されません。',input:'入力ファイル',options:'変換設定',output:'変換結果',specs:'対応形式とファイル制限',jump:'変換設定へ'},
    es: {lead:'Convierte y redimensiona imágenes estáticas en este dispositivo. Tus archivos no salen del navegador.',input:'Archivos de origen',options:'Ajustes de conversión',output:'Archivos convertidos',specs:'Formatos y límites',jump:'Ir a los ajustes de conversión'},
    ru: {lead:'Меняйте формат и размер статичных изображений на своём устройстве. Файлы остаются в браузере.',input:'Исходные файлы',options:'Настройки преобразования',output:'Готовые файлы',specs:'Форматы и ограничения',jump:'Перейти к настройкам'},
}
