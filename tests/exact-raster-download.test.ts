import { afterEach, describe, expect, it, vi } from 'vitest'
import { exactRasterLimitMessage, prepareImageDownloadBlob } from '@/components/downloader/result-card-utils'
import { createHash } from 'node:crypto'
// Tiny synthetic animated WebP (two colour frames), and a static AVIF.
const WEBP='UklGRogAAABXRUJQVlA4WAoAAAACAAAACwAACwAAQU5JTQYAAAAAAAAAAABBTk1GKgAAAAAAAAAAAAsAAAsAAFAAAAJWUDhMEQAAAC8LwAIAB1CYghem/4GI6H8AAEFOTUYqAAAAAAAAAAAACwAACwAAeAAAAFZQOEwRAAAALwvAAgAHUKDCFLr/gYjofwAA'
const AVIF='AAAAIGZ0eXBhdmlmAAAAAGF2aWZtaWYxbWlhZk1BMUIAAADrbWV0YQAAAAAAAAAhaGRscgAAAAAAAAAAcGljdAAAAAAAAAAAAAAAAAAAAAAOcGl0bQAAAAAAAQAAAB5pbG9jAAAAAEQAAAEAAQAAAAEAAAETAAAAKgAAAChpaW5mAAAAAAABAAAAGmluZmUCAAAAAAEAAGF2MDFDb2xvcgAAAABqaXBycAAAAEtpcGNvAAAAFGlzcGUAAAAAAAAADAAAAAwAAAAQcGl4aQAAAAADCAgIAAAADGF2MUOBAAwAAAAAE2NvbHJuY2x4AAEADQAGgAAAABdpcG1hAAAAAAAAAAEAAQQBAoMEAAAAMm1kYXQSAAoJGAzu2iAhoNCAMhsUx4eGZQIIIJ5QAAAAOtxBfmJJop7i4xja25o='
const fixture=(data:string,type:string)=>new Blob([Uint8Array.from(Buffer.from(data,'base64'))],{type})
const sha=async(blob:Blob)=>createHash('sha256').update(new Uint8Array(await blob.arrayBuffer())).digest('hex')
afterEach(()=>vi.unstubAllGlobals())
describe('verified direct raster exact bytes',()=>{
    it.each([
        ['webp',WEBP,'afd8dd0267bba0c87a8ad42b2cfcdfd9038f5f884f80f4cfe34faa4bd2d8910c'],
        ['avif',AVIF,'4f8436eefbbc1d935c670485dc4371d45859a5820a11377a1e8a83535c99b2e3'],
    ])('never converts direct %s, including animation and original file bytes',async(ext,data,expected)=>{
        const blob=fixture(data,'image/'+ext)
        const decode=vi.fn()
        vi.stubGlobal('createImageBitmap',decode)
        const result=await prepareImageDownloadBlob(blob,'https://fixture.invalid/raw.'+ext,'image/'+ext)
        expect(result.blob).toBe(blob)
        expect(result.extension).toBe(ext)
        expect(result.converted).toBe(false)
        expect(await sha(result.blob)).toBe(expected)
        expect(decode).not.toHaveBeenCalled()
    })
    it('refuses changed MIME or bytes instead of converting to a different image',async()=>{
        await expect(prepareImageDownloadBlob(fixture(WEBP,'image/webp'),'https://fixture.invalid/raw.avif','image/avif')).rejects.toThrow()
        await expect(prepareImageDownloadBlob(fixture(AVIF,'image/webp'),'https://fixture.invalid/raw.webp','image/webp')).rejects.toThrow()
    })
    it('ordinary gallery still uses the existing compatibility conversion',async()=>{
        const blob=fixture(WEBP,'image/webp')
        const convert=new Blob(['synthetic converted data'],{type:'image/png'})
        const ctx={drawImage:vi.fn()}
        const canvas={getContext:vi.fn(()=>ctx),toBlob:vi.fn((cb:(blob:Blob)=>void)=>cb(convert)),width:0,height:0}
        vi.stubGlobal('document',{createElement:vi.fn(()=>canvas)})
        vi.stubGlobal('createImageBitmap',vi.fn(async()=>({width:12,height:12,close:vi.fn()})))
        const result=await prepareImageDownloadBlob(blob,'https://fixture.invalid/gallery/photo.webp')
        expect(result.blob).toBe(convert)
        expect(result.extension).toBe('png')
        expect(result.converted).toBe(true)
        expect(ctx.drawImage).toHaveBeenCalledOnce()
    })
})

it('explains the same 32 MiB exact relay limit without claiming old-engine conversion or Simplified Chinese in Traditional locale',()=>{
    const expected:Record<string,string>={
        zh:'原始文件超过 32 MiB 在线中转上限；未转换文件格式。',
        'zh-TW':'原始檔案超過 32 MiB 線上中繼上限；未轉換檔案格式。',
        en:'The original file exceeds the 32 MiB online relay limit. No format conversion was performed.',
        ja:'元ファイルがオンライン中継の上限（32 MiB）を超えています。形式は変換していません。',
        es:'El archivo original supera el límite de 32 MiB de la transferencia en línea. No se ha convertido el formato.',
        ru:'Исходный файл превышает лимит онлайн-прокси 32 МиБ. Преобразование формата не выполнялось.',
    }
    for(const [locale,message] of Object.entries(expected))expect(exactRasterLimitMessage(locale)).toBe(message)
})
