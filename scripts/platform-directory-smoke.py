"""Real loopback Chromium check for the searchable platform directory.

Run after a production build, with Python Playwright and Chromium installed:
    python scripts/platform-directory-smoke.py --origin http://127.0.0.1:8787
All external requests and parser/download requests are blocked. The search
must run only against its lazily loaded static index, never an upstream URL.
"""
import argparse
import asyncio
import json
from pathlib import Path
from urllib.parse import urlsplit

from playwright.async_api import async_playwright

LOCALES = ("zh", "zh-tw", "en", "ja", "es", "ru")
COPY = {
    "zh": ("文件已验","仅验解析","尝试 / 未验","仅缩略图"),
    "zh-tw": ("檔案已驗","僅驗解析","嘗試 / 未驗","僅縮圖"),
    "en": ("File verified","Parse only","Try / unverified","Thumbnail only"),
    "ja": ("保存確認済","解析のみ","試行・未検証","サムネイルのみ"),
    "es": ("Archivo verificado","Solo análisis","Prueba / sin verificar","Solo miniatura"),
    "ru": ("Файл проверен","Только разбор","Проба / не проверено","Только миниатюра"),
}
PARSER_PATHS = ("/api/web-document","/api/parse","/api/local-parse","/api/download",
                "/api/proxy-image","/api/proxy-media","/api/vimeo-native")
MEASURE = """root=>{
    const rb=root.getBoundingClientRect();
    const within=(b)=>b.left>=rb.left-.75 && b.right<=rb.right+.75;
    const bad=[];
    for (const el of root.querySelectorAll('input,select,button,[data-platform-directory-entry],[data-platform-directory-entry-name],[data-platform-directory-status],[data-platform-directory-source]')) {
        const b=el.getBoundingClientRect(), style=getComputedStyle(el);
        if (style.display==='none'||!b.width) continue;
        if (!within(b) || el.scrollWidth>el.clientWidth+1 && !['INPUT','SELECT'].includes(el.tagName)) bad.push(el.tagName+':'+el.innerText.slice(0,60))
        if (el.tagName!=='SELECT'&&el.tagName!=='INPUT'){
            const range=document.createRange();range.selectNodeContents(el);
            if([...range.getClientRects()].some(r=>r.width>0&&!within(r)))bad.push('text: '+el.innerText.slice(0,60));
        }
    }
    return {bad,overflow:root.scrollWidth-root.clientWidth,documentOverflow:document.documentElement.scrollWidth-document.documentElement.clientWidth};
}"""

async def smoke_locale(browser, origin, locale, sem, screenshots):
    async with sem:
        width,height=(390,844) if locale in ("en","ja","ru") else (1280,900)
        context=await browser.new_context(viewport={"width":width,"height":height},service_workers="block",color_scheme="light")
        await context.add_init_script("localStorage.setItem('theme','system')")
        pages=[]; parse_calls=[]; index_calls=[]; page_errors=[]
        hold=asyncio.Event()
        # Cold SSR is deliberately held until controls and the common grid are checked.
        async def route(request):
            url=urlsplit(request.request.url)
            if any(url.path.startswith(path) for path in PARSER_PATHS):
                parse_calls.append(url.path)
                await request.abort()
            elif not request.request.url.startswith(origin+"/") or url.path.startswith("/api/") or request.request.resource_type=="media":
                await request.abort()
            elif url.path.startswith("/assets/") and url.path.endswith(".js"):
                if "platform-extractor-catalog" in url.path:index_calls.append(url.path)
                await hold.wait()
                await request.continue_()
            else:
                await request.continue_()
        await context.route("**/*",route)
        p=await context.new_page()
        p.on("pageerror",lambda error:page_errors.append(str(error)))
        try:
            await p.goto(origin+"/"+locale,wait_until="commit")
            root=p.locator("[data-platform-directory]")
            grid=root.locator("[data-platform-support-grid]")
            summary=p.locator("[data-downloader-helper] > summary")
            opener=p.locator("[data-platform-directory-open]")
            workspace=p.locator("[data-platform-directory-workspace]")
            await summary.wait_for()
            details=summary.locator("xpath=..")
            search=root.locator("[data-platform-directory-search]")
            toggle=root.locator("[data-platform-directory-toggle]")
            assert await grid.locator("[data-platform-support-item]").count()==33,locale
            assert not await search.is_enabled() and not await toggle.is_enabled() and not await opener.is_enabled(),(locale,"cold directory controls must be disabled")
            assert not await workspace.is_visible()
            assert await summary.get_attribute("aria-disabled")=="true"
            assert await details.get_attribute("aria-busy")=="true"
            assert await summary.evaluate("(s)=>s.inert")
            cold_description=await summary.locator("[data-helper-description]").inner_text()
            assert cold_description and await p.locator("[data-input-recovery] a").is_visible()
            # Real mouse click (not locator actionability or a synthetic JS click)
            # and keyboard activation must be honestly unavailable on cold SSR.
            await summary.scroll_into_view_if_needed()
            box=await summary.bounding_box()
            assert box and 0<=box["x"]+box["width"]/2<=width and 0<=box["y"]+box["height"]/2<=p.viewport_size["height"]
            await p.mouse.click(box["x"]+box["width"]/2,box["y"]+box["height"]/2)
            assert await details.get_attribute("open") is None,(locale,"cold mouse wrongly opened")
            await summary.evaluate("(s)=>s.focus()")
            assert not await summary.evaluate("(s)=>document.activeElement===s")
            await p.keyboard.press("Enter")
            assert await details.get_attribute("open") is None,(locale,"cold keyboard wrongly opened")
            # The new independent shortcut is also cold-disabled; preserve
            # the original helper's inert mouse/keyboard gate above.
            await opener.scroll_into_view_if_needed()
            box=await opener.bounding_box()
            assert box and 0<=box["x"]+box["width"]/2<=width and 0<=box["y"]+box["height"]/2<=p.viewport_size["height"]
            await p.mouse.click(box["x"]+box["width"]/2,box["y"]+box["height"]/2)
            await opener.evaluate("(b)=>b.focus()")
            assert not await opener.evaluate("(b)=>document.activeElement===b")
            await p.keyboard.press("Enter")
            assert not await workspace.is_visible()
            assert not index_calls,(locale,"eager index",index_calls)
            hold.set()
            await p.wait_for_function("""()=>{
                const s=document.querySelector('[data-downloader-helper]>summary'), input=document.querySelector('[data-platform-directory-search]');
                const opener=document.querySelector('[data-platform-directory-open]');
                return s && !s.inert && !s.hasAttribute('aria-disabled') && input && !input.disabled && opener && !opener.disabled
            }""",timeout=45000)
            assert await details.get_attribute("open") is None
            assert await summary.locator("[data-helper-description]").inner_text()!=cold_description
            assert await details.get_attribute("aria-busy")=="false"
            # Exactly one normal activation after readiness must open the guide.
            # No retry/reopen branch can hide a hydration lost-click regression.
            if width>=1280:await summary.click()
            else:await summary.press("Enter")
            assert await details.get_attribute("open") is not None,(locale,"first helper activation after ready failed")
            assert not await workspace.is_visible()
            if width>=1280:await opener.click()
            else:await opener.press("Enter")
            await workspace.wait_for(state="visible")
            assert await opener.get_attribute("aria-expanded")=="true"
            assert await p.locator("#platform-directory-heading").evaluate("e=>document.activeElement===e")
            await grid.wait_for(state="visible")
            assert await search.is_enabled()
            assert await grid.locator("[data-platform-support-item]").count()==33
            assert not index_calls,(locale,"index loaded before browse",index_calls)
            # Distinguish status of a known exact file, parse-only entry, and attempt-only entry.
            for key,status,label in [
                ("pinterest","downloadVerified",COPY[locale][0]),("odysee","parseVerified",COPY[locale][1]),
                ("youtube","attemptOnly",COPY[locale][2])]:
                mark=grid.locator(f'[data-platform-support-item="{key}"] [data-platform-directory-status]')
                assert await mark.get_attribute("data-platform-directory-status")==status
                assert label in (await mark.inner_text()),(locale,key,await mark.inner_text())
            await search.focus()
            await search.press("Tab")
            assert await toggle.evaluate("(b)=>document.activeElement===b")
            await toggle.press("Enter")
            await root.locator("[data-platform-directory-source]").wait_for(timeout=30000)
            assert len(index_calls)==1,(locale,"static index was not lazy loaded exactly once",index_calls)
            source=await root.locator("[data-platform-directory-source]").inner_text()
            for token in ("2026.08.19","929","1121","98"):assert token in source,(locale,source)
            results=root.locator("[data-platform-directory-results]")
            rows=results.locator("[data-platform-directory-entry]")
            assert await rows.count()==12,(locale,await rows.count())
            assert not await grid.count(),(locale,"duplicate full icon grid in browse mode")
            async def first_result(query,expected,status,scope=None):
                await search.fill(query)
                row=rows.first
                await p.wait_for_function("""expected=>document.querySelector('[data-platform-directory-entry]')?.getAttribute('data-platform-directory-entry')===expected""",arg=expected,timeout=15000)
                assert await search.input_value()==query
                mark=row.locator("[data-platform-directory-status]")
                assert await mark.get_attribute("data-platform-directory-status")==status
                if scope:assert scope in (await mark.inner_text()),(locale,await mark.inner_text())
                return await row.inner_text()
            await first_result("https://www.pinterest.com/pin/142567144449130105/","pinterest","downloadVerified")
            await first_result("RedNote","xiaohongshu","downloadVerified")
            await first_result("Bluesky","bluesky","downloadVerified",COPY[locale][3])
            await first_result("https://images.nasa.gov/details/GSFC_20171208_Archive_e001788","nasa-image-library","downloadVerified")
            await first_result("https://www.loc.gov/item/2004664519/","library-of-congress","downloadVerified")
            await first_result("https://www.clevelandart.org/art/1974.1","cleveland-museum-of-art","downloadVerified")
            await first_result("TED","extractor:ted","attemptOnly")
            # Clear with a keyboard-accessible button. All 39 curated entries
            # and the extended index are searchable but only 12 DOM rows render.
            reset=root.locator("[data-platform-directory-reset]")
            await reset.press("Enter")
            assert await search.input_value()==""
            await p.wait_for_function("document.querySelectorAll('[data-platform-directory-entry]').length===12")
            category=root.locator("[data-platform-directory-category]")
            status=root.locator("[data-platform-directory-filter-status]")
            await category.select_option("education")
            await status.select_option("attemptOnly")
            await p.wait_for_function("""()=>document.querySelectorAll('[data-platform-directory-entry]').length===12 &&
                [...document.querySelectorAll('[data-platform-directory-results] [data-platform-directory-status]')].every(x=>x.dataset.platformDirectoryStatus==='attemptOnly')""")
            first_pages=await rows.evaluate_all("els=>els.map(x=>x.dataset.platformDirectoryEntry)")
            next_page=root.locator("[data-platform-directory-next]")
            previous_page=root.locator("[data-platform-directory-previous]")
            await next_page.press("Enter")
            second_pages=await rows.evaluate_all("els=>els.map(x=>x.dataset.platformDirectoryEntry)")
            assert len(second_pages)==12 and set(first_pages).isdisjoint(second_pages),(locale,first_pages,second_pages)
            assert await root.locator("[data-platform-directory-count]").evaluate("(e)=>document.activeElement===e")
            await previous_page.press("Enter")
            assert await rows.evaluate_all("els=>els.map(x=>x.dataset.platformDirectoryEntry)")==first_pages
            # Geometry of filters and list, including effective browser-zoom widths.
            for width in (320,390,1279,1280,2048,2400):
                await p.set_viewport_size({"width":width,"height":900})
                await p.evaluate("new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))")
                measured=await root.evaluate(MEASURE)
                assert measured["bad"]==[] and measured["overflow"]<=1 and measured["documentOverflow"]<=1,(locale,width,measured)
                pages.append(width)
                if screenshots and locale=="zh" and width in (320,2048):
                    await root.locator("[data-platform-directory-search]").scroll_into_view_if_needed()
                    await p.screenshot(path=str(screenshots/f"platform-directory-{locale}-{width}.png"))
            await reset.press("Enter")
            await search.fill("unlisted-catalog-zzzz-qa-no-match")
            await root.locator("[data-platform-directory-empty]").wait_for()
            assert await rows.count()==0,locale
            await reset.press("Enter")
            await p.wait_for_function("document.querySelectorAll('[data-platform-directory-entry]').length===12")
            await toggle.press("Enter")
            assert await grid.locator("[data-platform-support-item]").count()==33
            assert await search.input_value()==""
            assert len(index_calls)==1 and not parse_calls and not page_errors,(locale,index_calls,parse_calls,page_errors)
            print(json.dumps({"locale":locale,"widths":pages,"featured":33,"initialPageRows":12,
                "indexRequests":len(index_calls),"parseRequests":len(parse_calls),"pageErrors":page_errors,
                "searchFilterPagination":"passed","coldSsrControls":"disabled","coldGuide":"blocked; visible loading + recovery, first ready activation opened"},ensure_ascii=False),flush=True)
        finally:
            hold.set()
            await context.close()

async def smoke_service_worker(browser,origin):
    """Real clean production SW install must not precache the long-tail chunk."""
    context=await browser.new_context(viewport={"width":1280,"height":900},service_workers="allow")
    index_requests=[];parse_calls=[];page_errors=[]
    def observed(request):
        url=urlsplit(request.url)
        if "platform-extractor-catalog" in url.path:index_requests.append(url.path)
        if any(url.path.startswith(path) for path in PARSER_PATHS):parse_calls.append(url.path)
    context.on("request",observed)
    async def route(request):
        url=urlsplit(request.request.url)
        if (not request.request.url.startswith(origin+"/") or url.path.startswith("/api/")
            or request.request.resource_type=="media"):
            await request.abort()
        else:
            await request.continue_()
    await context.route("**/*",route)
    page=await context.new_page()
    page.on("pageerror",lambda error:page_errors.append(str(error)))
    try:
        await page.goto(origin+"/en",wait_until="domcontentloaded")
        await page.wait_for_function("navigator.serviceWorker?.controller?.state==='activated'",timeout=60000)
        await page.wait_for_function("document.querySelector('[data-platform-directory-search]') && !document.querySelector('[data-platform-directory-search]').disabled",timeout=45000)
        cache_urls=await page.evaluate("""async()=> (await Promise.all((await caches.keys()).map(async name=>
            (await (await caches.open(name)).keys()).map(request=>request.url)))).flat()""")
        assert any("/assets/" in url for url in cache_urls),"real worker did not populate its asset precache"
        assert not any("platform-extractor-catalog" in url for url in cache_urls),cache_urls
        assert not index_requests,("index requested during SW install",index_requests)
        root=page.locator("[data-platform-directory]")
        opener=page.locator("[data-platform-directory-open]")
        await opener.press("Enter")
        await page.locator("[data-platform-directory-workspace]").wait_for(state="visible")
        assert not index_requests,"opening common entries must not load the extended index"
        await root.locator("[data-platform-directory-toggle]").press("Enter")
        await root.locator("[data-platform-directory-source]").wait_for(timeout=30000)
        assert index_requests,"opening directory did not request the static extractor index"
        assert not parse_calls and not page_errors,(parse_calls,page_errors)
        print(json.dumps({"serviceWorker":"active","precacheAssets":len(cache_urls),
            "indexRequestsBeforeOpen":0,"indexRequestsAfterOpen":len(index_requests),
            "parseRequests":0,"pageErrors":page_errors}),flush=True)
    finally:
        await context.close()


async def run(origin,chromium,screenshots,service_worker_only=False):
    async with async_playwright() as w:
        launch={"args":["--disable-dev-shm-usage","--disable-features=OverlayScrollbar"]}
        if chromium:launch["executable_path"]=chromium
        b=await w.chromium.launch(**launch)
        try:
            if not service_worker_only:
                sem=asyncio.Semaphore(2)
                await asyncio.gather(*(smoke_locale(b,origin,locale,sem,screenshots) for locale in LOCALES))
            await smoke_service_worker(b,origin)
        finally:
            await b.close()

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--origin",required=True);parser.add_argument("--chromium");parser.add_argument("--screenshots",type=Path)
    parser.add_argument("--service-worker-only",action="store_true")
    args=parser.parse_args(); u=urlsplit(args.origin)
    if u.scheme not in ("http","https") or u.hostname not in ("localhost","127.0.0.1","::1") or u.username or u.password or u.path not in ("","/") or u.query or u.fragment:
        parser.error("Only a loopback site may be tested; never use a production host")
    if args.screenshots:args.screenshots.mkdir(parents=True,exist_ok=True)
    asyncio.run(run(args.origin.rstrip("/"),args.chromium,args.screenshots,args.service_worker_only))
