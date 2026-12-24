"""Real browser batch cancellation, late-response isolation, resume and export.
All parse responses are synthetic captions, no external network or media.
"""
import argparse
import asyncio
import csv
import io
import json
from pathlib import Path
import time
from urllib.parse import parse_qs, urlsplit
import zipfile

from playwright.async_api import async_playwright, expect

LABELS=[
('en','Batch captions & media collection','Collect','Start new collection','Continue unfinished','Retry failed','Stop',' · stopped','Pending','Failed','Succeeded','Building Excel; this step cannot be stopped.','Excel workbook generated','Export ZIP'),
('zh','批量文案与图文采集','开始采集','开始新批次','继续未完成','重试失败项','停止',' · 已停止','待处理','失败','成功','正在生成 Excel，此步骤不可停止。','Excel 已生成','整套 ZIP 归档'),
('zh-tw','批次擷取文案與媒體','開始擷取','開始新批次','繼續未完成','重試失敗項目','停止',' · 已停止','待處理','失敗','成功','正在產生 Excel，此步驟無法停止。','已產生 Excel 工作簿','匯出 ZIP'),
('ja','キャプションとメディアの一括収集','収集開始','新しい収集を開始','未完了を続行','失敗した項目を再試行','停止',' · 停止済み','未処理','失敗','成功','Excel を作成しています。この処理は停止できません。','Excel ブックを作成しました','ZIP で書き出す'),
('es','Recopilación de textos y archivos por lotes','Recopilar','Iniciar nueva recopilación','Continuar pendientes','Reintentar fallidos','Detener',' · detenido','Pendientes','Fallidos','Completados','Generando Excel; este paso no se puede detener.','Libro de Excel generado','Exportar ZIP'),
('ru','Пакетный сбор текстов и медиафайлов','Начать сбор','Начать новый сбор','Продолжить незавершённые','Повторить неудачные','Остановить',' · остановлено','Ожидают','Ошибок','Успешно','Создаётся Excel; этот шаг нельзя остановить.','Книга Excel создана','Экспорт ZIP'),
]

async def until(predicate,timeout=20):
    end=time.monotonic()+timeout
    while not predicate():
        if time.monotonic()>end:raise TimeoutError('Expected synthetic route not observed')
        await asyncio.sleep(.025)

async def run(origin,chromium,locales):
    async with async_playwright() as pw:
        browser=await pw.chromium.launch(executable_path=chromium,args=['--disable-dev-shm-usage'])
        try:
            for lang,heading,collect,new,cont,retry,stop,stopped,pending,failed,succeeded,excel_building,excel_done,zip_label in LABELS:
                if lang not in locales:continue
                extended=lang in ('en','zh')
                width=1280 if lang=='en' else 320
                urls=[f'https://fixture.invalid/{name}' for name in ('first','second','third')]
                edited='https://fixture.invalid/edited'
                bulk=[f'https://fixture.invalid/bulk-{i:02d}' for i in range(1,21)]
                attempts={url:0 for url in [*urls,edited,*bulk]}
                gates={(urls[0],1):asyncio.Event(),(urls[1],1):asyncio.Event()}
                if extended:gates[(urls[1],3)]=asyncio.Event()
                excel_entered=asyncio.Event();excel_release=asyncio.Event()
                hold_excel=False
                errors=[];unexpected=[];blocked_ancillary=[];failed_requests=[];stats_posts=[]
                context=await browser.new_context(viewport={'width':width,'height':844},service_workers='block',accept_downloads=True)
                # Observe the actual real fetch AbortSignal without changing fetch's behavior.
                await context.add_init_script("""(() => {
                  window.fixtureAborted=[];
                  const real=window.fetch;
                  window.fetch=function(input,init){
                    const url=typeof input==='string'?input:input.url;
                    if(url.includes('/api/web-document') && init?.signal){
                      const signal=init.signal;
                      const onAbort=()=>window.fixtureAborted.push(url);
                      signal.addEventListener('abort',onAbort,{once:true});
                      return real.call(this,input,init).finally(()=>signal.removeEventListener('abort',onAbort));
                    }
                    return real.call(this,input,init);
                  };
                })()""")

                async def route(r):
                    u=urlsplit(r.request.url)
                    if not r.request.url.startswith(origin+'/'):
                        # Homepage background status polling and optional ad
                        # scripts are not parse fallbacks; block them too.
                        if (u.hostname in ('localhost','127.0.0.1') and u.port==17836 and u.path=='/status' and r.request.method=='GET') or (u.hostname in ('pagead2.googlesyndication.com','www.googletagmanager.com') and r.request.resource_type=='script'):
                            blocked_ancillary.append(r.request.url)
                        else:unexpected.append(r.request.url)
                        await r.abort();return
                    if u.path=='/api/web-document':
                        src=parse_qs(u.query)['url'][0]
                        if src not in attempts:
                            unexpected.append(src);await r.abort();return
                        idx=attempts[src]=attempts[src]+1
                        gate=gates.get((src,idx))
                        if gate:
                            await gate.wait()
                            # Fulfill deliberately after the client stopped. Chromium
                            # may have detached this route already; either way no UI
                            # row or subsequent fallback may be emitted.
                            try:
                                await r.fulfill(json={'success':True,'data':{'platform':'generic','kind':'image','url':src,'title':'LATE SHOULD NOT APPEAR','textContent':'late caption'}})
                            except Exception:
                                pass
                            return
                        if src==urls[1] and idx==2:
                            await r.fulfill(status=400,json={'success':False,'code':'BAD_REQUEST','error':'Synthetic terminal rejection'})
                            return
                        label=src.rsplit('/',1)[-1].title()
                        await r.fulfill(json={'success':True,'data':{'platform':'generic','kind':'image','url':src,'title':label+' fixture','textContent':label+' caption'}})
                    elif u.path.startswith('/api/site-stats'):
                        if r.request.method=='POST':stats_posts.append(r.request.url)
                        await r.fulfill(json={'success':True,'data':{}})
                    elif u.path.startswith('/api/') or r.request.resource_type=='media':
                        unexpected.append(r.request.url);await r.abort()
                    elif hold_excel and 'collection-xlsx-' in u.path and u.path.endswith('.js'):
                        excel_entered.set();await excel_release.wait();await r.continue_()
                    else:
                        await r.continue_()

                await context.route('**/*',route)
                page=await context.new_page();page.on('pageerror',lambda err:errors.append(str(err)))
                page.on('requestfailed',lambda req:failed_requests.append(req.url) if '/api/web-document' in req.url else None)
                await page.goto(origin+'/'+lang,wait_until='domcontentloaded')
                work=page.locator('details').filter(has=page.get_by_text(heading,exact=True))
                await page.get_by_text(heading,exact=True).click()
                field=page.locator('#collection-links')
                state=work.get_by_role('status')
                rows=work.locator('[data-collection-row]')
                stop_button=work.get_by_role('button',name=stop,exact=True)
                def continued(n):return work.get_by_role('button',name=f'{cont} ({n})',exact=True)
                def failed_retry(n):return work.get_by_role('button',name=f'{retry} ({n})',exact=True)
                def summary(ok,err,remaining):return f'{succeeded} {ok}/3 · {failed} {err} · {pending} {remaining}'
                async def stop_now(ok,err,remaining):
                    t=time.monotonic();await stop_button.click()
                    await expect(state).to_have_text(summary(ok,err,remaining)+stopped,timeout=3500)
                    await expect(stop_button).to_be_disabled()
                    return round((time.monotonic()-t)*1000)
                async def assert_rows(names,failed_count=0):
                    await expect(rows).to_have_count(len(names))
                    assert await work.locator('[data-collection-row][data-status="failed"]').count()==failed_count
                    titles=await rows.locator('p:first-child').all_text_contents()
                    assert titles==names,titles
                    assert not await rows.filter(has_text='LATE SHOULD NOT APPEAR').count()
                async def download_csv(expected):
                    async with page.expect_download(timeout=20000) as evt:
                        await work.get_by_role('button',name='CSV',exact=True).click()
                    dl=await evt.value;assert dl.suggested_filename=='galaxy-collection.csv'
                    lines=list(csv.reader(io.StringIO(Path(await dl.path()).read_text(encoding='utf-8-sig'))))
                    assert [line[0] for line in lines[1:]]==expected,lines
                    return lines
                try:
                    await field.fill('\n'.join(urls))
                    await work.get_by_role('button',name=collect,exact=True).dblclick()
                    await until(lambda:attempts[urls[0]]==1)
                    first_ms=await stop_now(0,0,3)
                    await assert_rows([])
                    await expect(work.get_by_role('button',name='CSV',exact=True)).to_be_disabled()
                    await expect(continued(3)).to_be_enabled()
                    # Edit input; resume must use the prior batch snapshot, not the draft.
                    await field.fill(edited)
                    await continued(3).click()
                    await until(lambda:attempts[urls[1]]==1)
                    gates[(urls[0],1)].set()
                    await assert_rows(['First fixture'])
                    second_ms=await stop_now(1,0,2)
                    await expect(continued(2)).to_be_enabled()
                    await assert_rows(['First fixture'])
                    assert (await download_csv([urls[0]]))[1][5]=='First caption'
                    await continued(2).click()
                    await until(lambda:attempts[urls[1]]==2)
                    gates[(urls[1],1)].set()
                    await expect(state).to_have_text(summary(2,1,0),timeout=25000)
                    await assert_rows(['First fixture',urls[1],'Third fixture'],1)
                    await expect(failed_retry(1)).to_be_enabled()
                    await failed_retry(1).click()
                    if extended:
                        await until(lambda:attempts[urls[1]]==3)
                        retry_ms=await stop_now(2,1,0)
                        await assert_rows(['First fixture',urls[1],'Third fixture'],1)
                        gates[(urls[1],3)].set()
                        await failed_retry(1).click()
                    else:
                        retry_ms=None
                    await expect(state).to_have_text(summary(3,0,0),timeout=25000)
                    await assert_rows(['First fixture','Second fixture','Third fixture'])
                    assert attempts[urls[0]]==2 and attempts[urls[1]]==(4 if extended else 3) and attempts[urls[2]]==1 and attempts[edited]==0,attempts
                    await until(lambda:len(stats_posts)>=3)
                    assert len(stats_posts)==3,stats_posts
                    assert await field.input_value()==edited
                    lines=await download_csv(urls)
                    assert [line[5] for line in lines[1:]]==['First caption','Second caption','Third caption']
                    abort_signals=await page.evaluate('window.fixtureAborted')
                    assert len(abort_signals)==(3 if extended else 2),abort_signals
                    assert {parse_qs(urlsplit(url).query)['url'][0] for url in abort_signals}==set(urls[:2])
                    if extended:
                        # Hold the spreadsheet chunk; Stop must remain disabled while
                        # non-cancellable Excel generation is in progress.
                        hold_excel=True
                        async with page.expect_download(timeout=40000) as event:
                            await work.get_by_role('button',name='Excel (.xlsx)',exact=True).click()
                            await expect(state).to_have_text(excel_building)
                            await asyncio.wait_for(excel_entered.wait(),timeout=15)
                            await expect(stop_button).to_be_disabled()
                            await expect(work.get_by_role('button',name=new,exact=True)).to_be_disabled()
                            excel_release.set()
                        xlsx=await event.value
                        assert xlsx.suggested_filename=='galaxy-collection.xlsx'
                        with zipfile.ZipFile(await xlsx.path()) as book:
                            worksheet=book.read('xl/worksheets/sheet1.xml')
                            for word in (b'First caption',b'Second caption',b'Third caption'):assert word in worksheet
                        await expect(state).to_have_text(excel_done)
                        async with page.expect_download(timeout=40000) as event:
                            await work.get_by_role('button',name=zip_label,exact=True).click()
                        zipped=await event.value;assert zipped.suggested_filename=='galaxy-collection.zip'
                        with zipfile.ZipFile(await zipped.path()) as archive:
                            report=json.loads(archive.read('archive-report.json'));assert report['savedAssets']==0 and report['failures']==[]
                            for i,caption in enumerate(('First caption','Second caption','Third caption'),1):
                                assert archive.read(f'{i:03}/caption.txt').decode()==caption
                        # Starting a new batch explicitly uses the edited input.
                        await work.get_by_role('button',name=new,exact=True).click()
                        await expect(rows).to_have_count(1)
                        await assert_rows(['Edited fixture'])
                        await until(lambda:len(stats_posts)>=4)
                        assert len(stats_posts)==4
                        if lang=='en':
                            # Cross the legacy per-page threshold in the real
                            # workbench; an in-batch reload would lose rows.
                            for run_number in range(1,4):
                                await field.fill('\n'.join(bulk))
                                await work.get_by_role('button',name=new,exact=True).click()
                                await expect(state).to_have_text(f'{succeeded} 20/20 · {failed} 0 · {pending} 0',timeout=30000)
                                await expect(rows).to_have_count(20)
                                assert all(attempts[url]==run_number for url in bulk)
                            assert len(await page.evaluate('window.fixtureAborted'))==3
                            await download_csv(bulk)
                            await until(lambda:len(stats_posts)>=64)
                            assert len(stats_posts)==64
                    assert not unexpected and not errors,(unexpected,errors)
                    assert await page.evaluate('document.documentElement.scrollWidth<=innerWidth')
                    print(json.dumps({'locale':lang,'width':width,'firstStopMs':first_ms,'secondStopMs':second_ms,'retryStopMs':retry_ms,'abortSignals':len(abort_signals),'nativeRequestFailures':len(failed_requests),'statsPosts':len(stats_posts),'lateRows':0,'fallbackRequests':len(unexpected),'blockedBackgroundRequests':len(blocked_ancillary),'crossedLegacyThreshold':lang=='en','partialCSV':True,'fullCSV':True,'ExcelStopDisabled':extended,'ZIPAfterResume':extended,'overflow':0},ensure_ascii=False),flush=True)
                finally:
                    for gate in gates.values():gate.set()
                    excel_release.set()
                    await context.close()
        finally:
            await browser.close()

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--origin',required=True);parser.add_argument('--chromium');parser.add_argument('--locales',default=','.join(l[0] for l in LABELS));args=parser.parse_args()
    parts=urlsplit(args.origin)
    if parts.hostname not in ('127.0.0.1','localhost','::1') or parts.scheme not in ('http','https') or parts.path not in ('','/') or parts.username or parts.password or parts.query or parts.fragment:parser.error('local loopback origin required')
    asyncio.run(run(args.origin.rstrip('/'),args.chromium,set(args.locales.split(','))))
