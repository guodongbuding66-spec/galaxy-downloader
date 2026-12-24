"""Offline Chromium MV3 end-to-end: content-script downloads appear in the workbench.

Static SVG fixtures and a fresh profile only. No real providers, accounts, media
tracks, or OS save dialogs. The browser's actual download manager is exercised.
"""
from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.parse import urlsplit

from playwright.sync_api import Error, expect, sync_playwright


EXTENSION = Path(__file__).resolve().parents[1]
SVG = b'<svg xmlns="http://www.w3.org/2000/svg" width="240" height="160"><rect width="240" height="160" fill="green"/></svg>'


class Fixture(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/":
            mime, data = "text/html", b'<html><title>Galaxy QA</title><img alt="fixture" src="/capture.svg"></html>'
        elif self.path == "/capture.svg":
            mime, data = "image/svg+xml", SVG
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
            cdp = context.new_cdp_session(page)
            contexts = []
            cdp.on("Runtime.executionContextCreated", lambda e: contexts.append(e["context"]))
            cdp.send("Runtime.enable")
            origin = f"http://127.0.0.1:{server.server_port}"
            page.goto(origin)
            expect(page.get_by_alt_text("fixture")).to_be_visible()

            # The toolbar gesture cannot be driven in headless mode. Use a
            # real content-script sender in this disposable fixture tab; do
            # not grant extra permissions or substitute a fake background.
            world = None
            ids = []
            for _ in range(100):
                for candidate in reversed(contexts):
                    if not candidate.get("auxData", {}).get("type") == "isolated":
                        continue
                    try:
                        check = cdp.send("Runtime.evaluate", {
                            "contextId": candidate["id"],
                            "expression": "globalThis.chrome?.runtime?.id",
                            "returnByValue": True,
                        })
                    except Error:
                        continue  # Earlier frame was replaced by the fixture.
                    if check["result"].get("value") == extension_id:
                        world = candidate["id"]
                        break
                if world is not None:
                    result = cdp.send("Runtime.evaluate", {
                        "contextId": world, "expression": "chrome.runtime.sendMessage({type:'galaxy:get-candidates'})",
                        "awaitPromise": True, "returnByValue": True,
                    })["result"].get("value") or {}
                    ids = [x["id"] for x in result.get("candidates", []) if x["mediaKind"] == "image"]
                    if ids:
                        break
                page.wait_for_timeout(100)
            assert ids, "fixture image was not discovered from its own page"
            cmd = json.dumps({"type": "galaxy:download-candidates", "ids": ids[:1]})
            started = cdp.send("Runtime.evaluate", {
                "contextId": world, "expression": f"chrome.runtime.sendMessage({cmd})",
                "awaitPromise": True, "returnByValue": True,
            })["result"]["value"]
            assert started["started"] == 1 and started["failed"] == 0, started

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
            assert downloads == [[origin + "/capture.svg", "complete", len(SVG)]], downloads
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
