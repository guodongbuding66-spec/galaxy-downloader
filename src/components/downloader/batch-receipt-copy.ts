import type { Locale } from '@/lib/i18n/config'

type ReceiptCopy = {
  title: string; note: string; filter: string; all: string; issue: string; rejected: string; accepted: string
  search: string; row: string; batch: string; code: string; status: string; range: string; prev: string; next: string
  empty: string; export: string; repeat: string; review: string; uncertain: string; reviewScope: string; storageUnavailable: string; invalid: string; csv: string; limit: string; missing: string; ambiguous: string; fieldLimit: string; extraColumns: string
}
const COPY: Record<Locale, ReceiptCopy> = {
  en: {
    fieldLimit:'A CSV field exceeds 131,072 characters. Shorten it before submitting.', extraColumns:'A CSV row has more columns than its header. Quote any commas inside a field.',
    ambiguous:'Keep exactly one URL column so the wrong link cannot be queued.',
    title:'Submission receipt', note:'Accepted means admitted to the engine, not downloaded. Unattempted items are counted above but have no row receipt.',
    filter:'Status filter', all:'All statuses', issue:'Input issue', rejected:'Rejected', accepted:'Accepted', search:'Row or code', row:'Row', batch:'Whole batch', code:'Code', status:'Status',
    range:'Showing {first}–{last} of {total}', prev:'Previous', next:'Next', empty:'No matching records.', export:'Export matching CSV',
    repeat:'I checked the local queue and intend to submit this input again.', review:'I checked the local queue and confirm submitting this batch.',
    uncertain:'No reliable receipt was received. Some tasks may already be in the local queue. Check the engine before submitting again.', reviewScope:'Review is retained in this browser tab only; other tabs do not verify the queue.', storageUnavailable:'Session storage is unavailable. Browser batch submission is disabled to prevent duplicate jobs. Enable session storage and reload, or submit in the local engine.',
    invalid:'Not a valid public HTTP(S) link.', csv:'Check the CSV record and its quoting.', limit:'The input exceeds a batch limit.', missing:'The CSV header needs a URL column.',
  },
  zh: {
    fieldLimit:'CSV 单个字段超过 131,072 字符。请缩短后再提交。', extraColumns:'CSV 数据列比表头多。若字段包含逗号，请用双引号括起。',
    ambiguous:'请只保留一个 URL 列，避免将错误链接加入队列。',
    title:'批量提交回执', note:'已接收表示本地引擎已受理，不代表下载完成。未尝试的项目只计入上方汇总，没有逐行回执。',
    filter:'按状态筛选', all:'全部状态', issue:'输入问题', rejected:'被拒绝', accepted:'已接收', search:'行号或代码', row:'行号', batch:'整个批次', code:'代码', status:'状态',
    range:'显示第 {first}–{last} 条，共 {total} 条', prev:'上一页', next:'下一页', empty:'没有匹配的记录。', export:'导出筛选结果 CSV',
    repeat:'我已核对本地队列，确定要再次提交这份输入。', review:'我已核对本地队列，确认提交当前批次。', uncertain:'未收到可靠回执，部分任务可能已经入队。请先核对本地引擎，再决定是否重新提交。', reviewScope:'复核状态仅保留在当前浏览器标签页；其他标签页不会自动核对队列。', storageUnavailable:'浏览器会话存储不可用。为防止重复任务，已停用网页批量提交。请启用会话存储后刷新，或直接在本地引擎提交。',
    invalid:'不是有效的公网 HTTP(S) 链接。', csv:'请检查 CSV 记录及引号。', limit:'输入超过了批量处理上限。', missing:'CSV 表头缺少 URL 列。',
  },
  'zh-tw': {
    fieldLimit:'CSV 單一欄位超過 131,072 個字元。請縮短後再提交。', extraColumns:'CSV 資料欄比表頭多。若欄位包含逗號，請使用雙引號括起。',
    ambiguous:'請只保留一個 URL 欄，避免將錯誤連結加入佇列。',
    title:'批次提交回執', note:'已接收表示本機引擎已受理，不代表下載完成。未嘗試的項目只計入上方摘要，沒有逐列回執。',
    filter:'依狀態篩選', all:'全部狀態', issue:'輸入問題', rejected:'已拒絕', accepted:'已接收', search:'列號或代碼', row:'列號', batch:'整個批次', code:'代碼', status:'狀態',
    range:'顯示第 {first}–{last} 筆，共 {total} 筆', prev:'上一頁', next:'下一頁', empty:'沒有符合的紀錄。', export:'匯出篩選結果 CSV',
    repeat:'我已核對本機佇列，確定要再次提交這份輸入。', review:'我已核對本機佇列，確認提交目前批次。', uncertain:'未收到可靠回執，部分工作可能已在佇列中。請先檢查本機引擎，再決定是否重新提交。', reviewScope:'複核狀態僅保留在目前瀏覽器分頁；其他分頁不會自動核對佇列。', storageUnavailable:'瀏覽器工作階段儲存空間不可用。為防止重複工作，已停用網頁批次提交。請啟用工作階段儲存後重新整理，或直接在本機引擎提交。',
    invalid:'不是有效的公開 HTTP(S) 連結。', csv:'請檢查 CSV 紀錄及引號。', limit:'輸入超過批次處理上限。', missing:'CSV 標頭缺少 URL 欄。',
  },
  ja: {
    fieldLimit:'CSV のフィールドが 131,072 文字を超えています。短くしてから送信してください。', extraColumns:'CSV のデータ列がヘッダーの列より多くなっています。カンマを含むフィールドは二重引用符で囲んでください。',
    ambiguous:'誤ったリンクの登録を防ぐため、URL 列を 1 つだけ残してください。',
    title:'一括送信の受付結果', note:'受付済みはダウンロード完了ではありません。未試行の項目は上の合計にのみ含まれ、行別の結果はありません。',
    filter:'状態で絞り込み', all:'すべての状態', issue:'入力エラー', rejected:'拒否', accepted:'受付済み', search:'行番号またはコード', row:'行番号', batch:'バッチ全体', code:'コード', status:'状態',
    range:'全 {total} 件中 {first}–{last} 件', prev:'前へ', next:'次へ', empty:'一致する記録はありません。', export:'検索結果を CSV に出力',
    repeat:'ローカルキューを確認し、この入力を再送信します。', review:'ローカルキューを確認し、現在のバッチの送信を承認します。', uncertain:'確実な受付結果を取得できませんでした。一部はすでにキューに入っている可能性があります。再送信前にローカルエンジンを確認してください。', reviewScope:'確認状態は現在のブラウザータブにのみ保持されます。他のタブではキューを確認できません。', storageUnavailable:'セッションストレージを利用できません。重複ジョブを防ぐため、ブラウザーでの一括送信を無効にしました。ストレージを有効にして再読み込みするか、ローカルエンジンから送信してください。',
    invalid:'有効な公開 HTTP(S) リンクではありません。', csv:'CSV のレコードと引用符を確認してください。', limit:'一括処理の上限を超えています。', missing:'CSV ヘッダーに URL 列が必要です。',
  },
  es: {
    fieldLimit:'Un campo CSV supera los 131.072 caracteres. Acórtalo antes de enviar.', extraColumns:'Una fila CSV tiene más columnas que la cabecera. Pon entre comillas los campos con comas.',
    ambiguous:'Deja una sola columna URL para no enviar el enlace equivocado.',
    title:'Comprobante del lote', note:'Aceptada indica que el motor ha admitido la tarea, no que la descarga haya terminado. Los elementos sin intentar solo figuran en el total.',
    filter:'Filtrar por estado', all:'Todos los estados', issue:'Error de entrada', rejected:'Rechazada', accepted:'Aceptada', search:'Fila o código', row:'Fila', batch:'Todo el lote', code:'Código', status:'Estado',
    range:'{first}–{last} de {total}', prev:'Anterior', next:'Siguiente', empty:'No hay registros coincidentes.', export:'Exportar resultados en CSV',
    repeat:'He revisado la cola local y quiero volver a enviar esta entrada.', review:'He revisado la cola local y confirmo el envío de este lote.', uncertain:'No se recibió un comprobante fiable. Algunas tareas podrían estar ya en la cola. Revisa el motor local antes de volver a enviarlas.', reviewScope:'La revisión se conserva solo en esta pestaña; las demás no verifican la cola.', storageUnavailable:'El almacenamiento de sesión no está disponible. El envío de lotes desde el navegador se ha desactivado para evitar duplicados. Habilita el almacenamiento y recarga, o envía desde el motor local.',
    invalid:'No es un enlace HTTP(S) público válido.', csv:'Revisa el registro CSV y las comillas.', limit:'La entrada supera un límite del lote.', missing:'Falta una columna URL en la cabecera CSV.',
  },
  ru: {
    fieldLimit:'Поле CSV длиннее 131 072 символов. Сократите его перед отправкой.', extraColumns:'В строке CSV больше столбцов, чем в заголовке. Заключите поля с запятыми в кавычки.',
    ambiguous:'Оставьте один столбец URL, чтобы не добавить в очередь неверную ссылку.',
    title:'Отчёт об отправке пакета', note:'Принято означает, что движок принял задание, а не завершил загрузку. Для необработанных заданий указано только общее число.',
    filter:'Фильтр по статусу', all:'Все статусы', issue:'Ошибка ввода', rejected:'Отклонено', accepted:'Принято', search:'Строка или код', row:'Строка', batch:'Весь пакет', code:'Код', status:'Статус',
    range:'{first}–{last} из {total}', prev:'Назад', next:'Вперёд', empty:'Записей не найдено.', export:'Экспорт выборки в CSV',
    repeat:'Я проверил локальную очередь и хочу повторно отправить эти данные.', review:'Я проверил локальную очередь и подтверждаю отправку текущего пакета.', uncertain:'Нет достоверного отчёта. Некоторые задания могли попасть в очередь. Перед повторной отправкой проверьте локальный движок.', reviewScope:'Проверка сохраняется только в текущей вкладке; другие вкладки не проверяют очередь.', storageUnavailable:'Хранилище сеанса недоступно. Отправка пакетов из браузера отключена во избежание дубликатов. Включите хранилище и обновите страницу либо отправьте задания в локальном движке.',
    invalid:'Некорректная общедоступная ссылка HTTP(S).', csv:'Проверьте запись CSV и кавычки.', limit:'Превышен лимит пакета.', missing:'В заголовке CSV нужен столбец URL.',
  },
}

export function batchReceiptCopy(pathname: string | null): ReceiptCopy {
  const locale = pathname?.split('/').filter(Boolean)[0] as Locale
  return Object.hasOwn(COPY, locale) ? COPY[locale] : COPY.en
}

export function issueHint(code: string, copy: ReceiptCopy): string {
  if (code === 'INVALID_URL') return copy.invalid
  if (code === 'INVALID_CSV' || code === 'INVALID_CSV_ROW') return copy.csv
  if (code === 'INPUT_TOO_LARGE' || code === 'ROW_LIMIT' || code === 'ITEM_LIMIT') return copy.limit
  if (code === 'MISSING_URL_COLUMN') return copy.missing
  return ''
}
