import io
import json
import struct
import subprocess
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from native_host import dispatch, read_message, write_message, public_url, MAX_INPUT


class NativeHostTest(unittest.TestCase):
    def test_framing(self):
        stream=io.BytesIO()
        write_message(stream, {"op":"parse","url":"https://example.com/作品"})
        stream.seek(0)
        self.assertEqual(read_message(stream)["url"], "https://example.com/作品")
        self.assertIsNone(read_message(stream))

    def test_reject_bad_length(self):
        for size in (0, MAX_INPUT+1):
            with self.assertRaises(ValueError):
                read_message(io.BytesIO(struct.pack("=I", size)))

    def test_reject_unsafe_urls(self):
        for url in ("file:///etc/passwd","https://user:pass@example.com/x","http://127.0.0.1/x","http://[::1]/","http://localhost/","http://192.168.0.1/","http://127.1/","http://2130706433/","http://0x7f000001/","http://host.local/"):
            with self.assertRaises(ValueError):
                public_url(url)

    def test_parse_never_requests_browser_cookies(self):
        def fake(path, payload, timeout):
            self.assertEqual(path,"/parse")
            self.assertEqual(payload,{"url":"https://example.com/post","browser":"none"})
            return {"success":True,"data":{"title":"demo","desc":"作品文案","author":"author","secret":"not returned"}}
        result=dispatch({"op":"parse","url":"https://example.com/post","browser":"chrome"},fake)
        self.assertEqual(result["caption"],"作品文案")
        self.assertNotIn("secret",result)

    def test_download_allowlist(self):
        def fake(path,payload,timeout):
            self.assertEqual(path,"/download")
            self.assertEqual(payload["videoQuality"],"1080p")
            self.assertEqual(payload["browser"],"none")
            self.assertNotIn("command",payload)
            return {"ok":True,"accepted":True}
        self.assertTrue(dispatch({"op":"download","url":"https://example.com/a","quality":"1080p","command":"not passed"},fake)["ok"])
        with self.assertRaises(ValueError):
            dispatch({"op":"download","url":"https://example.com/a","quality":"arbitrary"},fake)

    def test_reject_arbitrary_operation(self):
        with self.assertRaises(ValueError):
            dispatch({"op":"shell"})

    def test_stdio_process_and_loopback_fixture(self):
        received = []
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass
            def reply(self, value, status=200):
                raw = json.dumps(value, ensure_ascii=False).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
            def do_GET(self):
                self.reply({"ok":True,"version":"fixture","ytDlpReady":True})
            def do_POST(self):
                payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                received.append((self.path, payload, self.headers.get("Cookie"), self.headers.get("Origin")))
                if self.path == "/parse":
                    self.reply({"success":True,"data":{"title":"测试","desc":"作品文案"}})
                elif self.path == "/download":
                    self.reply({"ok":True,"accepted":True}, 202)
                else:
                    self.reply({"error":"unknown route"},404)
        server = ThreadingHTTPServer(("127.0.0.1",0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            def call(message):
                raw = json.dumps(message).encode("utf-8")
                process = subprocess.run([sys.executable, "-c", "import native_host,sys; native_host.BASE=sys.argv[1]; raise SystemExit(native_host.main())", f"http://127.0.0.1:{server.server_port}"],
                                         cwd=Path(__file__).resolve().parent, input=struct.pack("=I",len(raw))+raw, capture_output=True, check=True, timeout=10)
                size = struct.unpack("=I",process.stdout[:4])[0]
                self.assertEqual(size,len(process.stdout)-4)
                return json.loads(process.stdout[4:])
            self.assertTrue(call({"op":"status"})["ytDlpReady"])
            self.assertEqual(call({"op":"parse","url":"https://example.com/post"})["caption"],"作品文案")
            self.assertEqual(received[-1],("/parse",{"url":"https://example.com/post","browser":"none"},None,None))
            self.assertTrue(call({"op":"download","url":"https://example.com/post","quality":"1080p"})["ok"])
            self.assertEqual(received[-1][1]["videoQuality"],"1080p")
            self.assertFalse(call({"op":"shell"})["ok"])
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def test_asr_media_library_is_filtered_and_token_forwarded(self):
        media_id = "a"*32
        def call(path, payload=None, timeout=5, token=""):
            self.assertEqual(token, "test-token")
            if path.endswith("type=video"):
                return {"ok":True,"items":[{"id":media_id,"mediaType":"video","title":"demo","path":"private"},{"id":"invalid","mediaType":"video"}]}
            return {"ok":True,"items":[]}
        result=dispatch({"op":"asr-list","token":"test-token"},asr_call=call)
        self.assertEqual(result["items"],[{"id":media_id,"mediaType":"video","title":"demo"}])

    def test_asr_transcript_routes_and_partial_budget(self):
        media_id="b"*32
        calls=[]
        def call(path,payload=None,timeout=5,token=""):
            calls.append(path)
            if path=="/v1/asr/transcribe":
                self.assertEqual(payload["language"],"zh")
                return {"ok":True,"transcript":{"ready":True,"mediaId":media_id}}
            if path.endswith("/index"):
                return {"ok":True,"segmentCount":3}
            return {"ok":True,"segments":[{"startSeconds":0,"endSeconds":1,"text":"你好"},{"startSeconds":1,"endSeconds":2,"text":"x"*600000},{"startSeconds":2,"endSeconds":3,"text":"end"}]}
        result=dispatch({"op":"asr-transcribe","mediaId":media_id,"language":"zh"},asr_call=call)
        self.assertEqual(calls,["/v1/asr/transcribe","/v1/transcripts/"+media_id+"/index","/v1/transcripts/"+media_id+"?limit=5000"])
        self.assertEqual(result["segments"],[{"startSeconds":0.0,"endSeconds":1.0,"text":"你好"}])
        self.assertTrue(result["partial"])
        self.assertEqual(result["total"],3)

    def test_asr_validation_before_network(self):
        def forbidden(*args,**kwargs):
            self.fail("invalid message made network request")
        for message in ({"op":"asr-list","token":"x\nInjected: yes"},{"op":"asr-transcribe","mediaId":"../secrets"},{"op":"asr-transcribe","mediaId":"c"*32,"language":"unsupported"}):
            with self.assertRaises(ValueError):
                dispatch(message,asr_call=forbidden)

    def test_not_claim_rejected_download(self):
        with self.assertRaises(RuntimeError):
            dispatch({"op":"download","url":"https://example.com/a","quality":"best"},lambda *a,**kw:{"ok":False,"accepted":False,"message":"busy"})


if __name__=="__main__":
    unittest.main()
