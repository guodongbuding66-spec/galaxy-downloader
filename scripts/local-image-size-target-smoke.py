"""JPEG/WebP optional maximum output bytes. Synthetic static images only.
Runs the real converter with actual native browser encodes/downloads, no external requests.
"""
import argparse
import asyncio
import base64
import hashlib
import io
import json
import random
import re
import struct
import zipfile
import zlib
from pathlib import Path
from urllib.parse import urlsplit

from playwright.async_api import async_playwright, expect

WIDTH, HEIGHT = 256, 192
LABELS = {
    'en': ('Convert images','Maximum file size per image (KiB)','Maximum encoding quality','Minimum acceptable quality (%)','Encoding quality used','Ready to save','Failed'),
    'zh': ('转换图片','每张最大文件体积（KiB）','最高编码质量','最低可接受质量（%）','实际编码质量','可保存','失败'),
    'zh-tw': ('轉換圖片','每張最大檔案大小（KiB）','最高編碼品質','最低可接受品質（%）','實際編碼品質','可儲存','失敗'),
    'ja': ('変換する','画像1枚あたりの最大ファイルサイズ（KiB）','最高エンコード品質','許容する最低品質（%）','使用したエンコード品質','保存可能','失敗'),
    'es': ('Convertir imágenes','Tamaño máximo de archivo por imagen (KiB)','Calidad máxima de codificación','Calidad mínima aceptable (%)','Calidad de codificación utilizada','Para guardar','Fallidas'),
    'ru': ('Преобразовать','Максимальный размер файла на изображение (КиБ)','Максимальное качество кодирования','Минимально допустимое качество (%)','Использованное качество кодирования','Готово к сохранению','Ошибок'),
}


def png(w,h,pixels):
    assert len(pixels)==w*h*3
    def chunk(kind,data):
        return struct.pack('>I',len(data))+kind+data+struct.pack('>I',zlib.crc32(kind+data)&0xffffffff)
    raw=b''.join(b'\x00'+pixels[i:i+w*3] for i in range(0,len(pixels),w*3))
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',w,h,8,2,0,0,0))+chunk(b'IDAT',zlib.compress(raw,1))+chunk(b'IEND',b'')


NOISE=png(WIDTH,HEIGHT,random.Random(71821).randbytes(WIDTH*HEIGHT*3))
TINY=png(4,4,bytes([40,100,160])*16)


def photo(name,body):
    return {'name':name,'mimeType':'image/png','buffer':body}


async def run(origin,chromium):
    async with async_playwright() as p:
        browser=await p.chromium.launch(**({'executable_path':chromium} if chromium else {}),args=[
            '--disable-dev-shm-usage','--disable-background-networking','--disable-component-update',
            '--disable-sync','--disable-domain-reliability','--no-proxy-server',
            '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1',
        ])
        async def open_page(locale,width):
            context=await browser.new_context(viewport={'width':width,'height':844},accept_downloads=True,service_workers='block',has_touch=width<500)
            external=[];uploads=[];errors=[]
            async def route(r):
                req=r.request
                if req.url.startswith(('blob:','data:')):await r.continue_();return
                if not req.url.startswith(origin+'/'):
                    external.append(req.url);await r.abort();return
                if req.method not in ('GET','HEAD'):
                    uploads.append(req.url);await r.abort();return
                if urlsplit(req.url).path.startswith('/api/') or req.resource_type=='media':
                    await r.abort();return
                await r.continue_()
            await context.route('**/*',route)
            page=await context.new_page();page.on('pageerror',lambda e:errors.append(str(e)))
            await page.goto(origin+'/'+locale+'/image-converter',wait_until='domcontentloaded')
            await expect(page.locator('input[type=file]')).to_be_enabled(timeout=25000)
            return context,page,external,uploads,errors
        async def save(page,filename):
            link=page.locator('main a[download="'+filename+'"]')
            await expect(link).to_have_attribute('aria-disabled','false',timeout=10000)
            blob=await link.evaluate("""async e=>{
                const r=await fetch(e.href), b=await r.arrayBuffer();return [b.byteLength,Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',b)),x=>x.toString(16).padStart(2,'0')).join('')]
            }""")
            async with page.expect_download(timeout=30000) as event: await link.click()
            dl=await event.value;assert dl.suggested_filename==filename
            body=Path(await dl.path()).read_bytes()
            assert blob==[len(body),hashlib.sha256(body).hexdigest()]
            return body
        async def pixels(page,body,mime):
            if mime=='image/jpeg':assert body.startswith(b'\xff\xd8\xff')
            if mime=='image/webp':assert body[:4]==b'RIFF' and body[8:12]==b'WEBP'
            if mime=='image/png':assert body.startswith(b'\x89PNG\r\n\x1a\n')
            return await page.evaluate("""async ([b64,mime])=>{
                const bitmap=await createImageBitmap(new Blob([Uint8Array.from(atob(b64),v=>v.charCodeAt(0))],{type:mime}));
                const size=[bitmap.width,bitmap.height];bitmap.close();return size;
            }""",[base64.b64encode(body).decode(),mime])
        async def set_quality(page,q):
            slider=page.locator('#image-quality')
            if q==100:await slider.press('End')
            elif q==1:await slider.press('Home')
            else:
                await slider.press('Home')
                for _ in range(q-1):await slider.press('ArrowRight')
            await expect(slider).to_have_value(str(q))
        try:
            ctx,page,external,uploads,errors=await open_page('en',1280)
            count=0; measured={}
            try:
                inp=page.locator('input[type=file]');fmt=page.get_by_role('combobox')
                target=page.locator('#image-size-target')
                floor=page.locator('#image-minimum-quality')
                start=page.get_by_role('button',name='Convert images',exact=True)
                status=page.get_by_role('status').filter(has_text='Ready to save:')
                async def done(ok,bad):
                    await expect(status).to_contain_text(f'Ready to save: {ok} · Failed: {bad}',timeout=30000)
                    await expect(start).to_be_enabled(timeout=30000)
                await page.evaluate("""()=>{
                    window.__sizeTrace=[];window.__sizeCalls=0;window.__holdSizeAt=0;
                    const raw=HTMLCanvasElement.prototype.toBlob;
                    HTMLCanvasElement.prototype.toBlob=function(callback,type,quality){
                        const call=++window.__sizeCalls,c=this;
                        const run=()=>raw.call(c,b=>{
                            window.__sizeTrace.push({call,type,quality:Math.round(quality*100),bytes:b?.size,width:c.width,height:c.height});
                            callback(b);
                        },type,quality)
                        if(call===window.__holdSizeAt){window.__releaseSize=run;return;}
                        run();
                    }
                }""")
                async def reset_trace():
                    await page.evaluate('()=>{window.__sizeTrace=[];window.__sizeCalls=0;window.__holdSizeAt=0;delete window.__releaseSize}')
                async def trace():
                    return await page.evaluate('()=>window.__sizeTrace')
                # The exact-size branch is exercised without any implicit resize.
                await page.locator('input[name=image-resize-mode][value=contain]').check()
                await page.locator('#image-target-width').fill(str(WIDTH))
                await page.locator('#image-target-height').fill(str(HEIGHT))
                for typ,ext in [('image/jpeg','jpg'),('image/webp','webp')]:
                    await inp.set_input_files([photo('noise.png',NOISE)])
                    await fmt.select_option(typ);await target.fill('')
                    # Measure the native encoder endpoints on the user path,
                    # instead of assuming a fixed target from another browser.
                    endpoints=[]
                    for quality in [100,20]:
                        await set_quality(page,quality);await reset_trace()
                        await start.click();await done(1,0)
                        body=await save(page,'noise.'+ext);count+=1
                        assert await pixels(page,body,typ)==[WIDTH,HEIGHT]
                        stats=await trace()
                        assert stats==[{'call':1,'type':typ,'quality':quality,'bytes':len(body),'width':WIDTH,'height':HEIGHT}],stats
                        endpoints.append(len(body))
                    high,low=endpoints
                    cap_kib=(high+low)//(2*1024);cap=cap_kib*1024
                    assert low<=cap<high,(typ,high,low,cap)
                    measured[typ]={'max100':high,'min20':low,'cap':cap,'cap_kib':cap_kib}
                    old=await page.locator('a[download="noise.'+ext+'"]').get_attribute('href')
                    await set_quality(page,100);await target.fill(str(cap_kib));await floor.fill('20')
                    assert await page.evaluate('async u=>{try{await fetch(u);return false}catch{return true}}',old)
                    await inp.set_input_files([photo('noise.png',NOISE),photo('second.png',NOISE)])
                    await reset_trace();await start.click();await done(2,0)
                    stats=await trace()
                    # A new maximum-quality probe starts each independent source.
                    starts=[i for i,s in enumerate(stats) if s['quality']==100]
                    assert len(starts)==2 and starts[0]==0,stats
                    trials=[stats[:starts[1]],stats[starts[1]:]]
                    records={}
                    for i,name in enumerate(['noise.'+ext,'second.'+ext]):
                        group=trials[i]
                        assert 2<=len(group)<=9 and len({s['quality'] for s in group})==len(group),group
                        assert all(s['type']==typ and 20<=s['quality']<=100 and (s['width'],s['height'])==(WIDTH,HEIGHT) for s in group),group
                        expected=max((s for s in group if s['bytes']<=cap),key=lambda s:s['quality'])
                        body=await save(page,name);count+=1
                        assert len(body)==expected['bytes'] and len(body)<=cap
                        assert await pixels(page,body,typ)==[WIDTH,HEIGHT]
                        row=page.locator('main li').filter(has=page.locator('a[download="'+name+'"]'))
                        await expect(row).to_contain_text('Encoding quality used: '+str(expected['quality'])+'%')
                        await expect(row).to_contain_text(f'{len(body):,} B')
                        records[name]=body
                    with zipfile.ZipFile(io.BytesIO(await save(page,'galaxy-images.zip'))) as z:
                        count+=1
                        assert z.namelist()==list(records)
                        assert z.testzip() is None and all(z.read(n)==records[n] for n in records)
                    measured[typ].update({'size':len(records['noise.'+ext]),'trials_per_file':[len(g) for g in trials]})
                # Mixed batch: floor=ceiling 100. Tiny passes, large noise must
                # report the unmet cap and must not publish a larger file.
                await fmt.select_option('image/jpeg')
                await page.locator('input[name=image-resize-mode][value=long-edge]').check()
                await inp.set_input_files([photo('tiny.png',TINY),photo('oversized.png',NOISE)])
                await target.fill('1');await floor.fill('100');await set_quality(page,100)
                await reset_trace();await start.click();await done(1,1)
                await expect(page.locator('main a[download]')).to_have_count(1)
                await expect(page.get_by_text('The size limit was not reached',exact=False)).to_be_visible()
                await expect(page.get_by_text('Smallest tested file',exact=False)).to_be_visible()
                stats=await trace();assert len(stats)==2 and all(s['quality']==100 for s in stats)
                tiny=await save(page,'tiny.jpg');count+=1
                assert len(tiny)<=1024 and await pixels(page,tiny,'image/jpeg')==[4,4]
                assert stats[1]['bytes']>1024
                # Invalid target or floor cannot launch any actionable task.
                for value in ['0','-2','1.5','49153','1e2','NaN']:
                    await target.fill(value);await expect(start).to_be_disabled()
                    await expect(page.locator('#image-target-error')).to_be_visible()
                await target.fill('2')
                for value in ['','0','101','1.5','NaN']:
                    await floor.fill(value);await expect(start).to_be_disabled()
                    await expect(page.locator('#image-target-quality-error')).to_be_visible()
                await floor.fill('70');await set_quality(page,20)
                await expect(start).to_be_disabled()
                # PNG ignores a retained invalid JPEG target/floor after
                # switching formats; the lossless format must not apply it.
                await fmt.select_option('image/png')
                await expect(target).to_have_count(0)
                await inp.set_input_files([photo('lossless.png',NOISE)])
                await start.click();await done(1,0)
                body=await save(page,'lossless.png');count+=1
                assert len(body)>2048 and await pixels(page,body,'image/png')==[WIDTH,HEIGHT]
                # Busy guard: first tiny passes in one encode. Noise is held at
                # the floor probe (third call); stop, let current encode return,
                # and verify it does not schedule a fourth or emit a result.
                await fmt.select_option('image/jpeg')
                await set_quality(page,100);await target.fill(str(measured['image/jpeg']['cap_kib']));await floor.fill('20')
                await inp.set_input_files([photo('tiny.png',TINY),photo('noise.png',NOISE)])
                await reset_trace();await page.evaluate('()=>{window.__holdSizeAt=3}')
                await start.click()
                for _ in range(200):
                    if await page.evaluate('()=>typeof window.__releaseSize==="function"'):break
                    await asyncio.sleep(.05)
                else:raise AssertionError('target encoding did not enter deterministic hold')
                await expect(page.locator('main a[download]')).to_have_count(1)
                await expect(start).to_be_disabled();await expect(target).to_be_disabled();await expect(floor).to_be_disabled()
                await expect(inp).to_be_disabled()
                # Synthetic duplicate-click attempt while disabled must not
                # spin a competing encoder; actual Stop below is user action.
                await start.evaluate('e=>{e.click();e.click()}')
                assert await page.evaluate('()=>window.__sizeCalls')==3
                await page.get_by_role('button',name='Stop',exact=True).click()
                await page.evaluate('()=>{window.__holdSizeAt=0;window.__releaseSize()}')
                await expect(page.get_by_role('status').filter(has_text='Stopped')).to_contain_text('Ready to save: 1')
                await expect(start).to_be_enabled()
                assert await page.evaluate('()=>window.__sizeCalls')==3
                body=await save(page,'tiny.jpg');count+=1
                assert await pixels(page,body,'image/jpeg')==[4,4]
                assert await page.locator('main a[download]').count()==1
                # Explicit retry without changing resolution succeeds and the
                # output ZIP is complete; stale output is replaced.
                await reset_trace();await start.click();await done(2,0)
                with zipfile.ZipFile(io.BytesIO(await save(page,'galaxy-images.zip'))) as z:
                    count+=1
                    assert z.namelist()==['tiny.jpg','noise.jpg']
                    cap=measured['image/jpeg']['cap']
                    assert all(len(z.read(n))<=cap for n in z.namelist())
                    assert await pixels(page,z.read('noise.jpg'),'image/jpeg')==[WIDTH,HEIGHT]
                assert await page.evaluate('document.documentElement.scrollWidth<=innerWidth')
                assert not uploads and not errors,(uploads,errors)
                assert not any('fixture.invalid' in url for url in external),external
                print(json.dumps({'desktopActualDownloads':count,'measuredEncoders':measured,'strictCaps':True,
                    'failedSizeHasNoSave':True,'dimensionUnchanged':True,'PNGUnaffected':True,'cancelNoFourthEncode':True,
                    'duplicateStartBlocked':True,'externalAttempts':external,'uploads':uploads,'pageErrors':errors}),flush=True)
            finally:await ctx.close()
            for locale,lab in LABELS.items():
                ctx,page,external,uploads,errors=await open_page(locale,320)
                start_label,target_label,max_label,floor_label,used_label,ok_label,failed_label=lab
                try:
                    await page.locator('input[type=file]').set_input_files([photo('tiny.png',TINY)])
                    await page.get_by_role('combobox').select_option('image/webp')
                    target=page.get_by_role('textbox',name=target_label,exact=True)
                    await target.fill('0')
                    await expect(page.get_by_role('button',name=start_label,exact=True)).to_be_disabled()
                    await target.fill('1')
                    await expect(page.get_by_role('slider',name=max_label,exact=True)).to_be_visible()
                    floor=page.get_by_role('textbox',name=floor_label,exact=True)
                    await expect(floor).to_have_value('60')
                    await page.get_by_role('button',name=start_label,exact=True).click()
                    await expect(page.get_by_role('status').filter(has_text=ok_label+': 1 · '+failed_label+': 0')).to_be_visible()
                    body=await save(page,'tiny.webp')
                    assert len(body)<=1024 and await pixels(page,body,'image/webp')==[4,4]
                    await expect(page.get_by_text(used_label,exact=False)).to_be_visible()
                    assert await page.evaluate('document.documentElement.scrollWidth<=innerWidth')
                    assert not uploads and not errors and not any('fixture.invalid' in u for u in external)
                    print(json.dumps({'locale':locale,'width':320,'bytes':len(body),'sha':hashlib.sha256(body).hexdigest(),
                        'externalAttempts':external,'uploads':uploads,'pageErrors':errors},ensure_ascii=False),flush=True)
                finally:await ctx.close()
        finally:await browser.close()


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--origin',required=True);parser.add_argument('--chromium')
    args=parser.parse_args();u=urlsplit(args.origin)
    if u.scheme not in ('http','https') or u.hostname not in ('127.0.0.1','localhost','::1') or u.path not in ('','/') or u.query or u.fragment or u.username or u.password:
        parser.error('Local loopback build required')
    asyncio.run(run(args.origin.rstrip('/'),args.chromium))
