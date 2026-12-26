"""Real same-title, same-visible-address history disambiguation.
All URLs and query values are synthetic; no external site is opened.
"""
import argparse,asyncio,importlib.util,json
from pathlib import Path
from urllib.parse import parse_qs,urlsplit
from playwright.async_api import async_playwright,expect
ROOT=Path(__file__).resolve().parent
base=ROOT/'recent-history-visual-smoke.py'
if not base.exists():base=ROOT.parent/'r52-recent-history/source/scripts/recent-history-visual-smoke.py'
sp=importlib.util.spec_from_file_location('history_fixture',base);f=importlib.util.module_from_spec(sp);sp.loader.exec_module(f)
# Same path, title, platform and original timestamp. Only the original links differ.
A='https://source.fixture.invalid/watch?v=owned-a&token=private-a#marker-a'
B='https://source.fixture.invalid/watch?v=owned-b&token=private-b#marker-b'
D='https://source.fixture.invalid/watch?v=owned-c&token=private-c#marker-c'
C='https://other.fixture.invalid/article?token=private-d'
URLS=[D,A,C,B]
TITLE='Owned identical title'
SEED=[dict(url=u,title=TITLE,platform='generic',timestamp=1700000000000) for u in URLS]
VARIANT_TEXT={
'en':'Source variant {index}/{total}',
'zh':'同址链接 {index}/{total}',
'zh-tw':'同址連結 {index}/{total}',
'ja':'同じアドレス {index}/{total}',
'es':'Variante de origen {index}/{total}',
'ru':'Вариант источника {index}/{total}',
}
def expected(locale):
    return {u:VARIANT_TEXT[locale].format(index=i,total=3) for i,u in enumerate([A,B,D],1)}|{C:None}


async def run(args):
 rows=[]
 async with async_playwright() as pw:
  browser=await pw.chromium.launch(executable_path=args.chromium,args=['--disable-dev-shm-usage','--disable-background-networking','--disable-component-update','--disable-sync','--no-proxy-server','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1'])
  try:
   for locale in args.locales.split(','):
    width,theme,header_name,title_name,reparse_name=f.CASES[locale]
    copy_label,copied,_=f.COPY_TEXT[locale]
    ctx=await browser.new_context(viewport={'width':width,'height':844},service_workers='block',color_scheme=theme,reduced_motion='reduce')
    await ctx.grant_permissions(['clipboard-read','clipboard-write'],origin=args.origin)
    await ctx.add_init_script('if(!sessionStorage.getItem("r521-seed")){localStorage.setItem("theme",'+json.dumps(theme)+');localStorage.setItem("download-history",'+json.dumps(json.dumps(SEED))+');sessionStorage.setItem("r521-seed","1")}')
    calls=[];writes=[];errors=[];shots=[]
    async def route(r):
     u=urlsplit(r.request.url)
     if u.hostname in ('localhost','127.0.0.1') and u.port in (17836,17837):
      cors={'access-control-allow-origin':args.origin,'access-control-allow-methods':'GET,POST,OPTIONS','access-control-allow-headers':'content-type','access-control-allow-private-network':'true'}
      if r.request.method=='OPTIONS':return await r.fulfill(status=204,headers=cors)
      if u.path=='/status' and r.request.method=='GET':return await r.fulfill(json={'ok':True,'version':'0.15.2','bridgeProtocol':5,'batchDownloadReady':True,'queueCapacity':16},headers=cors)
      if r.request.method!='GET':writes.append((u.path,r.request.method))
      return await r.abort()
     if r.request.url.startswith(args.origin+'/') and u.path=='/api/web-document':
      source=parse_qs(u.query).get('url',[''])[0];calls.append(source);assert source==B
      return await r.fulfill(json={'success':True,'data':{'title':TITLE,'desc':'Owned controlled text','type':'document','platform':'generic','url':source,'images':[]}})
     if r.request.url.startswith(args.origin+'/') and r.request.method=='GET' and not u.path.startswith('/api/') and r.request.resource_type!='media':return await r.continue_()
     return await r.abort()
    await ctx.route('**/*',route);page=await ctx.new_page();page.on('pageerror',lambda e:errors.append(str(e)))
    async def snap(name,loc=None):
     if loc:
      await loc.evaluate("e=>e.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'})");await page.wait_for_timeout(70)
     name=f'{locale}-{name}.png';await page.screenshot(path=str(args.evidence/name));shots.append(name)
    try:
     await page.goto(args.origin+'/'+locale,wait_until='domcontentloaded')
     await page.wait_for_function('(t)=>document.documentElement.classList.contains(t)',arg=theme)
     trigger=page.locator('[data-recent-parse-trigger]');await expect(trigger).to_be_visible(timeout=15000)
     header=page.locator('header').first.get_by_role('button',name=header_name,exact=True);await header.focus();await page.keyboard.press('Enter')
     await expect(trigger).to_be_focused();await page.keyboard.press('Enter');await expect(trigger).to_have_attribute('aria-expanded','true')
     history=trigger.locator('xpath=ancestor::section[1]');articles=history.locator('article');await expect(articles).to_have_count(4)
     def row(u):return history.locator('article').filter(has=page.locator(f'a[href="{u}"]'))
     async def markers():
      out={}
      for u in URLS:
       loc=row(u).locator('[data-recent-source-variant]')
       out[u]=await loc.inner_text() if await loc.count()==1 else None
      return out
     await snap('same-address-original',row(A));before=await markers()
     baseline_text=await history.inner_text();geometry=await history.evaluate(f.INSPECT);visual=await history.evaluate(f.VISUAL)
     labels=await history.locator('[data-recent-parse-source]').all_inner_texts()
     search=history.get_by_role('textbox');await search.fill(B);await expect(articles).to_have_count(1);await expect(row(B)).to_have_count(1)
     filtered=await markers();await snap('filtered-exact-b',row(B))
     await search.fill('');await expect(articles).to_have_count(4)
     unfiltered=await markers()
     copy_b=row(B).get_by_role('button',name=copy_label,exact=True)
     await page.bring_to_front();await copy_b.click()
     feedback=row(B).locator('[data-recent-copy-feedback]');await expect(feedback).to_have_text(copied)
     copied_value=await page.evaluate('navigator.clipboard.readText()');await snap('copy-exact-b',feedback)
     action=row(B).get_by_role('button',name=reparse_name,exact=True)
     await action.evaluate("e=>e.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'})");target=await action.evaluate(f.POINTS)
     await action.focus();await page.keyboard.press('Shift+Tab');await page.keyboard.press('Tab')
     tabbed=await action.evaluate('e=>document.activeElement===e');await page.keyboard.press('Enter')
     await expect(page.locator('#url')).to_have_value(B);await expect(page.locator('#url')).to_be_focused()
     refill={'url':await page.locator('#url').input_value(),'tabbed':tabbed,'noAutoParse':not calls}
     await snap('exact-reparse-b')
     submit=page.locator('form button[type=submit]').first;await expect(submit).to_be_enabled(timeout=15000);await submit.click()
     await expect(page.get_by_role('heading',name=TITLE,exact=True,level=2)).to_be_visible(timeout=15000)
     await page.wait_for_function("url=>JSON.parse(localStorage.getItem('download-history'))[0].url===url",arg=B)
     await expect(articles).to_have_count(4)
     await snap('after-explicit-parse',row(B));after_parse=await markers()
     # LocalStorageCell deliberately appends one revision metadata record.
     # Check its exact shape rather than treating it as a source URL or
     # silently dropping arbitrary malformed rows.
     storage=await page.evaluate("""()=>{const raw=JSON.parse(localStorage.getItem('download-history')),marker=raw[raw.length-1],keys=Object.keys(marker||{}),present=keys.length===1&&keys[0]==='__galaxyStorageRevision'&&typeof marker.__galaxyStorageRevision==='string'&&!!marker.__galaxyStorageRevision;return {order:(present?raw.slice(0,-1):raw).map(r=>r.url),revision:{present,rawCount:raw.length,keys}}}""")
     storage_order=storage['order']
     desired=expected(locale)
     checks={
      'sameAddressRecordsDistinguished':before==desired,
      'filterKeepsOrdinal':filtered=={u:(desired[u] if u==B else None) for u in URLS} and unfiltered==desired,
      'reparseReorderKeepsOrdinal':after_parse==desired and storage_order==[B,D,A,C] and storage['revision']=={'present':True,'rawCount':5,'keys':['__galaxyStorageRevision']},
      'distinctAddressNoExtraVariant':before[C] is None,
      'safeDefaultLabels':labels==['https://source.fixture.invalid/watch','https://source.fixture.invalid/watch','https://other.fixture.invalid/article','https://source.fixture.invalid/watch'] and not any(x in baseline_text for x in ('private-a','private-b','private-c','private-d','owned-a','owned-b','owned-c','marker-a','marker-b','marker-c')),
      'noLayoutOverflow':geometry['documentWidth']<=width and not geometry['overflow'] and not geometry['nestedVertical'],
      'readableAndReachable':visual['fontMin']>=12 and visual['ratioMin']>=4.5 and not visual['clipped'] and all(v['w']>=44 and v['h']>=44 for v in visual['targets']) and all(p['hit'] for p in target['points']),
      'exactCopyAndOneExplicitParse':copied_value==B and refill=={'url':B,'tabbed':True,'noAutoParse':True} and calls==[B],
      'noBridgeWritesOrErrors':not writes and not errors,
     }
     rows.append(dict(locale=locale,width=width,theme=theme,result='PASS' if all(checks.values()) else 'FAIL',checks=checks,labels=labels,defaultText=baseline_text,before=before,filtered=filtered,unfiltered=unfiltered,afterParse=after_parse,storageOrder=storage_order,storageRevision=storage['revision'],geometry=geometry,visual=visual,target=target,copied=copied_value,refill=refill,parseCalls=calls,writes=writes,errors=errors,screens=shots))
     print(locale,[k for k,v in checks.items() if not v],flush=True)
    except Exception:
     await snap('harness-error');print('errors',errors,'calls',calls,flush=True);raise
    finally:await ctx.close()
  finally:await browser.close()
 (args.evidence/'report.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf-8')
 if any(r['result']!='PASS' for r in rows):raise SystemExit(1)

if __name__=='__main__':
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--origin',required=True);p.add_argument('--chromium');p.add_argument('--evidence',required=True,type=Path);p.add_argument('--locales',default=','.join(f.CASES));x=p.parse_args()
 u=urlsplit(x.origin)
 if u.scheme!='http' or u.hostname not in ('127.0.0.1','localhost') or u.path not in ('','/') or u.username or u.password or u.query or u.fragment:p.error('loopback only')
 x.origin=x.origin.rstrip('/');x.evidence.mkdir(parents=True,exist_ok=False);asyncio.run(run(x))
