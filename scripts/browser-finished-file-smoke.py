"""Exercise the real browser fallback from the Chinese production UI, no local engine.
Requires FFmpeg/ffprobe and Playwright Chromium. Only generated colour and digital
silence are used. No resolver or external media URL ever reaches a network.
The engine worker, core JS/WASM, and their real response headers are NOT mocked.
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


async def smoke(args):
    origin = args.origin.rstrip('/')
    site = urlsplit(origin)
    if site.scheme not in ['http', 'https'] or not site.netloc or site.path:
        raise ValueError('Use an origin, not a page or file URL')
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
                for cancel in [False, True]:
                    context = await browser.new_context(service_workers='block', accept_downloads=True)
                    page = await context.new_page()
                    hold = asyncio.Event()
                    release = asyncio.Event()
                    cores, workers, media, downloads, errors, external_core = [], [], [], [], [], []
                    page.on('worker', lambda w: workers.append(w.url))
                    page.on('pageerror', lambda err: errors.append(str(err)))
                    page.on('download', lambda d: downloads.append(d))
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
                            return await r.fulfill(body=f.read_bytes() if req.method != 'HEAD' else b'',
                                                   headers={**cors, 'content-type': known + '/mp4'})
                        if (u.scheme, u.netloc) != (site.scheme, site.netloc):
                            if 'ffmpeg' in req.url:
                                external_core.append(req.url)
                            return await r.abort()
                        # Only normal product UI and its static assets may reach the origin.
                        if u.path.startswith('/ffmpeg-core/'):
                            cores.append(u.path)
                            if cancel and not hold.is_set() and u.path.endswith('/ffmpeg-core.js'):
                                hold.set()
                                await release.wait()
                                try:
                                    return await r.continue_()
                                except BrowserError:
                                    return  # expected when an aborted attempt finishes
                        if u.path == '/zh' or u.path.startswith(('/assets/', '/ffmpeg-core/', '/icons/', '/fonts/')):
                            return await r.continue_()
                        return await r.abort()
                    await context.route('**/*', route)
                    try:
                        await page.goto(origin + '/zh', wait_until='domcontentloaded', timeout=90000)
                        inp = page.locator('#url')
                        await inp.fill(source, timeout=90000)
                        await page.locator('form').filter(has=inp).locator('button[type=submit]').click()
                        start = page.get_by_role('button', name='浏览器备用下载', exact=True)
                        if cancel:
                            await start.click()
                            await asyncio.wait_for(hold.wait(), timeout=30)
                            await page.get_by_role('button', name='取消处理', exact=True).click()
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
                        print(json.dumps({'case': 'cancel-retry' if cancel else 'cold-start',
                                          'bytes': output.stat().st_size, 'sha256': hashlib.sha256(output.read_bytes()).hexdigest(),
                                          'tracks': ['h264 96x96', 'aac mono 16000Hz'], 'externalCore': external_core,
                                          'worker': urlsplit(mux).path, 'downloads': len(downloads)}), flush=True)
                    finally:
                        release.set()
                        await context.close()
            finally:
                await browser.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--origin', default='http://127.0.0.1:8787')
    parser.add_argument('--chromium')
    parser.add_argument('--use-env-proxy', action='store_true')
    asyncio.run(smoke(parser.parse_args()))
