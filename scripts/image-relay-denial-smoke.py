"""Actual browser denial / retry UX with synthetic image and no external network."""
import argparse,asyncio,base64,hashlib,json,zipfile
from pathlib import Path
from urllib.parse import urlsplit,parse_qs
from playwright.async_api import async_playwright

# A synthetic static PNG; no outside resource.
PNG=base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAFklEQVR4nGM0jKlgYGBgYmBgOKfcDwAPXgKJsfKCcAAAAABJRU5ErkJggg==")
SOURCE="https://fixture.invalid/image.png"
async def smoke(origin,chromium):
    async with async_playwright() as p:
        browser=await p.chromium.launch(**({"executable_path":chromium} if chromium else {}),args=["--disable-dev-shm-usage"])
        try:
            for locale in ["en","zh","zh-tw","ja","es","ru"]:
                d=json.loads((Path(__file__).resolve().parents[1]/"src"/"lib"/"i18n"/"dictionaries"/(locale+".json")).read_text())
                width=1280 if locale=="en" else 320
                context=await browser.new_context(viewport={"width":width,"height":800},has_touch=width==320,accept_downloads=True,service_workers="block")
                status=200; attempts=[]; downloads=[]; errors=[]; hold_save=False; gate=asyncio.Event()
                payload={"success":True,"data":{"title":"Synthetic static image","url":SOURCE,"platform":"generic","kind":"image","noteType":"image","cover":SOURCE,"images":[{"index":1,"url":SOURCE,"downloadUrl":SOURCE}],"downloadAudioUrl":None,"downloadVideoUrl":None,"originDownloadVideoUrl":None,"mediaActions":{"video":"hide","audio":"hide"},"directFile":{"contentType":"image/png","extension":"png","sizeBytes":len(PNG)},"videos":[]}}
                async def route(r):
                    u=urlsplit(r.request.url)
                    if not r.request.url.startswith(origin+"/"):
                        if r.request.url==SOURCE: attempts.append("direct")
                        await r.abort()
                    elif u.path=="/api/web-document":await r.fulfill(json=payload)
                    elif u.path=="/api/proxy-image":
                        assert parse_qs(u.query)["url"]==[SOURCE]
                        if parse_qs(u.query).get("mode")==["download"]:
                            attempts.append(status)
                            if hold_save: await gate.wait()
                            if status!=200:
                                await r.fulfill(status=status,json={"error":"Synthetic denied"})
                                return
                        await r.fulfill(status=200,content_type="image/png",body=PNG)
                    elif u.path.startswith("/api/") or r.request.resource_type=="media":await r.abort()
                    else:await r.continue_()
                await context.route("**/*",route)
                page=await context.new_page()
                page.on("download",lambda dl:downloads.append(dl)); page.on("pageerror",lambda e:errors.append(str(e)))
                try:
                    await page.goto(origin+"/"+locale,wait_until="domcontentloaded")
                    await page.locator("#url").fill(SOURCE,timeout=30000); await page.locator("button[type=submit]").first.click(timeout=15000)
                    button=page.get_by_role("button",name=d["result"]["downloadImage"],exact=True)
                    package=page.get_by_role("button",name=d["result"]["packageDownload"],exact=True)
                    await button.wait_for(state="visible",timeout=30000)
                    for status,code in [(401,"AUTH_REQUIRED"),(403,"ACCESS_DENIED"),(429,"RATE_LIMITED")]:
                        before=len(attempts)
                        if width==320: await button.tap()
                        else: await button.click()
                        await page.locator("[data-image-save-status]").filter(has_text=d["errors"]["api"][code]).wait_for(state="visible",timeout=15000)
                        assert attempts[before:]==[status] and not downloads,(locale,status,attempts,downloads)
                    before=len(attempts)
                    await package.click(); await page.locator("[data-image-save-status]").filter(has_text=d["errors"]["api"]["RATE_LIMITED"]).wait_for(state="visible")
                    await package.wait_for(state='visible',timeout=15000)
                    for _ in range(100):
                        if len(attempts)>before and await package.is_enabled(): break
                        await asyncio.sleep(0.05)
                    assert attempts[before:]==[429] and not downloads,(locale,attempts)
                    status=200
                    if locale=='en':
                        hold_save=True
                        before=len(attempts)
                        await button.click()
                        for _ in range(100):
                            if len(attempts)>before:break
                            await asyncio.sleep(0.05)
                        assert attempts[before:]==[200]
                        assert not await button.is_enabled() and not await package.is_enabled()
                        await button.evaluate("(e)=>{e.click();e.click()}")
                        await asyncio.sleep(.1)
                        assert attempts[before:]==[200]
                        async with page.expect_download(timeout=20000) as event: gate.set()
                    else:
                        async with page.expect_download(timeout=20000) as event: await button.click()
                    saved=await event.value
                    assert hashlib.sha256(Path(await saved.path()).read_bytes()).digest()==hashlib.sha256(PNG).digest()
                    assert not errors,errors
                    print(json.dumps({"locale":locale,"width":width,"requests":attempts,"localisedDenials":3,"retryVerified":True,"downloads":len(downloads),"errors":errors}),flush=True)
                finally:await context.close()
            context=await browser.new_context(viewport={"width":1280,"height":800},accept_downloads=True,service_workers="block")
            page=await context.new_page();downloads=[];page.on("download",lambda d:downloads.append(d))
            urls=["https://fixture.invalid/1.png","https://fixture.invalid/2.png"];fail_second=False
            payload={"success":True,"data":{"title":"Partial ZIP fixture","url":"https://fixture.invalid/gallery","platform":"generic","kind":"image","noteType":"image","cover":urls[0],"images":[{"index":i+1,"url":u,"downloadUrl":u} for i,u in enumerate(urls)],"downloadAudioUrl":None,"downloadVideoUrl":None,"originDownloadVideoUrl":None,"mediaActions":{"video":"hide","audio":"hide"},"videos":[]}}
            async def partial_route(r):
                u=urlsplit(r.request.url)
                if not r.request.url.startswith(origin+"/"): await r.abort()
                elif u.path=="/api/web-document": await r.fulfill(json=payload)
                elif u.path=="/api/proxy-image":
                    url=parse_qs(u.query)["url"][0]
                    if fail_second and url==urls[1]: await r.fulfill(status=502,json={"error":"Synthetic missing"}); return
                    await r.fulfill(status=200,content_type="image/png",body=PNG)
                elif u.path.startswith("/api/") or r.request.resource_type=="media":await r.abort()
                else:await r.continue_()
            await context.route("**/*",partial_route)
            try:
                await page.goto(origin+"/en",wait_until="domcontentloaded")
                await page.locator("#url").fill(payload["data"]["url"]);await page.locator("button[type=submit]").first.click()
                package=page.get_by_role("button",name="Package Download",exact=True)
                await package.wait_for(state="visible",timeout=30000)
                await page.get_by_role("button",name="Download Image",exact=True).last.wait_for(state="visible",timeout=30000)
                fail_second=True
                dialog_messages=[]
                async def dismiss(d): dialog_messages.append(d.message);await d.dismiss()
                page.once("dialog",dismiss);await package.click()
                for _ in range(200):
                    if dialog_messages and await package.is_enabled():break
                    await asyncio.sleep(.05)
                assert dialog_messages==["1 images failed to load. Download remaining 1 images?"] and not downloads,dialog_messages
                async def accept(d):dialog_messages.append(d.message);await d.accept()
                page.once("dialog",accept)
                async with page.expect_download(timeout=20000) as event:await package.click()
                result=await event.value
                with zipfile.ZipFile(await result.path()) as archive:
                    m=json.loads(archive.read("galaxy-image-report.json"))
                    assert m=={"complete":False,"requested":2,"saved":1,"failedIndices":[2]},m
                    pngs=[n for n in archive.namelist() if n.endswith(".png")]
                    assert len(pngs)==1 and archive.read(pngs[0])==PNG,pngs
                assert "Saved 1 of 2" in await page.locator("[data-image-save-status]").inner_text()
                print(json.dumps({"partialZIP":"explicit decline then accept; actual incomplete manifest and correct file bytes","downloads":len(downloads)}),flush=True)
            finally:await context.close()
        finally:await browser.close()
if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument("--origin",required=True);parser.add_argument("--chromium")
    args=parser.parse_args();u=urlsplit(args.origin)
    if u.scheme not in ("http","https") or u.hostname not in ("127.0.0.1","localhost","::1") or u.path not in ("","/") or u.query or u.fragment or u.username or u.password:parser.error("Local loopback build required")
    asyncio.run(smoke(args.origin.rstrip("/"),args.chromium))
