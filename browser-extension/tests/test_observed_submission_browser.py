"""Real Chromium hover controls and candidate UI, with the deterministic
browser API adapter from the candidate submission smoke. No external or peer
traffic; actual browser-saved fixture PNGs are compared byte-for-byte.
"""
from __future__ import annotations

from hashlib import sha256
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

import test_candidate_submission_browser as fixture
from test_history_browser import shadow_node, node_value, click_node

fixture.HARNESS = fixture.HARNESS.replace(
    "subLog,navigate:publish,hold()", "subLog,send,navigate:publish,hold()"
).replace("  fixture.open();", """
  await new Promise((resolve,reject)=>{
    const script=document.createElement("script");script.src="/source/element-actions.js";
    script.onload=resolve;script.onerror=reject;document.head.append(script);
  });
  fixture.open();
""")
HOVER = "galaxy-media-element-actions-host"


class Handler(fixture.Handler):
    def do_GET(self):
        if urlsplit(self.path).path == "/source/element-actions.js":
            data = (fixture.EXTENSION / "element-actions.js").read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/javascript")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        super().do_GET()


def main():
    out = Path(os.environ.get("GALAXY_QA_ARTIFACTS", "artifacts/extension-product/observed-submission"))
    out.mkdir(parents=True, exist_ok=True)
    red = os.environ.get("GALAXY_PROVE_PRE_FIX") == "1"
    results = []
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server, TemporaryDirectory() as tmp, sync_playwright() as p:
        Thread(target=server.serve_forever, daemon=True).start()
        origin = f"http://127.0.0.1:{server.server_port}"
        browser = p.chromium.launch(executable_path=os.environ.get("GALAXY_QA_CHROMIUM"), headless=True)
        try:
            for case in ("stale-route-hover", "same-route-swapped-source", "single-then-batch",
                         "old-page-observed-message", "observed-overlap"):
                context = browser.new_context(accept_downloads=True, viewport={"width": 1280, "height": 800})
                try:
                    page = context.new_page()
                    downloads, errors = [], []
                    page.on("download", lambda d: downloads.append(d))
                    page.on("pageerror", lambda err: errors.append(str(err)))
                    page.goto(origin)
                    page.wait_for_function("!!window.fixture")
                    cdp = context.new_cdp_session(page)
                    cdp.send("DOM.enable")

                    def node(selector, host=fixture.HOST):
                        return shadow_node(cdp, host, selector)

                    def value(selector, function, host=fixture.HOST):
                        return node_value(cdp, node(selector, host), function)

                    def click(selector, host=fixture.HOST):
                        control = node(selector, host)
                        assert control, (case, selector)
                        click_node(page, cdp, control)

                    def status(host=fixture.HOST):
                        return value(".status", "function(){return this.textContent}", host)

                    def until(predicate, label):
                        for _ in range(100):
                            if predicate():
                                return
                            page.wait_for_timeout(100)
                        raise AssertionError(label)

                    def submitted():
                        return page.evaluate("fixture.subLog")

                    until(lambda: node(".status") and "已加载 2" in status(), "candidate listing")
                    if case in ("stale-route-hover", "same-route-swapped-source"):
                        click(".header button")
                        page.evaluate("""()=>{
                          const img=document.createElement('img');img.id='current';img.src='/a-1.png';
                          img.style.cssText='position:fixed;left:70px;top:200px;width:240px;height:240px';
                          document.body.append(img);
                        }""")
                        page.wait_for_function("document.querySelector('#current').naturalWidth===96")
                        page.mouse.move(100, 240)
                        until(lambda: node(".tray:not([hidden]) button:first-child", HOVER), "hover tray")
                        if case == "stale-route-hover":
                            page.evaluate("fixture.navigate('b')")
                        page.evaluate("document.querySelector('#current').src='/b-1.png'")
                        page.wait_for_function("document.querySelector('#current').currentSrc.endsWith('/b-1.png') && document.querySelector('#current').naturalWidth===96")
                        click(".tray button:first-child", HOVER)
                        until(lambda: "已开始" in status(HOVER) if red else "已变化" in status(HOVER), "stale hover receipt")
                        expected = ["/a-1.png"] if red else []
                        assert submitted() == expected, (case, submitted())
                        page.screenshot(path=str(out / f"{case}-stale.png"))
                        if not red:
                            # A fresh hover must still work. Do not accidentally
                            # disable the feature while rejecting stale snapshots.
                            page.mouse.move(20, 500)
                            page.wait_for_timeout(250)
                            page.mouse.move(100, 240)
                            until(lambda: node(".tray:not([hidden]) button:first-child", HOVER), "fresh hover tray")
                            click(".tray button:first-child", HOVER)
                            until(lambda: "已开始" in status(HOVER), "fresh hover receipt")
                            expected = ["/b-1.png"]
                        text = status(HOVER)
                    elif case == "single-then-batch":
                        click(".toolbar button:first-of-type")
                        click(".row:first-child .actions button:first-child")
                        until(lambda: "已创建" in status(), "single receipt")
                        assert value(".toolbar button.primary", "function(){return this.textContent}") == f"批量下载 {2 if red else 1}"
                        click(".toolbar button.primary")
                        until(lambda: "已启动" in status(), "batch receipt")
                        expected = ["/a-1.png", "/a-1.png", "/a-2.png"] if red else ["/a-1.png", "/a-2.png"]
                        text = status()
                    elif case == "old-page-observed-message":
                        old = page.url
                        receipt = page.evaluate("""async old=>{
                          await fixture.navigate('b');
                          return fixture.send({type:'galaxy:download-observed',pageUrl:old,candidate:{
                            url:location.origin+'/a-1.png',mediaKind:'image',source:'dom-current-src',pageUrl:old
                          }});
                        }""", old)
                        assert receipt["ok"] is red, receipt
                        expected = ["/a-1.png"] if red else []
                        text = json.dumps(receipt, ensure_ascii=False)
                    else:
                        click(".toolbar button:first-of-type")
                        page.evaluate("fixture.hold()")
                        click(".toolbar button.primary")
                        until(lambda: submitted() == ["/a-1.png"], "first pending")
                        page.evaluate("""()=>{
                          window.overlap=fixture.send({type:'galaxy:download-observed',pageUrl:location.href,
                            candidate:{url:location.origin+'/a-1.png',mediaKind:'image',
                            source:'dom-current-src',pageUrl:location.href}});
                        }""")
                        if red:
                            until(lambda: len(submitted()) == 2, "overlap admitted")
                            page.evaluate("fixture.release()")
                            receipt = page.evaluate("overlap")
                        else:
                            receipt = page.evaluate("overlap")
                            assert submitted() == ["/a-1.png"], submitted()
                            page.evaluate("fixture.release()")
                        assert receipt["ok"] is red, receipt
                        until(lambda: "已启动" in status(), "batch receipt")
                        expected = ["/a-1.png", "/a-1.png", "/a-2.png"] if red else ["/a-1.png", "/a-2.png"]
                        text = json.dumps(receipt, ensure_ascii=False)
                    assert submitted() == expected, (case, submitted(), expected)
                    until(lambda: len(downloads) == len(expected), "actual browser download count")
                    received = []
                    for index, download in enumerate(downloads):
                        target = Path(tmp) / f"{case}-{index}.png"
                        download.save_as(target)
                        data = target.read_bytes()
                        path = urlsplit(download.url).path
                        assert data == fixture.ASSETS[path], (path, len(data))
                        received.append({"path": path, "size": len(data), "sha256": sha256(data).hexdigest()})
                    page.screenshot(path=str(out / f"{case}.png"))
                    assert not errors, errors
                    result = {"case": case, "submissions": submitted(), "downloads": received, "status": text}
                    results.append(result)
                    print(json.dumps(result, ensure_ascii=False), flush=True)
                finally:
                    context.close()
        finally:
            browser.close()
            server.shutdown()
    assert len(results) == 5
    (out / "report.json").write_text(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
