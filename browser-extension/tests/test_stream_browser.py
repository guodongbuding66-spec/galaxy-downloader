"""Real Chromium extension + FFmpeg WASM smoke test. Generated clear media only."""
from __future__ import annotations
import functools
import json
import os
from pathlib import Path
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import subprocess
import tempfile
import threading
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
EXT = ROOT / "dist/chromium-enhanced"
ARTIFACTS = ROOT.parent / "artifacts/extension-stream"
ARTIFACTS.mkdir(parents=True, exist_ok=True)


def make_samples(root: Path):
    for name in ("ts", "fmp4", "dash", "dash-template"):
        directory = root / name
        directory.mkdir()
        command = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                   "-f", "lavfi", "-i", "testsrc2=size=160x90:rate=15",
                   "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono",
                   "-t", "4", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-g", "15",
                   "-sc_threshold", "0", "-c:a", "aac"]
        if name in ("ts", "fmp4"):
            command += ["-f", "hls", "-hls_time", "1", "-hls_list_size", "0"]
            if name == "fmp4":
                command += ["-hls_segment_type", "fmp4", "-hls_fmp4_init_filename", "init.mp4"]
            command += ["-hls_segment_filename", str(directory / ("seg%02d.m4s" if name == "fmp4" else "seg%02d.ts")), str(directory / "index.m3u8")]
        else:
            template = "1" if name == "dash-template" else "0"
            command += ["-f", "dash", "-seg_duration", "1", "-use_template", template, "-use_timeline", template, str(directory / "index.mpd")]
        subprocess.run(command, check=True)


class Handler(SimpleHTTPRequestHandler):
    # The system MIME database often interprets ".ts" as a Qt Linguist
    # translation (text/vnd.trolltech.linguist). Our fixture files are actual
    # FFmpeg-generated MPEG transport segments, not text. Declare their media
    # type at the source; do not weaken collectStream's response validation.
    extensions_map = {
        **SimpleHTTPRequestHandler.extensions_map,
        ".ts": "video/mp2t",
        ".mp4": "video/mp4",
        ".m4s": "video/iso.segment",
        ".m3u8": "application/vnd.apple.mpegurl",
        ".mpd": "application/dash+xml",
    }

    def log_message(self, *args):
        pass

    def end_headers(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        super().end_headers()


def main():
    assert (EXT / "vendor/core/ffmpeg-core.wasm").is_file()
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        samples = root / "samples"
        samples.mkdir()
        make_samples(samples)
        server = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Handler, directory=str(samples)))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        origin = f"http://127.0.0.1:{server.server_port}"
        report = []
        try:
            with sync_playwright() as p:
                context = p.chromium.launch_persistent_context(
                    str(root / "profile"), channel="chromium", headless=True,
                    args=[f"--disable-extensions-except={EXT}", f"--load-extension={EXT}"],
                    accept_downloads=True,
                )
                try:
                    worker = context.service_workers[0] if context.service_workers else context.wait_for_event("serviceworker", timeout=30000)
                    extension_id = worker.url.split("/")[2]
                    page = context.new_page()
                    page.goto(f"chrome-extension://{extension_id}/options.html")
                    expect(page.locator("#media-run")).to_be_enabled(timeout=30000)
                    for name, manifest in (("ts", "index.m3u8"), ("fmp4", "index.m3u8"), ("dash", "index.mpd"), ("dash-template", "index.mpd")):
                        print(f"Testing actual clear stream fixture: {name}", flush=True)
                        # Execute the actual extension-packaged media path, including its
                        # FFmpeg worker and WASM. Save exact output via base64 transfer
                        # rather than interacting with platform file chooser dialogs.
                        result = page.evaluate("""async url=>{
                          const stream=await import(chrome.runtime.getURL('stream-core.js'));
                          const {FFmpeg}=await import(chrome.runtime.getURL('vendor/ffmpeg/index.js'));
                          const engine=new FFmpeg();
                          try{
                            const tracks=await stream.collectStream(url);
                            await engine.load({coreURL:chrome.runtime.getURL('vendor/core/ffmpeg-core.js'),wasmURL:chrome.runtime.getURL('vendor/core/ffmpeg-core.wasm')});
                            for(const [i,t] of tracks.entries())await engine.writeFile('stream-'+i+'.'+t.extension,t.data);
                            const code=await engine.exec(stream.muxArgs(tracks));
                            if(code!==0)throw Error('FFmpeg exited '+code);
                            const bytes=await engine.readFile('galaxy-stream.mp4');
                            let binary='';for(let i=0;i<bytes.length;i+=16384)binary+=String.fromCharCode(...bytes.slice(i,i+16384));
                            return btoa(binary);
                          }finally{engine.terminate();}
                        }""", f"{origin}/{name}/{manifest}")
                        import base64
                        output = ARTIFACTS / f"{name}.mp4"
                        output.write_bytes(base64.b64decode(result))
                        info = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,codec_name:format=duration", "-of", "json", str(output)]))
                        assert {s["codec_type"] for s in info["streams"]} == {"audio", "video"}, info
                        assert 3.9 <= float(info["format"]["duration"]) <= 4.2, info
                        report.append({"sample": name, "result": info})
                    page.screenshot(path=str(ARTIFACTS / "extension-options.png"), full_page=True)
                finally:
                    context.close()
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)
            (ARTIFACTS / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        assert len(report) == 4


if __name__ == "__main__":
    main()
