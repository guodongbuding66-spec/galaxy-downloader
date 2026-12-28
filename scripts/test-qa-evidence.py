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

    def test_collection_exact_assertion_inventory(self):
        checks={"case/a":True,"case/b":True}
        expected=(2,hashlib.sha256(b"case/a\ncase/b").hexdigest())
        verify_module.verify_check_inventory(checks,expected)
        for invalid in ({"case/a":True,"case/c":True},{"case/a":True,"case/b":1},{"case/a":True,"case/b":False},{"case/a":True}):
            with self.subTest(invalid=invalid), self.assertRaises(AssertionError):
                verify_module.verify_check_inventory(invalid,expected)

    def test_collection_row_transfer_source_track_and_receipt(self):
        import copy
        from urllib.parse import urlencode
        backend="https://backend.owned.invalid"
        query={"url":["https://owned.invalid/p2"],"type":["audio"],"quality":["best"]}
        anchor={"kind":"anchor","href":backend+"/api/download?"+urlencode(query,doseq=True),"download":"","fixturePreventedUnsafeLocal":False}
        request={"method":"GET","origin":backend,"path":"/api/download","phase":"row-download","status":200,
                 "forwarded":False,"kind":"typed-resolver","fixtureKey":"p2-audio","query":query}
        scene={"actualDownloadGETs":[request],"downloadRequests":[request],"generatedAnchors":[anchor],"clicks":[anchor]}
        self.assertEqual(verify_module.verify_collection_row_transfer(scene,backend,query,"fixtureKey","p2-audio","typed-resolver"),request)
        for invalid in ("wrong-track","wrong-source","forwarded","wrong-anchor","blank-extra-url","missing-download","extra-wrong-head","unsafe-local"):
            with self.subTest(invalid=invalid):
                changed=copy.deepcopy(scene)
                if invalid=="wrong-track":changed["downloadRequests"][0]["query"]["type"]=["video"]
                elif invalid=="wrong-source":changed["downloadRequests"][0]["query"]["url"]=["https://owned.invalid/p1"]
                elif invalid=="forwarded":changed["downloadRequests"][0]["forwarded"]=True
                elif invalid=="wrong-anchor":changed["generatedAnchors"][0]["href"]=backend+"/api/download?url=https%3A%2F%2Fowned.invalid%2Fp1"
                elif invalid=="blank-extra-url":changed["generatedAnchors"][0]["href"]+="&url="
                elif invalid=="missing-download":changed["generatedAnchors"][0]["download"]=None
                elif invalid=="extra-wrong-head":changed["downloadRequests"].append({**request,"method":"HEAD","fixtureKey":"p1-video"})
                else:changed["generatedAnchors"][0]["fixturePreventedUnsafeLocal"]=True
                with self.assertRaises(AssertionError):
                    verify_module.verify_collection_row_transfer(changed,backend,query,"fixtureKey","p2-audio","typed-resolver")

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
