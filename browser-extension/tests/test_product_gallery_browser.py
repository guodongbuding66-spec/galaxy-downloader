"""Offline real MV3 smoke: exact product gallery through the extension UI.

All product data, certificates and image bytes are generated locally. The two
reserved fixture hostnames are mapped ONLY inside this fresh test browser to
the ephemeral loopback TLS server; all other DNS destinations fail. No real
site is contacted, no credentials are used, and the extension files are not
modified. The CA is trusted only by the temporary browser's NSS database.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import socket
import ssl
import struct
import subprocess
import tempfile
import threading
import time
from urllib.parse import urlsplit
import zlib

from playwright.sync_api import expect, sync_playwright
from test_history_browser import shadow_node, node_value, click_node

ROOT = Path(__file__).resolve().parents[1]
EXT = Path(os.environ.get("GALAXY_EXTENSION_DIR", str(ROOT))).resolve()
ARTIFACTS = Path(os.environ.get("GALAXY_EXTENSION_ARTIFACTS", str(ROOT.parent / "artifacts/extension-product")))
PAGE_HOST = "www.homedepot.com"
IMAGE_HOST = "images.thdstatic.com"
ITEM = "700380885"
HEADING = "Offline fixture weatherproof garden shed"
CANDIDATE_HOST = "galaxy-candidate-browser-host"
COUNT = 10
DYNAMIC_COUNT = 20


def png(n: int, size: int) -> bytes:
    def chunk(name, body):
        return struct.pack(">I", len(body)) + name + body + struct.pack(">I", zlib.crc32(name + body))
    pixel = bytes(((23 * n + 10) % 256, (53 * n + 20) % 256, (97 * n + 30) % 256))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress((b"\0" + pixel * size) * size)) + chunk(b"IEND", b"")


def image_path(mode, n, size):
    return f"/productImages/{mode}-{n}/svn/fixture-{mode}-{n}_{size}.png"


def image_url(mode, n, size):
    return f"https://{IMAGE_HOST}{image_path(mode, n, size)}"


def page_html(mode):
    count = DYNAMIC_COUNT if mode == "dynamic" else COUNT
    media = [{"url": image_url(mode, n, "<SIZE>"), "sizes": ["100", "1000"]} for n in range(count)]
    item = {"itemId": ITEM, "identifiers": {"itemId": ITEM, "productLabel": HEADING}, "media": {"images": media}}
    state = json.dumps({f"base-catalog-{ITEM}": item, "base-catalog-700380884": {
        "itemId": "700380884", "identifiers": {"itemId": "700380884", "productLabel": "Unrelated fixture"},
        "media": {"images": [{"url": image_url("unrelated", 0, 1000)}]},
    }})
    page = f"https://{PAGE_HOST}/p/{mode}/{ITEM}"
    return f"""<!doctype html><html><head><meta charset=utf-8><title>{HEADING}</title>
<link rel=canonical href="{page}">
<script>window.__APOLLO_STATE__={state};</script></head><body>
<h1>{HEADING}</h1><img alt="Fixture product" src="{image_url(mode,0,100)}" width=100 height=100>
<p>{"Public product details. " * 250}</p>
<img alt="Unrelated recommendation" src="{image_url("unrelated",0,100)}" width=100 height=100>
<script>
window.fixtureChallenge = function() {{
 if(document.getElementById('fixture-challenge'))return;
 const d=document.createElement('div'); d.id='fixture-challenge';d.setAttribute('role','dialog');
 d.style.cssText='position:fixed;bottom:0;left:0;background:white;padding:32px;color:black;z-index:99999';
 d.innerText='Please complete the security check to continue';document.body.append(d);
}};
{"""fixtureChallenge();""" if mode == "blocked" else ""}
{"""const accessEvents=new EventSource('/fixture/dynamic-events');
accessEvents.addEventListener('challenge',async()=>{
 accessEvents.close();fixtureChallenge();
 await fetch('/fixture/dynamic-ack',{cache:'no-store'});
});""" if mode == "dynamic" else ""}
</script></body></html>""".encode()


class Fixture:
    def __init__(self):
        self.requests = []
        self.lock = threading.Lock()
        self.dynamic_listener_ready = threading.Event()
        self.dynamic_started = threading.Event()
        self.dynamic_visible = threading.Event()
        self.assets = {}
        for mode, count in [("positive", COUNT), ("blocked", COUNT), ("before", COUNT), ("ignored", COUNT), ("dynamic", DYNAMIC_COUNT), ("unrelated", 1)]:
            for n in range(count):
                for size in (100, 1000):
                    self.assets[image_path(mode, n, size)] = png(n, size)

    def mark(self, host, path):
        with self.lock:
            self.requests.append((host, path))

    def full_requests(self, mode):
        with self.lock:
            return [path for host, path in self.requests if host == IMAGE_HOST and path.startswith(f"/productImages/{mode}-") and path.endswith("_1000.png")]


def handler_for(fixture):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            host = self.headers.get("Host", "").split(":", 1)[0]
            path = urlsplit(self.path).path
            fixture.mark(host, path)
            if host == PAGE_HOST and path.startswith("/p/") and path.rsplit("/", 1)[-1] == ITEM:
                mode = path.split("/")[2]
                if mode not in {"positive", "blocked", "before", "ignored", "dynamic"}:
                    self.send_error(404); return
                mime, body = "text/html; charset=utf-8", page_html(mode)
            elif host == PAGE_HOST and path == "/fixture/dynamic-events":
                # Server-sent event avoids polling/timer races. The same page
                # already has a listener before the trusted download click.
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.flush()
                fixture.dynamic_listener_ready.set()
                if fixture.dynamic_started.wait(40):
                    try:
                        self.wfile.write(b"event: challenge\ndata: show\n\n")
                        self.wfile.flush()
                    except (BrokenPipeError, ConnectionResetError, ssl.SSLError):
                        pass
                return
            elif host == PAGE_HOST and path == "/fixture/dynamic-ack":
                fixture.dynamic_visible.set()
                mime, body = "application/json", b"{}"
            elif host == IMAGE_HOST and path in fixture.assets:
                if path.startswith("/productImages/dynamic-") and path.endswith("_1000.png"):
                    # The browser may accept more than one request before the
                    # page sees the new challenge. Hold responses until the
                    # fixture confirms that the same-URL overlay is visible.
                    fixture.dynamic_started.set()
                    if not fixture.dynamic_visible.wait(15):
                        self.send_error(503, "Fixture challenge did not appear"); return
                mime, body = "image/png", fixture.assets[path]
            else:
                self.send_error(404); return
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError, ssl.SSLError):
                pass

        def log_message(self, *_):
            pass
    return Handler


def certificates(root):
    """Generate a private test CA and leaf; do not touch system trust."""
    ca_key, ca, leaf_key, csr, leaf = (root / name for name in ("ca.key", "ca.pem", "leaf.key", "leaf.csr", "leaf.pem"))
    config = root / "leaf.ext"
    config.write_text(f"basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\nextendedKeyUsage=serverAuth\nsubjectAltName=DNS:{PAGE_HOST},DNS:{IMAGE_HOST}\n")
    def run(*args):
        subprocess.run(args, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    run("openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(ca_key), "-out", str(ca), "-days", "2", "-subj", "/CN=Galaxy synthetic fixture CA", "-addext", "basicConstraints=critical,CA:TRUE", "-addext", "keyUsage=critical,keyCertSign,cRLSign")
    run("openssl", "req", "-newkey", "rsa:2048", "-nodes", "-keyout", str(leaf_key), "-out", str(csr), "-subj", f"/CN={PAGE_HOST}")
    run("openssl", "x509", "-req", "-in", str(csr), "-CA", str(ca), "-CAkey", str(ca_key), "-CAcreateserial", "-out", str(leaf), "-days", "2", "-sha256", "-extfile", str(config))
    return ca, leaf, leaf_key


def browser_home(root, ca):
    home = root / "browser-home"
    nss = home / ".pki/nssdb"
    nss.mkdir(parents=True)
    subprocess.run(["certutil", "-N", "-d", f"sql:{nss}", "--empty-password"], check=True)
    subprocess.run(["certutil", "-A", "-d", f"sql:{nss}", "-n", "Galaxy synthetic local TLS CA", "-t", "C,,", "-i", str(ca)], check=True)
    env = dict(os.environ)
    env.update(HOME=str(home), XDG_CONFIG_HOME=str(home / ".config"), XDG_CACHE_HOME=str(home / ".cache"))
    return env


def verify_tls_fixture(server, ca, fixture):
    """Real HTTPS request and exact PNG bytes, without disabling CA validation."""
    for host, path, expected in [(PAGE_HOST, f"/p/positive/{ITEM}", page_html("positive")), (IMAGE_HOST, image_path("positive", 0, 1000), fixture.assets[image_path("positive", 0, 1000)])]:
        conn = ssl.create_default_context(cafile=str(ca)).wrap_socket(socket.create_connection(("127.0.0.1", server.server_port), timeout=5), server_hostname=host)
        try:
            conn.sendall(f"GET {path} HTTP/1.0\r\nHost: {host}\r\nConnection: close\r\n\r\n".encode())
            result = b""
            while block := conn.recv(65536):
                result += block
            headers, body = result.split(b"\r\n\r\n", 1)
            assert b"200 OK" in headers and body == expected, (host, path, len(body))
        finally:
            conn.close()


def open_candidate_browser(context, options, mode):
    pg = context.new_page()
    errors = []
    pg.on("pageerror", lambda exc: errors.append(str(exc)))
    url = f"https://{PAGE_HOST}/p/{mode}/{ITEM}"
    response = pg.goto(url, wait_until="domcontentloaded", timeout=30000)
    assert response.status == 200 and pg.url == url
    expect(pg.get_by_alt_text("Fixture product")).to_be_visible()
    pg.wait_for_function("document.querySelector('img[alt=\"Fixture product\"]').naturalWidth===100")
    # Same real content-script message sent by the Chrome action; the product
    # capture itself is triggered only by a trusted physical mouse event.
    options.evaluate("""async url=>{
      const tab=(await chrome.tabs.query({})).find(t=>t.url===url);
      if(!Number.isInteger(tab?.id))throw Error('Fixture tab not found');
      await chrome.tabs.sendMessage(tab.id,{type:'galaxy:toggle-candidate-browser'});
    }""", url)
    pg.bring_to_front()
    cdp = context.new_cdp_session(pg)
    cdp.send("DOM.enable")
    for _ in range(100):
        button = shadow_node(cdp,CANDIDATE_HOST,".toolbar button:last-child")
        if button and node_value(cdp,button,"function(){return this.textContent==='下载商品图集' && !this.disabled}"):
            status(pg,cdp,"已加载")
            return pg,cdp,errors
        pg.wait_for_timeout(100)
    raise AssertionError("Product gallery button unavailable")


def records(options):
    return options.evaluate("""async()=>{
      const ids=(await chrome.storage.local.get('galaxyDownloadCenterIds')).galaxyDownloadCenterIds||[];
      return Promise.all(ids.map(async id=>(await chrome.downloads.search({id}))[0]||{}));
    }""")


def mode_records(options, mode):
    return [r for r in records(options) if urlsplit(r.get("url","")).path.startswith(f"/productImages/{mode}-")]


def status(page,cdp,contains,timeout=30):
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        n=shadow_node(cdp,CANDIDATE_HOST,".status")
        text=node_value(cdp,n,"function(){return this.textContent}") if n else ""
        if contains in text:
            return text
        page.wait_for_timeout(100)
    raise AssertionError(f"Expected status {contains!r}; got {text!r}")


def verify_downloads(options, page, fixture, mode, expected_count, downloaded):
    deadline=time.monotonic()+40
    while time.monotonic()<deadline:
        result=mode_records(options,mode)
        if len(result)==expected_count and all(r.get("state")=="complete" for r in result):
            break
        page.wait_for_timeout(150)
    assert len(result)==expected_count and all(r.get("state")=="complete" for r in result), result
    files=[]
    for d in result:
        path=urlsplit(d["url"]).path
        expected=fixture.assets[path]
        assert path.endswith("_1000.png") and d["bytesReceived"]==len(expected),d
        # The browser, rather than the fixture script, must write the file.
        # Chrome may choose a conflict suffix; test exact received file bytes.
        actual=Path(d["filename"])
        if not actual.is_file():
            raise AssertionError(f"Browser reports completion but file is absent: {actual}; directory contains {[p.name for p in downloaded.iterdir()]}")
        content=actual.read_bytes()
        assert content==expected, (path,actual,len(content),len(expected))
        files.append({"url":d["url"],"bytes":len(content),"sha256":hashlib.sha256(content).hexdigest()})
    assert len({f["url"] for f in files})==expected_count
    assert len({f["sha256"] for f in files})==expected_count
    return files


def main(self_test=False):
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    report=[]
    def log(step,**info):
        report.append({"step":step,**info})
        (ARTIFACTS/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2))
        print(report[-1],flush=True)
    with tempfile.TemporaryDirectory(prefix="galaxy-product-browser-") as tmp:
        root=Path(tmp)
        fixture=Fixture();ca,leaf,key=certificates(root)
        server=ThreadingHTTPServer(("127.0.0.1",0),handler_for(fixture))
        tls=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);tls.load_cert_chain(str(leaf),str(key))
        server.socket=tls.wrap_socket(server.socket,server_side=True)
        threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            verify_tls_fixture(server,ca,fixture)
            # TLS self-test included a single full positive asset; clear its
            # own receipts so later checks prove actual browser requests.
            with fixture.lock: fixture.requests.clear()
            log("synthetic TLS and image bytes",passed=True,assets=len(fixture.assets))
            if self_test:return
            env=browser_home(root,ca)
            downloaded=root/"downloaded";downloaded.mkdir()
            host_rules=f"MAP {PAGE_HOST} 127.0.0.1:{server.server_port}, MAP {IMAGE_HOST} 127.0.0.1:{server.server_port}, MAP * ~NOTFOUND"
            with sync_playwright() as playwright:
                context=playwright.chromium.launch_persistent_context(
                    root/"profile",channel="chromium", headless=True,env=env,
                    accept_downloads=True,downloads_path=str(downloaded),args=[
                        f"--disable-extensions-except={EXT}",f"--load-extension={EXT}",
                        f"--host-resolver-rules={host_rules}","--no-proxy-server",
                    ],ignore_default_args=["--disable-extensions"])
                try:
                    worker=next(iter(context.service_workers),None) or context.wait_for_event("serviceworker",timeout=30000)
                    eid=urlsplit(worker.url).netloc
                    options=context.new_page();options.goto(f"chrome-extension://{eid}/options.html")
                    expect(options.locator("#status")).to_have_text("设置已加载。")
                    perms=options.evaluate("async()=>chrome.permissions.getAll()")
                    assert "nativeMessaging" not in perms["permissions"],perms
                    assert set(perms["permissions"])=={"downloads","webRequest","storage"},perms
                    # The source manifest stays unchanged; some browser
                    # versions expand the equivalent all-URLs origin token.
                    manifest=json.loads((EXT/"manifest.json").read_text())
                    assert manifest["host_permissions"]==["<all_urls>"] and manifest["optional_permissions"]==["nativeMessaging"]
                    assert perms["origins"] and set(perms["origins"])<= {"<all_urls>","*://*/*","http://*/*","https://*/*","file:///*","ftp://*/*"},perms
                    log("unpacked MV3 loaded; existing permissions only",permissions=perms)
                    # Real manager file path, not a Playwright GUID-only save.
                    session=context.new_cdp_session(options)
                    session.send("Browser.setDownloadBehavior",{"behavior":"allow","downloadPath":str(downloaded),"eventsEnabled":True})

                    page,cdp,errors=open_candidate_browser(context,options,"positive")
                    button=shadow_node(cdp,CANDIDATE_HOST,".toolbar button:last-child")
                    node_value(cdp,button,"function(){this.click();return true}")
                    page.wait_for_timeout(500)
                    assert not records(options) and not fixture.full_requests("positive"),"untrusted click started downloads"
                    click_node(page,cdp,button)
                    received=verify_downloads(options,page,fixture,"positive",COUNT,downloaded)
                    text=status(page,cdp,"已提交 10")
                    assert Counter(fixture.full_requests("positive"))==Counter(image_path("positive",n,1000) for n in range(COUNT))
                    assert not fixture.full_requests("unrelated") and not errors,(fixture.full_requests("unrelated"),errors)
                    page.screenshot(path=str(ARTIFACTS/"positive.png"));page.close()
                    log("trusted batch saved all ten distinct original PNG bytes",files=received,status=text)

                    for mode in ("blocked","before"):
                        page,cdp,errors=open_candidate_browser(context,options,mode)
                        if mode=="before":page.evaluate("fixtureChallenge()")
                        expect(page.get_by_role("dialog").filter(has_text="security check")).to_be_visible()
                        click_node(page,cdp,shadow_node(cdp,CANDIDATE_HOST,".toolbar button:last-child"))
                        text=status(page,cdp,"未下载任何图片")
                        assert not mode_records(options,mode) and not fixture.full_requests(mode) and not errors
                        page.screenshot(path=str(ARTIFACTS/(mode+".png")));page.close()
                        log("same-SKU denial refuses capture",mode=mode,status=text)

                    page,cdp,errors=open_candidate_browser(context,options,"dynamic")
                    assert fixture.dynamic_listener_ready.wait(10),"fixture challenge listener not connected"
                    click_node(page,cdp,shadow_node(cdp,CANDIDATE_HOST,".toolbar button:last-child"))
                    assert fixture.dynamic_started.wait(10),"no real dynamic download request"
                    expect(page.get_by_role("dialog").filter(has_text="security check")).to_be_visible(timeout=20000)
                    text=status(page,cdp,"停止提交",timeout=35)
                    # Some tasks may have been admitted before the overlay;
                    # at least one real task and at least one blocked task are
                    # required, so an already-finished batch cannot pass.
                    count=len(mode_records(options,"dynamic"))
                    assert 1<=count<DYNAMIC_COUNT,(count,text)
                    files=verify_downloads(options,page,fixture,"dynamic",count,downloaded)
                    page.wait_for_timeout(500)
                    assert len(mode_records(options,"dynamic"))==count and len(fixture.full_requests("dynamic"))==count and not errors
                    page.screenshot(path=str(ARTIFACTS/"dynamic.png"));page.close()
                    log("same-URL mid-batch challenge stops subsequent submissions",submitted=count,omitted=DYNAMIC_COUNT-count,status=text,files=files)

                    options.locator("#ignored-domains").fill("homedepot.com")
                    options.get_by_role("button",name="保存设置",exact=True).click()
                    expect(options.locator("#status")).to_have_text("设置已保存。")
                    page,cdp,errors=open_candidate_browser(context,options,"ignored")
                    click_node(page,cdp,shadow_node(cdp,CANDIDATE_HOST,".toolbar button:last-child"))
                    text=status(page,cdp,"停止提交")
                    assert "提交失败 1" in text and "未提交 9 项" in text, text
                    assert not mode_records(options,"ignored") and not fixture.full_requests("ignored") and not errors
                    page.screenshot(path=str(ARTIFACTS/"ignored.png"));page.close()
                    log("ignored-domain permission policy survives explicit click",status=text)

                    assert all(h in (PAGE_HOST,IMAGE_HOST) for h,_ in fixture.requests)
                    log("all observed requests were loopback fixture hostnames",requests=len(fixture.requests))
                finally:context.close()
        finally:server.shutdown();server.server_close()


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--self-test",action="store_true",help="verify local HTTPS fixture only, not MV3")
    main(parser.parse_args().self_test)
