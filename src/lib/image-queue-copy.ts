import type {Locale} from './i18n/config'

type QueueCopy = {append: string; active: string; packing: string; retry: string; removed: string}
export const IMAGE_QUEUE_COPY: Record<Locale, QueueCopy> = {
    en:{append:'Add selected files instead of replacing the list',active:'Release to add local files',packing:'Packing ZIP',retry:'Retry ZIP without converting again',removed:'Removed'},
    zh:{append:'保留列表，追加所选文件',active:'松开即可追加本地文件',packing:'正在打包 ZIP',retry:'重新打包 ZIP，不重复转换',removed:'已移除'},
    'zh-tw':{append:'保留清單，新增所選檔案',active:'放開即可新增本機檔案',packing:'正在建立 ZIP',retry:'重新建立 ZIP，不重複轉換',removed:'已移除'},
    ja:{append:'一覧を置き換えずに選択したファイルを追加',active:'ここにドロップしてローカルファイルを追加',packing:'ZIP を作成中',retry:'再変換せずに ZIP 作成を再試行',removed:'削除しました'},
    es:{append:'Añadir los archivos seleccionados sin sustituir la lista',active:'Suelta para añadir archivos locales',packing:'Creando el ZIP',retry:'Reintentar el ZIP sin volver a convertir',removed:'Se ha quitado'},
    ru:{append:'Добавлять выбранные файлы, не заменяя список',active:'Отпустите, чтобы добавить локальные файлы',packing:'Создание ZIP',retry:'Повторить упаковку ZIP без повторного преобразования',removed:'Удалено'},
}
