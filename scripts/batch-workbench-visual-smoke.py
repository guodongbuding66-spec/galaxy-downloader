"""R51 actual batch workspace visual and receipt contract. Owned fixtures only.
Uses real Chromium clipboard/permission, file chooser, input, controls, exports
and controlled local bridge receipts. Never downloads an external media file.
"""
import argparse,asyncio,csv,hashlib,importlib.util,io,json,re
from pathlib import Path
from urllib.parse import urlsplit
from playwright.async_api import async_playwright,expect

ROOT=Path(__file__).resolve().parent
if not (ROOT/'batch-receipt-smoke.py').exists():ROOT=ROOT/'source/scripts'
sp=importlib.util.spec_from_file_location('existing_batch_receipt',ROOT/'batch-receipt-smoke.py');f=importlib.util.module_from_spec(sp);sp.loader.exec_module(f)
advsp=importlib.util.spec_from_file_location('existing_advanced',ROOT/'advanced-controls-smoke.py');adv=importlib.util.module_from_spec(advsp);advsp.loader.exec_module(adv)
TEXT=f.TEXT;RESULT=f.RESULT
CSV='url,title\r\nhttps://fixture.invalid/owned-csv-a,"A, quoted"\r\nhttps://fixture.invalid/owned-csv-b,"B\ncontinued"\r\nhttps://fixture.invalid/owned-csv-c,C\r\n'
LONG_NAME='QA-'+('LongUnbrokenSourceToken'*7)+'-精确尾部.csv'
MEDIA_ROWS=[1,2,3,100,101,102,103,104]
REJECTED={**RESULT,'ok':False,'code':'BATCH_REJECTED','attemptedCount':8,'acceptedCount':0,'rejectedCount':8,'startedCount':0,'queuedCount':0,'remainingCount':0,'stoppedCode':None,'outcomes':[dict(row=n,accepted=False,status=400,code='BAD_REQUEST') for n in MEDIA_ROWS]}
# width, theme, outer title, paste/import/clear, plan, localized best,
# submit pattern, receipt, filter/search/next/prev/export.
LOCALES={
'en':(1366,'light','Batch download workbench','Paste','Import TXT / CSV','Clear','Batch download plan','Best available','Submit 104 items to local queue','Submission receipt','Status filter','Row or code','Next','Previous','Export matching CSV'),
'zh':(320,'dark','批量下载工作台','粘贴','导入 TXT / CSV','清空','批量下载参数','最佳可用','提交 104 项到本地队列','批量提交回执','按状态筛选','行号或代码','下一页','上一页','导出筛选结果 CSV'),
'zh-tw':(390,'light','批次下載工作台','貼上','匯入 TXT / CSV','清空','批次下載參數','最佳可用','提交 104 項到本機佇列','批次提交回執','依狀態篩選','列號或代碼','下一頁','上一頁','匯出篩選結果 CSV'),
'ja':(390,'dark','一括ダウンロード','貼り付け','TXT / CSV を読込','クリア','一括ダウンロード設定','最高品質','104 件をローカル待ちに送信','一括送信の受付結果','状態で絞り込み','行番号またはコード','次へ','前へ','検索結果を CSV に出力'),
'es':(640,'light','Lote de descargas','Pegar','Importar TXT / CSV','Limpiar','Plan de descarga por lote','Mejor disponible','Enviar 104 elementos a la cola local','Comprobante del lote','Filtrar por estado','Fila o código','Siguiente','Anterior','Exportar resultados en CSV'),
'ru':(320,'dark','Пакетная загрузка','Вставить','Импорт TXT / CSV','Очистить','Параметры пакетной загрузки','Лучшее доступное','Отправить 104 элементов в локальную очередь','Отчёт об отправке пакета','Фильтр по статусу','Строка или код','Вперёд','Назад','Экспорт выборки в CSV')}
PASTED_TEXT={'en':'Batch input pasted','zh':'已粘贴批量输入','zh-tw':'已貼上批次輸入','ja':'一括入力を貼り付けました','es':'Entrada del lote pegada','ru':'Пакетный ввод вставлен'}
IMPORT_TEXT={'en':f'Imported {LONG_NAME}','zh':f'已导入 {LONG_NAME}','zh-tw':f'已匯入 {LONG_NAME}','ja':f'{LONG_NAME} を読み込みました','es':f'{LONG_NAME} importado','ru':f'Импортирован {LONG_NAME}'}
REVIEW_KEY='galaxy.batch.queue-review-required'
SUBMITTING={'en':'Submitting batch','zh':'正在提交批量任务','zh-tw':'正在提交批次工作','ja':'一括ジョブを送信中','es':'Enviando lote','ru':'Отправка пакета'}
EDGE="""e=>{const r=e.getBoundingClientRect(),ps=[[r.left+r.width/2,r.top+r.height/2],[r.left+4,r.top+4],[r.right-4,r.top+4],[r.left+4,r.bottom-4],[r.right-4,r.bottom-4]];return {rect:{x:r.x,y:r.y,w:r.width,h:r.height},points:ps.map(([x,y])=>{const h=document.elementFromPoint(x,y);return {x,y,hit:!!h&&e.contains(h),tag:h?.tagName,toast:!!h?.closest('[data-sonner-toast]'),text:h?.closest('button')?.textContent?.trim().slice(0,100)}})}}"""
TOASTS="""()=>[...document.querySelectorAll('[data-sonner-toast]')].map(e=>{const r=e.getBoundingClientRect(),s=getComputedStyle(e);return {x:r.x,y:r.y,w:r.width,h:r.height,text:e.textContent?.trim(),visible:s.display!=='none'&&s.visibility!=='hidden'&&+s.opacity>.01&&r.bottom>0&&r.top<innerHeight&&r.right>0&&r.left<innerWidth}}).filter(x=>x.visible)"""
OVERFLOW="""e=>{const nodes=[e,...e.querySelectorAll('div,section,summary,p,button,span,label,table')];return {document:document.documentElement.scrollWidth,viewport:innerWidth,cardWidth:e.clientWidth,cardScroll:e.scrollWidth,inner:nodes.filter(n=>n.getBoundingClientRect().width>4&&n.clientWidth>4&&n.scrollWidth>n.clientWidth+2).map(n=>({tag:n.tagName,w:n.clientWidth,scroll:n.scrollWidth,text:n.textContent?.trim().slice(0,80)})).slice(0,20)}}"""
# Reuse the R40 actual rendered text contrast evaluator, adding batch inputs.
VISUAL=adv.VISUAL.replace("span,p,h3,h4,legend,label,button,section>div", "span,p,h3,h4,legend,label,button,section>div,div,td,th").replace("input[type=text],label:has(input[type=checkbox])", "input[type=text],input[type=search],textarea,select,[role=combobox],label:has(input[type=checkbox])").replace(".filter(n=>n.getBoundingClientRect().width>0&&n.textContent.trim()", ".filter(n=>n.getBoundingClientRect().width>3&&n.getBoundingClientRect().height>3&&n.textContent.trim()").replace(".filter(n=>n.getBoundingClientRect().width>0).map", ".filter(n=>n.getBoundingClientRect().width>3&&n.getBoundingClientRect().height>3&&n.getAttribute('aria-hidden')!=='true').map").replace("n.closest('button')?.disabled===true&&n.tagName==='BUTTON'","n.closest('button')?.disabled===true")

async def actual(args):
 rows=[]
 async with async_playwright() as pw:
  browser=await pw.chromium.launch(executable_path=args.chromium,args=['--disable-background-networking','--disable-component-update','--disable-sync','--no-proxy-server','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1'])
  for locale in args.locales.split(','):
   width,theme,title,paste_label,import_label,clear_label,plan_title,best,submit_label,receipt_title,filter_label,search_label,nxt,prev,export_label=LOCALES[locale]
   dictionary=json.loads((ROOT.parent/'src/lib/i18n/dictionaries'/f'{locale}.json').read_text())
   ctx=await browser.new_context(viewport={'width':width,'height':844},service_workers='block',color_scheme=theme,accept_downloads=True)
   await ctx.grant_permissions(['clipboard-read','clipboard-write'],origin=args.origin)
   await ctx.add_init_script(f"localStorage.setItem('theme',{json.dumps(theme)})")
   mode='receipt';posts=[];errors=[];shots=[];toasts={};hold=asyncio.Event();first_post=asyncio.Event()
   async def route(r):
    u=urlsplit(r.request.url)
    if u.hostname in ('localhost','127.0.0.1') and u.port in (17836,17837):
     headers={'access-control-allow-origin':args.origin,'access-control-allow-methods':'GET,POST,OPTIONS','access-control-allow-headers':'content-type','access-control-allow-private-network':'true'}
     if r.request.method=='OPTIONS':return await r.fulfill(status=204,headers=headers)
     if u.path=='/status' and u.port==17836:return await r.fulfill(json={**adv.BASE,'queueCapacity':16,'version':'1.7.0'},headers=headers)
     if u.path=='/batch/download' and r.request.method=='POST' and u.port==17836:
      posts.append({'mode':mode,'host':u.hostname,'payload':r.request.post_data_json})
      if mode=='receipt':first_post.set();await hold.wait();return await r.fulfill(status=202,json=RESULT,headers=headers)
      if mode=='rejected':return await r.fulfill(status=400,json=REJECTED,headers=headers)
      return await r.abort('connectionreset')
     return await r.abort()
    if r.request.url.startswith(args.origin+'/') and r.request.method=='GET' and not u.path.startswith('/api/') and r.request.resource_type!='media':return await r.continue_()
    return await r.abort()
   await ctx.route('**/*',route);page=await ctx.new_page();page.on('pageerror',lambda exc:errors.append(str(exc)))
   async def snap(tag):
    name=f'{locale}-{tag}.png';await page.screenshot(path=str(args.evidence/name));shots.append(name)
   async def center(el):
    await el.evaluate("e=>e.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'})");await page.wait_for_timeout(50)
   async def capture_toast(tag):
    toasts[tag]=await page.evaluate(TOASTS)
   def safe_overflow(x):return x['document']<=x['viewport']+1 and x['cardScroll']<=x['cardWidth']+2 and not x['inner']
   def valid_visual(x):return x['fontMin']>=12 and x['ratioMin']>=4.5 and not x['clipped'] and all(t['w']>=44 and t['h']>=44 for t in x['targets'])
   def card_locator():return page.locator('details').filter(has=page.get_by_text(title,exact=True)).first
   async def open_card():
    card=card_locator();await card.locator('summary').first.click();return card
   try:
    await page.goto(args.origin+'/'+locale,wait_until='domcontentloaded',timeout=60000)
    await expect(page.locator('#url')).to_be_enabled(timeout=20000)
    await page.wait_for_function('(t)=>document.documentElement.classList.contains(t)',arg=theme)
    card=await open_card();entry=card.locator('#batch-workbench-input');await expect(entry).to_be_visible(timeout=15000)
    paste=card.get_by_role('button',name=paste_label,exact=True);import_btn=card.get_by_role('button',name=import_label,exact=True);clear=card.get_by_role('button',name=clear_label,exact=True)
    # Actual browser file chooser and in-memory owned CSV file. No host paths.
    await center(import_btn)
    async with page.expect_file_chooser() as choose:await import_btn.click()
    await (await choose.value).set_files({'name':LONG_NAME,'mimeType':'text/csv','buffer':CSV.encode()})
    await expect(entry).to_have_value(CSV.replace('\r\n','\n'))
    file_label=card.get_by_text(LONG_NAME,exact=True).first
    await expect(file_label).to_be_visible();await center(file_label);await page.wait_for_timeout(150)
    import_overflow=await card.evaluate(OVERFLOW);import_visual=await card.evaluate(VISUAL);await capture_toast('import');await snap('long-import')
    feedback=card.locator('[data-batch-input-feedback]')
    imported_feedback={'count':await feedback.count(),'role':await feedback.get_attribute('role') if await feedback.count()==1 else None,'text':await feedback.inner_text() if await feedback.count()==1 else None}
    inline_import=imported_feedback=={'count':1,'role':'status','text':IMPORT_TEXT[locale]}
    import_value=await entry.input_value();import_post_count=len(posts);no_post_import=not posts;file_name_count=await card.get_by_text(LONG_NAME,exact=True).count();single_filename=file_name_count==1
    await center(clear);await clear.click();await expect(entry).to_have_value('')
    clear_feedback_count=await feedback.count();clear_feedback=clear_feedback_count==0
    # Real browser clipboard. Permission denial is also a real isolated CDP
    # browser permission decision, not a stubbed navigator.clipboard method.
    await page.bring_to_front();await page.evaluate('(s)=>navigator.clipboard.writeText(s)',TEXT)
    await center(paste);await paste.click();await expect(entry).to_have_value(TEXT);await page.wait_for_timeout(150)
    pasted_feedback={'count':await feedback.count(),'role':await feedback.get_attribute('role') if await feedback.count()==1 else None,'text':await feedback.inner_text() if await feedback.count()==1 else None}
    inline_paste=pasted_feedback=={'count':1,'role':'status','text':PASTED_TEXT[locale]};paste_value=await entry.input_value();await capture_toast('paste');await snap('clipboard-paste')
    cdp=await ctx.new_cdp_session(page);info=(await cdp.send('Target.getTargetInfo'))['targetInfo'];bcdp=await browser.new_browser_cdp_session()
    permission={'permission':{'name':'clipboard-read'},'origin':args.origin,'browserContextId':info['browserContextId']}
    await bcdp.send('Browser.setPermission',{**permission,'setting':'denied'})
    denied=await page.evaluate("navigator.permissions.query({name:'clipboard-read'}).then(p=>p.state)")
    await center(paste);await paste.click();await page.wait_for_timeout(220)
    denied_feedback={'count':await feedback.count(),'role':await feedback.get_attribute('role') if await feedback.count()==1 else None,'text':await feedback.inner_text() if await feedback.count()==1 else None}
    inline_denied=denied_feedback=={'count':1,'role':'alert','text':f"{dictionary['errors']['clipboardFailed']} · {dictionary['errors']['clipboardPermission']}"}
    input_unchanged=await entry.input_value()==TEXT;await capture_toast('clipboard-denied');await snap('clipboard-denied')
    await bcdp.send('Browser.resetPermissions',{'browserContextId':info['browserContextId']});await ctx.clear_permissions();await ctx.grant_permissions(['clipboard-read','clipboard-write'],origin=args.origin)
    restored=await page.evaluate("navigator.permissions.query({name:'clipboard-read'}).then(p=>p.state)");await bcdp.detach();await cdp.detach()
    await page.bring_to_front();await page.evaluate('(s)=>navigator.clipboard.writeText(s)',TEXT);await center(paste);await paste.click();await expect(entry).to_have_value(TEXT)
    # Open the actual basic batch plan, check six-language defaults, then
    # change a quality and restore the first best option. Payload best stays
    # literal 'best' rather than leaking a translated display text.
    plan=card.locator('details').filter(has=page.get_by_text(plan_title,exact=True)).last
    await plan.locator('summary').click();combos=plan.get_by_role('combobox');await expect(combos).to_have_count(2)
    default_labels=[await x.inner_text() for x in await combos.all()]
    await combos.nth(1).click();await page.get_by_role('option',name='192 kbps',exact=True).click()
    await combos.nth(1).click();await page.get_by_role('option').first.click()
    await plan.locator('input[type=checkbox]').nth(1).check()
    await center(combos.first);await snap('batch-plan');plan_visual=await card.evaluate(VISUAL)
    # Verify actual center reachability of the main controls, not merely CSS.
    hits=[]
    for el in [import_btn,paste,clear,combos.first,combos.nth(1),plan.locator('label:has(input[type=checkbox])').nth(1)]:
     if not await el.is_enabled():continue
     await center(el);hits.append(await el.evaluate(EDGE))
    submit=card.get_by_role('button',name=submit_label,exact=True);await expect(submit).to_be_enabled(timeout=15000)
    await center(submit);await submit.focus();await page.keyboard.press('Enter');await asyncio.wait_for(first_post.wait(),5)
    await expect(entry).not_to_be_editable();await expect(card.get_by_role('button',name=SUBMITTING[locale],exact=True)).to_be_disabled();before_marker=await page.evaluate('(k)=>sessionStorage.getItem(k)',REVIEW_KEY)
    hold.set();await expect(card.get_by_text('BATCH_PARTIAL',exact=True)).to_be_visible(timeout=15000)
    tone_node=card.locator('[data-batch-receipt-tone][role=status]');partial_tone_value=await tone_node.get_attribute('data-batch-receipt-tone') if await tone_node.count()==1 else None;partial_tone=partial_tone_value=='warning'
    receipt=card.get_by_role('region',name=receipt_title,exact=True);table=receipt.get_by_role('table');await expect(table.locator('tbody tr')).to_have_count(20)
    next_btn=receipt.get_by_role('button',name=nxt,exact=True);prev_btn=receipt.get_by_role('button',name=prev,exact=True)
    # Align a real next-page button near the old bottom toast. Test the
    # actual bottom-right pixel and center, not a forced Playwright click.
    await next_btn.evaluate("e=>{const r=e.getBoundingClientRect();window.scrollTo({top:Math.max(0,scrollY+r.bottom-(innerHeight-20)),left:0,behavior:'instant'})}")
    await page.wait_for_timeout(100);edge=await next_btn.evaluate(EDGE);await capture_toast('receipt');await snap('receipt-edge-before')
    row_before_edge=await table.locator('tbody th').first.inner_text()
    corner=edge['points'][-1];await page.mouse.click(corner['x'],corner['y']);await page.wait_for_timeout(150)
    row_after_edge=await table.locator('tbody th').first.inner_text();edge_click=row_after_edge=='21';await snap('receipt-edge-after')
    if not edge_click:
     # Independent functional check after removing the observed overlay from
     # the actual pointer path; do not turn the failed edge assertion green.
     await center(next_btn);await next_btn.click();await expect(table.locator('tbody th').first).to_have_text('21')
    await next_btn.focus();await page.keyboard.press('Enter');await expect(table.locator('tbody th').first).to_have_text('41')
    await center(prev_btn);await prev_btn.click();await expect(table.locator('tbody th').first).to_have_text('21')
    await center(card.get_by_text('BATCH_PARTIAL',exact=True));await snap('receipt-status')
    state_filter=receipt.get_by_label(filter_label);lookup=receipt.get_by_label(search_label);export=receipt.get_by_role('button',name=export_label,exact=True)
    await state_filter.select_option('issue');await expect(table.locator('tbody th').first).to_have_text('4');await lookup.fill('99');await expect(table.locator('tbody tr')).to_have_count(1);await expect(table.locator('tbody th')).to_have_text('99');filtered_row=await table.locator('tbody th').inner_text()
    await lookup.fill('no-such-code');await expect(export).to_be_disabled();await lookup.fill('');await state_filter.select_option('all')
    await center(export)
    async with page.expect_download() as download:await export.click()
    dl=await download.value;file=args.evidence/f'{locale}-receipt.csv';await dl.save_as(file);body=file.read_text(encoding='utf-8-sig');data=list(csv.DictReader(io.StringIO(body)))
    export_ok=dl.suggested_filename=='galaxy-batch-receipt.csv' and len(data)==101 and [r['row'] for r in data]==[str(n) for n in range(1,102)] and [r['state'] for r in data].count('accepted')==4 and 'test-only' not in body and 'example.invalid' not in body
    await lookup.fill('queue');await expect(table.locator('tbody tr')).to_have_count(2);await state_filter.select_option('rejected');await expect(table.locator('tbody tr')).to_have_count(1);await expect(table.locator('tbody th')).to_have_text('101');rejected_row=await table.locator('tbody th').inner_text()
    await center(state_filter);await snap('receipt-filtered');receipt_visual=await receipt.evaluate(VISUAL);confirmed_visual=await card.evaluate(VISUAL);receipt_overflow=await card.evaluate(OVERFLOW)
    review=card.locator('#batch-reviewed-queue');await expect(review).not_to_be_checked();await expect(submit).to_be_disabled();known_marker=await page.evaluate('(k)=>sessionStorage.getItem(k)',REVIEW_KEY)
    await review.check();mode='unknown';await submit.click();warning=card.locator('[data-batch-review-required]');await expect(warning).to_be_visible(timeout=20000);await expect(submit).to_be_disabled();await expect(receipt).to_have_count(0)
    unknown_marker=await page.evaluate('(k)=>sessionStorage.getItem(k)',REVIEW_KEY);await center(warning);await capture_toast('unknown');await snap('unknown-review');unknown_visual=await card.evaluate(VISUAL);unknown_message=await warning.inner_text()
    # Editing/pasting new text must not unlock the uncertain queue marker.
    await entry.fill('https://fixture.invalid/owned-unverified-new')
    changed_submit=card.get_by_role('button',name=submit_label.replace('104','1'),exact=True)
    await expect(changed_submit).to_be_disabled()
    await entry.fill(TEXT);await expect(card.locator('[data-batch-review-required]')).to_be_visible();await expect(submit).to_be_disabled();await expect(card.locator('#batch-reviewed-queue')).not_to_be_checked()
    after_edit_marker=await page.evaluate('(k)=>sessionStorage.getItem(k)',REVIEW_KEY)
    reload_marker=None;rejected_ok=None;rejected_tone_value=None;after_rejected_marker=None
    if locale in ('en','zh'):
     await page.reload(wait_until='domcontentloaded');await expect(page.locator('#url')).to_be_enabled(timeout=20000);card=await open_card();entry=card.locator('#batch-workbench-input');await entry.fill(TEXT)
     submit=card.get_by_role('button',name=submit_label,exact=True);await expect(card.locator('[data-batch-review-required]')).to_be_visible(timeout=15000);await expect(submit).to_be_disabled();reload_marker=await page.evaluate('(k)=>sessionStorage.getItem(k)',REVIEW_KEY);await snap('unknown-reload')
     # Explicit user-style confirmation of the synthetic queue review permits
     # one new controlled request. A definite rejection has a true receipt,
     # clears the stored UNKNOWN marker, and is not called a completed file.
     await card.locator('#batch-reviewed-queue').check();mode='rejected';await submit.click();await expect(card.get_by_text('BATCH_REJECTED',exact=True)).to_be_visible(timeout=15000);await center(card.get_by_text('BATCH_REJECTED',exact=True));await capture_toast('rejected');await snap('definite-rejection')
     rejected_tone_node=card.locator('[data-batch-receipt-tone][role=status]');rejected_tone_value=await rejected_tone_node.get_attribute('data-batch-receipt-tone') if await rejected_tone_node.count()==1 else None;after_rejected_marker=await page.evaluate('(k)=>sessionStorage.getItem(k)',REVIEW_KEY)
     rejected_ok=after_rejected_marker is None and await card.get_by_role('region',name=receipt_title,exact=True).count()==1 and rejected_tone_value=='error'
    payloads=[p['payload'] for p in posts]
    expected_modes=['receipt','unknown']+(['rejected'] if locale in ('en','zh') else [])
    checks={
     'actualImport':no_post_import,'inlineImport':inline_import,'singleFilename':single_filename,'partialTone':partial_tone,'clearResetsFeedback':clear_feedback,
     'realClipboardPaste':input_unchanged and denied=='denied' and restored=='granted','inlinePaste':inline_paste,'localizedClipboardDenial':inline_denied,
     'bestLocalized':default_labels==[best,best],'importNoOverflow':safe_overflow(import_overflow),'importVisual':valid_visual(import_visual),'planVisual':valid_visual(plan_visual),
     'targetsCenterHit':all(h['points'][0]['hit'] for h in hits),'edgeNoOverlay':all(p['hit'] for p in edge['points']),'edgeActualPagination':edge_click,
     'receiptVisual':valid_visual(receipt_visual) and valid_visual(confirmed_visual),'receiptNoOverflow':safe_overflow(receipt_overflow),'exportExact':export_ok,'unknownVisual':valid_visual(unknown_visual),
     'opaqueGuard':isinstance(before_marker,str) and re.fullmatch('[a-f0-9]{32}',before_marker) is not None and known_marker is None and isinstance(unknown_marker,str) and re.fullmatch('[a-f0-9]{32}',unknown_marker) is not None and after_edit_marker==unknown_marker,
     'noAutoReplayExactDispatch':[p['mode'] for p in posts]==expected_modes and all(p['input']==TEXT and p['format']=='txt' for p in payloads),
     'bestPayloadPreserved':all(p['options']['videoQuality']=='best' and p['options']['audioQuality']=='best' for p in payloads) and payloads[0]['options']['includeSubtitle'] is True,
     'noFloatingFeedback':all(not t for t in toasts.values()),'noErrors':not errors,
    }
    if locale in ('en','zh'):checks['reloadGuard']=reload_marker==unknown_marker;checks['definiteRejection']=rejected_ok is True
    row=dict(locale=locale,width=width,theme=theme,result='PASS' if all(checks.values()) else 'FAIL',checks=checks,inputEvidence={'importedValue':import_value,'importPostCount':import_post_count,'fileNameCount':file_name_count,'importFeedback':imported_feedback,'clearFeedbackCount':clear_feedback_count,'pasteValue':paste_value,'pasteFeedback':pasted_feedback,'deniedFeedback':denied_feedback,'denied':denied,'restored':restored,'inputUnchanged':input_unchanged},receiptState={'partialTone':partial_tone_value,'rejectedTone':rejected_tone_value,'rowBeforeEdge':row_before_edge,'rowAfterEdge':row_after_edge,'filteredRow':filtered_row,'rejectedRow':rejected_row,'unknownMessage':unknown_message},importOverflow=import_overflow,importVisual=import_visual,planVisual=plan_visual,receiptVisual=receipt_visual,confirmedVisual=confirmed_visual,receiptOverflow=receipt_overflow,unknownVisual=unknown_visual,defaultLabels=default_labels,targetHits=hits,receiptEdge=edge,toastRects=toasts,posts=posts,markers={'before':before_marker,'known':known_marker,'unknown':unknown_marker,'afterEdit':after_edit_marker,'reload':reload_marker,'afterRejected':after_rejected_marker},export={'name':dl.suggested_filename,'rows':len(data),'sha256':hashlib.sha256(file.read_bytes()).hexdigest()},errors=errors,screens=shots)
    rows.append(row);print(json.dumps({k:row[k] for k in ('locale','result','checks','importOverflow','defaultLabels','toastRects','receiptEdge','export')},ensure_ascii=False),flush=True)
   except Exception:
    await page.screenshot(path=str(args.evidence/f'{locale}-harness-error.png'),full_page=True);print('ERRORS',errors,'POSTS',posts,flush=True);raise
   finally:hold.set();await ctx.close()
  await browser.close()
 (args.evidence/'report.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf-8')
 assert all(r['result']=='PASS' for r in rows),[(r['locale'],r['checks']) for r in rows if r['result']!='PASS']

if __name__=='__main__':
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--origin',required=True);p.add_argument('--chromium');p.add_argument('--evidence',type=Path,required=True);p.add_argument('--locales',default=','.join(LOCALES));args=p.parse_args()
 u=urlsplit(args.origin)
 if u.scheme!='http' or u.hostname not in ('127.0.0.1','localhost') or u.path not in ('','/') or u.username or u.password or u.query or u.fragment:p.error('loopback only')
 args.origin=args.origin.rstrip('/');args.evidence.mkdir(parents=True,exist_ok=True);asyncio.run(actual(args))
