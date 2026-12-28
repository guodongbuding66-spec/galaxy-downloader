"""Exercise the real final-export UI using isolated, generated, silent HLS test data."""
import argparse
import asyncio
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
from urllib.parse import urlsplit, parse_qs

from playwright.async_api import async_playwright
from qa_evidence import capture, capture_failure


def ff(*args):
    return subprocess.check_output(['ffmpeg', '-nostdin', '-v', 'error', *args], timeout=20)


async def main(args):
    origin = args.origin.rstrip('/')
    assert urlsplit(origin).hostname in ('127.0.0.1', 'localhost')
    fixture = 'https://fixture.example.invalid/'
    src, manifest, segment = fixture+'post', fixture+'list.m3u8', fixture+'colors.ts'
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        pieces = {}
        for color in ('red', 'blue'):
            f = folder / (color+'.ts')
            ff('-f','lavfi','-i','color=c='+color+':s=96x96:r=8', '-f','lavfi','-i','anullsrc=r=16000:cl=mono',
               '-t','3','-c:v','libx264','-pix_fmt','yuv420p','-c:a','aac','-b:a','32k','-f','mpegts',str(f))
            pieces[color] = f.read_bytes()
        assert len(pieces['red']) == len(pieces['blue'])
        n = len(pieces['red'])
        # The playlist specifically asks for the RED second piece of blue+red.
        playlist = f'#EXTM3U\n#EXT-X-VERSION:4\n#EXT-X-TARGETDURATION:3\n#EXTINF:3,\n#EXT-X-BYTERANGE:{n}@{n}\n{segment}\n#EXT-X-ENDLIST\n'
        async with async_playwright() as p:
            browser = await p.chromium.launch(executable_path=args.chromium)
            for case in args.cases.split(','):
                assert case in ('right', 'wrong', 'ignored', 'hidden', 'short', 'malformed', 'malformed-offset', 'whole-206', 'partial-whole-206')
                whole = case in ('whole-206','partial-whole-206')
                successful = case in ('right','whole-206')
                context = await browser.new_context(service_workers='block',accept_downloads=True)
                page = await context.new_page()
                calls, ranges, downloads, errors = [], [], [], []
                page.on('pageerror',lambda e: errors.append(str(e)))
                page.on('download',lambda d: downloads.append(d))
                async def intercept(route):
                    req = route.request
                    bits = urlsplit(req.url)
                    query = parse_qs(bits.query)
                    cors = {'Access-Control-Allow-Origin':'*', 'Cross-Origin-Resource-Policy':'cross-origin'}
                    if bits.path == '/api/web-document':
                        return await route.fulfill(status=200,json={'success':True,'data':{
                            'id':'generated-range-fixture','sourceUrl':src,'title':'Generated colour range QA','platform':'web',
                            'kind':'video','noteType':'video','duration':3,'videoAudioMode':'muxed',
                            'downloadVideoUrl':manifest,'originDownloadVideoUrl':manifest}},headers=cors)
                    if req.url == manifest:
                        return await route.fulfill(status=200,content_type='application/vnd.apple.mpegurl',body=playlist.replace(f'#EXT-X-BYTERANGE:{n}@{n}\n','') if whole else playlist.replace(f'{n}@{n}',f'0@{n}') if case=='malformed' else playlist.replace(f'{n}@{n}',f'{n}@null') if case=='malformed-offset' else playlist,headers=cors)
                    if req.url == segment or bits.path == '/api/download' and query.get('url')==[segment]:
                        if req.method == 'OPTIONS':
                            return await route.fulfill(status=204,headers={**cors,'Access-Control-Allow-Headers':'Range','Access-Control-Allow-Methods':'GET,OPTIONS'})
                        ranges.append(req.headers.get('range'))
                        body = pieces['red'] if successful else pieces['blue']
                        if case == 'short': body = body[:-188]
                        start = 0 if case == 'wrong' or whole else n
                        headers = {**cors,'Content-Type':'video/mp2t'}
                        resource_size = n if case=='whole-206' else 2*n
                        if case != 'ignored': headers['Content-Range'] = f'bytes {start}-{start+n-1}/{resource_size}'
                        if case != 'hidden': headers['Access-Control-Expose-Headers'] = 'Content-Range'
                        return await route.fulfill(status=200 if case=='ignored' else 206,body=body,headers=headers)
                    if req.url.startswith(origin+'/') and (bits.path in ('/zh', '/zh.rsc') or bits.path.startswith(('/assets/','/ffmpeg-core/','/icons/','/fonts/'))):
                        return await route.continue_()
                    calls.append(bits.path)
                    return await route.abort()
                await context.route('**/*',intercept)
                try:
                    await page.goto(origin+'/zh',wait_until='domcontentloaded')
                    inp = page.locator('#url')
                    await inp.fill(src)
                    await page.locator('form').filter(has=inp).locator('button[type=submit]').click()
                    start = page.get_by_role('button',name='浏览器备用下载',exact=True)
                    await start.click(timeout=30000)
                    if args.demonstrate_baseline or successful:
                        async with asyncio.timeout(70):
                            while not downloads: await asyncio.sleep(.05)
                        result = folder / 'result.mp4'
                        await downloads[0].save_as(result)
                        ff('-xerror','-i',str(result),'-f','null','-')
                        decoded = ff('-i',str(result),'-vframes','1','-f','rawvideo','-pix_fmt','rgb24','-')
                        rgb = tuple(decoded[:3])
                        correct = rgb[0] > 230 and rgb[2] < 30
                        probe = json.loads(subprocess.check_output(['ffprobe','-v','error','-show_entries','stream=codec_name,duration','-of','json',str(result)]))
                        print(case, len(result.read_bytes()), hashlib.sha256(result.read_bytes()).hexdigest(), rgb, probe,flush=True)
                        assert bool(correct) == successful
                    else:
                        await page.get_by_role('alert').filter(has_text='来源未返回完整的媒体文件').first.wait_for(timeout=20000)
                        assert not downloads and await start.is_enabled()
                        assert not await page.get_by_text('100%',exact=True).count()
                    assert ranges==([] if case.startswith('malformed') else [None] if whole else [f'bytes={n}-{2*n-1}']) and not errors, (calls,ranges,errors)
                    print(case, 'requests',len(ranges),'downloads',len(downloads),flush=True)
                    if not args.demonstrate_baseline:
                        proof={'requests':len(ranges),'downloads':len(downloads),'pageErrors':len(errors)}
                        if successful: proof.update(bytes=len(result.read_bytes()),sha256=hashlib.sha256(result.read_bytes()).hexdigest(),firstFrameRgb=rgb,fullDecode=True)
                        await capture(page,'hls-range',case,outcome='PASS' if successful else 'EXPECTED_REJECTION',checks=proof)
                except Exception as error:
                    await capture_failure(page,'hls-range',case,error)
                    raise
                finally:
                    await context.close()
            await browser.close()


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--origin',default='http://127.0.0.1:8787')
    parser.add_argument('--chromium')
    parser.add_argument('--cases',default='right,wrong,ignored,hidden,short,malformed,malformed-offset,whole-206,partial-whole-206')
    parser.add_argument('--demonstrate-baseline',action='store_true')
    asyncio.run(main(parser.parse_args()))
