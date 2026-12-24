"""Six-language catalog result UX, touch target and actual static image saves.
No external request; real metadata shape + local JPEG fixture; production build.
"""
import argparse, asyncio, base64, hashlib, json
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
from playwright.async_api import async_playwright

JPEG = "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAMCAgICAgMCAgIDAwMDBAYEBAQEBAgGBgUGCQgKCgkICQkKDA8MCgsOCwkJDRENDg8QEBEQCgwSExIQEw8QEBD/2wBDAQMDAwQDBAgEBAgQCwkLEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBD/wAARCAAHAAwDASIAAhEBAxEB/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUFBAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6/8QAHwEAAwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREAAgECBAQDBAcFBAQAAQJ3AAECAxEEBSExBhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYkNOEl8RcYGRomJygpKjU2Nzg5OkNERUZHSElKU1RVVldYWVpjZGVmZ2hpanN0dXZ3eHl6goOEhYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk5ebn6Onq8vP09fb3+Pn6/9oADAMBAAIRAxEAPwD5LZbf7OjLLIZy7B0MYCKmF2kNnJJJbIwMYHJyQI6KK/Wkrbu5+at36H//2Q=="
SOURCES = [
    ("nasa","https://images.nasa.gov/details/GSFC_20171208_Archive_e001788","https://images-assets.nasa.gov/image/GSFC_20171208_Archive_e001788/GSFC_20171208_Archive_e001788~large.jpg"),
    ("loc","https://www.loc.gov/item/2004664519/","https://tile.loc.gov/storage-services/service/pnp/cph/3g10000/3g11000/3g11100/3g11115v.jpg"),
    ("cleveland","https://www.clevelandart.org/art/1974.1","https://openaccess-cdn.clevelandart.org/1974.1/1974.1_print.jpg"),
]
LABEL = {"en":"not the archival master","zh":"非馆藏原始母版","zh-tw":"非館藏原始母版","ja":"保存用マスターではありません","es":"no el máster de archivo","ru":"не архивный мастер"}
async def smoke(origin, chromium, fixture_dir):
    async with async_playwright() as p:
        launch={"args":["--disable-dev-shm-usage"]}
        if chromium:launch["executable_path"]=chromium
        browser=await p.chromium.launch(**launch)
        try:
            for locale,text in LABEL.items():
                dictionary=json.loads((Path(__file__).resolve().parents[1]/"src"/"lib"/"i18n"/"dictionaries"/(locale+".json")).read_text())
                width=1280 if locale=="en" else 320
                for catalog,source,image in SOURCES:
                    body=(Path(fixture_dir)/f"{catalog}-origin.jpg").read_bytes() if fixture_dir else base64.b64decode(JPEG)
                    payload={"success":True,"data":{"title":f"{catalog.upper()} catalog fixture","platform":"generic","url":source,"cover":image,"kind":"image","noteType":"image","imageRendition":"catalog","documentType":"gallery","downloadVideoUrl":None,"downloadAudioUrl":None,"originDownloadVideoUrl":None,"videoAudioMode":"not_applicable","mediaActions":{"video":"hide","audio":"hide"},"images":[{"index":1,"url":image,"downloadUrl":image}],"videos":[]}}
                    context=await browser.new_context(viewport={"width":width,"height":800},has_touch=width==320,service_workers="block",accept_downloads=True)
                    requests=[]; errors=[]
                    async def route(r):
                        target=urlsplit(r.request.url)
                        if not r.request.url.startswith(origin+"/"): await r.abort()
                        elif target.path=="/api/web-document":
                            assert parse_qs(target.query)["url"]==[source]
                            await r.fulfill(json=payload)
                        elif target.path=="/api/proxy-image":
                            assert parse_qs(target.query)["url"]==[image]
                            requests.append(parse_qs(target.query).get("mode",["preview"])[0])
                            await r.fulfill(status=200,content_type="image/jpeg",body=body)
                        elif target.path.startswith("/api/") or r.request.resource_type=="media":await r.abort()
                        else:await r.continue_()
                    await context.route("**/*",route)
                    page=await context.new_page(); page.on("pageerror",lambda e:errors.append(str(e)))
                    try:
                        await page.goto(origin+"/"+locale,wait_until="domcontentloaded")
                        await page.locator("#url").fill(source,timeout=30000)
                        await page.locator("button[type=submit]").first.click(timeout=15000)
                        await page.get_by_text(text,exact=False).first.wait_for(state="visible",timeout=30000)
                        button=page.get_by_role("button",name=dictionary["result"]["downloadImage"],exact=True)
                        await button.wait_for(state="visible",timeout=30000)
                        box=await button.evaluate("(e)=>({width:e.getBoundingClientRect().width,height:e.getBoundingClientRect().height,opacity:getComputedStyle(e.parentElement).opacity})")
                        assert box["width"]>=44 and box["height"]>=44 and box["opacity"]=="1",(locale,box)
                        async with page.expect_download(timeout=20000) as download:
                            if width==320:await button.tap()
                            else:await button.click()
                        result=await download.value
                        assert hashlib.sha256(Path(await result.path()).read_bytes()).digest()==hashlib.sha256(body).digest()
                        assert "download" in requests,(catalog,requests)
                        assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth"),locale
                        assert not errors,errors
                        print(json.dumps({"locale":locale,"catalog":catalog,"width":width,"bytes":len(body),"sha256":hashlib.sha256(body).hexdigest(),"target":box}),flush=True)
                    finally:await context.close()
        finally:await browser.close()
if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument("--origin",required=True);parser.add_argument("--chromium");parser.add_argument("--fixture-dir")
    args=parser.parse_args()
    u=urlsplit(args.origin)
    if u.scheme not in ("http","https") or u.hostname not in ("127.0.0.1","localhost","::1") or u.path not in ("","/") or u.query or u.fragment or u.username or u.password:parser.error("Local loopback build required")
    asyncio.run(smoke(args.origin.rstrip("/"),args.chromium,args.fixture_dir))
