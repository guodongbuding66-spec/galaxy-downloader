"""Regression: a cold SSR form must not accept inputs that hydration can erase.

Run against a local production build served by Wrangler:
    python scripts/web-hydration-smoke.py --origin http://127.0.0.1:8787
Install Python Playwright and Chromium in the test environment first; optionally
pass --chromium /absolute/path. Only loopback GETs and synthetic text fixtures
are used. No real parser request, network media, or external request is needed.
"""
import argparse
import asyncio
import json
import re
from urllib.parse import parse_qs, urlsplit
from importlib import import_module

from playwright.async_api import async_playwright


async def smoke(origin, chromium):
    async with async_playwright() as playwright:
        launch = {"args": ["--disable-dev-shm-usage"]}
        if chromium:
            launch["executable_path"] = chromium
        browser = await playwright.chromium.launch(**launch)
        try:
            for width, height in [(390, 844), (1280, 800)]:
                context = await browser.new_context(
                    viewport={"width": width, "height": height}, service_workers="block"
                )
                release_scripts = asyncio.Event()
                response_pending = asyncio.Event()
                request_started = asyncio.Event()
                media_calls = []
                page_errors = []

                async def route(request):
                    url = urlsplit(request.request.url)
                    if not request.request.url.startswith(origin + "/"):
                        await request.abort()
                    elif url.path.startswith("/assets/") and url.path.endswith(".js"):
                        await release_scripts.wait()
                        await request.continue_()
                    elif url.path == "/api/web-document":
                        media_calls.append(url.query)
                        source_url = parse_qs(url.query)["url"][0]
                        first = len(media_calls) == 1
                        if first:
                            request_started.set()
                            await response_pending.wait()
                        await request.fulfill(json={
                            "success": True,
                            "data": {
                                "title": "Cold hydration test article" if first else "Next draft test article",
                                "desc": "Synthetic text only",
                                "platform": "generic",
                                "url": source_url,
                                "type": "document",
                                "images": [],
                            },
                        })
                    elif url.path.startswith("/api/") or request.request.resource_type == "media":
                        await request.abort()
                    else:
                        await request.continue_()

                await context.route("**/*", route)
                page = await context.new_page()
                page.on("pageerror", lambda error: page_errors.append(str(error)))
                try:
                    await page.goto(origin + "/en?keep=Q%26A#main-content", wait_until="commit")
                    url = page.locator("#url")
                    await url.wait_for()
                    form = page.locator("form").filter(has=url)
                    assert not await url.is_enabled(), "Cold server-rendered field must not accept input"
                    assert await form.get_attribute("aria-busy") == "true"
                    assert await form.get_by_role("button", name="Preparing input…").is_visible()
                    recovery = page.locator("[data-input-recovery]")
                    assert await recovery.is_visible(), "SSR recovery notice is missing while chunks are held"
                    recovery_link = recovery.get_by_role("link", name="Reload page", exact=True)
                    assert await recovery_link.get_attribute("href") == ""
                    assert parse_qs(urlsplit(await recovery_link.evaluate("(a) => a.href")).query) == {"keep": ["Q&A"]}
                    for button in await form.get_by_role("button").all():
                        assert not await button.is_enabled(), "Pre-hydration form control is enabled"
                    # Start typing exactly once while scripts are held. Playwright waits for
                    # readiness, just like a user sees the explicit preparation state.
                    fill = asyncio.create_task(url.fill("https://example.invalid/qa", timeout=25000))
                    await page.wait_for_timeout(1200)
                    assert not fill.done(), "Input accepted before React was ready"
                    release_scripts.set()
                    await fill
                    assert await form.get_attribute("aria-busy") == "false"
                    assert not await recovery.is_visible(), "Hydration recovery notice persisted after readiness"
                    submit = form.locator("button[type=submit]")
                    await submit.click(timeout=15000)
                    await asyncio.wait_for(request_started.wait(), timeout=15)
                    if width == 390:
                        await form.get_by_role("button", name="Clear link", exact=True).click()
                    await url.fill("https://example.invalid/next")
                    response_pending.set()
                    # Cooldown may still apply; only the new request may publish.
                    await submit.click(timeout=15000)
                    await page.wait_for_function(
                        "localStorage.getItem('download-history')?.includes('Next draft test article')",
                        timeout=15000,
                    )
                    assert not await page.evaluate("Boolean(localStorage.getItem('download-history')?.includes('Cold hydration test article'))")
                    assert await page.get_by_text("Cold hydration test article", exact=True).count() == 0
                    await page.get_by_role("heading", name="Next draft test article", exact=True).wait_for(timeout=15000)
                    await url.fill("https://example.invalid/third-draft")
                    await page.get_by_role("heading", name="Next draft test article", exact=True).wait_for(state="detached", timeout=5000)
                    assert await url.input_value() == "https://example.invalid/third-draft"
                    assert len(media_calls) == 2, media_calls
                    assert not page_errors, page_errors
                    print(json.dumps({"width": width, "height": height, "cold": "blocked until ready",
                                      "parseRequests": len(media_calls), "nextDraft": "parsed", "staleResult": "discarded",
                                      "pageErrors": page_errors}), flush=True)
                finally:
                    release_scripts.set()
                    response_pending.set()
                    await context.close()
            # A real browser must offer native recovery even when the core
            # boot module fails outright, not just while scripts are delayed.
            # This runs six actual localized SSR pages; one failed essential
            # module is enough to leave React unable to attach its handlers.
            recovery_labels = {
                "zh": "重新加载页面", "zh-tw": "重新載入頁面", "en": "Reload page",
                "ja": "ページを再読み込み", "es": "Recargar página", "ru": "Перезагрузить страницу",
            }
            for locale, label in recovery_labels.items():
                context = await browser.new_context(
                    viewport={"width": 390, "height": 844}, service_workers="block"
                )
                # A hash is included deliberately: a valid recovery must
                # perform a full document request rather than anchor scrolling.
                source = origin + f"/{locale}?keep=Q%26A#main-content"
                initial = await context.request.get(source)
                assert initial.ok, (locale, initial.status)
                html = await initial.text()
                entry = re.search(r'id="_R_">import\("([^"]+)"\)', html)
                assert entry, "Production client bootstrap module was not found"
                critical_path = entry.group(1)
                block = True
                rejected = []
                document_requests = []
                page_errors = []

                async def broken_route(request):
                    url = urlsplit(request.request.url)
                    if request.request.is_navigation_request() and url.path == f"/{locale}":
                        document_requests.append(request.request.url)
                    if not request.request.url.startswith(origin + "/"):
                        await request.abort()
                    elif url.path == critical_path and block:
                        rejected.append(url.path)
                        await request.abort("failed")
                    elif url.path.startswith("/api/") or request.request.resource_type == "media":
                        await request.abort()
                    else:
                        await request.continue_()

                await context.route("**/*", broken_route)
                page = await context.new_page()
                page.on("pageerror", lambda error: page_errors.append(str(error)))
                try:
                    await page.goto(source, wait_until="domcontentloaded")
                    url = page.locator("#url")
                    await url.wait_for(timeout=15000)
                    recovery = page.locator("[data-input-recovery]")
                    link = recovery.get_by_role("link", name=label, exact=True)
                    await link.wait_for(timeout=15000)
                    assert rejected, "The critical client module was not actually failed"
                    assert not await url.is_enabled()
                    assert await page.locator("form").filter(has=url).get_attribute("aria-busy") == "true"
                    assert await link.get_attribute("href") == ""
                    assert parse_qs(urlsplit(await link.evaluate("(a) => a.href")).query) == {"keep": ["Q&A"]}
                    assert len(document_requests) == 1, document_requests
                    # Keep one module broken across the first native retry on
                    # all locales. The browser may have SSR HTML cached without
                    # this query; the link must use the actual browser URL.
                    async with page.expect_navigation(wait_until="commit") as navigation:
                        await link.click()
                    response = await navigation.value
                    assert response is not None and response.ok, "Recovery did not fetch a new document"
                    assert len(document_requests) == 2, document_requests
                    assert parse_qs(urlsplit(page.url).query) == {"keep": ["Q&A"]}
                    await link.wait_for(timeout=15000)
                    assert not await url.is_enabled()
                    assert await link.get_attribute("href") == ""
                    assert parse_qs(urlsplit(await link.evaluate("(a) => a.href")).query) == {"keep": ["Q&A"]}
                    if locale == "zh":
                        # Recover without touching the local engine: the same
                        # native link loads a new document and real React input.
                        block = False
                        page_errors.clear()
                        async with page.expect_navigation(wait_until="commit") as navigation:
                            await link.click()
                        response = await navigation.value
                        assert response is not None and response.ok
                        assert len(document_requests) == 3, document_requests
                        assert parse_qs(urlsplit(page.url).query) == {"keep": ["Q&A"]}
                        await page.wait_for_function(
                            "document.querySelector('#url') && !document.querySelector('#url').disabled",
                            timeout=30000,
                        )
                        assert not await recovery.is_visible()
                        await url.fill("https://example.invalid/recovered")
                        assert await url.input_value() == "https://example.invalid/recovered"
                        assert not page_errors, page_errors
                    print(json.dumps({"locale": locale, "criticalChunk": "failed", "nativeRetry": "verified",
                                      "inputKeptDisabled": True, "restoredChinesePage": locale == "zh"}), flush=True)
                finally:
                    await context.close()
            await import_module('runtime-failure-recovery-smoke').smoke(browser, origin)
        finally:
            await browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--origin", required=True)
    parser.add_argument("--chromium")
    args = parser.parse_args()
    parsed = urlsplit(args.origin)
    if (
        parsed.scheme not in ("http", "https")
        or parsed.hostname not in ("127.0.0.1", "localhost", "::1")
        or parsed.username or parsed.password
        or parsed.path not in ("", "/") or parsed.query or parsed.fragment
    ):
        parser.error("A loopback origin only is required; never use a production host")
    asyncio.run(smoke(args.origin.rstrip("/"), args.chromium))
