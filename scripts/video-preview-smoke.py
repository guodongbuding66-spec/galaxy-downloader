"""Exercise actual homepage and share-player entry points without fetching real media.

Fixture: ffmpeg -f lavfi -i color=c=cyan:s=64x48:r=10:d=2 -an -c:v libvpx preview-silent.webm
Only the chosen app's HTML/static assets pass through. Never call a parser or source site.
"""
import argparse
import asyncio
import io
import json
import wave
from pathlib import Path
import re
from urllib.parse import urlencode, urlsplit

from playwright.async_api import async_playwright


PRODUCTION = 'https://galaxy-downloader.guodongbuding66.workers.dev'
SOURCE = 'https://post.example.invalid/watch/qa'
MEDIA = 'https://fixture.example.invalid/silent.webm'
AUDIO = 'https://fixture.example.invalid/silent.wav'
with io.BytesIO() as wav_buffer:
    with wave.open(wav_buffer, 'wb') as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(8000)
        wav.writeframes(bytes(16000 * 2))
    SILENCE = wav_buffer.getvalue()
CLIP = (Path(__file__).resolve().parents[1] / 'fixtures/preview-silent.webm').read_bytes()


async def profile(browser, origin, mode, locale='zh', width=1366, clipboard=None, expected_build=None):
    dictionary = json.loads((Path(__file__).resolve().parents[1] / 'src/lib/i18n/dictionaries' / (locale+'.json')).read_text())
    result = dictionary['result']
    context = await browser.new_context(service_workers='block', viewport={'width':width,'height':844})
    if clipboard == 'denied':
        await context.add_init_script("Object.defineProperty(navigator,'clipboard',{value:{writeText:async()=>{throw new DOMException('Blocked','NotAllowedError')}}})")
    elif clipboard == 'allowed':
        await context.grant_permissions(['clipboard-read','clipboard-write'], origin=origin)
    if mode == 'job-hls-denied-loader':
        # Select the normal MSE branch on Chromium builds that also advertise native HLS.
        await context.add_init_script("const native=HTMLMediaElement.prototype.canPlayType;HTMLMediaElement.prototype.canPlayType=function(t){return t==='application/vnd.apple.mpegurl'?'':native.call(this,t)}")
    page = await context.new_page()
    errors, hits = [], []
    page.on('pageerror', lambda exc: errors.append(str(exc)))
    broken = mode in ('retry', 'replay', 'denied', 'stall', 'reparse')
    parse_count = 0
    refreshed_media = MEDIA + '?refreshed=1'
    stalled = asyncio.Event()
    legacy = mode.startswith('job-')
    audio = mode in ('job-audio', 'job-audio-share', 'job-picker')
    shared = mode in ('share', 'job-share', 'job-audio-share')
    target_source = 'https://www.douyin.com/video/synthetic-qa' if legacy else SOURCE
    hls_denied = mode.startswith('job-hls-denied-')
    target_media = 'https://fixture.example.invalid/playlist.m3u8' if hls_denied else AUDIO if audio else MEDIA
    clip = SILENCE if audio else CLIP

    async def stream(route, body, mime):
        match = re.fullmatch(r'bytes=(\d+)-(\d*)', route.request.headers.get('range', ''))
        start = int(match[1]) if match else 0
        end = min(int(match[2]), len(body) - 1) if match and match[2] else len(body) - 1
        headers = {'Content-Type': mime, 'Accept-Ranges': 'bytes', 'Cache-Control': 'no-store',
                   'Access-Control-Allow-Origin': '*', 'Cross-Origin-Resource-Policy': 'cross-origin'}
        if match:
            headers['Content-Range'] = f'bytes {start}-{end}/{len(body)}'
        return await route.fulfill(status=206 if match else 200, headers=headers, body=body[start:end + 1])

    async def intercept(route):
        nonlocal parse_count
        url = urlsplit(route.request.url)
        if legacy and route.request.url.startswith(origin + '/') and url.path in ('/api/web-document', '/api/local-parse'):
            return await route.fulfill(status=422, json={'success': False, 'code': 'UNSUPPORTED_PLATFORM'})
        if ((not legacy and route.request.url.startswith(origin + '/') and url.path == '/api/web-document')
                or (legacy and url.hostname == 'downloader-api.bhwa233.com' and url.path == '/api/parse')):
            parse_count += 1
            job_url = 'https://downloader-api.bhwa233.com/api/download?' + urlencode({
                'url': target_source, 'type': 'audio' if audio else 'video'})
            return await route.fulfill(headers={'Access-Control-Allow-Origin': '*'}, json={'success': True, 'data': {
                'title': 'Synthetic silent media QA', 'platform': 'douyin' if legacy else 'generic',
                'url': target_source, 'kind': 'picker' if mode == 'job-picker' else ('audio' if audio else 'video'),
                'videoAudioMode': 'pure_music' if audio else 'muxed',
                'mediaActions': {'video': 'hide' if audio else ('browser-hls-download' if mode == 'job-hls' or hls_denied else 'direct-download'),
                                 'audio': 'direct-download' if audio else 'extract-audio'},
                'downloadVideoUrl': None if audio else job_url,
                'originDownloadVideoUrl': None if legacy else refreshed_media if mode == 'reparse' and parse_count == 2 else target_media,
                'downloadAudioUrl': job_url if audio and mode != 'job-picker' else None, 'originDownloadAudioUrl': None,
                **({'episodes': [{'id': 'one', 'title': 'Synthetic silent episode', 'downloadAudioUrl': job_url}]}
                   if mode == 'job-picker' else {})
            }})
        if url.path == '/api/download':
            hits.append('job')
            if legacy:
                assert url.hostname == 'downloader-api.bhwa233.com', url.hostname
                if mode in ('job-cancel', 'job-stall'):
                    await stalled.wait()
                    return
                if mode == 'job-stream':
                    return await stream(route, CLIP, 'video/webm')
                if mode == 'job-denied':
                    return await route.fulfill(status=403, json={'success': False, 'data': {'url': target_media}},
                                               headers={'Access-Control-Allow-Origin': '*'})
                if mode == 'job-wrapped':
                    return await route.fulfill(status=200, json={'success':True, 'data':{'details':{'upstreamStatus':403},'url':target_media}}, headers={'Access-Control-Allow-Origin':'*'})
                if mode == 'job-html':
                    return await route.fulfill(status=200, content_type='text/html', body='<html>Not media</html>', headers={'Access-Control-Allow-Origin':'*'})
                if mode == 'job-invalid' or (mode == 'job-retry' and hits.count('job') == 1):
                    return await route.fulfill(status=200, json={'success': True, 'data': {'url': target_source}},
                                               headers={'Access-Control-Allow-Origin': '*'})
                return await route.fulfill(status=200, json={'success': True, 'data': {'downloadUrl': target_media}},
                                           headers={'Access-Control-Allow-Origin': '*'})
            return await route.fulfill(status=200, json={'success': False, 'message': 'Synthetic job, not a media stream'})
        if mode == 'reparse' and route.request.url == refreshed_media:
            hits.append('fresh-clip')
            return await stream(route, CLIP, 'video/webm')
        if route.request.url == target_media:
            hits.append('clip')
            if hls_denied:
                return await route.fulfill(status=403,content_type='text/html',headers={'Access-Control-Allow-Origin':'*'},body='Synthetic refusal')
            if mode == 'stall':
                await stalled.wait()
                return
            if broken:
                return await route.fulfill(status=403 if mode == 'denied' else 200, content_type='text/plain', body='No video')
            return await stream(route, clip, 'audio/wav' if audio else 'video/webm')
        # Never load arbitrary media from the app origin either. Only page HTML,
        # app bundles, fonts, icons and their navigation dependencies are needed.
        if (route.request.url.startswith(origin + '/') and route.request.method == 'GET'
                and not url.path.startswith('/api/') and route.request.resource_type not in ('media', 'websocket')
                and (url.path in ('/'+locale, '/'+locale+'/play') or url.path.startswith(('/assets/', '/icons/', '/_next/', '/@', '/node_modules/', '/src/'))
                     or url.path in ('/favicon.ico', '/favicon.svg', '/manifest.json', '/manifest.webmanifest')
                     or url.path.endswith('.rsc'))):
            return await route.continue_()
        return await route.abort()

    try:
        await context.route('**/*', intercept)
        query = urlencode({'play': target_source, 'autoplay': '1'})
        await page.goto(f'{origin}/{locale}/play?{query}' if shared else f'{origin}/{locale}', wait_until='domcontentloaded')
        if not shared:
            await page.locator('#url').fill(target_source)
            await page.locator('form button[type=submit]').first.click()
            button = page.get_by_role('button', name=result['playAudio' if audio else 'playVideo'], exact=True)
            await button.wait_for(timeout=45000)
            assert not hits, hits
            await button.click()
        if mode == 'job-cancel':
            await page.get_by_role('button', name='取消', exact=True).click()
        if mode == 'job-retry':
            await page.get_by_text('未能加载视频。', exact=False).wait_for(timeout=35000)
            assert hits == ['job'], hits
            await page.get_by_role('button', name='重试', exact=True).click()
        if mode in ('job-denied', 'job-wrapped', 'job-html', 'job-invalid', 'job-cancel', 'job-stall'):
            await page.get_by_text(dictionary['errors']['api']['ACCESS_DENIED'] if mode in ('job-denied','job-wrapped') else result['previewResolverHtml' if mode=='job-html' else 'previewLoadFailed'], exact=False).wait_for(timeout=35000)
            assert hits == ['job'] and not errors, (hits, errors)
            expected_reason = {'job-denied':'ACCESS_DENIED', 'job-wrapped':'ACCESS_DENIED', 'job-html':'RESOLVER', 'job-invalid':'RESOLVER', 'job-cancel':'CANCELLED', 'job-stall':'RESOLVER'}[mode]
            assert await page.locator('[data-preview-error]').get_attribute('data-preview-error') == expected_reason
            if mode in ('job-denied','job-wrapped'):
                assert not await page.get_by_role('button', name=dictionary['extractAudio']['retry'], exact=True).count()
                assert not await page.get_by_role('button', name=result['previewReparse'], exact=True).count()
            if mode in ('job-denied', 'job-wrapped', 'job-html'):
                await page.get_by_role('button', name=result['previewCopyDiagnostic'], exact=True).click()
                report = await page.get_by_role('textbox', name=result['previewCopyDiagnostic']).input_value()
                assert 'stage=resolver' in report and 'route=job' in report
                assert 'httpStatusSource=RESOLVER' in report
                assert {'job-denied':'httpStatus=403','job-wrapped':'httpStatus=200\nresponseType=json','job-html':'httpStatus=200\nresponseType=html'}[mode] in report, report
                if expected_build:
                    assert 'build='+expected_build in report.splitlines(), report
                if clipboard:
                    field = page.get_by_role('textbox', name=result['previewCopyDiagnostic'])
                    await page.get_by_text(result['previewDiagnosticCopied' if clipboard=='allowed' else 'previewDiagnosticManual'],exact=True).wait_for()
                    if clipboard == 'allowed':
                        assert await page.evaluate('navigator.clipboard.readText()') == report
                    else:
                        assert await field.evaluate('e=>e===document.activeElement && e.selectionStart===0 && e.selectionEnd===e.value.length')
                    box = await field.bounding_box()
                    assert box and box['x'] >= 0 and box['x']+box['width'] <= width+1, box
                    assert await page.evaluate('document.documentElement.scrollWidth <= innerWidth'), locale
                assert not any(x in report for x in ('https://', target_source, 'Cookie', 'Authorization'))
                assert hits == ['job'], hits
            print(mode, 'honest failure, single resolver request, no alternate', flush=True)
            return
        if hls_denied:
            reason = page.locator('[data-preview-error]')
            await reason.wait_for(timeout=35000)
            expected = 'HTTP_403' if mode.endswith('loader') else 'MEDIA_UNSUPPORTED'
            assert await reason.get_attribute('data-preview-error') == expected
            await page.get_by_role('button',name=result['previewCopyDiagnostic'],exact=True).click()
            report = await page.get_by_role('textbox',name=result['previewCopyDiagnostic']).input_value()
            assert ('httpStatusSource=HLS_LOADER\nhttpStatus=403' if mode.endswith('loader') else 'httpStatus=NOT_OBSERVED') in report, report
            assert hits == ['job','clip'] and not errors, (hits,errors)
            print(mode, expected, flush=True)
            return
        if broken:
            await page.get_by_text('未能加载视频。', exact=False).wait_for(timeout=35000)
            assert hits and set(hits) == {'clip'}, hits
            reason = await page.locator('[data-preview-error]').get_attribute('data-preview-error')
            assert reason in ('MEDIA_NETWORK', 'MEDIA_UNSUPPORTED', 'TIMEOUT'), reason
            if mode == 'reparse':
                button = page.get_by_role('button', name='重新解析原链接', exact=True)
                await button.click(timeout=10000)
                await page.get_by_role('button', name='播放视频', exact=True).click(timeout=30000)
                await page.wait_for_function('document.querySelector("video")?.currentTime > 0.15', timeout=15000)
                assert parse_count == 2 and hits == ['clip', 'fresh-clip'] and not errors, (parse_count, hits, errors)
                print(mode, reason, 'fresh original-link parse, new stream played', flush=True)
                return
            if mode in ('denied', 'stall'):
                await page.get_by_role('button', name=result['previewCopyDiagnostic'], exact=True).click()
                report = await page.get_by_role('textbox', name=result['previewCopyDiagnostic']).input_value()
                assert 'stage=media' in report and 'route=direct' in report
                assert 'httpStatus=NOT_OBSERVED' in report, report
                assert not any(x in report for x in ('https://', target_source, 'Cookie', 'Authorization'))
                assert set(hits) == {'clip'} and not errors, (hits, errors)
                print(mode, 'honest failure, no alternate request', flush=True)
                return
            broken = False
            await page.get_by_role('button', name='播放视频' if mode == 'replay' else '重试', exact=True).click()
        if audio:
            await page.locator('audio').evaluate('audio => audio.play()')
            await page.wait_for_function('document.querySelector("audio")?.currentTime > 0.15')
            info = await page.locator('audio').evaluate('a => [a.currentSrc, a.currentTime, a.duration]')
            assert info[0] == target_media and info[2] == 2 and hits == ['job', 'clip'] and not errors, (info, hits, errors)
            print(mode, info, hits, flush=True)
            return
        await page.wait_for_function('document.querySelector("video")?.currentTime > 0.15', timeout=15000)
        info = await page.locator('video').evaluate('v => [v.currentSrc, v.videoWidth, v.videoHeight, v.currentTime]')
        if mode == 'job-stream':
            assert urlsplit(info[0]).path == '/api/download' and info[1:3] == [64, 48] and hits == ['job', 'job'] and not errors, (info, hits, errors)
        elif legacy:
            expected = ['job', 'job', 'clip'] if mode == 'job-retry' else ['job', 'clip']
            assert info[:3] == [MEDIA, 64, 48] and hits == expected and not errors, (info, hits, errors)
        else:
            assert info[:3] == [MEDIA, 64, 48] and set(hits) == {'clip'} and not errors, (info, hits, errors)
        print(mode, info, hits, flush=True)
    finally:
        stalled.set()
        await context.close()


async def main(args):
    origin = args.origin.rstrip('/')
    if not (urlsplit(origin).hostname in ('localhost', '127.0.0.1', '::1')
            or (args.production and origin == PRODUCTION)):
        raise ValueError('Loopback required; --production allows only the exact official site')
    async with async_playwright() as playwright:
        for mode in args.profiles.split(','):
            if mode not in ('home', 'share', 'retry', 'replay', 'denied', 'stall', 'reparse',
                            'job-home', 'job-share', 'job-stream', 'job-denied', 'job-wrapped', 'job-html', 'job-invalid',
                            'job-hls-denied-loader','job-hls-denied-native',
                            'job-cancel', 'job-stall', 'job-audio', 'job-audio-share', 'job-picker', 'job-hls', 'job-retry'):
                raise ValueError('Unknown profile')
            launch = {'executable_path': args.executable_path}
            if args.proxy_server:
                launch['proxy'] = {'server': args.proxy_server}
            browser = await playwright.chromium.launch(**launch)
            try:
                if args.diagnostic_matrix:
                    if mode != 'job-html':
                        raise ValueError('Use --profiles job-html for the mobile/clipboard matrix')
                    for i, locale in enumerate(('zh','zh-tw','en','ja','es','ru')):
                        await profile(browser,origin,mode,locale,320 if i%2 else 390,
                                      'denied' if i%2 else 'allowed',args.expected_build)
                        print('mobile diagnostic',locale,flush=True)
                else:
                    await profile(browser, origin, mode, expected_build=args.expected_build)
            finally:
                await browser.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--origin', default='http://127.0.0.1:8787')
    parser.add_argument('--executable-path')
    parser.add_argument('--production', action='store_true')
    parser.add_argument('--proxy-server', help='Optional configured Chromium proxy URL')
    parser.add_argument('--diagnostic-matrix', action='store_true')
    parser.add_argument('--expected-build', help='Expected clean compile-time git SHA in diagnostic reports')
    parser.add_argument('--profiles', default='home,share,retry,replay,denied,stall,reparse,job-home,job-share,job-stream,job-denied,job-invalid,job-cancel,job-stall,job-audio,job-audio-share,job-picker,job-hls,job-retry')
    asyncio.run(main(parser.parse_args()))
