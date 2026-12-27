"""Real delayed local workbench-chunk gate; never substitute a fake page."""
import asyncio,json
from urllib.parse import urlsplit

# One genuinely deferred mobile fallback; three desktop regressions; one
# real user scroll that must relinquish ownership of the heading.
LATE_CASES={
 'en-wide':('en',1366,'light',False),
 'tw-wide':('zh-tw',1366,'dark',False),
 'es-wide':('es',1366,'light',False),
 'zh-narrow':('zh',320,'dark',False),
 'user-scroll':('en',1366,'dark',True),
}

READ="""()=>{
 const row=document.querySelector('[data-platform-directory-download-row]'),
 opener=document.querySelector('[data-platform-directory-open]'),heading=document.querySelector('#platform-directory-heading');
 const r=opener.getBoundingClientRect(),h=heading.getBoundingClientRect(),bar=document.querySelector('header').getBoundingClientRect();
 return {rowHeight:row.getBoundingClientRect().height,scrollY,maxScroll:document.scrollingElement.scrollHeight-innerHeight,
   openerTop:r.top,openerBottom:r.bottom,headingTop:h.top,headerBottom:bar.bottom,viewportHeight:innerHeight,
   lowerMounted:!!document.querySelector('[data-snapshot-compare]'),headingFocused:document.activeElement===heading};
}"""

def validate_late(row):
    case=row['case']; locale,width,theme,user=LATE_CASES[case]
    b,o,a,c=(row[k] for k in ('before','opened','after','closed'))
    origin=row['clickOrigin']; released=row['heldRequests']
    checks={
        'exactProfile':(row['locale'],row['width'],row['theme'],row['userScrollCase'])==(locale,width,theme,user),
        'realChunkHeldThenMounted':bool(released) and all('unified-downloader-lower-sections-' in url for url in released)
            and b['lowerMounted'] is False and o['lowerMounted'] is False and a['lowerMounted'] is True and a['rowHeight']-o['rowHeight']>=80,
        'initialHeadingAligned':o['headingFocused'] is True and o['headerBottom']<=o['headingTop']<=o['headerBottom']+80,
        'userIntentPreserved':(
            row['userScrollAfter']-row['userScrollBefore']>=80
            and abs(a['headingTop']-o['headingTop'])>25
        ) if user else abs(a['headingTop']-o['headingTop'])<=2 and a['headingFocused'] is True,
        'closeFocusAndHit':c['focused'] is True and c['hit'] is True,
        'restoreOrLegitimateFallback':abs(c['scrollY']-origin)<=1 or (
            width<768 and (
                c['openerTop']+c['scrollY']-origin<c['headerBottom']
                or c['openerBottom']+c['scrollY']-origin>c['viewportHeight']
            )
        ),
        'noErrorsOrParser':not row['pageErrors'] and not row['parserRequests'],
    }
    return checks


async def run_late_layout(browser, origin, out):
    results=[]
    for case,(locale,width,theme,user) in LATE_CASES.items():
        ctx=await browser.new_context(viewport={'width':width,'height':844},service_workers='block',color_scheme=theme,has_touch=width<768)
        await ctx.add_init_script("localStorage.setItem('theme',"+json.dumps(theme)+")")
        hold=asyncio.Event();requests=[];errors=[];parser=[]
        async def route(r):
            u=urlsplit(r.request.url)
            if r.request.url.startswith(origin+'/') and not u.path.startswith('/api/') and r.request.resource_type!='media':
                if 'unified-downloader-lower-sections-' in u.path:
                    requests.append(u.path)
                    await hold.wait()
                await r.continue_()
            else:
                if u.path.startswith(('/api/parse','/api/local-parse','/api/download','/api/web-document')):parser.append(u.path)
                await r.abort()
        await ctx.route('**/*',route)
        p=await ctx.new_page();p.on('pageerror',lambda e:errors.append(str(e)))
        try:
            await p.goto(origin+'/'+locale,wait_until='domcontentloaded')
            await p.wait_for_function("()=>{const op=document.querySelector('[data-platform-directory-open]');return op&&!op.disabled}")
            opener=p.locator('[data-platform-directory-open]')
            await opener.scroll_into_view_if_needed()
            await opener.evaluate("e=>e.addEventListener('click',()=>{window.__lateOrigin=scrollY},{once:true,capture:true})")
            before=await p.evaluate(READ)
            if width<768:await opener.tap()
            else:await opener.click()
            await p.wait_for_function("()=>document.activeElement?.id==='platform-directory-heading'")
            opened=await p.evaluate(READ)
            assert requests and not opened['lowerMounted'],(case,'genuine lazy dependency already mounted')
            origin_y=await p.evaluate('window.__lateOrigin')
            screenshots=[]
            async def snap(tag):
                name=f'late-{case}-{tag}.png';await p.screenshot(path=str(out/name));screenshots.append(name)
            await snap('before-release')
            user_before=await p.evaluate('scrollY');user_after=user_before
            if user:
                await p.mouse.move(width/2,600)
                await p.mouse.wheel(0,320)
                await p.wait_for_function("y=>scrollY-y>=80",arg=user_before)
                user_after=await p.evaluate('scrollY')
            hold.set()
            await p.locator('[data-snapshot-compare]').wait_for(state='attached')
            await p.wait_for_function("""h=>document.querySelector('[data-platform-directory-download-row]').getBoundingClientRect().height-h>=80""",arg=opened['rowHeight'])
            # Wait for the actual layout/render cycle, not for a fixed sleep.
            await p.evaluate("()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve(true))))")
            if not user:
                await p.wait_for_function("y=>Math.abs(document.querySelector('#platform-directory-heading').getBoundingClientRect().top-y)<=2",arg=opened['headingTop'])
            after=await p.evaluate(READ)
            await snap('after-release')
            close=p.locator('[data-platform-directory-close]')
            if width<768:await close.tap()
            else:await close.click()
            await p.wait_for_function("()=>document.activeElement?.hasAttribute('data-platform-directory-open')")
            closed=await p.evaluate(READ)
            closed.update(await opener.evaluate("""e=>{const r=e.getBoundingClientRect();return {focused:document.activeElement===e,hit:e.contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2))}}"""))
            row=dict(case=case,locale=locale,width=width,theme=theme,userScrollCase=user,before=before,opened=opened,after=after,closed=closed,
                     clickOrigin=origin_y,userScrollBefore=user_before,userScrollAfter=user_after,heldRequests=requests,pageErrors=errors,parserRequests=parser,screens=screenshots)
            row['checks']=validate_late(row)
            results.append(row);print(case,[k for k,v in row['checks'].items() if not v],flush=True)
        finally:
            hold.set()
            await ctx.close()
    (out/'late-layout.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf8')
    assert all(all(x['checks'].values()) for x in results),[(x['case'],x['checks']) for x in results]
