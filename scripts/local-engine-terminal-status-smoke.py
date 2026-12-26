"""Real browser, real website result card, synthetic loopback /status responses.
No media is downloaded; no real engine or platform is contacted. A fresh page
parses a controlled owned-media result, then the bridge advances through
terminal and active snapshots. The same assertions expose the old UI red.
"""
import argparse
import asyncio
import json
from pathlib import Path
from urllib.parse import urlsplit

from playwright.async_api import async_playwright, expect

SOURCE = 'https://fixture.invalid/owned-post'
VIDEO = 'https://fixture.invalid/owned-video.mp4'
AUDIO = 'https://fixture.invalid/owned-silent.wav'
LOCALES = {
    'en': (1366, 'Local download', 'Latest local engine job', 'Partial output'),
    'zh': (320, '本机下载', '最近一次本机任务', '部分完成'),
    'zh-tw': (320, '本機下載', '最近一次本機工作', '部分完成'),
    'ja': (390, 'ローカル保存', '直近のローカルジョブ', '一部のみ完成'),
    'es': (390, 'Descarga local', 'Última tarea local', 'Resultado parcial'),
    'ru': (320, 'Локальная загрузка', 'Последняя локальная задача', 'Частичный результат'),
}
BASE = {'ok': True, 'version': '1.7.0', 'bridgeProtocol': 5, 'queueCapacity': 25,
        'queueLength': 0, 'queuedJobs': [], 'ffmpegReady': True, 'ytDlpReady': True,
        'batchDownloadReady': True, 'busy': False, 'state': 'ready', 'status': 'Ready',
        'detail': 'Waiting', 'progress': 0.0}

def cases():
    return [
        ('track', {'busy': True, 'state':'downloading', 'status':'Downloading', 'progress': 99.9, 'progressDeterminate':True,'progressScope':'file'}),
        ('job-progress', {'busy':True,'state':'downloading','status':'Downloading','progress':37.25,'progressDeterminate':True,'progressScope':'job'}),
        ('processing', {'busy':True,'state':'processing','status':'Processing','progress':99.9,'progressDeterminate':False,'progressScope':'processing'}),
        ('partial', {'state':'failed','status':'Partial output','progress':50,'progressDeterminate':False,'progressScope':'job','outputOutcome':'partial','verifiedOutputCount':1,'verifiedItemCount':1,'expectedItemCount':2}),
        ('archive', {'state':'failed','status':'Archive skipped','progress':0,'progressDeterminate':False,'progressScope':'job','outputOutcome':'archive-skip','verifiedOutputCount':0}),
        ('empty', {'state':'failed','status':'No output produced','progress':0,'progressDeterminate':False,'progressScope':'job','outputOutcome':'no-output','verifiedOutputCount':0}),
        ('archive-uncertain', {'state':'failed','status':'No output produced','progress':0,'outputOutcome':'archive-unverified'}),
        ('legacy-failed', {'state':'failed','status':'Download failed','progress':100}),
        ('cancelled', {'state':'cancelled','status':'Cancelled','progress':99}),
        ('completed', {'state':'completed','status':'Completed','progress':100,'progressDeterminate':True,'progressScope':'job','outputOutcome':'complete','verifiedOutputCount':2,'verifiedItemCount':2,'expectedItemCount':2}),
        ('legacy-completed', {'state':'completed','status':'Completed','progress':100}),
        ('legacy-busy', {'state':'downloading','status':'Downloading','busy':True,'progress':100}),
        ('malformed-busy', {'state':'downloading','status':'Downloading','busy':True,'progress':'100','progressDeterminate':True,'progressScope':'file'}),
        ('terminal-busy', {'state':'failed','status':'Partial output','busy':True,'progress':99,'outputOutcome':'partial','verifiedOutputCount':1,'verifiedItemCount':1,'expectedItemCount':2}),
    ]

async def main(args):
    evidence = []
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(executable_path=args.chromium, args=[
            '--disable-background-networking', '--disable-component-update',
            '--disable-sync','--no-proxy-server',
            '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1'
        ])
        for locale in args.locales.split(','):
            width, title, latest, partial = LOCALES[locale]
            states = cases() if locale in ('en','zh') else [case for case in cases() if case[0]=='partial']
            current = {'name':'ready','receipt':dict(BASE)}
            seen = {}
            errors = []
            ctx = await browser.new_context(viewport={'width':width,'height':844},service_workers='block')
            async def route(r):
                u=urlsplit(r.request.url)
                if u.hostname in ('localhost','127.0.0.1') and u.port in (17836,17837):
                    headers={'access-control-allow-origin':args.origin,'access-control-allow-methods':'GET,OPTIONS','access-control-allow-headers':'content-type','access-control-allow-private-network':'true','cache-control':'no-store'}
                    if r.request.method=='OPTIONS':return await r.fulfill(status=204,headers=headers)
                    if u.path=='/status' and r.request.method=='GET':
                        name=current['name']
                        receipt=dict(current['receipt'])
                        seen[name]=seen.get(name,0)+1
                        return await r.fulfill(json=receipt,headers=headers)
                    return await r.abort()
                if r.request.url.startswith(args.origin+'/') and u.path=='/api/web-document':
                    return await r.fulfill(json={'success':True,'data':{'platform':'generic','url':SOURCE,'title':'Owned terminal receipt QA','kind':'video','noteType':'video','videoAudioMode':'separate','downloadVideoUrl':VIDEO,'originDownloadVideoUrl':VIDEO,'downloadAudioUrl':AUDIO,'originDownloadAudioUrl':AUDIO,'mediaActions':{'video':'merge-then-download','audio':'direct-download'}}})
                if r.request.url.startswith(args.origin+'/') and r.request.method=='GET' and not u.path.startswith('/api/') and r.request.resource_type!='media':
                    return await r.continue_()
                # Unrelated browser ads/analytics/media are blocked.
                return await r.abort()
            await ctx.route('**/*',route)
            page=await ctx.new_page()
            page.on('pageerror',lambda exc:errors.append(str(exc)))
            try:
                await page.goto(args.origin+'/'+locale,wait_until='domcontentloaded',timeout=90000)
                await page.locator('#url').fill(SOURCE,timeout=60000)
                await page.locator('form button[type=submit]').first.click(timeout=30000)
                folder={'en':'Open folder','zh':'打开文件夹','zh-tw':'開啟資料夾','ja':'フォルダーを開く','es':'Abrir carpeta','ru':'Открыть папку'}[locale]
                card=page.locator('section').filter(has=page.get_by_role('button',name=folder,exact=True)).last
                await expect(card).to_be_visible(timeout=30000)
                await expect(card).to_contain_text(BASE['version'],timeout=20000)
                for name, state in states:
                    current['name']=name
                    current['receipt']={**BASE,**state,'detail':'ENGINE-FIXTURE-'+name}
                    for _ in range(100):
                        if seen.get(name):break
                        await asyncio.sleep(.1)
                    else:raise AssertionError('No status poll for '+name)
                    # Let queued response and React update commit.
                    await asyncio.sleep(.35)
                    receipt=card.locator('[data-local-engine-terminal]')
                    progress=card.locator('[data-local-engine-progress]')
                    visible=await card.inner_text()
                    correct_detail=('ENGINE-FIXTURE-'+name) in visible
                    terminal=state['state'] in ('completed','failed','cancelled')
                    expected_numbers=name in ('track','job-progress')
                    expected_percent=99 if name=='track' else 37
                    english={'partial':'Partial output','archive':'Skipped by archive','empty':'No final file produced','archive-uncertain':'Output unverified','legacy-failed':'Download failed','cancelled':'Cancelled','completed':'Verified complete','legacy-completed':'Engine reports completion','terminal-busy':'Partial output','track':'Current file / track','job-progress':'Job progress','processing':'Processing · progress unknown','legacy-busy':'Progress unknown','malformed-busy':'Progress unknown'}
                    chinese={'partial':'部分完成','archive':'归档跳过','empty':'未生成最终文件','archive-uncertain':'成品未核验','legacy-failed':'下载失败','cancelled':'已取消','completed':'核验完成','legacy-completed':'引擎报告完成','terminal-busy':'部分完成','track':'当前文件 / 轨道','job-progress':'任务进度','processing':'正在处理 · 进度未知','legacy-busy':'进度未知','malformed-busy':'进度未知'}
                    expected_label=(english if locale=='en' else chinese)[name] if locale in ('en','zh') else partial
                    checks={
                        'detail':correct_detail,
                        'terminal':(await receipt.count()==1) if terminal else (await receipt.count()==0),
                        'latestInLocale':latest in visible if terminal else latest not in visible,
                        'localizedLabel':expected_label in visible,
                        'boundedOrUnknown':('100%' not in visible and (f'{expected_percent}%' in visible if expected_numbers else True)),
                        'progressSemantics':(await progress.get_by_role('progressbar').count()==(1 if expected_numbers else 0)),
                        'noHorizontalOverflow':await page.evaluate('document.documentElement.scrollWidth<=innerWidth'),
                    }
                    # For terminal outputs, ensure no progressbar even if a
                    # malformed/legacy bridge says failed progress was 100.
                    if expected_numbers:
                        bars=progress.get_by_role('progressbar')
                        checks['ariaPercent']=await bars.count()==1 and await bars.first.get_attribute('aria-valuenow')==str(expected_percent)
                    if terminal:
                        checks['terminalNoProgressbar']=await receipt.get_by_role('progressbar').count()==0
                        if name in ('partial','terminal-busy','completed'):
                            count=1 if name!='completed' else 2
                            checks['partialCounts']=f'{count}/2' in visible
                        # Real controls must remain usable after the terminal job
                        # (except while the backend is explicitly still busy).
                        if not state.get('busy'):
                            launch={'en':'Download finished file','zh':'下载最终成品','zh-tw':'下載最終成品','ja':'完成ファイルを保存','es':'Descargar archivo final','ru':'Скачать итоговый файл'}[locale]
                            checks['nextActionEnabled']=await card.get_by_role('button',name=launch,exact=True).is_enabled()
                    status_region=receipt if terminal else progress
                    checks['statusFontReadable']=await status_region.count()==1 and await status_region.evaluate(
                        """e=>{const text=[...e.querySelectorAll('p,span')].filter(n=>n.textContent.trim()&&n.children.length===0&&n.getBoundingClientRect().width>0);
                        const size=n=>parseFloat(getComputedStyle(n).fontSize);
                        const detail=e.querySelector('p:last-of-type'),label=e.matches('[data-local-engine-terminal]')?e.querySelector('p:nth-child(2)'):null;
                        return text.length>0&&text.every(n=>size(n)>=12)&&detail&&size(detail)>=13&&(!label||size(label)>=13)}""")
                    marker=receipt if terminal and await receipt.count() else card
                    await marker.scroll_into_view_if_needed()
                    shot=f'{locale}-{name}.png'
                    await marker.screenshot(path=str(args.screens/shot))
                    result={'locale':locale,'width':width,'case':name,'result':'PASS' if all(checks.values()) else 'FAIL','bridge':current['receipt'],'visibleText':visible,'checks':checks,'pageErrors':list(errors),'screenshot':shot}
                    evidence.append(result)
                    print(json.dumps(result,ensure_ascii=False),flush=True)
                assert not errors, errors
            except Exception:
                await page.screenshot(path=str(args.screens/f'{locale}-failure.png'),full_page=True)
                print('PAGE_ERRORS',errors,flush=True)
                raise
            finally:
                await ctx.close()
        await browser.close()
    (args.screens/'report.json').write_text(json.dumps(evidence,ensure_ascii=False,indent=2),encoding='utf-8')
    assert all(row['result']=='PASS' for row in evidence), [(r['locale'],r['case'],r['checks']) for r in evidence if r['result']!='PASS']

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--origin',required=True)
    p.add_argument('--chromium')
    p.add_argument('--locales',default=','.join(LOCALES))
    p.add_argument('--screens','--evidence',dest='screens',type=Path,required=True)
    args=p.parse_args()
    u=urlsplit(args.origin)
    if u.hostname not in ('127.0.0.1','localhost','::1') or u.scheme not in ('http','https') or u.path not in ('','/') or u.username or u.password or u.query or u.fragment:p.error('loopback origin required')
    args.origin=args.origin.rstrip('/')
    args.screens.mkdir(parents=True,exist_ok=True)
    asyncio.run(main(args))
