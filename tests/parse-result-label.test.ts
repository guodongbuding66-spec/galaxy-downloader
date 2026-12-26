import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { classifyParsedContent, getParsedResultLabel, getParsedResultStatus } from '@/lib/parse-result-label'
import { getPlatformLabel } from '@/lib/platforms'
import type { Dictionary, ResultDict } from '@/lib/i18n/types'
import type { UnifiedParseResult } from '@/lib/types'

type Data = NonNullable<UnifiedParseResult['data']>
type Kind = keyof ResultDict['parsedContent']
const source='https://fixture.invalid/owned'
const poster='https://fixture.invalid/cover.png', image='https://fixture.invalid/owned-photo.jpg'
const video='https://fixture.invalid/owned-silent.mp4', audio='https://fixture.invalid/owned-silent.wav'
const base:Data={title:'Owned fixture',url:source,platform:'generic',downloadAudioUrl:null,downloadVideoUrl:null,originDownloadVideoUrl:null}
const result=(value:Partial<Data>={})=>({...base,...value})
const photo={url:image,downloadUrl:image}
const entry={id:'owned-a',title:'Owned item'}
const documentBody=result({kind:'image',noteType:'image',documentType:'article',textScope:'body',textContent:'Owned document body'})
const cases: [string, Partial<Data>, Kind][] = [
    ['pure document, actual R75 shape',documentBody,'documentBody'],
    ['doc summary never claims the full body',{...documentBody,textScope:'summary'},'documentSummary'],
    ['markdown-only summary retains scope',{kind:'image',textScope:'summary',markdownContent:'Owned summary literal'},'documentSummary'],
    ['older article text without scope',{documentType:'article',textContent:'Owned text'},'document'],
    ['article text with actual embedded video',{...documentBody,videos:[{...entry,downloadVideoUrl:video}]},'documentMedia'],
    ['article has only image illustrations, no media stream',{...documentBody,images:[photo]},'documentBody'],
    ['product data',{documentType:'product',textContent:'Owned specification',images:[photo]},'product'],
    ['text-only post',{documentType:'post',textContent:'Owned post'},'text'],
    ['gallery with actual image and text',{kind:'image',noteType:'image',documentType:'gallery',images:[photo],textContent:'Owned caption'},'imageText'],
    ['actual image without text',{kind:'image',noteType:'image',images:[photo]},'image'],
    ['direct raster metadata even when source is same original',{url:image,directFile:{contentType:'image/jpeg',extension:'jpg',sizeBytes:100}},'image'],
    ['ordinary actual video source',{kind:'video',downloadVideoUrl:video},'video'],
    ['video with caption and cover is still video',{kind:'video',noteType:'video',downloadVideoUrl:video,cover:poster,images:[poster],desc:'Owned caption'},'video'],
    ['separate video/audio tracks form video not mixed',{kind:'video',videoAudioMode:'separate',downloadVideoUrl:video,downloadAudioUrl:audio},'video'],
    ['video with genuine independent gallery is mixed',{kind:'video',downloadVideoUrl:video,images:[photo]},'mixed'],
    ['image note plus actual audio track is mixed',{kind:'image',noteType:'image',images:[photo],downloadAudioUrl:audio},'mixed'],
    ['actual audio without video',{kind:'audio',noteType:'audio',downloadAudioUrl:audio},'audio'],
    ['audio title and album art are not image media',{kind:'audio',downloadAudioUrl:audio,cover:poster,images:[poster]},'audio'],
    ['direct probed audio MIME wins over legacy ambiguous kind',{url:audio,kind:'video',directFile:{contentType:'audio/wav',extension:'wav',sizeBytes:100}},'audio'],
    ['direct probed video MIME is video',{url:video,kind:'video',directFile:{contentType:'video/mp4',extension:'mp4',sizeBytes:100}},'video'],
    ['same-origin acknowledged local media route',{kind:'audio',downloadAudioUrl:'/api/local-media?platform=apple_podcasts&episodeId=1'},'audio'],
    ['relative download job describes video not actual completion',{kind:'video',downloadVideoUrl:'/api/download?type=video&item=1'},'video'],
    ['actual parser quality option gives video signal',{qualityOptions:[{quality:'360',label:'360p',downloadUrl:video}]},'video'],
    ['selectable podcast episodes, not an assumed audio stream',{kind:'picker',episodes:[entry]},'collection'],
    ['selectable two-part collection only',{kind:'picker',pages:[{page:1,cid:'one',part:'One',duration:10,downloadAudioUrl:null,downloadVideoUrl:null},{page:2,cid:'two',part:'Two',duration:10,downloadAudioUrl:null,downloadVideoUrl:null}]},'collection'],
    ['unknown platform retains unknown source with actual video',{platform:'unverified extractor',kind:'video',downloadVideoUrl:video},'video'],
    ['title and cover do not describe an actual video',{kind:'video',cover:poster},'unconfirmed'],
    ['image kind without actual images is not image content',{kind:'image',noteType:'image',cover:poster},'unconfirmed'],
    ['empty image/video placeholders do not classify',{kind:'video',images:['#'],downloadVideoUrl:'#',downloadAudioUrl:' '},'unconfirmed'],
    ['media field referencing a web page instead of direct stream',{kind:'video',downloadVideoUrl:source},'unconfirmed'],
    ['unsafe media URL is not a real parsed source',{kind:'video',downloadVideoUrl:'javascript:alert(1)',downloadAudioUrl:'http://127.0.0.1/private'},'unconfirmed'],
    ['poster placed in video field is still no video',{kind:'video',downloadVideoUrl:poster},'unconfirmed'],
    ['opposite-type download job in video field is not video',{kind:'video',downloadVideoUrl:'/api/download?type=audio&item=x'},'unconfirmed'],
    ['obvious audio-only path in video field is not video',{kind:'video',downloadVideoUrl:audio},'unconfirmed'],
    ['known mislabelled shared image stream is not an image',{kind:'image',noteType:'image',images:['https://downloader-api.bhwa233.com/api/download?type=video&index=1']},'unconfirmed'],
    ['opposite-type job from another parser is not an image',{kind:'image',noteType:'image',images:['https://fixture.invalid/api/download?type=audio']},'unconfirmed'],
    ['obvious video path in image source is not an image',{kind:'image',noteType:'image',images:[video]},'unconfirmed'],
    ['format label without actual source is unconfirmed',{kind:'video',qualityOptions:[{quality:'best',label:'Best'}]},'unconfirmed'],
    ['audio-only codec excluded from video source',{kind:'video',qualityOptions:[{quality:'best',label:'Best',vcodec:'none',downloadUrl:audio}]},'unconfirmed'],
    ['pure music legacy video slot alone is not video',{videoAudioMode:'pure_music',downloadVideoUrl:video},'unconfirmed'],
    ['article marker alone is not extraction',{documentType:'article',textScope:'body'},'unconfirmed'],
    ['product marker alone is not extracted product content',{documentType:'product'},'unconfirmed'],
    ['ambiguous direct file MIME is not a verified category',{url:source,kind:'video',directFile:{contentType:'application/ogg',extension:'ogg',sizeBytes:100}},'unconfirmed'],
    ['empty picker is not a collection',{kind:'picker',episodes:[]},'unconfirmed'],
]

const labels={
    en:['Web source','Unknown platform','Extracted document text','Document summary only','Document text','Document with media','Product page','Text content','Images','Images and text','Video','Audio','Mixed media','Media collection','Content type not confirmed'],
    zh:['网页来源','未知平台','已提取正文','仅文档摘要','文档文字','文档与媒体','商品页面','文字内容','图片','图文','视频','音频','混合媒体','媒体合集','内容类型未确认'],
    'zh-tw':['網頁來源','未知平台','已擷取正文','僅文件摘要','文件文字','文件與媒體','商品頁面','文字內容','圖片','圖文','影片','音訊','混合媒體','媒體合輯','尚未確認內容類型'],
    ja:['Webサイト','不明なプラットフォーム','抽出した本文','要約のみ','文書テキスト','文書とメディア','商品ページ','テキスト','画像','画像とテキスト','動画','音声','複合メディア','メディア一覧','コンテンツの種類は未確認'],
    es:['Fuente web','Plataforma desconocida','Texto del documento extraído','Solo resumen del documento','Texto del documento','Documento con contenido multimedia','Página de producto','Texto','Imágenes','Imágenes y texto','Vídeo','Audio','Contenido multimedia mixto','Colección multimedia','Tipo de contenido sin confirmar'],
    ru:['Веб-источник','Неизвестная платформа','Извлечённый текст документа','Только краткое описание','Текст документа','Документ и медиа','Страница товара','Текст','Изображения','Изображения и текст','Видео','Аудио','Смешанный контент','Коллекция медиа','Тип содержимого не подтверждён'],
}
const neutral: Record<string,string>={en:'Parse result received',zh:'已收到解析结果','zh-tw':'已收到解析結果',ja:'解析結果を受信しました',es:'Resultado del análisis recibido',ru:'Получен результат анализа'}
const keys:Kind[]=['documentBody','documentSummary','document','documentMedia','product','text','image','imageText','video','audio','mixed','collection','unconfirmed']

describe('actual parsed-result content classification',()=>{
    it.each(cases)('%s',(_name,data,kind)=>expect(classifyParsedContent(result(data))).toBe(kind))
    it('has no reliance on platform identity or title guesses',()=>{
        expect(classifyParsedContent(result({title:'Definitely a video.mp4',platform:'youtube',cover:poster}))).toBe('unconfirmed')
        expect(classifyParsedContent(result({title:'Unknown',platform:'unverified',textContent:'Owned words'}))).toBe('text')
    })
    it('ignores malformed array members and objects without crashing',()=>{
        const data={...base,images:[null,42,{}],episodes:[null,{}],pages:[{},null],videos:[null,''] } as unknown as Data
        expect(classifyParsedContent(data)).toBe('unconfirmed')
    })
})

describe('six-language source and content labels, no fallback to a claimed media type',()=>{
    for(const [locale,words] of Object.entries(labels)) {
        const dict=JSON.parse(readFileSync(new URL(`../src/lib/i18n/dictionaries/${locale}.json`,import.meta.url),'utf8')) as Dictionary
        it(`${locale}: preserves distinct localized categories and neutral legacy history`,()=>{
            expect(getPlatformLabel('generic',dict)).toBe(words[0]);expect(getPlatformLabel('unknown',dict)).toBe(words[1]);expect(getPlatformLabel('youtube',dict)).toBe(locale==='ru'?'Ютуб':'YouTube')
            expect(Object.keys(dict.result.parsedContent).sort()).toEqual([...keys].sort())
            const wanted=Object.fromEntries(keys.map((key,i)=>[key,words[i+2]]))
            expect(dict.result.parsedContent).toEqual(wanted)
            for(const [_name,data,kind] of cases) {
                const input=result(data)
                const provider=input.platform==='generic'?words[0]:words[1]
                expect(getParsedResultLabel(input,dict)).toBe(`${provider} · ${wanted[kind]}`)
                expect(getParsedResultStatus(input,dict)).toEqual({identified:kind!=='unconfirmed',text:`${kind==='unconfirmed'?neutral[locale]:dict.toast.douyinParseSuccess} · ${provider} · ${wanted[kind]}`})
            }
            expect(getParsedResultLabel(result({platform:'youtube',downloadVideoUrl:video}),dict)).toBe(`${locale==='ru'?'Ютуб':'YouTube'} · ${wanted.video}`)
            expect(dict.result.parsedUnconfirmed).toBe(neutral[locale])
            expect(getParsedResultStatus(documentBody,dict)).toEqual({identified:true,text:`${dict.toast.douyinParseSuccess} · ${words[0]} · ${wanted.documentBody}`})
            expect(getParsedResultStatus(result({platform:'unknown',title:'Owned placeholder',kind:'video'}),dict)).toEqual({identified:false,text:`${neutral[locale]} · ${words[1]} · ${wanted.unconfirmed}`})
        })
    }
})
