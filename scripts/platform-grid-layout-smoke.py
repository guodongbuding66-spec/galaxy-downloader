"""Real Chromium regression for the shared supported-platform catalog.

Run against a built site on a loopback server. Install Python Playwright and
Chromium first, for example:
    python scripts/platform-grid-layout-smoke.py --origin http://127.0.0.1:8787
Every external request and media/API request is blocked; no parse/download runs.
"""
import argparse
import asyncio
import json
from pathlib import Path
from urllib.parse import urlsplit

from playwright.async_api import async_playwright


ROOT = Path(__file__).resolve().parents[1]
LOCALES = ("zh", "zh-tw", "en", "ja", "es", "ru")
# Effective viewport widths include desktop 80%, 125%, 150%, 200% zoom equivalents,
# plus mobile, tablet and both sides of the desktop fixed-rail breakpoint.
VIEWPORTS = (320, 360, 390, 768, 960, 1024, 1279, 1280, 1536, 1920, 2048, 2400)
GRID = "[data-platform-support-grid]"
ITEM = "[data-platform-support-item]"
MEASURE = """grid => {
    const bounds = el => el.getBoundingClientRect();
    const within = (a,b) => a.left >= b.left-.75 && a.right <= b.right+.75
        && a.top >= b.top-.75 && a.bottom <= b.bottom+.75;
    const overlap = (a,b) => Math.min(a.right,b.right)-Math.max(a.left,b.left) > .75
        && Math.min(a.bottom,b.bottom)-Math.max(a.top,b.top) > .75;
    const g = bounds(grid);
    const items = [...grid.querySelectorAll('[data-platform-support-item]')];
    const issues = [];
    const rows = [];
    const names = {};
    const rects = [];
    if (grid.scrollWidth > grid.clientWidth + 1) issues.push('grid horizontal overflow');
    for (let i=0; i<items.length; i++) {
        const item = items[i], tile = bounds(item);
        const icon = item.querySelector('[data-platform-support-icon]');
        const name = item.querySelector('[data-platform-support-name]');
        const key = item.dataset.platformSupportItem;
        const ir=bounds(icon), nr=bounds(name);
        const range=document.createRange(); range.selectNodeContents(name);
        const textRects=[...range.getClientRects()];
        names[key]=name.textContent.trim();
        if (!within(tile,g)) issues.push(key+': tile outside grid');
        if (!within(ir,tile)) issues.push(key+': icon outside tile');
        if (!within(nr,tile)) issues.push(key+': label outside tile');
        if (Math.abs((ir.left+ir.right-tile.left-tile.right)/2) > .75)
            issues.push(key+': icon not centred');
        if (nr.width < 8 || nr.height < 10 || !textRects.length ||
            textRects.some(rect=>!within(rect,tile)))
            issues.push(key+': cropped label');
        if (overlap(ir,nr)) issues.push(key+': label / icon overlap');
        const status=item.querySelector('[data-platform-directory-status]');
        if (!status) issues.push(key+': missing verification state');
        else {
            const sr=bounds(status);
            if (!within(sr,tile) || overlap(sr,nr) || overlap(sr,ir) || status.scrollWidth > status.clientWidth+1)
                issues.push(key+': verification state overflow/overlap');
            const statusRange=document.createRange();statusRange.selectNodeContents(status);
            if ([...statusRange.getClientRects()].some(rect=>!within(rect,tile)))
                issues.push(key+': clipped verification text');
        }
        if (['Instagram','Dailymotion','Streamable','SoundCloud'].includes(names[key])
            && tile.width >= 5.5*parseFloat(getComputedStyle(document.documentElement).fontSize)-.75 && textRects.length > 1)
            issues.push(key+': brand name unexpectedly split');
        if (item.scrollWidth > item.clientWidth+1 || name.scrollWidth > name.clientWidth+1)
            issues.push(key+': horizontal overflow');
        if (item.getAttribute('title')!==names[key]
            || icon.getAttribute('aria-hidden')!=='true' || item.tabIndex>=0)
            issues.push(key+': catalog semantics');
        for (const prev of rects) if (overlap(prev.rect,tile))
            issues.push(prev.key+'/'+key+': overlapping tiles');
        rects.push({key,rect:tile});
        rows.push(Math.round(tile.top));
    }
    return { issues, names, itemCount: items.length, gridWidth:g.width,
             columns:getComputedStyle(grid).gridTemplateColumns,
             rows:new Set(rows).size, minTileWidth: Math.min(...rects.map(r=>r.rect.width)),
             maxTileHeight: Math.max(...rects.map(r=>r.rect.height)),
             docOverflow:document.documentElement.scrollWidth-document.documentElement.clientWidth };
}"""


async def check_locale(browser, origin, locale, screenshots, sem):
    async with sem:
        context = await browser.new_context(
            viewport={"width": 1920, "height": 1080}, service_workers="block", color_scheme="light"
        )
        # The application defaults to dark, irrespective of the device.
        # Choose its actual system-theme preference for this clean test profile
        # so both browser-emulated light and dark are exercised, not dark twice.
        await context.add_init_script("localStorage.setItem('theme', 'system')")
        async def route(request):
            url = urlsplit(request.request.url)
            if (not request.request.url.startswith(origin + "/")
                or url.path.startswith("/api/") or request.request.resource_type == "media"):
                await request.abort()
            else:
                await request.continue_()
        await context.route("**/*", route)
        page = await context.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        support = json.loads((ROOT / "src/lib/i18n/dictionaries" / (locale + ".json")).read_text(encoding="utf-8"))
        expected = support["guide"]["platformSupport"]
        try:
            nav = await page.goto(origin + "/" + locale, wait_until="domcontentloaded")
            assert nav.status == 200, (locale, nav.status)
            await page.wait_for_function("document.querySelector('#url') && !document.querySelector('#url').disabled", timeout=45000)
            await page.wait_for_function("document.documentElement.classList.contains('light')")
            grid = page.locator(GRID)
            workspace = page.locator("[data-platform-directory-workspace]")
            opener = page.locator("[data-platform-directory-open]")
            closer = page.locator("[data-platform-directory-close]")
            await opener.focus()
            await opener.press("Enter")
            await grid.wait_for(state="visible")
            assert await workspace.is_visible() and await opener.get_attribute("aria-expanded")=="true", locale
            assert await grid.get_attribute("role") == "list"
            assert await grid.get_by_role("listitem").count() == 33
            # Force a classic reserved scrollbar gutter in an otherwise
            # potentially overlay-scrollbar cloud browser.
            # The directory now uses the sole document scroll surface, so
            # reserve its classic scrollbar gutter instead of an inner rail.
            await page.add_style_tag(content="html{scrollbar-gutter:stable} html::-webkit-scrollbar{width:16px}")
            records = []

            async def measure(width, mode):
                await page.set_viewport_size({"width": width, "height": 900 if width >= 768 else 844})
                await page.evaluate("document.fonts.ready")
                # CSS grid can reflow on resize; measure on its next layout frame.
                await page.evaluate("new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))")
                result = await grid.evaluate(MEASURE)
                assert not result["issues"], (locale, width, mode, result["issues"])
                assert result["itemCount"] == 33 and len(result["names"]) == 33
                assert all(name == expected[key]["name"] for key, name in result["names"].items()), result
                assert result["docOverflow"] <= 1, (locale, width, mode, result["docOverflow"])
                record = {"locale":locale,"width":width,"mode":mode,
                    **{k:v for k,v in result.items() if k not in ("issues","names")}}
                records.append(record)
                print(json.dumps(record,ensure_ascii=False),flush=True)
                if screenshots and locale == "zh" and width in (320,1280,1920) and mode == "normal":
                    await grid.locator(ITEM).last.scroll_into_view_if_needed()
                    await grid.locator(ITEM).first.scroll_into_view_if_needed()
                    await page.wait_for_function("""() => [...document.querySelectorAll('[data-platform-support-icon] img')]
                        .filter(i=>i.getBoundingClientRect().width>0).every(i=>i.complete&&i.naturalWidth>0)""", timeout=15000)
                    await grid.screenshot(path=str(screenshots / f"platform-grid-{locale}-{width}.png"))
                    if width==1920:
                        await grid.locator("xpath=../..").screenshot(path=str(screenshots / "after-card.png"))
                        await page.screenshot(path=str(screenshots / "after-page.png"))

            for width in VIEWPORTS:
                await measure(width,"normal")
            # Also exercise user font enlargement without disturbing media.
            if locale in ("zh","ru"):
                for percent in (125,200):
                    await page.evaluate("(percent)=>document.documentElement.style.fontSize=percent+'%'",percent)
                    await measure(1920,f"text-{percent}%")
                await page.evaluate("document.documentElement.style.removeProperty('font-size')")
                await page.emulate_media(color_scheme="dark")
                await page.wait_for_function("document.documentElement.classList.contains('dark')")
                await measure(1280,"dark")
            # All original platform names stay reachable by normal scrolling;
            # keyboard toggles the actual guide (the catalog itself is static).
            await closer.focus()
            await closer.press("Enter")
            assert not await workspace.is_visible() and await opener.get_attribute("aria-expanded")=="false"
            assert await opener.evaluate("e=>document.activeElement===e")
            await opener.press("Enter")
            await grid.wait_for(state="visible")
            assert not errors, (locale, errors)
            print(json.dumps({"locale":locale,"allStatesPassed":len(records),"pageErrors":errors}),flush=True)
        finally:
            await context.close()


async def smoke(origin, chromium, screenshots):
    async with async_playwright() as playwright:
        launch = {"args": ["--disable-dev-shm-usage","--disable-features=OverlayScrollbar"]}
        if chromium:
            launch["executable_path"] = chromium
        browser = await playwright.chromium.launch(**launch)
        try:
            sem = asyncio.Semaphore(2)
            await asyncio.gather(*(check_locale(browser,origin,locale,screenshots,sem) for locale in LOCALES))
        finally:
            await browser.close()


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--origin",required=True)
    parser.add_argument("--chromium")
    parser.add_argument("--screenshots",type=Path)
    args=parser.parse_args()
    parsed=urlsplit(args.origin)
    if (parsed.scheme not in ("http","https") or parsed.hostname not in ("127.0.0.1","localhost","::1")
        or parsed.username or parsed.password or parsed.path not in ("","/") or parsed.query or parsed.fragment):
        parser.error("A loopback origin only is required; never use a production host")
    if args.screenshots:
        args.screenshots.mkdir(parents=True,exist_ok=True)
    asyncio.run(smoke(args.origin.rstrip("/"),args.chromium,args.screenshots))
