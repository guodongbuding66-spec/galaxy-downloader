"""Original self-made document interaction fixtures, independent of product source."""
import re

CASES={'en':[(1366,'light'),(320,'dark')],'zh':[(320,'light'),(1366,'dark')],
       'zh-tw':[(390,'dark'),(1366,'light')],'ja':[(320,'dark'),(1366,'light')],
       'es':[(390,'light'),(1366,'dark')],'ru':[(320,'dark'),(1366,'light')]}
# UI strings are expected independently of the implementation.
LOCALES={
'en':('Post / article text','Copy text','Download text','Download Markdown','Text copied','Copy failed; select the text manually.','Author','Published','Source','Public static main/article text extracted (dynamic content not verified)','Summary only — full article body not confirmed'),
'zh':('文案 / 正文','复制文案','下载文本','下载 Markdown','已复制文案','复制失败，请手动选中文案。','作者','发布时间','来源','已提取公开静态正文（main/article），未核验动态内容','仅摘要，未确认完整正文'),
'zh-tw':('文案 / 正文','複製文案','下載文字','下載 Markdown','已複製文案','複製失敗，請手動選取文字。','作者','發佈時間','來源','已擷取公開靜態正文（main/article），未核驗動態內容','僅摘要，未確認完整正文'),
'ja':('投稿 / 記事テキスト','テキストをコピー','テキストを保存','Markdown を保存','コピーしました','コピーできませんでした。テキストを手動で選択してください。','著者','公開日時','出典','公開静的ページの main/article 本文を抽出（動的内容は未確認）','要約のみ — 記事の全文は未確認'),
'es':('Texto de la publicación','Copiar texto','Descargar texto','Descargar Markdown','Texto copiado','No se pudo copiar. Selecciona el texto manualmente.','Autor','Publicación','Fuente','Texto público estático main/article extraído (contenido dinámico sin verificar)','Solo resumen — no se confirmó el texto completo'),
'ru':('Текст публикации','Копировать текст','Скачать текст','Скачать Markdown','Текст скопирован','Не удалось скопировать. Выделите текст вручную.','Автор','Дата публикации','Источник','Извлечён открытый статический текст main/article (динамическое содержимое не проверено)','Только краткое описание — полный текст не подтверждён'),
}
DOWNLOAD_FEEDBACK={
'en':('{format} download requested.','Could not prepare the download. Try again.'),
'zh':('已请求下载 {format}。','无法准备下载，请重试。'),
'zh-tw':('已要求下載 {format}。','無法準備下載，請重試。'),
'ja':('{format} のダウンロードをリクエストしました。','ダウンロードを準備できませんでした。もう一度お試しください。'),
'es':('Se solicitó la descarga de {format}.','No se pudo preparar la descarga. Inténtalo de nuevo.'),
'ru':('Запрошена загрузка {format}.','Не удалось подготовить загрузку. Повторите попытку.'),
}
A='https://fixture.invalid/document-a';B='https://fixture.invalid/document-b';C='https://fixture.invalid/document-c'
TITLE='Owned QA / 文档 [title] * — Тест';AUTHOR='QA & author [literal]';PUBLISHED='2026-12-26T09:15:00Z'
TEXT_A='OWNED-A-FIRST 文档 테스트 日本語 русский español\n\n'+'Synthetic line αβγ and literal *[marker]*.\n'*6+'https://fixture.invalid/'+('very-long-path-segment'*22)+'\n\n'+('Line of self-created document data.\n'*15)+'OWNED-A-END ✨'
MARKDOWN_A='## Owned Markdown body\n\n'+TEXT_A+'\n\n**Owned formatting**'
TEXT_B='OWNED-B-SUMMARY\n\nLiteral *[not a link](https://fixture.invalid/elsewhere)* & <test>\n\nOWNED-B-END'
MARKDOWN_B='## UNVERIFIED-MARKUP-MUST-NOT-REPLACE-SUMMARY\n<script>qa</script>'
MARKDOWN_C='OWNED-C-MARKDOWN-ONLY *[literal](https://fixture.invalid/never)* and 漢字'


def payload(source):
    text,markdown,scope=(TEXT_A,MARKDOWN_A,'body') if source==A else (TEXT_B,MARKDOWN_B,'summary') if source==B else ('',MARKDOWN_C,'summary')
    return {'success':True,'data':{'title':TITLE,'desc':text,'textContent':text,'markdownContent':markdown,'textScope':scope,
       'author':AUTHOR,'publishedAt':PUBLISHED,'platform':'generic','documentType':'article','url':source,
       'kind':'image','noteType':'image','images':[],'videos':[],'downloadVideoUrl':None,'downloadAudioUrl':None,
       'originDownloadVideoUrl':None,'originDownloadAudioUrl':None,'videoAudioMode':'not_applicable',
       'mediaActions':{'video':'hide','audio':'hide'}}}


def safe(s):
    s=s.replace('&','&amp;').replace('<','&lt;').replace('>','&gt;')
    return re.sub(r'[\\`*_{}\[\]()#+.!|~\-]',lambda m:'\\'+m.group(0),s)


def lines(items):return '\n'.join(x for i,x in enumerate(items) if x or (i and items[i-1]))


def expected(locale,source,fmt):
    _,_,_,_,_,_,author,published,source_label,body_scope,summary_scope=LOCALES[locale]
    d=payload(source)['data'];text=d['textContent'];md=d['markdownContent'];scope=d['textScope'];label=body_scope if scope=='body' else summary_scope
    if fmt=='txt':return lines([TITLE,label,f'{author}: {AUTHOR}',f'{published}: {PUBLISHED}',f'{source_label}: {source}','',text]).encode('utf-8')
    prefix=lines([f'# {safe(TITLE)}','',f'- {author}: {safe(AUTHOR)}',f'- {published}: {safe(PUBLISHED)}',f'- {source_label}: {safe(source)}',''])
    content=safe(text or md) if scope=='summary' else md or safe(text)
    return (prefix+'\n'+safe(label)+'\n\n'+content+'\n').encode('utf-8')
