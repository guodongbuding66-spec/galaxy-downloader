"""Actual website back-to-top pointer edge, responsive gutter, keyboard and reduced-motion acceptance.
Uses only the owned-media synthetic controlled bridge from advanced-controls-smoke.
"""
import argparse,asyncio,importlib.util,json,re
from pathlib import Path
from urllib.parse import urlsplit
from playwright.async_api import async_playwright,expect

# The product's actual advanced-download entrypoint and existing owned fixture.
fixture_path=Path(__file__).resolve().parent/'advanced-controls-smoke.py'
if not fixture_path.exists():fixture_path=Path(__file__).resolve().parent/'source/scripts/advanced-controls-smoke.py'
spec=importlib.util.spec_from_file_location('advanced_fixture',fixture_path);f=importlib.util.module_from_spec(spec);spec.loader.exec_module(f)
CASES={
 'zh320':('zh',320,'dark','回到顶部'),
 'zh-tw390':('zh-tw',390,'light','回到頂部'),
 'ja640':('ja',640,'dark','ページ上部へ戻る'),
 'es1024':('es',1024,'light','Volver arriba'),
 'ru1366':('ru',1366,'dark','Наверх'),
 'en1599':('en',1599,'light','Back to top'),
 'en1600':('en',1600,'light','Back to top'),
 'en1920':('en',1920,'dark','Back to top'),
}
EDGE="""e=>{const r=e.getBoundingClientRect(),points=[[r.left+r.width/2,r.top+r.height/2],[r.left+4,r.top+4],[r.right-4,r.top+4],[r.left+4,r.bottom-4],[r.right-4,r.bottom-4]];return {rect:{x:r.x,y:r.y,w:r.width,h:r.height},points:points.map(([x,y])=>{const hit=document.elementFromPoint(x,y);return {x,y,hit:!!hit&&e.contains(hit),tag:hit?.tagName,aria:hit?.closest('button')?.getAttribute('aria-label'),text:hit?.closest('button')?.textContent?.trim().slice(0,80)}})}}"""
GEOMETRY="""e=>{const r=e.getBoundingClientRect(),container=document.querySelector('#main-content > div'),c=container.getBoundingClientRect(),style=getComputedStyle(e);const hit=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);return {width:r.width,height:r.height,left:r.left,right:r.right,top:r.top,bottom:r.bottom,contentRight:c.right,position:style.position,visibleCenter:!!hit&&e.contains(hit),transition:style.transitionDuration,scrollY:scrollY,innerWidth:innerWidth,clientWidth:document.documentElement.clientWidth}}"""
SCROLL_SPY="""(()=>{const real=window.scrollTo.bind(window);window.__backScrollCalls=[];window.scrollTo=(...args)=>{window.__backScrollCalls.push(typeof args[0]==='object'?{...args[0]}:{left:args[0],top:args[1]});return real(...args)}})()"""

async def actual(args):
 out=[]
 async with async_playwright() as pw:
  browser=await pw.chromium.launch(executable_path=args.chromium,args=['--disable-background-networking','--disable-component-update','--disable-sync','--no-proxy-server','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1'])
  for case in args.cases.split(','):
   locale,width,theme,back_label=CASES[case];_,_,folder,advanced,sub,audio,launch,danmaku=f.LOCALES[locale]
   ctx=await browser.new_context(viewport={'width':width,'height':844},service_workers='block',color_scheme=theme)
   await ctx.add_init_script(f"localStorage.setItem('theme',{json.dumps(theme)});"+SCROLL_SPY)
   errors=[];writes=[];shots=[]
   async def route(r):
    u=urlsplit(r.request.url)
    if u.hostname in ('localhost','127.0.0.1') and u.port in (17836,17837):
     cors={'access-control-allow-origin':args.origin,'access-control-allow-methods':'GET,POST,OPTIONS','access-control-allow-headers':'content-type','access-control-allow-private-network':'true'}
     if r.request.method=='OPTIONS':return await r.fulfill(status=204,headers=cors)
     if u.port==17836 and u.path=='/status':return await r.fulfill(json=f.BASE,headers=cors)
     if r.request.method=='POST':writes.append(u.path)
     return await r.abort()
    if r.request.url.startswith(args.origin+'/') and u.path=='/api/web-document':return await r.fulfill(json=f.PAYLOAD)
    if r.request.url.startswith(args.origin+'/') and r.request.method=='GET' and not u.path.startswith('/api/') and r.request.resource_type!='media':return await r.continue_()
    return await r.abort()
   await ctx.route('**/*',route);page=await ctx.new_page();page.on('pageerror',lambda e:errors.append(str(e)))
   async def snap(tag):
    file=f'{case}-{tag}.png';await page.screenshot(path=str(args.evidence/file));shots.append(file)
   async def back_button_at_bottom():
    await page.evaluate("window.scrollTo({top:document.documentElement.scrollHeight-innerHeight,behavior:'instant'})")
    back=page.get_by_role('button',name=back_label,exact=True);await expect(back).to_have_count(1,timeout=5000)
    await back.scroll_into_view_if_needed();await page.wait_for_timeout(180)
    return back
   async def return_top(reduced):
    await page.emulate_media(reduced_motion='reduce' if reduced else 'no-preference')
    back=await back_button_at_bottom();geo=await back.evaluate(GEOMETRY);await back.focus()
    await page.keyboard.press('Shift+Tab');await page.keyboard.press('Tab')
    tab_focus=await back.evaluate('e=>document.activeElement===e')
    await page.evaluate('window.__backScrollCalls=[]')
    start=await page.evaluate('scrollY')
    await snap('reduced-before' if reduced else 'normal-before')
    # Observe real scroll positions in the browser, not an animation mock.
    await page.evaluate("""()=>{window.__backScrollSamples=[];const sample=()=>{window.__backScrollSamples.push(scrollY);if(window.__backScrollSamples.length<50)requestAnimationFrame(sample)};requestAnimationFrame(sample)}""")
    await page.keyboard.press('Enter')
    await page.wait_for_function('scrollY<=1',timeout=5000)
    await page.wait_for_timeout(80)
    state=await page.evaluate("""()=>{const h=document.querySelector('#main-content h1'),r=h.getBoundingClientRect(),hit=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);return {y:scrollY,focus:document.activeElement===h,headingVisible:!!hit&&h.contains(hit),activeTag:document.activeElement?.tagName,activeLabel:document.activeElement?.getAttribute('aria-label'),calls:window.__backScrollCalls,samples:window.__backScrollSamples}}""")
    await snap('reduced-top' if reduced else 'normal-top')
    return {'start':start,'geometry':geo,'tabFocus':tab_focus,**state}
   try:
    await page.goto(args.origin+'/'+locale,wait_until='domcontentloaded',timeout=60000)
    await page.wait_for_function('(theme)=>document.documentElement.classList.contains(theme)',arg=theme)
    await page.locator('#url').fill(f.SRC);await page.locator('form button[type=submit]').first.click()
    card=page.locator('section').filter(has=page.get_by_role('button',name=folder,exact=True)).last;await expect(card).to_be_visible(timeout=30000)
    panel=card.locator('details').filter(has=page.get_by_text(advanced,exact=True)).last;await panel.locator('summary').click()
    dan=panel.get_by_role('checkbox',name=re.compile(re.escape(danmaku)));await expect(dan).to_be_enabled(timeout=15000);await dan.check()
    formats=panel.locator('button[aria-pressed]:not([title])').filter(has_text=re.compile('ASS|JSON'))
    await expect(formats).to_have_count(2,timeout=15000)
    candidates=await formats.all();boxes=[await x.bounding_box() for x in candidates]
    target=candidates[max(range(len(boxes)),key=lambda i:boxes[i]['x']+boxes[i]['width'])]
    await target.evaluate("e=>{const r=e.getBoundingClientRect();window.scrollTo({top:scrollY+r.bottom-(innerHeight-20),behavior:'instant'})}")
    await page.wait_for_timeout(240)
    edge=await target.evaluate(EDGE);before=await target.get_attribute('aria-pressed');await snap('edge-before')
    # User clicks the portion previously covered by the fixed widget, not
    # merely the center. Record the actual dispatch through the visible UI.
    corner=edge['points'][-1];await page.mouse.click(corner['x'],corner['y']);await page.wait_for_timeout(150)
    after=await target.get_attribute('aria-pressed');await snap('edge-after')
    normal=await return_top(False);reduced=await return_top(True)
    # First-frame samples must demonstrate a real in-between normal scroll;
    # the reduced case must not invoke explicit smooth scrolling.
    last=lambda x:x['calls'][-1].get('behavior') if x['calls'] else None
    geo=normal['geometry'];wide=width>=1600
    checks={
     'edgeAllHit':all(p['hit'] for p in edge['points']),
     'edgeRealClick':before=='false' and after=='true',
     'safePlacement':geo['position']=='fixed' and geo['left']>=geo['contentRight']+8 if wide else geo['position'] not in ('fixed','sticky'),
     'target44':geo['width']>=44 and geo['height']>=44 and geo['visibleCenter'],
     'normalMotion':normal['start']>800 and last(normal)=='smooth' and normal['y']<=1 and any(0<s<normal['start'] for s in normal['samples']),
     'reducedMotion':reduced['start']>800 and last(reduced) in ('instant','auto') and reduced['y']<=1 and all(y<=1 or abs(y-reduced['start'])<=1 for y in reduced['samples']),
     'keyboardFocusRestored':normal['tabFocus'] and reduced['tabFocus'] and normal['focus'] and reduced['focus'] and normal['headingVisible'] and reduced['headingVisible'],
     'noOverflow':await page.evaluate('document.documentElement.scrollWidth<=innerWidth'),
     'noUnexpectedWrites':not writes,
     'noErrors':not errors,
    }
    resize=None
    if case=='en1599':
     resize=[]
     for boundary in (1600,1599):
      await page.set_viewport_size({'width':boundary,'height':844})
      button=await back_button_at_bottom();resize.append(await button.evaluate(GEOMETRY));await snap(f'resize-{boundary}')
     checks['resizeSafety']=resize[0]['position']=='fixed' and resize[0]['left']>=resize[0]['contentRight']+8 and resize[1]['position'] not in ('fixed','sticky')
    row=dict(resize=resize,case=case,locale=locale,width=width,theme=theme,result='PASS' if all(checks.values()) else 'FAIL',checks=checks,edge=edge,before=before,after=after,normal=normal,reduced=reduced,writes=writes,errors=errors,screens=shots)
    out.append(row);print(json.dumps({k:row[k] for k in ('case','result','checks','edge','normal','reduced')},ensure_ascii=False),flush=True)
   except Exception:
    await page.screenshot(path=str(args.evidence/f'{case}-harness-error.png'));print('errors',errors,'writes',writes,flush=True);raise
   finally:await ctx.close()
  await browser.close()
 (args.evidence/'report.json').write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding='utf-8')
 assert all(r['result']=='PASS' for r in out),[(r['case'],r['checks']) for r in out if r['result']!='PASS']

if __name__=='__main__':
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--origin',required=True);p.add_argument('--chromium');p.add_argument('--evidence',type=Path,required=True);p.add_argument('--cases',default=','.join(CASES));args=p.parse_args()
 u=urlsplit(args.origin)
 if u.scheme!='http' or u.hostname not in ('127.0.0.1','localhost') or u.path not in ('','/') or u.username or u.password or u.query or u.fragment:p.error('loopback HTTP only')
 args.origin=args.origin.rstrip('/');args.evidence.mkdir(parents=True,exist_ok=True);asyncio.run(actual(args))
