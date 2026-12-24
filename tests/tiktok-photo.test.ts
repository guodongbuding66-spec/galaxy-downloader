import {expect,it} from 'vitest'
import {isTikTokPhotoPlaceholder} from '@/lib/tiktok-photo'
import {extractWebDocumentFromHtml} from '@/lib/web-document'
const source='https://www.tiktok.com/@nasa/photo/7701866987609197837'

it('rejects an opaque video result or JavaScript-only shell for an explicit photo link',()=>{
 expect(isTikTokPhotoPlaceholder(source,{title:'TikTok media',kind:'video',originDownloadVideoUrl:'https://media.example.invalid/opaque',images:[]})).toBe(true)
 expect(extractWebDocumentFromHtml(source,`<title>TikTok - Make Your Day</title><script type="application/json">{"description":"static/js/npm-icons.js","images":["static/js/a.js","static/js/b.js"]}</script>`)).toBeNull()
})

it('accepts a real photo, real caption or unrelated regular video without masking valid content',()=>{
 expect(isTikTokPhotoPlaceholder(source,{title:'TikTok media',images:[{url:'https://p16-sign.tiktokcdn.com/photos/example.webp'}]})).toBe(false)
 expect(isTikTokPhotoPlaceholder(source,{title:'TikTok media',desc:'A genuine public photo caption.'})).toBe(false)
 expect(isTikTokPhotoPlaceholder('https://www.tiktok.com/@nasa/video/123',{title:'TikTok media',kind:'video',originDownloadVideoUrl:'https://media.example.invalid/opaque'})).toBe(false)
 const real='<title>An actual photo</title><meta property="og:image" content="https://p16-sign.tiktokcdn.com/photos/example.webp"><meta property="og:description" content="This is a genuine photo caption.">'
 expect(extractWebDocumentFromHtml(source,real)?.images[0]?.url).toBe('https://p16-sign.tiktokcdn.com/photos/example.webp')
})
