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
from urllib.parse import urlsplit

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
                        await response_pending.wait()
                        await request.fulfill(json={
                            "success": True,
                            "data": {
                                "title": "Cold hydration test article",
                                "desc": "Synthetic text only",
                                "platform": "generic",
                                "url": "https://example.invalid/qa",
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
                    submit = form.locator("button[type=submit]")
                    await submit.click(timeout=15000)
                    await url.fill("https://example.invalid/next")
                    response_pending.set()
                    await page.wait_for_function(
                        "localStorage.getItem('download-history')?.includes('Cold hydration test article')",
                        timeout=15000,
                    )
                    assert await url.input_value() == "https://example.invalid/next"
                    assert len(media_calls) == 1, media_calls
                    assert not page_errors, page_errors
                    print(json.dumps({"width": width, "height": height, "cold": "blocked until ready",
                                      "parseRequests": len(media_calls), "nextDraft": "preserved",
                                      "pageErrors": page_errors}), flush=True)
                finally:
                    release_scripts.set()
                    response_pending.set()
                    await context.close()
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
