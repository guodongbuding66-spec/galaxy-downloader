import type { Locale } from './i18n/config'

type LayoutCopy = {
    dropHint: string; dropFilesOnly: string; dropLimit: string; queueTitle: string
    moveUp: string; moveDown: string; remove: string; orderChanged: string
    resizeMode: string; longEdgeMode: string; containMode: string; coverMode: string
    width: string; height: string; exactLimit: string; containHint: string; coverHint: string
    allowUpscale: string; coverTooSmall: string
}

export const IMAGE_LAYOUT_COPY: Record<Locale, LayoutCopy> = {
    en: {
        dropHint:'Drop local image files here to add them. By default, choosing files replaces the list. Links and folders are not imported.',
        dropFilesOnly:'Drop local image files, not links or folders.',
        dropLimit:'The added files would exceed the 8-file or 48 MiB batch limit. Your existing list is unchanged.',
        queueTitle:'Files in conversion order', moveUp:'Move up', moveDown:'Move down', remove:'Remove',
        orderChanged:'File order updated.',
        resizeMode:'Image layout', longEdgeMode:'Original / maximum long edge', containMode:'Exact size · fit entire image', coverMode:'Exact size · crop to fill',
        width:'Width (px)', height:'Height (px)',
        exactLimit:'Enter both integer dimensions from 1 to 8192, up to 16 megapixels in total.',
        containHint:'Centers the entire image on the exact canvas without stretching. Extra space defaults to transparent in PNG/WebP/BMP32/TIFF RGBA and white in JPEG/BMP24/TIFF RGB, or uses the chosen background. Enlargement is off by default.',
        coverHint:'Fills the exact canvas by cropping the center without stretching. Edges may be cut off. With enlargement off, images smaller than the target in either dimension are rejected.',
        allowUpscale:'Allow enlargement (may reduce sharpness)',
        coverTooSmall:'Too small to fill without enlargement. Choose fit entire image or allow enlargement.',
    },
    zh: {
        dropHint:'将本地图片文件拖到这里追加；文件选择器默认替换列表。不导入链接或文件夹。',
        dropFilesOnly:'请拖入本地图片文件，而非链接或文件夹。',
        dropLimit:'追加文件将超过每批 8 张或 48 MiB 上限，已选列表保持不变。',
        queueTitle:'转换顺序', moveUp:'上移', moveDown:'下移', remove:'移除', orderChanged:'已更新文件顺序。',
        resizeMode:'图片版式', longEdgeMode:'原尺寸 / 最长边上限', containMode:'精确尺寸 · 完整适配', coverMode:'精确尺寸 · 裁切填满',
        width:'宽度（px）', height:'高度（px）',
        exactLimit:'宽、高均须为 1 至 8192 的整数，总像素数不超过 1600 万。',
        containHint:'完整图片等比居中放入指定画布，不拉伸。多余区域默认在 PNG/WebP/BMP32/TIFF RGBA 中为透明、JPEG/BMP24/TIFF RGB 中为白色，也可使用自定义背景。默认不放大。',
        coverHint:'等比居中裁切填满指定画布，不拉伸；边缘可能被裁掉。默认不放大，原图任一边小于目标尺寸时拒绝该张图片。',
        allowUpscale:'允许放大（可能降低清晰度）',
        coverTooSmall:'原图过小，无法在不放大的情况下填满。请选择完整适配或允许放大。',
    },
    'zh-tw': {
        dropHint:'將本機圖片檔案拖到這裡即可新增；檔案選擇器預設取代清單。不匯入連結或資料夾。',
        dropFilesOnly:'請拖入本機圖片檔案，而非連結或資料夾。',
        dropLimit:'新增檔案將超過每批 8 張或 48 MiB 上限，已選清單維持不變。',
        queueTitle:'轉換順序', moveUp:'上移', moveDown:'下移', remove:'移除', orderChanged:'已更新檔案順序。',
        resizeMode:'圖片版面', longEdgeMode:'原始尺寸 / 最長邊上限', containMode:'精確尺寸 · 完整適配', coverMode:'精確尺寸 · 裁切填滿',
        width:'寬度（px）', height:'高度（px）',
        exactLimit:'寬度、高度皆須為 1 至 8192 的整數，總像素數不超過 1600 萬。',
        containHint:'將完整圖片等比置中放入指定畫布，不拉伸。多餘區域預設在 PNG/WebP/BMP32/TIFF RGBA 中為透明、JPEG/BMP24/TIFF RGB 中為白色，也可使用自訂背景。預設不放大。',
        coverHint:'等比置中裁切填滿指定畫布，不拉伸；邊緣可能被裁掉。預設不放大，原圖任一邊小於目標尺寸時拒絕該張圖片。',
        allowUpscale:'允許放大（可能降低清晰度）',
        coverTooSmall:'原圖過小，無法在不放大的情況下填滿。請選擇完整適配或允許放大。',
    },
    ja: {
        dropHint:'ローカル画像ファイルをここにドロップして追加できます。初期設定ではファイルを選択すると一覧が置き換わります。リンクやフォルダーは取り込みません。',
        dropFilesOnly:'リンクやフォルダーではなく、ローカル画像ファイルをドロップしてください。',
        dropLimit:'追加すると8ファイルまたは48 MiBの上限を超えます。既存の一覧は変更されていません。',
        queueTitle:'変換順序', moveUp:'上へ', moveDown:'下へ', remove:'削除', orderChanged:'ファイルの順序を更新しました。',
        resizeMode:'画像の配置', longEdgeMode:'元のサイズ / 長辺の上限', containMode:'正確なサイズ · 全体を収める', coverMode:'正確なサイズ · 切り抜いて埋める',
        width:'幅（px）', height:'高さ（px）',
        exactLimit:'幅と高さは1～8192の整数で、合計1600万画素以下にしてください。',
        containHint:'縦横比を保ったまま画像全体を指定キャンバスの中央に配置します。余白は既定でPNG/WebP/BMP32/TIFF RGBAでは透明、JPEG/BMP24/TIFF RGBでは白です。選択した背景色にも変更できます。初期設定では拡大しません。',
        coverHint:'縦横比を保ち、中央で切り抜いて指定キャンバスを埋めます。端が切れる場合があります。拡大を許可しない場合、どちらかの辺が目標より短い画像は変換しません。',
        allowUpscale:'拡大を許可（鮮明さが低下する場合があります）',
        coverTooSmall:'拡大せずに埋めるには元画像が小さすぎます。全体を収めるか、拡大を許可してください。',
    },
    es: {
        dropHint:'Suelta aquí archivos de imagen locales para añadirlos. De forma predeterminada, elegir archivos reemplaza la lista. No se importan vínculos ni carpetas.',
        dropFilesOnly:'Suelta archivos de imagen locales, no vínculos ni carpetas.',
        dropLimit:'Los archivos nuevos superarían el límite de 8 archivos o 48 MiB por lote. La lista actual no ha cambiado.',
        queueTitle:'Archivos en orden de conversión', moveUp:'Subir', moveDown:'Bajar', remove:'Quitar', orderChanged:'Orden de archivos actualizado.',
        resizeMode:'Composición de imagen', longEdgeMode:'Tamaño original / límite del lado mayor', containMode:'Tamaño exacto · ajustar la imagen entera', coverMode:'Tamaño exacto · recortar para llenar',
        width:'Ancho (px)', height:'Alto (px)',
        exactLimit:'Introduce dos dimensiones enteras de 1 a 8192, hasta 16 megapíxeles en total.',
        containHint:'Centra toda la imagen en el lienzo exacto sin deformarla. El espacio sobrante es transparente en PNG/WebP/BMP32/TIFF RGBA y blanco en JPEG/BMP24/TIFF RGB de forma predeterminada, o usa el fondo elegido. No se amplía de forma predeterminada.',
        coverHint:'Llena el lienzo exacto mediante un recorte centrado sin deformar. Pueden recortarse los bordes. Sin ampliación, se rechazan las imágenes con alguna dimensión inferior al tamaño deseado.',
        allowUpscale:'Permitir ampliación (puede reducir la nitidez)',
        coverTooSmall:'La imagen es demasiado pequeña para llenar sin ampliación. Ajusta la imagen entera o permite ampliar.',
    },
    ru: {
        dropHint:'Перетащите сюда локальные файлы изображений, чтобы добавить их. По умолчанию выбор файлов заменяет список. Ссылки и папки не импортируются.',
        dropFilesOnly:'Перетащите локальные файлы изображений, а не ссылки или папки.',
        dropLimit:'Добавление превысит предел 8 файлов или 48 МиБ. Текущий список не изменён.',
        queueTitle:'Файлы в порядке преобразования', moveUp:'Выше', moveDown:'Ниже', remove:'Удалить', orderChanged:'Порядок файлов обновлён.',
        resizeMode:'Размещение изображения', longEdgeMode:'Исходный размер / предел длинной стороны', containMode:'Точный размер · вписать целиком', coverMode:'Точный размер · заполнить с обрезкой',
        width:'Ширина (пкс)', height:'Высота (пкс)',
        exactLimit:'Введите целые ширину и высоту от 1 до 8192, всего не более 16 мегапикселей.',
        containHint:'Вписывает целое изображение по центру без искажения пропорций. Свободная область по умолчанию прозрачная в PNG/WebP/BMP32/TIFF RGBA и белая в JPEG/BMP24/TIFF RGB либо заполняется выбранным фоном. По умолчанию увеличение отключено.',
        coverHint:'Заполняет холст с обрезкой по центру, сохраняя пропорции. Края могут быть обрезаны. Без увеличения изображения с любой стороной меньше целевой отклоняются.',
        allowUpscale:'Разрешить увеличение (резкость может снизиться)',
        coverTooSmall:'Изображение слишком мало для заполнения без увеличения. Выберите вписывание целиком или разрешите увеличение.',
    },
}
