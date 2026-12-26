"""Browser layout regression test with local fixture API, not a live platform test."""
from __future__ import annotations
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import argparse
import threading
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright, expect
from headless_web_dashboard import _with_learning_assets

ROOT = Path(__file__).with_name("web-dashboard")
ARTIFACTS = Path("artifacts/workbench-v18")


class Handler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/dashboard/":
            data = _with_learning_assets((ROOT / "index.html").read_bytes(), "index.html")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        super().do_GET()

    def translate_path(self, path):
        relative = urlsplit(path).path.removeprefix("/dashboard/")
        candidate = (ROOT / relative).resolve()
        if candidate.is_relative_to(ROOT.resolve()):
            return str(candidate)
        return str(ROOT / "not-found")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--chromium")
    args = parser.parse_args()
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    origin = f"http://127.0.0.1:{server.server_port}"
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=args.chromium)
            for width, height in ((1440, 900), (1024, 768), (390, 844)):
                context = browser.new_context(viewport={"width": width, "height": height}, reduced_motion="reduce")
                def route_request(route):
                    url = urlsplit(route.request.url)
                    if route.request.url.startswith(origin + "/dashboard/"):
                        route.continue_()
                    elif route.request.url.startswith(origin + "/v1/"):
                        if url.path == "/v1/events":
                            route.fulfill(status=200, content_type="text/event-stream", body="")
                        else:
                            route.fulfill(json={"ok":True,"status":{"ready":True},"jobs":[],"items":[],"summary":{},"segments":[],"providers":[]})
                    else:
                        route.abort()
                context.route("**/*", route_request)
                page = context.new_page()
                try:
                    page.goto(origin + "/dashboard/", wait_until="domcontentloaded")
                    expect(page.locator("#quickDownloadPanel")).to_be_visible()
                    page.screenshot(path=str(ARTIFACTS / f"dashboard-{width}.png"), full_page=True)
                    bounds = page.locator("#quickDownloadPanel").bounding_box()
                    assert bounds and bounds["x"] >= -1 and bounds["x"] + bounds["width"] <= width + 1, bounds
                    assert page.evaluate("document.documentElement.scrollWidth") <= width + 1
                    page.locator('.sidebar [data-view="downloads"]').first.click()
                    expect(page.locator("#downloadsView")).to_be_visible()
                    expect(page.locator("#dashboardView")).to_be_hidden()
                    expect(page.locator('.sidebar [data-view="downloads"]').first).to_have_attribute("aria-current","page")
                    page.screenshot(path=str(ARTIFACTS / f"downloads-{width}.png"), full_page=True)
                    page.locator('.sidebar [data-view="dashboard"]').first.click()
                    expect(page.locator("#dashboardView")).to_be_visible()
                    expect(page.locator("#downloadsView")).to_be_hidden()
                finally:
                    context.close()
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


if __name__ == "__main__":
    main()
