"""Loopback-only, real browser entry, selection, conversion, single-file & ZIP saves.
Creates three synthetic small stills in the browser. Never downloads remote assets.
"""
import argparse
import asyncio
import base64
import io
import hashlib
import json
import struct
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
            # A deterministic same-task duplicate probes the synchronous guard,
            # including a different save link before React has painted its disabled state.
            # All accepted downloads below still require a real mouse/keyboard action.
            await page.evaluate("""() => {
                window.__saveProbe={times:[],blocked:false,paused:false,keyboard:false};
                window.addEventListener('click', event=>{
                    const link=event.target.closest('main a[download]');
                    if (!link || !event.isTrusted || event.defaultPrevented) return;
                    const probe=window.__saveProbe;
                    probe.times.push(performance.now());
                    if (event.detail===0) probe.keyboard=true;
                    if (probe.times.length===1) {
                        const other=[...document.querySelectorAll('main a[download]')].find(a=>a!==link);
                        if(other) {
                            const duplicate=new MouseEvent('click',{bubbles:true,cancelable:true,view:window});
                            other.dispatchEvent(duplicate);
                            probe.blocked=duplicate.defaultPrevented;
                        }
                        setTimeout(()=>{
                            probe.paused=[...document.querySelectorAll('main a[download]')].every(a=>a.getAttribute('aria-disabled')==='true')
                                && !!document.querySelector('#image-download-hint span')?.textContent;
                        },0);
                    }
                });
            }""")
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
            probe=await page.evaluate("window.__saveProbe")
            assert probe["blocked"] and probe["paused"] and len(probe["times"])==12,probe
            assert min(b-a for a,b in zip(probe["times"],probe["times"][1:]))>=145,probe
            print("Baseline 9 individual downloads and 3 ZIPs verified; rapid duplicate prevented",flush=True)
            # Ratio-preserving resize, no upscaling, validation, and actual quality controls.
            max_side=page.locator("#image-maximum-side")
            quality=page.locator("#image-quality")
            start=page.get_by_role("button",name="Convert images",exact=True)
            fmt_select=page.get_by_role("combobox")
            fmt_png="image/png"
            portrait=base64.b64decode(await page.evaluate("""() => {
                const c=document.createElement('canvas');c.width=17;c.height=31;
                const x=c.getContext('2d');x.fillStyle='red';x.fillRect(0,0,17,15);
                return c.toDataURL('image/png').split(',')[1];
            }"""))
            # Include EXIF Orientation 6 (90 degrees clockwise) in a real JPEG generated above.
            orient=b"Exif\x00\x00"+bytes.fromhex("49492a0008000000010012010300010000000600000000000000")
            j=samples[1]["buffer"]
            oriented=j[:2]+b"\xff\xe1"+(len(orient)+2).to_bytes(2,"big")+orient+j[2:]
            resized_samples=[samples[0],{"name":"portrait.png","mimeType":fmt_png,"buffer":portrait},
                 {"name":"oriented.jpg","mimeType":"image/jpeg","buffer":oriented}]
            await file_input.set_input_files(resized_samples)
            await fmt_select.select_option(fmt_png)
            await expect(quality).to_have_count(0)
            await expect(page.get_by_text("PNG compresses the processed pixels without loss.",exact=False)).to_be_visible()
            for bad in ("0","8193","1.5","1e3","abc"):
                await max_side.fill(bad)
                await expect(start).to_be_disabled()
                await expect(max_side).to_have_attribute("aria-invalid","true")
            async def save(fn,keyboard=False):
                link=page.locator(f'main a[download="{fn}"]')
                await expect(link).to_have_count(1)
                await expect(link).to_be_visible()
                await expect(link).to_be_enabled()
                blob=await link.evaluate("""async (a)=>{
                    const r=await fetch(a.href);const b=await r.arrayBuffer();
                    const hash=await crypto.subtle.digest('SHA-256',b);
                    return {status:r.status,length:b.byteLength,type:r.headers.get('content-type'),
                        sha:[...new Uint8Array(hash)].map(n=>n.toString(16).padStart(2,'0')).join('')};
                }""")
                assert blob["status"]==200 and blob["length"]>0,blob
                print("Click resize/quality download:",fn,blob["type"],blob["length"],flush=True)
                async with page.expect_download() as ev:
                    if keyboard:
                        await link.focus()
                        await link.press("Enter")
                    else:
                        await link.click()
                dl=await ev.value
                assert dl.suggested_filename==fn
                b=Path(await dl.path()).read_bytes()
                assert len(b)==blob["length"] and hashlib.sha256(b).hexdigest()==blob["sha"],fn
                print("Verified resize/quality download:",fn,flush=True)
                return b
            async def inspect(b,m):
                # Use actual file bytes and the browser's decoder, not UI labels.
                if m=="image/png": assert b[:8]==b"\x89PNG\r\n\x1a\n"
                elif m=="image/jpeg": assert b[:3]==b"\xff\xd8\xff"
                elif m=="image/bmp": assert b[:2]==b"BM"
                else: assert b[:4]==b"RIFF" and b[8:12]==b"WEBP"
                return await page.evaluate("""async ([m,b64])=>{
                    const bitmap=await createImageBitmap(new Blob([Uint8Array.from(atob(b64),c=>c.charCodeAt(0))],{type:m}));
                    const c=document.createElement('canvas');c.width=bitmap.width;c.height=bitmap.height;
                    const x=c.getContext('2d');x.drawImage(bitmap,0,0);bitmap.close();
                    return [c.width,c.height,...x.getImageData(c.width-1,c.height-1,1,1).data];
                }""",[m,base64.b64encode(b).decode()])
            for limit,expected in [("9",[[9,5],[5,9],[5,9]]),("8192",[[32,16],[17,31],[16,32]]),("1",[[1,1],[1,1],[1,1]])]:
                await max_side.fill(limit)
                await expect(page.locator("main a[download]")).to_have_count(0)
                await start.click()
                await expect(page.get_by_role("status").filter(has_text="Ready to save: 3 · Failed: 0")).to_be_visible()
                await expect(page.locator("main a[download]")).to_have_count(4)
                for name,dim in zip(["same.png","portrait.png","oriented.png"],expected):
                    out=await inspect(await save(name,keyboard=(name=="portrait.png" and limit=="9")),fmt_png)
                    assert out[:2]==dim,(name,limit,out,dim)
                    if limit!="1" and name in ("same.png","portrait.png"): assert out[-1]==0
            print("Proportional resize, EXIF and alpha cases verified",flush=True)
            noise=await page.evaluate("""() => {
                const c=document.createElement('canvas');c.width=257;c.height=193;
                const x=c.getContext('2d');const im=x.createImageData(c.width,c.height);
                let seed=123456;
                for(let i=0;i<im.data.length;i+=4) {
                    for(let ch=0;ch<3;ch++){
                        seed^=seed<<13;seed^=seed>>>17;seed^=seed<<5;im.data[i+ch]=seed&255;
                    }
                    im.data[i+3]=255;
                }
                x.putImageData(im,0,0);return c.toDataURL('image/png').split(',')[1]
            }""")
            quality_bytes={}
            for fmt,ext in [("image/jpeg","jpg"),("image/webp","webp")]:
                await file_input.set_input_files([{"name":"noise.png","mimeType":fmt_png,"buffer":base64.b64decode(noise)}])
                await max_side.fill("128")
                await fmt_select.select_option(fmt)
                await expect(quality).to_be_enabled()
                sizes=[]
                for key,value in [("Home","1"),("End","100")]:
                    await quality.focus();await quality.press(key)
                    await expect(quality).to_have_value(value)
                    await expect(page.locator("main a[download]")).to_have_count(0)
                    await start.click()
                    await expect(page.get_by_role("status").filter(has_text="Ready to save: 1 · Failed: 0")).to_be_visible()
                    b=await save("noise."+ext)
                    assert (await inspect(b,fmt))[:2]==[128,96]
                    sizes.append(len(b))
                assert sizes[1]>sizes[0] and sizes[1]!=sizes[0],(fmt,sizes)
                quality_bytes[fmt]=sizes
            print("Quality endpoints, bytes:",quality_bytes,flush=True)
            # Shrinking is not a bypass for input safety limits. File size is checked before decoding.
            await file_input.set_input_files([{"name":"too-large.png","mimeType":fmt_png,"buffer":bytes(16*1024*1024+1)}, samples[0]])
            await max_side.fill("8")
            await fmt_select.select_option("image/jpeg")
            await start.click()
            await expect(page.get_by_role("status").filter(has_text="Ready to save: 1 · Failed: 1")).to_be_visible()
            await expect(page.get_by_text("too-large.png · Image exceeds the size or resolution limit.",exact=True)).to_be_visible()
            assert (await inspect(await save("same.jpg"),"image/jpeg"))[:2]==[8,4]
            await max_side.fill("")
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
            await max_side.fill("9")
            await page.get_by_role("button",name="Convert images",exact=True).click()
            await expect(max_side).to_be_disabled()
            await expect(quality).to_be_disabled()
            await page.get_by_role("button",name="Stop",exact=True).click()
            await expect(page.get_by_role("status").filter(has_text="Stopped")).to_be_visible()
            await expect(page.locator("main a[download]")).to_have_count(0)
            await page.evaluate("() => {HTMLCanvasElement.prototype.toBlob=window.__originalEncode}")
            await page.get_by_role("button",name="Convert images",exact=True).click()
            await expect(page.locator("main a[download]")).to_have_count(1)
            assert (await inspect(await save("same.jpg"),"image/jpeg"))[:2]==[9,5]
            probe=await page.evaluate("window.__saveProbe")
            assert len(probe["times"])==27 and probe["keyboard"],probe
            shortest=min(b-a for a,b in zip(probe["times"],probe["times"][1:]))
            assert shortest>=145,probe
            print("Limits, corruption, cancellation, retry verified; 27 paced desktop downloads minimum separation ms:",shortest,flush=True)
            # Independent uncompressed 24-bit BMP fixtures/byte parser (not the app encoder).
            def bmp_fixture(rgb_rows,top_down=False):
                h,w=len(rgb_rows),len(rgb_rows[0]);stride=(w*3+3)&~3
                data=bytearray()
                for row in (rgb_rows if top_down else rgb_rows[::-1]):
                    for r,g,b in row: data.extend((b,g,r))
                    data.extend(bytes(stride-w*3))
                return b"BM"+struct.pack("<IHHI",54+len(data),0,0,54)+struct.pack(
                    "<IiiHHIIiiII",40,w,-h if top_down else h,1,24,0,len(data),0,0,0,0)+data
            def bmp_pixels(data):
                assert data[:2]==b"BM"
                size,r1,r2,off=struct.unpack_from("<IHHI",data,2)
                dib,w,h,planes,bpp,compression,sz,_,_,colors,_=struct.unpack_from("<IiiHHIIiiII",data,14)
                stride=(w*3+3)&~3
                assert (size,r1,r2,off,dib,planes,bpp,compression,colors)==(len(data),0,0,54,40,1,24,0,0)
                assert h>0 and off+stride*h==len(data) and sz==stride*h
                rows=[]
                for y in range(h):
                    row=data[off+(h-1-y)*stride:off+(h-y)*stride]
                    assert row[w*3:]==bytes(stride-w*3)
                    rows.append([tuple(row[i:i+3][::-1]) for i in range(0,w*3,3)])
                return w,h,rows
            async def full_pixels(data,mime):
                return await page.evaluate("""async ([m,b64])=>{
                    const b=await createImageBitmap(new Blob([Uint8Array.from(atob(b64),c=>c.charCodeAt(0))],{type:m}));
                    const c=document.createElement('canvas');c.width=b.width;c.height=b.height;
                    const x=c.getContext('2d');x.drawImage(b,0,0);b.close();
                    return [c.width,c.height,...x.getImageData(0,0,c.width,c.height).data];
                }""",[mime,base64.b64encode(data).decode()])
            grid=[[(255,0,0),(0,255,0),(0,0,255)],[(255,255,255),(255,0,255),(0,255,255)]]
            bottom=bmp_fixture(grid)
            top=bmp_fixture(grid,top_down=True)
            def bm(name,data): return {"name":name,"mimeType":"image/bmp","buffer":data}
            expected=[3,2,*[channel for row in grid for pixel in row for channel in (*pixel,255)]]
            await max_side.fill("")
            await file_input.set_input_files([bm("bottom.bmp",bottom),bm("top.bmp",top)])
            await fmt_select.select_option(fmt_png)
            await start.click()
            await expect(page.get_by_role("status").filter(has_text="Ready to save: 2 · Failed: 0")).to_be_visible()
            got={}
            for fn in ("bottom.png","top.png"):
                got[fn]=await save(fn)
                assert await full_pixels(got[fn],fmt_png)==expected
            with ZipFile(io.BytesIO(await save("galaxy-images.zip"))) as z:
                assert set(z.namelist())==set(got) and all(z.read(n)==b for n,b in got.items())
            # BMP -> lossy encoders at a real resized dimension (solid fixture avoids ambiguous chroma edges).
            block=bmp_fixture([[(220,30,50)]*31 for _ in range(17)],top_down=True)
            for fmt,ext in (("image/jpeg","jpg"),("image/webp","webp")):
                await file_input.set_input_files([bm("block.bmp",block)])
                await max_side.fill("9");await fmt_select.select_option(fmt);await start.click()
                await expect(page.get_by_role("status").filter(has_text="Ready to save: 1 · Failed: 0")).to_be_visible()
                p=await inspect(await save("block."+ext),fmt)
                assert p[:2]==[9,5] and all(abs(a-b)<=12 for a,b in zip(p[2:],(220,30,50,255))),p
            # PNG/JPEG/WebP/BMP -> actual BMP, independent byte-level and browser decoding.
            await file_input.set_input_files([*samples[:3],bm("native.bmp",bottom)])
            await max_side.fill("");await fmt_select.select_option("image/bmp")
            await expect(quality).to_have_count(0)
            await expect(page.get_by_text("BMP exports uncompressed 24-bit pixels",exact=False)).to_be_visible()
            await start.click()
            await expect(page.get_by_role("status").filter(has_text="Ready to save: 4 · Failed: 0")).to_be_visible()
            outputs={}
            for fn in ("same.bmp","same (2).bmp","data.bmp","native.bmp"):
                out=outputs[fn]=await save(fn)
                w,h,rows=bmp_pixels(out)
                decoded=await full_pixels(out,"image/bmp")
                assert decoded==[w,h,*[v for row in rows for pixel in row for v in (*pixel,255)]]
                if fn=="native.bmp": assert rows==grid and (w,h)==(3,2)
                else:
                    assert (w,h)==(32,16) and rows[8][7][0]>220 and rows[8][7][1]<40 and rows[8][7][2]<40
                    if fn in ("same.bmp","data.bmp"): assert rows[8][28]==(255,255,255)
            with ZipFile(io.BytesIO(await save("galaxy-images.zip"))) as z:
                assert set(z.namelist())==set(outputs) and all(z.read(n)==b for n,b in outputs.items())
            # Recompute size field on a truncated input to ensure row-length validation is not just bfSize.
            truncated=bytearray(bottom[:-1]);struct.pack_into("<I",truncated,2,len(truncated))
            def changed(at,fmt,value):
                b=bytearray(bottom);struct.pack_into(fmt,b,at,value);return b
            await file_input.set_input_files([
                bm("partial.bmp",truncated),bm("offset.bmp",changed(10,"<I",53)),
                bm("size.bmp",changed(34,"<I",1)),bm("depth.bmp",changed(28,"<H",32)),
                bm("compression.bmp",changed(30,"<I",1)),bm("huge.bmp",changed(18,"<i",8193)),samples[0]])
            await max_side.fill("1");await start.click()
            await expect(page.get_by_role("status").filter(has_text="Ready to save: 1 · Failed: 6")).to_be_visible()
            await expect(page.locator("main a[download]")).to_have_count(1)
            assert bmp_pixels(await save("same.bmp"))[:2]==(1,1)
            # GIF is not advertised: reject even a genuine tiny still,
            # and especially a multi-image stream, rather than flattening frames.
            gif_header=b"GIF89a"+bytes([1,0,1,0,128,0,0,0,0,0,255,255,255])
            gif_frame=bytes([44,0,0,0,0,1,0,1,0,0,2,2,68,1,0])
            await file_input.set_input_files([
                {"name":"still.gif","mimeType":"image/gif","buffer":gif_header+gif_frame+b";"},
                {"name":"two-frames.gif","mimeType":"image/gif","buffer":gif_header+gif_frame+gif_frame+b";"}])
            await start.click()
            await expect(page.get_by_role("status").filter(has_text="Ready to save: 0 · Failed: 2")).to_be_visible()
            await expect(page.locator("main a[download]")).to_have_count(0)
            # Exercise cancellation while the BMP writer yields between stripes.
            large=base64.b64decode(await page.evaluate("""()=>{
                const c=document.createElement('canvas');c.width=c.height=1024;
                const x=c.getContext('2d');x.fillStyle='#337799';x.fillRect(0,0,1024,1024);
                return c.toDataURL('image/png').split(',')[1]
            }"""))
            await page.evaluate("""()=>{
                window.__bmpRead=CanvasRenderingContext2D.prototype.getImageData;
                window.__bmpWaiting=false;
                CanvasRenderingContext2D.prototype.getImageData=function(...args){
                    const image=window.__bmpRead.apply(this,args);
                    if(!window.__bmpWaiting&&this.canvas.width===1024){
                        window.__bmpWaiting=true;const timer=window.setTimeout;
                        window.setTimeout=function(fn,delay,...rest){
                            window.setTimeout=timer;
                            if(delay===0){window.__bmpContinue=()=>fn(...rest);return 0}
                            return timer(fn,delay,...rest)
                        };
                    }
                    return image
                }
            }""")
            await file_input.set_input_files([{"name":"large.png","mimeType":"image/png","buffer":large}])
            await max_side.fill("");await start.click()
            await page.wait_for_function("typeof window.__bmpContinue === 'function'")
            await page.get_by_role("button",name="Stop",exact=True).click()
            await page.evaluate("()=>window.__bmpContinue()")
            await expect(page.get_by_role("status").filter(has_text="Stopped")).to_be_visible()
            await expect(page.locator("main a[download]")).to_have_count(0)
            await page.evaluate("()=>CanvasRenderingContext2D.prototype.getImageData=window.__bmpRead")
            await max_side.fill("31");await start.click()
            await expect(page.get_by_role("status").filter(has_text="Ready to save: 1 · Failed: 0")).to_be_visible()
            w,h,rows=bmp_pixels(await save("large.bmp"))
            assert (w,h)==(31,31) and rows[0][0]==(51,119,153)
            probe=await page.evaluate("window.__saveProbe")
            assert len(probe["times"])==39,probe
            shortest=min(b-a for a,b in zip(probe["times"],probe["times"][1:]))
            assert shortest>=145,probe
            print("BMP bidirectional, row padding, orientation, pixel/ZIP equality, six invalid files, cancellation & retry verified; paced saves 39",flush=True)
            # User-visible mobile navigation, and all six localized pages at narrow width.
            await page.set_viewport_size({"width":320,"height":720})
            await page.goto(origin+"/en")
            await expect(page.locator("#url")).to_be_enabled()
            await page.locator('header button:has(svg.lucide-menu)').click()
            await page.get_by_role("link",name="Local image converter",exact=True).click()
            for loc,title in [("en","Local image converter"),("zh","本地图片转换"),("zh-tw","本機圖片轉換"),("ja","ローカル画像変換"),("es","Conversor local de imágenes"),("ru","Локальный конвертер изображений")]:
                await page.goto(origin+"/"+loc+"/image-converter")
                await expect(page.get_by_role("heading",name=title,exact=True)).to_be_visible()
                labels = {
                    "en": ("Maximum long edge (px)","Encoding quality"),
                    "zh": ("最长边上限（像素）","编码质量"), "zh-tw": ("最長邊上限（像素）","編碼品質"),
                    "ja": ("長辺の上限（ピクセル）","エンコード品質"), "es": ("Lado mayor máximo (px)","Calidad de codificación"),
                    "ru": ("Максимальная длина стороны (пкс)","Качество кодирования")
                }
                await expect(page.get_by_label(labels[loc][0],exact=True)).to_be_visible()
                await page.get_by_role("combobox").select_option("image/webp")
                await expect(page.get_by_role("slider",name=labels[loc][1],exact=True)).to_be_visible()
                await page.locator("#image-maximum-side").fill("0")
                await expect(page.locator("#image-size-error")).to_be_visible()
                assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                if loc=="zh":
                    await page.locator("#image-maximum-side").fill("9")
                    await file_input.set_input_files([samples[0]])
                    await page.get_by_role("button",name="转换图片",exact=True).click()
                    await expect(page.get_by_role("status").filter(has_text="可保存: 1 · 失败: 0")).to_be_visible()
                    await expect(page.locator("#image-download-hint")).to_contain_text("多张图片建议用 ZIP 一次保存")
                    output=await inspect(await save("same.webp"),"image/webp")
                    assert output[:2]==[9,5] and output[-1]==0
                    assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                await page.get_by_role("combobox").select_option("image/bmp")
                await expect(page.locator("#image-quality")).to_have_count(0)
                bmp_notes={"en":"BMP exports uncompressed 24-bit pixels","zh":"BMP 输出未压缩的 24 位像素",
                    "zh-tw":"BMP 匯出未壓縮的 24 位元像素","ja":"BMP は非圧縮24ビットで出力",
                    "es":"BMP exporta píxeles de 24 bits sin comprimir","ru":"BMP сохраняет несжатые 24-битные пиксели"}
                await expect(page.get_by_text(bmp_notes[loc],exact=False)).to_be_visible()
                assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                if loc=="zh":
                    await page.get_by_role("button",name="转换图片",exact=True).click()
                    await expect(page.get_by_role("status").filter(has_text="可保存: 1 · 失败: 0")).to_be_visible()
                    w,h,rows=bmp_pixels(await save("same.bmp"))
                    assert (w,h)==(9,5) and rows[4][8]==(255,255,255)
                    assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            assert not errors, errors
            assert not [r for r in requests if r[0]!="GET"],requests
            print(json.dumps({"batch":"16 input/output combinations (PNG/JPEG/WebP/BMP), actual bytes and pixels checked","bmp":"24-bit BI_RGB/40-byte header, both row directions, strict padding/offsets and white background, cancel/retry","save":"39 desktop + 2 narrow-screen actual downloads; byte verified","gif":"unsupported: still and multiple image streams explicitly rejected","invalid":"isolated per file","cancelRetry":True,"resize":"portrait/landscape/EXIF orientation, nearest-pixel, no upscale, limits","quality_bytes_1_vs_100":quality_bytes,"native_save_pacing":{"rapidDuplicatePrevented":True,"keyboard":True,"minimum_desktop_interval_ms":shortest},"discovery":"real desktop and mobile menus","locales":6,"pageErrors":errors,"uploads":0},ensure_ascii=False))
        finally:
            await ctx.close()
            await browser.close()

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--origin",required=True)
    parser.add_argument("--chromium")
    options=parser.parse_args()
    asyncio.run(run(options.origin.rstrip("/"),options.chromium))
