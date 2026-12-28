"""Actual raw compatibility downloads using local colour/silence only, never external media."""
import argparse
import asyncio
import hashlib
from pathlib import Path
import json
import subprocess
import tempfile
from urllib.parse import urlsplit

from playwright.async_api import async_playwright
from qa_evidence import capture, capture_failure


def ff(*args):
    return subprocess.check_output(['ffmpeg','-nostdin','-v','error',*args],timeout=20)


async def main(args):
    origin = args.origin.rstrip('/')
    assert urlsplit(origin).hostname in ('127.0.0.1','localhost')
    base = 'https://fixture.example.invalid/'
    source, manifest, map_url, segment = [base+x for x in ('post','list.m3u8','api/hls-proxy?init','api/hls-proxy?media')]
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        ts_file, mp4_file = folder/'source.ts', folder/'source.mp4'
        ff('-f','lavfi','-i','color=c=red:s=96x96:r=8','-f','lavfi','-i','anullsrc=r=16000:cl=mono','-t','3',
           '-c:v','libx264','-pix_fmt','yuv420p','-c:a','aac','-b:a','32k','-f','mpegts',str(ts_file))
        ff('-f','lavfi','-i','color=c=red:s=96x96:r=8','-f','lavfi','-i','anullsrc=r=16000:cl=mono','-t','3',
           '-c:v','libx264','-pix_fmt','yuv420p','-c:a','aac','-b:a','32k','-movflags','+frag_keyframe+empty_moov','-f','mp4',str(mp4_file))
        ts, mp4 = ts_file.read_bytes(), mp4_file.read_bytes()
        pos = mp4.index(b'moof')-4
        init, fragment = mp4[:pos], mp4[pos:]
        async with async_playwright() as p:
            browser = await p.chromium.launch(executable_path=args.chromium)
            for case in args.cases.split(','):
                assert case in ('ts','fmp4','ts-mismatch','map-mismatch','fragment-mismatch','wrong-range','ts-whole-206','ts-partial-206','child-partial-206')
                mp4_expected = case.startswith(('fmp4','map-','fragment-'))
                negative = case not in ('ts','fmp4','ts-whole-206')
                playlist = '#EXTM3U\n#EXT-X-VERSION:6\n#EXT-X-TARGETDURATION:4\n'
                if mp4_expected: playlist += f'#EXT-X-MAP:URI="{map_url}"\n'
                if case == 'wrong-range': playlist += f'#EXT-X-BYTERANGE:{len(ts)}@{len(ts)}\n'
                playlist += '#EXTINF:3,\n'+segment+'\n#EXT-X-ENDLIST\n'
                expected = mp4 if mp4_expected else ts
                context = await browser.new_context(service_workers='block',accept_downloads=True,viewport={'width':390,'height':844})
                # Exercise the browser's actual download, not a fake save picker;
                # observe blob MIME without replacing the real URL implementation.
                await context.add_init_script("""delete window.showOpenFilePicker; delete window.showSaveFilePicker;
                    const orig=URL.createObjectURL; window.qaBlobTypes=[];
                    URL.createObjectURL=function(item){if(item instanceof Blob)window.qaBlobTypes.push(item.type);return orig.call(this,item)}""")
                page = await context.new_page()
                requests, downloads, errors, child_calls = [],[],[],[]
                page.on('download',lambda d: downloads.append(d))
                page.on('pageerror',lambda e: errors.append(str(e)))
                async def intercept(r):
                    url=r.request.url
                    bits=urlsplit(url)
                    cors={'Access-Control-Allow-Origin':'*','Cross-Origin-Resource-Policy':'cross-origin'}
                    if bits.path=='/api/web-document':
                        return await r.fulfill(json={'success':True,'data':{
                            'id':'hls-format-fixture','sourceUrl':source,'title':'Generated color test','platform':'web',
                            'kind':'video','noteType':'video','duration':3,'videoAudioMode':'muxed',
                            'mediaActions':{'video':'browser-hls-download','audio':'hide'},
                            'downloadVideoUrl':manifest,'originDownloadVideoUrl':manifest}},headers=cors)
                    if url==manifest and case=='child-partial-206':
                        return await r.fulfill(content_type='application/vnd.apple.mpegurl',body='#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=200000\n'+base+'api/hls-proxy?child\n',headers=cors)
                    if url==base+'api/hls-proxy?child':
                        child_calls.append(url)
                        body=playlist.replace('#EXT-X-ENDLIST\n','')
                        return await r.fulfill(status=206,content_type='application/vnd.apple.mpegurl',body=body,headers={**cors,
                            'Content-Range':f'bytes 0-{len(body)-1}/{len(playlist)+5}','Access-Control-Expose-Headers':'Content-Range'})
                    if url==manifest:
                        return await r.fulfill(content_type='application/vnd.apple.mpegurl',body=playlist,headers=cors)
                    if url in (map_url,segment):
                        requests.append(url)
                        if url==map_url:
                            payload = ts if case=='map-mismatch' else init
                        else:
                            payload = ts if case in ('fragment-mismatch','ts','wrong-range') else (
                                fragment if case in ('fmp4','map-mismatch','ts-mismatch') else expected)
                        headers={**cors,'Content-Type':'application/octet-stream'}
                        if case in ('ts-whole-206','ts-partial-206'):
                            assert 'range' not in r.request.headers
                            if case=='ts-partial-206':
                                payload=ts[:(len(ts)//(2*188))*188]
                            headers.update({'Content-Range':f'bytes 0-{len(payload)-1}/{len(ts)}','Access-Control-Expose-Headers':'Content-Range'})
                        if case=='wrong-range':
                            headers.update({'Content-Range':f'bytes 0-{len(ts)-1}/{len(ts)*2}',
                                            'Access-Control-Expose-Headers':'Content-Range'})
                        return await r.fulfill(status=206 if case in ('wrong-range','ts-whole-206','ts-partial-206') else 200,body=payload,headers=headers)
                    if url.startswith(origin+'/') and (bits.path in ('/zh', '/zh.rsc') or bits.path.startswith(('/assets/','/ffmpeg-core/','/icons/','/fonts/'))):
                        return await r.continue_()
                    return await r.abort()
                await context.route('**/*',intercept)
                try:
                    await page.goto(origin+'/zh',wait_until='domcontentloaded')
                    await page.locator('#url').fill(source)
                    await page.locator('form').filter(has=page.locator('#url')).locator('button[type=submit]').click()
                    await page.get_by_role('button',name='浏览器下载',exact=True).click(timeout=30000)
                    start=page.get_by_role('button',name='在浏览器下载',exact=True)
                    if case=='child-partial-206':
                        await page.get_by_role('alert').filter(has_text='下载失败，请重试。').wait_for(timeout=30000)
                        assert len(child_calls)==1 and not requests and not errors and not downloads
                        assert await page.get_by_role('button',name='重试',exact=True).is_enabled()
                        await capture(page, 'hls-container',case,outcome='EXPECTED_REJECTION',checks={'downloads':0,'requests':0,'childRequests':1,'pageErrors':0,'retryAvailable':True})
                        print(case,'no segment admission',flush=True)
                        continue
                    await start.wait_for()
                    label = 'fMP4 (.mp4)' if mp4_expected else 'MPEG-TS (.ts)'
                    await page.get_by_text(label,exact=False).wait_for()
                    assert not requests, requests # No added source-media format probe.
                    if negative:
                        await start.click()
                        message = '下载失败，请重试。' if case in ('wrong-range','ts-partial-206') else '实际分段格式与预期不符或不受支持'
                        await page.get_by_role('alert').filter(has_text=message).wait_for(timeout=30000)
                        assert not downloads and not errors
                        if case=='ts-partial-206': assert requests==[segment]
                        assert not await page.get_by_text('100%',exact=True).count()
                        assert await page.get_by_role('button',name='重试',exact=True).is_enabled()
                        print(case,'no download','requests',len(requests),flush=True)
                        await capture(page, 'hls-container', case, outcome='EXPECTED_REJECTION', checks={'downloads':0,'requests':len(requests),'pageErrors':len(errors),'retryAvailable':True})
                    else:
                        async with page.expect_download(timeout=40000) as pending:
                            await start.click()
                        d=await pending.value
                        extension='.mp4' if mp4_expected else '.ts'
                        assert d.suggested_filename.endswith(extension), d.suggested_filename
                        output=folder/('output'+extension)
                        await d.save_as(output)
                        assert output.read_bytes()==expected
                        probe=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_entries','format=format_name','-of','json',str(output)]))
                        assert ('mp4' if mp4_expected else 'mpegts') in probe['format']['format_name']
                        ff('-xerror','-i',str(output),'-f','null','-')
                        assert ('video/mp4' if mp4_expected else 'video/mp2t') in await page.evaluate('window.qaBlobTypes')
                        assert len(downloads)==1 and len(requests)==(2 if mp4_expected else 1) and not errors
                        print(case,d.suggested_filename,len(expected),hashlib.sha256(expected).hexdigest(),probe['format'],flush=True)
                        await capture(page, 'hls-container', case, checks={'actualDownload':True,'bytes':len(expected),'sha256':hashlib.sha256(expected).hexdigest(),'container':probe['format']['format_name'],'fullDecode':True,'filename':d.suggested_filename,'pageErrors':len(errors)})
                except Exception as error:
                    await capture_failure(page,'hls-container',case,error)
                    raise
                finally:
                    await context.close()
            await browser.close()


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--origin',default='http://127.0.0.1:8787')
    parser.add_argument('--chromium')
    parser.add_argument('--cases',default='ts,fmp4,ts-mismatch,map-mismatch,fragment-mismatch,wrong-range,ts-whole-206,ts-partial-206,child-partial-206')
    asyncio.run(main(parser.parse_args()))
