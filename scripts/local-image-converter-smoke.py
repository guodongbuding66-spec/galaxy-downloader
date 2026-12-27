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
import random
import re
from pathlib import Path
from urllib.parse import urlsplit
from zipfile import ZipFile

from playwright.async_api import async_playwright, expect


# Snapshot of the unchanged pre-workspace format/safety disclosure. An
# intentional copy update must update the receipt explicitly; a missing
# paragraph, truncation or failed localization cannot be mistaken for success.
DISCLOSURE_COPY=json.loads((Path(__file__).resolve().parents[1]/'fixtures/image-format-disclosure-copy.json').read_text())

async def check_disclosure(page,locale,gif_fragment,screens=None):
    expected=DISCLOSURE_COPY[locale]
    spec=page.locator('[data-image-source-pane] details[data-image-specs]')
    opener=spec.locator('summary')
    chevron=opener.locator('[data-image-specs-chevron]')
    async def angle(expected_angle):
        # Tailwind v4 can use the CSS rotate property rather than a transform
        # matrix. Verify the actual computed visible indicator in either form.
        await page.wait_for_function("""wanted=>{
            const e=document.querySelector('[data-image-specs-chevron]');if(!e)return false;
            const s=getComputedStyle(e),m=s.transform==='none'?new DOMMatrix():new DOMMatrix(s.transform);
            const value=(s.rotate==='none'?0:parseFloat(s.rotate)||0)+Math.atan2(m.b,m.a)*180/Math.PI;
            return Math.abs(value-wanted)<.2
        }""",arg=expected_angle)
        return await chevron.evaluate("""e=>{const s=getComputedStyle(e),m=s.transform==='none'?new DOMMatrix():new DOMMatrix(s.transform);
            const value=(s.rotate==='none'?0:parseFloat(s.rotate)||0)+Math.atan2(m.b,m.a)*180/Math.PI;
            const duration=Math.max(...s.transitionDuration.split(',').map(v=>v.trim().endsWith('ms')?parseFloat(v):parseFloat(v)*1000));
            return {angle:value,durationMs:duration,transition:s.transitionProperty}
        }""")
    await expect(spec).to_have_count(1)
    await expect(opener).to_have_text(expected['summary'])
    await expect(opener).to_be_visible()
    assert await spec.evaluate("e=>!e.open")
    await opener.evaluate("e=>e.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'})")
    g=await opener.evaluate("""e=>{
        const r=e.getBoundingClientRect(),p=(x,y)=>e.contains(document.elementFromPoint(x,y));
        return {w:r.width,h:r.height,inside:r.left>=0&&r.top>=0&&r.right<=innerWidth&&r.bottom<=innerHeight,
             hit:[p(r.x+r.width/2,r.y+r.height/2),p(r.x+4,r.y+4),p(r.right-4,r.y+4),
                  p(r.x+4,r.bottom-4),p(r.right-4,r.bottom-4)].every(Boolean)}
    }""")
    assert g['w']>=44 and g['h']>=44 and g['inside'] and g['hit'],(locale,g)
    await opener.focus()
    await expect(opener).to_be_focused()
    closed_state=await angle(0)
    assert 90<=closed_state['durationMs']<=110,closed_state
    if screens:await page.screenshot(path=str(screens/(locale+'-format-closed.png')))
    await opener.press('Enter')
    assert await spec.evaluate("e=>e.open")
    await expect(opener).to_be_focused()
    await expect(page.get_by_text(gif_fragment,exact=False)).to_be_visible()
    open_state=await angle(90)
    assert 90<=open_state['durationMs']<=110,open_state
    await opener.press('Enter')
    assert await spec.evaluate("e=>!e.open")
    await expect(opener).to_be_focused()
    await angle(0)
    await opener.click()
    assert await spec.evaluate("e=>e.open")
    await angle(90)
    paragraphs=spec.locator('div > p')
    await expect(paragraphs).to_have_count(2)
    await expect(paragraphs.nth(0)).to_have_text(expected['intro'])
    await expect(paragraphs.nth(1)).to_have_text(expected['tiff'])
    await expect(spec.locator('[data-image-tiff-scope]')).to_have_text(expected['tiff'])
    # Re-run the original GIF note visibility assertion after a genuine
    # activation. Both complete paragraphs must remain naturally scrollable.
    await expect(page.get_by_text(gif_fragment,exact=False)).to_be_visible()
    for i in range(2):
        para=paragraphs.nth(i)
        await expect(para).to_be_visible()
        await para.evaluate("e=>e.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'})")
        no_clip=await para.evaluate("""e=>{
            const r=e.getBoundingClientRect(),range=document.createRange();range.selectNodeContents(e);
            const rects=[...range.getClientRects()],s=getComputedStyle(e);
            return e.scrollWidth<=e.clientWidth+1&&e.scrollHeight<=e.clientHeight+1&&r.left>=0&&r.right<=innerWidth+1&&
                rects.length>0&&rects.every(x=>x.left>=0&&x.right<=innerWidth+1)&&
                parseFloat(s.fontSize)>=13&&parseFloat(s.lineHeight)/parseFloat(s.fontSize)>=1.4
        }""")
        assert no_clip,(locale,i)
        if screens:await page.screenshot(path=str(screens/(locale+f'-format-open-{i+1}.png')))
    assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    await opener.press('Enter')
    assert await spec.evaluate("e=>!e.open")
    await expect(opener).to_be_focused()
    await angle(0)
    await page.emulate_media(reduced_motion='reduce')
    await opener.press('Enter')
    reduced_open=await angle(90)
    assert reduced_open['transition']=='none' or reduced_open['durationMs']<=.02,reduced_open
    await opener.press('Enter')
    reduced_closed=await angle(0)
    assert reduced_closed['transition']=='none' or reduced_closed['durationMs']<=.02,reduced_closed
    assert await spec.evaluate("e=>!e.open")
    await expect(opener).to_be_focused()
    await page.emulate_media(reduced_motion='no-preference')
    print(json.dumps({'formatDisclosure':locale,'width':320,'label':expected['summary'],'target':g,
                       'nativeKeyboardAndClick':True,'bothFullParagraphs':True,'noTextOverflow':True,
                       'indicator':{'normalClosed':closed_state,'normalOpen':open_state,'reducedOpen':reduced_open,'reducedClosed':reduced_closed}},
                       ensure_ascii=False),flush=True)


async def run(origin, chromium, screens=None):
    if screens:screens.mkdir(parents=True,exist_ok=False)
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
            # Independent GIF encoder fixture: dictionary code production
            # is separate from variable-width byte packing; browser-native
            # decoding and the original pixel matrices independently verify the result.
            def gif_pack(pairs):
                data=bytearray();acc=0;bits=0
                for code,n in pairs:
                    acc|=code<<bits;bits+=n
                    while bits>=8: data.append(acc&255);acc>>=8;bits-=8
                if bits:data.append(acc&255)
                return bytes(data)
            def gif_lzw(indices,minimum):
                clear=1<<minimum;end=clear+1;free=end+1
                codes=[clear];dictionary={};current=indices[0]
                for index in indices[1:]:
                    key=(current,index)
                    if key in dictionary: current=dictionary[key];continue
                    codes.append(current)
                    if free<4096: dictionary[key]=free;free+=1
                    current=index
                codes.extend((current,end))
                width=minimum+1;next_code=end+1;previous=False;pairs=[]
                for code in codes:
                    pairs.append((code,width))
                    if code==clear: width=minimum+1;next_code=end+1;previous=False
                    elif code!=end:
                        if previous and next_code<4096:
                            next_code+=1
                            if next_code==1<<width and width<12:width+=1
                        previous=True
                return gif_pack(pairs),free
            def gif_file(rows,palette,*,local=False,interlace=False,transparent=None,version=b"GIF89a",compressed=None,before=b"",after=b"",split=19):
                h,w=len(rows),len(rows[0]);minimum=max(2,(len(palette)-1).bit_length())
                depth=len(palette).bit_length()-2
                colors=bytes(v for rgb in palette for v in rgb)
                header=version+struct.pack("<HHBBB",w,h,0 if local else 128|depth,0,0)+(b"" if local else colors)
                gce=b"" if transparent is None else bytes([33,249,4,1,0,0,transparent,0])
                descriptor=bytes([44])+struct.pack("<HHHHB",0,0,w,h,(128|depth if local else 0)|(64 if interlace else 0))
                if interlace:ordered=[v for first,step in ((0,8),(4,8),(2,4),(1,2)) for y in range(first,h,step) for v in rows[y]]
                else:ordered=[v for row in rows for v in row]
                if compressed is None:compressed,free=gif_lzw(ordered,minimum)
                else:free=-1
                sub=b"".join(bytes([len(compressed[i:i+split])])+compressed[i:i+split] for i in range(0,len(compressed),split))+b"\x00"
                return header+before+gce+descriptor+(colors if local else b"")+bytes([minimum])+sub+after+b";",free
            def gif_rgba(rows,palette,transparent=None):
                return [len(rows[0]),len(rows),*[v for row in rows for idx in row for v in ((0,0,0,0) if idx==transparent else (*palette[idx],255))]]
            def gf(name,data):return {"name":name,"mimeType":"image/gif","buffer":data}
            basic_palette=[(255,0,0),(0,255,0),(0,0,255),(255,255,0)]
            kw_rows=[[0,1,0,1,0,1,0]]
            kw,_=gif_file(kw_rows,basic_palette,version=b"GIF87a",compressed=gif_pack([(4,3),(0,3),(1,3),(6,3),(8,4),(5,4)]),split=1)
            local_rows=[[(x+y)%4 for x in range(3)] for y in range(9)]
            local_gif,_=gif_file(local_rows,basic_palette,local=True,interlace=True,transparent=2,before=bytes([33,254,3,65,66,67,0]))
            palette256=[(i,(i*37)&255,(i*73)&255) for i in range(256)]
            rng=random.Random(21337)
            dictionary_rows=[[rng.randrange(256) for x in range(128)] for y in range(64)]
            dictionary_gif,free=gif_file(dictionary_rows,palette256,split=31)
            assert free==4096,"fixture must fill the 12-bit dictionary"
            fixtures=[
                ("kw.gif",kw,gif_rgba(kw_rows,basic_palette)),
                ("local.gif",local_gif,gif_rgba(local_rows,basic_palette,2)),
                ("dict.gif",dictionary_gif,gif_rgba(dictionary_rows,palette256))]
            for name,data,expected in fixtures:
                assert await full_pixels(data,"image/gif")==expected,("independent native fixture decode",name)
            await fmt_select.select_option(fmt_png);await max_side.fill("")
            await file_input.set_input_files([gf(name,data) for name,data,_ in fixtures])
            await start.click()
            await expect(page.get_by_role("status").filter(has_text="Ready to save: 3 · Failed: 0")).to_be_visible()
            gif_outputs={}
            for name,_,expected in fixtures:
                fn=name.removesuffix(".gif")+".png";gif_outputs[fn]=await save(fn)
                assert await full_pixels(gif_outputs[fn],fmt_png)==expected,("actual app output",fn)
            with ZipFile(io.BytesIO(await save("galaxy-images.zip"))) as z:
                assert set(z.namelist())==set(gif_outputs) and all(z.read(n)==b for n,b in gif_outputs.items())
            print("GIF87a KwKwK, GIF89a local table / transparency / interlace, 12-bit deferred clear: exact pixel and ZIP results",flush=True)
            # Same transparent still -> BMP/JPEG white and WebP binary-alpha.
            half_rows=[[0]*16+[2]*16 for _ in range(16)]
            half,_=gif_file(half_rows,basic_palette,transparent=2,interlace=True)
            for fmt,ext in (("image/bmp","bmp"),("image/jpeg","jpg"),("image/webp","webp")):
                await file_input.set_input_files([gf("half.gif",half)])
                await fmt_select.select_option(fmt);await max_side.fill("9" if fmt!="image/bmp" else "")
                await start.click()
                await expect(page.get_by_role("status").filter(has_text="Ready to save: 1 · Failed: 0")).to_be_visible()
                out=await save("half."+ext)
                if fmt=="image/bmp":
                    w,h,rows=bmp_pixels(out)
                    assert (w,h)==(32,16) and rows[8][7]==(255,0,0) and rows[8][28]==(255,255,255)
                else:
                    pixels=await inspect(out,fmt)
                    assert pixels[:2]==[9,5]
                    assert all(v>=245 for v in pixels[2:]) if fmt=="image/jpeg" else pixels[-1]==0
            # Animated, unknown rendering, malformed LZW and partial-screen
            # files are rejected independently, with a valid still in the batch.
            tiny,_=gif_file([[0]],basic_palette)
            frame=tiny[13+3*len(basic_palette):-1]
            animated=tiny[:-1]+bytes([33,249,4,0,0,0,0,0])+frame+b";"
            loop,_=gif_file([[0]],basic_palette,before=bytes([33,255,11])+b"NETSCAPE2.0"+bytes([3,1,0,0,0]))
            unknown,_=gif_file([[0]],basic_palette,before=bytes([33,0x99,0]))
            missing_end,_=gif_file([[0]],basic_palette,compressed=gif_pack([(4,3),(0,3)]))
            bad_code,_=gif_file([[0]],basic_palette,compressed=gif_pack([(4,3),(7,3),(5,3)]))
            overrun,_=gif_file([[0]],basic_palette,compressed=gif_pack([(4,3),(0,3),(1,3),(5,3)]))
            partial=bytearray(kw);struct.pack_into("<H",partial,6,8)
            bads=[gf("animated.gif",animated),gf("loop.gif",loop),gf("unknown.gif",unknown),gf("missing-end.gif",missing_end),
                gf("bad-code.gif",bad_code),gf("overrun.gif",overrun),gf("partial.gif",bytes(partial))]
            await file_input.set_input_files([*bads,gf("valid.gif",tiny)])
            await fmt_select.select_option(fmt_png);await max_side.fill("");await start.click()
            await expect(page.get_by_role("status").filter(has_text="Ready to save: 1 · Failed: 7")).to_be_visible()
            await expect(page.get_by_text("animated.gif · Animated images are not converted.",exact=True)).to_be_visible()
            await expect(page.get_by_text("loop.gif · Animated images are not converted.",exact=True)).to_be_visible()
            await expect(page.locator("main a[download]")).to_have_count(1)
            assert await full_pixels(await save("valid.png"),fmt_png)==gif_rgba([[0]],basic_palette)
            giant=bytearray(tiny);struct.pack_into("<H",giant,6,8193)
            await file_input.set_input_files([gf("trailer.gif",tiny[:-1]),gf("palette.gif",tiny[:17]),gf("giant.gif",bytes(giant))])
            await start.click()
            await expect(page.get_by_role("status").filter(has_text="Ready to save: 0 · Failed: 3")).to_be_visible()
            await expect(page.locator("main a[download]")).to_have_count(0)
            # Hold the decoder's first cooperative yield while another true UI
            # Stop click cancels the task; do not rely on a fixed timing race.
            big_gif,_=gif_file([[0]*512 for _ in range(512)],basic_palette,split=255)
            await page.evaluate("""()=>{
                window.__gifRead=Blob.prototype.arrayBuffer;
                Blob.prototype.arrayBuffer=async function(...args){
                    const bytes=await window.__gifRead.apply(this,args);
                    if(this instanceof File&&this.name==='large.gif'){
                        const timer=window.setTimeout;
                        window.setTimeout=function(fn,delay,...rest){
                            window.setTimeout=timer;
                            if(delay===0){window.__gifContinue=()=>fn(...rest);return 0}
                            return timer(fn,delay,...rest)
                        }
                    }
                    return bytes
                }
            }""")
            await file_input.set_input_files([gf("large.gif",big_gif)])
            await start.click()
            await page.wait_for_function("typeof window.__gifContinue === 'function'")
            await page.get_by_role("button",name="Stop",exact=True).click()
            await page.evaluate("()=>window.__gifContinue()")
            await expect(page.get_by_role("status").filter(has_text="Stopped")).to_be_visible()
            await expect(page.locator("main a[download]")).to_have_count(0)
            await page.evaluate("()=>Blob.prototype.arrayBuffer=window.__gifRead")
            await max_side.fill("31");await start.click()
            await expect(page.get_by_role("status").filter(has_text="Ready to save: 1 · Failed: 0")).to_be_visible()
            p=await inspect(await save("large.png"),fmt_png)
            assert p==[31,31,255,0,0,255],p
            probe=await page.evaluate("window.__saveProbe")
            assert len(probe["times"])==48,probe
            shortest=min(b-a for a,b in zip(probe["times"],probe["times"][1:]))
            assert shortest>=145,probe
            print("GIF all 4 output paths, 10 rejected inputs, partial-screen and animation refusal, cooperative Stop/retry; 48 paced desktop saves",flush=True)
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
                await page.get_by_role("combobox").select_option("image/png")
                assert await page.get_by_role("combobox").locator("option").evaluate_all(
                    "options => options.map(option => option.value)"
                ) == ["image/png", "image/jpeg", "image/webp", "image/bmp", "image/tiff"]
                await page.get_by_role("combobox").select_option("image/tiff")
                await expect(page.locator('input[name="image-tiff-samples"]')).to_have_count(2)
                await expect(page.locator('input[name="image-tiff-samples"][value="4"]')).to_be_checked()
                await page.get_by_role("combobox").select_option("image/png")
                await expect(page.locator("input[type=file]")).to_have_attribute("accept",re.compile(r"\.gif"))
                gif_note={"en":"GIF input supports one full-canvas still frame","zh":"GIF 输入支持带调色板",
                    "zh-tw":"GIF 輸入支援帶調色盤","ja":"GIF 入力は色テーブル付き","es":"La entrada GIF admite un único fotograma","ru":"Входной GIF: один статичный кадр"}
                await check_disclosure(page,loc,gif_note[loc],screens)
                assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                await page.locator("#image-maximum-side").fill("")
                await file_input.set_input_files([gf("local.gif",local_gif)])
                start_labels={"en":"Convert images","zh":"转换图片","zh-tw":"轉換圖片","ja":"変換する","es":"Convertir imágenes","ru":"Преобразовать"}
                await page.get_by_role("button",name=start_labels[loc],exact=True).click()
                await expect(page.locator('main a[download="local.png"]')).to_be_visible()
                assert await full_pixels(await save("local.png"),fmt_png)==gif_rgba(local_rows,basic_palette,2)
                assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            assert not errors, errors
            assert not [r for r in requests if r[0]!="GET"],requests
            print(json.dumps({"batch":"20 legacy input/output combinations (PNG/JPEG/WebP/BMP, GIF input), fifth TIFF format and controls verified in all six locales; full TIFF pixel acceptance in dedicated smoke, actual bytes and pixels checked","bmp":"24-bit BI_RGB/40-byte header, both row directions, strict padding/offsets and white background, cancel/retry","save":"48 desktop + 8 narrow-screen actual downloads; byte verified","gif":"single full-canvas GIF87a/89a still, validated LZW and palettes, interlace/transparent, 10 invalid inputs rejected, cancel/retry","invalid":"isolated per file","cancelRetry":True,"resize":"portrait/landscape/EXIF orientation, nearest-pixel, no upscale, limits","quality_bytes_1_vs_100":quality_bytes,"native_save_pacing":{"rapidDuplicatePrevented":True,"keyboard":True,"minimum_desktop_interval_ms":shortest},"discovery":"real desktop and mobile menus","locales":6,"pageErrors":errors,"uploads":0},ensure_ascii=False))
        finally:
            await ctx.close()
            await browser.close()

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--origin",required=True)
    parser.add_argument("--chromium")
    parser.add_argument("--screens",type=Path)
    options=parser.parse_args()
    asyncio.run(run(options.origin.rstrip("/"),options.chromium,options.screens))
