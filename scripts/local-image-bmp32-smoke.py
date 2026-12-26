"""Real browser BMP24/BMP32 conversion, strict V5 round-trip and alpha checks.
Uses self-generated PNG/BMP; optional actual Filee-produced legal fixture.
"""
import argparse
import hashlib
import io
import json
import struct
import zipfile
from importlib import import_module
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright, expect

helper=import_module("local-image-layout-smoke")
png,read_png,read_bmp=helper.png,helper.read_png,helper.read_bmp
LABELS={
 "en":("Convert images","BMP color depth"),"zh":("转换图片","BMP 色彩位深"),
 "zh-tw":("轉換圖片","BMP 色彩位元深度"),"ja":("変換する","BMP の色深度"),
 "es":("Convertir imágenes","Profundidad de color BMP"),"ru":("Преобразовать","Глубина цвета BMP"),
}
ALPHAS=(0,1,63,127,128,191,254,255)
ROWS=[sum(([(173,37,219,a)]*4 for a in ALPHAS),[]) for _ in range(4)]
PNG=png(ROWS)
MASKS=(0x00ff0000,0x0000ff00,0x000000ff,0xff000000)


def make_bmp32(rows,top_down=False):
    # Independent standards-based fixture writer, not product code.
    w,h=len(rows[0]),len(rows)
    out=bytearray(138+w*h*4)
    struct.pack_into("<2sIHHI",out,0,b"BM",len(out),0,0,138)
    struct.pack_into("<IiiHHIIiiII",out,14,124,w,-h if top_down else h,1,32,3,w*h*4,0,0,0,0)
    struct.pack_into("<5I",out,54,*MASKS,0x73524742)
    struct.pack_into("<I",out,122,4)
    for y,row in enumerate(rows if top_down else rows[::-1]):
        for x,(r,g,b,a) in enumerate(row):
            out[138+(y*w+x)*4:142+(y*w+x)*4]=bytes((b,g,r,a))
    return bytes(out)


def read_bmp32(raw):
    signature,length,reserved_a,reserved_b,offset=struct.unpack_from("<2sIHHI",raw,0)
    header,w,sh,p,bits,compression,image_size,xppm,yppm,colors,important=struct.unpack_from("<IiiHHIIiiII",raw,14)
    assert signature==b"BM" and length==len(raw) and reserved_a==reserved_b==0 and offset==138
    assert header==124 and w>0 and sh!=0 and p==1 and bits==32 and compression==3 and colors==important==0
    assert struct.unpack_from("<5I",raw,54)==(*MASKS,0x73524742)
    assert struct.unpack_from("<3I",raw,126)==(0,0,0)
    h=abs(sh);assert image_size==w*h*4 and len(raw)==138+image_size
    def pixel(x,y):
        k=offset+((y if sh<0 else h-1-y)*w+x)*4
        b,g,r,a=raw[k:k+4]
        return r,g,b,a
    return [[pixel(x,y) for x in range(w)] for y in range(h)]


def visible_error(rows,expected):
    assert len(rows)==len(expected) and all(len(a)==len(b) for a,b in zip(rows,expected))
    maximum=0
    for a,b in zip(rows,expected):
        for got,want in zip(a,b):
            assert got[3]==want[3]
            for matte in (0,255):
                for channel in range(3):
                    g=round((got[channel]*got[3]+matte*(255-got[3]))/255)
                    w=round((want[channel]*want[3]+matte*(255-want[3]))/255)
                    maximum=max(maximum,abs(g-w))
    return maximum


def run(args):
    origin=args.origin.rstrip("/")
    # Actual Filee 2.8.0 output can be supplied from separately verified offline benchmark.
    foreign_path=Path(args.filee) if args.filee else Path(__file__).resolve().parents[1]/"fixtures/filee-2.8.0-alpha-bmp32.bmp"
    foreign=foreign_path.read_bytes()
    if not args.filee:assert hashlib.sha256(foreign).hexdigest()=="66e55930789f1e382f0c39653784d93c16d4f502894a15c58354fecead3a094e"
    assert read_bmp32(foreign)==ROWS
    out=args.screens
    out.mkdir(parents=True,exist_ok=True)

    with sync_playwright() as p:
        launch={}
        if args.chromium:launch["executable_path"]=args.chromium
        if args.browser=="chromium":
            launch["args"]=["--no-proxy-server","--disable-background-networking","--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1"]
        browser=getattr(p,args.browser).launch(**launch)
        for lang,width in [("en",1366)]+[(locale,320) for locale in LABELS]:
            ctx=browser.new_context(viewport={"width":width,"height":844},accept_downloads=True,service_workers="block")
            errors=[];uploads=[];records=[]
            def route(r):
                if r.request.method not in ("GET","HEAD"): uploads.append(r.request.url);r.abort()
                elif not r.request.url.startswith((origin+"/","blob:","data:")) or r.request.url.startswith(origin+"/api/"):r.abort()
                else:r.continue_()
            ctx.route("**/*",route)
            page=ctx.new_page();page.on("pageerror",lambda e:errors.append(str(e)))
            try:
                page.goto(origin+"/"+lang+"/image-converter",wait_until="domcontentloaded")
                picker=page.locator("input[type=file]");fmt=page.locator("main select").first
                convert=page.get_by_role("button",name=LABELS[lang][0],exact=True)
                expect(picker).to_be_enabled(timeout=25000)
                def shot(label,element=None):
                    if element:element.scroll_into_view_if_needed()
                    page.screenshot(path=str(out/f"{lang}-{width}-{label}.png"))
                def select(name,data,mime="image/png"):
                    picker.set_input_files({"name":name,"mimeType":mime,"buffer":data})
                def save(name):
                    link=page.locator(f'main a[download="{name}"]')
                    expect(link).to_have_attribute("aria-disabled","false",timeout=25000)
                    expected=link.evaluate("""async e=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',await (await fetch(e.href)).arrayBuffer())),n=>n.toString(16).padStart(2,'0')).join('')""")
                    with page.expect_download(timeout=30000) as event:link.click()
                    d=event.value
                    assert d.suggested_filename==name
                    data=Path(d.path()).read_bytes();assert expected==hashlib.sha256(data).hexdigest()
                    records.append({"download":name,"bytes":len(data),"sha256":expected})
                    if width==1366:
                        products=out/"downloaded-files";products.mkdir(exist_ok=True)
                        (products/f"{len(records):02d}-{name}").write_bytes(data)
                    return data
                select("alpha.png",PNG)
                fmt.select_option("image/bmp")
                depth=page.get_by_role("group",name=LABELS[lang][1],exact=True)
                expect(depth).to_be_visible()
                expect(depth.locator('input[value="24"]')).to_be_checked()
                if width==1366:
                    convert.click();legacy=save("alpha.bmp")
                    assert len(legacy)==438 and all(x[3]==255 for row in read_bmp(legacy) for x in row)
                choice=depth.locator('input[value="32"]')
                choice.focus();page.keyboard.press("Space");expect(choice).to_be_checked()
                assert page.locator('main a[download]').count()==0
                shot("alpha-choice",depth)
                convert.click();alpha=save("alpha.bmp")
                assert visible_error(read_bmp32(alpha),ROWS)<=2
                shot("alpha-export",page.locator('[download="alpha.bmp"]'))
                if width==1366:
                    # Re-import exact own output and official Filee-generated source.
                    select("own.bmp",alpha,"image/bmp");convert.click();assert save("own.bmp")==alpha
                    select("foreign.bmp",foreign,"image/bmp");convert.click();other=save("foreign.bmp")
                    assert read_bmp32(other)==read_bmp32(foreign), "round-trip must preserve hidden RGB too"
                    shot("foreign-32-roundtrip",page.locator('[download="foreign.bmp"]'))
                    fmt.select_option("image/png");convert.click()
                    decoded=save("foreign.png");assert visible_error(read_png(decoded),ROWS)<=2
                    shot("foreign-to-png",page.locator('[download="foreign.png"]'))
                    # Top-down import; exact no-resize canonical output, no native BMP alpha dependency.
                    fmt.select_option("image/bmp")
                    top=make_bmp32(ROWS,True);select("top.bmp",top,"image/bmp");convert.click()
                    assert read_bmp32(save("top.bmp"))==ROWS
                    # Exact fit creates transparent margins; matte makes a true opaque 32-bit output.
                    select("alpha.png",PNG)
                    page.locator('input[name=image-resize-mode][value=contain]').check()
                    page.locator('#image-target-width').fill('36');page.locator('#image-target-height').fill('8')
                    convert.click();fit=read_bmp32(save("alpha.bmp"))
                    assert len(fit)==8 and len(fit[0])==36 and all(v[3]==0 for v in fit[0])
                    assert visible_error([r[2:34] for r in fit[2:6]],ROWS)<=2
                    page.locator('input[name=image-background-mode][value=solid]').check()
                    assert page.locator('main a[download]').count()==0
                    page.locator('#image-background-hex').fill('#204060');convert.click()
                    matte=read_bmp32(save("alpha.bmp"));assert all(v[3]==255 for row in matte for v in row) and matte[0][0]==(32,64,96,255)
                    shot("opaque-custom-matte",page.locator('[download="alpha.bmp"]'))
                    # Restore prior format/default exactly.
                    page.locator('input[name=image-resize-mode][value=long-edge]').check()
                    page.locator('input[name=image-background-mode][value=default]').check()
                    depth.locator('input[value="24"]').check()
                    assert page.locator('main a[download]').count()==0
                    convert.click();assert save("alpha.bmp")==legacy
                    shot("legacy-restored",page.locator('[download="alpha.bmp"]'))
                    # Mixed good same-name files and bad V5 header envelopes.
                    depth.locator('input[value="32"]').check()
                    valid=make_bmp32(ROWS)
                    bad=[]
                    for name,field,value in [("bad-mask.bmp",66,0),("bad-profile.bmp",126,138),("bad-size.bmp",34,4),("bad-width.bmp",18,8193)]:
                        raw=bytearray(valid);struct.pack_into("<I",raw,field,value);bad.append({"name":name,"mimeType":"image/bmp","buffer":bytes(raw)})
                    picker.set_input_files([{"name":"same.bmp","mimeType":"image/bmp","buffer":valid},
                        {"name":"same.bmp","mimeType":"image/bmp","buffer":make_bmp32([[(10,20,30,128)]*32 for _ in range(4)])},*bad])
                    convert.click()
                    a=save("same.bmp");b=save("same (2).bmp");z=save("galaxy-images.zip")
                    assert read_bmp32(a)==ROWS and read_bmp32(b)==[[(10,20,30,128)]*32 for _ in range(4)]
                    with zipfile.ZipFile(io.BytesIO(z)) as zip_file:
                        assert zip_file.testzip() is None and zip_file.namelist()==["same.bmp","same (2).bmp"]
                        assert zip_file.read("same.bmp")==a and zip_file.read("same (2).bmp")==b
                    for row in bad:assert page.locator(f'main a[download="{row["name"]}"]').count()==0
                    shot("mixed-batch",page.locator('[download="galaxy-images.zip"]'))
                assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
                assert not errors and not uploads,(errors,uploads)
                report={"browser":args.browser,"version":browser.version,"locale":lang,"width":width,"downloads":records,"foreignFixtureSha":hashlib.sha256(foreign).hexdigest(),"uploads":len(uploads),"pageErrors":len(errors)}
                (out/f"{lang}-{width}.json").write_text(json.dumps(report,ensure_ascii=False,indent=2))
                print(json.dumps(report,ensure_ascii=False),flush=True)
            finally:ctx.close()
        browser.close()


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--origin",required=True);parser.add_argument("--screens",type=Path,required=True)
    parser.add_argument("--browser",choices=("chromium","firefox","webkit"),default="chromium")
    parser.add_argument("--chromium");parser.add_argument("--filee")
    args=parser.parse_args()
    u=urlsplit(args.origin)
    if u.scheme not in ("http","https") or u.hostname not in ("127.0.0.1","localhost","::1") or u.username or u.password or u.query or u.fragment or u.path not in ("","/"):parser.error("loopback required")
    if args.chromium and args.browser!="chromium":parser.error("--chromium only applies to Chromium")
    run(args)
