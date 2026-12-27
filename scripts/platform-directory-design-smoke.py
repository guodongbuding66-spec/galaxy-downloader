"""Real local Chromium audit: platform index typography, touch and keyboard.

Searches the actual static catalog from a built site, never a media URL. All
external/API/media requests are blocked. Captures raw visual screenshots and
exact selection, status, focus, network and timing observations.
"""
from __future__ import annotations
import argparse
import asyncio
import json
from pathlib import Path
from platform_directory_late_layout import run_late_layout
from platform_mark_visibility import visible_marks, painted_pixels
from urllib.parse import urlsplit
from playwright.async_api import async_playwright

CASES={
    'zh':[(320,'light'),(1366,'dark')],
    'zh-tw':[(390,'dark'),(1366,'light')],
    'en':[(320,'dark'),(1366,'light')],
    'ja':[(390,'light'),(320,'dark')],
    'es':[(320,'light'),(1366,'dark')],
    'ru':[(320,'dark'),(1366,'light')],
}
# Use validated existing catalog entries, not external sources.
KEYS={'pinterest':'downloadVerified','odysee':'parseVerified','youtube':'attemptOnly'}
PARSER_PATHS=('/api/web-document','/api/parse','/api/local-parse','/api/download','/api/proxy-image','/api/proxy-media','/api/vimeo-native')
SELECTORS={
    'open':'[data-platform-directory-open]',
    'close':'[data-platform-directory-close]',
    'search':'[data-platform-directory-search]',
    'toggle':'[data-platform-directory-toggle]',
    'category':'[data-platform-directory-category]',
    'status':'[data-platform-directory-filter-status]',
    'reset':'[data-platform-directory-reset]',
    'previous':'[data-platform-directory-previous]',
    'next':'[data-platform-directory-next]',
}
TGT="""e=>{
 const r=e.getBoundingClientRect(),h=document.querySelector('header')?.getBoundingClientRect().bottom||0;
 const points=[[r.x+r.width/2,r.y+r.height/2],[r.x+4,r.y+4],[r.right-4,r.y+4],[r.x+4,r.bottom-4],[r.right-4,r.bottom-4]];
 const css=getComputedStyle(e);
 return {w:r.width,h:r.height,font:parseFloat(css.fontSize),line:Number.isFinite(parseFloat(css.lineHeight))?parseFloat(css.lineHeight):null,disabled:e.disabled,
   points:points.map(([x,y])=>({x,y,hit:x>=0&&x<=innerWidth&&y>=h&&y<=innerHeight&&e.contains(document.elementFromPoint(x,y))})),
   outline:css.outlineStyle,outlineWidth:parseFloat(css.outlineWidth),shadow:css.boxShadow,
   transition:css.transitionDuration,focused:document.activeElement===e,focusVisible:e.matches(':focus-visible')};
}"""
VISUAL="""root=>{
 const box=e=>{const r=e.getBoundingClientRect();return {x:r.x,y:r.y,w:r.width,h:r.height,right:r.right,bottom:r.bottom}};
 const ctx=document.createElement('canvas').getContext('2d',{willReadFrequently:true});
 const color=v=>{ctx.clearRect(0,0,1,1);ctx.fillStyle=v;ctx.fillRect(0,0,1,1);let a=Array.from(ctx.getImageData(0,0,1,1).data);a[3]/=255;return a};
 const over=(f,b)=>{let a=f[3]+b[3]*(1-f[3]);return a?[0,1,2].map(i=>(f[i]*f[3]+b[i]*b[3]*(1-f[3]))/a).concat(a):[0,0,0,0]};
 const bg=e=>{let c=[0,0,0,0];for(let p=e;p&&c[3]<.9999;p=p.parentElement)c=over(c,color(getComputedStyle(p).backgroundColor));return over(c,[255,255,255,1])};
 const L=c=>c.slice(0,3).map(v=>v/255).map(v=>v<=.04045?v/12.92:((v+.055)/1.055)**2.4).reduce((s,v,i)=>s+v*[.2126,.7152,.0722][i],0);
 const rr=box(root), visible=[...root.querySelectorAll('p,h3,label,span,li,input,select,button,div')].filter(e=>e.getClientRects().length&&e.clientWidth>0);
 const rows=visible.filter(e=>!e.closest('[aria-hidden=true]')&&!e.disabled&&[...e.childNodes].some(n=>n.nodeType===3&&n.textContent.trim())).map(e=>{
  let s=getComputedStyle(e),back=bg(e),front=over(color(s.color),back),contrast=(Math.max(L(front),L(back))+.05)/(Math.min(L(front),L(back))+.05);
  return {tag:e.tagName,text:[...e.childNodes].filter(n=>n.nodeType===3).map(n=>n.textContent.trim()).join(' ').slice(0,160),font:parseFloat(s.fontSize),line:parseFloat(s.lineHeight),contrast:Math.round(contrast*1000)/1000,box:box(e)};
 });
 const overflow=visible.filter(e=>!['SELECT','INPUT'].includes(e.tagName)&&(e.scrollWidth>e.clientWidth+2||box(e).x<rr.x-.75||box(e).right>rr.right+.75)).map(e=>({tag:e.tagName,text:e.innerText?.slice(0,80),box:box(e),scroll:e.scrollWidth,client:e.clientWidth}));
 return {width:innerWidth,documentWidth:document.documentElement.scrollWidth,root:rr,rows,overflow};
}"""

WORKSPACE="""root=>{
 const r=root.getBoundingClientRect(), panel=root.closest('[data-platform-directory-workspace]');
 const first=root.querySelector('[data-platform-directory-entry]');
 const name=first?.querySelector('[data-platform-directory-entry-name]')?.getBoundingClientRect();
 const status=first?.querySelector('[data-platform-directory-status]')?.getBoundingClientRect();
 const scrollers=[];
 const rail=document.querySelector('[data-platform-directory-rail]')?.getBoundingClientRect(), surface=panel.getBoundingClientRect();
 const railOverlap=rail?Math.max(0,Math.min(rail.right,surface.right)-Math.max(rail.left,surface.left))*Math.max(0,Math.min(rail.bottom,surface.bottom)-Math.max(rail.top,surface.top)):null;
 for(let p=root;p&&p!==document.scrollingElement;p=p.parentElement){
   const css=getComputedStyle(p);
   if(['auto','scroll'].includes(css.overflowY)&&p.scrollHeight>p.clientHeight+1) scrollers.push(p.tagName);
 }
 return {rootWidth:r.width,firstEntryOffset:first?first.getBoundingClientRect().top-r.top:null,
   nameRight:name?.right??null,nameTop:name?.top??null,statusLeft:status?.left??null,statusTop:status?.top??null,
   scrollers,railOverlap,instances:document.querySelectorAll('[data-platform-directory]').length,
   inDetails:!!root.closest('details'),inModal:!!root.closest('dialog,[role="dialog"]'),
   panelWidth:panel.getBoundingClientRect().width,
   headingFocused:document.activeElement===document.querySelector('#platform-directory-heading'),
   withinPanel:panel.contains(root)};
}"""
MAIN_VALUE='https://owned.invalid/r83-directory-do-not-submit'

async def run(args):
    records=[]
    async with async_playwright() as pw:
        browser=await pw.chromium.launch(executable_path=args.chromium,args=['--disable-dev-shm-usage','--disable-background-networking','--disable-component-update','--disable-sync','--no-proxy-server','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1'])
        try:
            for locale in args.locales.split(','):
                for width,theme in CASES[locale]:
                    prefix=f'{locale}-{width}-{theme}'
                    ctx=await browser.new_context(viewport={'width':width,'height':844},service_workers='block',color_scheme=theme,reduced_motion='no-preference',has_touch=width<768)
                    await ctx.add_init_script("localStorage.setItem('theme',"+json.dumps(theme)+")")
                    blocked=[];index=[];errors=[];shots=[];targets={};durations={}
                    async def route(r):
                        u=urlsplit(r.request.url)
                        if r.request.url.startswith(args.origin+'/') and r.request.method=='GET' and not u.path.startswith('/api/') and r.request.resource_type!='media':
                            if 'platform-extractor-catalog' in u.path:index.append(u.path)
                            return await r.continue_()
                        blocked.append(r.request.url)
                        return await r.abort()
                    await ctx.route('**/*',route)
                    p=await ctx.new_page();p.on('pageerror',lambda e:errors.append(str(e)))
                    root=p.locator('[data-platform-directory]')
                    grid=root.locator('[data-platform-support-grid]')
                    summary=p.locator('[data-downloader-helper] > summary')
                    workspace=p.locator('[data-platform-directory-workspace]')
                    heading=p.locator('#platform-directory-heading')
                    def loc(name):return p.locator(SELECTORS[name]) if name in ('open','close') else root.locator(SELECTORS[name])
                    async def snap(tag):
                        name=prefix+'-'+tag+'.png'
                        marks = await visible_marks(p) if tag in ('workspace-open','featured') else []
                        bitmap = await p.screenshot(path=str(args.evidence/name))
                        if marks: await painted_pixels(p,bitmap,marks)
                        shots.append(name)
                    async def center(el):
                        await el.evaluate("e=>e.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'})")
                        await p.wait_for_timeout(100)
                    async def observe(name,unique=None):
                        el=loc(name);await center(el)
                        before=await el.evaluate(TGT)
                        if not before['disabled']:
                            await el.focus();await p.keyboard.press('Shift+Tab');await p.keyboard.press('Tab')
                            await p.wait_for_timeout(30)
                        after=await el.evaluate(TGT)
                        targets[unique or name]={'normal':before,'focus':after}
                        return after
                    async def activate(el):
                        await center(el)
                        if width<768:await el.tap()
                        else:await el.click()
                    async def search(query,key):
                        start=await p.evaluate('performance.now()')
                        await loc('search').fill(query)
                        await p.wait_for_function("key=>document.querySelector('[data-platform-directory-entry]')?.getAttribute('data-platform-directory-entry')===key",arg=key,timeout=15000)
                        durations[query]=await p.evaluate('performance.now()')-start
                    try:
                        await p.goto(args.origin+'/'+locale,wait_until='domcontentloaded')
                        await p.wait_for_function("""()=>{
                            const s=document.querySelector('[data-downloader-helper]>summary'), input=document.querySelector('[data-platform-directory-search]');
                            const opener=document.querySelector('[data-platform-directory-open]');
                            return s && !s.inert && !s.hasAttribute('aria-disabled') && s.parentElement.getAttribute('aria-busy')==='false' && input && !input.disabled && opener && !opener.disabled
                        }""",timeout=45000)
                        await p.wait_for_function("(theme)=>document.documentElement.classList.contains(theme)",arg=theme)
                        assert await summary.locator('xpath=..').get_attribute('open') is None
                        await center(summary)
                        # Wait for the hydrated guide to stop moving before the first
                        # real tap; record the exact pre-tap hit target, not a retry.
                        await p.wait_for_function("""()=>new Promise(resolve=>{const e=document.querySelector('[data-downloader-helper]>summary');const a=e.getBoundingClientRect();requestAnimationFrame(()=>requestAnimationFrame(()=>{const b=e.getBoundingClientRect();resolve(Math.abs(a.top-b.top)<.5&&Math.abs(a.left-b.left)<.5&&e.contains(document.elementFromPoint(b.x+b.width/2,b.y+b.height/2)))}))})""")
                        await activate(summary)
                        assert await summary.locator('xpath=..').get_attribute('open') is not None, (prefix,'first actual helper activation lost')
                        assert not await workspace.is_visible()
                        # Keep a real unsubmitted primary input mounted during
                        # every browse/close/reopen transition.
                        await p.locator('#url').fill(MAIN_VALUE)
                        await p.evaluate("()=>{window.__r83Input=document.querySelector('#url')}")
                        # Stable-open scenario: the actual asynchronously
                        # loaded batch/collection workspace must be present.
                        # A separate gate deliberately opens before it mounts.
                        await p.locator('[data-snapshot-compare]').wait_for(state='attached')
                        await p.wait_for_function("""()=>new Promise(resolve=>{const row=document.querySelector('[data-platform-directory-download-row]');const a=row.getBoundingClientRect();requestAnimationFrame(()=>requestAnimationFrame(()=>{const b=row.getBoundingClientRect();resolve(Math.abs(a.height-b.height)<.5&&Math.abs(a.width-b.width)<.5)}))})""")
                        await observe('open','workspace-open')
                        await loc('open').evaluate("e=>e.addEventListener('click',()=>{window.__r83OpenScroll={top:scrollY,left:scrollX}},{once:true,capture:true})")
                        await activate(loc('open'))
                        origin_scroll=await p.evaluate("window.__r83OpenScroll")
                        await workspace.wait_for(state='visible')
                        assert await loc('open').get_attribute('aria-expanded')=='true'
                        initial_focus=await heading.evaluate("e=>{const r=e.getBoundingClientRect();return document.activeElement===e&&e.contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2))}")
                        assert initial_focus,(prefix,'first workspace heading focus or hit')
                        await snap('workspace-open')
                        await grid.wait_for(state='visible')
                        initial=await grid.locator('[data-platform-support-item]').count()
                        assert initial==33 and not index
                        await observe('close','workspace-close')
                        await observe('search','featured-search');await observe('toggle','featured-toggle')
                        await center(loc('toggle'));await snap('featured')
                        featured_vis=await root.evaluate(VISUAL)
                        # Real mouse/touch first activation opens browse; it should
                        # fetch the catalog exactly once, without parser/API data.
                        await activate(loc('toggle'));await root.locator('[data-platform-directory-source]').wait_for()
                        source=await root.locator('[data-platform-directory-source]').inner_text()
                        await heading.evaluate("e=>e.scrollIntoView({block:'start',inline:'nearest',behavior:'instant'})")
                        await p.wait_for_timeout(100)
                        layout=await root.evaluate(WORKSPACE)
                        await snap('workspace-browse')

                        assert all(token in source for token in ('929','1121','98'))
                        rows=root.locator('[data-platform-directory-entry]')
                        assert await rows.count()==12
                        for name in ('search','toggle','category','status','next'):await observe(name,'browse-'+name)
                        await center(loc('search'));await snap('browse')
                        browse_vis=await root.evaluate(VISUAL)
                        initial_keys=await rows.evaluate_all("es=>es.map(e=>e.dataset.platformDirectoryEntry)")
                        await activate(loc('next'))
                        assert await root.locator('[data-platform-directory-count]').evaluate('e=>document.activeElement===e')
                        await p.wait_for_function("first=>document.querySelector('[data-platform-directory-entry]')?.dataset.platformDirectoryEntry!==first",arg=initial_keys[0])
                        second_keys=await rows.evaluate_all("es=>es.map(e=>e.dataset.platformDirectoryEntry)")
                        assert len(second_keys)==12 and not set(second_keys)&set(initial_keys)
                        await observe('previous','browse-previous')
                        await center(loc('previous'));await snap('pagination')
                        await loc('previous').press('Enter')
                        await p.wait_for_function("first=>document.querySelector('[data-platform-directory-entry]')?.dataset.platformDirectoryEntry===first",arg=initial_keys[0])
                        assert initial_keys==await rows.evaluate_all("es=>es.map(e=>e.dataset.platformDirectoryEntry)")
                        await loc('category').select_option('education')
                        await loc('status').select_option('attemptOnly')
                        await p.wait_for_function("""()=>document.querySelectorAll('[data-platform-directory-entry]').length===12 &&
                            [...document.querySelectorAll('[data-platform-directory-results] [data-platform-directory-status]')].every(x=>x.dataset.platformDirectoryStatus==='attemptOnly')""")
                        assert await loc('category').input_value()=='education' and await loc('status').input_value()=='attemptOnly'
                        await observe('reset','category-reset')
                        await activate(loc('reset'))
                        await p.wait_for_function("()=>document.querySelectorAll('[data-platform-directory-entry]').length===12")
                        assert await loc('category').input_value()=='all' and await loc('status').input_value()=='all'
                        status_seen={}
                        for key,status in KEYS.items():
                            await search(key,key)
                            value=await rows.first.locator('[data-platform-directory-status]').get_attribute('data-platform-directory-status')
                            status_seen[key]=value
                            assert value==status
                        # Rapid search updates must converge to the last query.
                        await loc('search').fill('pinterest')
                        await loc('search').fill('odysee')
                        await loc('search').fill('bluesky')
                        await p.wait_for_function("()=>document.querySelector('[data-platform-directory-entry]')?.dataset.platformDirectoryEntry==='bluesky'")
                        assert await loc('search').input_value()=='bluesky'
                        preserved_before=await rows.evaluate_all("els=>els.map(e=>e.dataset.platformDirectoryEntry)")
                        await activate(loc('close'))
                        closed=not await workspace.is_visible() and await loc('open').get_attribute('aria-expanded')=='false'
                        restored=await loc('open').evaluate("e=>{const r=e.getBoundingClientRect();return document.activeElement===e&&e.contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2))}")
                        assert closed and restored
                        returned_scroll=await p.evaluate("()=>({top:scrollY,left:scrollX})")
                        await snap('workspace-closed')
                        await loc('open').press('Enter')
                        await workspace.wait_for(state='visible')
                        reopened_focus=await heading.evaluate('e=>document.activeElement===e')
                        preserved_after=await rows.evaluate_all("els=>els.map(e=>e.dataset.platformDirectoryEntry)")
                        same_input=await p.evaluate("()=>window.__r83Input===document.querySelector('#url')")
                        input_value=await p.locator('#url').input_value()
                        interaction=dict(initialHeadingFocus=initial_focus,closed=closed,focusReturned=restored,
                                         reopenedHeadingFocus=reopened_focus,query=await loc('search').input_value(),
                                         before=preserved_before,after=preserved_after,mainInputSame=same_input,mainInputValue=input_value,
                                         originScroll=origin_scroll,returnedScroll=returned_scroll)
                        await observe('reset','filtered-reset')
                        await center(loc('reset'));await snap('filtered')
                        filtered_vis=await root.evaluate(VISUAL)
                        await activate(loc('reset'))
                        assert await loc('search').input_value()=='' and await loc('search').evaluate('e=>document.activeElement===e')
                        await p.wait_for_function("()=>document.querySelectorAll('[data-platform-directory-entry]').length===12")
                        await loc('search').fill('unlisted-catalog-zzzz-qa-no-match')
                        await root.locator('[data-platform-directory-empty]').wait_for()
                        assert await rows.count()==0
                        await center(loc('reset'));await snap('empty')
                        await loc('reset').press('Enter')
                        await p.wait_for_function("()=>document.querySelectorAll('[data-platform-directory-entry]').length===12")
                        await loc('toggle').press('Enter');await grid.wait_for(state='visible')
                        assert await loc('search').input_value()==''
                        # Real pointer press in the normal and reduced-motion media modes.
                        # Release outside the button to avoid changing the selected catalog.
                        motion={}
                        async def measure_motion(reduced):
                            await p.emulate_media(reduced_motion='reduce' if reduced else 'no-preference')
                            button=loc('toggle');await center(button);box=await button.bounding_box()
                            read="e=>{let s=getComputedStyle(e);return {transform:s.transform,duration:s.transitionDuration,layout:[e.offsetWidth,e.offsetHeight]}}"
                            await p.mouse.move(box['x']+box['width']/2,box['y']+box['height']/2)
                            await p.wait_for_timeout(180)
                            before=await button.evaluate(read)
                            await p.mouse.down();await p.wait_for_timeout(180)
                            pressed=await button.evaluate(read);await snap('reduced-press' if reduced else 'normal-press')
                            await p.mouse.move(5,5);await p.mouse.up();await p.wait_for_timeout(180)
                            after=await button.evaluate(read)
                            return {'before':before,'pressed':pressed,'after':after}
                        motion['normal']=await measure_motion(False)
                        motion['reduced']=await measure_motion(True)
                        def seconds(value):
                            return max(float(v.strip()[:-2])/1000 if v.strip().endswith('ms') else float(v.strip()[:-1]) for v in value.split(','))
                        mn,mr=motion['normal'],motion['reduced']
                        checks_motion=(
                            .08<=seconds(mn['before']['duration'])<=.18 and
                            mn['before']['transform']!=mn['pressed']['transform'] and
                            mn['after']['transform']==mn['before']['transform'] and
                            mn['before']['layout']==mn['pressed']['layout']==mn['after']['layout'] and
                            seconds(mr['before']['duration'])<=.001 and
                            mr['before']['transform']==mr['pressed']['transform']==mr['after']['transform']=='none' and
                            mr['before']['layout']==mr['pressed']['layout']==mr['after']['layout'])
                        assert await grid.is_visible()
                        # Design gates: 44px controls, keyboard focus ring, readable
                        # text and no overlaps. The featured label can be secondary,
                        # but evidence scope/status may never be microscopic.
                        measures=[featured_vis,browse_vis,filtered_vis]
                        all_rows=[r for m in measures for r in m['rows']]
                        normal=[q['normal'] for q in targets.values()]
                        focus=[q['focus'] for q in targets.values() if not q['normal']['disabled']]
                        checks={
                            'oneLazyCatalogNoParser':len(index)==1 and not any(any(urlsplit(u).path.startswith(path) for path in PARSER_PATHS) for u in blocked),
                            'allControlsMin44':all(x['w']>=44 and x['h']>=44 for x in normal),
                            'allFivePointsHit':all(all(z['hit'] for z in x['points']) for x in normal),
                            'visibleKeyboardFocus':all(x['focused'] and x['focusVisible'] and ((x['outline']!='none' and x['outlineWidth']>=2) or x['shadow']!='none') for x in focus),
                            'controlsFont14':all(x['font']>=14 for x in normal),
                            'bodyNoTinyText':all(x['font']>=12 for x in all_rows),
                            'normalContrast45':all(x['contrast']>=4.5 for x in all_rows),
                            'noHorizontalOverflow':all(m['documentWidth']<=width+1 and not m['overflow'] for m in measures),
                            'searchLatestAndStatus':status_seen==KEYS,
                            'keyboardPageAndReset':True,
                            'noPageErrors':not errors,
                            'normalAndReducedMotion':checks_motion,
                            'singleFlowWorkspace':layout['instances']==1 and not layout['inDetails'] and not layout['inModal'] and not layout['scrollers'] and layout['railOverlap']==0 and layout['withinPanel'],
                            'directoryWidthAndFirstRow':layout['rootWidth']>=(1000 if width>=1280 else width-51)
                                and 0<=layout['firstEntryOffset']<=(320 if width>=1280 else 620)
                                and (layout['nameRight']<=layout['statusLeft']+.75 if width>=1280 else layout['nameTop']<layout['statusTop']),
                            'workspaceFocusAndPrimaryPreserved':interaction['initialHeadingFocus'] and interaction['closed'] and interaction['focusReturned']
                                and interaction['reopenedHeadingFocus'] and interaction['query']=='bluesky' and bool(interaction['before'])
                                and interaction['before']==interaction['after'] and interaction['mainInputSame'] and interaction['mainInputValue']==MAIN_VALUE,
                            'workspaceScrollRestored':all(abs(interaction['originScroll'][axis]-interaction['returnedScroll'][axis])<=1 for axis in ('top','left')),
                        }
                        row=dict(locale=locale,width=width,theme=theme,checks=checks,targets=targets,durationsMs=durations,featured=featured_vis,browse=browse_vis,filtered=filtered_vis,indexRequests=index,blockedRequests=blocked,pageErrors=errors,screens=shots,source=source,motion=motion,statusSeen=status_seen,initialKeys=initial_keys,secondKeys=second_keys,workspaceLayout=layout,workspaceInteraction=interaction)
                        records.append(row)
                        print(prefix,[k for k,v in checks.items() if not v],flush=True)
                    except Exception:
                        await snap('harness-error');raise
                    finally:await ctx.close()
            if set(args.locales.split(','))==set(CASES):
                await run_late_layout(browser,args.origin,args.evidence)
        finally:await browser.close()
    (args.evidence/'report.json').write_text(json.dumps(records,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
    if not all(all(r['checks'].values()) for r in records):raise SystemExit(1)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--origin',required=True);p.add_argument('--chromium');p.add_argument('--evidence',required=True,type=Path);p.add_argument('--locales',default=','.join(CASES));a=p.parse_args()
    u=urlsplit(a.origin)
    if u.scheme!='http' or u.hostname not in ('127.0.0.1','localhost') or u.path not in ('','/') or u.username or u.password or u.query or u.fragment:p.error('loopback only')
    a.origin=a.origin.rstrip('/');a.evidence.mkdir(parents=True,exist_ok=False);asyncio.run(run(a))
