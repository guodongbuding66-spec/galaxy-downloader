"""Actual subscription control visibility/contrast audit, no state-changing POST."""
from __future__ import annotations
import argparse,json,sys,threading
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright,expect
p=argparse.ArgumentParser();p.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[1]);p.add_argument('--screens',type=Path,default=Path('artifacts/workbench-v18/r32-subscriptions'));p.add_argument('--chromium');p.add_argument('--case',action='append');a=p.parse_args()
sys.path.insert(0,str(a.root.resolve()/'local-engine'))
from test_workbench_v18_browser import Handler,ThreadingHTTPServer
from test_workbench_r22_browser import SETTINGS,CONTRAST
A,B='a'*32,'b'*32
SUBSCRIPTIONS=[dict(id=A,title='安装指南 · Fixture channel A',sourceUrl='https://example.invalid/alpha',browser='none',intervalMinutes=60,videoQuality='best',audioQuality='best',enabled=True,autoDownload=False,includeAudio=True),dict(id=B,title='装配资料 · Fixture channel B',sourceUrl='https://example.invalid/bravo',browser='none',intervalMinutes=180,videoQuality='best',audioQuality='best',enabled=True,autoDownload=False,includeAudio=True)]
ITEMS=[dict(subscriptionId=B,entryId='fixture-entry',title='自制示例项目 · Assembly document',sourceHost='example.invalid',state='waiting',present=True),dict(subscriptionId=B,entryId='fixture-approved',title='第二个示例项目',sourceHost='example.invalid',state='approved',present=True)]
RULES=dict(includeKeywords=['assembly','安装'],excludeKeywords=['example'],latestN=10,tags=['docs'],manualReview=True,autoDownload=False,profile='Fixture',filename='sample')
TEXT_SELECTORS='.subscription-list-item strong,.subscription-list-item span,.subscription-list-item em,#subsForm .field>span,#subsRulesForm .field>span,#subsForm .check-field>span,#subsRulesForm .check-field>span,#subsEditor .button,#subsItems .ops-row-main strong,#subsItems .ops-row-main span,#subsItems .ops-row-meta span,#subsItems .mini-action,#subscriptionsView .panel-header h2,#subscriptionsView .panel-header p,#subscriptionsView .metric span,#subscriptionsView .metric small,#subscriptionsView .metric strong'
CONTROL_SELECTOR='#subsList button,#subsForm input:not([type=hidden]):not([type=checkbox]),#subsForm select,#subsRulesForm input:not([type=checkbox]),#subsForm button,#subsRulesForm button,#subsForm .check-field,#subsRulesForm .check-field,#subsReconcileButton,#subsItemState,#subsItems .mini-action,#subsRefreshButton,#subsNewButton'
INPUT_COLORS="""selectors => { const ctx=document.createElement('canvas').getContext('2d',{willReadFrequently:true});
function rgba(s){ctx.clearRect(0,0,1,1);ctx.fillStyle='#000';ctx.fillStyle=s;ctx.fillRect(0,0,1,1);return [...ctx.getImageData(0,0,1,1).data].map(x=>x/255)}
function blend(f,b){return [0,1,2].map(i=>f[i]*f[3]+b[i]*(1-f[3])).concat(1)}
function bg(e){let layers=[];for(let p=e;p;p=p.parentElement)layers.push(rgba(getComputedStyle(p).backgroundColor));return layers.reverse().reduce((b,f)=>blend(f,b),[1,1,1,1])}
function lum(a){return [0.2126,0.7152,0.0722].reduce((s,v,i)=>s+v*(a[i]<=.04045?a[i]/12.92:((a[i]+.055)/1.055)**2.4),0)}
return [...document.querySelectorAll(selectors)].filter(e=>e.getClientRects().length && !e.disabled).map(e=>{const cs=getComputedStyle(e),b=bg(e),f=blend(rgba(cs.color),b),l1=lum(f),l2=lum(b);
return {id:e.id,ratio:+((Math.max(l1,l2)+.05)/(Math.min(l1,l2)+.05)).toFixed(3),size:cs.fontSize,color:cs.color,bg:b.map(x=>Math.round(x*255))}})
}"""
a.screens.mkdir(parents=True,exist_ok=True)
server=ThreadingHTTPServer(('127.0.0.1',0),Handler);threading.Thread(target=server.serve_forever,daemon=True).start();origin=f'http://127.0.0.1:{server.server_port}';results=[]
try:
 with sync_playwright() as pw:
  browser=pw.chromium.launch(executable_path=a.chromium,args=['--disable-dev-shm-usage','--no-proxy-server','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1'])
  for theme,width,height in [('light',1440,900),('light',640,820),('light',320,720),('dark',1440,900),('dark',640,820),('dark',320,720)]:
   label=f'{theme}-{width}'
   if a.case and label not in a.case:continue
   ctx=browser.new_context(viewport={'width':width,'height':height},reduced_motion='reduce',color_scheme='dark' if theme=='light' else 'light')
   page=ctx.new_page();row={'case':label,'viewport':[width,height],'os_scheme':'dark' if theme=='light' else 'light','errors':[],'checks':[],'screens':[],'http_errors':[]};results.append(row)
   page.on('pageerror',lambda err:row['errors'].append(str(err)))
   page.on('response',lambda response:row['http_errors'].append({'path':urlsplit(response.url).path,'status':response.status}) if response.status>=400 else None)
   def route(r):
    u=urlsplit(r.request.url)
    if r.request.url.startswith(origin+'/dashboard/'):return r.continue_()
    if not r.request.url.startswith(origin+'/v1/'):return r.abort()
    if r.request.method=='POST':raise AssertionError('read-only visual audit attempted mutation')
    if u.path=='/v1/events':return r.fulfill(status=200,content_type='text/event-stream',body='')
    if u.path=='/v1/settings':return r.fulfill(json={'ok':True,'settings':SETTINGS})
    if u.path=='/v1/subscriptions':return r.fulfill(json={'ok':True,'subscriptions':SUBSCRIPTIONS})
    if u.path==f'/v1/subscriptions/{B}':return r.fulfill(json={'ok':True,'subscription':SUBSCRIPTIONS[1],'rules':RULES,'counts':{'waiting':1,'approved':1}})
    if u.path==f'/v1/subscriptions/{B}/items':return r.fulfill(json={'ok':True,'items':ITEMS})
    return r.fulfill(json={'ok':True,'service':'Galaxy Headless API','protocol':2,'jobs':[],'items':[],'summary':{},'segments':[],'providers':[]})
   try:
    ctx.route('**/*',route);page.goto(origin+'/dashboard/',wait_until='domcontentloaded',timeout=10000);page.wait_for_function('window.GalaxySkin')
    if theme=='dark':
     page.locator('#skinStudioButton').click();page.locator('[data-skin-preset=studio-graphite]').click();page.locator('button[data-skin-close]').click()
     assert page.evaluate('GalaxySkin.getState().id')=='studio-graphite'
    page.locator('[data-ops-view=subscriptions]').click();page.locator(f'[data-subscription-select="{B}"]').click()
    expect(page.locator('#subsTitle')).to_have_value(SUBSCRIPTIONS[1]['title']);expect(page.locator('#subsItems')).to_contain_text('自制示例项目')
    page.locator('#subsTitle').evaluate("e=>e.scrollIntoView({block:'center',inline:'nearest',behavior:'auto'})")
    page.screenshot(path=str(a.screens/f'{label}-form.png'));row['screens'].append(f'{label}-form.png')
    row['document_scroll_width']=page.evaluate('document.documentElement.scrollWidth')
    row['text']=page.evaluate(CONTRAST,TEXT_SELECTORS)
    row['inputs']=page.evaluate(INPUT_COLORS,'#subsForm input:not([type=hidden]):not([type=checkbox]),#subsForm select,#subsRulesForm input:not([type=checkbox]),#subsItemState')
    row['surfaces']=page.evaluate(INPUT_COLORS,'.subscription-list-wrap,#subsForm,#subsRulesForm,#subsSourceUrl')
    row['primary_text']=page.evaluate(CONTRAST,'.subscription-list-item strong,#subsItems .ops-row-main strong,#subscriptionsView .panel-header h2')
    controls=page.locator(CONTROL_SELECTOR)
    for index in range(controls.count()):
     control=controls.nth(index)
     if not control.is_visible() or not control.is_enabled():continue
     control.evaluate("e=>e.scrollIntoView({block:'center',inline:'nearest',behavior:'auto'})")
     result=control.evaluate("""e=>{const r=e.getBoundingClientRect(),target=document.elementFromPoint(r.x+r.width/2,r.y+r.height/2);return{id:e.id||e.dataset.subItemState||e.dataset.subscriptionSelect||'',label:e.innerText||e.parentElement?.innerText?.slice(0,50)||e.tagName,width:r.width,height:r.height,x:r.x,right:r.right,hit:!!target&&(e===target||e.contains(target))}}""")
     row['checks'].append(result)
    page.locator('#subsItems').scroll_into_view_if_needed();page.screenshot(path=str(a.screens/f'{label}-items.png'));row['screens'].append(f'{label}-items.png')
    violations=[]
    if row['http_errors']:violations.append({'http_errors':row['http_errors']})
    if row['document_scroll_width']>width+1:violations.append({'horizontal_overflow':row['document_scroll_width']})
    violations += [{'text':x} for x in row['text'] if x['ratio']<4.5 or float(x['size'].removesuffix('px'))<13]
    violations += [{'input':x} for x in row['inputs'] if x['ratio']<4.5 or float(x['size'].removesuffix('px'))<15]
    violations += [{'primary_text':x} for x in row['primary_text'] if float(x['size'].removesuffix('px'))<15]
    for surface in row['surfaces']:
     luminance=sum(w*((v/255)/12.92 if v/255<=.04045 else ((v/255+.055)/1.055)**2.4) for w,v in zip((.2126,.7152,.0722),surface['bg']))
     surface['luminance']=round(luminance,4)
     if (theme=='light' and luminance<.65) or (theme=='dark' and luminance>.35):violations.append({'theme_surface':surface})
    violations += [{'control':x} for x in row['checks'] if x['height']<42 or x['width']<42 or x['x']< -1 or x['right']>width+1 or not x['hit']]
    row['violations']=violations
    row['status']='passed' if not violations and not row['errors'] else 'failed'
    print(label,row['status'],'violations',len(violations),flush=True)
   except Exception as err:
    row['status']='failed';row['fatal']=str(err);page.screenshot(path=str(a.screens/f'{label}-failure.png'))
   finally:ctx.close()
  browser.close()
finally:
 server.shutdown();server.server_close();(a.screens/'report.json').write_text(json.dumps(results,ensure_ascii=False,indent=2))
assert results and all(r['status']=='passed' for r in results)
