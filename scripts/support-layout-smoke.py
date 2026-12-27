"""Actual support page typography, navigation, targets and micro-motion.
External/mailto clicks are captured and prevented within the disposable page.
No request to a mail client, GitHub, or outside site is permitted.
"""
import argparse,asyncio,json
from pathlib import Path
from urllib.parse import urlsplit,parse_qs
from playwright.async_api import async_playwright,expect
CASES={
'en':[(1366,'light'),(320,'dark')],'zh':[(320,'light'),(1366,'dark')],
'zh-tw':[(390,'light'),(1366,'dark')],'ja':[(390,'dark'),(320,'light')],
'es':[(390,'light'),(320,'dark')],'ru':[(1366,'dark'),(320,'light')],
}
EMAIL='guodongbuding66@gmail.com'
GITHUB='https://github.com/guodongbuding66-spec/galaxy-downloader/issues'
CAPTURE="""(()=>{window.__supportCapture=[];window.__supportBlockAll=true;document.addEventListener('click',e=>{let a=e.target.closest('a');if(!a||!a.closest('main'))return;let raw=a.getAttribute('href'),external=a.protocol==='mailto:'||a.origin!==location.origin;let blocked=external||window.__supportBlockAll;window.__supportCapture.push({href:raw,external,blocked,detail:e.detail});if(blocked)e.preventDefault()},true)})()"""
POINTS="""e=>{const r=e.getBoundingClientRect(),ps=[[r.x+r.width/2,r.y+r.height/2],[r.x+4,r.y+4],[r.right-4,r.y+4],[r.x+4,r.bottom-4],[r.right-4,r.bottom-4]],head=document.querySelector('header')?.getBoundingClientRect();return {rect:{x:r.x,y:r.y,w:r.width,h:r.height},headerBottom:head?.bottom||0,points:ps.map(([x,y])=>{const n=document.elementFromPoint(x,y);return {x,y,hit:!!n&&e.contains(n),tag:n?.tagName}})}}"""
GEOMETRY="""e=>{const box=n=>{const r=n.getBoundingClientRect();return{x:r.x,y:r.y,w:r.width,h:r.height,right:r.right,bottom:r.bottom}};
const nodes=[...e.querySelectorAll('div,section,span,p,a,h1,h2,nav,footer')].filter(n=>n.getBoundingClientRect().width>3&&n.clientWidth>3&&n.getClientRects().length);
const links=[...e.querySelectorAll('a')].map(n=>({href:n.getAttribute('href'),...box(n)})),overlap=[];
for(let i=0;i<links.length;i++)for(let j=i+1;j<links.length;j++){let a=links[i],b=links[j];if(Math.min(a.right,b.right)-Math.max(a.x,b.x)>1&&Math.min(a.bottom,b.bottom)-Math.max(a.y,b.y)>1)overlap.push([a.href,b.href])}
return {viewport:innerWidth,documentWidth:document.documentElement.scrollWidth,documentHeight:document.documentElement.scrollHeight,main:box(e),overflow:nodes.filter(n=>n.scrollWidth>n.clientWidth+2).map(n=>({tag:n.tagName,width:n.clientWidth,scroll:n.scrollWidth,text:n.textContent?.trim().slice(0,60)})),overlap,links};
}"""
VISUAL="""e=>{
 const ctx=document.createElement('canvas').getContext('2d',{willReadFrequently:true});
 function color(v){ctx.clearRect(0,0,1,1);ctx.fillStyle=v;ctx.fillRect(0,0,1,1);let a=Array.from(ctx.getImageData(0,0,1,1).data);a[3]/=255;return a}
 function over(front,back){const a=front[3]+back[3]*(1-front[3]);return a?[0,1,2].map(i=>(front[i]*front[3]+back[i]*back[3]*(1-front[3]))/a).concat(a):[0,0,0,0]}
 function bg(el){let c=[0,0,0,0];for(let p=el;p&&c[3]<.9999;p=p.parentElement)c=over(c,color(getComputedStyle(p).backgroundColor));return over(c,[255,255,255,1])}
 function L(c){return c.slice(0,3).map(v=>v/255).map(v=>v<=.04045?v/12.92:((v+.055)/1.055)**2.4).reduce((sum,v,i)=>sum+v*[.2126,.7152,.0722][i],0)}
 const nodes=[...e.querySelectorAll('h1,h2,h3,p,span,div,a,nav,button')].filter(n=>n.getBoundingClientRect().width>3&&n.getBoundingClientRect().height>3&&!n.closest('[aria-hidden=true]')&&[...n.childNodes].some(x=>x.nodeType===Node.TEXT_NODE&&x.textContent.trim()));
 const rows=nodes.map(n=>{const s=getComputedStyle(n),back=bg(n),fg=over(color(s.color),back),ratio=(Math.max(L(fg),L(back))+.05)/(Math.min(L(fg),L(back))+.05);
 return {text:[...n.childNodes].filter(x=>x.nodeType===Node.TEXT_NODE).map(x=>x.textContent).join(' ').trim().slice(0,180),tag:n.tagName,font:parseFloat(s.fontSize),line:parseFloat(s.lineHeight),ratio:Math.round(ratio*1000)/1000,clipped:n.clientWidth>3&&n.scrollWidth>n.clientWidth+2};});
 return {rows,ratioMin:Math.min(...rows.map(x=>x.ratio)),fontMin:Math.min(...rows.map(x=>x.font)),clipped:rows.filter(x=>x.clipped)}
}"""
ROW="""e=>{const a=e.querySelector('a'),icon=e.querySelector('svg,img'),p=e.querySelector('p'),title=e.querySelector('[data-support-title]')||a;const B=n=>{const r=n.getBoundingClientRect();return {x:r.x,y:r.y,w:r.width,h:r.height,right:r.right,bottom:r.bottom}};const ir=B(icon),tr=B(title);const ariaText=name=>document.getElementById(a.getAttribute(name))?.textContent.trim();return {titleText:title.textContent.trim(),hintText:p.textContent.trim(),ariaName:ariaText('aria-labelledby')||'',ariaDescription:ariaText('aria-describedby')||'',iconReady:icon.tagName!=='IMG'||(icon.complete&&icon.naturalWidth>0),section:B(e),anchor:B(a),icon:ir,title:tr,hint:B(p),containsIcon:a.contains(icon),containsHint:a.contains(p),horizontal:ir.right<=tr.x+2 && Math.min(ir.bottom,tr.bottom)>Math.max(ir.y,tr.y),titleFont:parseFloat(getComputedStyle(title).fontSize),bodyFont:parseFloat(getComputedStyle(p).fontSize),bodyLine:parseFloat(getComputedStyle(p).lineHeight)}}"""
POINTER_CAPABILITY="""()=>({
 primaryHover:matchMedia('(hover:hover)').matches,
 primaryFine:matchMedia('(pointer:fine)').matches,
 anyHover:matchMedia('(any-hover:hover)').matches,
 anyFine:matchMedia('(any-pointer:fine)').matches,
 touchPoints:navigator.maxTouchPoints
})"""
CSS_STATE="""e=>{const s=getComputedStyle(e),d=s.transform==='none'?new DOMMatrix():new DOMMatrix(s.transform),ms=v=>v.split(',').map(x=>x.trim()).map(x=>x.endsWith('ms')?parseFloat(x):parseFloat(x)*1000);return {bg:s.backgroundColor,color:s.color,border:s.borderColor,outline:s.outlineStyle,outlineWidth:parseFloat(s.outlineWidth),shadow:s.boxShadow,transform:s.transform,scale:d.a,y:d.f,durationMs:Math.max(...ms(s.transitionDuration)),transition:s.transitionProperty,focusVisible:e.matches(':focus-visible'),hover:e.matches(':hover'),active:e.matches(':active')}}"""
SAMPLE="""e=>{let token=(window.__supportSampleGen||0)+1;window.__supportSampleGen=token;window.__supportSamples=[];let n=0;const sample=()=>{if(window.__supportSampleGen!==token)return;const s=getComputedStyle(e),d=s.transform==='none'?new DOMMatrix():new DOMMatrix(s.transform);window.__supportSamples.push({t:performance.now(),scale:d.a,y:d.f,active:e.matches(':active')});if(++n<30)requestAnimationFrame(sample)};requestAnimationFrame(sample)}"""

async def run(args):
 rows=[]
 async with async_playwright() as pw:
  if args.browser_engine=='chromium':
   browser=await pw.chromium.launch(executable_path=args.browser_executable,args=['--disable-dev-shm-usage','--disable-background-networking','--disable-component-update','--disable-sync','--no-proxy-server','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1'])
  else:
   browser=await pw.firefox.launch(executable_path=args.browser_executable,firefox_user_prefs={
    "network.proxy.type":0,"network.dns.disablePrefetch":True,"network.prefetch-next":False,
    "datareporting.healthreport.uploadEnabled":False,"toolkit.telemetry.enabled":False,
   })
  print(f"Support browser: {args.browser_engine} {browser.version}",flush=True)
  try:
   for locale in args.locales.split(','):
    profiles=CASES[locale]
    if args.profile=='red':profiles=[p for p in profiles if p==(390,'light') or p==(1366,'dark') or p==(320,'light')] or profiles[:1]
    for width,theme in profiles:
     ctx=await browser.new_context(viewport={'width':width,'height':844},service_workers='block',color_scheme=theme,reduced_motion='no-preference')
     await ctx.add_init_script(f"localStorage.setItem('theme',{json.dumps(theme)});"+CAPTURE)
     errors=[];blocked_requests=[];shots=[]
     async def route(r):
      u=r.request.url
      if u.startswith(args.origin+'/') and r.request.method=='GET' and not urlsplit(u).path.startswith('/api/') and r.request.resource_type!='media':return await r.continue_()
      blocked_requests.append(u);return await r.abort()
     await ctx.route('**/*',route);page=await ctx.new_page();page.on('pageerror',lambda e:errors.append(str(e)))
     prefix=f'{locale}-{width}-{theme}'
     async def snap(tag):
      name=f'{prefix}-{tag}.png';await page.screenshot(path=str(args.evidence/name));shots.append(name)
     async def center(el):
      await el.evaluate("e=>e.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'})");await page.wait_for_timeout(60)
     async def hit_focus(el,label):
      await center(el);await page.evaluate('document.activeElement?.blur()');before=await el.evaluate(CSS_STATE);point=await el.evaluate(POINTS)
      await el.focus();await page.keyboard.press('Shift+Tab');await page.keyboard.press('Tab');await page.wait_for_timeout(30)
      focused=await el.evaluate('e=>document.activeElement===e');state=await el.evaluate(CSS_STATE)
      return dict(label=label,href=await el.get_attribute('href'),point=point,focused=focused,before=before,focus=state)
     async def capture_click(el):
      await center(el);await page.evaluate('window.__supportBlockAll=true');start=await page.evaluate('window.__supportCapture.length')
      await el.click();await page.wait_for_timeout(70)
      captured=await page.evaluate(f'window.__supportCapture.slice({start})')
      return captured
     def contact_sections():return page.locator('main section')
     async def motion(el,tag,reduced):
      await page.emulate_media(reduced_motion='reduce' if reduced else 'no-preference')
      # Narrow viewport is still a desktop mouse profile, not a touch-phone claim.
      # Record the actual browser's device capability; never inject :hover or CSS.
      device=await page.evaluate(POINTER_CAPABILITY)
      if not device['primaryHover'] or not device['primaryFine']:
       print(f"{prefix} {tag}: desktop pointer capability unavailable: {device}",flush=True)
      await center(el);await page.mouse.move(2,2);await page.wait_for_timeout(170);base=await el.evaluate(CSS_STATE)
      coords=await el.bounding_box();await page.mouse.move(coords['x']+coords['width']/2,coords['y']+coords['height']/2)
      await page.wait_for_timeout(140);hover=await el.evaluate(CSS_STATE)
      if not reduced:await snap(tag+'-hover')
      await el.evaluate(SAMPLE)
      await page.evaluate('window.__supportBlockAll=true')
      await page.mouse.down();await page.wait_for_timeout(160);press=await el.evaluate(CSS_STATE);await snap(tag+('-reduced-press' if reduced else '-press'))
      await page.mouse.up();await page.wait_for_timeout(180);released=await el.evaluate(CSS_STATE)
      samples=await page.evaluate('window.__supportSamples')
      if not reduced:await snap(tag+'-release')
      return dict(base=base,hover=hover,press=press,released=released,samples=samples,reduced=reduced,device=device)
     def all_target(v):
      r=v['point']['rect'];state=v['focus'];before=v['before']
      ring=(state['outline'] not in ('none','hidden') and state['outlineWidth']>=2) or (state['shadow']!='none' and state['shadow']!=before['shadow'])
      return r['w']>=44 and r['h']>=44 and all(p['hit'] and 0<=p['x']<=width and v['point']['headerBottom']<=p['y']<=844 for p in v['point']['points']) and v['focused'] and state['focusVisible'] and ring
     def motion_ok(s):
      base=s['base'];press=s['press'];hover=s['hover'];released=s['released']
      if not s['device']['primaryHover'] or not s['device']['primaryFine']:
       return False
      distance=lambda v:abs(v['scale']-1)+abs(v['y'])
      if s['reduced']:return press['durationMs']<=.02 and distance(press)<.001 and distance(released)<.001 and press['active']
      final=distance(press)
      return 100<=press['durationMs']<=150 and final>.001 and hover['bg']!=base['bg'] and press['active'] and distance(released)<.001 and any(q['active'] and .0001<distance(q)<final-.0001 for q in s['samples'])
     def good_visual(v):return v['ratioMin']>=4.5 and v['fontMin']>=12 and not v['clipped']
     def safe(g):return g['documentWidth']<=width and not g['overflow'] and not g['overlap']
     try:
      await page.goto(args.origin+'/'+locale+'/contact',wait_until='domcontentloaded');await page.wait_for_function('(t)=>document.documentElement.classList.contains(t)',arg=theme)
      await expect(contact_sections()).to_have_count(3)
      await page.wait_for_function("()=>!document.querySelector('header [aria-busy=true]')")
      await page.wait_for_function("()=>Array.from(document.querySelectorAll('main section img')).every(n=>n.complete&&n.naturalWidth>0)")
      contact_main=page.locator('main');await page.screenshot(path=str(args.evidence/f'{prefix}-contact.png'));shots.append(f'{prefix}-contact.png')
      contact_geom=await contact_main.evaluate(GEOMETRY);contact_visual=await contact_main.evaluate(VISUAL)
      contact_rows=[await contact_sections().nth(i).evaluate(ROW) for i in range(3)]
      contact_intro=await contact_main.locator('div.max-w-2xl p').first.evaluate("e=>({font:parseFloat(getComputedStyle(e).fontSize),line:parseFloat(getComputedStyle(e).lineHeight)})")
      links=contact_main.locator('a');contact_targets=[];contact_clicks=[]
      count=await links.count()
      for i in range(count):
       el=links.nth(i);contact_targets.append(await hit_focus(el,f'contact-{i}'));contact_clicks.append(await capture_click(el))
      guide=contact_sections().first.locator('a')
      contact_motion=await motion(guide,'guide',False);contact_reduced=await motion(guide,'guide',True)
      # Actual keyboard navigation for the contact guide; no preventDefault here.
      await page.evaluate('window.__supportBlockAll=false');await guide.focus();await page.keyboard.press('Shift+Tab');await page.keyboard.press('Tab');await expect(guide).to_be_focused()
      await page.keyboard.press('Enter');await page.wait_for_url(args.origin+'/'+locale+'/feedback');await page.wait_for_function('(t)=>document.documentElement.classList.contains(t)',arg=theme)
      navigation=[urlsplit(page.url).path]
      await page.emulate_media(reduced_motion='no-preference')
      feedback=page.locator('main');await expect(feedback.locator('h1')).to_be_visible()
      await page.screenshot(path=str(args.evidence/f'{prefix}-feedback.png'));shots.append(f'{prefix}-feedback.png')
      feedback_geom=await feedback.evaluate(GEOMETRY);feedback_visual=await feedback.evaluate(VISUAL)
      feedback_intro=await feedback.locator('div.max-w-2xl p').first.evaluate("e=>({font:parseFloat(getComputedStyle(e).fontSize),line:parseFloat(getComputedStyle(e).lineHeight)})")
      feedback_desc=await feedback.locator('section p').first.evaluate("e=>({font:parseFloat(getComputedStyle(e).fontSize),line:parseFloat(getComputedStyle(e).lineHeight)})")
      template=feedback.locator('a[href^="mailto:"][href*="?subject="]');direct=feedback.locator('a[href^="mailto:"]:not([href*="?subject="])')
      await expect(template).to_have_count(1);await expect(direct).to_have_count(1)
      feedback_targets=[];feedback_clicks=[]
      for i in range(await feedback.locator('a').count()):
       el=feedback.locator('a').nth(i);feedback_targets.append(await hit_focus(el,f'feedback-{i}'));feedback_clicks.append(await capture_click(el))
      template_motion=await motion(template,'template',False);template_reduced=await motion(template,'template',True)
      href=await template.get_attribute('href');params=parse_qs(urlsplit(href).query)
      feedback_footer=await feedback.locator('footer').evaluate("e=>{let r=e.getBoundingClientRect();return {top:r.y+scrollY,bottom:r.bottom+scrollY,height:r.height,links:e.querySelectorAll('a').length}}")
      # Actual footer Contact and secondary related Feedback navigation.
      back=feedback.locator(f'footer a[href="/{locale}/contact"]');await page.evaluate('window.__supportBlockAll=false');await back.click();await page.wait_for_url(args.origin+'/'+locale+'/contact');navigation.append(urlsplit(page.url).path)
      related=page.locator(f'main a[href="/{locale}/feedback"]').last;await related.click();await page.wait_for_url(args.origin+'/'+locale+'/feedback');navigation.append(urlsplit(page.url).path)
      hits=[*contact_targets,*feedback_targets]
      actual_contact_hrefs=[x['href'] for x in contact_targets];actual_fb_hrefs=[x['href'] for x in feedback_targets]
      all_clicks=[*contact_clicks,*feedback_clicks]
      checks={
       'contactAndFeedbackTargets44':all(all_target(t) for t in hits),
       'fullHorizontalSupportRows':all(r['containsIcon'] and r['containsHint'] and r['horizontal'] and r['iconReady'] and r['ariaName']==r['titleText'] and r['ariaDescription']==r['hintText'] for r in contact_rows),
       'readableTypography':all(r['titleFont']>=16 and r['bodyFont']>=15 and r['bodyLine']/r['bodyFont']>=1.45 for r in contact_rows) and all(x['font']>=15 and x['line']/x['font']>=1.45 for x in (contact_intro,feedback_intro,feedback_desc)),
       'normalTextContrast':good_visual(contact_visual) and good_visual(feedback_visual),
       'noOverflowOrOverlap':safe(contact_geom) and safe(feedback_geom),
       'compactMobileContact':width>=768 or contact_rows[-1]['section']['bottom']-contact_rows[0]['section']['y']<=460,
       'desktopFooterVisible':width<1000 or feedback_footer['bottom']<=844+1,
       'precisePaths':actual_contact_hrefs==[f'/{locale}/feedback','mailto:'+EMAIL,GITHUB,f'/{locale}',f'/{locale}/feedback',f'/{locale}/privacy',f'/{locale}/terms'] and set(actual_fb_hrefs)=={'mailto:'+EMAIL,href,f'/{locale}/privacy',f'/{locale}/terms',f'/{locale}/contact'} and params.get('subject')==['[Feedback] Galaxy Downloader'],
       'allActualClicksCapturedSafely':all(len(v)==1 and v[0]['blocked'] and v[0]['href']==t['href'] for v,t in zip(all_clicks,hits)),
       'realKeyboardAndRelatedNavigation':navigation==[f'/{locale}/feedback',f'/{locale}/contact',f'/{locale}/feedback'],
       'guideMotion':motion_ok(contact_motion),'guideReducedMotion':motion_ok(contact_reduced),
       'templateMotion':motion_ok(template_motion),'templateReducedMotion':motion_ok(template_reduced),
       'noPageErrors':not errors,
      }
      row=dict(locale=locale,width=width,theme=theme,browserEngine=args.browser_engine,browserVersion=browser.version,result='PASS' if all(checks.values()) else 'FAIL',checks=checks,contact={'geometry':contact_geom,'visual':contact_visual,'rows':contact_rows,'intro':contact_intro,'targets':contact_targets,'clicks':contact_clicks,'normalMotion':contact_motion,'reducedMotion':contact_reduced},feedback={'geometry':feedback_geom,'visual':feedback_visual,'intro':feedback_intro,'description':feedback_desc,'targets':feedback_targets,'clicks':feedback_clicks,'normalMotion':template_motion,'reducedMotion':template_reduced,'footer':feedback_footer,'template':href},errors=errors,blockedRequests=blocked_requests,navigation=navigation,screens=shots)
      print(prefix,[k for k,v in checks.items() if not v],flush=True);rows.append(row)
     except Exception:
      await snap('harness-error');print('errors',errors,flush=True);raise
     finally:await ctx.close()
  finally:await browser.close()
 (args.evidence/'report.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf-8')
 if any(r['result']!='PASS' for r in rows):raise SystemExit(1)

if __name__=='__main__':
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--origin',required=True);p.add_argument('--browser-engine',choices=('chromium','firefox'),default='chromium');p.add_argument('--browser-executable','--chromium',dest='browser_executable',help='Optional installed browser binary (legacy --chromium is an alias)');p.add_argument('--evidence',required=True,type=Path);p.add_argument('--locales',default=','.join(CASES));p.add_argument('--profile',choices=('red','all'),default='all');a=p.parse_args()
 u=urlsplit(a.origin)
 if u.scheme!='http' or u.hostname not in ('127.0.0.1','localhost') or u.path not in ('','/') or u.username or u.password or u.query or u.fragment:p.error('loopback only')
 a.origin=a.origin.rstrip('/');a.evidence.mkdir(parents=True,exist_ok=False);asyncio.run(run(a))
