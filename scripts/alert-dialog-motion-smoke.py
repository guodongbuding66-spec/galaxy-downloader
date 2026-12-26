"""Actual first-paint history clear dialog geometry and reduced-motion contract.
A fresh browser profile contains only self-owned synthetic history records.
No history is cleared, emails/files not used, all outside requests blocked.
"""
import argparse,asyncio,importlib.util,json
from pathlib import Path
from urllib.parse import urlsplit
from playwright.async_api import async_playwright,expect
ROOT=Path(__file__).resolve().parent
fixture=ROOT/'recent-history-visual-smoke.py'
if not fixture.exists():fixture=ROOT/'source/scripts/recent-history-visual-smoke.py'
spec=importlib.util.spec_from_file_location('history_f',fixture);f=importlib.util.module_from_spec(spec);spec.loader.exec_module(f)
SEED=f.SEED
CASES={'en':(1366,'light','History'),'zh':(320,'dark','历史记录'),'ru':(390,'light','История')}
LABELS={'en':('Clear','Cancel'),'zh':('清空','取消'),'ru':('Очистить','Отмена')}
MEASURE="""d=>{
const r=d.getBoundingClientRect(),s=getComputedStyle(d),bw=d.offsetWidth,header=document.querySelector('header')?.getBoundingClientRect()?.bottom||0;
const buttons=[...d.querySelectorAll('button')].map(b=>{let q=b.getBoundingClientRect();let pts=[[q.x+q.width/2,q.y+q.height/2],[q.x+4,q.y+4],[q.right-4,q.y+4],[q.x+4,q.bottom-4],[q.right-4,q.bottom-4]];return {text:b.innerText,rect:{x:q.x,y:q.y,w:q.width,h:q.height},layoutHeight:b.offsetHeight,points:pts.map(([x,y])=>{let hit=document.elementFromPoint(x,y);return{x,y,hit:!!hit&&b.contains(hit)}})}});
const overlay=[...document.querySelectorAll('[data-state]')].find(n=>typeof n.className==='string'&&n.className.includes('fixed inset-0 z-50'));
const os=overlay&&getComputedStyle(overlay);
return {state:d.getAttribute('data-state'),animation:s.animationName,duration:s.animationDuration,opacity:+s.opacity,scale:r.width/bw,rect:{x:r.x,y:r.y,w:r.width,h:r.height},buttons,headerBottom:header,overlayAnimation:os?.animationName||'none',overlayOpacity:os?+os.opacity:null,t:performance.now()};
}"""
INIT="""(()=>{const measure=(MEASURE);window.__dialogFrames=[];window.__dialogMounts=[];window.__dialogGen=0;window.__dialogObserve=()=>{let gen=++window.__dialogGen;window.__dialogFrames=[];window.__dialogMounts=[];let prev=null;function sample(){if(gen!==window.__dialogGen)return;let d=document.querySelector('[role=alertdialog]');if(d&&d.querySelectorAll('button').length===2){let key=d.getAttribute('data-state');let m=measure(d);if(key!==prev){window.__dialogMounts.push(m);prev=key}window.__dialogFrames.push(m)}else if(prev!==null){window.__dialogFrames.push({state:'removed',t:performance.now()});prev=null}requestAnimationFrame(sample)}requestAnimationFrame(sample);let observer=new MutationObserver(()=>{if(gen!==window.__dialogGen){observer.disconnect();return}let d=document.querySelector('[role=alertdialog]');if(d&&d.querySelectorAll('button').length===2){let key=d.getAttribute('data-state');if(key!==prev){let m=measure(d);window.__dialogMounts.push(m);prev=key}}});observer.observe(document.body,{childList:true,subtree:true,attributes:true,attributeFilter:['data-state']})}})()""".replace('MEASURE',MEASURE)

def geometry(m,width,hit=False):
 if len(m.get('buttons',[]))!=2 or abs(m['scale']-1)>.002:return False
 for b in m['buttons']:
  r=b['rect']
  if r['w']<44 or r['h']<44:return False
  if hit and not all(p['hit'] and 0<=p['x']<=width and m['headerBottom']<=p['y']<=844 for p in b['points']):return False
 return True

async def run(args):
 rows=[]
 async with async_playwright() as pw:
  browser=await pw.chromium.launch(executable_path=args.chromium,args=['--disable-dev-shm-usage','--disable-background-networking','--disable-component-update','--disable-sync','--no-proxy-server','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1'])
  try:
   cases=['en'] if args.mode=='probe' else list(CASES)
   for locale in cases:
    width,theme,history_label=CASES[locale]
    # Exact existing R52 seeded data and visible UI, no product test mocks.
    ctx=await browser.new_context(viewport={'width':width,'height':844},service_workers='block',locale='en-US',timezone_id='UTC',color_scheme=theme,reduced_motion='reduce')
    await ctx.add_init_script('if(!sessionStorage.getItem("dialog-fixture-seeded")){localStorage.setItem("theme",'+json.dumps(theme)+');localStorage.setItem("download-history",'+json.dumps(json.dumps(SEED))+');sessionStorage.setItem("dialog-fixture-seeded","1")}')
    errors=[]
    async def route(r):
     if r.request.url.startswith(args.origin+'/') and r.request.method=='GET' and not urlsplit(r.request.url).path.startswith('/api/') and r.request.resource_type!='media':return await r.continue_()
     return await r.abort()
    await ctx.route('**/*',route);pg=await ctx.new_page();pg.on('pageerror',lambda e:errors.append(str(e)))
    try:
     await pg.goto(args.origin+'/'+locale,wait_until='domcontentloaded')
     await pg.wait_for_function('(t)=>document.documentElement.classList.contains(t)',arg=theme)
     trigger=pg.locator('[data-recent-parse-trigger]');await expect(trigger).to_be_visible()
     nav=pg.locator('header').first.get_by_role('button',name=history_label,exact=True);await nav.focus();await pg.keyboard.press('Enter');await expect(trigger).to_be_focused();await pg.keyboard.press('Enter');await expect(trigger).to_have_attribute('aria-expanded','true')
     history=trigger.locator('xpath=ancestor::section[1]')
     clear=history.get_by_role('button',name=LABELS[locale][0],exact=True)
     storage_orig=await pg.evaluate("localStorage.getItem('download-history')")
     await pg.evaluate(INIT)
     for reduced in (True,False):
      await pg.emulate_media(reduced_motion='reduce' if reduced else 'no-preference')
      for repeat in range(3):
       await pg.evaluate('window.__dialogObserve()')
       await clear.click()
       d=pg.get_by_role('alertdialog');await expect(d).to_be_visible()
       first=await d.evaluate(MEASURE)
       name=f'{locale}-{"reduce" if reduced else "normal"}-{repeat}'
       await pg.screenshot(path=str(args.evidence/f'{name}-first.png'))
       await pg.wait_for_timeout(210)
       settled=await d.evaluate(MEASURE)
       close_button=d.get_by_role('button',name=LABELS[locale][1],exact=True)
       if repeat!=1:await close_button.click()
       else:await pg.keyboard.press('Escape')
       await expect(d).to_have_count(0,timeout=2000)
       await pg.wait_for_timeout(100)
       data=await pg.evaluate('({mounts:window.__dialogMounts,frames:window.__dialogFrames})')
       await pg.screenshot(path=str(args.evidence/f'{name}-closed.png'))
       current=await pg.evaluate("localStorage.getItem('download-history')")
       active=[m for m in [*data['mounts'],*data['frames'],first,settled] if m['state'] in ('open','closed')]
       mounted=[m for m in active if m['state']=='open']
       # Reduced users receive no animation whatsoever; normal users get
       # real opacity interpolation without shrinking physical targets.
       if reduced:
        motion=all(m['animation']=='none' and m['overlayAnimation']=='none' and m['opacity']==1 for m in active)
       else:
        motion=any(0<m['opacity']<1 for m in mounted) and any(m['animation']!='none' for m in mounted) and any(m['state']=='closed' and m['animation']!='none' for m in active)
       checks={'actualPhysicalTargetsStable':bool(active) and all(geometry(m,width) for m in active),'firstVisibleFiveHits':geometry(first,width,True) and geometry(settled,width,True),'animationMatchesPreference':motion,'noClearOnDismiss':current==storage_orig,'noErrors':not errors}
       rows.append(dict(locale=locale,width=width,theme=theme,reduced=reduced,repeat=repeat,result='PASS' if all(checks.values()) else 'FAIL',checks=checks,first=first,settled=settled,mounts=data['mounts'],frames=data['frames'],storageBefore=storage_orig,storageAfter=current,errors=errors,screens=[f'{name}-first.png',f'{name}-closed.png']))
       print(name,[k for k,v in checks.items() if not v],min(b['rect']['h'] for m in active for b in m['buttons']),min(m['scale'] for m in active),flush=True)
    finally:await ctx.close()
  finally:await browser.close()
 (args.evidence/'report.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf-8')
 if any(r['result']!='PASS' for r in rows):raise SystemExit(1)

if __name__=='__main__':
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--origin',required=True);p.add_argument('--chromium');p.add_argument('--evidence',required=True,type=Path);p.add_argument('--mode',choices=('probe','final'),default='final');a=p.parse_args()
 u=urlsplit(a.origin)
 if u.scheme!='http' or u.hostname not in ('127.0.0.1','localhost') or u.path not in ('','/') or u.username or u.password or u.query or u.fragment:p.error('loopback only')
 a.origin=a.origin.rstrip('/');a.evidence.mkdir(parents=True,exist_ok=False);asyncio.run(run(a))
