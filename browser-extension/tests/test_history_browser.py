"""Offline Chromium MV3 end-to-end: content-script downloads appear in the workbench.

Synthetic PNG fixture and a fresh profile only. No real providers, accounts, media
tracks, or OS save dialogs. The browser's actual download manager is exercised.
"""
from __future__ import annotations

import struct
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright


EXTENSION = Path(__file__).resolve().parents[1]
def png_chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


WIDTH, HEIGHT = 240, 160
PNG = (
    b"\x89PNG\r\n\x1a\n"
    + png_chunk(b"IHDR", struct.pack(">IIBBBBB", WIDTH, HEIGHT, 8, 2, 0, 0, 0))
    + png_chunk(b"IDAT", zlib.compress((b"\x00" + b"\x10\xad\x38" * WIDTH) * HEIGHT))
    + png_chunk(b"IEND", b"")
)


class Fixture(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/":
            mime, data = "text/html", b'<html><title>Galaxy QA</title><img alt="fixture" src="/capture.png"></html>'
        elif self.path == "/capture.png":
            mime, data = "image/png", PNG
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *_):
        pass


def shadow_node(cdp, host_id: str, selector: str) -> int:
    """Return a node from the actual closed Shadow DOM, or 0 before it exists."""
    root = cdp.send("DOM.getDocument", {"depth": -1, "pierce": True})["root"]
    host = cdp.send("DOM.querySelector", {"nodeId": root["nodeId"], "selector": "#" + host_id})["nodeId"]
    if not host:
        return 0
    # describeNode includes the closed shadow root without using page JS to
    # access ShadowRoot or depending on extension execution-context numbering.
    node = cdp.send("DOM.describeNode", {"nodeId": host, "depth": 1, "pierce": True})["node"]
    roots = node.get("shadowRoots", [])
    if not roots:
        return 0
    return cdp.send("DOM.querySelector", {"nodeId": roots[0]["nodeId"], "selector": selector})["nodeId"]


def node_value(cdp, node_id: int, function: str):
    obj = cdp.send("DOM.resolveNode", {"nodeId": node_id})["object"]["objectId"]
    try:
        return cdp.send("Runtime.callFunctionOn", {
            "objectId": obj, "functionDeclaration": function, "returnByValue": True,
        })["result"].get("value")
    finally:
        cdp.send("Runtime.releaseObject", {"objectId": obj})


def click_node(page, cdp, node_id: int):
    point = node_value(cdp, node_id, """function(){
        this.scrollIntoView({block:'nearest'});
        const r=this.getBoundingClientRect();
        return [r.x+r.width/2,r.y+r.height/2];
    }""")
    assert point, "candidate action has no visible hit point"
    page.mouse.click(*point)


def main():
    with ThreadingHTTPServer(("127.0.0.1", 0), Fixture) as server, TemporaryDirectory() as profile, sync_playwright() as p:
        Thread(target=server.serve_forever, daemon=True).start()
        context = p.chromium.launch_persistent_context(
            profile, channel="chromium", headless=True, accept_downloads=True,
            args=[f"--disable-extensions-except={EXTENSION}", f"--load-extension={EXTENSION}"],
            ignore_default_args=["--disable-extensions"],
        )
        try:
            worker = next(iter(context.service_workers), None) or context.wait_for_event("serviceworker")
            extension_id = urlsplit(worker.url).netloc
            options = context.new_page()
            options.goto(f"chrome-extension://{extension_id}/options.html")
            expect(options.locator("#status")).to_have_text("设置已加载。")
            page = context.new_page()
            origin = f"http://127.0.0.1:{server.server_port}"
            page.goto(origin)
            expect(page.get_by_alt_text("fixture")).to_be_visible()
            cdp = context.new_cdp_session(page)
            cdp.send("DOM.enable")

            # The product intentionally uses a closed shadow tree. Inspect it
            # through Chrome's testing protocol without exposing or replacing
            # the product's internal DOM to the webpage.
            chip_text = None
            for _ in range(100):
                item = shadow_node(cdp, "galaxy-media-capture-host", ".g-chip")
                if item:
                    chip_text = node_value(cdp, item, "function(){return this.textContent}")
                    if chip_text == "Galaxy · 1":
                        break
                page.wait_for_timeout(100)
            assert chip_text == "Galaxy · 1", f"fixture image not discovered; chip={chip_text!r}"

            # Send the same tab message as chrome.action.onClicked, from the
            # real extension options document. No added permissions or fake
            # candidate list: selection and download use product UI handlers.
            options.evaluate("""async url => {
                const tab = (await chrome.tabs.query({})).find(item => item.url === url);
                if (!Number.isInteger(tab?.id)) throw new Error('Fixture tab not found');
                await chrome.tabs.sendMessage(tab.id, {type:'galaxy:toggle-candidate-browser'});
            }""", origin + "/")
            page.bring_to_front()
            checkbox = None
            for _ in range(100):
                checkbox = shadow_node(cdp, "galaxy-candidate-browser-host", ".list .row input[type=checkbox]")
                if checkbox and node_value(cdp, checkbox, "function(){return !this.disabled}"):
                    break
                page.wait_for_timeout(100)
            assert checkbox and node_value(cdp, checkbox, "function(){return !this.disabled}"), "real candidate browser did not show a downloadable fixture"
            click_node(page, cdp, checkbox)
            batch = shadow_node(cdp, "galaxy-candidate-browser-host", ".toolbar button.primary")
            assert batch and node_value(cdp, batch, "function(){return !this.disabled && this.textContent==='批量下载 1'}")
            click_node(page, cdp, batch)

            rows = options.locator("#download-list li")
            expect(rows).to_have_count(1)
            expect(rows.first).to_contain_text("已完成")
            # Verify identity and origin, not an implementation-specific
            # temporary filename assigned by the automation download manager.
            downloads = options.evaluate("""async () => {
              const key = 'galaxyDownloadCenterIds';
              const ids = (await chrome.storage.local.get(key))[key] || [];
              return await Promise.all(ids.map(async id => {
                const [d] = await chrome.downloads.search({id}); return [d.url,d.state,d.bytesReceived];
              }));
            }""")
            assert downloads == [[origin + "/capture.png", "complete", len(PNG)]], downloads
            status_text = None
            for _ in range(50):
                status = shadow_node(cdp, "galaxy-candidate-browser-host", ".status")
                if status:
                    status_text = node_value(cdp, status, "function(){return this.textContent}")
                    if status_text == "已启动 1 项。":
                        break
                page.wait_for_timeout(100)
            assert status_text == "已启动 1 项。", status_text
            options.locator("#history-refresh").evaluate("b=>{for(let i=0;i<12;i++)b.click()}")
            expect(rows).to_have_count(1)
            options.reload()
            expect(rows).to_have_count(1)
            expect(rows.first).to_contain_text("已完成")
            print("PASS: real MV3 candidate capture, browser transfer, ID journal, workbench refresh and persistence")
        finally:
            context.close()
            server.shutdown()


if __name__ == "__main__":
    main()
