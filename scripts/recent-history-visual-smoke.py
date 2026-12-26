"""R52 real history layout, source identity, and clipboard acceptance. Synthetic records, loopback only, no automatic external requests.
Actual production bundle and real browser permissions; no external source is opened.
"""
from pathlib import Path
from urllib.parse import parse_qs,urlsplit
import argparse,asyncio,json,re
from playwright.async_api import async_playwright,expect

CASES={
 'en':(1366,'light','History','Recent parses','Re-parse'),
 'zh':(320,'dark','历史记录','最近解析','重新解析'),
 'zh-tw':(390,'light','歷史記錄','最近解析','重新解析'),
 'ja':(390,'dark','履歴','最近の解析','再解析'),
 'es':(640,'light','Historial','Análisis recientes','Volver a analizar'),
 'ru':(320,'dark','История','Недавние разборы','Повторный анализ'),
}
TITLE='Owned-history-same-title-'+'VeryLongFileTitleWithNoSpaces'*8
URL_A='https://source-a.fixture.invalid/owned-source-a?private-token=test-only-aaa#fixture-a'
URL_B='https://source-b.fixture.invalid/owned-source-b?private-token=test-only-bbb#fixture-b'
URL_C='https://fixture-user:fixture-password@credentials.fixture.invalid/owned-credential-source?private-token=test-only-ccc#fixture-c'
TITLE_TEXT={
'en':('Show full title','Collapse title'),
'zh':('展开完整标题','收起标题'),
'zh-tw':('展開完整標題','收起標題'),
'ja':('タイトル全文を表示','タイトルを折りたたむ'),
'es':('Ver título completo','Contraer título'),
'ru':('Показать весь заголовок','Свернуть заголовок'),
}
EMPTY_TEXT={
'en':'No matching recent parses',
'zh':'没有匹配的最近解析记录',
'zh-tw':'沒有符合的最近解析記錄',
'ja':'一致する解析履歴はありません',
'es':'No hay análisis recientes que coincidan',
'ru':'Совпадающих недавних разборов нет',
}
COPY_TEXT={
'en':('Copy link','Original link copied','Could not copy the link. Check clipboard permissions.'),
'zh':('复制链接','已复制原始链接','无法复制链接，请检查剪贴板权限。'),
'zh-tw':('複製連結','已複製原始連結','無法複製連結，請檢查剪貼簿權限。'),
'ja':('リンクをコピー','元のリンクをコピーしました','リンクをコピーできません。クリップボードの権限を確認してください。'),
'es':('Copiar enlace','Enlace original copiado','No se pudo copiar el enlace. Revisa los permisos del portapapeles.'),
'ru':('Копировать ссылку','Исходная ссылка скопирована','Не удалось скопировать ссылку. Проверьте разрешения буфера обмена.'),
}
SEED=[
 dict(url=URL_A,title=TITLE,platform='generic',timestamp=1700000000000),
 dict(url=URL_B,title=TITLE,platform='generic',timestamp=1700000010000),
 dict(url=URL_C,title='Owned credential boundary',platform='generic',timestamp=1700000015000),
]+[dict(url=f'https://other.fixture.invalid/owned-{i:02d}',title=f'Owned synthetic history {i:02d}',platform='generic',timestamp=1700000020000+i) for i in range(12)]
INSPECT="""e=>{
 const rect=n=>{const p=n.getBoundingClientRect();return{x:p.x,y:p.y,width:p.width,height:p.height,right:p.right,bottom:p.bottom}};
 const rows=[...e.querySelectorAll('article')].map(n=>({
  rect:rect(n),width:n.clientWidth,scrollWidth:n.scrollWidth,
  title:(()=>{const h=n.querySelector('h3'),s=getComputedStyle(h);return{rect:rect(h),width:h.clientWidth,scrollWidth:h.scrollWidth,font:parseFloat(s.fontSize),height:h.clientHeight,scrollHeight:h.scrollHeight,lineHeight:parseFloat(s.lineHeight),lineClamp:s.webkitLineClamp,overflow:s.overflow,textOverflow:s.textOverflow,whiteSpace:s.whiteSpace}})(),
  time:(()=>{const h=n.querySelector('time'),s=getComputedStyle(h);return{rect:rect(h),visible:!!h.getClientRects().length,text:h.innerText,dateTime:h.dateTime,font:parseFloat(s.fontSize)}})(),
  actionSizes:[...n.querySelectorAll('button,a')].map(h=>({text:h.innerText,rect:rect(h),font:parseFloat(getComputedStyle(h).fontSize)})),
 }));
 const inner=[e,...e.querySelectorAll('div,section,article,button,a,input,h3,time')].filter(h=>h.clientWidth>3&&h.getClientRects().length).map(h=>({
  tag:h.tagName,classes:h.className,rect:rect(h),cw:h.clientWidth,sw:h.scrollWidth,ch:h.clientHeight,sh:h.scrollHeight,sl:h.scrollLeft,st:h.scrollTop,overflowX:getComputedStyle(h).overflowX,overflowY:getComputedStyle(h).overflowY,font:parseFloat(getComputedStyle(h).fontSize)
 }));
 return {documentWidth:document.documentElement.scrollWidth,viewport:innerWidth,card:rect(e),rows,overflow:inner.filter(h=>h.sw>h.cw+2),nestedVertical:inner.filter(h=>['auto','scroll'].includes(h.overflowY)&&h.sh>h.ch+2)};
}"""
POINTS="""e=>{const r=e.getBoundingClientRect(),ps=[[r.x+r.width/2,r.y+r.height/2],[r.x+4,r.y+4],[r.right-4,r.y+4],[r.x+4,r.bottom-4],[r.right-4,r.bottom-4]],header=document.querySelector('header').getBoundingClientRect();return {rect:{x:r.x,y:r.y,w:r.width,h:r.height},headerBottom:header.bottom,points:ps.map(([x,y])=>{let o=document.elementFromPoint(x,y);return{x,y,hit:!!o&&e.contains(o),tag:o?.tagName,text:o?.innerText?.slice(0,40)}})}}"""

VISUAL="""e=>{
 const ctx=document.createElement('canvas').getContext('2d',{willReadFrequently:true});
 function color(v){ctx.clearRect(0,0,1,1);ctx.fillStyle=v;ctx.fillRect(0,0,1,1);let a=Array.from(ctx.getImageData(0,0,1,1).data);a[3]/=255;return a}
 function over(front,back){const a=front[3]+back[3]*(1-front[3]);return a?[0,1,2].map(i=>(front[i]*front[3]+back[i]*back[3]*(1-front[3]))/a).concat(a):[0,0,0,0]}
 function bg(el){let c=[0,0,0,0];for(let p=el;p&&c[3]<.9999;p=p.parentElement)c=over(c,color(getComputedStyle(p).backgroundColor));return over(c,[255,255,255,1])}
 function L(c){return c.slice(0,3).map(v=>v/255).map(v=>v<=.04045?v/12.92:((v+.055)/1.055)**2.4).reduce((sum,v,i)=>sum+v*[.2126,.7152,.0722][i],0)}
 const nodes=[...e.querySelectorAll('h3,p,span,time,div,button,a')].filter(n=>n.getBoundingClientRect().width>3&&n.getBoundingClientRect().height>3&&[...n.childNodes].some(x=>x.nodeType===Node.TEXT_NODE&&x.textContent.trim()));
 const rows=nodes.map(n=>{const s=getComputedStyle(n),back=bg(n),foreground=color(s.color),fg=over(foreground,back),ratio=(Math.max(L(fg),L(back))+.05)/(Math.min(L(fg),L(back))+.05);return{text:n.innerText.trim().slice(0,180),font:parseFloat(s.fontSize),ratio:Math.round(ratio*1000)/1000,clipped:n.clientWidth>3&&n.scrollWidth>n.clientWidth+2,disabled:!!n.closest('button:disabled')}})
 const targets=[...e.querySelectorAll('input,button,a')].filter(n=>n.getBoundingClientRect().width>3&&n.getBoundingClientRect().height>3).map(n=>{const r=n.getBoundingClientRect();return {text:n.innerText||n.placeholder||n.getAttribute('aria-label')||n.tagName,w:r.width,h:r.height}})
 return{rows,targets,fontMin:Math.min(...rows.map(x=>x.font)),ratioMin:Math.min(...rows.filter(x=>!x.disabled).map(x=>x.ratio)),clipped:rows.filter(x=>x.clipped)}
}"""
async def run(args):
 rows=[]
 async with async_playwright() as pw:
  browser=await pw.chromium.launch(executable_path=args.chromium,args=['--disable-dev-shm-usage','--disable-background-networking','--disable-component-update','--disable-sync','--no-proxy-server','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1'])
  try:
   for locale in args.locales.split(','):
    width,theme,header_name,heading,reparse_name=CASES[locale]
    ctx=await browser.new_context(viewport={'width':width,'height':844},service_workers='block',color_scheme=theme,locale='en-US',timezone_id='UTC',reduced_motion='reduce')
    await ctx.grant_permissions(['clipboard-read','clipboard-write'],origin=args.origin)
    await ctx.add_init_script('if(!sessionStorage.getItem("r52-seeded")){localStorage.setItem("theme",'+json.dumps(theme)+');localStorage.setItem("download-history",'+json.dumps(json.dumps(SEED))+');sessionStorage.setItem("r52-seeded","1")}')
    parse_calls=[];writes=[];errors=[];shots=[]
    async def route(r):
     u=urlsplit(r.request.url)
     if u.hostname in ('localhost','127.0.0.1') and u.port in (17836,17837):
      cors={'access-control-allow-origin':args.origin,'access-control-allow-methods':'GET,POST,OPTIONS','access-control-allow-headers':'content-type','access-control-allow-private-network':'true'}
      if r.request.method=='OPTIONS':return await r.fulfill(status=204,headers=cors)
      if u.path=='/status' and r.request.method=='GET':return await r.fulfill(json={'ok':True,'version':'0.15.2','bridgeProtocol':5,'batchDownloadReady':True,'queueCapacity':16},headers=cors)
      if r.request.method!='GET':writes.append((u.path,r.request.method))
      return await r.abort()
     if r.request.url.startswith(args.origin+'/') and u.path=='/api/web-document':
      source=parse_qs(u.query).get('url',[''])[0];parse_calls.append(source)
      assert source in (URL_A,URL_B), source
      return await r.fulfill(json={'success':True,'data':{'title':'Owned synthetic reparse result','desc':'Local controlled text fixture','type':'document','platform':'generic','url':source,'images':[]}})
     if r.request.url.startswith(args.origin+'/') and r.request.method=='GET' and not u.path.startswith('/api/') and r.request.resource_type!='media':return await r.continue_()
     return await r.abort()
    await ctx.route('**/*',route)
    page=await ctx.new_page();page.on('pageerror',lambda e:errors.append(str(e)))
    async def snap(name):
     n=f'{locale}-{name}.png';await page.screenshot(path=str(args.evidence/n));shots.append(n)
    try:
     await page.goto(args.origin+'/'+locale,wait_until='domcontentloaded')
     await page.wait_for_function('(t)=>document.documentElement.classList.contains(t)',arg=theme)
     trigger=page.locator('[data-recent-parse-trigger]')
     await expect(trigger).to_be_visible(timeout=15000)
     header=page.locator('header').first.get_by_role('button',name=header_name,exact=True)
     await header.focus();await page.keyboard.press('Shift+Tab');await page.keyboard.press('Tab')
     await page.keyboard.press('Enter');await expect(trigger).to_be_focused()
     await page.keyboard.press('Enter');await expect(trigger).to_have_attribute('aria-expanded','true')
     history=trigger.locator('xpath=ancestor::section[1]')
     rows_locator=history.locator('article')
     await expect(rows_locator).to_have_count(len(SEED))
     # Wait for actual rendered overflow detection; short rows must not get a needless disclosure.
     await expect(history.locator('[data-recent-title-toggle]')).to_have_count(2)
     await page.wait_for_timeout(150)
     await snap('initial')
     initial=await history.evaluate(INSPECT);initial_visual=await history.evaluate(VISUAL)
     # B must remain independently accessible even with the same exact title.
     a=history.locator('article').filter(has=page.locator(f'a[href="{URL_A}"]'))
     b=history.locator('article').filter(has=page.locator(f'a[href="{URL_B}"]'))
     await expect(a).to_have_count(1);await expect(b).to_have_count(1)
     await expect(a.get_by_role('heading',name=TITLE,exact=True)).to_have_count(1)
     await expect(b.get_by_role('heading',name=TITLE,exact=True)).to_have_count(1)
     full_title=b.get_by_role('heading',name=TITLE,exact=True)
     toggle=b.locator('[data-recent-title-toggle]')
     await expect(toggle).to_have_text(TITLE_TEXT[locale][0])
     await expect(toggle).to_have_attribute('aria-expanded','false')
     await toggle.evaluate("e=>e.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'})")
     title_hits_before=await toggle.evaluate(POINTS)
     await toggle.click()
     await expect(toggle).to_have_attribute('aria-expanded','true')
     await expect(toggle).to_have_text(TITLE_TEXT[locale][1])
     await full_title.evaluate("e=>e.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'})")
     expanded_title=await full_title.evaluate("h=>({text:h.innerText,height:h.clientHeight,scrollHeight:h.scrollHeight,width:h.clientWidth,scrollWidth:h.scrollWidth,lineClamp:getComputedStyle(h).webkitLineClamp})")
     await snap('expanded-full-title')
     await toggle.evaluate("e=>e.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'})")
     title_hits_after=await toggle.evaluate(POINTS)
     await snap('expanded-title-control')
     await toggle.click();await expect(toggle).to_have_attribute('aria-expanded','false')
     await expect(toggle).to_have_text(TITLE_TEXT[locale][0])
     collapsed_title=await full_title.evaluate("h=>({text:h.innerText,height:h.clientHeight,scrollHeight:h.scrollHeight,width:h.clientWidth,scrollWidth:h.scrollWidth,lineClamp:getComputedStyle(h).webkitLineClamp})")
     default_text=await history.inner_text()
     source_labels=await history.locator('[data-recent-parse-source]').all_inner_texts()
     # Raw href and navigation isolation, distinct from the safe visible source.
     hrefs=await rows_locator.locator('a').evaluate_all("nodes=>nodes.map(n=>({href:n.getAttribute('href'),target:n.target,rel:n.rel}))")
     action=b.get_by_role('button',name=reparse_name,exact=True)
     await action.evaluate("e=>e.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'})")
     await page.wait_for_timeout(70)
     edge=await action.evaluate(POINTS)
     await snap('same-title-target')
     afterScroll=await history.evaluate(INSPECT)
     # Search by an independent exact host token, not title text.
     search=history.get_by_role('textbox');await search.fill('source-b.fixture.invalid');await page.wait_for_timeout(150)
     searched_count=await rows_locator.count()
     searched_b=await b.count();searched_a=await a.count()
     await search.scroll_into_view_if_needed();await snap('known-url-search')
     await search.fill(URL_B);await expect(rows_locator).to_have_count(1)
     exact_search=(await a.count(),await b.count())
     await search.fill(TITLE);await expect(rows_locator).to_have_count(2)
     title_search=(await a.count(),await b.count())
     await search.fill('no-such-owned-record');await expect(rows_locator).to_have_count(0)
     empty_text=await history.get_by_role('status').inner_text()
     await search.fill('');await expect(rows_locator).to_have_count(len(SEED))
     # All actual primary controls and B row buttons hit at center + four corners.
     clear_name=json.loads((Path(__file__).resolve().parents[1]/'src/lib/i18n/dictionaries'/f'{locale}.json').read_text())['history']['clear']
     copy_label,copied,denied_message=COPY_TEXT[locale]
     source_link=b.locator('a');copy_b=b.get_by_role('button',name=copy_label,exact=True)
     controls={'search':search,'clear':history.get_by_role('button',name=clear_name,exact=True),'source':source_link,'copy':copy_b,'reparse':action}
     hits={}
     for name,el in controls.items():
      await el.evaluate("e=>e.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'})");await page.wait_for_timeout(50)
      hits[name]=await el.evaluate(POINTS)
     await controls['clear'].click()
     clear_dialog=page.get_by_role('alertdialog');await expect(clear_dialog).to_be_visible()
     dictionary=json.loads((Path(__file__).resolve().parents[1]/'src/lib/i18n/dictionaries'/f'{locale}.json').read_text())
     cancel=clear_dialog.get_by_role('button',name=dictionary['errors']['cancel'],exact=True)
     confirm=clear_dialog.get_by_role('button',name=clear_name,exact=True)
     await expect(cancel).to_be_visible();await expect(confirm).to_be_visible()
     dialog_hits={'cancel':await cancel.evaluate(POINTS),'clear':await confirm.evaluate(POINTS)}
     await snap('clear-confirmation')
     await cancel.click();await expect(clear_dialog).to_have_count(0);await expect(rows_locator).to_have_count(len(SEED))
     stored_after_cancel=await page.evaluate("JSON.parse(localStorage.getItem('download-history')).map(r=>r.url)")
     await page.bring_to_front()
     await copy_b.click()
     feedback_b=b.locator('[data-recent-copy-feedback]')
     await expect(feedback_b).to_have_text(copied)
     copied_b=await page.evaluate('navigator.clipboard.readText()')
     copy_state={'text':await feedback_b.inner_text(),'role':await feedback_b.get_attribute('role'),'value':copied_b}
     await feedback_b.evaluate("e=>e.scrollIntoView({block:'center',behavior:'instant'})")
     await snap('copy-original-b')
     copy_visual=await history.evaluate(VISUAL)
     # Actual Chrome permission decision, not a stubbed clipboard error.
     cdp=await ctx.new_cdp_session(page);info=(await cdp.send('Target.getTargetInfo'))['targetInfo'];bcdp=await browser.new_browser_cdp_session()
     permission={'permission':{'name':'clipboard-write'},'origin':args.origin,'browserContextId':info['browserContextId']}
     await bcdp.send('Browser.setPermission',{**permission,'setting':'denied'})
     denied_state=await page.evaluate("navigator.permissions.query({name:'clipboard-write'}).then(p=>p.state)")
     copy_a=a.get_by_role('button',name=copy_label,exact=True);await copy_a.click()
     denied_a=a.locator('[data-recent-copy-feedback]');await expect(denied_a).to_have_text(denied_message)
     denied_copy={'text':await denied_a.inner_text(),'role':await denied_a.get_attribute('role'),'permission':denied_state,'retainedValue':await page.evaluate('navigator.clipboard.readText()'),'bFeedback':await feedback_b.count()}
     await denied_a.evaluate("e=>e.scrollIntoView({block:'center',behavior:'instant'})");await snap('copy-permission-denied')
     denied_visual=await history.evaluate(VISUAL)
     await bcdp.send('Browser.resetPermissions',{'browserContextId':info['browserContextId']});await ctx.clear_permissions();await ctx.grant_permissions(['clipboard-read','clipboard-write'],origin=args.origin)
     restored_state=await page.evaluate("navigator.permissions.query({name:'clipboard-write'}).then(p=>p.state)")
     await bcdp.detach();await cdp.detach()
     # Optional deliberate delay of one genuine native clipboard write. A
     # second actual pointer hit during it must not admit a competing write.
     gate=None
     if locale in ('en','zh'):
      await page.evaluate('''()=>{const cb=navigator.clipboard,original=cb.writeText.bind(cb);window.__r52copyCalls=[];window.__r52releaseCopy=null;window.__r52restoreCopy=()=>{cb.writeText=original};cb.writeText=value=>{window.__r52copyCalls.push(value);return new Promise(resolve=>{window.__r52releaseCopy=resolve}).then(()=>original(value))}}''')
      await copy_a.click()
      await expect(copy_b).to_be_disabled()
      await search.fill('source-b.fixture.invalid');await expect(rows_locator).to_have_count(1);await expect(copy_b).to_be_disabled()
      await copy_b.evaluate("e=>e.scrollIntoView({block:'center',behavior:'instant'})")
      box=await copy_b.bounding_box();await page.mouse.click(box['x']+box['width']/2,box['y']+box['height']/2)
      gate_calls=await page.evaluate('window.__r52copyCalls.slice()')
      await snap('pending-other-row-disabled')
      await page.evaluate('window.__r52releaseCopy()');await expect(copy_b).to_be_enabled()
      gate_value=await page.evaluate('navigator.clipboard.readText()')
      await page.evaluate('window.__r52restoreCopy()')
      gate={'calls':gate_calls,'value':gate_value,'wrongFeedback':await feedback_b.count()}
      await search.fill('');await expect(rows_locator).to_have_count(len(SEED))
     # Copy the controlled credential-bearing source only when explicitly requested.
     c=history.locator('article').filter(has=page.locator(f'a[href="{URL_C}"]'))
     await c.get_by_role('button',name=copy_label,exact=True).click()
     await expect(c.locator('[data-recent-copy-feedback]')).to_have_text(copied)
     copied_c=await page.evaluate('navigator.clipboard.readText()')
     await c.locator('[data-recent-copy-feedback]').evaluate("e=>e.scrollIntoView({block:'center',behavior:'instant'})")
     await snap('credential-source-explicit-copy')
     # Actual old and future product behavior: preserve exact B and never auto-run.
     await action.scroll_into_view_if_needed();await action.focus();await page.keyboard.press('Shift+Tab');await page.keyboard.press('Tab')
     source_focus=await action.evaluate('e=>document.activeElement===e')
     await page.keyboard.press('Enter');await expect(page.locator('#url')).to_have_value(URL_B)
     await expect(page.locator('#url')).to_be_focused()
     no_auto_parse=not parse_calls
     refill={'input':await page.locator('#url').input_value(),'focused':await page.locator('#url').evaluate('e=>document.activeElement===e'),'fromActualTab':source_focus,'noAutoParse':no_auto_parse}
     await snap('exact-b-refill')
     button=page.locator('form button[type=submit]').first;await expect(button).to_be_enabled(timeout=15000)
     await button.click()
     await expect(page.get_by_role('heading',name='Owned synthetic reparse result',exact=True,level=2)).to_be_visible(timeout=15000)
     await expect(history.locator('[data-recent-title-toggle]')).to_have_count(1)
     await snap('explicit-parse')
     date_locale=await page.evaluate("""(loc)=>new Intl.DateTimeFormat(loc,{year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false}).format(new Date(1700000010000))""",locale)
     row=initial['rows'][1]
     def all_hit(hit):
      return hit['rect']['w']>=44 and hit['rect']['h']>=44 and all(p['hit'] and p['y']>=hit['headerBottom'] and p['y']<=844 and 0<=p['x']<=width for p in hit['points'])
     def visual_ok(v):
      return v['fontMin']>=12 and v['ratioMin']>=4.5 and not v['clipped'] and all(t['w']>=44 and t['h']>=44 for t in v['targets'])
     checks={
      'noDocumentOverflow':initial['documentWidth']<=width,
      'noInternalOverflow':not initial['overflow'] and not afterScroll['overflow'],
      'noUnnecessaryMobileInnerScroll':width>=768 or not initial['nestedVertical'],
      'fullTitleReadable':row['title']['scrollWidth']<=row['title']['width']+2 and row['title']['font']>=13 and expanded_title['text']==TITLE and expanded_title['height']>=expanded_title['scrollHeight']-2 and expanded_title['width']>=expanded_title['scrollWidth']-2 and expanded_title['lineClamp']=='none',
      'compactTitleActualDisclosure':row['title']['lineClamp']=='2' and row['title']['height']<=2*row['title']['lineHeight']+2 and collapsed_title['height']<collapsed_title['scrollHeight'] and collapsed_title['lineClamp']=='2' and all_hit(title_hits_before) and all_hit(title_hits_after) and await history.locator('[data-recent-title-toggle]').count()==1,

      'dateVisibleLocalized':row['time']['visible'] and row['time']['text']==date_locale and row['time']['font']>=12,
      'rowTargets44':all(x['rect']['height']>=44 and x['rect']['width']>=44 for x in row['actionSizes']),
      'targetCornerHits':all(p['hit'] for p in edge['points']),
      'sourceIdentityVisible':all(x in default_text for x in ('https://source-a.fixture.invalid/owned-source-a','https://source-b.fixture.invalid/owned-source-b','https://credentials.fixture.invalid/owned-credential-source')),
      'noPrivateQueryShown':not any(x in default_text for x in ('test-only-aaa','test-only-bbb','test-only-ccc','fixture-a','fixture-b','fixture-c','fixture-user','fixture-password')),
      'knownURLSearchExact':(searched_count,searched_a,searched_b)==(1,0,1) and exact_search==(0,1) and title_search==(1,1) and empty_text==EMPTY_TEXT[locale],
      'exactReparseKeyboard':source_focus and no_auto_parse and parse_calls==[URL_B],
      'noBridgeWritesOrErrors':not writes and not errors,
      'allFiveControlsCornerHits':all(all_hit(x) for x in hits.values()),
      'visualTypographyContrast':all(visual_ok(x) for x in (initial_visual,copy_visual,denied_visual)),
      'realClipboardExactB':copy_state=={'text':copied,'role':'status','value':URL_B},
      'realClipboardDeniedLocalized':denied_copy=={'text':denied_message,'role':'alert','permission':'denied','retainedValue':URL_B,'bFeedback':0} and restored_state=='granted',
      'exactExplicitCredentialCopy':copied_c==URL_C,
      'rowSafePending':gate==({'calls':[URL_A],'value':URL_A,'wrongFeedback':0} if locale in ('en','zh') else None),
      'actualSourceLinksPreserved':hrefs==[{'href':r['url'],'target':'_blank','rel':'noopener noreferrer'} for r in SEED] and await a.locator('a').get_attribute('href')==URL_A and await c.locator('a').get_attribute('href')==URL_C,
      'clearCancelPreservesStorage':stored_after_cancel==[r['url'] for r in SEED] and all(all_hit(x) for x in dialog_hits.values()),


     }
     if locale not in ('en','zh'):
      checks.pop('rowSafePending')
     result=dict(locale=locale,width=width,theme=theme,checks=checks,result='PASS' if all(checks.values()) else 'FAIL',initial=initial,afterScroll=afterScroll,edge=edge,search={'query':'source-b.fixture.invalid','count':searched_count,'a':searched_a,'b':searched_b,'exactURL':exact_search,'title':title_search,'noMatchText':empty_text},dateExpected=date_locale,titleProof={'expanded':expanded_title,'collapsed':collapsed_title,'beforeHits':title_hits_before,'afterHits':title_hits_after,'finalToggleCount':await history.locator('[data-recent-title-toggle]').count()},visual={'initial':initial_visual,'copy':copy_visual,'denied':denied_visual},hits=hits,dialogHits=dialog_hits,storedAfterCancel=stored_after_cancel,sourceLabels=source_labels,hrefs=hrefs,refill=refill,copyState=copy_state,deniedCopy=denied_copy,restored=restored_state,pendingGate=gate,explicitCredentialCopy=copied_c,sourceText=default_text,parseCalls=parse_calls,writes=writes,errors=errors,screens=shots)
     rows.append(result);print(locale,[(k,v) for k,v in checks.items() if not v],flush=True)
    except Exception:
     await snap('harness-error');print('errors',errors,'parseCalls',parse_calls,flush=True);raise
    finally:await ctx.close()
  finally:await browser.close()
 (args.evidence/'report.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf-8')
 if any(row['result']!='PASS' for row in rows):raise SystemExit(1)

if __name__=='__main__':
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--origin',required=True);p.add_argument('--chromium');p.add_argument('--evidence',type=Path,required=True);p.add_argument('--locales',default=','.join(CASES));args=p.parse_args()
 u=urlsplit(args.origin)
 if u.scheme!='http' or u.hostname not in ('127.0.0.1','localhost') or u.username or u.password or u.path not in ('','/') or u.query or u.fragment:p.error('loopback only')
 args.origin=args.origin.rstrip('/');args.evidence.mkdir(parents=True,exist_ok=False);asyncio.run(run(args))
