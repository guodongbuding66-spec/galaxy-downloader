"""Exercise real browser fallback, cancellation and localized failure UI without a local engine.
Requires FFmpeg/ffprobe and Playwright Chromium. Only generated colour and digital
silence are used. No resolver or external media URL ever reaches a network.
Success paths use genuine engine assets and response headers; failure paths
deliberately block engine availability or return an HTTP media error.
"""
import argparse
import asyncio
import hashlib
import json
import os
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import async_playwright, Error as BrowserError


def cmd(*args):
    return subprocess.check_output(args, timeout=30)


def fixtures(root):
    for basename, generator, codec in [
        ('video.mp4', 'color=c=green:s=96x96:r=8', ['-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-an']),
        ('audio.m4a', 'anullsrc=r=16000:cl=mono', ['-c:a', 'aac']),
    ]:
        cmd('ffmpeg', '-nostdin', '-v', 'error', '-f', 'lavfi', '-i', generator,
            '-t', '3', *codec, '-movflags', '+faststart', str(root / basename))


# Explicit UI expectations (not derived from the implementation).
# locale, download button, cancel button, engine error, other export error
LOCALES = [
    ('zh', '浏览器备用下载', '取消处理', '浏览器合成引擎未能启动。请重试，或使用本机引擎。', '生成最终视频失败'),
    ('zh-tw', '瀏覽器備用下載', '取消處理', '瀏覽器合成引擎未能啟動。請重試，或使用本機引擎。', '產生最終影片失敗'),
    ('en', 'Browser fallback', 'Cancel', 'The browser media engine could not start. Retry or use the local engine.', 'Failed to build video'),
    ('ja', 'ブラウザー予備保存', 'キャンセル', 'ブラウザーの合成エンジンを起動できませんでした。再試行するか、ローカルエンジンを使用してください。', '動画生成に失敗しました'),
    ('es', 'Descarga alternativa', 'Cancelar', 'No se pudo iniciar el motor del navegador. Reintenta o usa el motor local.', 'No se pudo crear el vídeo'),
    ('ru', 'Резервная загрузка', 'Отмена', 'Не удалось запустить обработку в браузере. Повторите попытку или используйте локальный движок.', 'Не удалось создать видео'),
]


async def begin_failure_watch(page, start):
    # Observe pre-existing live-region identity and every actual toast from
    # before activation. A post-hoc selector would miss a brief duplicate.
    await start.wait_for(state='visible', timeout=30000)
    # The real deferred Sonner host must be mounted as a negative control;
    # otherwise absence of a toast could simply be an uninitialized notifier.
    await page.locator('section[aria-live="polite"][aria-relevant="additions text"][aria-atomic="false"]').wait_for(state='attached',timeout=10000)
    await start.evaluate("""b=>{
        const panel=b.closest('[data-download-settings]');
        const initial=panel.querySelector(':scope > p[role=alert][aria-atomic=true]');
        if(!initial||initial.textContent.trim()||!initial.id)throw Error('Persistent empty export live region is absent');
        const state=window.__finishedFileFeedback={initial,toastTexts:new Set(),errorToasts:new Set()};
        const sample=(node)=>{
            if(!node||node.nodeType!==1)return;
            const all=[...(node.matches('[data-sonner-toast]')?[node]:[]),...node.querySelectorAll('[data-sonner-toast]')];
            for(const n of all){const text=n.textContent.trim();if(text)state.toastTexts.add(text);if(n.dataset.type==='error')state.errorToasts.add(n);}
        };
        const collect=records=>{for(const m of records){
            const t=m.target.nodeType===1?m.target:m.target.parentElement;
            sample(t?.closest('[data-sonner-toast]'));
            for(const n of m.addedNodes)sample(n);
            for(const n of m.removedNodes)sample(n);
        }sample(document.body);};
        state.observer=new MutationObserver(collect);
        state.observer.observe(document.body,{subtree:true,childList:true,characterData:true,attributes:true,attributeFilter:['data-type']});
        sample(document.body);
    }""")


def require_failure_feedback(feedback):
    # Validate the measurements rather than allowing a truthy locator/receipt
    # to conceal a second notification, detached error or unreachable retry.
    expected_flags=('sameLiveRegion','roleAlert','atomic','descriptionAttached','onlyUniqueId','inlineVisible',
                    'inlineHit','noOverflow','retryEnabled','retryVisible','noRawDiagnostic')
    assert all(feedback.get(k) is True for k in expected_flags), feedback
    assert all(type(feedback[k]) is int for k in ('inlineCount','duplicateToasts','errorToasts')),feedback
    assert feedback['inlineCount']==1 and feedback['duplicateToasts']==0 and feedback['errorToasts']==0, feedback
    assert feedback['font']>=13 and feedback['line']>=18 and feedback['retryHeight']>=40, feedback
    assert len(feedback['retryHits'])==5 and all(v is True for v in feedback['retryHits']), feedback


def require_initial_engine_probes(fault, requests):
    # Only actual pinned public core assets are expected after intentionally
    # denying every local engine asset. This fixture aborts these requests,
    # as its ordinary success gate does. They are not retry media requests.
    hosts=('cdn.jsdelivr.net','cdn.jsdmirror.com')
    single=tuple(f'https://{host}/npm/@ffmpeg/core@0.12.9/dist/esm/' for host in hosts)
    multi=tuple(f'https://{host}/npm/@ffmpeg/core-mt@0.12.9/dist/esm/' for host in hosts)
    allowed={base+name for base in single+multi for name in ('ffmpeg-core.js','ffmpeg-core.wasm')}
    allowed.update(base+'ffmpeg-core.worker.js' for base in multi)
    assert len(requests)==len(set(requests)) and set(requests)<=allowed, requests
    if fault=='engine-error':
        # A cancelled parallel sibling need not have reached interception,
        # but both configured single-thread candidates must have been tried.
        assert all(any(url.startswith(base) for url in requests) for base in single), requests
        mt=tuple(any(url.startswith(base) for url in requests) for base in multi)
        assert mt[0]==mt[1], requests
    else:
        assert fault=='media-error' and not requests, requests


async def measure_failure_feedback(page, start, inline, expected, diagnostics):
    await inline.scroll_into_view_if_needed()
    await start.scroll_into_view_if_needed()
    return await start.evaluate("""(b,p)=>{
        const w=window.__finishedFileFeedback,a=w.initial;
        const panel=b.closest('[data-download-settings]');
        const alerts=[...panel.querySelectorAll('p[role=alert]')].filter(n=>n.textContent.trim()===p.expected);
        const r=a.getBoundingClientRect(),d=b.getBoundingClientRect(),cs=getComputedStyle(a);
        const rectVisible=z=>z.width>0&&z.height>0&&z.left>=-1&&z.right<=innerWidth+1&&z.top>=0&&z.bottom<=innerHeight+1;
        const hit=(el,x,y)=>el.contains(document.elementFromPoint(x,y));
        const points=[[d.left+d.width/2,d.top+d.height/2],[d.left+6,d.top+6],[d.right-6,d.top+6],[d.left+6,d.bottom-6],[d.right-6,d.bottom-6]];
        return {sameLiveRegion:a.isConnected&&alerts[0]===a&&a.matches('[data-browser-export-error]'),
            roleAlert:a.getAttribute('role')==='alert',atomic:a.getAttribute('aria-atomic')==='true',
            descriptionAttached:!!a.id&&b.getAttribute('aria-describedby')===a.id&&document.getElementById(a.id)===a,
            onlyUniqueId:[...document.querySelectorAll('[id]')].filter(n=>n.id===a.id).length===1,
            inlineCount:alerts.length,inlineVisible:rectVisible(r)&&cs.visibility==='visible'&&cs.display!=='none',
            inlineHit:hit(a,r.left+r.width/2,r.top+r.height/2),
            noOverflow:a.scrollWidth<=a.clientWidth+1&&document.documentElement.scrollWidth<=innerWidth+1,
            font:parseFloat(cs.fontSize),line:parseFloat(cs.lineHeight),retryHeight:d.height,
            retryVisible:rectVisible(d),retryEnabled:!b.disabled,retryHits:points.map(([x,y])=>hit(b,x,y)),
            duplicateToasts:[...w.toastTexts].filter(t=>t.includes(p.expected)).length,
            errorToasts:w.errorToasts.size,
            noRawDiagnostic:p.diagnostics.every(v=>!document.body.innerText.includes(v))};
    }""",{'expected':expected,'diagnostics':diagnostics})


async def smoke(args):
    origin = args.origin.rstrip('/')
    site = urlsplit(origin)
    if site.scheme not in ['http', 'https'] or not site.netloc or site.path:
        raise ValueError('Use an origin, not a page or file URL')
    evidence_dir=args.evidence_dir
    if evidence_dir:
        if site.hostname not in ('localhost','127.0.0.1','::1') or site.username or site.password or site.query or site.fragment:
            raise ValueError('Evidence captures require a loopback origin')
        evidence_dir.mkdir(parents=True,exist_ok=True)
    evidence=[]
    failure_evidence=[]
    source = 'https://gallery.example.invalid/watch/synthetic-colour'
    sources = {kind: f'https://fixtures.example.invalid/{basename}' for kind, basename in
               [('video', 'video.mp4'), ('audio', 'audio.m4a')]}
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        fixtures(root)
        async with async_playwright() as p:
            launch = {'args': ['--disable-dev-shm-usage']}
            if args.chromium:
                launch['executable_path'] = args.chromium
            if args.use_env_proxy:
                launch['proxy'] = {'server': os.environ['https_proxy']}
            browser = await p.chromium.launch(**launch)
            try:
                cases = [] if args.errors_only else [('cold-start', LOCALES[0]), ('cancel-retry', LOCALES[0])]
                cases += [(fault, copy) for copy in LOCALES for fault in ('engine-error', 'media-error')]
                for case, (locale, browser_button, cancel_button, engine_error, media_error) in cases:
                    cancel = case == 'cancel-retry'
                    fault = case if case.endswith('-error') else None
                    context = await browser.new_context(service_workers='block', accept_downloads=True)
                    page = await context.new_page()
                    hold = asyncio.Event()
                    release = asyncio.Event()
                    cores, workers, media, downloads, errors, external_core = [], [], [], [], [], []
                    page.on('worker', lambda w: workers.append(w.url))
                    page.on('pageerror', lambda err: errors.append(str(err)))
                    page.on('download', lambda d: downloads.append(d))
                    diagnostic_errors = []
                    page.on('console', lambda msg: diagnostic_errors.append(msg.text)
                            if msg.type == 'error' and msg.text.startswith('Final media export failed:') else None)
                    async def route(r):
                        req = r.request
                        u = urlsplit(req.url)
                        query = parse_qs(u.query)
                        cors = {'access-control-allow-origin': '*', 'cross-origin-resource-policy': 'cross-origin'}
                        if u.path in ['/api/web-document', '/api/parse', '/api/local-parse']:
                            return await r.fulfill(json={'success': True, 'data': {
                                'title': 'Synthetic browser export', 'kind': 'video', 'noteType': 'video',
                                'videoAudioMode': 'separate', 'url': source, 'platform': 'generic',
                                'downloadVideoUrl': sources['video'], 'originDownloadVideoUrl': sources['video'],
                                'downloadAudioUrl': sources['audio'], 'originDownloadAudioUrl': sources['audio'],
                            }}, headers=cors)
                        job = query.get('url', [None])[0] if u.path == '/api/download' else None
                        if job == source:
                            kind = query.get('type', ['video'])[0]
                            return await r.fulfill(json={'success': True, 'url': sources[kind]},
                                                   headers={**cors, 'content-type': 'application/json'})
                        known = next((kind for kind, url in sources.items() if req.url == url or job == url), None)
                        if known:
                            f = root / ('video.mp4' if known == 'video' else 'audio.m4a')
                            media.append((known, req.method))
                            if fault == 'media-error' and known == 'video':
                                return await r.fulfill(status=502, headers=cors, body='Controlled media failure')
                            return await r.fulfill(body=f.read_bytes() if req.method != 'HEAD' else b'',
                                                   headers={**cors, 'content-type': known + '/mp4'})
                        if (u.scheme, u.netloc) != (site.scheme, site.netloc):
                            if 'ffmpeg' in req.url:
                                external_core.append(req.url)
                            return await r.abort()
                        # Only normal product UI and its static assets may reach the origin.
                        if u.path.startswith('/ffmpeg-core/'):
                            cores.append(u.path)
                            if fault == 'engine-error':
                                # Hold *all* parallel core requests until the
                                # running UI has rendered its cancel control.
                                if u.path.endswith('/ffmpeg-core.js'):
                                    hold.set()
                                await release.wait()
                                try:
                                    return await r.abort()
                                except BrowserError:
                                    return  # a sibling request may already be cancelled
                            if cancel and not hold.is_set() and u.path.endswith('/ffmpeg-core.js'):
                                hold.set()
                                await release.wait()
                                try:
                                    return await r.continue_()
                                except BrowserError:
                                    return  # expected when an aborted attempt finishes
                        if u.path in ('/' + locale, '/' + locale + '.rsc') or u.path.startswith(('/assets/', '/ffmpeg-core/', '/icons/', '/fonts/')):
                            return await r.continue_()
                        return await r.abort()
                    await context.route('**/*', route)
                    try:
                        await page.goto(origin + '/' + locale, wait_until='domcontentloaded', timeout=90000)
                        inp = page.locator('#url')
                        await inp.fill(source, timeout=90000)
                        await page.locator('form').filter(has=inp).locator('button[type=submit]').click()
                        start = page.get_by_role('button', name=browser_button, exact=True)
                        stop = page.get_by_role('button', name=cancel_button, exact=True)
                        if fault:
                            await begin_failure_watch(page,start)
                            await start.click()
                            if fault == 'engine-error':
                                await asyncio.wait_for(hold.wait(), timeout=30)
                                await stop.wait_for(state='visible', timeout=4000)
                                release.set()
                            expected = engine_error if fault == 'engine-error' else media_error
                            inline = page.get_by_role('alert').filter(has_text=expected)
                            await inline.wait_for(state='visible', timeout=10000)
                            assert (await inline.inner_text()).strip() == expected
                            # R93 deliberately replaced the redundant error toast
                            # with one persistent exact localized live alert. Fail
                            # on duplicate toasts or inaccessible inline feedback.
                            await start.wait_for(state='visible', timeout=4000)
                            assert await start.is_enabled() and not await stop.is_visible()
                            assert not downloads and not errors, (downloads, errors)
                            # Confirm the selected fault actually reached the export
                            # catch; diagnostics stay in the console, never the UI.
                            diagnostics = ('Unable to start the browser media engine',) if fault == 'engine-error' else (
                                'Download request failed (502)', 'Download failed with HTTP 502')
                            assert len(diagnostic_errors) == 1 and any(
                                raw in diagnostic_errors[0] for raw in diagnostics), diagnostic_errors
                            assert bool(cores) == (fault == 'engine-error'), cores
                            assert ('video', 'GET') in media, media
                            assert not await page.get_by_text('100%',exact=True).count()
                            # Preserve the original full desktop navigation and
                            # fault checks above, then prove the same state at 320px.
                            feedbacks={}
                            original_viewport=page.viewport_size
                            for width in ('original','320'):
                                if width=='320':
                                    await page.set_viewport_size({'width':320,'height':844})
                                    await page.wait_for_timeout(150)
                                feedback=await measure_failure_feedback(page,start,inline,expected,diagnostics+('Controlled media failure','EngineStartupError','Final media export failed:'))
                                require_failure_feedback(feedback)
                                if width=='320':assert feedback['retryHeight']>=44,feedback
                                feedbacks[width]=feedback
                                assert not downloads and not errors
                                assert (await inline.inner_text()).strip()==expected
                                if evidence_dir:
                                    name=f'mux-{case}-{locale}-{width}.png'
                                    await page.screenshot(path=evidence_dir/name,animations='disabled')
                                    feedbacks[width]['screenshot']=name
                            external_before=list(external_core)
                            require_initial_engine_probes(fault,external_before)
                            row={'case':fault,'locale':locale,'message':expected,'retryEnabled':True,'downloads':len(downloads),
                                 'faultDiagnosticCount':len(diagnostic_errors),'feedback':feedbacks,
                                 'initialBlockedCoreAssets':external_before}
                            # Independently prove that actually using the retry
                            # after restoring the controlled failure works, for
                            # each fault type (English keyboard activation).
                            if locale=='en':
                                await page.set_viewport_size(original_viewport)
                                core_offset,media_offset,worker_offset=len(cores),len(media),len(workers)
                                fault=None
                                async with page.expect_download(timeout=100000) as saved:
                                    await start.focus()
                                    await start.press('Enter')
                                retry=await saved.value
                                output=root/'retry-result.mp4'
                                assert retry.suggested_filename.endswith('.mp4')
                                await retry.save_as(str(output))
                                probe=json.loads(cmd('ffprobe','-v','error','-show_streams','-of','json',str(output)))
                                video,audio=probe['streams']
                                assert (video['codec_name'],video['width'],video['height'])==('h264',96,96),probe
                                assert (audio['codec_name'],audio['sample_rate'])==('aac','16000'),probe
                                assert all(abs(float(t['duration'])-3)<.1 for t in (video,audio))
                                cmd('ffmpeg','-nostdin','-v','error','-xerror','-i',str(output),'-f','null','-')
                                await page.get_by_text('100%',exact=True).wait_for(timeout=4000)
                                await start.wait_for(state='visible',timeout=4000)
                                # Both attempts have distinct network scopes:
                                # an intentionally failed engine may have tried
                                # public fallback assets before this retry, but
                                # the restored local engine must not add any.
                                recovery={'downloads':len(downloads),'pageErrors':list(errors),'diagnosticCount':len(diagnostic_errors),
                                          'externalCoreBefore':external_before,'externalCoreAfter':list(external_core),
                                          'localCoreRequests':cores[core_offset:],'mediaRequests':media[media_offset:],
                                          'newWorkers':workers[worker_offset:]}
                                assert len(downloads)==1 and not errors and len(diagnostic_errors)==1,recovery
                                assert external_core==external_before,recovery
                                assert {'/ffmpeg-core/ffmpeg-core.js','/ffmpeg-core/ffmpeg-core.wasm.part-0','/ffmpeg-core/ffmpeg-core.wasm.part-1'}<=set(cores[core_offset:]),recovery
                                assert {kind for kind,method in media[media_offset:] if method=='GET'}=={'audio','video'},recovery
                                assert any('mux-worker' in urlsplit(url).path and urlsplit(url).netloc==site.netloc for url in workers[worker_offset:]),recovery
                                assert not await page.locator('[data-browser-export-error]').count()
                                assert await start.get_attribute('aria-describedby') is None
                                assert await start.is_enabled() and not await stop.is_visible()
                                row['successfulRetry']={'bytes':output.stat().st_size,'sha256':hashlib.sha256(output.read_bytes()).hexdigest(),
                                                        'fullDecode':True,'tracks':['h264 96x96','aac mono 16000Hz'],'downloads':len(downloads),
                                                        'recoveryNetwork':recovery}
                                if evidence_dir:
                                    retry_name=f'mux-{case}-{locale}-recovered'
                                    await page.screenshot(path=evidence_dir/(retry_name+'.png'),animations='disabled')
                                    (evidence_dir/(retry_name+'.mp4')).write_bytes(output.read_bytes())
                                    row['successfulRetry']['screenshot']=retry_name+'.png'
                                    row['successfulRetry']['file']=retry_name+'.mp4'
                            print(json.dumps(row,ensure_ascii=False),flush=True)
                            if evidence_dir:
                                failure_evidence.append(row)
                                (evidence_dir/'mux-failure-evidence.json').write_text(json.dumps(failure_evidence,ensure_ascii=False,indent=2),encoding='utf-8')
                            continue
                        if cancel:
                            await start.click()
                            await asyncio.wait_for(hold.wait(), timeout=30)
                            await stop.click()
                            await start.wait_for(state='visible', timeout=4000)
                        async with page.expect_download(timeout=100000) as saved:
                            await start.click()
                            release.set()
                        download = await saved.value
                        assert download.suggested_filename.endswith('.mp4'), download.suggested_filename
                        output = root / 'result.mp4'
                        await download.save_as(str(output))
                        probe = json.loads(cmd('ffprobe', '-v', 'error', '-show_streams', '-of', 'json', str(output)))
                        video, audio = probe['streams']
                        assert (video['codec_name'], video['width'], video['height']) == ('h264', 96, 96), video
                        assert (audio['codec_name'], audio['sample_rate']) == ('aac', '16000'), audio
                        assert all(abs(float(s['duration']) - 3) < .1 for s in (video, audio))
                        cmd('ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-i', str(output), '-f', 'null', '-')
                        await page.get_by_text('100%', exact=True).wait_for(timeout=4000)
                        assert len(downloads) == 1 and not errors and not external_core, (len(downloads), errors, external_core)
                        assert {k for k, method in media if method == 'GET'} == {'audio', 'video'}, media
                        # The previous production worker was cached as immutable for one year
                        # without COEP. A header-only repair under that URL misses returning users.
                        assert workers and all(urlsplit(url).path != '/assets/worker-BzdDEeh7.js'
                                               or urlsplit(url).query for url in workers), workers
                        mux = next(url for url in workers if 'mux-worker' in urlsplit(url).path)
                        assert urlsplit(mux).netloc == site.netloc, mux
                        # These are untouched deployment responses, not Playwright fixtures.
                        for endpoint in [mux, origin + '/sw.js']:
                            response = await context.request.head(endpoint)
                            assert response.ok and response.headers.get(
                                'cross-origin-embedder-policy') == 'credentialless', (endpoint, response.status, response.headers)
                        assert any(path.endswith('part-1') for path in cores), cores
                        print(json.dumps({'case': case,
                                          'bytes': output.stat().st_size, 'sha256': hashlib.sha256(output.read_bytes()).hexdigest(),
                                          'tracks': ['h264 96x96', 'aac mono 16000Hz'], 'externalCore': external_core,
                                          'worker': urlsplit(mux).path, 'downloads': len(downloads)}), flush=True)
                        if evidence_dir:
                            name=f"mux-{case}-{locale}.png"
                            await page.screenshot(path=evidence_dir/name,full_page=True,animations='disabled')
                            (evidence_dir/f"mux-{case}-{locale}.mp4").write_bytes(output.read_bytes())
                            evidence.append({"fixtureScope":"self-created silent colour + digital silence",
                                "evidence":"COMPLETE_FILE_FIXTURE","realUiDownload":True,
                                "case":case,"bytes":output.stat().st_size,
                                "outputSha256":hashlib.sha256(output.read_bytes()).hexdigest(),
                                "inputVideoSha256":hashlib.sha256((root/'video.mp4').read_bytes()).hexdigest(),
                                "inputAudioSha256":hashlib.sha256((root/'audio.m4a').read_bytes()).hexdigest(),
                                "durationSeconds":3,"fullDecode":True,"tracks":["h264 96x96","aac mono 16000Hz"],
                                "screenshot":name})
                            (evidence_dir/"mux-evidence.json").write_text(json.dumps(evidence,indent=2),encoding='utf-8')
                    finally:
                        release.set()
                        await context.close()
            finally:
                await browser.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--origin', default='http://127.0.0.1:8787')
    parser.add_argument('--chromium')
    parser.add_argument('--evidence-dir',type=Path)
    parser.add_argument('--use-env-proxy', action='store_true')
    parser.add_argument('--errors-only', action='store_true', help='Run only the twelve localized failure scenarios')
    asyncio.run(smoke(parser.parse_args()))
