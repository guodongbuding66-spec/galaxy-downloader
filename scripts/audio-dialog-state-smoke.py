"""True browser audio-dialog lifecycle gate, synthetic digital silence only.
Tests local extract/retry/merge, real cancelled download and fresh reopen,
and all six localized close labels. No external media request is allowed.
"""
from __future__ import annotations
import argparse,asyncio,hashlib,json,subprocess
from pathlib import Path
from urllib.parse import urlsplit,parse_qs
from playwright.async_api import async_playwright,expect

SOURCE='https://fixture.example.invalid/owned-silence'
MEDIA=SOURCE+'.mp4'
LANGS=('en','zh','zh-tw','ja','es','ru')
DICTIONARIES=Path(__file__).resolve().parents[1]/'src/lib/i18n/dictionaries'

def digest(data):return hashlib.sha256(data).hexdigest()
def make_fixtures(out):
    video=out/'owned-silence.mp4';audio=out/'owned-silence.wav'
    if not video.exists():subprocess.run(['ffmpeg','-nostdin','-v','error','-f','lavfi','-i','color=c=green:s=96x64:r=8','-f','lavfi','-i','anullsrc=r=16000:cl=mono','-t','2','-c:v','libx264','-pix_fmt','yuv420p','-c:a','aac',str(video)],check=True)
    if not audio.exists():subprocess.run(['ffmpeg','-nostdin','-v','error','-f','lavfi','-i','anullsrc=r=16000:cl=mono','-t','2','-c:a','pcm_s16le',str(audio)],check=True)
    return video.read_bytes(),audio.read_bytes()

async def run(args):
    origin=args.origin.rstrip('/');u=urlsplit(origin)
    assert u.scheme=='http' and u.hostname in ('127.0.0.1','localhost') and not u.path and not u.query and not u.fragment and not u.username
    out=Path(args.evidence);out.mkdir(parents=True,exist_ok=True)
    video,audio=make_fixtures(out)
    results=[]
    async with async_playwright() as p:
        browser=await p.chromium.launch(**({'executable_path':args.chromium} if args.chromium else {}),args=['--no-proxy-server','--disable-dev-shm-usage','--disable-background-networking','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1'])
        for lang in LANGS:
            strings=json.loads((DICTIONARIES/f'{lang}.json').read_text());c=strings['audioTool']
            ctx=await browser.new_context(viewport={'width':1366 if lang=='en' else 390,'height':844},accept_downloads=True,service_workers='block')
            page=await ctx.new_page();downloads=[];errors=[];requests=[];media_calls=[]
            page.on('download',lambda d:downloads.append(d));page.on('pageerror',lambda e:errors.append(str(e)))
            async def route(r):
                req=r.request;url=urlsplit(req.url);q=parse_qs(url.query)
                h={'Access-Control-Allow-Origin':'*','Access-Control-Expose-Headers':'Content-Length, Content-Range','Cross-Origin-Resource-Policy':'cross-origin'}
                if url.path in ('/api/web-document','/api/local-parse','/api/parse'):
                    return await r.fulfill(json={'success':True,'data':{'title':'Owned silent result','kind':'audio','noteType':'audio','url':SOURCE,'platform':'generic','videoAudioMode':'pure_music','downloadVideoUrl':MEDIA,'originDownloadVideoUrl':MEDIA,'mediaActions':{'video':'hide','audio':'extract-audio'}}},headers=h)
                if req.url==MEDIA or (url.path=='/api/download' and q.get('url',[None])[0] in (MEDIA,SOURCE)):
                    media_calls.append(req.url)
                    # First real fetch stays pending while the user closes.
                    if len(media_calls)==1:await asyncio.sleep(1.2)
                    try:return await r.fulfill(status=200,headers={**h,'Content-Type':'video/mp4','Content-Length':str(len(video))},body=video)
                    except Exception:
                        # Browser aborted the intentionally delayed first request.
                        if len(media_calls)!=1 and len(media_calls)!=2:raise
                        return
                if req.url.startswith(origin+'/') and not url.path.startswith('/api/'):
                    if req.method not in ('GET','HEAD'):requests.append(req.url);return await r.abort()
                    return await r.continue_()
                await r.abort()
            await ctx.route('**/*',route)
            try:
                await page.goto(origin+'/'+lang,wait_until='domcontentloaded')
                tools=page.get_by_role('button',name=c['triggerButton'],exact=True).first
                await tools.click(timeout=25000)
                dialog=page.get_by_role('dialog');await expect(dialog).to_be_visible()
                close=dialog.get_by_role('button',name=c['closeButton'],exact=True);await expect(close).to_be_visible()
                await page.screenshot(path=str(out/f'{lang}-localized-close.png'))
                if lang!='en':
                    local_picker=dialog.locator('input[type=file]')
                    local_start=dialog.get_by_role('button',name=c['submitButton'],exact=True)
                    await local_picker.set_input_files({'name':'invalid.mp4','mimeType':'video/mp4','buffer':b'not a media container'})
                    await local_start.click()
                    await expect(dialog.get_by_text(strings['errors']['downloadError'],exact=True)).to_be_visible(timeout=45000)
                    await expect(local_start).to_be_enabled()
                    await expect(local_picker).to_be_enabled()
                    assert not downloads and not errors and not requests
                    await page.screenshot(path=str(out/f'{lang}-localized-error.png'))
                    await close.click();await expect(dialog).to_have_count(0)
                    results.append({'locale':lang,'close':c['closeButton'],'generic_error':strings['errors']['downloadError'],'downloads':0,'page_errors':errors})
                    continue
                picker=dialog.locator('input[type=file]')
                start=dialog.get_by_role('button',name=c['submitButton'],exact=True)
                saved=[]
                async def complete(button,tag,suffix):
                    before=len(downloads)
                    async with page.expect_download(timeout=45000) as event:await button.click()
                    d=await event.value;assert len(downloads)==before+1
                    raw=Path(await d.path()).read_bytes();dest=out/(tag+'.'+suffix);dest.write_bytes(raw)
                    dur=float(subprocess.check_output(['ffprobe','-v','error','-show_entries','format=duration','-of','default=nw=1:nk=1',str(dest)]))
                    assert 1.8<=dur<=2.4,dur
                    await expect(dialog.get_by_text(c['statusCompleted'],exact=True)).to_be_visible()
                    await page.wait_for_timeout(2200)
                    await expect(dialog.get_by_text(c['statusCompleted'],exact=True)).to_be_visible()
                    await expect(button).to_be_enabled()
                    await page.screenshot(path=str(out/(tag+'.png')))
                    saved.append({'tag':tag,'name':d.suggested_filename,'bytes':len(raw),'sha256':digest(raw),'duration_seconds':dur})
                await picker.set_input_files({'name':'owned-silence.mp4','mimeType':'video/mp4','buffer':video})
                await complete(start,'local-first','mp3')
                await expect(picker).to_be_enabled()
                await complete(start,'local-repeat','mp3')
                assert saved[0]['sha256']==saved[1]['sha256']
                # Invalid bytes are accepted only to prove actual FFmpeg failure:
                # no output and a usable retry path.
                await picker.set_input_files({'name':'invalid.mp4','mimeType':'video/mp4','buffer':b'not a media container'})
                before=len(downloads);await start.click()
                await expect(start).to_be_enabled(timeout=45000)
                await expect(dialog.get_by_text(strings['errors']['downloadError'],exact=True)).to_be_visible(timeout=45000)
                assert len(downloads)==before;await expect(picker).to_be_enabled()
                await page.screenshot(path=str(out/'local-invalid.png'))
                await picker.set_input_files({'name':'owned-silence.mp4','mimeType':'video/mp4','buffer':video})
                await complete(start,'local-after-error','mp3')
                await dialog.get_by_role('tab',name=c['mergeTab'],exact=True).click()
                picks=dialog.locator('input[type=file]');await expect(picks).to_have_count(2)
                await picks.nth(0).set_input_files({'name':'owned-silence.mp4','mimeType':'video/mp4','buffer':video})
                await picks.nth(1).set_input_files({'name':'owned-silence.wav','mimeType':'audio/wav','buffer':audio})
                merge=dialog.get_by_role('button',name=c['mergeButton'],exact=True)
                await complete(merge,'local-merge','mp4')
                streams=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_entries','stream=codec_type','-of','json',str(out/'local-merge.mp4')]))
                assert {s['codec_type'] for s in streams['streams']}=={'video','audio'}
                # Close and reopen immediately; previous selection and terminal
                # state cannot be inherited by new toolbar session.
                await close.click();await tools.click()
                await expect(dialog).to_be_visible()
                await expect(dialog.get_by_role('tab',name=c['fileTab'])).to_have_attribute('aria-selected','true')
                await expect(dialog.get_by_text(c['statusIdle'],exact=True)).to_be_visible()
                await expect(dialog.get_by_role('button',name=c['submitButton'],exact=True)).to_be_disabled()
                await page.screenshot(path=str(out/'toolbar-fresh-reopen.png'))
                await close.click()
                # Real result action: pending remote response, close, reopen,
                # one new download; never save canceled or stale work.
                inp=page.locator('#url');await inp.fill(SOURCE);await page.locator('form').filter(has=inp).locator('button[type=submit]').click()
                action=page.get_by_role('button',name=strings['extractAudio']['button'],exact=True).first
                await action.click(timeout=20000);await expect(dialog).to_be_visible()
                for _ in range(100):
                    if media_calls:break
                    await page.wait_for_timeout(10)
                assert len(media_calls)==1
                before=len(downloads);await close.click();await action.click()
                await expect(dialog).to_be_visible()
                for _ in range(180):
                    if len(downloads)>before:break
                    await page.wait_for_timeout(250)
                assert len(downloads)==before+1 and len(media_calls)==2
                await expect(dialog.get_by_text(c['statusCompleted'],exact=True)).to_be_visible()
                await page.wait_for_timeout(2200)
                await expect(dialog.get_by_text(c['statusCompleted'],exact=True)).to_be_visible()
                assert len(downloads)==before+1 and not errors and not requests
                data=Path(await downloads[-1].path()).read_bytes()
                dest=out/'result-fresh-reopen.mp3';dest.write_bytes(data)
                duration=float(subprocess.check_output(['ffprobe','-v','error','-show_entries','format=duration','-of','default=nw=1:nk=1',str(dest)]))
                assert 1.8<=duration<=2.4
                saved.append({'tag':'result-fresh-reopen','name':downloads[-1].suggested_filename,'bytes':len(data),'sha256':digest(data),'duration_seconds':duration})
                await page.screenshot(path=str(out/'result-fresh-reopen.png'))
                results.append({'locale':lang,'close':c['closeButton'],'generic_error':strings['errors']['downloadError'],'downloads':saved,'remote_requests':len(media_calls),'page_errors':errors,'unexpected_posts':requests})
            except Exception:
                await page.screenshot(path=str(out/f'{lang}-FAIL.png'));print((await page.locator('body').inner_text())[-2500:],flush=True);raise
            finally:await ctx.close()
        await browser.close()
    assert len(results)==6 and len(results[0]['downloads'])==5
    (out/'report.json').write_text(json.dumps({'browser':'chromium','synthetic_video_sha':digest(video),'synthetic_audio_sha':digest(audio),'cases':results},ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(results,ensure_ascii=False),flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--origin',required=True);p.add_argument('--evidence',required=True);p.add_argument('--chromium')
    asyncio.run(run(p.parse_args()))
