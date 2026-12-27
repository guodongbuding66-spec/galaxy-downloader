"""Test GUI batch collection -> ZIP -> disconnected HTML reader on synthetic images and text.

Pass the URL of a local production build (loopback only). External requests
are blocked; the parser and images are fulfilled with deterministic fixtures.
"""
import argparse
import asyncio
import csv
import io
import hashlib
import json
from pathlib import Path
import struct
import tempfile
from urllib.parse import parse_qs, urlsplit
import zipfile
import zlib

from playwright.async_api import async_playwright, expect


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
                ("en", 1280, ("Batch captions & media collection", "Collect", "Export ZIP", "Offline collection", "Public static main/article text extracted (dynamic content not verified)", "Summary only — full article body not confirmed")),
                ("zh", 320, ("批量文案与图文采集", "开始采集", "整套 ZIP 归档", "离线图文集", "已提取公开静态正文（main/article），未核验动态内容", "仅摘要，未确认完整正文")),
                ("zh-tw", 320, ("批次擷取文案與媒體", "開始擷取", "匯出 ZIP", "離線圖文集", "已擷取公開靜態正文（main/article），未核驗動態內容", "僅摘要，未確認完整正文")),
                ("ja", 320, ("キャプションとメディアの一括収集", "収集開始", "ZIP で書き出す", "オフラインコレクション", "公開静的ページの main/article 本文を抽出（動的内容は未確認）", "要約のみ — 記事の全文は未確認")),
                ("es", 320, ("Recopilación de textos y archivos por lotes", "Recopilar", "Exportar ZIP", "Colección sin conexión", "Texto público estático main/article extraído (contenido dinámico sin verificar)", "Solo resumen — no se confirmó el texto completo")),
                ("ru", 320, ("Пакетный сбор текстов и медиафайлов", "Начать сбор", "Экспорт ZIP", "Офлайн-коллекция", "Извлечён открытый статический текст main/article (динамическое содержимое не проверено)", "Только краткое описание — полный текст не подтверждён")),
            ]:
                data=make_png()
                post="https://fixture.invalid/article"
                second="https://fixture.invalid/second"
                third="https://fixture.invalid/unavailable"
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
                        assert source in (post,second,third)
                        if source==third:
                            return await route.fulfill(status=400, json={"success":False,"code":"BAD_REQUEST","error":"Synthetic parse error"})
                        await route.fulfill(json={"success":True,"data":{
                            "platform":"generic", "kind":"image","url":source,"title":"Offline A" if source==post else "Offline B",
                            "textContent":("Plain <literal> & proof. <script>window.fixtureMutation=1</script> " + "長文" * 1800 + " Alpha Pepper") if source==post else "ＢＥＴＡ 档案 Unique Apple",
                            "author":"Fixture writer" if source==second else None,
                            "textScope":"body" if source==post else "summary",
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
                await page.locator("#collection-links").fill(post+'\n'+second+'\n'+third)
                await page.get_by_role("button",name=labels[1],exact=True).click()
                rows=page.locator("[data-collection-row]")
                await expect(rows).to_have_count(3)
                await expect(rows.nth(0).get_by_text(labels[4],exact=True)).to_be_visible()
                await expect(rows.nth(1).get_by_text(labels[5],exact=True)).to_be_visible()
                assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                async with page.expect_download(timeout=30000) as csv_event:
                    await page.get_by_role("button",name="CSV",exact=True).click(timeout=20000)
                csv_download=await csv_event.value
                assert csv_download.suggested_filename=="galaxy-collection.csv"
                csv_rows=list(csv.DictReader(io.StringIO(Path(await csv_download.path()).read_text(encoding="utf-8-sig"))))
                assert [row["text_scope"] for row in csv_rows]==["body","summary",""]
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
                        assert labels[4] in reader and labels[5] in reader
                        assert json.loads(archive.read("001/metadata.json"))["textScope"]=="body"
                        assert json.loads(archive.read("002/metadata.json"))["textScope"]=="summary"
                        assert archive.read("002/caption.txt").decode().startswith(labels[5]+"\n\n")
                        assert [row["text_scope"] for row in csv.DictReader(io.StringIO(archive.read("collection.csv").decode("utf-8-sig")))]==["body","summary",""]
                        assert "002/caption.md" in archive.namelist()
                        report=json.loads(archive.read("archive-report.json"))
                        assert report["savedAssets"]==1 and len(report["failures"])==2,report
                        for name in archive.namelist():
                            assert not name.startswith('/') and '..' not in Path(name).parts
                        archive.extractall(folder.name)
                    await context.close()
                    offline=await browser.new_context(viewport={"width":width,"height":800},offline=True,service_workers="block")
                    communications=[]
                    offline.on("request", lambda req: communications.append(req.url) if req.url.startswith(("http:","https:")) else None)
                    reader_page=await offline.new_page()
                    reader_page.on("pageerror",lambda err: errors.append(str(err)))
                    await reader_page.goto((Path(folder.name)/'index.html').as_uri())
                    await expect(reader_page.locator("#offline-filters")).to_be_visible()
                    await expect(reader_page.get_by_role('heading',level=1,name=labels[3])).to_be_visible()
                    await expect(reader_page.locator('#toc-1 a')).to_be_visible()
                    await expect(reader_page.locator('#toc-2 a')).to_be_visible()
                    body_text=reader_page.locator('#entry-1 .body')
                    await expect(body_text).to_be_visible()
                    assert await body_text.evaluate("e=>{const r=document.createRange();r.selectNodeContents(e);const b=r.getBoundingClientRect();return b.width>0&&b.height>0&&e.scrollWidth<=e.clientWidth+1&&e.scrollHeight<=e.clientHeight+1}")
                    await expect(reader_page.locator("#entry-1").get_by_text(labels[4],exact=True)).to_be_visible()
                    await expect(reader_page.locator("#entry-2").get_by_text(labels[5],exact=True)).to_be_visible()
                    assert await reader_page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                    assert await reader_page.evaluate("window.fixtureMutation===undefined")
                    # English and simplified Chinese retain the exhaustive
                    # keyboard/search/CSP checks; the other four locales cover
                    # actual workbench, CSV, ZIP and narrow offline scope.
                    if lang not in ("en","zh"):
                        assert not communications and not errors and images==[original] and failed==[missing]
                        print(json.dumps({"lang":lang,"width":width,"scopeRows":3,"csvZipAndOfflineScope":True,"offlineNetworkRequests":0,"horizontalOverflow":0}),flush=True)
                        await offline.close()
                        continue
                    assert await reader_page.locator("#offline-visible-count").text_content()=="3"
                    query=reader_page.locator("#offline-query")
                    visible=reader_page.locator("#reader-entries > article:visible")
                    visible_toc=reader_page.locator("#reader-toc > li:visible")
                    async def matches(ids):
                        await expect(visible).to_have_count(len(ids))
                        await expect(visible_toc).to_have_count(len(ids))
                        assert await visible.evaluate_all("(els)=>els.map(e=>e.id)")==ids
                        assert await reader_page.locator("#offline-visible-count").text_content()==str(len(ids))
                        assert await reader_page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                    # Keyboard focus, checkbox via Space, combined filters, reset via Enter.
                    await reader_page.keyboard.press("Tab")
                    await expect(query).to_be_focused()
                    await query.fill(" ＢｅＴＡ  apple ")
                    await matches(["entry-2"])
                    await reader_page.keyboard.press("Tab")
                    await expect(reader_page.locator("#offline-failures")).to_be_focused()
                    await reader_page.keyboard.press("Space")
                    await matches([])
                    await expect(reader_page.locator("#offline-empty")).to_be_visible()
                    await reader_page.keyboard.press("Tab")
                    await expect(reader_page.locator("#offline-reset")).to_be_focused()
                    await reader_page.keyboard.press("Enter")
                    await expect(query).to_be_focused()
                    await matches(["entry-1","entry-2","entry-3"])
                    await query.fill("fixture.invalid/second")
                    await matches(["entry-2"])
                    await query.fill("fixture writer")
                    await matches(["entry-2"])
                    await query.fill("档案")
                    await matches(["entry-2"])
                    await query.fill("bad_request")
                    await matches(["entry-3"])
                    await query.fill("complete matching")
                    await matches(["entry-1"])
                    await query.fill("")
                    await reader_page.locator("#offline-failures").check()
                    await matches(["entry-1","entry-3"])
                    await reader_page.locator("#toc-3 a").focus()
                    await reader_page.keyboard.press("Enter")
                    await expect(reader_page.locator("#entry-3")).to_be_focused()
                    await reader_page.locator("#entry-3 summary").focus()
                    await reader_page.keyboard.press("Enter")
                    await expect(reader_page.locator("#entry-3 details li")).to_be_visible()
                    assert "BAD_REQUEST" in await reader_page.locator("#entry-3 details li").text_content()
                    await reader_page.locator("#offline-reset").click()
                    await matches(["entry-1","entry-2","entry-3"])
                    await query.fill("alpha PEPPER")
                    await matches(["entry-1"])
                    await reader_page.get_by_role("link",name="Offline A",exact=True).click()
                    picture=reader_page.locator("article img")
                    await picture.scroll_into_view_if_needed()
                    await picture.evaluate("(img) => img.decode()")
                    assert await picture.evaluate("(img) => img.naturalWidth")==2
                    assert await reader_page.locator('article').count()==3
                    assert await reader_page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                    assert await reader_page.locator("script").count()==1
                    assert await reader_page.locator("iframe,audio,video,form").count()==0
                    # A static reader remains readable even with JS disabled, and CSP rejects
                    # an unrelated inline script in an isolated synthetic copy.
                    static=await browser.new_context(viewport={"width":width,"height":800},offline=True,java_script_enabled=False)
                    static_page=await static.new_page()
                    await static_page.goto((Path(folder.name)/'index.html').as_uri())
                    await expect(static_page.locator("#offline-filters")).to_be_hidden()
                    await expect(static_page.locator("article:visible")).to_have_count(3)
                    await static.close()
                    probe=Path(folder.name)/'probe.html'
                    probe.write_text(reader.replace("</body>",'<script>document.body.dataset.fixtureProbe="ran"</script></body>'),encoding="utf-8")
                    await reader_page.goto(probe.as_uri())
                    await expect(reader_page.locator("#offline-filters")).to_be_visible()
                    assert await reader_page.evaluate("document.body.dataset.fixtureProbe===undefined")
                    assert not communications and not errors and images==[original] and failed==[missing],(communications,errors,images,failed)
                    print(json.dumps({"lang":lang,"width":width,"rows":3,"saved":1,"failed":2,"imageSHA256":hashlib.sha256(data).hexdigest(),
                                      "offlineWidth":2,"offlineNetworkRequests":0,"horizontalOverflow":0,"searchAndFailures":True,"noScriptFallback":True,"cspBlockedProbe":True}),flush=True)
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
