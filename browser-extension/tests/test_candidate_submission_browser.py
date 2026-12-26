"""Browser regression of the original candidate UI and background listeners.

Real Chromium closed Shadow DOM, mouse clicks, and local PNG download bytes.
The browser extension APIs are a deterministic test adapter: it controls when
chrome.downloads.download resolves, and page navigation during that interval.
This is not a replacement for the existing real MV3 lifecycle and transfer tests.
"""
from __future__ import annotations

import hashlib
import json
import os
import struct
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright
from test_history_browser import shadow_node, node_value, click_node

EXTENSION = Path(__file__).resolve().parents[1]
HOST = "galaxy-candidate-browser-host"


def png(rgb: bytes) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 96, 96, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress((b"\0" + rgb * 96) * 96)) + chunk(b"IEND", b"")


ASSETS = {f"/{page}-{n}.png": png(bytes(rgb)) for page, colors in [
    ("a", [(10,70,30),(40,70,190)]), ("b", [(220,70,30),(220,170,30)])]
    for n, rgb in enumerate(colors, 1)}

HARNESS = r"""<!doctype html><meta charset="utf-8"><title>Galaxy candidate QA</title>
<h1>Local candidate fixture</h1>
<script type="module">
  const listeners=[], subLog=[], storage={};
  let gate=null, release=null, failPath=null, downloadId=0;
  const event={addListener(){}};
  const sender={tab:{id:1,get url(){return location.href}},get url(){return location.href},frameId:0};
  const send=(msg)=>new Promise((resolve,reject)=>{
    try{
      let answered=false;
      const keep=listeners[0](msg,sender,value=>{answered=true;resolve(value)});
      if (!keep && !answered) reject(Error("Fixture message closed without reply"));
    }catch(error){reject(error);}
  });
  window.chrome={
    storage:{onChanged:event,local:{async get(key){return {[key]:storage[key]}},async set(value){Object.assign(storage,value)}}},
    runtime:{getURL:p=>location.origin+"/"+p,onMessage:{addListener(fn){listeners.push(fn)}},sendMessage:send},
    downloads:{async download(spec){
      const path=new URL(spec.url).pathname;
      subLog.push(path);
      const hold=gate;
      if(hold)await hold;
      if(path===failPath){failPath=null;throw Error("Fixture admission failure");}
      const a=document.createElement("a");a.href=spec.url;a.download=spec.filename;document.body.append(a);a.click();a.remove();
      return ++downloadId;
    }},
    tabs:{onRemoved:event,onUpdated:event,async get(){return {id:1,url:location.href}}},
    webRequest:{onHeadersReceived:event},
    action:{onClicked:event,async setBadgeText(){},async setBadgeBackgroundColor(){}}
  };
  await import("/source/background.js");
  await new Promise((resolve,reject)=>{
    const script=document.createElement("script");script.src="/source/candidate-browser.js";script.onload=resolve;script.onerror=reject;document.head.append(script);
  });
  async function publish(page){
    history.pushState({},"","/"+page);
    await send({type:"galaxy:page-reset",pageUrl:location.href});
    await send({type:"galaxy:candidate-batch",pageUrl:location.href,candidates:[1,2].map(n=>({
      url:location.origin+"/"+page+"-"+n+".png",label:page+"-"+n,source:"dom-current-src",width:96,height:96,
    }))});
  }
  await publish("a");
  window.fixture={
    subLog,navigate:publish,hold(){gate=new Promise(r=>release=r)},release(){gate=null;release();release=null},
    fail(path){failPath=path},open(){listeners[1]({type:"galaxy:toggle-candidate-browser"})}
  };
  fixture.open();
</script>"""


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        path = urlsplit(self.path).path
        if path in ("/", "/a", "/b"):
            data, mime = HARNESS.encode(), "text/html"
        elif path in ASSETS:
            data, mime = ASSETS[path], "image/png"
        elif path.startswith("/source/") and Path(path).name in {
            "background.js", "candidate-browser.js", "media-core.js", "handoff-policy.js", "settings-core.js"
        }:
            data, mime = (EXTENSION / Path(path).name).read_bytes(), "application/javascript"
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
    out = Path(os.environ.get("GALAXY_QA_ARTIFACTS", "artifacts/extension-product/candidate-submission"))
    out.mkdir(parents=True, exist_ok=True)
    red = os.environ.get("GALAXY_PROVE_PRE_FIX") == "1"
    results = []
    with ThreadingHTTPServer(("127.0.0.1",0), Handler) as server, TemporaryDirectory() as tmp, sync_playwright() as p:
        Thread(target=server.serve_forever, daemon=True).start()
        origin=f"http://127.0.0.1:{server.server_port}"
        executable=os.environ.get("GALAXY_QA_CHROMIUM")
        browser=p.chromium.launch(executable_path=executable,headless=True)
        try:
            for case in ("stale-single","mid-batch-navigation","duplicate-rerender","partial-retry"):
                context=browser.new_context(accept_downloads=True,viewport={"width":1280,"height":800})
                try:
                    page=context.new_page()
                    downloads=[]; errors=[]
                    page.on("pageerror", lambda error: errors.append(str(error)))
                    page.on("download",lambda d: downloads.append(d))
                    page.goto(origin)
                    page.wait_for_function("!!window.fixture")
                    cdp=context.new_cdp_session(page)
                    cdp.send("DOM.enable")

                    def node(selector):
                        return shadow_node(cdp, HOST, selector)

                    def value(selector,expr):
                        n=node(selector)
                        assert n, selector
                        return node_value(cdp,n,"function(){return "+expr+"}")

                    def click(selector):
                        n=node(selector)
                        assert n,selector
                        click_node(page,cdp,n)

                    def until(fn,label):
                        for _ in range(100):
                            if fn():
                                return
                            page.wait_for_timeout(100)
                        raise AssertionError(label)

                    def status():
                        return value(".status","this.textContent")

                    def submitted():
                        return page.evaluate("fixture.subLog")

                    until(lambda: node(".row") and "已加载 2" in status(),"candidate listing missing")
                    if case=="stale-single":
                        page.evaluate("fixture.navigate('b')")
                        click(".row:first-child .actions button:first-child")
                        until(lambda: "失效" in status() or "已创建" in status(),"single action did not settle")
                        expected=["/b-1.png"] if red else []
                    else:
                        click(".toolbar button:first-of-type")
                        if case in ("mid-batch-navigation","duplicate-rerender"):
                            page.evaluate("fixture.hold()")
                        if case=="partial-retry":
                            page.evaluate("fixture.fail('/a-2.png')")
                        click(".toolbar button.primary")
                        until(lambda: len(submitted())>0,"no admission")
                        if case=="mid-batch-navigation":
                            page.evaluate("fixture.navigate('b')")
                            page.evaluate("fixture.release()")
                            until(lambda: "已启动" in status(),"batch did not settle")
                            expected=["/a-1.png","/b-2.png"] if red else ["/a-1.png"]
                        elif case=="duplicate-rerender":
                            click(".tabs button:nth-child(4)")
                            enabled=value(".toolbar button.primary","!this.disabled")
                            assert enabled==red,(enabled,red)
                            page.screenshot(path=str(out/"duplicate-rerender-pending.png"))
                            click(".toolbar button.primary")
                            if red:
                                until(lambda: len(submitted())==2,"duplicate did not occur")
                            else:
                                assert submitted()==["/a-1.png"]
                            page.evaluate("fixture.release()")
                            want=4 if red else 2
                            until(lambda: len(submitted())==want and "已启动" in status(),"batch receipt missing")
                            expected=["/a-1.png","/a-1.png","/a-2.png","/a-2.png"] if red else ["/a-1.png","/a-2.png"]
                        else:
                            until(lambda:"失败 1" in status(),"partial receipt missing")
                            page.screenshot(path=str(out/"partial-retry-pending.png"))
                            enabled=value(".toolbar button.primary","!this.disabled")
                            assert enabled!=red
                            if not red:
                                assert value(".toolbar button.primary","this.textContent")=="批量下载 1"
                                click(".toolbar button.primary")
                                until(lambda:"已启动 1 项。"==status(),"retry did not settle")
                            expected=["/a-1.png","/a-2.png"] if red else ["/a-1.png","/a-2.png","/a-2.png"]

                    assert submitted()==expected,(case,submitted(),expected)
                    wanted=len(expected)-(1 if case=="partial-retry" else 0)
                    until(lambda:len(downloads)==wanted,"actual browser download count")
                    page.wait_for_timeout(150)
                    assert len(downloads)==wanted and not errors,(case,len(downloads),errors)
                    observed=[]
                    for i,d in enumerate(downloads):
                        target=Path(tmp)/f"{case}-{i}.png"
                        d.save_as(target)
                        path=urlsplit(d.url).path
                        data=target.read_bytes()
                        assert data==ASSETS[path],(path,len(data))
                        observed.append({"path":path,"size":len(data),"sha256":hashlib.sha256(data).hexdigest()})
                    page.screenshot(path=str(out/(case+".png")))
                    result={"case":case,"submissions":submitted(),"downloads":observed,"status":status()}
                    results.append(result)
                    print(json.dumps(result,ensure_ascii=False),flush=True)
                finally:
                    context.close()
        finally:
            browser.close()
            server.shutdown()
    assert len(results)==4
    (out/"report.json").write_text(json.dumps(results,ensure_ascii=False,indent=2))


if __name__=="__main__":
    main()
