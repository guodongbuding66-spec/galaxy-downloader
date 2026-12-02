import io
import struct
import unittest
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
        for url in ("file:///etc/passwd","https://user:pass@example.com/x","http://127.0.0.1/x","http://[::1]/","http://localhost/","http://192.168.0.1/"):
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

    def test_not_claim_rejected_download(self):
        with self.assertRaises(RuntimeError):
            dispatch({"op":"download","url":"https://example.com/a","quality":"best"},lambda *a,**kw:{"ok":False,"accepted":False,"message":"busy"})


if __name__=="__main__":
    unittest.main()
