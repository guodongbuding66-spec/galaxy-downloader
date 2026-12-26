"""Chromium: separate source tracks and partial engine status, six UI locales.
All URLs are intercepted, and the only audio source is generated silence.
"""
import argparse
import asyncio
import io
import json
import re
import wave
from pathlib import Path
from urllib.parse import urlsplit

from playwright.async_api import async_playwright, expect

ROOT=Path(__file__).resolve().parents[1]
SOURCE='https://fixture.invalid/owned-post'
VIDEO='https://fixture.invalid/owned-video.mp4'
AUDIO='https://fixture.invalid/owned-silent.wav'
with io.BytesIO() as output:
    with wave.open(output,'wb') as writer:
        writer.setparams((1,2,16000,0,'NONE','not compressed'))
        writer.writeframes(b'\0'*(16000*2*2))
    SILENCE=output.getvalue()
RETRY_NAMES={'zh':'重新检测','en':'Check again','zh-tw':'重新檢測','ja':'再確認','es':'Comprobar','ru':'Проверить'}
VERSION=re.search(r"LOCAL_ENGINE_REQUIRED_VERSION = '([^']+)'",(ROOT/'src/lib/local-engine.ts').read_text())[1]

async def main(origin, chromium, locales, widths, screenshots):
    results=[]
    async with async_playwright() as pw:
        browser=await pw.chromium.launch(executable_path=chromium)
        for lang in locales:
            labels=json.loads((ROOT/'src/lib/i18n/dictionaries'/f'{lang}.json').read_text())['result']
            for width in widths:
                ctx=await browser.new_context(viewport={'width':width,'height':844},service_workers='block')
                batch_ready=False
                errors=[]; hits=[]; status_hits=[]
                async def intercept(route):
                    u=urlsplit(route.request.url)
                    if u.hostname in ('localhost','127.0.0.1') and u.port in (17836,17837):
                        headers={'Access-Control-Allow-Origin':origin,'Access-Control-Allow-Methods':'GET,OPTIONS','Access-Control-Allow-Headers':'content-type','Access-Control-Allow-Private-Network':'true'}
                        if route.request.method=='OPTIONS': return await route.fulfill(status=204,headers=headers)
                        if u.path=='/status':
                            status_hits.append(batch_ready)
                            return await route.fulfill(json={'ok':True,'version':VERSION,'bridgeProtocol':5,'batchDownloadReady':batch_ready,'imageDownloads':True,'queueCapacity':16},headers=headers)
                        return await route.abort()
                    if route.request.url.startswith(origin+'/') and u.path=='/api/web-document':
                        return await route.fulfill(json={'success':True,'data':{'platform':'generic','url':SOURCE,'title':'Owned separate track QA','kind':'video','noteType':'video','videoAudioMode':'separate','downloadVideoUrl':VIDEO,'originDownloadVideoUrl':VIDEO,'downloadAudioUrl':AUDIO,'originDownloadAudioUrl':AUDIO,'mediaActions':{'video':'merge-then-download','audio':'direct-download'}}})
                    if route.request.url==AUDIO:
                        hits.append(AUDIO)
                        match=re.fullmatch(r'bytes=(\d+)-(\d*)',route.request.headers.get('range',''))
                        start=int(match[1]) if match else 0
                        end=min(int(match[2]),len(SILENCE)-1) if match and match[2] else len(SILENCE)-1
                        headers={'Content-Type':'audio/wav','Accept-Ranges':'bytes','Access-Control-Allow-Origin':'*','Cross-Origin-Resource-Policy':'cross-origin'}
                        if match:headers['Content-Range']=f'bytes {start}-{end}/{len(SILENCE)}'
                        return await route.fulfill(status=206 if match else 200,body=SILENCE[start:end+1],headers=headers)
                    if route.request.url.startswith(origin+'/') and route.request.method=='GET' and not u.path.startswith('/api/') and route.request.resource_type!='media':return await route.continue_()
                    return await route.abort()
                await ctx.route('**/*',intercept)
                pg=await ctx.new_page()
                pg.on('pageerror',lambda e:errors.append(str(e)))
                prefix=f'{lang}-{width}-separate'
                files=[]
                async def photo(name):
                    if screenshots:
                        name=prefix+'-'+name+'.png'
                        await pg.screenshot(path=str(screenshots/name))
                        files.append(name)
                try:
                    await pg.goto(origin+'/'+lang,wait_until='domcontentloaded')
                    partial=pg.locator('[data-engine-setup-status="limited"]')
                    await expect(partial).to_contain_text(VERSION+'+',timeout=12000)
                    assert '0.7.0' not in await partial.inner_text()
                    await photo('engine-partial')
                    # Status and actions are sibling sections in the responsive
                    # setup region. Use the exact localized accessible name,
                    # never an accidental button position or legacy nesting.
                    retry=pg.locator('[data-engine-setup-region]').get_by_role('button',name=RETRY_NAMES[lang],exact=True)
                    await expect(retry).to_have_count(1)
                    await expect(retry).to_be_enabled()
                    before_retry=len(status_hits)
                    assert before_retry and not any(status_hits)
                    batch_ready=True
                    await retry.click()
                    await expect(pg.locator('[data-engine-setup-status="ready"]')).to_contain_text(VERSION,timeout=12000)
                    assert any(status_hits[before_retry:]),status_hits
                    await photo('engine-ready')
                    await pg.locator('#url').fill(SOURCE)
                    await pg.locator('form button[type=submit]').first.click()
                    notice=pg.locator('[data-separate-preview-notice]')
                    await expect(notice).to_have_text(labels['separateTrackPreviewNotice'])
                    assert await pg.get_by_role('button',name=labels['playVideo'],exact=True).count()==0
                    btn=pg.get_by_role('button',name=labels['playAudio'],exact=True)
                    await expect(btn).to_be_visible()
                    await notice.scroll_into_view_if_needed()
                    await photo('notice')
                    await btn.focus();await pg.keyboard.press('Enter')
                    await pg.wait_for_function("Array.from(document.querySelectorAll('audio')).some(a=>a.readyState>=2 && a.currentTime>0.05)",timeout=10000)
                    await photo('audio')
                    assert hits and not errors and await pg.evaluate('document.documentElement.scrollWidth<=innerWidth'),(hits,errors)
                    result={'locale':lang,'width':width,'result':'PASS','playback':'actual generated silent audio track only','engine':'partial then confirmed ready','retryAccessibleName':RETRY_NAMES[lang],'limitedStatusRequests':before_retry,'readyStatusRequests':sum(status_hits[before_retry:]),'screens':files}
                    results.append(result);print(json.dumps(result,ensure_ascii=False),flush=True)
                finally:await ctx.close()
        await browser.close()
    if screenshots:(screenshots/'separate-readiness.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')
if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--origin',required=True);ap.add_argument('--chromium');ap.add_argument('--locales',default='zh,en,zh-tw,ja,es,ru');ap.add_argument('--widths',default='390,1366');ap.add_argument('--screens',type=Path);args=ap.parse_args()
    u=urlsplit(args.origin)
    if u.hostname not in ('localhost','127.0.0.1','::1') or u.scheme not in ('http','https') or u.path not in ('','/') or u.username or u.password or u.query or u.fragment:ap.error('loopback origin required')
    if args.screens:args.screens.mkdir(parents=True,exist_ok=True)
    asyncio.run(main(args.origin.rstrip('/'),args.chromium,args.locales.split(','),[int(w) for w in args.widths.split(',')],args.screens))
