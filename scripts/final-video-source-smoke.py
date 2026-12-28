"""Real result-card re-extraction with owned silent media and poster fixtures.

All parser, remote media, image and Local Engine responses are controlled in
the browser. No upstream platform, real engine job or external source is
contacted. Actual browser downloads are read and probed, not inferred from UI.
The same negative assertions must fail against the old false-completion path.
"""
import argparse
import asyncio
import hashlib
import json
import re
import subprocess
from pathlib import Path
from urllib.parse import urlsplit, parse_qs

from playwright.async_api import async_playwright, expect
from parse_result_label_fixture import PROFILES, expected, payload

ROOT = Path(__file__).resolve().parent.parent
SOURCE = 'https://fixture.invalid/owned-unconfirmed'
POSTER = 'https://fixture.invalid/owned-cover.png'
TITLE = 'Owned unconfirmed source'
BASE = {'ok':True,'version':'1.7.0','bridgeProtocol':5,'queueCapacity':25,'queueLength':0,
        'queuedJobs':[],'ffmpegReady':True,'ytDlpReady':True,'batchDownloadReady':True,
        'busy':False,'state':'ready','status':'Ready','progress':0}
LABELS = {
    'en': ('Browser fallback','Merge audio','The video source returned an image instead of a video stream. Export stopped; no video was saved.','Failed to build video','Media access failed or could not be confirmed. Download stopped. Check the original link and its permissions.','Download finished file','Job sent to Galaxy Local Engine','Completed'),
    'zh': ('浏览器备用下载','合并音频','视频来源返回了图片，不是视频流。已停止合成，未保存视频。','生成最终视频失败','无法访问媒体或确认访问权限，已停止下载。请检查原链接及权限。','下载最终成品','任务已发送到 Galaxy Local Engine','完成'),
    'zh-tw': ('瀏覽器備用下載','合併音訊','影片來源傳回了圖片，不是影片串流。已停止合成，未儲存影片。','產生最終影片失敗','無法存取媒體或確認存取權限，已停止下載。請確認原始連結及權限。','下載最終成品','工作已傳送到 Galaxy Local Engine','完成'),
    'ja': ('ブラウザー予備保存','音声を結合','動画の取得元から動画ではなく画像が返されました。処理を中止し、動画は保存していません。','動画生成に失敗しました','メディアにアクセスできないか権限を確認できません。ダウンロードを停止しました。元のリンクと権限を確認してください。','完成ファイルを保存','ジョブを送信しました','完了'),
    'es': ('Descarga alternativa','Combinar audio','La fuente de vídeo devolvió una imagen en lugar de un flujo de vídeo. Se detuvo la exportación; no se guardó ningún vídeo.','No se pudo crear el vídeo','No se pudo acceder al medio o confirmar el permiso de acceso. Se detuvo la descarga. Comprueba el enlace original y sus permisos.','Descargar archivo final','Tarea enviada al motor local','Completado'),
    'ru': ('Резервная загрузка','Объединить аудио','Источник видео вернул изображение вместо видеопотока. Экспорт остановлен, видео не сохранено.','Не удалось создать видео','Не удалось получить доступ к медиа или подтвердить разрешение. Загрузка остановлена. Проверьте исходную ссылку и права доступа.','Скачать итоговый файл','Задание отправлено','Готово'),
}
IMAGE = (ROOT/'fixtures/video-source-poster.png').read_bytes()
AUDIO = (ROOT/'fixtures/video-source-covered-silence.mp3').read_bytes()
VIDEO = (ROOT/'fixtures/media-queue-A.mp4').read_bytes()
SINGLE = (ROOT/'fixtures/video-source-single-frame.mp4').read_bytes()
REAL_TS = (ROOT/'fixtures/video-source-real-hls.mpegts').read_bytes()
ONE_TS = (ROOT/'fixtures/video-source-one-frame-hls.mpegts').read_bytes()
SEGMENT = 'https://fixture.invalid/owned-segment.ts'
CASES = ('poster-type','poster-mislabeled','poster-no-mime','covered-audio','hls-poster','missing','denied','real-video','real-no-mime','single-frame','hls-real','hls-one-cover','cover-save','local-attempt','browser-connected')


def fixture_data():
    obj=payload('unknown')
    obj['data'].update(url=SOURCE,title=TITLE,cover=POSTER)
    return obj


def probe(path):
    return json.loads(subprocess.check_output([
      'ffprobe','-v','error','-show_entries',
      'stream=codec_type,codec_name,width,height,nb_frames,duration:stream_disposition=attached_pic:format=duration',
      '-of','json',str(path)],text=True))


async def run(args):
    rows=[]
    async with async_playwright() as pw:
        browser=await pw.chromium.launch(executable_path=args.chromium,args=[
          '--disable-dev-shm-usage','--disable-background-networking','--disable-component-update','--disable-sync','--no-proxy-server',
          '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1'])
        try:
            matrix=[(locale,'poster-type') for locale in args.locales.split(',')]
            matrix.extend(('en',case) for case in args.extra_cases.split(',') if case and case!='poster-type')
            for locale,case in matrix:
                width,theme=PROFILES[locale]
                action,merge,wrong_type,failed,restricted,local_action,local_sent,completed=LABELS[locale]
                dictionary=json.loads((ROOT/f'src/lib/i18n/dictionaries/{locale}.json').read_text())['result']
                ctx=await browser.new_context(viewport={'width':width,'height':844},color_scheme=theme,
                    has_touch=width<600,reduced_motion='reduce',service_workers='block',accept_downloads=True)
                await ctx.add_init_script("localStorage.setItem('theme',"+json.dumps(theme)+")")
                faults=[];calls=[];posts=[];parse_calls=[];image_calls=[];segment_calls=[];cores=[];blocked=[];saved=[];shots=[]
                name=f'{locale}-{case}'
                async def route(r):
                    req=r.request;u=urlsplit(req.url);q=parse_qs(u.query);target=q.get('url',[None])[0]
                    cors={'Access-Control-Allow-Origin':'*','Access-Control-Expose-Headers':'Content-Length,Content-Range','Cross-Origin-Resource-Policy':'cross-origin'}
                    if u.hostname in ('localhost','127.0.0.1') and u.port==17836:
                        h={'access-control-allow-origin':args.origin,'access-control-allow-methods':'GET,POST,OPTIONS','access-control-allow-headers':'content-type','access-control-allow-private-network':'true'}
                        if req.method=='OPTIONS': return await r.fulfill(status=204,headers=h)
                        if u.path=='/status':
                            connected=case in ('local-attempt','browser-connected')
                            status=dict(BASE)
                            # A Browser fallback button must never send this
                            # job to local engine, even if it is connected.
                            # If old code submits, a prompt controlled failure
                            # ends its poll; no real job or file is started.
                            if case=='browser-connected' and posts:status.update(state='failed',status='Owned fixture did not run',detail='Owned fixture did not run')
                            return await r.fulfill(status=200 if connected else 503,json=status if connected else {'ok':False},headers=h)
                        if req.method=='POST':
                            posts.append({'path':u.path,'body':req.post_data_json})
                            if case in ('local-attempt','browser-connected') and u.path=='/download':
                                return await r.fulfill(status=202,json={'ok':True,'accepted':True,'code':'ACCEPTED','message':'Owned fixture accepted'},headers=h)
                        return await r.abort()
                    if req.url.startswith(args.origin+'/') and u.path=='/api/web-document' and target==SOURCE:
                        parse_calls.append(target);return await r.fulfill(json=fixture_data())
                    if req.url==POSTER or (req.url.startswith(args.origin+'/') and u.path=='/api/proxy-image' and target==POSTER):
                        image_calls.append({'method':req.method,'target':target or req.url})
                        return await r.fulfill(status=200,headers={**cors,'Content-Type':'image/png','Content-Length':str(len(IMAGE))},body=IMAGE if req.method!='HEAD' else b'')
                    if req.url==SEGMENT or (u.path=='/api/download' and target==SEGMENT):
                        segment_calls.append({'method':req.method,'range':req.headers.get('range')})
                        segment={'hls-poster':IMAGE,'hls-real':REAL_TS,'hls-one-cover':ONE_TS}.get(case)
                        if segment is None: return await r.abort()
                        return await r.fulfill(status=200,headers={**cors,'Content-Type':'video/mp2t','Content-Length':str(len(segment))},body=segment)
                    if u.path=='/api/download' and target==SOURCE:
                        calls.append({'method':req.method,'type':q.get('type',[None])[0],
                                      'quality':q.get('quality',[None])[0],'range':req.headers.get('range'),'host':u.netloc})
                        if case in ('denied','missing'):
                            return await r.fulfill(status=403 if case=='denied' else 404,headers=cors,body=b'')
                        body,mime={
                          'poster-type':(IMAGE,'image/png'),'poster-mislabeled':(IMAGE,'video/mp4'),'poster-no-mime':(IMAGE,None),
                          'covered-audio':(AUDIO,'application/octet-stream'),'real-video':(VIDEO,'application/octet-stream'),'real-no-mime':(VIDEO,None),'browser-connected':(VIDEO,'video/mp4'),
                          'single-frame':(SINGLE,'video/mp4'),
                        }.get(case,(b'',None))
                        if case.startswith('hls-'):
                            duration='0.125' if case=='hls-one-cover' else '1'
                            body=('#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:1\n#EXTINF:'+duration+',\n'+SEGMENT+'\n#EXT-X-ENDLIST\n').encode()
                            mime='application/vnd.apple.mpegurl'
                        headers={**cors,'Content-Length':str(len(body))}
                        if mime:headers['Content-Type']=mime
                        return await r.fulfill(status=200,headers=headers,body=body if req.method!='HEAD' else b'')
                    if req.url.startswith(args.origin+'/') and req.method=='GET' and not u.path.startswith('/api/') and req.resource_type!='media':
                        if u.path.startswith('/ffmpeg-core/'):cores.append(u.path)
                        return await r.continue_()
                    blocked.append(req.url);return await r.abort()
                await ctx.route('**/*',route)
                page=await ctx.new_page();page.on('pageerror',lambda err:faults.append(str(err)));page.on('download',lambda item:saved.append(item))
                async def interact(locator):
                    await expect(locator).to_be_enabled(timeout=30000)
                    if width<600:await locator.tap()
                    else:await locator.click()
                async def snap(stage,target):
                    await target.evaluate("e=>e.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'})")
                    await page.wait_for_timeout(50)
                    file=f'{name}-{stage}.png';await page.screenshot(path=str(args.evidence/file));shots.append(file)
                row={'locale':locale,'case':case,'width':width,'theme':theme,'checks':{}}
                checks=row['checks']
                try:
                    await page.goto(args.origin+'/'+locale,wait_until='domcontentloaded')
                    await page.wait_for_function('(t)=>document.documentElement.classList.contains(t)',arg=theme)
                    inp=page.locator('#url');await expect(inp).to_be_editable(timeout=30000);await inp.fill(SOURCE)
                    await interact(page.locator('form button[type=submit]').first)
                    await expect(page.get_by_role('heading',name=TITLE,level=2,exact=True)).to_be_visible(timeout=30000)
                    status=page.locator('[data-parse-success-status]')
                    await expect(status).to_be_visible()
                    checks['neutralMetadataOnly']=await status.inner_text()==expected(locale,'unknown') and await status.get_attribute('data-parse-status-kind')=='unconfirmed'
                    panel=page.locator('[data-download-settings]')
                    await expect(panel).to_be_visible()
                    checks['noPretendDirectMediaButtons']=all([await page.get_by_role('button',name=dictionary[key],exact=True).count()==0 for key in ('playVideo','playAudio','downloadVideo','downloadAudio')])
                    checks['noAutomaticMediaOrEngineWrite']=not calls and not segment_calls and not posts and not saved
                    await snap('initial',status)
                    if case=='local-attempt':
                        launch=panel.get_by_role('button',name=local_action,exact=True)
                        await expect(panel.locator('[data-local-engine-connection]')).to_contain_text('Connected',timeout=15000)
                        await interact(launch)
                        feedback=panel.get_by_text(local_sent,exact=True);await expect(feedback).to_be_visible(timeout=15000)
                        await snap('receipt',feedback)
                        checks['explicitOriginalSourceOneAdmission']=len(posts)==1 and posts[0]['path']=='/download' and posts[0]['body']['sourceUrl']==SOURCE and posts[0]['body']['browser']=='none'
                        checks['admissionNotDownload']=not saved and not calls and not cores and await panel.locator('[data-local-engine-terminal]').count()==0
                    elif case=='cover-save':
                        cover=page.get_by_role('button',name=dictionary['downloadCover'],exact=True)
                        async with page.expect_download(timeout=30000) as dl:await interact(cover)
                        d=await dl.value
                        dest=args.evidence/f'{name}.png.download';await d.save_as(str(dest))
                        raw=dest.read_bytes()
                        row['downloads']=[{'file':dest.name,'name':d.suggested_filename,'bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest()}]
                        checks['coverSaveNotFakeVideo']=d.suggested_filename.endswith('-cover.png') and raw==IMAGE and len(saved)==1 and not calls and not cores and not posts
                        await snap('image',cover)
                    else:
                        if case=='browser-connected':
                            await expect(panel.locator('[data-local-engine-connection]')).to_contain_text('Connected',timeout=15000)
                            checks['separateLocalAndBrowserButtons']=await panel.get_by_role('button',name=local_action,exact=True).is_enabled()
                        # Fresh re-extraction of the exact source, not a fake direct
                        # video action. Explicitly choose video-only, so a failed
                        # optional audio lookup cannot obscure primary-source facts.
                        checkbox=panel.get_by_role('checkbox',name=merge,exact=True)
                        await expect(checkbox).to_be_checked()
                        await interact(checkbox)
                        await expect(checkbox).not_to_be_checked()
                        if case=='hls-one-cover':
                            cover_toggle=panel.get_by_role('checkbox',name='Embed cover',exact=True)
                            await interact(cover_toggle);await expect(cover_toggle).to_be_checked()
                        start=panel.get_by_role('button',name=action,exact=True)
                        # Observe actual browser-local storage with the native
                        # read-only APIs. Do not replace or shim OPFS/WORKERFS.
                        await page.evaluate("""()=>{const state=window.__r85Opfs={available:typeof navigator.storage?.getDirectory==='function',samples:0,maxFiles:0,lastFiles:0,stop:false,errors:[]};if(!state.available)return;async function sample(){try{const root=await navigator.storage.getDirectory();let count=0;try{const dir=await root.getDirectoryHandle('galaxy-downloader');for await(const entry of dir.values())if(entry.kind==='file')count++;}catch(e){if(e.name!=='NotFoundError')throw e;}state.samples++;state.lastFiles=count;state.maxFiles=Math.max(state.maxFiles,count);}catch(e){state.errors.push(String(e));}if(!state.stop)setTimeout(sample,15);}void sample();}""")
                        # Observe actual notifications, including short-lived toasts.
                        await page.evaluate("""()=>{const texts=new Set(); const sample=()=>document.querySelectorAll('[data-sonner-toast]').forEach(n=>texts.add(n.innerText.trim()));window.__exportToasts={texts,observer:new MutationObserver(sample)};window.__exportToasts.observer.observe(document.body,{subtree:true,childList:true,characterData:true});sample()}""")
                        if locale=='en' and case=='poster-type':
                            await start.focus();await start.press('Enter')
                        else:await interact(start)
                        # Exclude the empty resting live region; the old markup
                        # remains observable so this harness can capture a RED.
                        failure=panel.locator('p[role=alert]').filter(has_text=re.compile(r'\S'))
                        for _ in range(360):
                            if saved or await failure.count():break
                            await page.wait_for_timeout(250)
                        checks['completedTerminalState']=bool(saved) or bool(await failure.count())
                        row['downloads']=[]
                        # Preserve actual files even on RED (wrong video). Do not
                        # stop the fixture before capturing wrong outputs.
                        for index,d in enumerate(saved):
                            dest=args.evidence/f'{name}-{index}.mp4'
                            await d.save_as(str(dest));raw=dest.read_bytes()
                            info=probe(dest)
                            row['downloads'].append({'file':dest.name,'name':d.suggested_filename,'bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest(),'probe':info})
                        if case in ('real-video','real-no-mime','single-frame','hls-real','hls-one-cover','browser-connected'):
                            main=[stream for record in row['downloads'] for stream in record['probe']['streams'] if stream['codec_type']=='video' and not stream.get('disposition',{}).get('attached_pic')]
                            checks['actualPlayableVideo']=len(saved)==1 and len(main)==1 and main[0]['codec_name']=='h264' and main[0]['nb_frames']==('8' if case in ('real-video','real-no-mime','hls-real','browser-connected') else '1') and main[0]['width']==96 and main[0]['height']==64
                            if case=='hls-one-cover':
                                attached=[stream for record in row['downloads'] for stream in record['probe']['streams'] if stream['codec_type']=='video' and stream.get('disposition',{}).get('attached_pic')]
                                checks['separateCoverRetained']=len(attached)==1 and attached[0]['width']==12 and attached[0]['height']==8
                            done=panel.get_by_text(completed,exact=True)
                            checks['actualCompletedDisplay']=await done.count()==1 and await done.first.is_visible()
                            await snap('terminal',done.first if await done.count() else failure if await failure.count() else start)
                        else:
                            message=wrong_type if case.startswith('poster-') or case=='hls-poster' else restricted if case=='denied' else failed
                            checks['truthfulFailureAndNoFile']=not saved and await failure.count()==1 and (await failure.inner_text())==message
                            checks['noCoreForNonVideoInputs']=case=='covered-audio' or not cores
                            await snap('terminal',failure if await failure.count() else start)
                            await page.wait_for_timeout(250)
                            feedback=await start.evaluate("""(b,msg)=>{
                                const root=b.closest('[data-download-settings]'), alerts=Array.from(root.querySelectorAll('p[role=alert]')).filter(n=>n.textContent.trim()===msg), a=alerts[0],d=b.getBoundingClientRect(),r=a?.getBoundingClientRect(),cs=a&&getComputedStyle(a);
                                const pts=[[d.left+d.width/2,d.top+d.height/2],[d.left+6,d.top+6],[d.right-6,d.top+6],[d.left+6,d.bottom-6],[d.right-6,d.bottom-6]];
                                return {inlineCount:alerts.length,toastCount:[...window.__exportToasts.texts].filter(t=>t.includes(msg)).length,
                                    attached:!!a?.id&&b.getAttribute('aria-describedby')===a.id,atomic:a?.getAttribute('aria-atomic')==='true',
                                    overflow:!a||a.scrollWidth>a.clientWidth+1||r.left<0||r.right>innerWidth+1,
                                    font:cs?parseFloat(cs.fontSize):0,line:cs?parseFloat(cs.lineHeight):0,
                                    hits:pts.map(([x,y])=>b.contains(document.elementFromPoint(x,y))),
                                    focus:document.activeElement===b,enabled:!b.disabled};
                            }""",message)
                            row['errorFeedback']=feedback
                            checks['singleReadableFailure']=feedback['inlineCount']==1 and feedback['toastCount']==0 and feedback['atomic'] and not feedback['overflow'] and feedback['font']>=13 and feedback['line']>=18
                            checks['reachableRetryDescribesFailure']=feedback['attached'] and feedback['enabled'] and all(feedback['hits']) and (locale!='en' or case!='poster-type' or feedback['focus'])
                        checks['onlyExactVideoRequest']=bool(calls) and all(c['type']=='video' and c['quality']=='best' and c['range'] is None for c in calls) and not posts
                        checks['noRetryAfterAccessDenial']=case!='denied' or len(calls)==1 and calls[0]['method']=='HEAD'
                        await page.wait_for_function('()=>window.__r85Opfs && (!window.__r85Opfs.available || window.__r85Opfs.samples>0 && window.__r85Opfs.lastFiles===0)',timeout=15000)
                        opfs=await page.evaluate('()=>{window.__r85Opfs.stop=true;return window.__r85Opfs}')
                        row['opfs']=opfs
                        checks['actualStagingCleaned']=opfs['available'] and opfs['lastFiles']==0 and not opfs['errors'] and opfs['samples']>0
                        checks['primaryPathUsesActualStorage']=case not in ('real-video','real-no-mime','single-frame','covered-audio','browser-connected') or opfs['maxFiles']>=1
                    checks['exactSegmentRequests']=segment_calls==([{'method':'GET','range':None}] if case.startswith('hls-') else [])
                    checks['exactOneParse']=parse_calls==[SOURCE]
                    checks['noHorizontalOverflow']=await page.evaluate('document.documentElement.scrollWidth===innerWidth')
                    checks['noPageErrors']=not faults
                except Exception as error:
                    row['harnessError']=repr(error)
                    file=name+'-harness-error.png';await page.screenshot(path=str(args.evidence/file));shots.append(file)
                    checks['harnessCompleted']=False
                finally:
                    row.update(calls=calls,posts=posts,parseCalls=parse_calls,imageCalls=image_calls,segmentCalls=segment_calls,coreRequests=cores,blockedRequests=blocked,pageErrors=faults,screens=shots,result='PASS' if checks and all(checks.values()) else 'FAIL')
                    rows.append(row);print(name,[key for key,value in checks.items() if not value],row.get('harnessError',''),flush=True)
                    await ctx.close()
        finally:await browser.close()
    (args.evidence/'report.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf-8')
    if not rows or any(row['result']!='PASS' for row in rows):raise SystemExit(1)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--origin',required=True);p.add_argument('--chromium');p.add_argument('--evidence',required=True,type=Path)
    p.add_argument('--locales',default=','.join(PROFILES));p.add_argument('--extra-cases',default=','.join(CASES))
    args=p.parse_args()
    u=urlsplit(args.origin)
    if u.scheme!='http' or u.hostname not in ('127.0.0.1','localhost') or u.path not in ('','/') or u.username or u.password or u.query or u.fragment:p.error('loopback only')
    if any(case not in CASES for case in args.extra_cases.split(',') if case) or any(locale not in PROFILES for locale in args.locales.split(',')):p.error('unknown case or locale')
    args.origin=args.origin.rstrip('/');args.evidence.mkdir(parents=True,exist_ok=False);asyncio.run(run(args))
