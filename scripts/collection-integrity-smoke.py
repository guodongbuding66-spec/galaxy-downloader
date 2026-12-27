"""Real loopback collection -> downloaded ZIP -> offline directory verification.
Uses only generated PNG and text, blocks external requests, checks all member bytes.
"""
import argparse
import asyncio
import hashlib
import json
import os
from pathlib import Path
import random
import struct
import shutil
import subprocess
import tempfile
from urllib.parse import parse_qs, urlsplit
import zipfile
import zlib

from playwright.async_api import async_playwright, expect


LABELS = [
    ('en','Batch captions & media collection','Collect','Export ZIP','Archive integrity','All listed files match.','Finished with discrepancies.','Invalid integrity manifest or folder selection.','Verification stopped; remaining files are not verified.'),
    ('zh','批量文案与图文采集','开始采集','整套 ZIP 归档','归档完整性校验','清单中所有文件均匹配。','校验完毕，发现差异。','完整性清单或文件夹选择无效。','校验已停止；其余文件未经校验。'),
    ('zh-tw','批次擷取文案與媒體','開始擷取','匯出 ZIP','封存完整性驗證','清單中的所有檔案均相符。','驗證完成，發現差異。','完整性清單或資料夾選擇無效。','驗證已停止；其餘檔案尚未驗證。'),
    ('ja','キャプションとメディアの一括収集','収集開始','ZIP で書き出す','アーカイブの整合性','記載されたすべてのファイルが一致しました。','検証が完了しました。不一致があります。','整合性マニフェストまたはフォルダー選択が無効です。','検証を停止しました。残りのファイルは未検証です。'),
    ('es','Recopilación de textos y archivos por lotes','Recopilar','Exportar ZIP','Integridad del archivo','Coinciden todos los archivos enumerados.','Finalizó con discrepancias.','Manifiesto de integridad o selección de carpeta no válidos.','Verificación detenida; los demás archivos no se han verificado.'),
    ('ru','Пакетный сбор текстов и медиафайлов','Начать сбор','Экспорт ZIP','Целостность архива','Все файлы из списка совпадают.','Проверка завершилась с расхождениями.','Недействительный манифест целостности или выбор папки.','Проверка остановлена; остальные файлы не проверены.'),
]


def make_png(large=False):
    width,height=(512,1024) if large else (2,2)
    rng=random.Random(2206)
    raw=b''.join(b'\x00'+rng.randbytes(width*3) for _ in range(height))
    def chunk(kind,data):
        return struct.pack('>I',len(data))+kind+data+struct.pack('>I',zlib.crc32(kind+data))
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>2I5B',width,height,8,2,0,0,0))+chunk(b'IDAT',zlib.compress(raw,1))+chunk(b'IEND',b'')


def inspect_archive(archive,expected_image):
    manifest=json.loads(archive.read('integrity.json'))
    assert manifest['schema']=='galaxy-archive-integrity-v1'
    assert manifest['algorithm']=='SHA-256' and manifest['scope']=='listed-files-only' and manifest['zipContainerExcluded'] is True
    assert manifest['excluded']==['integrity.json','SHA256SUMS']
    files={f['path']:f for f in manifest['files']}
    actual={i.filename for i in archive.infolist() if not i.is_dir()}-set(manifest['excluded'])
    assert len(manifest['files'])==len(files) and set(files)==actual, (set(files),actual)
    assert '001/image-001.png' in files and '001/image-002.png' not in files
    report=json.loads(archive.read('archive-report.json'))
    assert report['savedAssets']==1 and len(report['failures'])==1,report
    assert archive.read('001/image-001.png')==expected_image
    expected_sums=''
    for name in sorted(files):
        f=files[name]
        body=archive.read(name)
        assert f['bytes']==len(body) and f['sha256']==hashlib.sha256(body).hexdigest(),name
        expected_sums+=f['sha256']+' *'+name+'\n'
    assert archive.read('SHA256SUMS').decode()==expected_sums
    return manifest


async def run(origin,chromium,locales):
    async with async_playwright() as pw:
        browser=await pw.chromium.launch(executable_path=chromium,args=['--disable-dev-shm-usage'])
        try:
            for lang,heading,collect,export,title,match,discrepancies,invalid,stopped in LABELS:
                if lang not in locales: continue
                width=1280 if lang=='en' else 320
                png=make_png(lang=='en')
                post='https://fixture.invalid/doc'
                image='https://fixture.invalid/proof.png'
                missing='https://fixture.invalid/missing.png'
                context=await browser.new_context(viewport={'width':width,'height':844},service_workers='block',accept_downloads=True)
                errors=[]
                async def route(r):
                    u=urlsplit(r.request.url)
                    if not r.request.url.startswith(origin+'/'):
                        await r.abort()
                    elif u.path=='/api/web-document':
                        assert parse_qs(u.query)['url'][0]==post
                        await r.fulfill(json={'success':True,'data':{'platform':'generic','kind':'image','url':post,'title':'Synthetic integrity <fixture>','textContent':'真实 UTF-8 café & <literal>','images':[image,missing]}})
                    elif u.path=='/api/proxy-image':
                        src=parse_qs(u.query)['url'][0]
                        assert src in (image,missing)
                        await r.fulfill(status=200,content_type='image/png',body=png if src==image else png[:20])
                    elif u.path.startswith('/api/') or r.request.resource_type=='media':
                        await r.abort()
                    else:
                        await r.continue_()
                await context.route('**/*',route)
                page=await context.new_page();page.on('pageerror',lambda err:errors.append(str(err)))
                await page.goto(origin+'/'+lang,wait_until='domcontentloaded')
                await page.get_by_text(heading,exact=True).click()
                await page.locator('#collection-links').fill(post)
                await page.get_by_role('button',name=collect,exact=True).click()
                async with page.expect_download(timeout=40000) as event:
                    await page.get_by_role('button',name=export,exact=True).click(timeout=35000)
                dl=await event.value
                assert dl.suggested_filename=='galaxy-collection.zip'
                with tempfile.TemporaryDirectory() as folder:
                    with zipfile.ZipFile(await dl.path()) as archive:
                        manifest=inspect_archive(archive,png)
                        for name in archive.namelist():
                            assert not name.startswith('/') and '..' not in name.split('/')
                        archive.extractall(folder)
                    await context.close()
                    if shutil.which('sha256sum'):
                        cli=subprocess.run(['sha256sum','-c','SHA256SUMS'],cwd=folder,capture_output=True,text=True,env={**os.environ,'LC_ALL':'C'})
                        assert cli.returncode==0,cli.stdout+cli.stderr
                    offline=await browser.new_context(viewport={'width':width,'height':844},offline=True,service_workers='block')
                    requests=[]
                    offline.on('request',lambda req:requests.append(req.url) if req.url.startswith(('http:','https:')) else None)
                    reader=await offline.new_page();reader.on('pageerror',lambda err:errors.append(str(err)))
                    root=Path(folder)
                    await reader.goto((root/'index.html').as_uri())
                    await reader.get_by_role('link',name=title,exact=True).click()
                    await expect(reader.locator('#integrity-tool')).to_be_visible()
                    await expect(reader.get_by_role('heading',level=1,name=title)).to_be_visible()
                    # The offline command fallback needs rendered glyphs, not
                    # only textContent (a missing generic font can yield 0px).
                    code=reader.locator('code')
                    await expect(code).to_be_visible()
                    await expect(code).to_contain_text('sha256sum -c SHA256SUMS')
                    await expect(code).to_contain_text('shasum -a 256 -c SHA256SUMS')
                    assert await code.evaluate("e=>{const r=e.getBoundingClientRect();return r.width>0&&r.height>0}")
                    assert await reader.evaluate('document.documentElement.scrollWidth<=innerWidth')
                    inp=reader.locator('#integrity-folder')
                    run_button=reader.locator('#integrity-start')
                    status=reader.locator('#integrity-status')
                    async def choose():
                        await inp.set_input_files(folder)
                        await expect(run_button).to_be_enabled()
                        assert await inp.evaluate('(el)=>el.value')==''
                        await expect(reader.locator('#integrity-selection')).to_contain_text(Path(folder).name)
                    await choose()
                    await run_button.click()
                    await expect(status.filter(has_text=match)).to_be_visible(timeout=45000)
                    total=len(manifest['files'])
                    await expect(reader.locator('#count-Match')).to_have_text(str(total))
                    for k in ('Missing','Size','Hash','ReadError','Unlisted'):
                        await expect(reader.locator('#count-'+k)).to_have_text('0')
                    if lang=='en':
                        # Stop a known in-flight local chunk, then restore/re-run.
                        await choose()
                        await reader.evaluate("""()=>{window.originalChunkRead=Blob.prototype.arrayBuffer;Blob.prototype.arrayBuffer=function(){const blob=this;if(window.releaseIntegrityChunk)return window.originalChunkRead.call(blob);return new Promise((resolve,reject)=>{document.documentElement.dataset.fixtureIntegrityChunkHeld="true";window.releaseIntegrityChunk=()=>window.originalChunkRead.call(blob).then(resolve,reject)})}}""")
                        await run_button.click()
                        await expect(reader.locator('html')).to_have_attribute('data-fixture-integrity-chunk-held','true')
                        await reader.locator('#integrity-stop').click()
                        await reader.evaluate('()=>window.releaseIntegrityChunk()')
                        await expect(status.filter(has_text=stopped)).to_be_visible(timeout=10000)
                        await expect(run_button).to_be_enabled()
                        await reader.evaluate('()=>{Blob.prototype.arrayBuffer=window.originalChunkRead}')
                    # Corrupt one file without changing length, truncate one, remove one.
                    pic=root/'001/image-001.png'
                    body=bytearray(pic.read_bytes());body[len(body)//2]^=1;pic.write_bytes(body)
                    csv=root/'collection.csv';csv.write_bytes(csv.read_bytes()[:-1])
                    (root/'001/caption.md').unlink()
                    (root/'extra-<fixture>.txt').write_text('not covered',encoding='utf-8')
                    if shutil.which('sha256sum'):
                        cli=subprocess.run(['sha256sum','-c','SHA256SUMS'],cwd=folder,capture_output=True,text=True,env={**os.environ,'LC_ALL':'C'})
                        assert cli.returncode!=0 and '001/image-001.png: FAILED' in cli.stdout,cli.stdout+cli.stderr
                    await choose();await run_button.click()
                    await expect(status.filter(has_text=discrepancies)).to_be_visible(timeout=45000)
                    await expect(reader.locator('#count-Match')).to_have_text(str(total-3))
                    for k in ('Missing','Size','Hash','Unlisted'): await expect(reader.locator('#count-'+k)).to_have_text('1')
                    await expect(reader.locator('#count-ReadError')).to_have_text('0')
                    await expect(reader.get_by_text('extra-<fixture>.txt',exact=False)).to_be_visible()
                    assert await reader.evaluate('document.documentElement.scrollWidth<=innerWidth')
                    if lang in ('en','zh'):
                        # Reject manifest traversal/invalid records without trying extra paths.
                        manifest['files'][0]['path']='../outside.txt'
                        (root/'integrity.json').write_text(json.dumps(manifest),encoding='utf-8')
                        await choose();await run_button.click()
                        await expect(status.filter(has_text=invalid)).to_be_visible()
                        await expect(reader.locator('#count-Match')).to_have_text('0')
                        assert await reader.locator('#integrity-log li').count()==0
                        (root/'integrity.json').unlink()
                        await choose();await run_button.click()
                        await expect(status.filter(has_text='integrity.json')).to_be_visible()
                        await expect(reader.locator('#count-Match')).to_have_text('0')
                        verifier=(root/'verify.html').read_text(encoding='utf-8')
                        probe=root/'probe.html'
                        probe.write_text(verifier.replace('</body>','<script>document.body.dataset.fixtureProbe="run"</script></body>'),encoding='utf-8')
                        await reader.goto(probe.as_uri())
                        await expect(reader.locator('#integrity-tool')).to_be_visible()
                        assert await reader.evaluate('document.body.dataset.fixtureProbe===undefined')
                        static=await browser.new_context(java_script_enabled=False,offline=True,viewport={'width':width,'height':844})
                        static_page=await static.new_page();await static_page.goto((root/'verify.html').as_uri())
                        await expect(static_page.locator('#integrity-tool')).to_be_hidden()
                        await expect(static_page.get_by_role('link',name='SHA256SUMS')).to_be_visible()
                        assert 'sha256sum -c SHA256SUMS' in await static_page.locator('body').inner_text()
                        await expect(static_page.locator('code')).to_be_visible()
                        assert await static_page.locator('code').evaluate("e=>{const r=e.getBoundingClientRect();return r.width>0&&r.height>0}")
                        await static.close()
                    assert not requests and not errors,(requests,errors)
                    print(json.dumps({'locale':lang,'width':width,'listedFiles':total,'imageBytes':len(png),'allListedSHA256':True,'missing':1,'sizeMismatch':1,'digestMismatch':1,'unlisted':1,'offlineHTTP':0,'overflow':0},ensure_ascii=False),flush=True)
                    await offline.close()
        finally:
            await browser.close()


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--origin',required=True);parser.add_argument('--chromium')
    parser.add_argument('--locales',default=','.join(l[0] for l in LABELS))
    args=parser.parse_args()
    parts=urlsplit(args.origin)
    if parts.hostname not in ('127.0.0.1','localhost','::1') or parts.scheme not in ('http','https') or parts.path not in ('','/') or parts.username or parts.password or parts.query or parts.fragment:
        parser.error('a local loopback origin is required')
    asyncio.run(run(args.origin.rstrip('/'),args.chromium,set(args.locales.split(','))))
