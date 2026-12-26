"""True browser downloads for the bounded TIFF RGB/RGBA local codec.
No third-party data or network; independent output parser checks complete samples.
"""
import argparse, hashlib, io, json, struct, zipfile
from importlib import import_module
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright, expect

bmp=import_module("local-image-bmp32-smoke")
ROWS,PNG=bmp.ROWS,bmp.PNG
LABELS={
 "en":("Convert images","TIFF color channels"),"zh":("转换图片","TIFF 色彩通道"),
 "zh-tw":("轉換圖片","TIFF 色彩通道"),"ja":("変換する","TIFFの色チャンネル"),
 "es":("Convertir imágenes","Canales de color TIFF"),"ru":("Преобразовать","Цветовые каналы TIFF"),
}
FIXTURES=Path(__file__).resolve().parents[1]/"fixtures"
FILEE_SHA={"alpha":"54c3d30a095f53a9f3d5be8d4f262f79852802c381a1a9a8542848c5e4db9fb1",
           "rgb":"198a8dd992df764aab3d56ae4c0750c65a7ceb6cc343ac9ba11de6dda439f44a",
           "random":"552c9bd33b4d8e62cf05a1af4ce7d16d1802d493fd1255e81661bcaa5808718e"}
RAW_RANDOM_SHA="3aab38934635b1eb3e5fd0a97c7701d855c8b8151c2d2c7ac312dc955beb0f73"
RGB_ROWS=[[(i*17%256,i*41%256,i*109%256,255) for i in range(y*9,(y+1)*9)] for y in range(5)]
sha=lambda raw:hashlib.sha256(raw).hexdigest()

def read_tiff(data):
    """Independent minimal uncompressed output parser; not a product codec."""
    assert data[:4]==b"II*\0"
    ifd=struct.unpack_from("<I",data,4)[0];assert ifd==8
    n=struct.unpack_from("<H",data,ifd)[0];assert n in (14,15)
    end=ifd+2+12*n+4;assert struct.unpack_from("<I",data,end-4)[0]==0
    tags={};areas=[(0,end)]
    for i in range(n):
        p=ifd+2+i*12
        tag,kind,count,offset=struct.unpack_from("<HHII",data,p)
        assert tag not in tags and count<=6
        size={3:2,4:4,5:8}[kind]*count
        start=p+8 if size<=4 else offset
        assert start+size<=len(data)
        if size>4:areas.append((start,start+size))
        if kind==5:vals=[struct.unpack_from("<II",data,start+j*8) for j in range(count)]
        else: vals=list(struct.unpack_from("<"+({3:"H",4:"I"}[kind])*count,data,start))
        tags[tag]=vals
    w,h=tags[256][0],tags[257][0];samples=tags[277][0]
    assert w>0 and h>0 and samples in (3,4)
    assert tags[258]==[8]*samples and tags[259]==[1] and tags[262]==[2] and tags[266]==[1]
    assert tags[274]==[1] and tags[278]==[h] and tags[284]==[1]
    assert tags[318]==[(3127,10000),(3290,10000)]
    assert tags[319]==[(x,10000) for x in (6400,3300,3000,6000,1500,600)]
    assert (tags[338]==[2] if samples==4 else 338 not in tags)
    offset=tags[273][0];size=w*h*samples
    assert tags[279]==[size] and offset+size==len(data)<=16*1024*1024
    areas.append((offset,len(data)));areas.sort()
    assert all(areas[i][1]==areas[i+1][0] for i in range(len(areas)-1))
    raw=data[offset:]
    rows=[[tuple(raw[(y*w+x)*samples:(y*w+x+1)*samples])+(255,)*(4-samples) for x in range(w)] for y in range(h)]
    return samples,rows,raw

def tag_field(data,tag):
    endian="<" if data[:2]==b"II" else ">"
    off=struct.unpack_from(endian+"I",data,4)[0]
    for i in range(struct.unpack_from(endian+"H",data,off)[0]):
        p=off+2+i*12
        if struct.unpack_from(endian+"H",data,p)[0]==tag:return p
    raise AssertionError(tag)

def assert_matte(data,matte):
    samples,rows,_=read_tiff(data);assert samples==3
    assert len(rows)==len(ROWS) and len(rows[0])==len(ROWS[0])
    error=max(abs(g[c]-round((s[c]*s[3]+matte[c]*(255-s[3]))/255)) for row,want in zip(rows,ROWS) for g,s in zip(row,want) for c in range(3))
    assert error<=2,error

def run(args):
    origin=args.origin.rstrip("/")
    foreign={k:(FIXTURES/f"filee-2.8.0-{k}.tiff").read_bytes() for k in FILEE_SHA}
    assert {k:sha(v) for k,v in foreign.items()}==FILEE_SHA
    filee_bmp=(FIXTURES/"filee-2.8.0-alpha-bmp32.bmp").read_bytes()
    assert bmp.read_bmp32(filee_bmp)==ROWS
    out=args.screens;out.mkdir(parents=True,exist_ok=True)
    with sync_playwright() as pw:
        launch={}
        if args.chromium:launch["executable_path"]=args.chromium
        if args.browser=="chromium":
            launch["args"]=["--no-proxy-server","--disable-background-networking","--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1"]
        browser=getattr(pw,args.browser).launch(**launch)
        for lang,width in [("en",1366)]+[(k,320) for k in LABELS]:
            prefix=f"{lang}-{width}";records=[];errors=[];uploads=[]
            ctx=browser.new_context(viewport={"width":width,"height":844},accept_downloads=True,service_workers="block")
            def route(r):
                if r.request.method not in ("GET","HEAD"):uploads.append(r.request.url);r.abort()
                elif not r.request.url.startswith((origin+"/","blob:","data:")) or r.request.url.startswith(origin+"/api/"):r.abort()
                else:r.continue_()
            ctx.route("**/*",route);page=ctx.new_page()
            page.on("pageerror",lambda e:errors.append(str(e)))
            try:
                page.goto(origin+"/"+lang+"/image-converter",wait_until="domcontentloaded")
                picker=page.locator('input[type=file]');fmt=page.locator("main select").first
                convert=page.get_by_role("button",name=LABELS[lang][0],exact=True)
                expect(picker).to_be_enabled(timeout=25000);assert ".tiff" in picker.get_attribute("accept")
                def shot(label,element=None):
                    if element is not None:element.scroll_into_view_if_needed()
                    page.screenshot(path=str(out/f"{prefix}-{label}.png"))
                def select(name,raw,mime="image/tiff"):picker.set_input_files({"name":name,"mimeType":mime,"buffer":raw})
                def save(name):
                    link=page.locator(f'main a[download="{name}"]')
                    expect(link).to_have_attribute("aria-disabled","false",timeout=25000)
                    expected=link.evaluate("""async e=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',await (await fetch(e.href)).arrayBuffer())),n=>n.toString(16).padStart(2,'0')).join('')""")
                    with page.expect_download(timeout=30000) as event:link.click()
                    d=event.value;assert d.suggested_filename==name
                    raw=Path(d.path()).read_bytes();assert sha(raw)==expected
                    directory=out/"downloaded-files"/prefix;directory.mkdir(parents=True,exist_ok=True)
                    filename=f"{len(records)+1:02d}-{name}";(directory/filename).write_bytes(raw)
                    records.append({"download":name,"file":f"downloaded-files/{prefix}/{filename}","bytes":len(raw),"sha256":expected})
                    return raw
                select("alpha.png",PNG,"image/png")
                fmt.select_option("image/tiff")
                group=page.get_by_role("group",name=LABELS[lang][1],exact=True)
                rgba=group.locator('input[value="4"]');rgb=group.locator('input[value="3"]')
                expect(rgba).to_be_checked();assert page.locator('#image-quality,#image-size-target').count()==0
                shot("channel-choice",group)
                convert.click();gen=save("alpha.tiff")
                assert read_tiff(gen)[0]==4 and bmp.visible_error(read_tiff(gen)[1],ROWS)<=2
                shot("rgba-result",page.locator('[download="alpha.tiff"]'))
                old=page.locator('[download="alpha.tiff"]').get_attribute('href')
                rgb.focus();page.keyboard.press("Space");expect(rgb).to_be_checked()
                assert page.locator('main a[download]').count()==0
                assert page.evaluate("async url=>{try{await fetch(url);return false}catch{return true}}",old)
                convert.click();opaque=save("alpha.tiff");assert_matte(opaque,(255,255,255))
                shot("rgb-result",page.locator('[download="alpha.tiff"]'))
                if width==1366:
                    page.locator('input[name=image-background-mode][value=solid]').check()
                    page.locator('#image-background-hex').fill('#204060')
                    convert.click();assert_matte(save("alpha.tiff"),(32,64,96))
                    shot("rgb-matte",page.locator('[download="alpha.tiff"]'))
                    page.locator('input[name=image-background-mode][value=default]').check()
                    rgba.check();select("foreign-alpha.tif",foreign["alpha"],"application/octet-stream")
                    convert.click();canonical=save("foreign-alpha.tiff")
                    assert read_tiff(canonical)[1]==ROWS
                    shot("filee-lzw",page.locator('[download="foreign-alpha.tiff"]'))
                    select("reimport.tiff",canonical);convert.click();assert save("reimport.tiff")==canonical
                    fmt.select_option("image/bmp");page.locator('input[name=image-bmp-depth][value="32"]').check()
                    select("foreign-alpha.tif",foreign["alpha"]);convert.click()
                    assert bmp.read_bmp32(save("foreign-alpha.bmp"))==ROWS
                    fmt.select_option("image/tiff");select("foreign-bmp.bmp",filee_bmp,"image/bmp")
                    convert.click();assert read_tiff(save("foreign-bmp.tiff"))[1]==ROWS
                    select("foreign-rgb.tiff",foreign["rgb"]);convert.click()
                    assert read_tiff(save("foreign-rgb.tiff"))[:2]==(4,RGB_ROWS)
                    rgb.check();convert.click();assert read_tiff(save("foreign-rgb.tiff"))[:2]==(3,RGB_ROWS)
                    rgba.check();select("foreign-random.tiff",foreign["random"]);convert.click()
                    random=save("foreign-random.tiff");assert sha(read_tiff(random)[2])==RAW_RANDOM_SHA
                    shot("filee-dictionary-reset",page.locator('[download="foreign-random.tiff"]'))
                    fmt.select_option("image/png");select("foreign-alpha.tif",foreign["alpha"]);convert.click()
                    assert bmp.visible_error(bmp.read_png(save("foreign-alpha.png")),ROWS)<=2
                    fmt.select_option("image/tiff");page.locator('input[name=image-resize-mode][value=contain]').check()
                    page.locator('#image-target-width').fill('36');page.locator('#image-target-height').fill('8')
                    convert.click();fit=read_tiff(save("foreign-alpha.tiff"))[1]
                    assert len(fit)==8 and len(fit[0])==36 and all(p[3]==0 for p in fit[0])
                    assert bmp.visible_error([r[2:34] for r in fit[2:6]],ROWS)<=2
                    shot("fit",page.locator('[download="foreign-alpha.tiff"]'))
                    page.locator('input[name=image-resize-mode][value=long-edge]').check()
                    bad=[]
                    for name,tag,value in [("bad-orientation.tiff",274,6),("bad-compression.tiff",259,8),("bad-alpha.tiff",338,1),("bad-profile.tiff",319,34675)]:
                        data=bytearray(foreign["alpha"]);p=tag_field(data,tag)
                        struct.pack_into("<H",data,p if name=="bad-profile.tiff" else p+8,value)
                        bad.append({"name":name,"mimeType":"image/tiff","buffer":bytes(data)})
                    picker.set_input_files([{"name":"same.tif","mimeType":"image/tiff","buffer":foreign["alpha"]},
                        {"name":"same.tif","mimeType":"image/tiff","buffer":foreign["rgb"]},*bad])
                    convert.click();a=save("same.tiff");b=save("same (2).tiff");z=save("galaxy-images.zip")
                    assert read_tiff(a)[1]==ROWS and read_tiff(b)[1]==RGB_ROWS
                    with zipfile.ZipFile(io.BytesIO(z)) as archive:
                        assert archive.testzip() is None and archive.namelist()==["same.tiff","same (2).tiff"]
                        assert archive.read("same.tiff")==a and archive.read("same (2).tiff")==b
                    for item in bad:assert page.locator(f'main a[download="{item["name"]}"]').count()==0
                    expect(convert).to_be_enabled(timeout=25000)
                    assert page.locator('main a[download]').count()==3
                    shot("batch-rejection",page.locator('[download="galaxy-images.zip"]'))
                    # Explicit cap must fail, never silently shrink or emit a misleading result.
                    select("alpha.png",PNG,"image/png")
                    page.locator('input[name=image-resize-mode][value=contain]').check()
                    page.locator('#image-target-width').fill('4096');page.locator('#image-target-height').fill('1024')
                    convert.click();expect(convert).to_be_enabled(timeout=25000)
                    assert page.locator('main a[download]').count()==0
                    expect(page.locator('main ul')).to_contain_text("exceeds the limit")
                    shot("output-cap",page.locator('main ul'))
                assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
                assert not errors and not uploads,(errors,uploads)
                report={"browser":args.browser,"version":browser.version,"locale":lang,"width":width,"downloads":records,"fileeSha":FILEE_SHA,"pageErrors":len(errors),"uploads":len(uploads)}
                (out/f"{prefix}.json").write_text(json.dumps(report,ensure_ascii=False,indent=2))
                print(json.dumps(report,ensure_ascii=False),flush=True)
            finally:ctx.close()
        browser.close()

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--origin",required=True);p.add_argument("--screens",type=Path,required=True)
    p.add_argument("--browser",choices=("chromium","firefox","webkit"),default="chromium");p.add_argument("--chromium")
    args=p.parse_args();u=urlsplit(args.origin)
    if u.scheme not in ("http","https") or u.hostname not in ("127.0.0.1","localhost","::1") or u.username or u.password or u.query or u.fragment or u.path not in ("","/"):p.error("loopback required")
    if args.chromium and args.browser!="chromium":p.error("--chromium only applies to Chromium")
    run(args)
