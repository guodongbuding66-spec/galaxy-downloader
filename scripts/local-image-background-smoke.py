"""Actual local image conversion, matte control and byte-verified browser saves.
Only self-generated RGBA fixtures, no external media or uploads.
"""
import argparse
import base64
import asyncio
import hashlib
import io
import json
import struct
import zlib
import zipfile
from pathlib import Path
from urllib.parse import urlsplit

from playwright.async_api import async_playwright, expect
# Existing independent PNG/BMP decoders check full rows and file structure.
from importlib import import_module
helper = import_module('local-image-layout-smoke')
png, read_png, read_bmp = helper.png, helper.read_png, helper.read_bmp

LABELS={
'en': ('Convert images','Image background','Custom solid color','Hex color'),
'zh': ('转换图片','图片背景','自定义纯色','十六进制颜色'),
'zh-tw': ('轉換圖片','圖片背景','自訂純色','十六進位色碼'),
'ja': ('変換する','画像の背景','カスタム単色','16進カラー'),
'es': ('Convertir imágenes','Fondo de imagen','Color sólido personalizado','Color hexadecimal'),
'ru': ('Преобразовать','Фон изображения','Свой сплошной цвет','Шестнадцатеричный цвет'),
}
RED=(255,0,0,255)
HALF=(255,255,255,128)
CLEAR=(0,0,0,0)
MATTE=(32,64,96,255)
WHITE=(255,255,255,255)
SAMPLE=[[RED]*16+[HALF]*16+[CLEAR]*16 for _ in range(24)]
INPUT=png(SAMPLE)
ORIENTED_ROWS=[[(255,0,0,255),(0,255,0,255),(0,0,255,255)],[(255,255,255,255),(0,0,0,255),(255,255,0,255)]]
def png_exif(orientation=6, endian='<', malformed=None):
    raw = png(ORIENTED_ROWS)
    tiff = struct.pack(endian+'2sHIHHHIH2sI', b'II' if endian=='<' else b'MM',42,8,1,274,3,1,orientation,b'\0\0',0)
    if malformed=='odd':
        tiff=tiff[:4]+struct.pack(endian+'I',9)+b'\0'+tiff[8:]
    elif malformed=='outside':
        tiff=tiff[:-4]+struct.pack(endian+'I',0xffffffff)
    elif malformed=='cycle':
        tiff=tiff[:-4]+struct.pack(endian+'I',8)
    chunk = struct.pack('>I',len(tiff))+b'eXIf'+tiff+struct.pack('>I',zlib.crc32(b'eXIf'+tiff)&0xffffffff)
    return raw[:33]+chunk+raw[33:]

def oriented_rows(orientation):
    rows=ORIENTED_ROWS
    if orientation==5: return [list(row) for row in zip(*rows)]
    if orientation==6: return [list(row) for row in zip(*rows[::-1])]
    if orientation==7: return [list(row) for row in zip(*(row[::-1] for row in rows[::-1]))]
    if orientation==8: return [list(row) for row in zip(*(row[::-1] for row in rows))]
    return rows


def expected(bottom):
    mid=tuple(round((255*128+bottom[i]*127)/255) for i in range(3))+(255,) if bottom[3] else HALF
    rows=[[bottom]*64 for _ in range(40)]
    for y in range(8,32):
        rows[y][8:56]=[RED]*16+[mid]*16+[bottom]*16
    return rows


async def run(args):
    origin=args.origin.rstrip('/')
    async with async_playwright() as p:
        launch={}
        if args.chromium: launch['executable_path']=args.chromium
        if args.browser=='chromium':
            launch['args']=['--no-proxy-server','--disable-background-networking','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1']
        browser=await getattr(p,args.browser).launch(**launch)
        print(json.dumps({'browser':args.browser,'version':browser.version}),flush=True)
        for lang,width in ([('en',1366),('zh',390)] if args.red else [('en',1366)]+[(locale,320) for locale in LABELS]):
            ctx=await browser.new_context(viewport={'width':width,'height':844},accept_downloads=True,service_workers='block')
            posts=[]; errors=[]; checks=[]; diagnostics={}
            async def route(r):
                q=r.request
                if q.method not in ('GET','HEAD'): posts.append(q.url);return await r.abort()
                if q.url.startswith(('blob:','data:')):return await r.continue_()
                if not q.url.startswith(origin+'/') or urlsplit(q.url).path.startswith('/api/') or q.resource_type=='media':return await r.abort()
                return await r.continue_()
            await ctx.route('**/*',route)
            page=await ctx.new_page();page.on('pageerror',lambda e:errors.append(str(e)))
            async def shot(name,anchor=None):
                if anchor: await anchor.scroll_into_view_if_needed()
                if args.screens:await page.screenshot(path=str(args.screens/f'{lang}-{width}-{name}.png'))
            async def save(name):
                link=page.locator(f'main a[download="{name}"]')
                await expect(link).to_have_attribute('aria-disabled','false',timeout=20000)
                browser_bytes=await link.evaluate("""async e=>{const b=await (await fetch(e.href)).arrayBuffer();return [b.byteLength,Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',b)),x=>x.toString(16).padStart(2,'0')).join('')]}""")
                async with page.expect_download(timeout=30000) as ev: await link.click()
                d=await ev.value
                assert d.suggested_filename==name
                b=Path(await d.path()).read_bytes()
                assert browser_bytes==[len(b),hashlib.sha256(b).hexdigest()]
                if args.screens and width==1366:
                    products=args.screens/'downloaded-files';products.mkdir(exist_ok=True)
                    (products/f'{len(checks)+1:02d}-{name}').write_bytes(b)
                checks.append({'download':name,'bytes':len(b),'sha256':browser_bytes[1]})
                return b
            try:
                await page.goto(origin+'/'+lang+'/image-converter',wait_until='domcontentloaded')
                picker=page.locator('input[type=file]');fmt=page.locator('main select').first
                convert=page.get_by_role('button',name=LABELS[lang][0],exact=True)
                await expect(picker).to_be_enabled(timeout=25000)
                await picker.set_input_files(dict(name='alpha.png',mimeType='image/png',buffer=INPUT))
                await page.locator('input[name=image-resize-mode][value=contain]').check()
                await page.locator('#image-target-width').fill('64');await page.locator('#image-target-height').fill('40')
                if args.red:
                    assert await page.get_by_role('group',name=LABELS[lang][1],exact=True).count()==0
                    await fmt.select_option('image/bmp');await convert.click()
                    bmp=await save('alpha.bmp'); assert read_bmp(bmp)==expected(WHITE)
                    await shot('red-white-only',page.locator('[download="alpha.bmp"]'))
                    await fmt.select_option('image/png');await convert.click()
                    body=await save('alpha.png');assert read_png(body)==expected(CLEAR)
                    await shot('red-transparent-only',page.locator('[download="alpha.png"]'))
                else:
                    bg=page.get_by_role('group',name=LABELS[lang][1],exact=True)
                    await expect(bg).to_be_visible()
                    custom=bg.locator('input[value=solid]')
                    await custom.focus();await page.keyboard.press('Space')
                    text=bg.get_by_label(LABELS[lang][3],exact=True)
                    await expect(text).to_be_visible()
                    await text.fill('#204060ff')
                    await expect(convert).to_be_disabled()
                    await expect(text).to_have_attribute('aria-invalid','true')
                    await shot('invalid-color',bg)
                    await text.fill('#12xx00')
                    await expect(convert).to_be_disabled()
                    await bg.locator('input[type=color]').fill('#204060')
                    await expect(text).to_have_value('#204060')
                    await expect(convert).to_be_enabled()
                    await shot('custom-controls',bg)
                    if width==1366:
                        # Capture native encoder capabilities for actionable cross-engine
                        # failures, not as a substitute for the actual conversion.
                        diagnostics['nativeEncoders']=await page.evaluate('''async () => {
                            const c=document.createElement('canvas');c.width=c.height=4;
                            return Object.fromEntries(await Promise.all(['image/png','image/jpeg','image/webp'].map(async type=>
                                [type,await new Promise(resolve=>c.toBlob(b=>resolve(b?.type || null),type,.92))]
                            )))
                        }''')
                        # All output codecs, actual bytes, transparent/matte/default.
                        for mime,ext in [('image/png','png'),('image/bmp','bmp'),('image/jpeg','jpg'),('image/webp','webp')]:
                            await fmt.select_option(mime)
                            await convert.click()
                            if mime!='image/bmp' and diagnostics['nativeEncoders'][mime]!=mime:
                                # Unsupported encoders must not produce a falsely named
                                # file. The full acceptance remains failed.
                                await expect(page.get_by_text('Output could not be saved in the requested format or exceeds the limit.',exact=False)).to_be_visible(timeout=15000)
                                assert await page.locator(f'[download="alpha.{ext}"]').count()==0
                                await shot('native-encoder-unavailable-'+ext,page.get_by_text('Output could not be saved in the requested format or exceeds the limit.',exact=False))
                                raise AssertionError(f'{args.browser} lacks a real {mime} encoder: {diagnostics["nativeEncoders"][mime]}')
                            body=await save('alpha.'+ext)
                            if ext in ['png','bmp']:
                                got=read_png(body) if ext=='png' else read_bmp(body)
                                assert all(abs(a-b)<=1 for ar,br in zip(got,expected(MATTE)) for ap,bp in zip(ar,br) for a,b in zip(ap,bp))
                            else:
                                # Lossy native output: measure center-of-block colors away
                                # from edges. JPEG/WebP are compared within tolerance.
                                samples=await page.locator(f'[download="alpha.{ext}"]').evaluate("""async e=>{
                                    const bitmap=await createImageBitmap(await (await fetch(e.href)).blob());
                                    const c=document.createElement('canvas');c.width=bitmap.width;c.height=bitmap.height;const ctx=c.getContext('2d');ctx.drawImage(bitmap,0,0);bitmap.close();
                                    return [c.width,c.height,...[[2,2],[16,20],[32,20],[48,20]].map(([x,y])=>Array.from(ctx.getImageData(x,y,1,1).data))]
                                }""")
                                assert samples[:2]==[64,40] and all(abs(a-b)<=9 for ap,bp in zip(samples[2:],[MATTE,RED,expected(MATTE)[20][32],MATTE]) for a,b in zip(ap,bp)),samples
                            await shot('custom-'+ext,page.locator(f'[download="alpha.{ext}"]'))
                        # Real ZIP and separately downloaded output exact bytes match.
                        await fmt.select_option('image/png')
                        await picker.set_input_files([dict(name=n,mimeType='image/png',buffer=INPUT) for n in ['alpha.png','second.png']])
                        await convert.click()
                        a=await save('alpha.png');second=await save('second.png');z=await save('galaxy-images.zip')
                        with zipfile.ZipFile(io.BytesIO(z)) as f:
                            assert f.testzip() is None and f.namelist()==['alpha.png','second.png']
                            assert f.read('alpha.png')==a and f.read('second.png')==second
                        await shot('zip',page.locator('[download="galaxy-images.zip"]'))
                        # Settings change must revoke stale downloads and restore defaults.
                        await bg.locator('input[value=default]').check()
                        assert await page.locator('main a[download]').count()==0
                        await picker.set_input_files(dict(name='alpha.png',mimeType='image/png',buffer=INPUT))
                        await convert.click();assert read_png(await save('alpha.png'))==expected(CLEAR)
                        await fmt.select_option('image/bmp');await convert.click();assert read_bmp(await save('alpha.bmp'))==expected(WHITE)
                        await shot('default-restored',page.locator('[download="alpha.bmp"]'))
                    else:
                        await convert.focus();await page.keyboard.press('Enter')
                        assert all(abs(a-b)<=1 for ar,br in zip(read_png(await save('alpha.png')),expected(MATTE)) for ap,bp in zip(ar,br) for a,b in zip(ap,bp))
                        await shot('mobile-saved',page.locator('[download="alpha.png"]'))
                if width==1366 or args.red:
                    await fmt.select_option('image/png')
                    await page.locator('input[name=image-resize-mode][value=long-edge]').check()
                    # Valid eXIf PNG should be accepted and match displayed axes/pixels.
                    # Log engine-native dimensions to distinguish a converter
                    # regression from a browser that ignores PNG EXIF orientation.
                    diagnostics['nativePngOrientation6']=await page.evaluate('''async data=>{
                        const image=new Image();image.src='data:image/png;base64,'+data;await image.decode();
                        return [image.naturalWidth,image.naturalHeight]
                    }''',base64.b64encode(png_exif()).decode())
                    await picker.set_input_files(dict(name='oriented.png',mimeType='image/png',buffer=png_exif()))
                    await convert.click()
                    if args.red:
                        await expect(page.locator('main').get_by_text('Cannot read this image.' if lang=='en' else '无法读取此图片。',exact=False)).to_be_visible(timeout=15000)
                        assert await page.locator('[download="oriented.png"]').count()==0
                        await shot('red-valid-exif-rejected',page.locator('main').get_by_text('Cannot read this image.' if lang=='en' else '无法读取此图片。',exact=False))
                    else:
                        oriented=await save('oriented.png')
                        got=read_png(oriented)
                        assert got==oriented_rows(6),f'PNG orientation 6: engine-native dimensions={diagnostics["nativePngOrientation6"]}, output={len(got[0])}×{len(got)}; expected rotated 2×3'
                        await shot('valid-exif-oriented',page.locator('[download="oriented.png"]'))
                    # Native orientation 6 in both little and big endian IFD.
                    if not args.red:
                        for n in [5,6,7,8]:
                            name=f'big-{n}.png'
                            await picker.set_input_files(dict(name=name,mimeType='image/png',buffer=png_exif(n,'>')))
                            await convert.click();assert read_png(await save(name))==oriented_rows(n)
                        # Duplicate chunks are malformed by the PNG specification.
                        rotated=png_exif(6);duplicate=rotated[:71]+rotated[33:]
                        await picker.set_input_files(dict(name='duplicate.png',mimeType='image/png',buffer=duplicate))
                        await convert.click()
                        await expect(page.locator('main').get_by_text('Cannot read this image.',exact=False)).to_be_visible(timeout=15000)
                        assert await page.locator('[download="duplicate.png"]').count()==0
                        await shot('duplicate-exif-rejected',page.locator('main').get_by_text('Cannot read this image.',exact=False))
                        for malformed in ('odd','outside','cycle'):
                            # Chromium accepts the malformed TIFF geometry and
                            # may apply the embedded tag anyway. Never trust an
                            # axis swap authorized only by such an invalid IFD.
                            name=malformed+'.png'
                            bad=png_exif(malformed=malformed)
                            dims=await page.evaluate('''async data=>{
                                const image=new Image();image.src='data:image/png;base64,'+data;
                                try {await image.decode();return [image.naturalWidth,image.naturalHeight]}
                                catch {return null}
                            }''',base64.b64encode(bad).decode())
                            diagnostics['malformed-'+malformed]=dims
                            await picker.set_input_files(dict(name=name,mimeType='image/png',buffer=bad))
                            await convert.click()
                            if dims==[2,3] or dims is None:
                                await expect(page.locator('main').get_by_text('Cannot read this image.',exact=False)).to_be_visible(timeout=15000)
                                assert await page.locator(f'[download="{name}"]').count()==0
                                await shot('exif-'+malformed+'-safe',page.locator('main').get_by_text('Cannot read this image.',exact=False))
                            else:
                                # Some decoders may safely ignore malformed metadata.
                                # Same-axis output is allowed ONLY if its pixels are the
                                # original raster, never a wrongly rotated image.
                                assert dims==[3,2],dims
                                link=page.locator(f'[download="{name}"]')
                                await expect(link).to_be_visible(timeout=15000)
                                body=await link.evaluate('''async e=>Array.from(new Uint8Array(await (await fetch(e.href)).arrayBuffer()))''')
                                assert read_png(bytes(body))==ORIENTED_ROWS
                                await shot('exif-'+malformed+'-safe',link)
                assert not posts and not errors and await page.evaluate('document.documentElement.scrollWidth<=innerWidth')
                report={'browser':args.browser,'browserVersion':browser.version,'locale':lang,'width':width,'actualDownloads':checks,'uploads':len(posts),'pageErrors':len(errors),'outcome':'PASS','diagnostics':diagnostics}
                if args.screens:(args.screens/f'{lang}-{width}.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
                print(json.dumps(report,ensure_ascii=False),flush=True)
            except Exception as e:
                if args.screens:
                    (args.screens/f'{lang}-{width}-failed.json').write_text(json.dumps({
                        'browser':args.browser,'browserVersion':browser.version,'locale':lang,'width':width,
                        'actualDownloads':checks,'uploads':len(posts),'pageErrors':errors,
                        'outcome':'FAIL','diagnostics':diagnostics,'error':str(e),
                    },ensure_ascii=False,indent=2)+'\n')
                    try: await page.screenshot(path=str(args.screens/f'{lang}-{width}-failed.png'),timeout=5000)
                    except Exception: pass  # retain the original failure
                raise
            finally:
                await ctx.close()
        await browser.close()


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--origin',required=True);p.add_argument('--browser',choices=('chromium','firefox','webkit'),default='chromium');p.add_argument('--chromium',help='Optional path to an existing Chromium build');p.add_argument('--screens',type=Path);p.add_argument('--red',action='store_true');args=p.parse_args()
    if args.chromium and args.browser!='chromium': p.error('--chromium requires --browser chromium')
    u=urlsplit(args.origin)
    if u.hostname not in ('127.0.0.1','localhost','::1') or u.scheme not in ('http','https') or u.username or u.password or u.path not in ('','/') or u.query or u.fragment:p.error('Loopback origin required')
    if args.screens:args.screens.mkdir(parents=True,exist_ok=True)
    asyncio.run(run(args))
