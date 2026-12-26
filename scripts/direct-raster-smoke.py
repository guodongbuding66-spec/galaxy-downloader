"""Real Chromium UI regression for direct raster downloads and ZIP bytes.

Run a production build on a loopback address, then:
    python scripts/direct-raster-smoke.py --origin http://127.0.0.1:8787
Only synthetic raster files and local application assets are used. No external
site/media request is made. Python Playwright + Chromium are the existing QA
dependencies; the test does not require Pillow or a real installed Local Engine.
"""
import argparse
import asyncio
import base64
import hashlib
import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
import zipfile

from playwright.async_api import async_playwright

# Locally created synthetic 12x12 two-frame animated WebP and static AVIF.
FIXTURES = {
    "webp": (
        "UklGRogAAABXRUJQVlA4WAoAAAACAAAACwAACwAAQU5JTQYAAAAAAAAAAABBTk1GKgAAAAAAAAAAAAsAAAsAAFAAAAJWUDhMEQAAAC8LwAIAB1CYghem/4GI6H8AAEFOTUYqAAAAAAAAAAAACwAACwAAeAAAAFZQOEwRAAAALwvAAgAHUKDCFLr/gYjofwAA",
        "afd8dd0267bba0c87a8ad42b2cfcdfd9038f5f884f80f4cfe34faa4bd2d8910c",
    ),
    "avif": (
        "AAAAIGZ0eXBhdmlmAAAAAGF2aWZtaWYxbWlhZk1BMUIAAADrbWV0YQAAAAAAAAAhaGRscgAAAAAAAAAAcGljdAAAAAAAAAAAAAAAAAAAAAAOcGl0bQAAAAAAAQAAAB5pbG9jAAAAAEQAAAEAAQAAAAEAAAETAAAAKgAAAChpaW5mAAAAAAABAAAAGmluZmUCAAAAAAEAAGF2MDFDb2xvcgAAAABqaXBycAAAAEtpcGNvAAAAFGlzcGUAAAAAAAAADAAAAAwAAAAQcGl4aQAAAAADCAgIAAAADGF2MUOBAAwAAAAAE2NvbHJuY2x4AAEADQAGgAAAABdpcG1hAAAAAAAAAAEAAQQBAoMEAAAAMm1kYXQSAAoJGAzu2iAhoNCAMhsUx4eGZQIIIJ5QAAAAOtxBfmJJop7i4xja25o=",
        "4f8436eefbbc1d935c670485dc4371d45859a5820a11377a1e8a83535c99b2e3",
    ),
}

async def smoke(origin, chromium, evidence_dir=None):
    if evidence_dir:
        evidence_dir.mkdir(parents=True,exist_ok=True)
    evidence=[]
    async with async_playwright() as playwright:
        launch = {"args": ["--disable-dev-shm-usage"]}
        if chromium:
            launch["executable_path"] = chromium
        browser = await playwright.chromium.launch(**launch)
        try:
            for extension, (encoded, expected) in FIXTURES.items():
                body = base64.b64decode(encoded)
                mime = "image/" + extension
                assert hashlib.sha256(body).hexdigest() == expected
                source = f"https://fixture.invalid/raw.{extension}?signature=AbC%2F123"
                payload = {"success": True, "data": {
                    "title": "Exact raster fixture",
                    "platform": "generic", "kind": "image", "noteType": "image",
                    "url": source, "cover": source,
                    "downloadVideoUrl": None, "downloadAudioUrl": None,
                    "mediaActions": {"video": "hide", "audio": "hide"},
                    "images": [{"index": 1, "url": source, "downloadUrl": source}],
                    "videos": [],
                    "directFile": {"contentType": mime, "extension": extension, "sizeBytes": len(body)},
                }}
                context = await browser.new_context(
                    viewport={"width": 1280, "height": 800},
                    service_workers="block", accept_downloads=True,
                )
                # Model an installed older Local Engine that would rewrite
                # modern images. The exact browser path must never submit
                # these direct-file jobs, even if that engine reports ready.
                await context.add_init_script("""
                    window.__imageSubmitCalls = 0;
                    const realFetch = window.fetch.bind(window);
                    window.fetch = (...args) => {
                        const raw = typeof args[0] === 'string' ? args[0] : args[0]?.url || String(args[0]);
                        const url = new URL(raw, window.location.href);
                        if ((url.hostname === 'localhost' || url.hostname === '127.0.0.1')
                            && (url.port === '17836' || url.port === '17837')) {
                            if (url.pathname === '/download-images') {
                                window.__imageSubmitCalls++;
                                return Promise.resolve(new Response(JSON.stringify({accepted:true}),{status:200}));
                            }
                            return Promise.resolve(new Response(JSON.stringify({ok:true,version:'99.0.0',bridgeProtocol:99,imageDownloads:true,ytDlpReady:true,ffmpegReady:true}),{status:200}));
                        }
                        return realFetch(...args);
                    };
                """)
                requests = []
                errors = []

                async def route(request):
                    url = urlsplit(request.request.url)
                    if not request.request.url.startswith(origin + "/"):
                        await request.abort()
                    elif url.path == "/api/web-document":
                        await request.fulfill(json=payload)
                    elif url.path == "/api/proxy-image":
                        params = parse_qs(url.query)
                        assert params.get("url") == [source], params
                        assert params.get("exact") == ["1"], params
                        requests.append(params.get("mode", ["preview"])[0])
                        await request.fulfill(status=200, headers={
                            "Content-Type": mime, "X-Galaxy-Max-Image-Bytes": str(32*1024*1024),
                        }, body=body)
                    elif url.path.startswith("/api/") or request.request.resource_type == "media":
                        await request.abort()
                    else:
                        await request.continue_()

                await context.route("**/*", route)
                page = await context.new_page()
                page.on("pageerror", lambda err: errors.append(str(err)))
                try:
                    await page.goto(origin + "/en", wait_until="domcontentloaded")
                    await page.locator("#url").fill(source, timeout=30_000)
                    await page.locator("button[type=submit]").first.click(timeout=15_000)
                    single = page.get_by_role("button", name="Download Image", exact=True)
                    package = page.get_by_role("button", name="Package Download", exact=True)
                    await single.wait_for(timeout=30_000)
                    async with page.expect_download(timeout=20_000) as event:
                        await single.click()
                    downloaded = await event.value
                    single_path = Path(await downloaded.path())
                    assert downloaded.suggested_filename.endswith("." + extension)
                    assert hashlib.sha256(single_path.read_bytes()).hexdigest() == expected
                    async with page.expect_download(timeout=25_000) as event:
                        await package.click()
                    archive = await event.value
                    with zipfile.ZipFile(await archive.path()) as z:
                        members = [name for name in z.namelist() if name.endswith("." + extension)]
                        assert len(members) == 1, z.namelist()
                        assert hashlib.sha256(z.read(members[0])).hexdigest() == expected
                    assert await page.evaluate("window.__imageSubmitCalls") == 0
                    assert requests.count("download") == 2, requests
                    assert not errors, errors
                    print(json.dumps({"type": mime, "bytes": len(body), "sha256": expected,
                                      "single": "exact", "zipMember": "exact",
                                      "oldEngineSubmissions": 0, "pageErrors": errors}), flush=True)
                    if evidence_dir:
                        name=f"raster-{extension}.png"
                        await page.screenshot(path=evidence_dir/name,full_page=True,animations="disabled")
                        evidence.append({"fixtureScope":"self-created; local app/route interception",
                            "evidence":"COMPLETE_FILE_FIXTURE", "realUiDownload":True,
                            "type":mime,"bytes":len(body),"sourceSha256":expected,
                            "downloadSha256":hashlib.sha256(single_path.read_bytes()).hexdigest(),
                            "zipMemberSha256":expected,"screenshot":name})
                        (evidence_dir/"raster-evidence.json").write_text(json.dumps(evidence,indent=2),encoding="utf-8")
                finally:
                    await context.close()
        finally:
            await browser.close()

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--origin", required=True)
    parser.add_argument("--chromium")
    parser.add_argument("--evidence-dir", type=Path)
    args = parser.parse_args()
    u=urlsplit(args.origin)
    if u.scheme not in ("http","https") or u.hostname not in ("127.0.0.1","localhost","::1") or u.path not in ("","/") or u.query or u.fragment or u.username or u.password:
        parser.error("Only a local loopback production build is permitted")
    asyncio.run(smoke(args.origin.rstrip("/"),args.chromium,args.evidence_dir))
