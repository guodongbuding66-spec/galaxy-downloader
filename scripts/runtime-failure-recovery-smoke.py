"""Real browser fault injection after the initial document has been served.
Only owned loopback resources and controlled text responses are admitted."""
import argparse
import asyncio
import json
import re
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from playwright.async_api import async_playwright, expect

LABELS={'zh':'重新加载页面','zh-tw':'重新載入頁面','en':'Reload page',
        'ja':'ページを再読み込み','es':'Recargar página','ru':'Перезагрузить страницу'}
TARGETS={'optional':r'/assets/runtime-services-[A-Za-z0-9_-]+\.js$',
         'core':r'/assets/unified-downloader-lower-sections-[A-Za-z0-9_-]+\.js$'}
FIXTURE='https://example.invalid/runtime-recovery-owned'
AFTER_LOCALE=FIXTURE+'-after-locale'
TITLES={FIXTURE:'Owned runtime recovery proof',AFTER_LOCALE:'Owned locale continuity proof'}
LANGUAGE_NAMES={'zh':'简体中文','ru':'Русский'}

async def case(browser,origin,locale,kind,evidence=None):
    theme='dark' if locale in ('ru','zh','ja') else 'light'
    width=320 if kind=='core' else 1366
    ctx=await browser.new_context(viewport={'width':width,'height':844},color_scheme=theme,
                                  reduced_motion='reduce',service_workers='block')
    await ctx.add_init_script("localStorage.setItem('theme',"+json.dumps(theme)+")")
    target=re.compile(TARGETS[kind]); blocked=True
    rejected=[]; docs=[]; calls=[]; errors=[]; denied=[]; console=[]
    async def route(r):
        req=r.request;u=urlsplit(req.url)
        if req.url.startswith(origin+'/'):
            if req.is_navigation_request() and u.path.lstrip('/') in LABELS:docs.append(req.url)
            if target.fullmatch(u.path) and blocked:
                rejected.append(u.path);return await r.abort('failed')
            source_url=parse_qs(u.query).get('url',[''])[0]
            if u.path=='/api/web-document' and req.method=='GET' and source_url in TITLES:
                calls.append(source_url)
                return await r.fulfill(json={'success':True,'data':{'title':TITLES[source_url],'desc':'Synthetic text only','platform':'generic','url':source_url,'type':'document','images':[]}})
            if req.method=='GET' and not u.path.startswith('/api/') and req.resource_type!='media':return await r.continue_()
        denied.append(req.url);await r.abort()
    await ctx.route('**/*',route)
    page=await ctx.new_page()
    page.on('pageerror',lambda e:errors.append(str(e)))
    page.on('console',lambda m:console.append(m.text[:500]) if m.type=='error' else None)
    name=f'{kind}-{locale}'
    snapshots=[]
    async def shot(stage):
        if evidence:
            path=evidence/f'{name}-{stage}.png';await page.screenshot(path=str(path));snapshots.append(path.name)
    async def user_parse(source_url=FIXTURE):
        inp=page.locator('#url');await expect(inp).to_be_editable(timeout=15000)
        await inp.fill(source_url)
        await page.locator('form button[type=submit]').first.click()
        await expect(page.get_by_role('heading',name=TITLES[source_url],exact=True)).to_be_visible(timeout=20000)
    async def check_recovery():
        fallback=page.locator('[data-core-runtime-recovery]')
        await expect(fallback).to_be_visible(timeout=15000)
        link=fallback.get_by_role('link',name=LABELS[locale],exact=True)
        await expect(link).to_be_visible()
        assert await link.get_attribute('href')==''
        assert parse_qs(urlsplit(await link.evaluate('(a)=>a.href')).query)=={'keep':['Q&A']}
        # The only interactive destination remains a real link even if React
        # navigation is unusable; ensure all 44px & visible center hit.
        geometry=await link.evaluate("""a=>{const b=a.getBoundingClientRect();return {height:b.height,width:b.width,
         visible:b.top>=0&&b.left>=0&&b.right<=innerWidth&&b.bottom<=innerHeight,
         hit:a.contains(document.elementFromPoint(b.x+b.width/2,b.y+b.height/2)),
         color:getComputedStyle(a).color,background:getComputedStyle(a).backgroundColor,
         documentWidth:document.documentElement.scrollWidth,viewport:innerWidth}}""")
        assert geometry['height']>=44 and geometry['width']>=44 and geometry['visible'] and geometry['hit'] and geometry['documentWidth']==geometry['viewport'],geometry
        return link,geometry
    try:
        await page.goto(origin+'/'+locale+'?keep=Q%26A#main-content',wait_until='domcontentloaded')
        # Wait for the actual fault, not a synthetic JS exception; the target
        # must be requested and rejected before anything is counted as passing.
        for _ in range(100):
            if rejected:break
            await page.wait_for_timeout(100)
        assert rejected,(kind,locale,'target was not requested')
        geometry=None
        changed_locale=None
        if kind=='optional':
            await user_parse()
            await page.wait_for_timeout(300)
            await expect(page.get_by_role('heading',name='Owned runtime recovery proof',exact=True)).to_be_visible()
            assert len(calls)==1 and len(docs)==1
            await expect(page.locator('[data-core-runtime-recovery]')).to_have_count(0)
            await shot('continued')
            # An optional module that failed before navigation must remain
            # isolated after an ordinary locale change. Preserve actual focus,
            # avoid a whole-document reload and prove a new parse is still usable.
            changed_locale='ru' if locale=='zh' else 'zh'
            def switch_label(code):
                path=Path(__file__).resolve().parents[1]/'src/lib/i18n/dictionaries'/(code+'.json')
                return json.loads(path.read_text())['page']['switchLanguageLabel']
            old=page.locator('header').get_by_role('button',name=switch_label(locale),exact=True)
            await old.press('Enter')
            await page.get_by_role('menuitemradio',name=LANGUAGE_NAMES[changed_locale],exact=True).press('Enter')
            await expect(page).to_have_url(origin+'/'+changed_locale+'?keep=Q%26A#main-content')
            new=page.locator('header').get_by_role('button',name=switch_label(changed_locale),exact=True)
            await expect(new).to_be_focused(timeout=3000)
            await expect(page.locator('[data-core-runtime-recovery]')).to_have_count(0)
            assert len(docs)==1 and len(rejected)==1 and calls==[FIXTURE]
            await user_parse(AFTER_LOCALE)
            assert calls==[FIXTURE,AFTER_LOCALE] and len(docs)==1
            await shot('locale-continued')
        else:
            link,geometry=await check_recovery()
            assert not calls and len(docs)==1
            await shot('fallback')
            await page.wait_for_timeout(400)
            assert len(docs)==1,'unexpected automatic retry'
            # Native retry while still offline must not create an automatic
            # reload loop, reset the query or offer false enabled form actions.
            async with page.expect_navigation(wait_until='commit') as nav:
                await link.click()
            assert (await nav.value).ok
            link,_=await check_recovery()
            await page.wait_for_timeout(250)
            assert len(docs)==2 and not calls and len(rejected)>=2
            blocked=False
            async with page.expect_navigation(wait_until='commit') as nav:
                await link.click()
            assert (await nav.value).ok
            assert parse_qs(urlsplit(page.url).query)=={'keep':['Q&A']}
            await user_parse()
            await expect(page.locator('[data-core-runtime-recovery]')).to_have_count(0)
            assert len(docs)==3 and len(calls)==1
            await shot('restored')
        assert not errors,errors
        result={'case':name,'result':'pass','viewport':width,'theme':theme,'faults':rejected,
                'documentRequests':docs,'parseCalls':calls,'uncaughtPageErrors':errors,'consoleErrors':console,
                'blockedNonFixture':denied,'recoveryGeometry':geometry,'changedLocale':changed_locale,'screens':snapshots}
        print(json.dumps(result,ensure_ascii=False),flush=True)
        return result
    except BaseException as error:
        if evidence:
            await shot('red')
            try:
                dom=await page.evaluate("""()=>({nodes:document.body?.childElementCount||0,
                    text:document.body?.innerText?.slice(0,500),color:getComputedStyle(document.body).backgroundColor})""")
            except Exception:dom=None
            result={'case':name,'result':'fail','error':str(error),'dom':dom,'faults':rejected,'documentRequests':docs,
                    'parseCalls':calls,'uncaughtPageErrors':errors,'consoleErrors':console,'screens':snapshots}
            (evidence/f'{name}-red.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
        raise
    finally:await ctx.close()

async def smoke(browser,origin,evidence=None,only=None):
    cases=[('zh','optional'),('ru','optional')]+[(l,'core') for l in LABELS]
    if only:cases=[c for c in cases if f'{c[1]}-{c[0]}'==only]
    assert cases
    rows=[]
    for l,k in cases:rows.append(await case(browser,origin,l,k,evidence))
    if evidence:(evidence/'report.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2))
    return rows

async def main(a):
    if a.evidence:a.evidence.mkdir(parents=True,exist_ok=False)
    async with async_playwright() as p:
        opts={'executable_path':a.chromium} if a.chromium else {}
        browser=await p.chromium.launch(**opts,args=['--disable-dev-shm-usage','--no-sandbox'])
        try:await smoke(browser,a.origin,a.evidence,a.only)
        finally:await browser.close()

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--origin',required=True);p.add_argument('--chromium')
    p.add_argument('--evidence',type=Path);p.add_argument('--only')
    a=p.parse_args();u=urlsplit(a.origin)
    if u.scheme!='http' or u.hostname not in ('127.0.0.1','localhost','::1') or u.username or u.password or u.path not in ('','/') or u.query or u.fragment:p.error('loopback origin required')
    a.origin=a.origin.rstrip('/');asyncio.run(main(a))
