"""Actual document-result interface with self-made controlled parser replies.
Clipboard success is real within the disposable managed Chromium. Denial and
late-rejection modes are explicit fault injections; no external site is contacted.
"""
import argparse,asyncio,hashlib,json,re
from pathlib import Path
from urllib.parse import urlsplit,parse_qs
from playwright.async_api import async_playwright,expect

from document_actions_fixture import CASES, LOCALES, DOWNLOAD_FEEDBACK, A, B, C, TEXT_A, TEXT_B, MARKDOWN_C, payload, expected, safe

CLIPBOARD="""(()=>{const cb=navigator.clipboard,write=cb.writeText.bind(cb),read=cb.readText.bind(cb),exec=document.execCommand.bind(document);const q={mode:'pass',writes:[],execs:[],pending:null,read};Object.defineProperty(cb,'writeText',{configurable:true,value:function(value){q.writes.push({value,mode:q.mode});if(q.mode==='deny'||q.mode==='legacy')return Promise.reject(new DOMException('QA controlled denial','NotAllowedError'));if(q.mode==='defer'){return new Promise((resolve,reject)=>{q.pending={resolve,reject};q.mode='pass'})}return write(value)}});document.execCommand=function(command,...args){if(command!=='copy')return exec(command,...args);const e=document.activeElement;const row={mode:q.mode,value:e?.value??null,selected:e?.selectionStart===0&&e?.selectionEnd===e?.value?.length};q.execs.push(row);row.result=q.mode==='deny'?false:exec(command,...args);return row.result};window.__docQA=q;})()"""
POINTS="""e=>{const r=e.getBoundingClientRect(),head=document.querySelector('header')?.getBoundingClientRect();return {rect:{x:r.x,y:r.y,w:r.width,h:r.height},font:parseFloat(getComputedStyle(e).fontSize),header:head?.bottom||0,points:[[r.x+r.width/2,r.y+r.height/2],[r.x+4,r.y+4],[r.right-4,r.y+4],[r.x+4,r.bottom-4],[r.right-4,r.bottom-4]].map(([x,y])=>{const n=document.elementFromPoint(x,y);return{x,y,hit:!!n&&e.contains(n),toast:!!n?.closest('[data-sonner-toast]')}})}}"""
STYLE="""e=>{const s=getComputedStyle(e);return{focused:document.activeElement===e,focusVisible:e.matches(':focus-visible'),outline:s.outlineStyle,outlineWidth:parseFloat(s.outlineWidth),shadow:s.boxShadow}}"""
BODY="""e=>{const s=getComputedStyle(e),r=e.getBoundingClientRect();return {tag:e.tagName,text:e.value??e.textContent,clientWidth:e.clientWidth,scrollWidth:e.scrollWidth,clientHeight:e.clientHeight,scrollHeight:e.scrollHeight,font:parseFloat(s.fontSize),line:parseFloat(s.lineHeight),wrap:s.overflowWrap,readOnly:e.readOnly??false,visible:r.width>0&&r.height>0,focus:document.activeElement===e,selectionStart:e.selectionStart??null,selectionEnd:e.selectionEnd??null,length:(e.value??e.textContent).length,centerHit:!!document.elementFromPoint(r.x+r.width/2,r.y+r.height/2)&&e.contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2)),viewportTop:r.top,viewportBottom:r.bottom}}"""
VISUAL="""e=>{
 const ctx=document.createElement('canvas').getContext('2d',{willReadFrequently:true});
 function color(v){ctx.clearRect(0,0,1,1);ctx.fillStyle=v;ctx.fillRect(0,0,1,1);let a=Array.from(ctx.getImageData(0,0,1,1).data);a[3]/=255;return a}
 function over(front,back){const a=front[3]+back[3]*(1-front[3]);return a?[0,1,2].map(i=>(front[i]*front[3]+back[i]*back[3]*(1-front[3]))/a).concat(a):[0,0,0,0]}
 function bg(el){let c=[0,0,0,0];for(let p=el;p&&c[3]<.9999;p=p.parentElement)c=over(c,color(getComputedStyle(p).backgroundColor));return over(c,[255,255,255,1])}
 function L(c){return c.slice(0,3).map(v=>v/255).map(v=>v<=.04045?v/12.92:((v+.055)/1.055)**2.4).reduce((sum,v,i)=>sum+v*[.2126,.7152,.0722][i],0)}
 const nodes=[...e.querySelectorAll('p,span,div,button,textarea')].filter(n=>n.getBoundingClientRect().width>3&&n.getBoundingClientRect().height>3&&!n.closest('[aria-hidden=true]')&&[...n.childNodes].some(x=>x.nodeType===Node.TEXT_NODE&&x.textContent.trim()));
 const rows=nodes.map(n=>{const s=getComputedStyle(n),back=bg(n),fg=over(color(s.color),back),ratio=(Math.max(L(fg),L(back))+.05)/(Math.min(L(fg),L(back))+.05);
 return {text:[...n.childNodes].filter(x=>x.nodeType===Node.TEXT_NODE).map(x=>x.textContent).join(' ').trim().slice(0,180),tag:n.tagName,font:parseFloat(s.fontSize),line:parseFloat(s.lineHeight),ratio:Math.round(ratio*1000)/1000,clipped:n.clientWidth>3&&n.scrollWidth>n.clientWidth+2};});
 return {rows,ratioMin:Math.min(...rows.map(x=>x.ratio)),fontMin:Math.min(...rows.map(x=>x.font)),clipped:rows.filter(x=>x.clipped)}
}"""

async def run(args):
 rows=[]
 async with async_playwright() as pw:
  browser=await pw.chromium.launch(executable_path=args.chromium,args=['--disable-dev-shm-usage','--disable-background-networking','--disable-component-update','--disable-sync','--no-proxy-server','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1'])
  try:
   for locale in args.locales.split(','):
    profiles=CASES[locale] if args.profile=='all' else CASES[locale][:1]
    label,copy_label,txt_label,md_label,copied,failed,*_=LOCALES[locale]
    for width,theme in profiles:
     prefix=f'{locale}-{width}-{theme}';ctx=await browser.new_context(viewport={'width':width,'height':844},has_touch=width<600,service_workers='block',accept_downloads=True,color_scheme=theme,reduced_motion='reduce')
     await ctx.grant_permissions(['clipboard-read','clipboard-write'],origin=args.origin)
     await ctx.add_init_script(f"localStorage.setItem('theme',{json.dumps(theme)});")
     errors=[];blocked=[];parse_calls=[];shots=[];files=[];download_events=[];checks={};receipts={}
     async def route(r):
      u=urlsplit(r.request.url)
      if r.request.url.startswith(args.origin+'/') and u.path=='/api/web-document':
       src=parse_qs(u.query).get('url',[''])[0];parse_calls.append(src)
       if src in (A,B,C):return await r.fulfill(json=payload(src))
       return await r.abort()
      if r.request.url.startswith(args.origin+'/') and r.request.method=='GET' and not u.path.startswith('/api/') and r.request.resource_type!='media':return await r.continue_()
      blocked.append(r.request.url);return await r.abort()
     await ctx.route('**/*',route);page=await ctx.new_page();page.on('pageerror',lambda err:errors.append(str(err)));page.on('download',lambda dl:download_events.append(dl.suggested_filename))
     async def snap(tag):
      name=f'{prefix}-{tag}.png';await page.screenshot(path=str(args.evidence/name));shots.append(name)
     async def center(el):
      await el.evaluate("e=>e.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'})");await page.wait_for_timeout(50)
     async def controls():
      copy=page.get_by_role('button',name=copy_label,exact=True);await expect(copy).to_be_visible(timeout=30000)
      panel=copy.locator("xpath=ancestor::div[contains(concat(' ',normalize-space(@class),' '),' border-y ')][1]")
      disclosure=panel.locator('button[aria-expanded]');await expect(disclosure).to_have_count(1)
      txt=panel.get_by_role('button',name=txt_label,exact=True)
      md=panel.get_by_role('button',name=re.compile('^(?:'+re.escape(md_label)+'|Markdown)$'))
      await expect(md).to_be_visible()
      return panel,disclosure,copy,txt,md
     async def parse(src):
      await page.locator('#url').fill(src);await page.locator('form button[type=submit]').first.click()
      panel,disclosure,copy,txt,md=await controls();mark='OWNED-A-FIRST' if src==A else 'OWNED-B-SUMMARY' if src==B else 'OWNED-C-MARKDOWN-ONLY'
      await expect(panel).to_contain_text(mark,timeout=30000)
      return panel,disclosure,copy,txt,md
     async def target(el):
      await center(el);before=await el.evaluate(STYLE);raw=await el.evaluate(POINTS)
      await el.focus();await page.keyboard.press('Shift+Tab');await page.keyboard.press('Tab');await page.wait_for_timeout(30)
      return {'point':raw,'before':before,'focus':await el.evaluate(STYLE),'label':await el.get_attribute('aria-label'),'text':await el.inner_text()}
     def target_ok(t):
      p=t['point'];r=p['rect'];s=t['focus'];b=t['before'];ring=(s['outline'] not in ('none','hidden') and s['outlineWidth']>=2) or (s['shadow']!='none' and s['shadow']!=b['shadow'])
      return r['w']>=44 and r['h']>=44 and all(v['hit'] and p['header']<=v['y']<=844 and 0<=v['x']<=width for v in p['points']) and s['focused'] and s['focusVisible'] and ring
     async def activate(el,by='pointer'):
      await center(el)
      if by=='keyboard':await el.focus();await page.keyboard.press('Shift+Tab');await page.keyboard.press('Tab');await expect(el).to_be_focused();await page.keyboard.press('Enter')
      elif width<600:await el.tap()
      else:await el.click()
     async def current_feedback(panel,kind):
      # Both old floating and new inline feedback are observed, never fabricated.
      inline=panel.locator('[data-document-feedback]');toast=page.locator(f'[data-sonner-toast][data-type={kind}][data-mounted=true]').last
      await page.wait_for_function("([type,expected])=>{let d=document.querySelector('[data-document-feedback]');return !!(d&&d.textContent.trim()===expected&&d.getAttribute('role')===(type==='success'?'status':'alert'))||!!document.querySelector('[data-sonner-toast][data-type='+type+'][data-mounted=true]')}",arg=[kind,copied if kind=='success' else failed],timeout=6000)
      return {'inline':await inline.count()==1,'role':await inline.get_attribute('role') if await inline.count() else None,
            'inlineText':await inline.inner_text() if await inline.count() else '',
            'toast':await toast.count()==1 and await toast.is_visible(),'toastText':await toast.inner_text() if await toast.count() else ''}
     async def actual_export(el,source,fmt,tag):
      async with page.expect_download(timeout=15000) as pending:await activate(el,'keyboard' if width>=600 else 'pointer')
      download=await pending.value;raw=Path(await download.path()).read_bytes();name=f'{prefix}-{tag}.{fmt}'
      (args.evidence/name).write_bytes(raw);files.append(name)
      ex=expected(locale,source,fmt);status=el.locator("xpath=ancestor::div[contains(concat(' ',normalize-space(@class),' '),' border-y ')][1]").locator('[data-document-feedback]');await expect(status).to_have_text(DOWNLOAD_FEEDBACK[locale][0].replace('{format}','TXT' if fmt=='txt' else 'Markdown'));return {'feedback':{'role':await status.get_attribute('role'),'text':await status.inner_text()},'file':name,'size':len(raw),'sha256':hashlib.sha256(raw).hexdigest(),'expectedSha256':hashlib.sha256(ex).hexdigest(),'match':raw==ex,'suggested':download.suggested_filename,'containsText':(payload(source)['data']['textContent'] or MARKDOWN_C)[:17].encode() in raw}
     try:
      await page.goto(args.origin+'/'+locale,wait_until='domcontentloaded');await page.wait_for_function('(t)=>document.documentElement.classList.contains(t)',arg=theme)
      await page.evaluate(CLIPBOARD)
      panel,disclosure,copy,txt,md=await parse(A);await expect(txt).to_be_visible()
      await center(panel);await snap('initial')
      targets=[await target(t) for t in (disclosure,copy,txt,md)];receipts['targets']=targets
      visual=await panel.evaluate(VISUAL);receipts['visual']=visual;checks['normalSupportTextContrast']=visual['ratioMin']>=4.5 and visual['fontMin']>=13 and not visual['clipped']
      checks['physicalTargetsAndKeyboard']=all(target_ok(t) for t in targets)
      body=panel.locator('p').filter(has_text='OWNED-A-FIRST').first;collapsed=await body.evaluate(BODY);receipts['collapsed']=collapsed
      checks['readableTypography']=collapsed['font']>=15 and collapsed['line']/collapsed['font']>=1.45 and all(t['point']['font']>=13 for t in targets)
      checks['explicitDownloadMarkdownName']=await md.get_attribute('aria-label')==md_label
      # Actual keyboard disclosure. Preserve all text, allow vertical scroll only.
      await activate(disclosure,'keyboard');await expect(disclosure).to_have_attribute('aria-expanded','true')
      text_area=panel.locator('textarea[readonly]');expanded=await (text_area if await text_area.count() else body).evaluate(BODY);receipts['expanded']=expanded
      checks['expandedTextNoHorizontalOverflow']=expanded['text']==TEXT_A and expanded['scrollWidth']<=expanded['clientWidth']+1 and expanded['wrap'] in ('anywhere','break-word')
      await center(disclosure);await snap('expanded');await activate(disclosure,'keyboard');await expect(disclosure).to_have_attribute('aria-expanded','false')
      # Genuine clipboard success in the disposable browser.
      await page.evaluate("window.__docQA.mode='pass'");await activate(copy,'keyboard' if width>=600 else 'pointer')
      await page.wait_for_function('(expected)=>window.__docQA.read().then(v=>v===expected)',arg=TEXT_A)
      success=await current_feedback(panel,'success');receipts['success']=success
      receipts['clipboardAfterPrimary']=await page.evaluate('window.__docQA.read()');checks['realClipboardExact']=receipts['clipboardAfterPrimary']==TEXT_A
      checks['inlineLocalizedSuccess']=success['inline'] and success['role']=='status' and success['inlineText'].strip()==copied and not success['toast']
      notification=page.locator('[data-sonner-toast][data-type=success][data-mounted=true]').last
      y=806
      if await notification.count() and await notification.is_visible():
       nr=await notification.bounding_box();y=nr['y']+nr['height']/2
      await txt.evaluate("(e,y)=>{const r=e.getBoundingClientRect();scrollTo({top:scrollY+r.y+r.height/2-y,behavior:'instant'})}",y);await page.wait_for_timeout(80)
      next_hit=await txt.evaluate(POINTS);receipts['nextAfterCopy']=next_hit;checks['noCopyToastObstruction']=all(p['hit'] for p in next_hit['points']) and not success['toast'];await snap('copy-feedback')
      # Clear legacy global toast before independently exercising actual downloads.
      await page.mouse.move(1,1)
      if success['toast']:await page.wait_for_timeout(2500)
      ta=await actual_export(txt,A,'txt','body');ma=await actual_export(md,A,'md','body');receipts['bodyExports']=[ta,ma];checks['localizedBodyExportsExact']=ta['match'] and ma['match']
      # Fault injection before any browser save can be requested. Preserve original URL factory.
      event_count=len(download_events);await page.evaluate("()=>{window.__qaCreateObjectURL=URL.createObjectURL;URL.createObjectURL=()=>{throw new DOMException('Controlled file preparation failure','InvalidStateError')}}")
      try:
       await activate(txt,'keyboard');f=panel.locator('[data-document-feedback][role=alert]');await expect(f).to_have_text(DOWNLOAD_FEEDBACK[locale][1]);await page.wait_for_timeout(150)
       receipts['downloadFailure']={'before':event_count,'after':len(download_events),'text':await f.inner_text()};checks['controlledDownloadFailureAccurate']=len(download_events)==event_count
      finally:await page.evaluate('URL.createObjectURL=window.__qaCreateObjectURL;delete window.__qaCreateObjectURL')
      # Attempt the native fallback in just the two reference profiles. If the
      # browser refuses it the UI must offer the manual recovery instead.
      if locale in ('en','zh') and width in (1366,320):
       await page.evaluate("window.__docQA.mode='legacy'");n=await page.evaluate('window.__docQA.execs.length');await activate(copy,'keyboard')
       await page.wait_for_function('(n)=>window.__docQA.execs.length>n',arg=n)
       legacy=await page.evaluate('window.__docQA.execs.at(-1)');receipts['legacy']=legacy
       if legacy['result']:
        await page.wait_for_function('(v)=>window.__docQA.read().then(x=>x===v)',arg=TEXT_A)
        await page.wait_for_timeout(150)
        receipts['legacyOutcome']={'clipboard':await page.evaluate('window.__docQA.read()'),'focus':await copy.evaluate('e=>document.activeElement===e')};checks['legacyClipboardAndFocus']=legacy['selected'] is True and legacy['value']==TEXT_A and receipts['legacyOutcome']['focus'] and receipts['legacyOutcome']['clipboard']==TEXT_A
       else:
        await current_feedback(panel,'error'); m=panel.locator('textarea[readonly]');receipts['legacyOutcome']={'manual':await m.evaluate(BODY) if await m.count() else None};checks['legacyClipboardAndFocus']=bool(receipts['legacyOutcome']['manual'] and receipts['legacyOutcome']['manual']['focus'])
       await page.mouse.move(1,1);await page.wait_for_timeout(2400)
      # Explicitly fail BOTH writes. This is not a real permission claim.
      await page.evaluate("window.__docQA.mode='deny'");await activate(copy,'keyboard')
      denial=await current_feedback(panel,'error');receipts['denial']=denial
      await page.wait_for_timeout(150)
      manual=panel.locator('textarea[readonly]');manual_state=await manual.evaluate(BODY) if await manual.count() else {'focus':False,'readOnly':False,'visible':False,'text':'','selectionStart':None,'selectionEnd':None,'length':0}
      receipts['manual']=manual_state
      checks['clipboardDenialLocalized']=denial['inlineText'].strip()==failed if denial['inline'] else failed in denial['toastText']
      checks['clipboardFailureManualRecovery']=await disclosure.get_attribute('aria-expanded')=='true' and manual_state['visible'] and manual_state['readOnly'] and manual_state['text']==TEXT_A and manual_state['focus'] and manual_state['centerHit'] and 0<=manual_state['viewportTop']<844 and manual_state['selectionStart']==0 and manual_state['selectionEnd']==manual_state['length']
      receipts['denialFallback']=await page.evaluate('window.__docQA.execs.at(-1)');checks['clipboardDenialNoFalseSuccess']=receipts['denialFallback']['result'] is False and receipts['denialFallback']['value']==TEXT_A and receipts['denialFallback']['selected'] is True
      await snap('clipboard-denial');await page.mouse.move(1,1);await page.wait_for_timeout(2700)
      error_inline=panel.locator('[data-document-feedback][role=alert]');receipts['persistentFailure']={'visible':await error_inline.count()==1 and await error_inline.is_visible(),'text':await error_inline.inner_text() if await error_inline.count() else ''};checks['persistentInlineFailure']=receipts['persistentFailure']['visible'] and receipts['persistentFailure']['text'].strip()==failed
      await snap('clipboard-denial-after-delay')
      # Rejection of old A after independent B is displayed and copied must
      # not run a fallback on A again or report a stale state under B.
      await page.evaluate("window.__docQA.mode='defer'");await activate(copy,'pointer')
      await page.wait_for_function('window.__docQA.pending!==null');before=await page.evaluate('window.__docQA.execs.length');write_count=await page.evaluate('window.__docQA.writes.length');await center(copy);box=await copy.bounding_box()
      if width<600:await page.touchscreen.tap(box['x']+box['width']/2,box['y']+box['height']/2)
      else:await page.mouse.click(box['x']+box['width']/2,box['y']+box['height']/2)
      await page.wait_for_timeout(120);after_duplicate=await page.evaluate('window.__docQA.writes.length');receipts['pendingCopy']={'before':write_count,'after':after_duplicate,'ariaDisabled':await copy.get_attribute('aria-disabled'),'ariaBusy':await copy.get_attribute('aria-busy')};checks['singlePendingCopyActivation']=after_duplicate==write_count and receipts['pendingCopy']['ariaDisabled']=='true' and receipts['pendingCopy']['ariaBusy']=='true'
      panel_b,disc_b,copy_b,txt_b,md_b=await parse(B);await activate(copy_b,'pointer')
      await page.wait_for_function('(v)=>window.__docQA.read().then(x=>x===v)',arg=TEXT_B)
      await page.evaluate("window.__docQA.pending.reject(new DOMException('QA late denial','NotAllowedError'));window.__docQA.pending=null")
      await page.wait_for_timeout(550)
      stale=await page.evaluate('window.__docQA.read().then(value=>({value,execs:window.__docQA.execs,writes:window.__docQA.writes}))');stale['fallbackCountBefore']=before;receipts['stale']=stale
      checks['staleCopyNoFallback']=len(stale['execs'])==before and stale['value']==TEXT_B
      receipts['staleFeedback']={'toastErrors':await page.locator('[data-sonner-toast][data-type=error][data-mounted=true]').count(),'inlineAlerts':await panel_b.locator('[data-document-feedback][role=alert]').count()};checks['staleCopyNoWrongFeedback']=receipts['staleFeedback']=={'toastErrors':0,'inlineAlerts':0}
      await center(panel_b);await snap('new-document-after-late-rejection')
      # Current summary bytes use the summary, never unverified Markdown. The
      # baseline literal-escaping rule is retained.
      await page.mouse.move(1,1);await page.wait_for_timeout(2400 if await page.locator('[data-sonner-toast][data-mounted=true]').count() else 80)
      tb=await actual_export(txt_b,B,'txt','summary');mb=await actual_export(md_b,B,'md','summary');receipts['summaryExports']=[tb,mb]
      checks['localizedSummaryExportsExact']=tb['match'] and mb['match']
      checks['summaryNeverPromotesUnconfirmedMarkdown']=b'UNVERIFIED-MARKUP' not in (args.evidence/mb['file']).read_bytes() and safe(TEXT_B).encode() in (args.evidence/mb['file']).read_bytes()
      # Supported optional payload shape: summary MarkDown only. Never export
      # a metadata-only file while the shown/copied content is nonempty.
      if locale in ('en','zh'):
       panel_c,disc_c,copy_c,txt_c,md_c=await parse(C);mc=await actual_export(md_c,C,'md','summary-markdown-only');receipts['markdownOnlyExport']=mc
       checks['markdownOnlySummaryKeepsLiteralContent']=mc['match'] and safe(MARKDOWN_C).encode() in (args.evidence/mc['file']).read_bytes()
       await center(panel_c);await snap('summary-markdown-only')
      checks['allActualDownloadEventsAccounted']=len(download_events)==len(files)
      receipts['geometry']=await page.evaluate('({document:document.documentElement.scrollWidth,viewport:innerWidth})');checks['noHorizontalDocumentOverflow']=receipts['geometry']['document']==receipts['geometry']['viewport']==width
      checks['singleParsePerExplicitSource']=parse_calls==([A,B,C] if locale in ('en','zh') else [A,B])
      checks['noPageErrors']=not errors
      row=dict(locale=locale,width=width,theme=theme,result='PASS' if all(checks.values()) else 'FAIL',checks=checks,receipts=receipts,errors=errors,parseCalls=parse_calls,blockedRequests=blocked,screens=shots,files=files,downloadEvents=download_events)
      rows.append(row); print(prefix,[k for k,v in checks.items() if not v],flush=True)
     except Exception:
      await snap('harness-error');print(prefix,errors,checks,flush=True);raise
     finally:await ctx.close()
  finally:await browser.close()
 (args.evidence/'report.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf-8')
 if any(r['result']!='PASS' for r in rows):raise SystemExit(1)

if __name__=='__main__':
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--origin',required=True);p.add_argument('--chromium');p.add_argument('--evidence',required=True,type=Path);p.add_argument('--locales',default=','.join(CASES));p.add_argument('--profile',choices=('red','all'),default='all');a=p.parse_args();u=urlsplit(a.origin)
 if u.scheme!='http' or u.hostname not in ('127.0.0.1','localhost') or u.path not in ('','/') or u.username or u.password or u.query or u.fragment:p.error('loopback only')
 a.origin=a.origin.rstrip('/');a.evidence.mkdir(parents=True,exist_ok=False);asyncio.run(run(a))
