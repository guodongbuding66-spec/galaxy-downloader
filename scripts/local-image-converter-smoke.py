"""Loopback-only, real browser entry, selection, conversion, single-file & ZIP saves.
Creates three synthetic small stills in the browser. Never downloads remote assets.
"""
import argparse
import asyncio
import base64
import io
import hashlib
import json
from pathlib import Path
from urllib.parse import urlsplit
from zipfile import ZipFile

from playwright.async_api import async_playwright, expect


async def run(origin, chromium):
    if urlsplit(origin).hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise ValueError("local app server required")
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(args=["--disable-dev-shm-usage"], **({"executable_path":chromium} if chromium else {}))
        ctx = await browser.new_context(accept_downloads=True, service_workers="block", viewport={"width":1280,"height":800})
        requests, errors = [], []
        async def restrict(route):
            r = route.request
            if r.url.startswith("blob:") or r.url.startswith("data:"):
                return await route.continue_()
            if r.url.startswith(origin+"/") and r.method == "GET" and "/api/" not in r.url:
                return await route.continue_()
            requests.append([r.method,r.url])
            await route.abort()
        await ctx.route("**/*", restrict)
        try:
            page = await ctx.new_page()
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on("console", lambda msg: print(msg.text,flush=True) if msg.text.startswith("[converter download]") else None)
            print("Chromium:",browser.version,flush=True)
            await page.goto(origin+"/en")
            await expect(page.locator("#url")).to_be_enabled(timeout=25000)
            await page.get_by_role("button",name="More tools",exact=True).click()
            await page.get_by_role("link",name="Local image converter",exact=True).click()
            await expect(page.get_by_role("heading",level=1,name="Local image converter")).to_be_visible()
            file_input = page.locator("input[type=file]")
            await expect(file_input).to_be_enabled(timeout=25000)
            result_bytes = await page.evaluate("""() => {
                const c=document.createElement('canvas'); c.width=32;c.height=16;
                const ctx=c.getContext('2d');ctx.fillStyle='red';ctx.fillRect(0,0,16,16);
                return ['image/png','image/jpeg','image/webp'].map(t=>c.toDataURL(t).split(',')[1])
            }""")
            samples=[{"name":n,"mimeType":m,"buffer":base64.b64decode(data)} for n,m,data in zip(
                ["same.png","same.jpg","data.webp"],["image/png","image/jpeg","image/webp"],result_bytes)]
            samples += [{"name":"broken.jpg","mimeType":"image/jpeg","buffer":b"Not an image"}]
            for fmt,ext in [("image/png","png"),("image/jpeg","jpg"),("image/webp","webp")]:
                await file_input.set_input_files(samples)
                await page.get_by_role("combobox").select_option(fmt)
                await page.get_by_role("button",name="Convert images",exact=True).click()
                await expect(page.get_by_role("status").filter(has_text="Finished")).to_be_visible(timeout=20000)
                saves=page.locator("main a[download]")
                await expect(saves).to_have_count(4)
                data={}
                for name in (f"same.{ext}",f"same (2).{ext}",f"data.{ext}","galaxy-images.zip"):
                    link=page.locator(f'main a[download="{name}"]')
                    await expect(link).to_have_count(1)
                    await expect(link).to_be_visible()
                    # Verify the exact blob is alive immediately before a real
                    # click. The actual downloaded bytes must agree with it.
                    blob=await link.evaluate("""async (a)=>{
                        const response=await fetch(a.href);
                        const bytes=await response.arrayBuffer();
                        const digest=await crypto.subtle.digest('SHA-256',bytes);
                        a.addEventListener('click', event => {
                            const activation=navigator.userActivation.isActive;
                            setTimeout(()=>console.log('[converter download] '+JSON.stringify({
                                name:a.download, trusted:event.isTrusted, activation,
                                defaultPrevented:event.defaultPrevented
                            })),0);
                        },{once:true});
                        return {status:response.status,type:response.headers.get('content-type'),
                            size:bytes.byteLength,hash:[...new Uint8Array(digest)].map(n=>n.toString(16).padStart(2,'0')).join('')};
                    }""")
                    assert blob["status"]==200 and blob["size"]>0 and blob["type"]==("application/zip" if name.endswith(".zip") else fmt),blob
                    print("Click download:",fmt,name,blob["type"],blob["size"],flush=True)
                    async with page.expect_download() as ev:
                        await link.click()
                    dl=await ev.value
                    assert dl.suggested_filename==name,(name,dl.suggested_filename)
                    contents=Path(await dl.path()).read_bytes()
                    assert len(contents)==blob["size"] and hashlib.sha256(contents).hexdigest()==blob["hash"],name
                    print("Verified download:",name,flush=True)
                    data[name]=contents
                    # Model separate human clicks, not a renderer burst. Chromium
                    # LocalFrame rejects >10 download requests within one second
                    # (ShouldThrottleDownload); every file still requires a real
                    # download event and exact SHA-256.
                    await asyncio.sleep(0.15)
                zipped = ZipFile(io.BytesIO(data.pop("galaxy-images.zip")))
                assert set(data)=={f"same.{ext}",f"same (2).{ext}",f"data.{ext}"}==set(zipped.namelist())
                assert all(zipped.read(n)==b for n,b in data.items())
                for name,b in data.items():
                    pixels=await page.evaluate("""async ([mime,b64])=>{
                        const bitmap=await createImageBitmap(new Blob([Uint8Array.from(atob(b64),c=>c.charCodeAt(0))],{type:mime}));
                        const c=document.createElement('canvas');c.width=bitmap.width;c.height=bitmap.height;
                        const x=c.getContext('2d');x.drawImage(bitmap,0,0);bitmap.close();
                        return [c.width,c.height,...x.getImageData(7,8,1,1).data,...x.getImageData(28,8,1,1).data];
                    }""",[fmt,base64.b64encode(b).decode()])
                    assert pixels[:2]==[32,16] and pixels[2]>220 and pixels[3]<40 and pixels[4]<40, (name,pixels)
                    if name==f"same.{ext}":
                        assert (all(v>245 for v in pixels[6:]) if fmt=="image/jpeg" else pixels[-1]==0), (name,pixels)
                await expect(page.get_by_text("broken.jpg · Unsupported image or browser.")).to_be_visible()
            # Real truncated/corrupt files that native decoders can sometimes display partially.
            jpeg=samples[1]["buffer"]
            png=samples[0]["buffer"]
            await file_input.set_input_files([
                {"name":"missing-eoi.jpg","mimeType":"image/jpeg","buffer":jpeg[:-2]},
                {"name":"missing-scan-tail.jpg","mimeType":"image/jpeg","buffer":jpeg[:-10]},
                {"name":"invalid-crc.png","mimeType":"image/png","buffer":png[:-1]+bytes([png[-1]^1])}
            ])
            await page.get_by_role("button",name="Convert images",exact=True).click()
            await expect(page.get_by_role("status").filter(has_text="Ready to save: 0 · Failed: 3")).to_be_visible()
            await expect(page.locator("main a[download]")).to_have_count(0)
            # Cancel before first encoder completion, then run again with identical input.
            await page.evaluate("""() => {window.__originalEncode=HTMLCanvasElement.prototype.toBlob;
                HTMLCanvasElement.prototype.toBlob=function(...args){const cv=this;setTimeout(()=>window.__originalEncode.apply(cv,args),500)}}""")
            await file_input.set_input_files([samples[0]])
            await page.get_by_role("button",name="Convert images",exact=True).click()
            await page.get_by_role("button",name="Stop",exact=True).click()
            await expect(page.get_by_role("status").filter(has_text="Stopped")).to_be_visible()
            await expect(page.locator("main a[download]")).to_have_count(0)
            await page.evaluate("() => {HTMLCanvasElement.prototype.toBlob=window.__originalEncode}")
            await page.get_by_role("button",name="Convert images",exact=True).click()
            await expect(page.locator("main a[download]")).to_have_count(1)
            # User-visible mobile navigation, and all six localized pages at narrow width.
            await page.set_viewport_size({"width":320,"height":720})
            await page.goto(origin+"/en")
            await expect(page.locator("#url")).to_be_enabled()
            await page.locator('header button:has(svg.lucide-menu)').click()
            await page.get_by_role("link",name="Local image converter",exact=True).click()
            for loc,title in [("en","Local image converter"),("zh","本地图片转换"),("zh-tw","本機圖片轉換"),("ja","ローカル画像変換"),("es","Conversor local de imágenes"),("ru","Локальный конвертер изображений")]:
                await page.goto(origin+"/"+loc+"/image-converter")
                await expect(page.get_by_role("heading",name=title,exact=True)).to_be_visible()
                assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            assert not errors, errors
            assert not [r for r in requests if r[0]!="GET"],requests
            print(json.dumps({"batch":"3 × 3 real format conversions, outputs decoded & pixels checked","save":"9 individual downloads + 3 ZIP files, bytes verified","invalid":"isolated per file","cancelRetry":True,"discovery":"real desktop and mobile menus","locales":6,"pageErrors":errors,"uploads":0},ensure_ascii=False))
        finally:
            await ctx.close()
            await browser.close()

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--origin",required=True)
    parser.add_argument("--chromium")
    options=parser.parse_args()
    asyncio.run(run(options.origin.rstrip("/"),options.chromium))
