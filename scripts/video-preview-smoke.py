"""Exercise actual homepage and share-player entry points without fetching real media.

Fixture: ffmpeg -f lavfi -i color=c=cyan:s=64x48:r=10:d=2 -an -c:v libvpx preview-silent.webm
Only the chosen app's HTML/static assets pass through. Never call a parser or source site.
"""
import argparse
import asyncio
from pathlib import Path
import re
from urllib.parse import urlencode, urlsplit

from playwright.async_api import async_playwright


PRODUCTION = 'https://galaxy-downloader.guodongbuding66.workers.dev'
SOURCE = 'https://post.example.invalid/watch/qa'
MEDIA = 'https://fixture.example.invalid/silent.webm'
CLIP = (Path(__file__).resolve().parents[1] / 'fixtures/preview-silent.webm').read_bytes()


async def profile(browser, origin, mode):
    context = await browser.new_context(service_workers='block')
    page = await context.new_page()
    errors, hits = [], []
    page.on('pageerror', lambda exc: errors.append(str(exc)))
    broken = mode in ('retry', 'replay', 'denied', 'stall')
    stalled = asyncio.Event()

    async def intercept(route):
        url = urlsplit(route.request.url)
        if route.request.url.startswith(origin + '/') and url.path == '/api/web-document':
            return await route.fulfill(json={'success': True, 'data': {
                'title': 'Synthetic video QA', 'platform': 'generic', 'url': SOURCE, 'kind': 'video',
                'videoAudioMode': 'muxed', 'mediaActions': {'video': 'direct-download', 'audio': 'extract-audio'},
                'downloadVideoUrl': 'https://job.example.invalid/api/download?url=fixture&type=video',
                'originDownloadVideoUrl': MEDIA, 'downloadAudioUrl': None, 'originDownloadAudioUrl': None
            }})
        if url.path == '/api/download':
            hits.append('job')
            return await route.fulfill(status=200, json={'success': False, 'message': 'Synthetic job, not a media stream'})
        if route.request.url == MEDIA:
            hits.append('clip')
            if mode == 'stall':
                await stalled.wait()
                return
            if broken:
                return await route.fulfill(status=403 if mode == 'denied' else 200, content_type='text/plain', body='No video')
            match = re.fullmatch(r'bytes=(\d+)-(\d*)', route.request.headers.get('range', ''))
            start = int(match[1]) if match else 0
            end = min(int(match[2]), len(CLIP) - 1) if match and match[2] else len(CLIP) - 1
            headers = {'Content-Type': 'video/webm', 'Accept-Ranges': 'bytes', 'Cache-Control': 'no-store',
                       'Cross-Origin-Resource-Policy': 'cross-origin'}
            if match:
                headers['Content-Range'] = f'bytes {start}-{end}/{len(CLIP)}'
            return await route.fulfill(status=206 if match else 200, headers=headers, body=CLIP[start:end + 1])
        # Never load arbitrary media from the app origin either. Only page HTML,
        # app bundles, fonts, icons and their navigation dependencies are needed.
        if (route.request.url.startswith(origin + '/') and route.request.method == 'GET'
                and not url.path.startswith('/api/') and route.request.resource_type not in ('media', 'websocket')
                and (url.path in ('/zh', '/zh/play') or url.path.startswith(('/assets/', '/icons/', '/_next/', '/@', '/node_modules/', '/src/'))
                     or url.path in ('/favicon.ico', '/favicon.svg', '/manifest.json', '/manifest.webmanifest')
                     or url.path.endswith('.rsc'))):
            return await route.continue_()
        return await route.abort()

    try:
        await context.route('**/*', intercept)
        query = urlencode({'play': SOURCE, 'autoplay': '1'})
        await page.goto(f'{origin}/zh/play?{query}' if mode == 'share' else f'{origin}/zh', wait_until='domcontentloaded')
        if mode != 'share':
            await page.locator('#url').fill(SOURCE)
            await page.locator('form button[type=submit]').first.click()
            await page.get_by_role('button', name='播放视频', exact=True).click(timeout=45000)
        if broken:
            await page.get_by_text('未能加载视频。', exact=False).wait_for(timeout=35000)
            assert hits and set(hits) == {'clip'}, hits
            if mode in ('denied', 'stall'):
                assert not errors, errors
                print(mode, 'honest failure, no alternate request', flush=True)
                return
            broken = False
            await page.get_by_role('button', name='播放视频' if mode == 'replay' else '重试', exact=True).click()
        await page.wait_for_function('document.querySelector("video")?.currentTime > 0.15', timeout=15000)
        info = await page.locator('video').evaluate('v => [v.currentSrc, v.videoWidth, v.videoHeight, v.currentTime]')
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
            if mode not in ('home', 'share', 'retry', 'replay', 'denied', 'stall'):
                raise ValueError('Unknown profile')
            launch = {'executable_path': args.executable_path}
            if args.proxy_server:
                launch['proxy'] = {'server': args.proxy_server}
            browser = await playwright.chromium.launch(**launch)
            try:
                await profile(browser, origin, mode)
            finally:
                await browser.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--origin', default='http://127.0.0.1:8787')
    parser.add_argument('--executable-path')
    parser.add_argument('--production', action='store_true')
    parser.add_argument('--proxy-server', help='Optional configured Chromium proxy URL')
    parser.add_argument('--profiles', default='home,share,retry,replay,denied,stall')
    asyncio.run(main(parser.parse_args()))
