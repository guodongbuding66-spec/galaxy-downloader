"""Real local browser downloads for exact image layouts. Inputs are synthetic still images.
No remote media, user files, local device, or external network are needed.
"""
import argparse
import asyncio
import base64
import hashlib
import io
import json
import struct
import zipfile
import zlib
from pathlib import Path
from urllib.parse import urlsplit
from playwright.async_api import async_playwright, expect
from qa_evidence import capture, capture_failure

RGBA0=(0,0,0,0)
RED=(255,0,0,255)
GREEN=(0,255,0,255)
BLUE=(0,0,255,255)
WHITE=(255,255,255,255)
BLACK=(0,0,0,255)
TINY=[[RED,GREEN,RGBA0],[BLUE,BLACK,WHITE]]
WIDE=[[RED]*3+[GREEN]*3+[BLUE]*3 for _ in range(3)]
TALL=[[RED]*3 for _ in range(3)]+[[GREEN]*3 for _ in range(3)]+[[BLUE]*3 for _ in range(3)]
SOLID=[[GREEN]*3 for _ in range(2)]

LABELS={
    'en':('Convert images','Exact size · fit entire image','Exact size · crop to fill','Width (px)','Height (px)','Allow enlargement (may reduce sharpness)','Move up','Move down','Remove','Ready to save','Failed'),
    'zh':('转换图片','精确尺寸 · 完整适配','精确尺寸 · 裁切填满','宽度（px）','高度（px）','允许放大（可能降低清晰度）','上移','下移','移除','可保存','失败'),
    'zh-tw':('轉換圖片','精確尺寸 · 完整適配','精確尺寸 · 裁切填滿','寬度（px）','高度（px）','允許放大（可能降低清晰度）','上移','下移','移除','可儲存','失敗'),
    'ja':('変換する','正確なサイズ · 全体を収める','正確なサイズ · 切り抜いて埋める','幅（px）','高さ（px）','拡大を許可（鮮明さが低下する場合があります）','上へ','下へ','削除','保存可能','失敗'),
    'es':('Convertir imágenes','Tamaño exacto · ajustar la imagen entera','Tamaño exacto · recortar para llenar','Ancho (px)','Alto (px)','Permitir ampliación (puede reducir la nitidez)','Subir','Bajar','Quitar','Para guardar','Fallidas'),
    'ru':('Преобразовать','Точный размер · вписать целиком','Точный размер · заполнить с обрезкой','Ширина (пкс)','Высота (пкс)','Разрешить увеличение (резкость может снизиться)','Выше','Ниже','Удалить','Готово к сохранению','Ошибок'),
}

def png(rows):
    h,w=len(rows),len(rows[0])
    def chunk(kind,b):
        return struct.pack('>I',len(b))+kind+b+struct.pack('>I',zlib.crc32(kind+b)&0xffffffff)
    raw=b''.join(b'\x00'+bytes(x for rgba in row for x in rgba) for row in rows)
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',w,h,8,6,0,0,0))+chunk(b'IDAT',zlib.compress(raw))+chunk(b'IEND',b'')

def fixture(name,rows):
    return {'name':name,'mimeType':'image/png','buffer':png(rows)}

def read_png(blob):
    # Independent small PNG decoder for the browser's 8-bit RGB/RGBA exports,
    # covering every scanline filter and checking CRC, dimensions and final length.
    assert blob.startswith(b'\x89PNG\r\n\x1a\n')
    p=8;compressed=[];wh=None
    while p<len(blob):
        n=struct.unpack_from('>I',blob,p)[0]
        kind=blob[p+4:p+8];data=blob[p+8:p+8+n]
        assert zlib.crc32(kind+data)&0xffffffff==struct.unpack_from('>I',blob,p+8+n)[0]
        p+=n+12
        if kind==b'IHDR':
            w,h,depth,color,compression,filt,interlace=struct.unpack('>IIBBBBB',data)
            assert depth==8 and color in [2,6] and compression==filt==interlace==0
            wh=w,h;color_channels=3 if color==2 else 4
        if kind==b'IDAT': compressed.append(data)
        if kind==b'IEND':break
    assert p==len(blob) and wh
    w,h=wh;bpp=color_channels;stride=w*bpp
    raw=zlib.decompress(b''.join(compressed));assert len(raw)==h*(stride+1)
    rows=[];prev=bytearray(stride)
    def paeth(a,b,c):
        prediction=a+b-c
        pa,pb,pc=abs(prediction-a),abs(prediction-b),abs(prediction-c)
        return a if pa<=pb and pa<=pc else b if pb<=pc else c
    for y in range(h):
        i=y*(stride+1);f=raw[i];cur=bytearray(raw[i+1:i+1+stride]);assert f in range(5)
        for x in range(stride):
            a=cur[x-bpp] if x>=bpp else 0;b=prev[x];c=prev[x-bpp] if x>=bpp else 0
            q=[0,a,b,(a+b)//2,paeth(a,b,c)][f]
            cur[x]=(cur[x]+q)&255
        rows.append([tuple(cur[x:x+bpp]) if bpp==4 else tuple(cur[x:x+bpp])+(255,) for x in range(0,stride,bpp)])
        prev=cur
    return rows

def read_bmp(blob):
    assert blob[:2]==b'BM'
    length,offset=struct.unpack_from('<IxxxxI',blob,2)
    header,w,h=struct.unpack_from('<Iii',blob,14)
    planes,bpp,compression=struct.unpack_from('<HHI',blob,26)
    assert length==len(blob) and offset==54 and header==40 and h>0 and planes==1 and bpp==24 and compression==0
    stride=(w*3+3)//4*4
    assert len(blob)==offset+stride*h
    return [[(*blob[offset+(h-1-y)*stride+x*3:offset+(h-1-y)*stride+x*3+3][::-1],255) for x in range(w)] for y in range(h)]

def centered(rows,w,h,background=RGBA0):
    sw,sh=len(rows[0]),len(rows)
    out=[[background]*w for _ in range(h)]
    dx,dy=(w-sw)//2,(h-sh)//2
    assert sw<=w and sh<=h
    for y,row in enumerate(rows):
        for x,pix in enumerate(row):
            out[dy+y][dx+x]=pix if pix[3] else background
    return out

async def run(origin,chromium):
    async with async_playwright() as pw:
        browser=await pw.chromium.launch(**({'executable_path':chromium} if chromium else {}),args=[
            '--disable-dev-shm-usage','--disable-background-networking','--disable-component-update',
            '--disable-sync','--disable-domain-reliability','--no-proxy-server',
            '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1',
        ])
        async def context_for(locale,width):
            context=await browser.new_context(viewport={'width':width,'height':844},service_workers='block',accept_downloads=True,has_touch=width<500)
            uploads=[]; errors=[]; disallowed=[]
            async def route(r):
                req=r.request
                if req.method not in ('GET','HEAD'):uploads.append(req.url)
                if req.url.startswith(('blob:','data:')):
                    await r.continue_()
                elif not req.url.startswith(origin+'/'):
                    if 'fixture.invalid' in req.url:disallowed.append(req.url)
                    await r.abort()
                elif urlsplit(req.url).path.startswith('/api/') or req.resource_type=='media':
                    await r.abort()
                else:await r.continue_()
            await context.route('**/*',route)
            page=await context.new_page()
            page.on('pageerror',lambda e:errors.append(str(e)))
            await page.goto(origin+'/'+locale+'/image-converter',wait_until='domcontentloaded')
            await expect(page.locator('input[type=file]')).to_be_enabled()
            return context,page,uploads,errors,disallowed
        download_index=0
        async def save(page,name,keyboard=False):
            nonlocal download_index
            link=page.locator('main a[download="'+name+'"]')
            await expect(link).to_be_visible()
            await expect(link).to_have_attribute('aria-disabled','false')
            expected=await link.evaluate("""async e=>{const r=await fetch(e.href);
                const b=await r.arrayBuffer();return {length:b.byteLength,sha:Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',b)),v=>v.toString(16).padStart(2,'0')).join('')}}""")
            async with page.expect_download(timeout=30000) as ev:
                if keyboard:
                    await link.focus();await link.press('Enter')
                else:await link.click()
            f=await ev.value
            assert f.suggested_filename==name,(name,f.suggested_filename)
            body=Path(await f.path()).read_bytes()
            assert len(body)==expected['length'] and hashlib.sha256(body).hexdigest()==expected['sha']
            download_index+=1
            await capture(page,'image-layout-downloads',f'download-{download_index:02d}',checks={'actualDownload':True,'filename':name,'bytes':len(body),'sha256':hashlib.sha256(body).hexdigest(),'keyboard':keyboard,'matchesBrowserBlob':True})
            return body
        async def actual_pixels(page,body,mime):
            return await page.evaluate("""async ([b64,mime])=>{
                const image=await createImageBitmap(new Blob([Uint8Array.from(atob(b64),x=>x.charCodeAt(0))],{type:mime}));
                const c=document.createElement('canvas');c.width=image.width;c.height=image.height;
                const x=c.getContext('2d');x.drawImage(image,0,0);image.close();
                return {width:c.width,height:c.height,corner:Array.from(x.getImageData(0,0,1,1).data)}
            }""",[base64.b64encode(body).decode(),mime])
        try:
            context,page,uploads,errors,disallowed=await context_for('en',1280)
            count=0
            try:
                inp=page.locator('input[type=file]');fmt=page.get_by_role('combobox')
                start=page.get_by_role('button',name='Convert images',exact=True)
                width=page.locator('#image-target-width');height=page.locator('#image-target-height')
                up=page.locator('#image-allow-upscale')
                ready=page.get_by_role('status').filter(has_text='Ready to save:')
                names=page.locator('[data-image-queue-name]')
                async def fit(mode,w,h,allow=False):
                    await page.locator('input[name=image-resize-mode][value="'+mode+'"]').check()
                    await width.fill(str(w));await height.fill(str(h))
                    if allow:await up.check()
                    else:await up.uncheck()
                async def done(ok,bad):
                    await expect(ready).to_contain_text(f'Ready to save: {ok} · Failed: {bad}',timeout=30000)
                    await expect(start).to_be_enabled(timeout=30000)
                async def drop(files=None,link=False):
                    values=[[f['name'],base64.b64encode(f['buffer']).decode()] for f in (files or [])]
                    result=await page.locator('[data-image-file-drop]').evaluate("""(node,[fs,link])=>{
                        const dt=new DataTransfer();
                        for(const [name,b] of fs) dt.items.add(new File([Uint8Array.from(atob(b),c=>c.charCodeAt(0))],name,{type:'image/png'}));
                        if(link)dt.setData('text/uri-list','https://fixture.invalid/test.png');
                        const event=new DragEvent('drop',{bubbles:true,cancelable:true,dataTransfer:dt});
                        node.dispatchEvent(event);return event.defaultPrevented;
                    }""",[values,link])
                    assert result
                # Picker replacement and synthetic DataTransfer.files addition. Native keyboard reorders and removes.
                await inp.set_input_files([fixture('same.png',WIDE),fixture('tall.png',TALL)])
                await drop([fixture('same.jpg',SOLID)])
                await expect(names).to_have_text(['same.png','tall.png','same.jpg'])
                for index in [3,2]:
                    button=page.get_by_role('button',name=f'Move up · {index}. same.jpg',exact=True)
                    await button.focus();await button.press('Enter')
                await expect(names).to_have_text(['same.jpg','same.png','tall.png'])
                down=page.get_by_role('button',name='Move down · 1. same.jpg',exact=True)
                await down.focus();await down.press('Space')
                await expect(names).to_have_text(['same.png','same.jpg','tall.png'])
                move=page.get_by_role('button',name='Move up · 2. same.jpg',exact=True)
                await move.focus();await move.press('Enter')
                await page.get_by_role('button',name='Remove · 3. tall.png',exact=True).focus()
                await page.keyboard.press('Enter')
                await expect(names).to_have_text(['same.jpg','same.png'])
                await expect(page.get_by_role('button',name='Move up · 1. same.jpg',exact=True)).to_be_disabled()
                await expect(page.get_by_role('button',name='Move down · 2. same.png',exact=True)).to_be_disabled()
                await drop(link=True)
                await expect(page.get_by_role('alert')).to_have_text('Drop local image files, not links or folders.')
                await drop([fixture(f'extra{i}.png',TINY) for i in range(7)])
                await expect(page.get_by_role('alert')).to_contain_text('existing list is unchanged')
                await expect(names).to_have_text(['same.jpg','same.png'])
                await fit('contain',7,5)
                assert not await up.is_checked()
                # First smaller source must stay exactly 3×2 pixels inside 7×5, not be enlarged.
                await start.click();await done(2,0)
                first=await save(page,'same.png',True);count+=1
                assert read_png(first)==centered(SOLID,7,5)
                second=await save(page,'same (2).png');count+=1
                assert len(read_png(second))==5 and len(read_png(second)[0])==7
                zbytes=await save(page,'galaxy-images.zip');count+=1
                with zipfile.ZipFile(io.BytesIO(zbytes)) as z:
                    assert z.namelist()==['same.png','same (2).png']
                    assert z.read('same.png')==first and z.read('same (2).png')==second and z.testzip() is None
                # Rejected drop preserves existing output; valid remove invalidates every prior URL.
                prior=await page.locator('a[download="same.png"]').get_attribute('href')
                await drop(link=True);await expect(page.locator('a[download="same.png"]')).to_have_attribute('href',prior)
                await page.get_by_role('button',name='Remove · 2. same.png',exact=True).click()
                await expect(page.locator('main a[download]')).to_have_count(0)
                assert await page.evaluate('async u=>{try{await fetch(u);return false}catch{return true}}',prior)
                # Exact opaque and transparent borders; PNG/BMP compare every output pixel independently.
                await inp.set_input_files([fixture('tiny.png',TINY)])
                await fit('contain',8,7)
                for output,extension in [('image/png','png'),('image/bmp','bmp'),('image/webp','webp'),('image/jpeg','jpg')]:
                    await fmt.select_option(output);await start.click();await done(1,0)
                    body=await save(page,'tiny.'+extension);count+=1
                    if output=='image/png':assert read_png(body)==centered(TINY,8,7)
                    elif output=='image/bmp':assert read_bmp(body)==centered(TINY,8,7,WHITE)
                    else:
                        actual=await actual_pixels(page,body,output)
                        assert (actual['width'],actual['height'])==(8,7),actual
                        if output=='image/webp':assert actual['corner'][-1]==0,actual
                        else:assert min(actual['corner'][:3])>=235 and actual['corner'][-1]==255,actual
                # True centered crop (both horizontal and vertical) includes only the central green pixels.
                await fmt.select_option('image/png')
                await inp.set_input_files([fixture('wide.png',WIDE),fixture('tall.png',TALL),fixture('small.png',SOLID)])
                await fit('cover',3,3)
                await start.click();await done(2,1)
                await expect(page.get_by_text('small.png · Too small to fill without enlargement. Choose fit entire image or allow enlargement.',exact=True)).to_be_visible()
                for file in ('wide.png','tall.png'):
                    assert read_png(await save(page,file))==[[GREEN]*3 for _ in range(3)];count+=1
                await inp.set_input_files([fixture('small.png',SOLID)])
                await fit('cover',6,4,True);await start.click();await done(1,0)
                assert read_png(await save(page,'small.png'))==[[GREEN]*6 for _ in range(4)];count+=1
                # Bound both target fields, including output pixel-product overflow.
                for w,h in [('0','4'),('1.5','4'),('4',''),('8193','1'),('4000','4001'),('8192','8192')]:
                    await fit('contain',w,h)
                    await expect(start).to_be_disabled()
                    await expect(page.locator('main a[download]')).to_have_count(0)
                # Input validation remains mandatory even when shrinking to 1 pixel.
                invalid=fixture('bad.png',TINY);invalid['buffer']=invalid['buffer'][:-1]
                await inp.set_input_files([invalid,fixture('good.png',SOLID)])
                await fit('contain',1,1);await start.click();await done(1,1)
                good=await save(page,'good.png');count+=1
                assert read_png(good)==[[GREEN]]
                # Hold the second encoding deterministically; no queue edits while busy.
                await inp.set_input_files([fixture('one.png',SOLID),fixture('two.png',SOLID)])
                await fit('contain',5,5)
                await page.evaluate("""()=>{
                    window.__exactEncodingCalls=0;
                    const original=HTMLCanvasElement.prototype.toBlob;
                    window.__exactOriginal=original;
                    HTMLCanvasElement.prototype.toBlob=function(...args){
                        if(++window.__exactEncodingCalls===2){window.__exactRelease=()=>original.apply(this,args);return;}
                        return original.apply(this,args);
                    }
                }""")
                await start.click()
                # Poll through Playwright's evaluation bridge rather than
                # evaluating a string predicate inside the page's strict CSP.
                for _ in range(200):
                    if await page.evaluate('()=>window.__exactEncodingCalls===2'):break
                    await asyncio.sleep(.05)
                else:raise AssertionError('second encoding did not enter deterministic gate')
                await expect(page.locator('main a[download]')).to_have_count(1)
                for b in await page.locator('[data-image-queue-row] button').all():await expect(b).to_be_disabled()
                await expect(inp).to_be_disabled();await expect(width).to_be_disabled()
                await page.get_by_role('button',name='Stop',exact=True).click()
                await page.evaluate('()=>{HTMLCanvasElement.prototype.toBlob=window.__exactOriginal;window.__exactRelease()}')
                await expect(page.get_by_role('status').filter(has_text='Stopped')).to_contain_text('Ready to save: 1')
                assert read_png(await save(page,'one.png'))==centered(SOLID,5,5);count+=1
                await expect(start).to_be_enabled()
                await fit('contain',4,3)
                await start.click();await done(2,0)
                with zipfile.ZipFile(io.BytesIO(await save(page,'galaxy-images.zip'))) as z:
                    assert z.namelist()==['one.png','two.png']
                    assert all(read_png(z.read(name))==centered(SOLID,4,3) for name in z.namelist())
                count+=1
                assert not uploads and not errors and not disallowed,(uploads,errors,disallowed)
                assert await page.evaluate('document.documentElement.scrollWidth<=innerWidth')
                print(json.dumps({'desktopDownloads':count,'queueOrder':'keyboard arrows/buttons, remove, rejected drop preserves queue and output, valid edit revokes','exactPixels':'contain PNG/BMP, white JPEG, transparent WebP, center crops and opt-in enlargement','limits':True,'cancelRetry':True,'externalFixtureRequests':len(disallowed),'pageErrors':errors},ensure_ascii=False),flush=True)
                await capture(page,'image-layout','desktop-downloads',checks={'desktopDownloads':count,'actualPixelChecks':True,'cancelRetry':True,'uploads':len(uploads),'pageErrors':len(errors)})
            except Exception as error:
                await capture_failure(page,'image-layout','desktop-downloads',error)
                raise
            finally:await context.close()
            for locale,labels in LABELS.items():
                context,page,uploads,errors,disallowed=await context_for(locale,320)
                start,contain,cover,wlabel,hlabel,allow,moveup,movedown,remove,ok,failed=labels
                try:
                    await page.locator('input[type=file]').set_input_files([fixture('tiny.png',TINY),fixture('other.png',SOLID)])
                    await expect(page.get_by_role('button',name=moveup+' · 1. tiny.png',exact=True)).to_be_disabled()
                    await expect(page.get_by_role('button',name=movedown+' · 1. tiny.png',exact=True)).to_be_enabled()
                    await page.get_by_role('button',name=remove+' · 2. other.png',exact=True).click()
                    await page.get_by_role('radio',name=contain,exact=True).check()
                    await expect(page.get_by_role('radio',name=cover,exact=True)).to_be_visible()
                    await page.get_by_role('textbox',name=wlabel,exact=True).fill('8')
                    await page.get_by_role('textbox',name=hlabel,exact=True).fill('7')
                    await expect(page.get_by_role('checkbox',name=allow,exact=True)).not_to_be_checked()
                    await page.get_by_role('button',name=start,exact=True).click()
                    await expect(page.get_by_role('status').filter(has_text=ok+': 1 · '+failed+': 0')).to_be_visible()
                    saved=await save(page,'tiny.png')
                    assert read_png(saved)==centered(TINY,8,7)
                    assert await page.evaluate('document.documentElement.scrollWidth<=innerWidth') and not uploads and not errors and not disallowed
                    print(json.dumps({'locale':locale,'width':320,'pixelSha256':hashlib.sha256(saved).hexdigest(),'actualDownload':True,'pageErrors':errors,'uploads':len(uploads)},ensure_ascii=False),flush=True)
                    await capture(page,'image-layout',locale+'-320',checks={'actualDownload':True,'pixelSha256':hashlib.sha256(saved).hexdigest(),'uploads':len(uploads),'pageErrors':len(errors)})
                except Exception as error:
                    await capture_failure(page,'image-layout',locale+'-320',error)
                    raise
                finally:await context.close()
        finally:await browser.close()

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--origin',required=True)
    parser.add_argument('--chromium')
    args=parser.parse_args();u=urlsplit(args.origin)
    if u.scheme not in ('http','https') or u.hostname not in ('127.0.0.1','localhost','::1') or u.path not in ('','/') or u.query or u.fragment or u.username or u.password:
        parser.error('Local loopback build required')
    asyncio.run(run(args.origin.rstrip('/'),args.chromium))
