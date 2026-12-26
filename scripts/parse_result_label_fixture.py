"""Self-made result metadata for actual localized UI status receipts."""
import struct,zlib

LABELS={
'en':('Web source','Unknown platform','Successfully parsed','YouTube',['Extracted document text','Document summary only','Document text','Document with media','Product page','Text content','Images','Images and text','Video','Audio','Mixed media','Media collection','Content type not confirmed']),
'zh':('网页来源','未知平台','解析成功','YouTube',['已提取正文','仅文档摘要','文档文字','文档与媒体','商品页面','文字内容','图片','图文','视频','音频','混合媒体','媒体合集','内容类型未确认']),
'zh-tw':('網頁來源','未知平台','解析成功','YouTube',['已擷取正文','僅文件摘要','文件文字','文件與媒體','商品頁面','文字內容','圖片','圖文','影片','音訊','混合媒體','媒體合輯','尚未確認內容類型']),
'ja':('Webサイト','不明なプラットフォーム','解析に成功しました','YouTube',['抽出した本文','要約のみ','文書テキスト','文書とメディア','商品ページ','テキスト','画像','画像とテキスト','動画','音声','複合メディア','メディア一覧','コンテンツの種類は未確認']),
'es':('Fuente web','Plataforma desconocida','Análisis completado','YouTube',['Texto del documento extraído','Solo resumen del documento','Texto del documento','Documento con contenido multimedia','Página de producto','Texto','Imágenes','Imágenes y texto','Vídeo','Audio','Contenido multimedia mixto','Colección multimedia','Tipo de contenido sin confirmar']),
'ru':('Веб-источник','Неизвестная платформа','Анализ успешно завершен','Ютуб',['Извлечённый текст документа','Только краткое описание','Текст документа','Документ и медиа','Страница товара','Текст','Изображения','Изображения и текст','Видео','Аудио','Смешанный контент','Коллекция медиа','Тип содержимого не подтверждён']),
}
NEUTRAL={'en':'Parse result received','zh':'已收到解析结果','zh-tw':'已收到解析結果','ja':'解析結果を受信しました','es':'Resultado del análisis recibido','ru':'Получен результат анализа'}
PROFILES={'en':(1366,'light'),'zh':(320,'light'),'zh-tw':(390,'dark'),'ja':(320,'dark'),'es':(390,'light'),'ru':(320,'dark')}
KINDS=('documentBody','documentSummary','document','documentMedia','product','text','image','imageText','video','audio','mixed','collection','unconfirmed')
CASES={
    'body':('generic','documentBody'),'summary':('generic','documentSummary'),'document':('generic','document'),
    'article-with-media':('generic','documentMedia'),'product':('generic','product'),'text':('generic','text'),
    'image':('generic','image'),'image-text':('generic','imageText'),'video':('generic','video'),
    'audio':('generic','audio'),'mixed':('generic','mixed'),'collection':('generic','collection'),
    'unknown':('unknown','unconfirmed'),'known-provider':('youtube','video'),
}
ORIGIN='https://fixture.invalid'
PHOTO=ORIGIN+'/owned-photo.png';POSTER=ORIGIN+'/owned-cover.png';VIDEO=ORIGIN+'/owned-silent.mp4';AUDIO=ORIGIN+'/owned-silent.wav'
SEED={'url':ORIGIN+'/legacy-document?token=owned-private-marker','title':'Owned legacy record, type not stored','timestamp':1700000000000,'platform':'generic'}


def source(case):return ORIGIN+'/result-'+case+('.png' if case=='image' else '')
def title(case):return 'Owned fixture '+case


def expected(locale,case):
    generic,unknown,prefix,youtube,labels=LABELS[locale];provider,kind=CASES[case]
    name={'generic':generic,'unknown':unknown,'youtube':youtube}[provider]
    return f'{NEUTRAL[locale] if kind=="unconfirmed" else prefix} · {name} · {labels[KINDS.index(kind)]}'


def payload(case):
    provider,kind=CASES[case];src=source(case)
    data={'title':title(case),'platform':provider,'url':src,'kind':'image','noteType':'image','images':[],'videos':[],
          'downloadVideoUrl':None,'downloadAudioUrl':None,'originDownloadVideoUrl':None,'originDownloadAudioUrl':None,
          'videoAudioMode':'not_applicable','mediaActions':{'video':'hide','audio':'hide'}}
    def content(**extra):data.update(textContent='Self-created public test text — 永不外发',desc='Self-created public test text — 永不外发',**extra)
    def images(url=PHOTO):data.update(images=[{'index':1,'url':url,'downloadUrl':url}],cover=url)
    def movie(**extra):data.update(kind='video',noteType='video',cover=POSTER,downloadVideoUrl=VIDEO,originDownloadVideoUrl=VIDEO,
        videoAudioMode='muxed',mediaActions={'video':'direct-download','audio':'extract-audio'},**extra)
    if case=='body':content(documentType='article',textScope='body')
    elif case=='summary':content(documentType='article',textScope='summary')
    elif case=='document':content(documentType='article')
    elif case=='article-with-media':
        content(documentType='article',textScope='body');data['videos']=[{'id':'owned-embedded','title':'Owned embedded metadata','downloadVideoUrl':VIDEO,'originDownloadVideoUrl':VIDEO}]
    elif case=='product':content(documentType='product');images()
    elif case=='text':content(documentType='post')
    elif case=='image':
        images(src);data['directFile']={'contentType':'image/png','extension':'png','sizeBytes':len(PNG)}
    elif case=='image-text':content(documentType='post');images()
    elif case=='video' or case=='known-provider':movie()
    elif case=='audio':data.update(kind='audio',noteType='audio',cover=POSTER,downloadAudioUrl=AUDIO,originDownloadAudioUrl=AUDIO,videoAudioMode='pure_music',mediaActions={'video':'hide','audio':'direct-download'})
    elif case=='mixed':movie();data['images']=[{'index':1,'url':PHOTO,'downloadUrl':PHOTO}]
    elif case=='collection':data.update(kind='picker',noteType='audio',episodes=[{'id':'owned-a','title':'Owned episode one'},{'id':'owned-b','title':'Owned episode two'}])
    elif case=='unknown':data.update(platform='unrecognized synthetic source',kind='video',noteType='video',cover=POSTER,downloadVideoUrl='#',downloadAudioUrl='')
    return {'success':True,'data':data}


def png():
    def chunk(k,b):return struct.pack('>I',len(b))+k+b+struct.pack('>I',zlib.crc32(k+b)&0xffffffff)
    rgb=(b'\0'+bytes([36,98,157])*12)*8
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',12,8,8,2,0,0,0))+chunk(b'IDAT',zlib.compress(rgb))+chunk(b'IEND',b'')
PNG=png()
