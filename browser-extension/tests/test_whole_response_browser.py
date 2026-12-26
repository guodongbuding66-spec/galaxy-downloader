"""Actual MV3 + WASM form: refuse playable partial files and segments (loopback only)."""
import hashlib
import json
import os
import subprocess
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright, expect

EXT = Path(__file__).resolve().parents[1] / "dist/chromium-enhanced"


def main():
    assert (EXT / "vendor/core/ffmpeg-core.wasm").is_file()
    out = Path(os.environ.get("GALAXY_QA_ARTIFACTS", "artifacts/extension-stream/whole-response"))
    out.mkdir(parents=True, exist_ok=True)
    red = os.environ.get("GALAXY_PROVE_PRE_FIX") == "1"
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                        "testsrc2=size=96x64:rate=10", "-t", "4", "-an", "-c:v",
                        "libx264", "-threads", "1", "-g", "10", "-f", "mpegts", str(tmp/"clip.ts")], check=True)
        clip = (tmp/"clip.ts").read_bytes()
        prefix = clip[:(len(clip)//376)*188]
        (tmp/"prefix.ts").write_bytes(prefix)
        def duration(path):
            return float(subprocess.check_output(["ffprobe","-v","error","-show_entries","format=duration",
                                                    "-of","csv=p=0",str(path)],text=True).strip())
        assert 0.5 < duration(tmp/"prefix.ts") < duration(tmp/"clip.ts")-0.5
        requests=[]
        class Fixture(BaseHTTPRequestHandler):
            def do_GET(self):
                path=self.path
                requests.append([path,self.headers.get("Range")])
                if path.endswith(".m3u8"):
                    media = "partial.ts" if path.startswith("/part-") else "full.ts"
                    data = ("#EXTM3U\n#EXT-X-TARGETDURATION:4\n#EXTINF:4,\n"+media+"\n#EXT-X-ENDLIST\n").encode()
                    mime,partial,total = "application/vnd.apple.mpegurl",False,len(data)
                elif path in ["/partial.ts","/full.ts"]:
                    partial = path=="/partial.ts"
                    data,mime,total = prefix if partial else clip,"video/mp2t",len(clip)
                else:
                    self.send_error(404)
                    return
                self.send_response(206 if partial else 200)
                if partial:
                    self.send_header("Content-Range",f"bytes 0-{len(data)-1}/{total}")
                self.send_header("Content-Length",str(len(data)))
                self.send_header("Content-Type",mime)
                self.send_header("Cache-Control","no-store")
                self.end_headers()
                self.wfile.write(data)
            def log_message(self,*_):
                pass
        report=[]
        with ThreadingHTTPServer(("127.0.0.1",0),Fixture) as server, sync_playwright() as p:
            threading.Thread(target=server.serve_forever,daemon=True).start()
            origin=f"http://127.0.0.1:{server.server_port}"
            browser_path=os.environ.get("GALAXY_QA_CHROMIUM")
            context=p.chromium.launch_persistent_context(str(tmp/"profile"),
                channel=None if browser_path else "chromium",executable_path=browser_path,
                accept_downloads=True,headless=True,viewport={"width":1280,"height":800},
                downloads_path=str(tmp/"downloads"),args=[f"--load-extension={EXT}",f"--disable-extensions-except={EXT}"],
                ignore_default_args=["--disable-extensions"])
            try:
                worker=next(iter(context.service_workers),None) or context.wait_for_event("serviceworker")
                page=context.new_page()
                page.goto(f"chrome-extension://{urlsplit(worker.url).netloc}/options.html#media-tools")
                run=page.locator("#media-run")
                state=page.locator("#media-status")
                expect(run).to_be_enabled(timeout=30000)
                for label,mode,path,partial in [
                    ("direct-prefix","mp4","partial.ts",True),("hls-prefix","stream","part-list.m3u8",True),
                    ("direct-complete","mp4","full.ts",False),("hls-complete","stream","full-list.m3u8",False)]:
                    ids=page.evaluate("async()=> (await chrome.downloads.search({})).map(d=>d.id)")
                    req_start=len(requests)
                    previously_saved=set((tmp/"downloads").glob("*"))
                    page.locator("#media-format").select_option(mode)
                    page.locator("#media-url").fill(origin+"/"+path)
                    run.click()
                    if partial and not red:
                        expect(state).to_have_text("源站未返回完整数据，已停止处理。",timeout=60000)
                    else:
                        expect(state).to_contain_text("已提交保存任务",timeout=120000)
                    expect(run).to_be_enabled()
                    new=page.evaluate("async ids=>(await chrome.downloads.search({})).filter(d=>!ids.includes(d.id))",ids)
                    assert len(new)==(0 if partial and not red else 1),(label,new)
                    result=dict(case=label,status=state.inner_text(),requests=requests[req_start:],new_downloads=len(new))
                    assert result["requests"]==([["/"+path,None]] if mode=="mp4" else [["/"+path,None],["/"+("partial.ts" if partial else "full.ts"),None]]),result
                    if new:
                        did=new[0]["id"]
                        page.wait_for_function("async id=>(await chrome.downloads.search({id}))[0]?.state==='complete'",arg=did)
                        final=page.evaluate("async id=>(await chrome.downloads.search({id}))[0]",did)
                        assert final["id"]==did and final["state"]=="complete"
                        disk=Path(final["filename"])
                        if not disk.is_file():
                            files=[p for p in (tmp/"downloads").glob("*") if p.is_file() and p not in previously_saved and not p.name.endswith(".crdownload")]
                            assert len(files)==1, files
                            disk=files[0]
                        assert disk.stat().st_size==final["bytesReceived"]>0,(disk.stat().st_size,final)
                        result.update(bytes=disk.stat().st_size,sha256=hashlib.sha256(disk.read_bytes()).hexdigest(),duration=duration(disk))
                        subprocess.run(["ffmpeg","-xerror","-v","error","-i",str(disk),"-f","null","-"],check=True)
                        assert (0.5<result["duration"]<3.5) if partial else (3.9<=result["duration"]<=4.2),result
                    page.locator("#media-tools").screenshot(path=str(out/(label+".png")))
                    report.append(result)
                    print(json.dumps(result,ensure_ascii=False),flush=True)
            finally:
                context.close()
                server.shutdown()
        assert len(report)==4 and len(list(out.glob("*-*.png")))>=4
        (out/"report.json").write_text(json.dumps({"input_size":len(clip),"prefix_size":len(prefix),
             "input_duration":duration(tmp/"clip.ts"),"prefix_duration":duration(tmp/"prefix.ts"),"tests":report},
             ensure_ascii=False,indent=2))
if __name__=="__main__":
    main()
