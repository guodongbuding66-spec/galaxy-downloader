"""R45 actual home/result visual system, clipboard and settings regression.

Controlled loopback page, synthetic public-looking fixture URLs, no external
media, downloads, account access or real engine writes. Baseline comparison
records visible old measurements rather than substituting test-only DOM.
"""
import argparse
import asyncio
import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from playwright.async_api import async_playwright, expect

SOURCE='https://fixture.invalid/owned-one'
SHORT_SOURCE='https://fixture.invalid/owned-two'
LONG_TITLE='Owned title · '+'long localized description and reference '*14+'UNBROKEN-'+('x'*120)+'-END-OWNED-TITLE'
SHORT_TITLE='Owned short title'
QUALITY='Owned 1080p · exceptionally long profile '+('Q'*65)+'-END-QUALITY'
SUBTITLE='Owned French track'
BASE={'ok':True,'version':'1.7.0','bridgeProtocol':5,'batchDownloadReady':True,'queueCapacity':25,
      'queueLength':0,'queuedJobs':[],'state':'ready','busy':False,'progress':0,
      'ffmpegReady':True,'ytDlpReady':True,'advancedMedia':True}
LOCALES={
    'en':(1600,'light','Clear link','Check again','Show full title','Collapse title','Download settings','Merge audio','Embed subtitles','No cover','Download finished file','Play Audio'),
    'zh':(320,'dark','清空链接','重新检测','查看完整标题','收起标题','下载设置','合并音频','内嵌字幕','无可用封面','下载最终成品','播放音频'),
    'zh-tw':(390,'light','清空連結','重新檢測','查看完整標題','收合標題','下載設定','合併音訊','內嵌字幕','無可用封面','下載最終成品','播放音訊'),
    'ja':(320,'dark','リンクを消去','再確認','タイトル全文を表示','タイトルを折りたたむ','ダウンロード設定','音声を結合','字幕を埋め込む','カバーなし','完成ファイルを保存','音声を再生'),
    'es':(390,'light','Borrar enlace','Comprobar','Ver título completo','Contraer título','Ajustes de descarga','Combinar audio','Integrar subtítulos','Sin portada','Descargar archivo final','Reproducir audio'),
    'ru':(320,'dark','Очистить ссылку','Проверить','Показать весь заголовок','Свернуть заголовок','Настройки загрузки','Объединить аудио','Встроить субтитры','Нет обложки','Скачать итоговый файл','Воспроизвести аудио'),
}
MEASURE="""e=>{const r=e.getBoundingClientRect(),s=getComputedStyle(e),x=r.left+r.width/2,y=r.top+r.height/2,hit=document.elementFromPoint(x,y);return{
    x:r.left,y:r.top,w:r.width,h:r.height,clientW:e.clientWidth,clientH:e.clientHeight,scrollW:e.scrollWidth,scrollH:e.scrollHeight,
    text:e.innerText||e.textContent,font:parseFloat(s.fontSize),weight:s.fontWeight,lineHeight:s.lineHeight,overflowX:s.overflowX,overflowY:s.overflowY,
    ellipsis:s.textOverflow,align:s.textAlign,visibility:s.visibility,display:s.display,transform:s.transform,duration:s.transitionDuration,hit:!!hit&&(hit===e||e.contains(hit))}}"""

def payload(short=False):
    source=SHORT_SOURCE if short else SOURCE
    return {'success':True,'data':{'platform':'generic','url':source,'title':SHORT_TITLE if short else LONG_TITLE,
        'duration':123,'kind':'video','noteType':'video','videoAudioMode':'separate',
        'downloadVideoUrl':'https://fixture.invalid/owned-video.mp4','originDownloadVideoUrl':'https://fixture.invalid/owned-video.mp4',
        'downloadAudioUrl':'https://fixture.invalid/owned-silent.wav','originDownloadAudioUrl':'https://fixture.invalid/owned-silent.wav',
        'qualityOptions':[{'quality':'1080','label':QUALITY,'height':1080,'downloadUrl':'https://fixture.invalid/owned1080.mp4'},
                          {'quality':'720','label':'Owned 720p','height':720,'downloadUrl':'https://fixture.invalid/owned720.mp4'}],
        'subtitles':[{'id':'first','language':'zh-Hans','label':'Owned first track','format':'srt','url':'https://fixture.invalid/owned-zh.srt'},
                     {'id':'second','language':'fr','label':SUBTITLE,'format':'vtt','url':'https://fixture.invalid/owned-fr.vtt'}],
        'mediaActions':{'video':'merge-then-download','audio':'direct-download'}}}


def ms(value):
    return [float(x.strip()[:-2])*1 if x.strip().endswith('ms') else float(x.strip()[:-1])*1000
            for x in value.split(',')]


async def run(args):
    results=[]
    async with async_playwright() as pw:
        browser=await pw.chromium.launch(executable_path=args.chromium,args=[
            '--disable-background-networking','--disable-component-update','--disable-sync','--no-proxy-server',
            '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1'])
        for locale in args.locales.split(','):
            width,theme,clear_label,retry,expand,collapse,settings_label,merge,embed,no_cover,launch,_=LOCALES[locale]
            if args.mobile_all:width=320
            # Exact existing dictionary labels, not approximate translations.
            dictionary=json.loads((Path(__file__).resolve().parents[1]/'src/lib/i18n/dictionaries'/f'{locale}.json').read_text())
            ctx=await browser.new_context(viewport={'width':width,'height':844},service_workers='block',
                color_scheme=theme,has_touch=width<600,reduced_motion='no-preference')
            await ctx.grant_permissions(['clipboard-read','clipboard-write'],origin=args.origin)
            await ctx.add_init_script(f"localStorage.setItem('theme', {json.dumps(theme)})")
            stats={'polls':0,'parses':0,'posts':[]};errors=[];checks={};evidence={};shots=[]
            async def route(r):
                u=urlsplit(r.request.url)
                if u.hostname in ('localhost','127.0.0.1') and u.port in (17836,17837):
                    cors={'access-control-allow-origin':args.origin,'access-control-allow-methods':'GET,POST,OPTIONS',
                          'access-control-allow-headers':'content-type','access-control-allow-private-network':'true','cache-control':'no-store'}
                    if r.request.method=='OPTIONS': return await r.fulfill(status=204,headers=cors)
                    if u.port==17836 and u.path=='/status' and r.request.method=='GET':
                        stats['polls']+=1;return await r.fulfill(json=BASE,headers=cors)
                    if u.port==17836 and u.path=='/download' and r.request.method=='POST':
                        stats['posts'].append(r.request.post_data_json)
                        return await r.fulfill(status=202,json={'ok':True,'accepted':True,'code':'ACCEPTED','message':'Owned fixture accepted'},headers=cors)
                    return await r.abort()
                if r.request.url.startswith(args.origin+'/') and u.path=='/api/web-document':
                    stats['parses']+=1
                    raw=(r.request.post_data or '')+u.query
                    return await r.fulfill(json=payload(short='owned-two' in raw))
                if r.request.url.startswith(args.origin+'/') and r.request.method=='GET' and not u.path.startswith('/api/') and r.request.resource_type!='media':
                    return await r.continue_()
                return await r.abort()
            await ctx.route('**/*',route)
            page=await ctx.new_page();page.on('pageerror',lambda e:errors.append(str(e)))
            async def snap(target,name,full=False):
                path=args.screens/f'{locale}-{name}.png'
                if full:
                    await page.screenshot(path=str(path),full_page=True)
                else:
                    await target.screenshot(path=str(path))
                shots.append(path.name)
            async def m(el,scroll=False):
                if scroll:
                    await el.evaluate("e=>e.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'})")
                    await asyncio.sleep(.17)
                return await el.evaluate(MEASURE)
            try:
                await page.goto(args.origin+'/'+locale,wait_until='domcontentloaded',timeout=90000)
                url=page.locator('#url');await expect(url).to_be_enabled(timeout=30000)
                await expect(page.locator('[data-engine-setup-status]')).to_have_attribute('data-engine-setup-status','limited',timeout=20000)
                await page.wait_for_function('(t)=>document.documentElement.classList.contains(t)',arg=theme)
                form=page.locator('form').filter(has=url).first
                label=form.locator('label[for=url]')
                paste=form.get_by_role('button',name=dictionary['form']['pasteButton'],exact=True)
                clear=form.get_by_role('button',name=clear_label,exact=True)
                parse=form.locator('button[type=submit]').first
                engine=page.locator('[data-engine-setup-status]')
                heading=page.get_by_role('heading',level=1).first
                await page.evaluate("scrollTo({top:0,behavior:'instant'})")
                intro={name:await m(el) for name,el in [('title',heading),('label',label),('url',url),('paste',paste),('clear',clear),('parse',parse),('engine',engine)]}
                evidence['intake']=intro
                checks['inputFirst']=intro['url']['y']<intro['engine']['y'] and await url.evaluate("e=>!!(e.compareDocumentPosition(document.querySelector('[data-engine-setup-status]'))&Node.DOCUMENT_POSITION_FOLLOWING)")
                checks['visibleInputLabel']=intro['label']['w']>40 and intro['label']['h']>=18 and intro['label']['font']>=13
                checks['intentionalTypography']=intro['title']['font']>=(22 if width<640 else 26) and intro['url']['font']>=(16 if width<640 else 14) and intro['engine']['font']>=12
                checks['intakeTargets']=width>=768 or all(intro[k]['h']>=44 and intro[k]['w']>=44 for k in ('paste','clear','parse'))
                checks['engineStatusSemantic']=await engine.get_attribute('role')=='status'
                await snap(form.locator('..'),'intake')
                # Real Chromium clipboard, not a populated input mock.
                await page.bring_to_front()
                await page.evaluate('(s)=>navigator.clipboard.writeText(s)',SOURCE)
                await paste.click()
                await expect(url).to_have_value(SOURCE)
                checks['pasteRealClipboard']=await url.input_value()==SOURCE
                paste_status=form.locator('[data-link-paste-status]')
                checks['inlinePasteSuccess']=await paste_status.count()==1 and await paste_status.get_attribute('role')=='status' and dictionary['toast']['linkFilled'] in await paste_status.inner_text()
                checks['pasteDoesNotParseOrOverlay']=stats['parses']==0 and await page.locator('[data-sonner-toast][data-mounted=true]').filter(has_text=dictionary['toast']['linkFilled']).count()==0
                await snap(form.locator('..'),'paste-inline')
                await clear.click()
                await expect(url).to_have_value('')
                await expect(url).to_be_focused()
                checks['clearRestoresFocus']=await url.input_value()=='' and await url.evaluate('e=>document.activeElement===e')
                checks['clearResetsFeedback']=await paste_status.count()==0
                # Use Chromium's real permission decision in this isolated
                # synthetic context. No API stub and no user browser involved.
                target_cdp=await ctx.new_cdp_session(page)
                target_info=(await target_cdp.send('Target.getTargetInfo'))['targetInfo']
                browser_cdp=await browser.new_browser_cdp_session()
                perm={'permission':{'name':'clipboard-read'},'origin':args.origin,
                      'browserContextId':target_info['browserContextId']}
                await browser_cdp.send('Browser.setPermission',{**perm,'setting':'denied'})
                permission=await page.evaluate("navigator.permissions.query({name:'clipboard-read'}).then(p=>p.state)")
                checks['realPermissionDenied']=permission=='denied'
                await paste.click()
                await page.wait_for_function("(text)=>document.body.innerText.includes(text)",arg=dictionary['errors']['clipboardFailed'])
                checks['inlinePasteDenied']=await paste_status.count()==1 and await paste_status.get_attribute('role')=='alert' and dictionary['errors']['clipboardFailed'] in await paste_status.inner_text() and dictionary['errors']['clipboardPermission'] in await paste_status.inner_text() and await url.input_value()==''
                checks['denialDoesNotParseOrOverlay']=stats['parses']==0 and await page.locator('[data-sonner-toast][data-mounted=true]').filter(has_text=dictionary['errors']['clipboardFailed']).count()==0
                evidence['clipboardPermission']={'denied':permission}
                await snap(form.locator('..'),'clipboard-denied')
                await browser_cdp.send('Browser.resetPermissions',{'browserContextId':target_info['browserContextId']})
                await ctx.clear_permissions()
                await ctx.grant_permissions(['clipboard-read','clipboard-write'],origin=args.origin)
                evidence['clipboardPermission']['restored']=await page.evaluate("navigator.permissions.query({name:'clipboard-read'}).then(p=>p.state)")
                checks['permissionRestored']=evidence['clipboardPermission']['restored']=='granted'
                await browser_cdp.detach();await target_cdp.detach()
                # Chromium may clear clipboard contents when the permission
                # policy changes. Restore the owned fixture bytes explicitly,
                # then prove the permission and data before the next click.
                await page.bring_to_front()
                await page.evaluate('(s)=>navigator.clipboard.writeText(s)',SOURCE)
                checks['clipboardRestoredBytes']=await page.evaluate('navigator.clipboard.readText()')==SOURCE
                prev=stats['polls'];await page.get_by_role('button',name=retry,exact=True).click()
                await expect(engine).to_have_attribute('data-engine-setup-status','limited',timeout=15000)
                checks['engineRetryActual']=stats['polls']>prev
                await paste.click();await expect(url).to_have_value(SOURCE)
                await parse.click();await expect(page.get_by_role('heading',name=LONG_TITLE,exact=True)).to_be_attached(timeout=30000)
                checks['parseClearsFeedback']=await paste_status.count()==0
                title=page.get_by_role('heading',name=LONG_TITLE,exact=True)
                header=title.locator('xpath=ancestor::header[1]')
                await header.scroll_into_view_if_needed()
                # Record visual title and independent real share/close controls.
                close=header.get_by_role('button',name=dictionary['result']['previewPlayerClose'],exact=True)
                share=header.get_by_role('button',name=dictionary['result']['sharePlayLink'],exact=True)
                title_m=await m(title);evidence['titleCollapsed']=title_m
                checks['titleReadableHierarchy']=title_m['font']>=16 and int(title_m['weight'])>=600
                checks['titleNoHorizontalClipping']=title_m['scrollW']<=title_m['clientW']+1
                controls={name:await m(el) for name,el in [('share',share),('close',close)]}
                evidence['resultControls']=controls
                checks['resultTouchTargets']=width>=768 or all(v['h']>=44 and v['w']>=44 for v in controls.values())
                checks['durationVisible']='2:03' in (await header.inner_text())
                toggle=header.locator('[data-result-title-toggle]')
                await asyncio.sleep(.2)
                checks['actualDisclosureAvailable']=await toggle.count()==1 and title_m['scrollH']>title_m['clientH']
                await snap(header,'title-collapsed')
                if await toggle.count()==1:
                    await expect(toggle).to_have_attribute('aria-expanded','false')
                    before=await m(toggle,True)
                    checks['titleDisclosureSemantic']=before['h']>= (44 if width<768 else 32) and await toggle.get_attribute('aria-controls')==await title.get_attribute('id') and (await toggle.inner_text()).strip()==expand
                    # Hold the real pointer active long enough for the 120ms
                    # press feedback, then release to expand naturally.
                    r=await toggle.bounding_box();await page.mouse.move(r['x']+r['width']/2,r['y']+r['height']/2)
                    await page.mouse.down();await asyncio.sleep(.18)
                    pressed=await m(toggle);await snap(header,'title-pressed')
                    await page.mouse.up()
                    await expect(toggle).to_have_attribute('aria-expanded','true')
                    await asyncio.sleep(.18)
                    expanded=await m(title);arrow=await m(toggle.locator('svg'))
                    evidence['titleDisclosure']={'before':before,'pressed':pressed,'expanded':expanded,'arrow':arrow}
                    checks['fullTitleActual']=expanded['scrollH']<=expanded['clientH']+1 and expanded['text']==LONG_TITLE and (await toggle.inner_text()).strip()==collapse
                    header_width=(await m(header))['w']
                    checks['expandedUsesWholeWidth']=expanded['w']>title_m['w']+45 and header_width-expanded['w']<=40
                    checks['toolbarBeforeDisclosure']=await share.evaluate("(e)=>!!(e.compareDocumentPosition(e.closest('header').querySelector('[data-result-title-toggle]'))&Node.DOCUMENT_POSITION_FOLLOWING)")
                    checks['purposefulMotion']=pressed['transform'].startswith('matrix(0.96') and 0<max(ms(arrow['duration']))<=200
                    await snap(header,'title-expanded')
                    await toggle.focus();await toggle.press('Enter')
                    await expect(toggle).to_have_attribute('aria-expanded','false')
                    checks['keyboardCollapsesKeepsFocus']=await toggle.evaluate('e=>document.activeElement===e') and (await m(title))['scrollH']>(await m(title))['clientH']
                    await page.emulate_media(reduced_motion='reduce')
                    await toggle.evaluate("e=>e.scrollIntoView({block:'center',behavior:'instant'})")
                    r=await toggle.bounding_box();await page.mouse.move(r['x']+r['width']/2,r['y']+r['height']/2)
                    await page.mouse.down();await asyncio.sleep(.08)
                    reduced=await m(toggle);await page.mouse.up()
                    await expect(toggle).to_have_attribute('aria-expanded','true')
                    reduced_arrow=await m(toggle.locator('svg'))
                    evidence['reduced']={'pressed':reduced,'arrow':reduced_arrow}
                    checks['reducedMotionRespected']=reduced['transform']=='none' and max(ms(reduced_arrow['duration']))<=1
                    await toggle.press('Enter');await expect(toggle).to_have_attribute('aria-expanded','false')
                    await page.emulate_media(reduced_motion='no-preference')
                else:
                    for key in ('titleDisclosureSemantic','fullTitleActual','expandedUsesWholeWidth','toolbarBeforeDisclosure','purposefulMotion','keyboardCollapsesKeepsFocus','reducedMotionRespected'):
                        checks[key]=False
                await share.click()
                clip=await page.evaluate('navigator.clipboard.readText()')
                share_url=urlsplit(clip)
                checks['shareActionActual']=share_url.hostname in ('127.0.0.1','localhost') and parse_qs(share_url.query).get('play')==[SOURCE]
                # Settings are still the same actual controls and plan; select
                # a long real option, toggle labels, choose audio/subtitle,
                # then prove the exact submitted controlled native payload.
                settings=page.locator('section').filter(has=page.get_by_role('heading',name=settings_label,exact=True)).last
                await expect(settings).to_be_visible()
                quality=settings.get_by_role('combobox').first
                audio=settings.get_by_role('combobox').nth(1)
                h3=settings.get_by_role('heading',name=settings_label,exact=True)
                evidence['settingsTitle']=await m(h3)
                checks['settingsHierarchy']=evidence['settingsTitle']['font']>=16 and int(evidence['settingsTitle']['weight'])>=600
                label_boxes=[]
                for trigger in (quality,audio):
                    label_boxes.append(await m(trigger.locator('..')))
                evidence['qualityLabels']=label_boxes
                checks['settingsLabelReadable']=all(b['font']>=13 for b in label_boxes)
                await quality.click()
                await page.get_by_role('option',name=QUALITY,exact=True).click()
                await expect(quality).to_contain_text('END-QUALITY')
                quality_m=await m(quality,True)
                value_m=await m(quality.locator('span').first)
                evidence['qualitySelected']={'trigger':quality_m,'value':value_m}
                # A parent with overflow:hidden can hide a trigger that
                # actually exceeds the viewport despite document.scrollWidth
                # appearing correct. Check the actual trigger/value geometry.
                checks['selectedQualityNotClipped']=value_m['scrollW']<=value_m['clientW']+1 and value_m['scrollH']<=value_m['clientH']+1 and 'END-QUALITY' in value_m['text'] and quality_m['x']>=-1 and quality_m['x']+quality_m['w']<=width+1 and value_m['x']>=quality_m['x']-1 and value_m['x']+value_m['w']<=quality_m['x']+quality_m['w']+1 and value_m['y']>=quality_m['y']-1 and value_m['y']+value_m['h']<=quality_m['y']+quality_m['h']+1
                checks['qualityTextLeftAligned']=value_m['align'] in ('left','start')
                checks['qualityTarget']=quality_m['h']>=(44 if width<768 else 40)
                merge_toggle=settings.get_by_role('checkbox',name=merge,exact=True)
                sub_toggle=settings.get_by_role('checkbox',name=embed,exact=True)
                cover_toggle=settings.get_by_role('checkbox',name=no_cover,exact=True)
                toggle_rects={}
                for key,cb in [('merge',merge_toggle),('subtitle',sub_toggle),('cover',cover_toggle)]:
                    toggle_rects[key]=await m(cb.locator('..'),True)
                evidence['trackOptions']=toggle_rects
                checks['flagTargets']=all(x['h']>=(44 if width<768 else 40) for x in toggle_rects.values())
                await merge_toggle.locator('..').click();await expect(merge_toggle).not_to_be_checked()
                await expect(audio).to_be_disabled()
                await merge_toggle.locator('..').click();await expect(merge_toggle).to_be_checked()
                await expect(audio).to_be_enabled()
                checks['audioToggleActual']=await merge_toggle.is_checked() and await audio.is_enabled()
                await audio.click();await page.get_by_role('option',name='192 kbps',exact=True).click()
                await sub_toggle.locator('..').click();await expect(sub_toggle).to_be_checked()
                subtitle=settings.get_by_role('combobox').nth(2)
                await subtitle.click();await page.get_by_role('option',name=f'{SUBTITLE} · VTT',exact=True).click()
                checks['subtitleAndCoverSemantics']=await sub_toggle.is_checked() and await cover_toggle.is_disabled()
                summary=settings.locator('[data-download-plan-summary]')
                if await summary.count()==1:
                    sm=await m(summary,True);evidence['planSummary']=sm
                    checks['planSummaryComplete']=all(t in sm['text'] for t in ('END-QUALITY','192 kbps',SUBTITLE)) and sm['scrollW']<=sm['clientW']+1 and sm['scrollH']<=sm['clientH']+1 and sm['font']>=12
                else:checks['planSummaryComplete']=False
                await snap(settings,'settings-selected')
                await settings.get_by_role('button',name=launch,exact=True).click()
                for _ in range(100):
                    if len(stats['posts']):break
                    await asyncio.sleep(.1)
                sent=stats['posts'][0] if stats['posts'] else {}
                checks['unchangedActualPlan']=len(stats['posts'])==1 and sent.get('sourceUrl')==SOURCE and sent.get('videoQuality')=='1080' and sent.get('audioQuality')=='192' and sent.get('includeAudio') is True and sent.get('includeSubtitle') is True and sent.get('subtitleLanguage')=='fr' and sent.get('includeCover') is False
                checks['noOverflow']=await page.evaluate('document.documentElement.scrollWidth<=innerWidth')
                await close.click();await expect(title).to_have_count(0)
                await expect(url).to_be_enabled()
                await url.fill(SHORT_SOURCE);await parse.click()
                short=page.get_by_role('heading',name=SHORT_TITLE,exact=True)
                await expect(short).to_be_visible(timeout=30000);await asyncio.sleep(.25)
                short_header=short.locator('xpath=ancestor::header[1]')
                checks['shortResultNoStaleDisclosure']=await short_header.locator('[data-result-title-toggle]').count()==0 and await short.is_visible() and stats['parses']==2
                await snap(short_header,'short-result')
                checks['noPageErrors']=not errors
                evidence['requests']=stats
                row={'locale':locale,'width':width,'theme':theme,'result':'PASS' if all(checks.values()) else 'FAIL','checks':checks,'evidence':evidence,'errors':errors,'screens':shots}
                results.append(row);print(json.dumps(row,ensure_ascii=False),flush=True)
            except Exception:
                await page.screenshot(path=str(args.screens/f'{locale}-harness-failure.png'),full_page=True)
                raise
            finally:
                await ctx.close()
        await browser.close()
    (args.screens/'report.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf8')
    assert all(r['result']=='PASS' for r in results),[(r['locale'],[k for k,v in r['checks'].items() if not v]) for r in results if r['result']!='PASS']

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--origin',required=True);p.add_argument('--chromium')
    p.add_argument('--screens','--evidence',dest='screens',type=Path,required=True)
    p.add_argument('--locales',default=','.join(LOCALES));p.add_argument('--mobile-all',action='store_true')
    a=p.parse_args();u=urlsplit(a.origin)
    if u.scheme!='http' or u.hostname not in ('127.0.0.1','localhost') or u.path not in ('','/') or u.query or u.fragment or u.username or u.password:
        p.error('loopback required')
    a.origin=a.origin.rstrip('/');a.screens.mkdir(parents=True,exist_ok=True)
    asyncio.run(run(a))
