"""R38 candidate regression: actual result UI + controlled loopback ACK.

No platform/media requests, no real downloads. Keep the same assertion set on
the old production bundle and the repaired candidate. Screenshots are raw.
"""
import argparse
import asyncio
import json
from pathlib import Path
from urllib.parse import urlsplit
from playwright.async_api import async_playwright,expect

SOURCE='https://fixture.invalid/owned-post'
TITLE='Owned fixture · Long original title ' + 'abcdefghij '*20 + 'END-OWNED-TITLE'
BASE={'ok':True,'version':'1.7.0','bridgeProtocol':5,'batchDownloadReady':True,'queueCapacity':25,'queuedJobs':[],'state':'ready','busy':False,'progress':0,'coverSidecar':False}
PARSE={'success':True,'data':{'platform':'generic','url':SOURCE,'title':TITLE,'kind':'video','noteType':'video','videoAudioMode':'separate','downloadVideoUrl':'https://fixture.invalid/owned-video.mp4','originDownloadVideoUrl':'https://fixture.invalid/owned-video.mp4','downloadAudioUrl':'https://fixture.invalid/owned-silent.wav','originDownloadAudioUrl':'https://fixture.invalid/owned-silent.wav','mediaActions':{'video':'merge-then-download','audio':'direct-download'}}}
LOCALES={
'en':(1366,'Open folder','Advanced local download','Skip previously downloaded','Download finished file','No reliable confirmation. The action may already have taken effect. Check the local engine before repeating it.'),
'zh':(320,'打开文件夹','高级本机下载','跳过已下载内容','下载最终成品','未收到可靠回执。操作可能已生效，请先核对本地引擎状态，不要直接再次执行。'),
'zh-tw':(320,'開啟資料夾','進階本機下載','略過已下載內容','下載最終成品','未收到可靠回執。操作可能已生效，請先確認本機引擎狀態，不要直接再次執行。'),
'ja':(390,'フォルダーを開く','高度なローカル保存','ダウンロード済みをスキップ','完成ファイルを保存','操作結果を確認できません。すでに処理された可能性があるため、再実行前にローカルエンジンの状態を確認してください。'),
'es':(390,'Abrir carpeta','Descarga local avanzada','Omitir lo ya descargado','Descargar archivo final','No se confirmó el resultado. La acción puede haberse aplicado. Comprueba el motor local antes de repetirla.'),
'ru':(320,'Открыть папку','Расширенная локальная загрузка','Пропускать уже загруженное','Скачать итоговый файл','Подтверждение не получено. Действие могло выполниться. Проверьте состояние локального движка, прежде чем повторять его.'),
}
RECT_JS="""(e)=>{const r=e.getBoundingClientRect(),x=r.left+r.width/2,y=r.top+r.height/2,hit=document.elementFromPoint(x,y);return{x,y,w:r.width,h:r.height,hit:!!hit&&(hit===e||e.contains(hit)),interceptor:hit?.closest('[data-sonner-toast]')?.dataset.type||null,focus:document.activeElement===e||e.contains(document.activeElement),scrollY:window.scrollY}}"""
OVERLAP_JS="""(e,y)=>{const r=e.getBoundingClientRect();window.scrollTo({top:scrollY+r.top+r.height/2-y,behavior:'instant'});}"""
SIZE_JS="""e=>({width:e.clientWidth,scrollWidth:e.scrollWidth,height:e.clientHeight,scrollHeight:e.scrollHeight,wordWrap:getComputedStyle(e).whiteSpace,overflow:getComputedStyle(e).overflow,text:e.textContent})"""

async def verify(args):
    results=[]
    async with async_playwright() as pw:
        browser=await pw.chromium.launch(executable_path=args.chromium,args=['--disable-background-networking','--disable-component-update','--disable-sync','--no-proxy-server','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1'])
        for locale in args.locales.split(','):
            width,folder,adv,skip,launch,warning=LOCALES[locale]
            ctx=await browser.new_context(viewport={'width':width,'height':844},service_workers='block',has_touch=width<600)
            posts=[];cancels=[];errors=[];captures=[];checks={};mode='lost';status=dict(BASE)
            async def route(r):
                u=urlsplit(r.request.url)
                if u.hostname in ('localhost','127.0.0.1') and u.port in (17836,17837):
                    cors={'access-control-allow-origin':args.origin,'access-control-allow-methods':'GET,POST,OPTIONS','access-control-allow-headers':'content-type','access-control-allow-private-network':'true'}
                    if r.request.method=='OPTIONS':return await r.fulfill(status=204,headers=cors)
                    if u.port==17836 and u.path=='/status' and r.request.method=='GET':return await r.fulfill(json=status,headers=cors)
                    if u.port==17836 and u.path=='/download' and r.request.method=='POST':
                        # The fixture records the side effect before dropping
                        # the ACK. An automatic or accidental retry is detectable.
                        posts.append(r.request.post_data_json)
                        if mode=='accept':return await r.fulfill(status=202,json={'ok':True,'accepted':True,'code':'ACCEPTED','message':'Owned fixture accepted'},headers=cors)
                        if mode=='reject':return await r.fulfill(status=400,json={'ok':False,'accepted':False,'code':'BAD_REQUEST','message':'OWNED-FIXTURE-REJECTED'},headers=cors)
                        return await r.abort('connectionreset')
                    if u.port==17836 and u.path=='/cancel' and r.request.method=='POST':
                        cancels.append('/cancel')
                        status.update(state='cancelled',busy=False)
                        return await r.fulfill(json={'ok':True},headers=cors)
                    return await r.abort()
                if r.request.url.startswith(args.origin+'/') and u.path=='/api/web-document':return await r.fulfill(json=PARSE)
                if r.request.url.startswith(args.origin+'/') and r.request.method=='GET' and not u.path.startswith('/api/') and r.request.resource_type!='media':return await r.continue_()
                return await r.abort()
            await ctx.route('**/*',route)
            page=await ctx.new_page();page.on('pageerror',lambda error:errors.append(str(error)))
            async def snap(name):
                name=f'{locale}-{name}.png';await page.screenshot(path=str(args.screens/name));captures.append(name)
            try:
                await page.goto(args.origin+'/'+locale,wait_until='domcontentloaded',timeout=60000)
                await expect(page.locator('section[aria-label$="alt+T"]')).to_be_attached(timeout=12000)
                await page.locator('#url').fill(SOURCE)
                await page.locator('form button[type=submit]').first.click()
                card=page.locator('section').filter(has=page.get_by_role('button',name=folder,exact=True)).last
                await expect(card).to_be_visible(timeout=30000)
                summary=card.locator('summary').filter(has_text=adv).last
                await expect(summary).to_be_visible()
                notification=page.locator('[data-sonner-toast][data-type=success][data-mounted=true]').last
                inline=page.locator('[data-parse-success-status]')
                # The repair should provide an inline announcement in the
                # result flow; old builds instead show a fixed floating toast.
                await page.wait_for_function("document.querySelector('[data-parse-success-status]') || document.querySelector('[data-sonner-toast][data-type=success][data-mounted=true]')",timeout=5000)
                checks['inlineParseStatus']=await inline.count()==1 and (
                    await inline.get_attribute('role')=='status' or await inline.get_attribute('aria-live')=='polite') and bool((await inline.inner_text()).strip())
                await asyncio.sleep(.12)
                if await notification.count() and await notification.is_visible():
                    nrect=await notification.bounding_box()
                    y=nrect['y']+nrect['height']/2
                else:
                    nrect=None;y=780
                checks['parseToastAbsent']=nrect is None
                await summary.evaluate(OVERLAP_JS,y)
                # Real pointer hit test and click, no force or Playwright
                # actionability wait that would conceal a blocking toast.
                hit=await summary.evaluate(RECT_JS)
                await snap('parse-next-control')
                await page.mouse.click(hit['x'],hit['y'])
                await asyncio.sleep(.1)
                opened=await summary.evaluate("e=>e.closest('details').open")
                checks['pointerNextControl']=hit['hit'] and opened
                # From the preceding real focusable control, use Tab to reach
                # the target rather than relying on programmatic focus alone.
                previous=card.get_by_role('checkbox',name=__import__('re').compile(__import__('re').escape(skip)))
                await previous.focus()
                await page.keyboard.press('Tab')
                await summary.evaluate(OVERLAP_JS,y)
                focused=await summary.evaluate(RECT_JS)
                checks['keyboardFocusVisible']=focused['focus'] and focused['hit']
                await snap('parse-keyboard-focus')
                if opened:await summary.press('Enter')
                # Once initial feedback has cleared, deliberately request one
                # local job whose bridge acknowledgement is lost.
                await page.mouse.move(0,0)
                await page.locator('[data-sonner-toast][data-type=success]').last.wait_for(state='detached',timeout=6000)
                button=card.get_by_role('button',name=launch,exact=True)
                await expect(button).to_be_enabled()
                await button.click()
                for _ in range(100):
                    if posts:break
                    await asyncio.sleep(.05)
                assert len(posts)==1,posts
                persistent=card.locator('[data-local-engine-action-error]')
                ephemeral=page.locator('[data-sonner-toast][data-type=error]').last
                # Wait for the actual corresponding warning, not a backend
                # success badge from a different task.
                warning_locator=page.get_by_text(warning,exact=True).last
                await expect(warning_locator).to_be_visible(timeout=15000)
                desc=await warning_locator.evaluate(SIZE_JS)
                await warning_locator.scroll_into_view_if_needed()
                await snap('ack-unknown-immediate')
                checks['unknownReceiptReadable']=(desc['scrollWidth']<=desc['width']+1 and desc['scrollHeight']<=desc['height']+1)
                checks['persistentInlineWarning']=await persistent.count()==1 and await persistent.get_attribute('role')=='alert'
                # Leave a floating notification so its actual auto-hide timer
                # is no longer paused by pointer hover.
                await page.mouse.move(1,1)
                await asyncio.sleep(4.2)
                checks['warningStillVisible']=await warning_locator.is_visible()
                await snap('ack-unknown-after-4s')
                checks['retryFence']=await button.is_disabled()
                # Test an accidental immediate repeated activation against a
                # synthetic bridge only; never send a real second download.
                # For an unfenced old build this causes a real second POST.
                before=len(posts)
                if await button.is_enabled():
                    await button.click()
                    for _ in range(40):
                        if len(posts)>before:break
                        await asyncio.sleep(.05)
                else:
                    await button.scroll_into_view_if_needed()
                    box=await button.bounding_box()
                    await page.mouse.click(box['x']+box['width']/2,box['y']+box['height']/2)
                    await asyncio.sleep(.35)
                checks['noAccidentalDuplicate']=len(posts)==before==1
                # The marker contains only an opaque ticket, and must survive
                # the same document's result replacement and same-tab reload.
                ticket=await page.evaluate("sessionStorage.getItem('galaxy.local-download.receipt-review')")
                checks['opaqueMarker']=isinstance(ticket,str) and __import__('re').fullmatch('[a-f0-9]{32}',ticket) is not None
                if locale in ('en','zh'):
                    # Cancelling the actual currently reported job remains
                    # independent of the single submission review fence.
                    status.update(state='downloading',busy=True,progress=10,canPause=True)
                    cancel=card.get_by_role('button',name='Cancel current job' if locale=='en' else '取消当前任务',exact=True)
                    await expect(cancel).to_be_enabled(timeout=10000)
                    await cancel.click()
                    await expect(button).to_be_visible(timeout=8000)
                    checks['cancelIndependent']=len(cancels)==1 and await button.is_disabled()
                    await page.reload(wait_until='domcontentloaded')
                    await page.locator('#url').fill(SOURCE)
                    await page.locator('form button[type=submit]').first.click()
                    await expect(card).to_be_visible(timeout=30000)
                    await expect(persistent).to_contain_text(warning)
                    await snap('same-tab-reloaded-warning')
                    checks['reloadReview']=await button.is_disabled() and await page.evaluate("sessionStorage.getItem('galaxy.local-download.receipt-review')")==ticket and len(posts)==before
                # Explicit review doesn't itself dispatch another job.
                review=card.locator('[data-local-engine-review-uncertain]')
                checks['reviewControlVisible']=await review.count()==1 and await review.is_enabled()
                if await review.count()==1:
                    await summary.focus()
                    await page.keyboard.press('Tab')
                    checks['keyboardReviewFocus']=await review.evaluate('e=>document.activeElement===e')
                    if not checks['keyboardReviewFocus']:await review.focus()
                    await page.keyboard.press('Enter')
                    await asyncio.sleep(.15)
                    checks['reviewWithoutWrite']=len(posts)==before
                    await expect(button).to_be_enabled()
                    await expect(button).to_be_focused()
                    checks['reviewClearedMarker']=await page.evaluate("sessionStorage.getItem('galaxy.local-download.receipt-review')") is None
                    await snap('explicit-review-unlocked')
                else:
                    checks['reviewWithoutWrite']=False
                    checks['keyboardReviewFocus']=False
                    checks['reviewClearedMarker']=False
                if locale in ('en','zh') and checks['reviewWithoutWrite']:
                    # A deliberate action after review is permitted, as is a
                    # subsequent explicitly refused job. No implicit replay.
                    mode='accept'
                    await button.click()
                    for _ in range(100):
                        if len(posts)>before:break
                        await asyncio.sleep(.05)
                    await expect(button).to_be_enabled(timeout=8000)
                    checks['acceptedClearsFence']=len(posts)==before+1 and await page.evaluate("sessionStorage.getItem('galaxy.local-download.receipt-review')") is None
                    await snap('explicit-later-accept')
                    mode='reject'
                    await button.click()
                    await expect(card.get_by_role('alert')).to_contain_text('OWNED-FIXTURE-REJECTED')
                    await expect(button).to_be_enabled()
                    checks['definiteRejectionClearsFence']=len(posts)==before+2 and await page.evaluate("sessionStorage.getItem('galaxy.local-download.receipt-review')") is None
                    await snap('definite-rejection-unlocked')
                checks['noHorizontalOverflow']=await page.evaluate('document.documentElement.scrollWidth<=innerWidth')
                checks['noErrors']=not errors
                row={'locale':locale,'width':width,'checks':checks,'result':'PASS' if all(checks.values()) else 'FAIL','successToastRect':nrect,'nextControlHit':hit,'keyboardFocus':focused,'warningLayout':desc,'postCount':len(posts),'cancelCount':len(cancels),'errors':errors,'screens':captures}
                results.append(row);print(json.dumps(row,ensure_ascii=False),flush=True)
            except Exception:
                await page.screenshot(path=str(args.screens/f'{locale}-harness-failure.png'),full_page=True)
                print('HARNESS_ERROR',locale,errors,flush=True)
                raise
            finally:await ctx.close()
        await browser.close()
    (args.screens/'report.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')
    assert all(r['result']=='PASS' for r in results),[(r['locale'],r['checks']) for r in results if r['result']!='PASS']
if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--origin',required=True);ap.add_argument('--chromium');ap.add_argument('--screens','--evidence',dest='screens',required=True,type=Path);ap.add_argument('--locales',default=','.join(LOCALES));args=ap.parse_args();u=urlsplit(args.origin)
    if u.scheme!='http' or u.hostname not in ('127.0.0.1','localhost') or u.path not in ('','/') or u.username or u.password or u.query or u.fragment:ap.error('loopback required')
    args.origin=args.origin.rstrip('/');args.screens.mkdir(parents=True,exist_ok=True)
    asyncio.run(verify(args))
