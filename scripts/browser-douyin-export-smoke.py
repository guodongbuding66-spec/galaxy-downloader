"""Real browser export using a Douyin parser-shaped test contract (not public-network Douyin media).
Every request except the application and its own assets is intercepted. The
colour videos and silent tracks are generated locally with system FFmpeg.
"""
import argparse
import asyncio
import hashlib
import json
import os
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

from playwright.async_api import async_playwright
from qa_evidence import capture, capture_failure


def run(*args):
    return subprocess.check_output(args, timeout=30)


def fixtures(folder):
    video = str(folder / 'video.mp4')
    muxed = str(folder / 'muxed.mp4')
    audio = str(folder / 'audio.m4a')
    short = str(folder / 'short.m4a')
    for path, duration in [(audio, '3'), (short, '0.7')]:
        run('ffmpeg', '-nostdin', '-v', 'error', '-f', 'lavfi', '-i', 'anullsrc=r=16000:cl=mono',
            '-t', duration, '-c:a', 'aac', path)
    run('ffmpeg', '-nostdin', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=green:s=96x96:r=8',
        '-t', '3', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-an', '-movflags', '+faststart', video)
    run('ffmpeg', '-nostdin', '-v', 'error', '-i', video, '-i', audio, '-c', 'copy',
        '-movflags', '+faststart', muxed)


async def smoke(args):
    origin = args.origin.rstrip('/')
    site = urlsplit(origin)
    source = 'https://www.douyin.com/video/9999999999999999999'
    cdn = 'https://fixtures.example.invalid/'
    video = cdn + 'video.mp4'
    audio = cdn + 'audio.m4a'
    job = 'https://downloader-api.bhwa233.com/api/download?' + urlencode({'url': source, 'type': 'video'})
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        fixtures(folder)
        async with async_playwright() as p:
            launch = {'args': ['--disable-dev-shm-usage']}
            if args.chromium:
                launch['executable_path'] = args.chromium
            if args.use_env_proxy:
                launch['proxy'] = {'server': os.environ['https_proxy']}
            browser = await p.chromium.launch(**launch)
            try:
                cases = ['muxed-direct', 'muxed-job', 'separate-match', 'separate-short',
                         'direct-denial', 'resolver-denial', 'transport-unknown', 'resolver-get-unknown',
                         'resolver-private-url', 'resolver-source-url', 'resolver-nested-denial',
                         'partial-206', 'partial-200', 'opaque-range', 'corrupt-200', 'error-document',
                         'full-206', 'retry-complete']
                if args.cases:
                    requested = args.cases.split(',')
                    if not set(requested).issubset(cases): raise ValueError('Unknown case')
                    cases = requested
                for case in cases:
                    context = await browser.new_context(service_workers='block', accept_downloads=True, ignore_https_errors=args.use_env_proxy)
                    page = await context.new_page()
                    calls, errors, downloads = [], [], []
                    page.on('pageerror', lambda e: errors.append(str(e)))
                    page.on('download', lambda d: downloads.append(d))
                    separate = case.startswith('separate')
                    use_job = case == 'muxed-job' or case.startswith('resolver-')
                    mode = 'separate' if separate else 'muxed'

                    async def intercept(r):
                        req = r.request
                        u = urlsplit(req.url)
                        q = parse_qs(u.query)
                        cors = {'access-control-allow-origin': '*', 'cross-origin-resource-policy': 'cross-origin'}
                        if u.path in ['/api/web-document', '/api/local-parse']:
                            calls.append(u.path)
                            return await r.fulfill(status=422, json={'success': False, 'code': 'UNSUPPORTED_PLATFORM'}, headers=cors)
                        if u.path == '/api/parse':
                            assert q.get('url') == [source], q
                            calls.append('shared parse')
                            return await r.fulfill(json={'success': True, 'data': {
                                'title': 'Generated Douyin test', 'platform': 'douyin', 'url': source,
                                'kind': 'video', 'noteType': 'video', 'duration': 3, 'videoAudioMode': mode,
                                'downloadVideoUrl': job if use_job else video,
                                'originDownloadVideoUrl': None if use_job else video,
                                'downloadAudioUrl': audio if separate else None,
                                'originDownloadAudioUrl': audio if separate else None,
                            }}, headers=cors)
                        if req.url in [video, audio]:
                            calls.append('direct ' + req.url)
                            if req.url == video and case == 'direct-denial':
                                return await r.fulfill(status=403, headers=cors)
                            if req.url == video and case == 'transport-unknown':
                                return await r.abort()
                            name = ('video.mp4' if separate else 'muxed.mp4') if req.url == video else (
                                'short.m4a' if case == 'separate-short' else 'audio.m4a')
                            if req.url == video and case in ['partial-206','partial-200','opaque-range','corrupt-200',
                                    'full-206','error-document','retry-complete']:
                                full = (folder/name).read_bytes()
                                attempt = calls.count('direct ' + req.url)
                                if case == 'error-document':
                                    return await r.fulfill(status=200,content_type='text/html',body='<html>no media</html>',headers=cors)
                                n = len(full) if case == 'full-206' or (case == 'retry-complete' and attempt == 2) else int(len(full)*.88)
                                status = 200 if case in ('partial-200','corrupt-200') else 206
                                headers = {**cors, 'content-type':'video/mp4','content-length':str(n)}
                                if case != 'corrupt-200':
                                    headers['content-range'] = f'bytes 0-{n-1}/{len(full)}'
                                if case != 'opaque-range':
                                    headers['access-control-expose-headers'] = 'Content-Range,Content-Encoding'
                                return await r.fulfill(status=status, body=full[:n], headers=headers)
                            return await r.fulfill(body=(folder / name).read_bytes(), headers={
                                **cors, 'content-type': ('video/mp4' if req.url == video else 'audio/mp4')})
                        if u.path == '/api/download':
                            calls.append(('resolver', req.method, q.get('url'), q.get('type')))
                            if q.get('url') != [source]:  # unnecessary raw-relay requests are intentionally unsupported
                                return await r.fulfill(status=415, headers=cors)
                            if case == 'resolver-denial':
                                return await r.fulfill(status=403, headers=cors)
                            if q.get('type') == ['audio']:  # erroneous muxed fallback would truncate the output
                                target = cdn + 'short.m4a'
                            else:
                                target = video
                            if req.method == 'HEAD':
                                return await r.fulfill(status=405, headers=cors)
                            if case == 'resolver-get-unknown':
                                return await r.abort()
                            if case == 'resolver-private-url':
                                target = 'http://127.0.0.1:8642/private.mp4'
                            elif case == 'resolver-source-url':
                                target = source
                            elif case == 'resolver-nested-denial':
                                return await r.fulfill(json={'success':True,'data':{'success':False,'code':'ACCESS_DENIED','url':target}}, headers=cors)
                            return await r.fulfill(json={'success': True, 'url': target}, headers=cors)
                        if req.url == cdn + 'short.m4a':
                            calls.append('unexpected extra audio')
                            return await r.fulfill(body=(folder / 'short.m4a').read_bytes(), headers={
                                **cors, 'content-type': 'audio/mp4'})
                        if req.url in [source,'http://127.0.0.1:8642/private.mp4']:
                            calls.append('UNSAFE FOLLOW ' + req.url)
                            return await r.abort()
                        if (u.scheme, u.netloc) != (site.scheme, site.netloc):
                            return await r.abort()
                        if u.path in ('/zh', '/zh.rsc') or u.path.startswith(('/assets/', '/ffmpeg-core/', '/icons/', '/fonts/')):
                            return await r.continue_()
                        return await r.abort()

                    await context.route('**/*', intercept)
                    try:
                        await page.goto(origin + '/zh', timeout=90000, wait_until='domcontentloaded')
                        inp = page.locator('#url')
                        await inp.fill(source)
                        await page.locator('form').filter(has=inp).locator('button[type=submit]').click()
                        start = page.get_by_role('button', name='浏览器备用下载', exact=True)
                        await start.wait_for(timeout=30000)
                        assert calls[:3] == ['/api/web-document', '/api/local-parse', 'shared parse'], calls
                        assert (await page.locator('body').inner_text()).count('Best available') == 0
                        assert await page.get_by_text('最佳可用', exact=True).count()
                        if not separate:
                            assert await page.get_by_text('保留视频原音轨', exact=True).count()
                        proof = {}
                        bad_file = case in ['partial-206','partial-200','opaque-range','corrupt-200','error-document','retry-complete']
                        if bad_file:
                            await start.click()
                            notice = '生成最终视频失败' if case == 'corrupt-200' else '来源未返回完整的媒体文件'
                            await page.get_by_role('alert').filter(has_text=notice).first.wait_for(timeout=90000)
                            assert await start.is_enabled() and not downloads and not errors
                            assert not await page.get_by_text('100%', exact=True).count()
                            assert calls.count('direct '+video) == 1, calls
                            if case=='retry-complete':
                                attached=await start.evaluate("b=>{const id=b.getAttribute('aria-describedby');return !!id&&document.getElementById(id)?.getAttribute('role')==='alert'}")
                                assert attached, 'Retry control does not describe its current error'
                        if case in ['separate-short', 'direct-denial', 'resolver-denial', 'transport-unknown',
                             'resolver-get-unknown', 'resolver-private-url', 'resolver-source-url', 'resolver-nested-denial']:
                            await start.click()
                            expected = '无法确认视频和音频时长一致' if case == 'separate-short' else '无法访问媒体或确认访问权限'
                            await page.get_by_role('alert').filter(has_text=expected).wait_for(timeout=90000)
                            assert await start.is_enabled()
                            assert not downloads and not errors
                            assert not await page.get_by_text('100%', exact=True).count()
                        elif not bad_file or case == 'retry-complete':
                            async with page.expect_download(timeout=90000) as pending:
                                if case=='retry-complete':await start.press('Enter')
                                else:await start.click()
                            file = folder / 'result.mp4'
                            await (await pending.value).save_as(str(file))
                            info = json.loads(run('ffprobe', '-v', 'error', '-show_entries',
                                                  'stream=codec_name,codec_type,duration', '-of', 'json', str(file)))
                            assert [(s['codec_name'], s['codec_type']) for s in info['streams']] == [('h264', 'video'), ('aac', 'audio')], info
                            assert all(abs(float(s['duration']) - 3.0) < .1 for s in info['streams']), info
                            run('ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-i', str(file), '-f', 'null', '-')
                            assert len(downloads) == 1 and not errors
                            print('Verified complete output', file.stat().st_size, hashlib.sha256(file.read_bytes()).hexdigest(), flush=True)
                            proof={'bytes':file.stat().st_size,'sha256':hashlib.sha256(file.read_bytes()).hexdigest(),'fullDecode':True,'streams':info['streams']}
                            if case=='retry-complete':
                                await start.wait_for(timeout=10000)
                                cleared=await start.get_attribute('aria-describedby') is None and await page.locator('[data-browser-export-error]').count()==0
                                requests=calls.count('direct '+video)
                                assert cleared and requests==2
                                proof.update(retryClearedFailure=cleared,exactAttempts=requests)
                            file.unlink()
                        resolvers = [x for x in calls if isinstance(x, tuple)]
                        assert not any(x[2] != [source] or x[3] != ['video'] for x in resolvers), calls
                        assert 'unexpected extra audio' not in calls, calls
                        if case.startswith('resolver-'):
                            assert not any(isinstance(x,str) and x.startswith(('UNSAFE FOLLOW','direct ')) for x in calls), calls
                        if use_job:
                            assert [x[1] for x in resolvers] == (['HEAD'] if case == 'resolver-denial' else ['HEAD', 'GET']), calls
                        else:
                            assert not resolvers, calls
                        print(json.dumps({'case': case, 'passed': True, 'calls': calls, 'downloads': len(downloads)}, ensure_ascii=False), flush=True)
                        await capture(page,'video-export',case,outcome='PASS' if downloads else 'EXPECTED_REJECTION',checks={**proof,'downloads':len(downloads),'requestCount':len(calls),'pageErrors':len(errors)})
                    except Exception as error:
                        await capture_failure(page,'video-export',case,error)
                        raise
                    finally:
                        await context.close()
            finally:
                await browser.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--origin', default='http://127.0.0.1:8787')
    parser.add_argument('--chromium')
    parser.add_argument('--cases', help='Comma-separated subset of the supported fixture cases')
    parser.add_argument('--use-env-proxy', action='store_true')
    asyncio.run(smoke(parser.parse_args()))
