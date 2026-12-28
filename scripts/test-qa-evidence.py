"""Unit contract for screenshot receipt names and admission, not a UI test."""
import hashlib
import importlib
import struct
import zlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from qa_evidence import receipt, target

verify_module = importlib.import_module("verify-qa-evidence")


class EvidenceContract(unittest.TestCase):
    def test_hls_audio_receipts_admit_expected_and_reject_wrong_requests_or_output(self):
        prefix=["master.m3u8","video/child.m3u8","video/v.ts"]
        good={"mediaRequests":prefix+["audio/default.m3u8","audio/tracks/silence.ts"],"pageErrors":0,"downloads":1,
              "bytes":3000,"sha256":"1"*64,"fullDecode":True,"fullVideoSha256":"8ea21d32a2b137fa64b10c928a59f1046d2c776b02a10ef9db91699ab63da3fc",
              "fullPcmSha256":hashlib.sha256(bytes(98304)).hexdigest(),
              "streams":[{"codec_name":"h264","nb_frames":"8","duration":"1"},{"codec_name":"aac","sample_rate":"48000","duration":"1.024"}]}
        check=lambda case,result,receipt: verify_module.verify_checks("hls-default-audio",case,result,receipt)
        check("final-default","PASS",good)
        for bad in ({"downloads":0},{"fullVideoSha256":"2"*64},{"fullPcmSha256":None},{"streams":good["streams"][:1]},{"mediaRequests":prefix}):
            with self.assertRaises(AssertionError):check("final-default","PASS",{**good,**bad})
        deny={"pageErrors":0,"downloads":0,"mediaRequests":prefix,"retryAvailable":True}
        for case in ("final-inband-missing","final-inband-missing-off","final-missing","final-ambiguous"):
            check(case,"EXPECTED_REJECTION",deny)
            with self.assertRaises(AssertionError):check(case,"EXPECTED_REJECTION",{**deny,"downloads":1})
        check("raw-missing","EXPECTED_REJECTION",{**deny,"mediaRequests":prefix[:1]})
        with self.assertRaises(AssertionError):check("raw-missing","EXPECTED_REJECTION",deny)
        with self.assertRaises(AssertionError):check("final-default","EXPECTED_REJECTION",deny)

    def test_disabled_does_not_create_directory(self):
        with patch.dict(os.environ, {"GALAXY_QA_EVIDENCE_DIR": ""}):
            self.assertIsNone(target("suite", "case", "about:blank"))

    def test_valid_name_and_loopback_only(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {"GALAXY_QA_EVIDENCE_DIR": d}):
            result = target("suite", "case.x", "http://127.0.0.1:8787/zh")
            self.assertEqual(result, Path(d) / "suite" / "case.x")
            for url in ("https://example.invalid", "file:///tmp/x", "http://localhost.example.invalid"):
                with self.subTest(url=url), self.assertRaises(ValueError):
                    target("suite", "case", url)
            for key in ("../escape", "x/y", ".hidden", ""):
                with self.subTest(key=key), self.assertRaises(ValueError):
                    target("suite", key, "http://localhost")

    def test_pair_hash_and_no_overwrite(self):
        # Minimal PNG-signature payload tests the receipt contract only.
        # Real PNG decoding/capture is independently exercised by Playwright.
        fixture = b"\x89PNG\r\n\x1a\nunit-test"
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {"GALAXY_QA_EVIDENCE_DIR": d}):
            path = target("suite", "case.x", "http://localhost/zh")
            receipt(path, fixture, "EXPECTED_REJECTION", {"width":390,"height":844}, {"downloads":0})
            png = Path(str(path)+".png")
            row = json.loads(Path(str(path)+".json").read_text())
            self.assertEqual(row["screenshot"], "case.x.png")
            self.assertEqual(row["screenshotSha256"], hashlib.sha256(png.read_bytes()).hexdigest())
            self.assertEqual(row["outcome"], "EXPECTED_REJECTION")
            with self.assertRaises(FileExistsError):
                receipt(path, fixture, "PASS", None, {})
            with self.assertRaises(ValueError):
                receipt(path, b"not a PNG", "PASS", None, {})

    def test_verifier_rejects_signature_only_and_bad_checks(self):
        with self.assertRaises(AssertionError):
            verify_module.png_dimensions(b"\x89PNG\r\n\x1a\nnot-an-image")
        with self.assertRaises(AssertionError):
            verify_module.verify_checks("video-export", "muxed-direct", "PASS", {"placeholder": True})
        with self.assertRaises(AssertionError):
            verify_module.verify_checks("parser-refusal", "http-403-html", "EXPECTED_REJECTION",
                {"parserCalls":["document","next-parser"],"fakeResult":0,"expectedFallback":False})

    def test_valid_png_crc_dimensions_and_corruption(self):
        def chunk(kind, value):
            return struct.pack(">I", len(value))+kind+value+struct.pack(">I",zlib.crc32(kind+value))
        fixture = (b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",1,1,8,6,0,0,0))
                   +chunk(b"IDAT",zlib.compress(b"\0\xff\0\0\xff"))+chunk(b"IEND",b""))
        self.assertEqual(verify_module.png_dimensions(fixture),(1,1))
        with self.assertRaises(AssertionError):
            verify_module.png_dimensions(fixture[:-1]+bytes([fixture[-1]^1]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
