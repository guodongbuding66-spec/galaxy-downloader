"""Strict no-SHA response metadata plus transport redirect/filename boundaries."""
from __future__ import annotations
import sys
from email.message import Message
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import unittest
from urllib.request import Request
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"local-engine"))
from direct_http_stream import (_SafeRedirect,_request_headers,_response_name,_validated_size)
from aria2_output_guard import Aria2TransferError


def response(status=200,headers=(),chunked=False,url="https://fixture.invalid/path/file.bin"):
    m=Message()
    for key,value in headers:m[key]=value
    return SimpleNamespace(headers=m,status=status,chunked=chunked,geturl=lambda:url)


class DirectResponseTests(unittest.TestCase):
    def test_complete_framing_only(self):
        self.assertEqual(_validated_size(response(headers=[("Content-Length","19")])),19)
        self.assertIsNone(_validated_size(response(headers=[("Transfer-Encoding","chunked")],chunked=True)))
        self.assertEqual(_validated_size(response(206,[("Content-Length","19"),("Content-Range","bytes 0-18/19")])),19)
        for status,headers,chunked in [(206,[("Content-Length","10"),("Content-Range","bytes 0-9/19")],False),(200,[("Content-Length","19"),("Content-Range","bytes 0-18/19")],False),(200,[("Content-Length","19"),("Transfer-Encoding","chunked")],True),(200,[("Transfer-Encoding","chunked")],False),(200,[],False),(200,[("Content-Length","19"),("Content-Length","19")],False),(200,[("Content-Length","19"),("Content-Encoding","gzip")],False),(200,[("Content-Length","19"),("Content-Type","multipart/byteranges")],False)]:
            with self.subTest(status=status,headers=headers),self.assertRaises(Aria2TransferError):_validated_size(response(status,headers,chunked))

    def test_disposition_prefers_utf8_and_preserves_quoted_semicolon(self):
        self.assertEqual(_response_name(response(headers=[("Content-Disposition","attachment; filename=fallback.bin; filename*=UTF-8''%E4%B8%8B%E8%BD%BD.bin")]),""),"下载.bin")
        self.assertEqual(_response_name(response(headers=[("Content-Disposition",'attachment; filename="a;b.bin"')]),""),"a;b.bin")
        self.assertEqual(_response_name(response(headers=[("Content-Disposition","attachment; filename*=ISO-8859-1''caf%E9.bin")]),""),"café.bin")
        self.assertEqual(_response_name(response(url="https://fixture.invalid/path/abc%20def.bin"),""),"abc def.bin")

    def test_duplicate_invalid_and_unsafe_names_fail_closed(self):
        for cd in ['attachment; filename="a.bin"; filename="b.bin"',"attachment; filename*=UTF-8''a.bin; filename*=UTF-8''b.bin","attachment; filename*0*=UTF-8''a; filename*1*=bin","attachment; filename*=UTF-8''%2E%2E%2Fescape.bin","attachment; filename*=UTF-8''%QQ.bin",'attachment; filename="..\\escape.bin"','attachment; filename="unclosed']:
            with self.subTest(cd=cd),self.assertRaises(Aria2TransferError):_response_name(response(headers=[("Content-Disposition",cd)]),"")
        self.assertEqual(_response_name(response(headers=[("Content-Disposition",'attachment; filename="../invalid"')]),"explicit.bin"),"explicit.bin")

    def test_custom_headers_cannot_force_ranges_or_conflicting_framing(self):
        headers=_request_headers(("Authorization: Bearer owned", "Cookie: owned=1","Accept-Encoding: identity"))
        self.assertEqual(headers["authorization"],"Bearer owned")
        self.assertEqual(headers["accept-encoding"],"identity")
        for values in [("Range: bytes=0-5",),("If-Range: etag",),("Host: alternate.invalid",),("Content-Length: 0",),("Accept-Encoding: gzip",),("Cookie: a", "COOKIE: b"),("Proxy-Authorization: secret",)]:
            with self.subTest(values=values),self.assertRaises(Aria2TransferError):_request_headers(values)

    def test_same_origin_retains_auth_cross_origin_rejects_and_downgrade_blocks(self):
        handler=_SafeRedirect()
        auth=Request("https://a.fixture.invalid/path",headers={"Authorization":"Bearer owned","Cookie":"fixture=1"})
        redirected=handler.redirect_request(auth,None,302,"Found",{},"https://a.fixture.invalid/new")
        self.assertEqual(redirected.get_header("Authorization"),"Bearer owned")
        self.assertEqual(redirected.get_header("Cookie"),"fixture=1")
        with patch("direct_http_stream.validated_public_http_url") as public:
            with self.assertRaises(Aria2TransferError):handler.redirect_request(auth,None,302,"Found",{},"https://b.fixture.invalid/new")
            with self.assertRaises(Aria2TransferError):handler.redirect_request(Request("https://a.fixture.invalid/path"),None,302,"Found",{},"http://a.fixture.invalid/new")
            public.assert_not_called()
            plain=Request("https://a.fixture.invalid/path",headers={"Accept":"*/*"})
            # Explicit isolated mock of public DNS policy, not a network test.
            redirected=handler.redirect_request(plain,None,302,"Found",{},"https://b.fixture.invalid/new")
            public.assert_called_once_with("https://b.fixture.invalid/new")
            self.assertIsNone(redirected.get_header("Authorization"))


if __name__=="__main__":unittest.main(verbosity=2)
