import type { Locale } from './i18n/config'

type TargetCopy = {
    size: string; noTarget: string; hint: string; maximumQuality: string; minimumQuality: string
    boundsHint: string; sizeError: string; qualityError: string
    targetUnmet: string; smallestTested: string; qualityUsed: string
}

export const IMAGE_TARGET_COPY: Record<Locale, TargetCopy> = {
    en: {
        size:'Maximum file size per image (KiB)', noTarget:'No size target',
        hint:'Optional for JPEG/WebP only. 1 KiB = 1024 bytes. Leave blank to use the selected quality once.',
        maximumQuality:'Maximum encoding quality', minimumQuality:'Minimum acceptable quality (%)',
        boundsHint:'Dimensions and layout stay unchanged. Up to 9 encodes search for a file at or below the limit within your quality range; the exact size or highest possible quality is not guaranteed. A running encode must finish before Stop takes effect.',
        sizeError:'Enter a whole number from 1 to 49152 KiB, or leave blank.',
        qualityError:'Minimum quality must be a whole number from 1 to the selected maximum quality.',
        targetUnmet:'The size limit was not reached in the bounded quality search. Increase the limit, lower the minimum quality, or explicitly reduce dimensions.',
        smallestTested:'Smallest tested file', qualityUsed:'Encoding quality used',
    },
    zh: {
        size:'每张最大文件体积（KiB）', noTarget:'不限制目标体积',
        hint:'仅 JPEG/WebP 可选。1 KiB = 1024 字节。留空则仅按选择的质量编码一次。',
        maximumQuality:'最高编码质量', minimumQuality:'最低可接受质量（%）',
        boundsHint:'保持尺寸和版式不变。在指定质量范围内最多尝试 9 次编码，查找不超过上限的文件；不保证精确体积或全局最高质量。停止时需等待当前编码结束。',
        sizeError:'请输入 1 至 49152 的整数（KiB），或留空。',
        qualityError:'最低质量必须为 1 至所选最高质量之间的整数。',
        targetUnmet:'有限次数的质量搜索未达到体积上限。请提高体积上限、降低最低质量，或主动缩小尺寸。',
        smallestTested:'已试最小文件', qualityUsed:'实际编码质量',
    },
    'zh-tw': {
        size:'每張最大檔案大小（KiB）', noTarget:'不限制目標大小',
        hint:'僅 JPEG/WebP 可選用。1 KiB = 1024 位元組。留白則僅按選取的品質編碼一次。',
        maximumQuality:'最高編碼品質', minimumQuality:'最低可接受品質（%）',
        boundsHint:'維持尺寸及版面不變。在指定品質範圍內最多嘗試 9 次編碼，尋找不超過上限的檔案；不保證精確大小或全域最高品質。停止時須等待目前的編碼結束。',
        sizeError:'請輸入 1 至 49152 的整數（KiB），或留白。',
        qualityError:'最低品質必須為 1 至選取的最高品質之間的整數。',
        targetUnmet:'有限次數的品質搜尋未達檔案大小上限。請提高大小上限、降低最低品質，或主動縮小尺寸。',
        smallestTested:'已試最小檔案', qualityUsed:'實際編碼品質',
    },
    ja: {
        size:'画像1枚あたりの最大ファイルサイズ（KiB）', noTarget:'サイズ目標なし',
        hint:'JPEG/WebPのみの任意設定です。1 KiB = 1024 バイト。空欄なら選択した品質で1回だけエンコードします。',
        maximumQuality:'最高エンコード品質', minimumQuality:'許容する最低品質（%）',
        boundsHint:'サイズと配置は維持します。指定品質の範囲で最大9回エンコードし、上限以下の結果を探します。正確なファイルサイズや最高の品質は保証されません。停止は現在のエンコード終了後に反映されます。',
        sizeError:'1～49152の整数（KiB）を入力するか、空欄にしてください。',
        qualityError:'最低品質は1から選択した最高品質までの整数にしてください。',
        targetUnmet:'回数を制限した品質検索ではファイルサイズ上限を達成できませんでした。上限を増やすか、最低品質を下げるか、明示的に画像サイズを小さくしてください。',
        smallestTested:'試行中の最小ファイル', qualityUsed:'使用したエンコード品質',
    },
    es: {
        size:'Tamaño máximo de archivo por imagen (KiB)', noTarget:'Sin tamaño objetivo',
        hint:'Opcional solo para JPEG/WebP. 1 KiB = 1024 bytes. Déjalo vacío para codificar una vez con la calidad seleccionada.',
        maximumQuality:'Calidad máxima de codificación', minimumQuality:'Calidad mínima aceptable (%)',
        boundsHint:'Se mantienen las dimensiones y la composición. Hasta 9 codificaciones buscan un archivo dentro del límite y del rango de calidad. No se garantizan el tamaño exacto ni la máxima calidad posible. La codificación en curso debe terminar antes de detenerse.',
        sizeError:'Introduce un entero de 1 a 49152 KiB o deja el campo vacío.',
        qualityError:'La calidad mínima debe ser un entero entre 1 y la calidad máxima seleccionada.',
        targetUnmet:'La búsqueda limitada no alcanzó el tamaño máximo. Aumenta el límite, reduce la calidad mínima o elige explícitamente dimensiones menores.',
        smallestTested:'Archivo más pequeño probado', qualityUsed:'Calidad de codificación utilizada',
    },
    ru: {
        size:'Максимальный размер файла на изображение (КиБ)', noTarget:'Без целевого размера',
        hint:'Необязательно, только для JPEG/WebP. 1 КиБ = 1024 байта. Оставьте пустым для однократного кодирования с выбранным качеством.',
        maximumQuality:'Максимальное качество кодирования', minimumQuality:'Минимально допустимое качество (%)',
        boundsHint:'Размеры и размещение не меняются. До 9 попыток кодирования ищут файл в пределах ограничения и заданного качества; точный размер и наилучшее возможное качество не гарантируются. Для остановки нужно дождаться завершения текущего кодирования.',
        sizeError:'Введите целое число от 1 до 49152 КиБ или оставьте поле пустым.',
        qualityError:'Минимальное качество должно быть целым числом от 1 до выбранного максимума.',
        targetUnmet:'Не удалось уложиться в ограничение за отведённые попытки. Увеличьте лимит, снизьте минимальное качество или явно уменьшите размеры.',
        smallestTested:'Наименьший проверенный файл', qualityUsed:'Использованное качество кодирования',
    },
}
