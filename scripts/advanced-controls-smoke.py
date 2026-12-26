"""R40 actual advanced-download panel: layout, font, touch/focus and real
typed language filters into intercepted single/batch admission payloads.
No actual platform/media requests or native downloads.
"""
import argparse,asyncio,json,re
from pathlib import Path
from urllib.parse import urlsplit
from playwright.async_api import async_playwright,expect

SRC='https://fixture.invalid/owned-post'
BASE={'ok':True,'version':'1.7.0','bridgeProtocol':5,'batchDownloadReady':True,'queueCapacity':25,'queuedJobs':[],'state':'ready','busy':False,'progress':0,'coverSidecar':True,'nfoSidecar':True,'bilibiliDanmakuFormats':['xml','ass','json'],'aria2Ready':False,'advancedMedia':True}
PAYLOAD={'success':True,'data':{'platform':'generic','url':SRC,'title':'Owned advanced settings QA','kind':'video','noteType':'video','videoAudioMode':'separate','downloadVideoUrl':'https://fixture.invalid/owned-video.mp4','originDownloadVideoUrl':'https://fixture.invalid/owned-video.mp4','downloadAudioUrl':'https://fixture.invalid/owned-silent.wav','originDownloadAudioUrl':'https://fixture.invalid/owned-silent.wav','subtitles':[{'language':'danmaku','format':'xml','url':'https://fixture.invalid/owned-danmaku.xml'},{'language':'fr','format':'vtt','url':'https://fixture.invalid/owned-fr.vtt'},{'language':'zh-Hans','format':'srt','url':'https://fixture.invalid/owned-zh.srt'}],'mediaActions':{'video':'merge-then-download','audio':'direct-download'}}}
BATCH_ACK=dict(ok=True,code='BATCH_ACCEPTED',format='txt',inputCount=2,inputIssueCount=0,attemptedCount=2,acceptedCount=2,rejectedCount=0,startedCount=1,queuedCount=1,remainingCount=0,stoppedCode=None,issues=[],outcomes=[dict(row=1,accepted=True,status=202,code='ACCEPTED'),dict(row=2,accepted=True,status=202,code='QUEUED')])
LOCALES={
'en':(1366,'light','Open folder','Advanced local download','Subtitle languages','Audio languages','Download finished file','Bilibili danmaku'),
'zh':(320,'dark','打开文件夹','高级本机下载','字幕语言','音轨语言','下载最终成品','Bilibili 弹幕'),
'zh-tw':(320,'light','開啟資料夾','進階本機下載','字幕語言','音軌語言','下載最終成品','Bilibili 彈幕'),
'ja':(390,'dark','フォルダーを開く','高度なローカル保存','字幕言語','音声言語','完成ファイルを保存','Bilibili 弾幕'),
'es':(390,'light','Abrir carpeta','Descarga local avanzada','Idiomas de subtítulos','Idiomas de audio','Descargar archivo final','Danmaku de Bilibili'),
'ru':(320,'dark','Открыть папку','Расширенная локальная загрузка','Языки субтитров','Языки аудио','Скачать итоговый файл','Данмаку Bilibili')}
VISUAL="""e=>{
 const ctx=document.createElement('canvas').getContext('2d',{willReadFrequently:true});
 function color(v){ctx.clearRect(0,0,1,1);ctx.fillStyle=v;ctx.fillRect(0,0,1,1);let a=Array.from(ctx.getImageData(0,0,1,1).data);a[3]/=255;return a}
 function over(front,back){const a=front[3]+back[3]*(1-front[3]);return a?[0,1,2].map(i=>(front[i]*front[3]+back[i]*back[3]*(1-front[3]))/a).concat(a):[0,0,0,0]}
 function background(el){let c=[0,0,0,0];for(let p=el;p&&c[3]<.9999;p=p.parentElement)c=over(c,color(getComputedStyle(p).backgroundColor));return over(c,[255,255,255,1])}
 function L(c){return c.slice(0,3).map(v=>v/255).map(v=>v<=.04045?v/12.92:((v+.055)/1.055)**2.4).reduce((sum,v,i)=>sum+v*[.2126,.7152,.0722][i],0)}
 const texts=[...e.querySelectorAll('span,p,h3,h4,legend,label,button,section>div')].filter(n=>n.getBoundingClientRect().width>0&&n.textContent.trim()&&(!n.children.length||n.tagName==='LABEL'&&n.children.length===1));
 const rows=texts.map(n=>{
  const c=getComputedStyle(n),bg=background(n),col=color(c.color);let opacity=1;
  for(let p=n;p&&p!==e;p=p.parentElement)opacity*=parseFloat(getComputedStyle(p).opacity)||0;
  col[3]*=opacity;const fg=over(col,bg),ratio=(Math.max(L(fg),L(bg))+.05)/(Math.min(L(fg),L(bg))+.05);
  return {text:n.textContent.trim().slice(0,140),font:parseFloat(c.fontSize),ratio:Math.round(ratio*1000)/1000,clipped:n.clientWidth>0&&n.scrollWidth>n.clientWidth+1&&(c.overflowX==='hidden'||c.textOverflow==='ellipsis'),disabledAction:n.closest('button')?.disabled===true&&n.tagName==='BUTTON'}
 });
 const targets=[...e.querySelectorAll('summary,button,input[type=text],label:has(input[type=checkbox])')].filter(n=>n.getBoundingClientRect().width>0).map(n=>{
  const r=n.getBoundingClientRect();return {label:n.textContent.trim().slice(0,100)||n.placeholder||n.getAttribute('aria-label')||n.tagName,w:r.width,h:r.height,disabled:!!n.disabled||!!n.querySelector('input:disabled')}
 });
 return {fontMin:Math.min(...rows.map(r=>r.font)),ratioMin:Math.min(...rows.filter(r=>!r.disabledAction).map(r=>r.ratio)),clipped:rows.filter(r=>r.clipped),rows,targets,headingCount:e.querySelectorAll('h4').length}
}"""
HIT="""e=>{const r=e.getBoundingClientRect(),x=r.left+r.width/2,y=r.top+r.height/2,hit=document.elementFromPoint(x,y);return {hit:!!hit&&(hit===e||e.contains(hit)),w:r.width,h:r.height,x,y,focus:document.activeElement===e||e.contains(document.activeElement),target:hit?.tagName||null}}"""
async def actual(args):
    out=[]
    async with async_playwright() as pw:
        browser=await pw.chromium.launch(executable_path=args.chromium,args=['--disable-background-networking','--disable-component-update','--disable-sync','--no-proxy-server','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1'])
        for locale in args.locales.split(','):
            width,theme,folder,advanced,sub,audio,launch,danmaku=LOCALES[locale]
            ctx=await browser.new_context(viewport={'width':width,'height':844},service_workers='block',color_scheme=theme,has_touch=False)
            await ctx.add_init_script(f"localStorage.setItem('theme',{json.dumps(theme)})")
            posts=[];batchposts=[];errors=[];shots=[];status=dict(BASE)
            async def route(r):
                u=urlsplit(r.request.url)
                if u.hostname in ('localhost','127.0.0.1') and u.port in (17836,17837):
                    cors={'access-control-allow-origin':args.origin,'access-control-allow-methods':'GET,POST,OPTIONS','access-control-allow-headers':'content-type','access-control-allow-private-network':'true'}
                    if r.request.method=='OPTIONS':return await r.fulfill(status=204,headers=cors)
                    if u.port==17836 and u.path=='/status':return await r.fulfill(json=status,headers=cors)
                    if u.port==17836 and u.path=='/download' and r.request.method=='POST':
                        posts.append(r.request.post_data_json)
                        return await r.fulfill(status=202,json={'ok':True,'accepted':True,'code':'ACCEPTED','message':'Owned fixture accepted'},headers=cors)
                    if u.port==17836 and u.path=='/batch/download' and r.request.method=='POST':
                        batchposts.append(r.request.post_data_json)
                        return await r.fulfill(status=202,json=BATCH_ACK,headers=cors)
                    return await r.abort()
                if r.request.url.startswith(args.origin+'/') and u.path=='/api/web-document':return await r.fulfill(json=PAYLOAD)
                if r.request.url.startswith(args.origin+'/') and r.request.method=='GET' and not u.path.startswith('/api/') and r.request.resource_type!='media':return await r.continue_()
                return await r.abort()
            await ctx.route('**/*',route)
            page=await ctx.new_page();page.on('pageerror',lambda exc:errors.append(str(exc)))
            async def snap(name,full=False):
                name=f'{locale}-{name}.png';await page.screenshot(path=str(args.screens/name),full_page=full);shots.append(name)
            async def languages(panel,with_chip=False):
                subinput=panel.get_by_role('textbox',name=re.compile(re.escape(sub))).first
                audioinput=panel.get_by_role('textbox',name=re.compile(re.escape(audio))).first
                await subinput.fill('')
                await subinput.press_sequentially('en,',delay=20);after_comma=await subinput.input_value()
                await subinput.press_sequentially('zh-Hans',delay=20)
                sub_typed=await subinput.input_value()
                await audioinput.fill('')
                await audioinput.press_sequentially('en, ja',delay=20)
                audio_typed=await audioinput.input_value()
                after_chip=None
                if with_chip:
                    chip=panel.get_by_role('button',name=re.compile(r'^fr\s*·'))
                    if await chip.count()==1:
                        await chip.click();after_chip=await subinput.input_value()
                        await chip.click()
                return {'afterComma':after_comma,'subtitleTyped':sub_typed,'audioTyped':audio_typed,'afterChip':after_chip}
            try:
                await page.goto(args.origin+'/'+locale,wait_until='domcontentloaded',timeout=60000)
                await page.wait_for_function('(t)=>document.documentElement.classList.contains(t)',arg=theme)
                await page.locator('#url').fill(SRC);await page.locator('form button[type=submit]').first.click()
                card=page.locator('section').filter(has=page.get_by_role('button',name=folder,exact=True)).last
                await expect(card).to_be_visible(timeout=30000)
                panel=card.locator('details').filter(has=page.get_by_text(advanced,exact=True)).last
                summary=panel.locator('summary')
                await summary.click()
                # Enable the danmaku format area to measure the real optional controls.
                dan=panel.get_by_role('checkbox',name=re.compile(re.escape(danmaku)))
                await expect(dan).to_be_enabled(timeout=15000);await dan.check()
                await panel.scroll_into_view_if_needed()
                await snap('advanced-panel-full',True)
                audit=await panel.evaluate(VISUAL)
                checks={'fontReadable':audit['fontMin']>=12,'contrastReadable':audit['ratioMin']>=4.5,'noClippedText':not audit['clipped'],
                        'targets44':all(t['h']>=44 and t['w']>=44 for t in audit['targets']),
                        'semanticGroups':audit['headingCount']>=3,
                        'presetReplacementExplained':await panel.locator('[data-advanced-preset-note]').count()==1,
                        'noOverflow':await page.evaluate('document.documentElement.scrollWidth<=innerWidth')}
                hit_rows=[]
                for el in await panel.locator('button:not([disabled]),input[type=text]:not([disabled]),label:has(input[type=checkbox]:not([disabled])),summary').all():
                    await el.evaluate("e=>e.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'})")
                    hit_rows.append(await el.evaluate(HIT))
                checks['reachableTargets']=all(x['hit'] for x in hit_rows)
                await summary.focus();await page.keyboard.press('Tab');await page.wait_for_timeout(80)
                focused=await panel.evaluate("e=>{const a=document.activeElement,r=a?.getBoundingClientRect();const hit=r&&document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);return {inside:e.contains(a),visible:!!a&&!!hit&&(hit===a||a.contains(hit)),tag:a?.tagName}}")
                checks['keyboardFocus']=focused['inside'] and focused['visible']
                await snap('keyboard-focus')
                # Presets are actual buttons. Measure authored press feedback.
                preset=panel.locator('button[title]').first
                await preset.evaluate("e=>e.scrollIntoView({block:'center',behavior:'instant'})")
                box=await preset.bounding_box();x=box['x']+box['width']/2;y=box['y']+box['height']/2
                await page.mouse.move(x,y);await page.mouse.down();await asyncio.sleep(.1)
                motion=await preset.evaluate("e=>({transform:getComputedStyle(e).transform,scale:new DOMMatrix(getComputedStyle(e).transform).a,duration:getComputedStyle(e).transitionDuration})")
                await snap('pressed-preset')
                await page.mouse.up()
                await page.emulate_media(reduced_motion='reduce')
                await page.mouse.down();await asyncio.sleep(.03)
                reduced=await preset.evaluate("e=>({transform:getComputedStyle(e).transform,scale:new DOMMatrix(getComputedStyle(e).transform).a})")
                await page.mouse.up()
                await page.emulate_media(reduced_motion='no-preference')
                checks['purposefulMotion']=.9<motion['scale']<.99 and reduced['scale']==1
                checks['presetState']=await preset.get_attribute('aria-pressed')=='true'
                # Exercise real presets, disabled availability, and external
                # reset of a draft with a trailing uncommitted separator.
                presets=panel.locator('button[title]')
                await presets.nth(1).click()
                course=await presets.nth(1).get_attribute('aria-pressed')=='true' and await panel.locator('input[type=checkbox]').first.is_checked()
                await presets.nth(2).click()
                clean=await presets.nth(2).get_attribute('aria-pressed')=='true' and not await panel.locator('input[type=checkbox]').first.is_checked() and await panel.locator('input[type=checkbox]:checked').count()==3
                checks['presetBehaviors']=course and clean and await presets.nth(3).is_disabled()
                subdraft=panel.get_by_role('textbox',name=re.compile(re.escape(sub))).first
                await subdraft.press_sequentially('en,',delay=15)
                await preset.click()
                checks['presetResetsDraft']=await subdraft.input_value()=='' and await panel.locator('input[type=checkbox]:checked').count()==0 and await preset.get_attribute('aria-pressed')=='true'
                await dan.check()
                formats=panel.locator('button[aria-pressed]:not([title])').filter(has_text=re.compile(r'XML|ASS|JSON'))
                # Browser fixtures advertise all three formats, and at least
                # one must remain selected. Verify selection before dispatch.
                await expect(formats.nth(0)).to_be_disabled()
                await expect(formats.nth(1)).to_be_enabled(timeout=10000)
                await formats.nth(1).click();await formats.nth(0).click();await formats.nth(2).click()
                checks['danmakuGuard']=await formats.nth(0).get_attribute('aria-pressed')=='false' and await formats.nth(1).get_attribute('aria-pressed')=='true' and await formats.nth(2).get_attribute('aria-pressed')=='true'
                # Sidecars and chapter splitting must coexist with language
                # edits. All are real controls; aria2 stays unavailable.
                await panel.locator('input[type=checkbox]').first.check()
                checkboxes=panel.locator('input[type=checkbox]')
                await checkboxes.nth(-3).check();await checkboxes.nth(-2).check()
                checks['unavailableAria2']=await checkboxes.nth(-1).is_disabled() and not await checkboxes.nth(-1).is_checked()
                # The standard preset resets choices. Then type languages like
                # a real user, never fill the complete CSV in one operation.
                typed=await languages(panel,with_chip=True)
                checks['commaEditing']=typed['afterComma']=='en,' and typed['subtitleTyped']=='en,zh-Hans' and typed['audioTyped']=='en, ja'
                checks['chipReconcile']=typed['afterChip']=='en,zh-Hans,fr'
                start,end=panel.locator('input[type=text]').nth(0),panel.locator('input[type=text]').nth(1)
                await start.fill('01:20');await end.fill('03:45')
                checks['timeKeyboard']=await start.get_attribute('inputmode')!='numeric' and await end.get_attribute('inputmode')!='numeric'
                await panel.get_by_role('textbox',name=re.compile(re.escape(audio))).scroll_into_view_if_needed()
                await snap('language-entry')
                await card.get_by_role('button',name=launch,exact=True).click()
                for _ in range(120):
                    if posts:break
                    await asyncio.sleep(.05)
                assert len(posts)==1,posts
                p=posts[0]
                checks['singlePayload']=p.get('subtitleLanguages')==['en','zh-Hans'] and p.get('audioLanguages')==['en','ja'] and p.get('segmentStart')=='01:20' and p.get('segmentEnd')=='03:45' and p.get('splitChapters') is True and p.get('includeDanmaku') is True and p.get('danmakuFormats')==['ass','json'] and p.get('keepCoverSidecar') is True and p.get('includeNfo') is True and p.get('useAria2c') is False
                if locale in ('en','zh'):
                    # Test the very same advanced component through Batch.
                    heading='Batch download workbench' if locale=='en' else '批量下载工作台'
                    batch=page.locator('details').filter(has=page.get_by_text(heading,exact=True)).first
                    await batch.locator('summary').first.click()
                    await batch.locator('#batch-workbench-input').fill('https://fixture.invalid/a\nhttps://fixture.invalid/b')
                    bpanel=batch.locator('details').filter(has=page.get_by_text(advanced,exact=True)).last
                    await bpanel.locator('summary').click()
                    btyped=await languages(bpanel)
                    checks['batchCommaEditing']=btyped['afterComma']=='en,' and btyped['subtitleTyped']=='en,zh-Hans' and btyped['audioTyped']=='en, ja'
                    baudit=await bpanel.evaluate(VISUAL)
                    checks['batchVisual']=baudit['fontMin']>=12 and baudit['ratioMin']>=4.5 and baudit['headingCount']>=3 and not baudit['clipped'] and all(t['h']>=44 and t['w']>=44 for t in baudit['targets'])
                    await bpanel.get_by_role('textbox',name=re.compile(re.escape(audio))).scroll_into_view_if_needed()
                    await snap('batch-language-entry')
                    label='Submit 2 items to local queue' if locale=='en' else '提交 2 项到本地队列'
                    await batch.get_by_role('button',name=label,exact=True).click()
                    for _ in range(120):
                        if batchposts:break
                        await asyncio.sleep(.05)
                    assert len(batchposts)==1,batchposts
                    bp=batchposts[0]['options']
                    checks['batchPayload']=bp.get('subtitleLanguages')==['en','zh-Hans'] and bp.get('audioLanguages')==['en','ja']
                else:btyped=None;baudit=None
                checks['noErrors']=not errors
                row={'locale':locale,'width':width,'theme':theme,'checks':checks,'result':'PASS' if all(checks.values()) else 'FAIL','visual':audit,'hitRows':hit_rows,'focused':focused,'motion':motion,'reduced':reduced,'typed':typed,'singlePayload':posts,'batchTyped':btyped,'batchVisual':baudit,'batchPayload':batchposts,'errors':errors,'screens':shots}
                out.append(row);print(json.dumps({k:row[k] for k in ('locale','width','theme','result','checks','typed','motion','reduced')},ensure_ascii=False),flush=True)
            except Exception:
                await page.screenshot(path=str(args.screens/f'{locale}-harness-failure.png'),full_page=True)
                print('ERRORS',errors,'POSTS',posts,'BATCH',batchposts,flush=True);raise
            finally:await ctx.close()
        await browser.close()
    (args.screens/'report.json').write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding='utf-8')
    assert all(r['result']=='PASS' for r in out),[(r['locale'],r['checks']) for r in out if r['result']!='PASS']
if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--origin',required=True);ap.add_argument('--chromium');ap.add_argument('--screens','--evidence',dest='screens',required=True,type=Path);ap.add_argument('--locales',default=','.join(LOCALES));args=ap.parse_args()
    u=urlsplit(args.origin)
    if u.scheme!='http' or u.hostname not in ('127.0.0.1','localhost') or u.path not in ('','/') or u.username or u.password or u.query or u.fragment:ap.error('loopback required')
    args.origin=args.origin.rstrip('/');args.screens.mkdir(parents=True,exist_ok=True)
    asyncio.run(actual(args))
