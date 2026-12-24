"""Test GUI batch collection -> ZIP -> disconnected HTML reader on synthetic images and text.

Pass the URL of a local production build (loopback only). External requests
are blocked; the parser and images are fulfilled with deterministic fixtures.
"""
import argparse
import asyncio
import hashlib
import json
from pathlib import Path
import struct
import tempfile
from urllib.parse import parse_qs, urlsplit
import zipfile
import zlib

from playwright.async_api import async_playwright


def make_png():
    def chunk(kind, content):
        return struct.pack(">I", len(content))+kind+content+struct.pack(">I", zlib.crc32(kind+content))
    return (b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR", struct.pack(">2I5B", 2, 1, 8, 2, 0, 0, 0))
            +chunk(b"IDAT", zlib.compress(b"\x00\x00\x77\x22\xff\xdd\x99"))+chunk(b"IEND", b""))


async def smoke(origin, chromium):
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(executable_path=chromium, args=["--disable-dev-shm-usage"])
        try:
            for lang,width,labels in [
                ("en", 1280, ("Batch captions & media collection", "Collect", "Export ZIP", "Offline collection")),
                ("zh", 390, ("批量文案与图文采集", "开始采集", "整套 ZIP 归档", "离线图文集")),
            ]:
                data=make_png()
                post="https://fixture.invalid/article"
                second="https://fixture.invalid/second"
                preview="https://image.invalid/pre(a,b).png?sig=x%2Fz"
                original="https://image.invalid/original.png?sig=k%2Bz"
                missing="https://image.invalid/missing.png"
                failed=[]
                images=[]
                errors=[]
                context=await browser.new_context(viewport={"width":width,"height":800},service_workers="block",accept_downloads=True)

                async def intercept(route):
                    url=urlsplit(route.request.url)
                    if not route.request.url.startswith(origin+'/'):
                        await route.abort()
                    elif url.path=="/api/web-document":
                        source=parse_qs(url.query)["url"][0]
                        assert source in (post,second)
                        await route.fulfill(json={"success":True,"data":{
                            "platform":"generic", "kind":"image","url":source,"title":"Offline A" if source==post else "Offline B",
                            "textContent":"Plain <literal> & proof.",
                            "markdownContent":"![proof]("+preview+")\n![missing]("+missing+")\n[source]("+preview+")",
                            "images":[{"url":preview,"downloadUrl":original},{"url":missing}] if source==post else [],
                        }})
                    elif url.path=="/api/proxy-image":
                        target=parse_qs(url.query)['url'][0]
                        assert target in (original,missing), target
                        if target==original:
                            images.append(target)
                            await route.fulfill(status=200, content_type="image/png", body=data)
                        else:
                            failed.append(target)
                            await route.fulfill(status=200, content_type="image/png",body=data[:20])
                    elif url.path.startswith("/api/") or route.request.resource_type=="media":
                        await route.abort()
                    else:
                        await route.continue_()

                await context.route("**/*",intercept)
                page=await context.new_page()
                page.on("pageerror",lambda err: errors.append(str(err)))
                await page.goto(origin+'/'+lang,wait_until="domcontentloaded")
                await page.get_by_text(labels[0],exact=True).click()
                await page.locator("#collection-links").fill(post+'\n'+second)
                await page.get_by_role("button",name=labels[1],exact=True).click()
                zip_button=page.get_by_role("button",name=labels[2],exact=True)
                async with page.expect_download(timeout=30000) as event:
                    await zip_button.click(timeout=20000)
                dl=await event.value
                assert dl.suggested_filename=="galaxy-collection.zip"
                folder=tempfile.TemporaryDirectory()
                try:
                    with zipfile.ZipFile(await dl.path()) as archive:
                        assert archive.read("001/image-001.png")==data
                        assert "001/image-002.png" not in archive.namelist()
                        assert archive.read("001/caption.md").decode()=="![proof](./image-001.png)\n[missing]("+missing+")\n[source]("+preview+")"
                        reader=archive.read("index.html").decode()
                        assert labels[3] in reader and 'src="./001/image-001.png"' in reader
                        assert "002/caption.md" in archive.namelist()
                        report=json.loads(archive.read("archive-report.json"))
                        assert report["savedAssets"]==1 and len(report["failures"])==1,report
                        for name in archive.namelist():
                            assert not name.startswith('/') and '..' not in Path(name).parts
                        archive.extractall(folder.name)
                    await context.close()
                    offline=await browser.new_context(viewport={"width":width,"height":800},offline=True,service_workers="block")
                    communications=[]
                    offline.on("request", lambda req: communications.append(req.url) if req.url.startswith(("http:","https:")) else None)
                    reader_page=await offline.new_page()
                    await reader_page.goto((Path(folder.name)/'index.html').as_uri())
                    await reader_page.get_by_role("link",name="Offline A",exact=True).click()
                    picture=reader_page.locator("article img")
                    await picture.scroll_into_view_if_needed()
                    await picture.evaluate("(img) => img.decode()")
                    assert await picture.evaluate("(img) => img.naturalWidth")==2
                    assert await reader_page.locator('article').count()==2
                    assert await reader_page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                    assert await reader_page.locator("script,iframe,audio,video,form").count()==0
                    assert not communications and not errors and images==[original] and failed==[missing],(communications,errors,images,failed)
                    print(json.dumps({"lang":lang,"width":width,"rows":2,"saved":1,"failed":1,"imageSHA256":hashlib.sha256(data).hexdigest(),
                                      "offlineWidth":2,"offlineNetworkRequests":0,"horizontalOverflow":0}),flush=True)
                    await offline.close()
                finally:
                    folder.cleanup()
        finally:
            await browser.close()


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--origin",required=True)
    ap.add_argument("--chromium")
    args=ap.parse_args()
    parts=urlsplit(args.origin)
    if (parts.hostname not in ("127.0.0.1","localhost","::1") or parts.scheme not in ("http","https") or parts.path not in ('','/')
            or parts.username or parts.password or parts.query or parts.fragment):
        ap.error("a local loopback origin is required")
    asyncio.run(smoke(args.origin.rstrip('/'),args.chromium))
