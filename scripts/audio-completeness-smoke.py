"""Actual result UI audio extraction with owned digital-silence TS fixtures.
No original external media, metadata is a controlled synthetic response.
"""
import asyncio,argparse,json,hashlib,subprocess
from pathlib import Path
from urllib.parse import urlsplit,parse_qs
from playwright.async_api import async_playwright
source='https://fixture.example.invalid/share/owned-silence'
LABELS={
'en':('Extract Audio','The source did not return a complete media file. No output was saved.','Media access is restricted or could not be verified. No output was saved.','Retry'),
'zh':('提取音频','来源未返回完整的媒体文件，未保存成品。','媒体访问受限或无法验证，未保存成品。','重试'),
'zh-tw':('提取音訊','來源未傳回完整的媒體檔案，未儲存成品。','媒體存取受限或無法驗證，未儲存成品。','重試'),
'ja':('音声を抽出','完全なメディアファイルを取得できませんでした。ファイルは保存していません。','メディアへのアクセスが制限されているか確認できません。ファイルは保存していません。','再試行'),
'es':('Extraer audio','El origen no devolvió un archivo multimedia completo. No se guardó el resultado.','El acceso al medio está restringido o no se pudo verificar. No se guardó el resultado.','Reintentar'),
'ru':('Извлечь аудио','Источник не вернул полный медиафайл. Результат не сохранён.','Доступ к медиа ограничен или не подтверждён. Результат не сохранён.','Повторить попытку')
}

media='https://fixture.example.invalid/silence.ts'
def fixtures(root):
    subprocess.run(['ffmpeg','-nostdin','-v','error','-f','lavfi','-i','color=c=green:s=96x64:r=8','-f','lavfi','-i','anullsrc=r=16000:cl=mono','-t','4','-c:v','libx264','-g','8','-keyint_min','8','-sc_threshold','0','-pix_fmt','yuv420p','-c:a','aac','-f','segment','-segment_time','2','-reset_timestamps','0',str(root/'part%02d.ts')],check=True)
    part=(root/'part00.ts').read_bytes();full=part+(root/'part01.ts').read_bytes();return part,full
async def main(args):
    origin=urlsplit(args.origin)
    assert origin.scheme=='http' and origin.hostname in ('localhost','127.0.0.1') and not origin.path and not origin.query and not origin.fragment
    out=Path(args.evidence);out.mkdir(parents=True,exist_ok=True)
    part,full=fixtures(out)
    async with async_playwright() as p:
        browser=await p.chromium.launch(**({'executable_path':args.chromium} if args.chromium else {}),args=['--no-proxy-server','--disable-dev-shm-usage','--disable-background-networking','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1'])
        cases=[]
        for locale,case in [('en','full'),('en','complete-206'),('en','denied'),('en','multipart-200'),('en','multipart-206')]+[(loc,'partial') for loc in LABELS]:
            action,incomplete,restricted,retry=LABELS[locale]
            name=f'{locale}-{case}'
            ctx=await browser.new_context(viewport={'width':1366,'height':844},service_workers='block',accept_downloads=True);page=await ctx.new_page();saved=[];calls=[];errors=[];cores=[]
            page.on('download',lambda d:saved.append(d));page.on('pageerror',lambda e:errors.append(str(e)))
            async def route(r):
                req=r.request;u=urlsplit(req.url);q=parse_qs(u.query)
                h={'Access-Control-Allow-Origin':'*','Access-Control-Expose-Headers':'Content-Range,Content-Length','Cross-Origin-Resource-Policy':'cross-origin'}
                if u.path in ('/api/web-document','/api/local-parse','/api/parse'):
                    return await r.fulfill(json={'success':True,'data':{'title':'Owned silent audio probe','kind':'audio','noteType':'audio','url':source,'platform':'generic','videoAudioMode':'pure_music','downloadVideoUrl':media,'originDownloadVideoUrl':media,'mediaActions':{'video':'hide','audio':'extract-audio'}}},headers=h)
                target=q.get('url',[None])[0]
                if req.url==media or (u.path=='/api/download' and target in (media,source)):
                    calls.append(dict(method=req.method,range=req.headers.get('range'),url=req.url))
                    if case=='denied': return await r.fulfill(status=403,headers=h,body='Controlled denied source')
                    if case.startswith('multipart-'):
                        # A complete MIME envelope carrying only the first half of the
                        # owned TS is not a complete media file, despite outer length.
                        body=(b'--galaxy-fixture\r\nContent-Type: video/mp2t\r\nContent-Range: bytes 0-'+str(len(part)-1).encode()+b'/'+str(len(full)).encode()+b'\r\n\r\n'+part+b'\r\n--galaxy-fixture--\r\n')
                        headers={**h,'Content-Type':'multipart/byteranges; boundary=galaxy-fixture','Content-Length':str(len(body))}
                        if case=='multipart-206':headers['Content-Range']=f'bytes 0-{len(body)-1}/{len(body)}'
                        return await r.fulfill(status=200 if case=='multipart-200' else 206,headers=headers,body=body)
                    body=part if case=='partial' else full
                    headers={**h,'Content-Type':'video/mp2t','Content-Length':str(len(body))}
                    if case in ('partial','complete-206'):headers['Content-Range']=f'bytes 0-{len(body)-1}/{len(full)}'
                    return await r.fulfill(status=200 if case=='full' else 206,headers=headers,body=body if req.method!='HEAD' else b'')
                if req.url.startswith(args.origin+'/') and not u.path.startswith('/api/'):
                    if u.path.startswith('/ffmpeg-core/'):cores.append(u.path)
                    return await r.continue_()
                if 'ffmpeg' in req.url:cores.append(req.url)
                return await r.abort()
            await ctx.route('**/*',route)
            await page.goto(args.origin+'/'+locale,wait_until='domcontentloaded')
            inp=page.locator('#url');await inp.fill(source);await page.locator('form').filter(has=inp).locator('button[type=submit]').click()
            button=page.get_by_role('button',name=action,exact=True)
            try:
                await button.first.wait_for(state='visible',timeout=20000);await button.first.click()
                dialog=page.get_by_role('dialog');await dialog.wait_for(timeout=15000)
                if case in ('full','complete-206'):
                    for _ in range(160):
                        if saved:break
                        await page.wait_for_timeout(250)
                    assert len(saved)==1,case
                    await dialog.get_by_text('Done, download started',exact=True).wait_for(timeout=5000)
                    await page.wait_for_timeout(2200)
                    assert await dialog.get_by_text('Done, download started',exact=True).is_visible()
                else:
                    expected=restricted if case=='denied' else incomplete
                    await dialog.get_by_text(expected,exact=True).wait_for(timeout=20000)
                    assert await dialog.get_by_role('button',name=retry,exact=True).is_visible(),(locale,retry)
                    await page.wait_for_timeout(250)
                    assert not saved and not cores,(case,saved,cores)
                assert len(calls)==1 and calls[0]['range'] is None and not errors,(calls,errors)
                await page.screenshot(path=str(out/(name+'.png')))
                result={'case':case,'locale':locale,'calls':list(calls),'core_requests':len(cores),'page_errors':list(errors),'dialog':await dialog.inner_text(),'downloads':[]}
                for d in saved:
                    path=Path(await d.path());data=path.read_bytes(); dest=out/(name+'.mp3');dest.write_bytes(data)
                    dur=float(subprocess.check_output(['ffprobe','-v','error','-show_entries','format=duration','-of','default=nw=1:nk=1',str(dest)]))
                    assert 3.8<=dur<=4.5,dur
                    result['downloads'].append({'name':d.suggested_filename,'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest(),'duration_seconds':dur})
                cases.append(result);print(json.dumps(result,ensure_ascii=False),flush=True)
                if locale=='en' and case=='partial':
                    # Same dialog, same source. The first partial input was
                    # rejected before the engine loaded; explicit retry now
                    # receives the complete file, once, and saves exactly once.
                    case='full'
                    await dialog.get_by_role('button',name=retry,exact=True).click()
                    for _ in range(160):
                        if saved: break
                        await page.wait_for_timeout(250)
                    assert len(saved)==1 and len(calls)==2 and all(c['range'] is None for c in calls)
                    await dialog.get_by_text('Done, download started',exact=True).wait_for(timeout=5000)
                    await page.wait_for_timeout(2200)
                    assert await dialog.get_by_text('Done, download started',exact=True).is_visible()
                    data=Path(await saved[0].path()).read_bytes()
                    dest=out/'en-retry-complete.mp3';dest.write_bytes(data)
                    dur=float(subprocess.check_output(['ffprobe','-v','error','-show_entries','format=duration','-of','default=nw=1:nk=1',str(dest)]))
                    assert 3.8<=dur<=4.5 and not errors
                    await page.screenshot(path=str(out/'en-retry-complete.png'))
                    cases.append({'case':'retry-complete','locale':'en','calls':list(calls),'core_requests':len(cores),'page_errors':list(errors),'dialog':await dialog.inner_text(),'downloads':[{'name':saved[0].suggested_filename,'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest(),'duration_seconds':dur}]})

            except Exception as e:
                await page.screenshot(path=str(out/(name+'-fail.png')))
                print(json.dumps({'case':case,'failure':repr(e),'text':(await page.locator('body').inner_text())[-4000:],'calls':calls}),flush=True);raise
            finally:await ctx.close()
        await browser.close()
    assert len(cases)==12 and sum(len(c['downloads']) for c in cases)==3
    assert len({c['downloads'][0]['sha256'] for c in cases if c['downloads']})==1
    (out/'report.json').write_text(json.dumps({'source_full_bytes':len(full),'source_partial_bytes':len(part),'cases':cases},indent=2))
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--origin',required=True);p.add_argument('--chromium');p.add_argument('--evidence',required=True);asyncio.run(main(p.parse_args()))
