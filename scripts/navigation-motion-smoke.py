"""Actual parse history navigation and re-parse focus/motion evidence.
Synthetic owned history fixtures; only loopback and controlled parse responses.
"""
import argparse,asyncio,copy,importlib.util,json,re,time
from pathlib import Path
from urllib.parse import parse_qs,urlsplit
from playwright.async_api import async_playwright,expect

fixture=Path(__file__).resolve().with_name('advanced-controls-smoke.py')
if not fixture.exists():fixture=Path(__file__).resolve().parent/'source/scripts/advanced-controls-smoke.py'
spec=importlib.util.spec_from_file_location('advanced_fixture',fixture);f=importlib.util.module_from_spec(spec);spec.loader.exec_module(f)
CASES={
 'en':(1366,'light','History','Recent parses','Re-parse'),
 'zh':(320,'dark','历史记录','最近解析','重新解析'),
 'zh-tw':(390,'light','歷史記錄','最近解析','重新解析'),
 'ja':(390,'dark','履歴','最近の解析','再解析'),
 'es':(640,'light','Historial','Análisis recientes','Volver a analizar'),
 'ru':(320,'dark','История','Недавние разборы','Повторный анализ'),
}
SPY="""(()=>{const scrollTo=window.scrollTo.bind(window),into=Element.prototype.scrollIntoView;window.__navScroll=[];window.scrollTo=(...args)=>{const r={kind:'window',options:typeof args[0]==='object'?{...args[0]}:{left:args[0],top:args[1]},before:scrollY};const result=scrollTo(...args);r.after=scrollY;window.__navScroll.push(r);return result};Element.prototype.scrollIntoView=function(...args){const r={kind:'element',options:args[0],before:scrollY,tag:this.tagName};const result=Reflect.apply(into,this,args);r.after=scrollY;window.__navScroll.push(r);return result}})()"""
SEED=[dict(url=f'https://fixture.invalid/owned-history-{i:02}',title=f'Owned history sample {i:02}',timestamp=1_700_000_000_000+i*1000,platform='generic') for i in range(12)]
VISIBLE="""e=>{const r=e.getBoundingClientRect(),hit=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2),header=document.querySelector('header').getBoundingClientRect();return {focus:document.activeElement===e,hit:!!hit&&e.contains(hit),top:r.top,bottom:r.bottom,left:r.left,right:r.right,width:r.width,height:r.height,headerBottom:header.bottom,activeTag:document.activeElement?.tagName,activeLabel:document.activeElement?.getAttribute('aria-label'),scrollY:scrollY}}"""

async def actual(args):
 rows=[]
 async with async_playwright() as pw:
  browser=await pw.chromium.launch(executable_path=args.chromium,args=['--disable-background-networking','--disable-component-update','--disable-sync','--no-proxy-server','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1'])
  for locale in args.locales.split(','):
   width,theme,header_label,history_label,reparse_label=CASES[locale]
   ctx=await browser.new_context(viewport={'width':width,'height':844},service_workers='block',color_scheme=theme)
   await ctx.add_init_script(f"localStorage.setItem('theme',{json.dumps(theme)});localStorage.setItem('download-history',{json.dumps(json.dumps(SEED))});"+SPY)
   parse_calls=[];unexpected_writes=[];errors=[];shots=[]
   async def route(r):
    u=urlsplit(r.request.url)
    if u.hostname in ('localhost','127.0.0.1') and u.port in (17836,17837):
     cors={'access-control-allow-origin':args.origin,'access-control-allow-methods':'GET,POST,OPTIONS','access-control-allow-headers':'content-type','access-control-allow-private-network':'true'}
     if r.request.method=='OPTIONS':return await r.fulfill(status=204,headers=cors)
     if u.port==17836 and u.path=='/status':return await r.fulfill(json=f.BASE,headers=cors)
     if r.request.method=='POST':unexpected_writes.append(u.path)
     return await r.abort()
    if r.request.url.startswith(args.origin+'/') and u.path=='/api/web-document':
     url=parse_qs(u.query).get('url',[f.SRC])[0];parse_calls.append(url)
     payload=copy.deepcopy(f.PAYLOAD);payload['data']['url']=url
     return await r.fulfill(json=payload)
    if r.request.url.startswith(args.origin+'/') and r.request.method=='GET' and not u.path.startswith('/api/') and r.request.resource_type!='media':return await r.continue_()
    return await r.abort()
   await ctx.route('**/*',route);page=await ctx.new_page();page.on('pageerror',lambda e:errors.append(str(e)))
   async def snap(tag):
    name=f'{locale}-{tag}.png';await page.screenshot(path=str(args.evidence/name));shots.append(name)
   async def jump(source,target,tag):
    await source.scroll_into_view_if_needed();await source.focus();await page.keyboard.press('Shift+Tab');await page.keyboard.press('Tab')
    source_focus=await source.evaluate('e=>document.activeElement===e')
    await snap(tag+'-before')
    await page.evaluate("window.__navScroll=[];window.__navSamples=[];window.__navSampleGeneration=(window.__navSampleGeneration||0)+1;(()=>{let n=0;const token=window.__navSampleGeneration;const sample=()=>{if(token!==window.__navSampleGeneration)return;window.__navSamples.push(scrollY);if(++n<75)requestAnimationFrame(sample)};requestAnimationFrame(sample)})()")
    start=await page.evaluate('scrollY');await page.keyboard.press('Enter')
    # Wait for actual movement to finish, not just the first visible frame.
    await page.evaluate("""()=>new Promise(resolve=>{let last=scrollY,count=0,n=0;const tick=()=>{const y=scrollY;count=y===last?count+1:0;last=y;if((count>=10&&n>=14)||++n>=120)resolve();else requestAnimationFrame(tick)};requestAnimationFrame(tick)})""")
    await page.wait_for_timeout(50)
    state=await target.evaluate(VISIBLE);state['sourceTabFocus']=source_focus;state['start']=start
    state.update(await page.evaluate('({calls:window.__navScroll,samples:window.__navSamples})'))
    await snap(tag)
    return state
   async def inline_refill():
    feedback=page.locator('form [data-link-paste-status][role=status]')
    expected=json.loads((Path(__file__).resolve().parents[1]/'src/lib/i18n/dictionaries'/f'{locale}.json').read_text())['toast']
    await expect(feedback).to_have_text(f"{expected['linkFilledForRedownload']} · {expected['clickToRedownloadDesc']}")
    rect=await feedback.evaluate(VISIBLE)
    overlays=await page.locator('[data-sonner-toast]').evaluate_all("nodes=>nodes.filter(e=>{const r=e.getBoundingClientRect(),s=getComputedStyle(e);return s.display!=='none'&&s.visibility!=='hidden'&&Number(s.opacity)>0&&r.width>0&&r.height>0&&r.right>0&&r.bottom>0&&r.left<innerWidth&&r.top<innerHeight}).length")
    return {'visible':rect['hit'] and rect['top']>=rect['headerBottom'] and rect['bottom']<=844,'overlays':overlays,'text':await feedback.inner_text()}
   async def parse(url,tag):
    input=page.locator('#url');await input.fill(url)
    submit=page.locator('form button[type=submit]').first;await expect(submit).to_be_enabled(timeout=15000);await submit.click()
    # History legitimately contains identical titles from different URLs.
    # Scope readiness to the actual result h2, never a history h3.
    await expect(page.get_by_role('heading',name=f.PAYLOAD['data']['title'],level=2,exact=True)).to_be_visible(timeout=30000)
    folder=f.LOCALES[locale][2]
    await expect(page.locator('section').filter(has=page.get_by_role('button',name=folder,exact=True)).last).to_be_visible(timeout=10000)
    assert parse_calls[-1]==url,(parse_calls,url)
   try:
    await page.goto(args.origin+'/'+locale,wait_until='domcontentloaded',timeout=60000)
    await page.wait_for_function('(t)=>document.documentElement.classList.contains(t)',arg=theme)
    # Wait for actual hydration, so the screenshot also proves the ready UI.
    await expect(page.locator('#url')).to_be_enabled(timeout=20000)
    # The real first keyboard skip link must lead into visible main
    # content without burying the heading below the sticky site header.
    skip=page.locator('header a[href="#main-content"]').first
    await page.keyboard.press('Tab');skip_tab=await skip.evaluate('e=>document.activeElement===e')
    if not skip_tab:await skip.focus()
    skip_control=await skip.evaluate(VISIBLE)
    await snap('skip-before');await page.keyboard.press('Enter')
    await page.wait_for_timeout(350)
    skip_heading=await page.locator('#main-content h1').evaluate(VISIBLE)
    await page.keyboard.press('Tab')
    skip_next=await page.evaluate("""()=>{const a=document.activeElement,r=a.getBoundingClientRect(),hit=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);return {inside:document.querySelector('#main-content').contains(a),hit:!!hit&&a.contains(hit),tag:a.tagName}}""")
    await snap('skip-after')
    await parse(f.SRC,'initial')
    # Both mobile icon and desktop text controls invoke the real topbar action.
    header=page.locator('header').first.get_by_role('button',name=header_label,exact=True)
    history=page.get_by_role('button',name=re.compile('^'+re.escape(history_label)+r'\s*\d+$'))
    await expect(header).to_be_visible(timeout=10000);await expect(history).to_be_visible(timeout=10000)
    await page.evaluate("window.scrollTo({top:0,behavior:'instant'})")
    normal_history=await jump(header,history,'normal-history-destination')
    if await history.get_attribute('aria-expanded')!='true':
     if normal_history['focus']:await page.keyboard.press('Enter')
     else:await history.click()
    await expect(history).to_have_attribute('aria-expanded','true')
    keyboard_expand=normal_history['focus']
    selected=SEED[-1];article=page.locator('article').filter(has=page.get_by_text(selected['title'],exact=True))
    redo=article.get_by_role('button',name=reparse_label,exact=True);await expect(redo).to_be_visible()
    normal_return=await jump(redo,page.locator('#url'),'normal-reparse-destination')
    await expect(page.locator('#url')).to_have_value(selected['url'])
    normal_return['inlineRefill']=await inline_refill()
    normal_no_replay=len(parse_calls)==1
    # Deliberate second parse to restore the result, not an automatic retry.
    await parse(selected['url'],'explicit-second')
    await page.emulate_media(reduced_motion='reduce')
    # Synthetic larger sticky-header geometry stress; no claim of real iOS.
    if locale=='zh':await page.locator('header').first.evaluate("e=>{e.style.paddingTop='48px'}")
    await page.evaluate("window.scrollTo({top:0,behavior:'instant'})")
    reduced_history=await jump(header,history,'reduced-history-destination')
    if await history.get_attribute('aria-expanded')!='true':await history.click()
    other=SEED[-2];redo=page.locator('article').filter(has=page.get_by_text(other['title'],exact=True)).get_by_role('button',name=reparse_label,exact=True)
    reduced_return=await jump(redo,page.locator('#url'),'reduced-reparse-destination')
    await expect(page.locator('#url')).to_have_value(other['url'])
    reduced_return['inlineRefill']=await inline_refill()
    def behavior(state):return state['calls'][-1]['options'].get('behavior') if state['calls'] and isinstance(state['calls'][-1]['options'],dict) else None
    def actual_smooth(state):
     return behavior(state)=='smooth' and abs(state['scrollY']-state['start'])>20 and any(min(state['scrollY'],state['start'])+1<y<max(state['scrollY'],state['start'])-1 for y in state['samples'])
    def actual_reduced(state):
     if behavior(state) not in ('instant','auto'):return False
     call=state['calls'][-1]
     # The real native command must jump immediately rather than merely ask
     # for instant motion; a zero-distance no-op is not a motion test.
     return abs(call['after']-call['before'])>20 and abs(call['after']-state['scrollY'])<=1 and all(min(abs(y-call['before']),abs(y-call['after']))<=1 for y in state['samples'])
    checks={
     'skipKeyboard':skip_tab and skip_next['inside'] and skip_next['hit'],
     'skipHeadingVisible':skip_heading['hit'] and skip_heading['top']>=skip_heading['headerBottom'],
     'skipTargetVisible44':skip_control['focus'] and skip_control['hit'] and skip_control['width']>=44 and skip_control['height']>=44 and skip_control['left']>=0 and skip_control['top']>=0 and skip_control['right']<=width and skip_control['bottom']<=844,
     'normalHistoryMotion':actual_smooth(normal_history),'normalReturnMotion':actual_smooth(normal_return),
     'reducedHistoryMotion':actual_reduced(reduced_history),'reducedReturnMotion':actual_reduced(reduced_return),
     'historyFocus':normal_history['focus'] and reduced_history['focus'] and normal_history['hit'] and reduced_history['hit'],
     'historyKeyboardExpands':keyboard_expand,
     'historyTarget44':normal_history['height']>=44 and reduced_history['height']>=44 and normal_history['width']>=44 and reduced_history['width']>=44,
     'safeHeaderClearance':normal_history['top']>=normal_history['headerBottom'] and reduced_history['top']>=reduced_history['headerBottom'],
     'returnFocus':normal_return['focus'] and reduced_return['focus'] and normal_return['hit'] and reduced_return['hit'],
     'inlineRefill':all(x['inlineRefill']['visible'] and x['inlineRefill']['overlays']==0 and bool(x['inlineRefill']['text']) for x in (normal_return,reduced_return)),
     'actualSourceTab':all(x['sourceTabFocus'] for x in (normal_history,normal_return,reduced_history,reduced_return)),
     'noReplay':normal_no_replay and parse_calls==[f.SRC,selected['url']],
     'noUnexpectedWrites':not unexpected_writes,'noOverflow':await page.evaluate('document.documentElement.scrollWidth<=innerWidth'),'noErrors':not errors,
    }
    row=dict(locale=locale,width=width,theme=theme,result='PASS' if all(checks.values()) else 'FAIL',checks=checks,skipControl=skip_control,skipHeading=skip_heading,skipNext=skip_next,skipTab=skip_tab,normalHistory=normal_history,normalReturn=normal_return,reducedHistory=reduced_history,reducedReturn=reduced_return,parseCalls=parse_calls,inputValue=await page.locator('#url').input_value(),writes=unexpected_writes,errors=errors,screens=shots)
    rows.append(row);print(json.dumps(row,ensure_ascii=False),flush=True)
   except Exception:
    await page.screenshot(path=str(args.evidence/f'{locale}-harness-error.png'),full_page=True);print('errors',errors,'parse_calls',parse_calls,flush=True);raise
   finally:await ctx.close()
  await browser.close()
 (args.evidence/'report.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf-8')
 assert all(r['result']=='PASS' for r in rows),[(r['locale'],r['checks']) for r in rows if r['result']!='PASS']

if __name__=='__main__':
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--origin',required=True);p.add_argument('--chromium');p.add_argument('--evidence',required=True,type=Path);p.add_argument('--locales',default=','.join(CASES));args=p.parse_args()
 u=urlsplit(args.origin)
 if u.scheme!='http' or u.hostname not in ('127.0.0.1','localhost') or u.path not in ('','/') or u.username or u.password or u.query or u.fragment:p.error('loopback only')
 args.origin=args.origin.rstrip('/');args.evidence.mkdir(parents=True,exist_ok=True);asyncio.run(actual(args))
