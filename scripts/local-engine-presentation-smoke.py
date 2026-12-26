"""Actual browser R40b UI/ads regression using owned synthetic bridge and ad states.

The ad script is intercepted as a harmless empty JS response or network error;
provider fill attributes are fixture inputs on loopback only. No ad impressions,
clicks, genuine engine writes, platform requests, or downloaded media.
"""
import argparse
import asyncio
import json
from pathlib import Path
from urllib.parse import urlsplit
from playwright.async_api import async_playwright, expect

SOURCE = 'https://fixture.invalid/owned-post'
VERSION = '1.7.0-fixture-20261226-release'
BASE = {'ok': True, 'version': VERSION, 'bridgeProtocol': 5, 'queueCapacity': 42,
        'queueLength': 7, 'queuedJobs': [{'id': f'owned{i}', 'position': i,
        'label': f'Owned fixture {i}', 'sourceHost':'fixture.invalid'} for i in range(1,8)],
        'ffmpegReady': True, 'ytDlpReady': True, 'batchDownloadReady': True,
        'busy': False, 'state': 'ready', 'progress': 0}
PARSE = {'success':True,'data':{'platform':'generic','url':SOURCE,'title':'Owned local UI fixture',
    'kind':'video','noteType':'video','videoAudioMode':'separate',
    'downloadVideoUrl':'https://fixture.invalid/video.mp4','originDownloadVideoUrl':'https://fixture.invalid/video.mp4',
    'downloadAudioUrl':'https://fixture.invalid/silent.wav','originDownloadAudioUrl':'https://fixture.invalid/silent.wav',
    'mediaActions':{'video':'merge-then-download','audio':'direct-download'}}}
LOCALES = {
    'en':(1366,'Local download','Connected','Open folder','Download finished file','Partial output'),
    'zh':(320,'本机下载','已连接','打开文件夹','下载最终成品','部分完成'),
    'zh-tw':(320,'本機下載','已連線','開啟資料夾','下載最終成品','部分完成'),
    'ja':(390,'ローカル保存','接続済み','フォルダーを開く','完成ファイルを保存','一部のみ完成'),
    'es':(390,'Descarga local','Conectado','Abrir carpeta','Descargar archivo final','Resultado parcial'),
    'ru':(320,'Локальная загрузка','Подключено','Открыть папку','Скачать итоговый файл','Частичный результат'),
}
TONES = {
    'partial':({'state':'failed','outputOutcome':'partial','verifiedOutputCount':1,'verifiedItemCount':1,'expectedItemCount':2},'warning'),
    'complete':({'state':'completed','outputOutcome':'complete','verifiedOutputCount':2,'verifiedItemCount':2,'expectedItemCount':2},'success'),
    'legacy':({'state':'completed'},'warning'),
    'empty':({'state':'failed','outputOutcome':'no-output','verifiedOutputCount':0},'error'),
    'archive':({'state':'failed','outputOutcome':'archive-skip','verifiedOutputCount':0},'neutral'),
    'uncertain':({'state':'failed','outputOutcome':'archive-unverified'},'warning'),
    'cancelled':({'state':'cancelled'},'neutral'),
    'malformed-busy':({'state':'completed','busy':True,'outputOutcome':'complete','verifiedOutputCount':1},'neutral'),
}
HEADER_METRICS = """e=>({text:e.innerText,geometry:{w:e.clientWidth,h:e.clientHeight},
  clips:[...e.querySelectorAll('*')].filter(n=>n instanceof HTMLElement&&n.clientWidth>0&&
  (n.scrollWidth>n.clientWidth+1&&['hidden','clip'].includes(getComputedStyle(n).overflowX)||
  n.scrollHeight>n.clientHeight+1&&['hidden','clip'].includes(getComputedStyle(n).overflowY))).map(n=>({text:n.textContent,client:n.clientWidth,scroll:n.scrollWidth,style:getComputedStyle(n).textOverflow})),
  truncated:[...e.querySelectorAll('*')].filter(n=>n instanceof HTMLElement&&getComputedStyle(n).textOverflow==='ellipsis').map(n=>n.textContent),
  textSizes:[...e.querySelectorAll('span')].filter(n=>n.textContent.trim()&&n.children.length===0).map(n=>({text:n.textContent,size:parseFloat(getComputedStyle(n).fontSize)}))})"""
AD_METRICS = """(selector)=>{const ins=document.querySelector(selector),r=ins?.parentElement,
  outer=document.querySelector('[data-mobile-ad-region]')||ins?.parentElement?.parentElement,
  b=e=>{const x=e?.getBoundingClientRect();return x?{top:x.top,bottom:x.bottom,height:x.height,width:x.width,display:getComputedStyle(e).display}:null};
  return {ins:b(ins),reservation:b(r),outer:b(outer),pageHeight:document.documentElement.scrollHeight,scrollY,
  viewport:innerHeight,mark:r?.dataset.adSlotCollapsed||null,scriptState:document.querySelector('script[data-adsense-loader="deferred"]')?.dataset.adsenseLoadState||null,
  pageWidth:document.documentElement.scrollWidth,cls:(window.__layoutShifts||[]).reduce((sum,x)=>sum+x.value,0)}}"""
ASYNC_SETTLE = .4

async def run(args):
    results=[]
    async with async_playwright() as pw:
        browser=await pw.chromium.launch(executable_path=args.chromium,args=[
            '--disable-background-networking','--disable-component-update','--disable-sync','--no-proxy-server',
            '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1'])
        async def fixture(width, locale, error_script=False, dark=False):
            ctx=await browser.new_context(viewport={'width':width,'height':844},service_workers='block',
                color_scheme='dark' if dark else 'light',has_touch=width<600,
                reduced_motion='reduce')
            status=dict(BASE); stats={'adScript':0,'folders':0,'posts':0,'polls':0}
            async def route(r):
                u=urlsplit(r.request.url)
                if u.hostname in ('localhost','127.0.0.1') and u.port in (17836,17837):
                    cors={'access-control-allow-origin':args.origin,'access-control-allow-methods':'GET,POST,OPTIONS','access-control-allow-headers':'content-type','access-control-allow-private-network':'true','cache-control':'no-store'}
                    if r.request.method=='OPTIONS': return await r.fulfill(status=204,headers=cors)
                    if u.port==17836 and u.path=='/status' and r.request.method=='GET':
                        stats['polls']+=1;return await r.fulfill(json=status,headers=cors)
                    if u.port==17836 and u.path=='/open-folder' and r.request.method=='POST':
                        stats['folders']+=1;return await r.fulfill(json={'ok':True},headers=cors)
                    if u.port==17836 and u.path=='/download' and r.request.method=='POST':
                        stats['posts']+=1
                        return await r.abort('connectionreset') # lost receipt after side effect
                    return await r.abort()
                if u.hostname=='pagead2.googlesyndication.com' and u.path=='/pagead/js/adsbygoogle.js':
                    stats['adScript']+=1
                    if error_script:return await r.abort('failed')
                    return await r.fulfill(status=200,content_type='application/javascript',
                        headers={'access-control-allow-origin':'*'},body='/* controlled fixture, no advertisements */')
                if r.request.url.startswith(args.origin+'/') and u.path=='/api/web-document':
                    return await r.fulfill(json=PARSE)
                if r.request.url.startswith(args.origin+'/') and r.request.method=='GET' and not u.path.startswith('/api/') and r.request.resource_type!='media':
                    return await r.continue_()
                return await r.abort()
            await ctx.route('**/*',route)
            await ctx.add_init_script("localStorage.setItem('theme', '"+('light' if args.light else 'dark')+"')")
            await ctx.add_init_script("""window.__layoutShifts=[];try{new PerformanceObserver(list=>{
                for (const e of list.getEntries()) if (!e.hadRecentInput) window.__layoutShifts.push({value:e.value,start:e.startTime})
            }).observe({type:'layout-shift',buffered:true})}catch{}""")
            page=await ctx.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
            await page.goto(args.origin+'/'+locale,wait_until='domcontentloaded',timeout=90000)
            await page.locator('#url').fill(SOURCE,timeout=30000)
            await page.locator('form button[type=submit]').first.click(timeout=30000)
            return ctx,page,status,stats,errors

        async def snap(target,name):
            path=args.screens/f'{name}.png'
            await target.screenshot(path=str(path))
            return path.name

        for locale in ([] if args.ad_only else args.locales.split(',')):
            width,title,connected,folder,launch,partial=LOCALES[locale]
            if args.mobile_all:width=320
            ctx,page,status,stats,errors=await fixture(width,locale,dark=args.dark)
            checks={};evidence={};shots=[]
            try:
                button=page.get_by_role('button',name=folder,exact=True)
                card=page.locator('section').filter(has=button).last
                await expect(card).to_be_visible(timeout=30000)
                await expect(card).to_contain_text(VERSION,timeout=20000)
                header=card.locator(':scope > div').first
                await header.scroll_into_view_if_needed()
                metrics=await header.evaluate(HEADER_METRICS);evidence['header']=metrics
                checks['headerNoClipping']=not metrics['clips'] and not metrics['truncated']
                checks['allHeaderText']=all(v in metrics['text'] for v in (title,connected,VERSION,'7/42'))
                checks['textReadable']=all(v['size']>=12 for v in metrics['textSizes'])
                primary=card.get_by_role('button',name=launch,exact=True)
                evidence['folderRect']=await button.bounding_box()
                evidence['ctaRect']=await primary.bounding_box()
                checks['touchTargets']=(width>=768 or (evidence['folderRect']['height']>=44 and evidence['ctaRect']['height']>=44))
                shots.append(await snap(header,f'{locale}-header'))
                await button.click();await asyncio.sleep(.15)
                checks['folderOneAction']=stats['folders']==1
                names=list(TONES) if locale=='en' else ['partial']
                status_base=dict(BASE)
                # Preserve the same exact localized status and counts in the new design.
                for name in names:
                    case,tone=TONES[name]
                    status.clear();status.update(status_base,**case,detail=f'Owned {name} detail')
                    prev=stats['polls']
                    for _ in range(120):
                        if stats['polls']>prev:break
                        await asyncio.sleep(.1)
                    await asyncio.sleep(ASYNC_SETTLE)
                    receipt=card.locator('[data-local-engine-terminal]')
                    await expect(receipt).to_contain_text(f'Owned {name} detail',timeout=15000)
                    actual=await receipt.get_attribute('data-status-tone')
                    style=await receipt.evaluate("""e=>({border:getComputedStyle(e).borderColor,background:getComputedStyle(e).backgroundColor,icon:!!e.querySelector('svg'),role:e.getAttribute('role'),text:e.innerText,whiteSpace:getComputedStyle(e).whiteSpace})""")
                    checks[f'{name}TruthfulTone']=actual==tone and style['icon'] and style['role']=='status'
                    if name=='partial':
                        checks['partialLocaleAndCounts']=partial in style['text'] and '1/2' in style['text']
                    evidence[name]={'tone':actual,**style}
                    shots.append(await snap(receipt,f'{locale}-{name}'))
                status.clear();status.update(status_base)
                await expect(card.locator('[data-local-engine-terminal]')).to_have_count(0,timeout=15000)
                await primary.click()
                warning=card.locator('[data-local-engine-action-error]')
                await expect(warning).to_be_visible(timeout=15000)
                review=card.locator('[data-local-engine-review-uncertain]')
                await expect(review).to_be_visible()
                await expect(primary).to_be_disabled()
                evidence['warningRect']=await review.bounding_box()
                checks['warningToneAndTarget']=await warning.get_attribute('data-status-tone')=='warning' and evidence['warningRect']['height']>=44 and await warning.get_attribute('role')=='alert'
                checks['receiptNoAutoRepeat']=stats['posts']==1 and await page.evaluate("!!sessionStorage.getItem('galaxy.local-download.receipt-review')")
                shots.append(await snap(warning,f'{locale}-warning'))
                await review.focus();await review.press('Enter')
                await expect(primary).to_be_enabled(timeout=8000)
                checks['reviewNoWrite']=stats['posts']==1 and await page.evaluate("!sessionStorage.getItem('galaxy.local-download.receipt-review')")
                checks['noOverflow']=await page.evaluate('document.documentElement.scrollWidth<=innerWidth')
                checks['noPageErrors']=not errors
                evidence['stats']=dict(stats)
                row={'group':'status','locale':locale,'width':width,'checks':checks,'evidence':evidence,'pageErrors':errors,'screens':shots,'result':'PASS' if all(checks.values()) else 'FAIL'}
                results.append(row);print(json.dumps(row,ensure_ascii=False),flush=True)
            finally:await ctx.close()

        # Two scroll directions, late provider fill, hidden <ins> inside a
        # visible reservation and real script network error. Do not trigger
        # any real provider code or impressions.
        for width, locale, name, error in ((320,'zh','mobile-success',False),(320,'zh','mobile-error',True),(1366,'en','desktop-success',False)):
            if args.status_only:break
            ctx,page,status,stats,errors=await fixture(width,locale,error_script=error)
            checks={};evidence={};shots=[]
            try:
                # Open the actual collapsible desktop helper; a closed details
                # content box can produce a geometric rect without rendering.
                if width>=768:
                    helper=page.locator('[data-downloader-helper]')
                    if await helper.get_attribute('open') is None:
                        await helper.locator('summary').click()
                    await expect(helper).to_have_attribute('open','')
                selector="ins[data-ad-slot='5740014745']" if width<768 else "ins[data-ad-slot='6380909506']"
                ins=page.locator(selector)
                await expect(ins).to_be_attached(timeout=30000)
                await page.wait_for_function("document.querySelector('script[data-adsense-loader=deferred]')")
                await page.evaluate("scrollTo({top:0,behavior:'instant'})")
                await asyncio.sleep(.7)
                async def metric(label):
                    await asyncio.sleep(.35)
                    m=await page.evaluate(AD_METRICS,selector);evidence[label]=m;return m
                async def change(kind):await ins.evaluate('(e,s)=>e.setAttribute("data-ad-status",s)',kind)
                def size(waited):return abs(waited['reservation']['height']-(250 if width<768 else 90))<=1
                if error:
                    m=await metric('network-error')
                    checks['actualScriptError']=stats['adScript']==1 and m['scriptState']=='error'
                    checks['errorCollapse']=m['reservation']['height']==0 and m['outer']['height']==0
                    shots.append(await snap(page,name))
                else:
                    m=await metric('pending')
                    checks['initialReserved']=size(m)
                    checks['scriptLoaded']=m['scriptState']=='loaded' and stats['adScript']==1
                    await change('filled');m=await metric('filled');checks['filledPreserved']=size(m)
                    await change('unfill-optimized');m=await metric('optimized');checks['optimizedPreserved']=size(m)
                    # Move to an actual visible reservation, then simulate
                    # provider reducing its own contents to zero.
                    if width<768:
                        await ins.evaluate("e=>window.scrollTo({top:window.scrollY+e.parentElement.getBoundingClientRect().top-300,behavior:'instant'})")
                    else:
                        await ins.evaluate("e=>e.parentElement.scrollIntoView({block:'center',behavior:'instant'})")
                    await asyncio.sleep(.45)
                    visible=await metric('before-visible-unfill')
                    await ins.evaluate("e=>{e.style.height='0px';e.style.minHeight='0px';e.setAttribute('data-ad-status','unfilled')}")
                    m=await metric('visible-zero-ins')
                    checks['visibleReservationUnchanged']=visible['reservation']['top']>=0 and visible['reservation']['bottom']<=visible['viewport'] and size(m) and m['ins']['height']==0 and abs(m['reservation']['top']-visible['reservation']['top'])<=1
                    shots.append(await snap(page,name+'-visible-zero'))
                    # Return above the slot; at 320 it is below the viewport.
                    # Desktop rail may instead be within the initial viewport:
                    # use a real scroll far beyond its bottom for the second
                    # direction. All screenshots remain actual browser.
                    if width>=768:
                        await page.locator('[data-downloader-helper]').evaluate("e=>{e.scrollTop=0;window.scrollTo({top:0,behavior:'instant'})}")
                    else:
                        await page.evaluate("scrollTo({top:0,behavior:'instant'})")
                    before=await metric('top-before-collapse')
                    if width<768:
                        checks['unfilledCollapse']=before['reservation']['height']==0 and before['outer']['height']==0
                        # Root :has fallback: when the redundant outer rule
                        # is unavailable it must still have zero height.
                        region=page.locator('[data-mobile-ad-region]')
                        fallback=await region.evaluate("e=>{e.style.display='block';const h=e.getBoundingClientRect().height;e.style.removeProperty('display');return h}") if await region.count() else before['outer']['height']
                        checks['noHasFallback']=fallback==0
                        checks['noLargeShiftFromTop']=before['cls']-visible['cls']<.01
                        shots.append(await snap(page,name+'-collapsed'))
                        full_name=name+'-collapsed-full.png';await page.screenshot(path=str(args.screens/full_name),full_page=True);shots.append(full_name)
                    # Late valid fill must restore the original reserved
                    # dimensions, not stay hidden after earlier no-fill.
                    await ins.evaluate("(e,h)=>{e.style.height=h+'px';e.style.removeProperty('min-height');e.setAttribute('data-ad-status','filled')}",250 if width<768 else 90)
                    m=await metric('late-fill')
                    checks['lateFillRestores']=size(m)
                    # Desktop helper is a nested sticky scroll area. On this
                    # actual page its ads are the last entries and cannot fully
                    # scroll above it; verify below-viewport shrink instead.
                    if width>=768:
                        await change('unfilled');m=await metric('desktop-final-unfill')
                        checks['desktopOffscreenCollapse']=m['reservation']['height']==0
                        checks['desktopNoPageCLS']=(m['cls']-before['cls'])<.01
                        shots.append(await snap(page,name+'-final'))
                    # Mobile actual footer is shorter than one viewport after
                    # the ad. Use a visible owned QA anchor and additional
                    # trailing scroll length to stress real scroll anchoring,
                    # clearly distinguished from unmodified page screenshots.
                    else:
                        await page.evaluate("""()=>{const block=document.createElement('div');block.id='owned-scroll-stress';block.style.cssText='min-height:1600px;padding:20px';const label=document.createElement('p');label.id='owned-scroll-anchor';label.style.marginTop='160px';label.textContent='Owned scroll-anchor stress fixture';block.append(label);document.body.append(block)}""")
                    if width<768:
                        # Now place the reservation above the viewport and choose
                        # a visible document point below it. Compare the exact
                        # point before/after collapse to detect scroll jumps.
                        await ins.evaluate("e=>{const b=e.parentElement.getBoundingClientRect();scrollTo({top:scrollY+b.bottom+24,behavior:'instant'})}")
                        await asyncio.sleep(.4)
                        anchor=await page.locator('#owned-scroll-anchor').evaluate("""e=>{const b=e.getBoundingClientRect(),hit=document.elementFromPoint(b.left+b.width/2,b.top+b.height/2);window.__qaAnchor=e;return {text:e.textContent,top:b.top,hit:hit===e||e.contains(hit)}}""")
                        pre=await metric('below-before-collapse')
                        shots.append(await snap(page,name+'-above-before-collapse'))
                        await change('unfilled');m=await metric('below-after-collapse')
                        after=await page.evaluate("window.__qaAnchor?{text:window.__qaAnchor.textContent,top:window.__qaAnchor.getBoundingClientRect().top}:null")
                        evidence['anchor']={'before':anchor,'after':after}
                        checks['aboveOffscreenCollapse']=pre['reservation']['bottom']<=0 and m['reservation']['height']==0
                        checks['visibleAnchorStable']=anchor is not None and anchor['hit'] and after is not None and anchor['text']==after['text'] and abs(anchor['top']-after['top'])<=2
                        checks['belowCollapseCLS']=m['cls']-pre['cls']<.01
                        shots.append(await snap(page,name+'-above-collapse'))
                checks['noPageErrors']=not errors
                checks['onlyOneSyntheticAdScript']=stats['adScript']==1
                row={'group':'ad','case':name,'locale':locale,'width':width,'checks':checks,'evidence':evidence,'pageErrors':errors,'screens':shots,'result':'PASS' if all(checks.values()) else 'FAIL'}
                results.append(row);print(json.dumps(row,ensure_ascii=False),flush=True)
            finally:await ctx.close()
        await browser.close()
    (args.screens/'report.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf8')
    assert all(r['result']=='PASS' for r in results), [(r.get('case',r['locale']),[key for key,ok in r['checks'].items() if not ok]) for r in results if r['result']!='PASS']

if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--origin',required=True);ap.add_argument('--chromium')
    ap.add_argument('--screens','--evidence',dest='screens',required=True,type=Path);ap.add_argument('--locales',default=','.join(LOCALES))
    ap.add_argument('--mobile-all',action='store_true');ap.add_argument('--status-only',action='store_true');ap.add_argument('--ad-only',action='store_true');ap.add_argument('--light',action='store_true');ap.add_argument('--dark',action='store_true')
    args=ap.parse_args();u=urlsplit(args.origin)
    if u.scheme!='http' or u.hostname not in ('127.0.0.1','localhost') or u.path not in ('','/') or u.username or u.password or u.query or u.fragment:ap.error('loopback required')
    args.origin=args.origin.rstrip('/');args.screens.mkdir(parents=True,exist_ok=True)
    asyncio.run(run(args))
