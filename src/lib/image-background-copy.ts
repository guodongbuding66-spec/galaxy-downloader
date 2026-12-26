import type { Locale } from './i18n/config'

type BackgroundCopy = {title:string; white:string; transparent:string; custom:string; hex:string; picker:string; hint:string; invalid:string}

export const IMAGE_BACKGROUND_COPY: Record<Locale, BackgroundCopy> = {
    en: { title:'Image background', white:'White (default)', transparent:'Transparent (default)', custom:'Custom solid color', hex:'Hex color', picker:'Choose background color', hint:'Fills transparent pixels and any canvas padding. Fully opaque parts of the original image are unchanged by the background setting.', invalid:'Enter a six-digit hex color, such as #204060.' },
    zh: { title:'图片背景', white:'白色（默认）', transparent:'透明（默认）', custom:'自定义纯色', hex:'十六进制颜色', picker:'选择背景颜色', hint:'填充透明像素和画布留白。背景设置不会替换原图已完全不透明的区域。', invalid:'请输入六位十六进制颜色，例如 #204060。' },
    'zh-tw': { title:'圖片背景', white:'白色（預設）', transparent:'透明（預設）', custom:'自訂純色', hex:'十六進位色碼', picker:'選擇背景顏色', hint:'填滿透明像素和畫布留白。背景設定不會取代原圖完全不透明的區域。', invalid:'請輸入六位十六進位色碼，例如 #204060。' },
    ja: { title:'画像の背景', white:'白（既定）', transparent:'透明（既定）', custom:'カスタム単色', hex:'16進カラー', picker:'背景色を選択', hint:'透明なピクセルとキャンバスの余白を塗りつぶします。元の画像で完全に不透明な部分は、背景設定によって変化しません。', invalid:'#204060 のように6桁の16進カラーを入力してください。' },
    es: { title:'Fondo de imagen', white:'Blanco (predeterminado)', transparent:'Transparente (predeterminado)', custom:'Color sólido personalizado', hex:'Color hexadecimal', picker:'Elegir color de fondo', hint:'Rellena los píxeles transparentes y los márgenes del lienzo. El ajuste de fondo no sustituye las zonas totalmente opacas de la imagen original.', invalid:'Introduce un color hexadecimal de seis dígitos, como #204060.' },
    ru: { title:'Фон изображения', white:'Белый (по умолчанию)', transparent:'Прозрачный (по умолчанию)', custom:'Свой сплошной цвет', hex:'Шестнадцатеричный цвет', picker:'Выбрать цвет фона', hint:'Заполняет прозрачные пиксели и поля холста. Настройка фона не заменяет полностью непрозрачные участки исходного изображения.', invalid:'Введите шестизначный цвет в шестнадцатеричном формате, например #204060.' },
}
