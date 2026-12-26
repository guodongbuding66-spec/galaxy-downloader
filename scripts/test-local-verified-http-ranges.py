"""Local strong validator admission, exact interval metadata, byte identity."""
from __future__ import annotations
from email.message import Message
import hashlib
from pathlib import Path
import os
import sys
import tempfile
from types import SimpleNamespace
import unittest
from urllib.request import Request
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"local-engine"))
from aria2_output_guard import Aria2TransferError
from verified_http_ranges import (_eligible,_strong_etag,_validate_range_response,_NoRangeRedirect,
        RangeCheckpoint,VerifiedSpan,PREFIX_BYTES,RANGE_BYTES,MAX_RANGE_SPANS)

TAG='"owned-1"';URL='https://fixture.invalid/owned.bin';TOTAL=8*1024*1024


def response(status=200,headers=(),url=URL,chunked=False):
    m=Message()
    for k,v in headers:m[k]=v
    return SimpleNamespace(status=status,headers=m,geturl=lambda:url,chunked=chunked)


def cp(total=TOTAL):return RangeCheckpoint(URL,TAG,total,"owned.bin",{"accept-encoding":"identity"},(1,2))


class StrongValidatorTests(unittest.TestCase):
    def test_eligible_only_actual_full_response_strong_unique_tag(self):
        good=[("ETag",TAG),("Accept-Ranges","bytes")]
        self.assertEqual(_eligible(response(headers=good),TOTAL,{}),TAG)
        for status,total,headers,caller in [
            (206,TOTAL,good,{}),(200,None,good,{}),(200,PREFIX_BYTES,good,{}),
            (200,TOTAL,[("ETag",'W/"owned-1"'),("Accept-Ranges","bytes")],{}),
            (200,TOTAL,[*good,("ETag",TAG)],{}),(200,TOTAL,[("ETag",TAG)],{}),
            (200,TOTAL,[*good,("Vary","Accept, *")],{}),(200,TOTAL,good,{"if-match":"owned"}),
            (200,MAX_RANGE_SPANS*RANGE_BYTES+PREFIX_BYTES,good,{})]:
            with self.subTest(status=status,total=total,headers=headers,caller=caller):self.assertIsNone(_eligible(response(status,headers),total,caller))
        for value in ('""','"a", "b"','W/"owned-1"','"a\nb"','"a b"'):
            self.assertIsNone(_strong_etag(response(headers=[("ETag",value)])))

    def test_every_range_exact_identity_total_length(self):
        hdr=[("ETag",TAG),("Content-Range",f"bytes 10-19/{TOTAL}"),("Content-Length","10")]
        _validate_range_response(response(206,hdr),cp(),10,20)
        for status,values,url,chunked in [
            (200,hdr,URL,False),(206,hdr,URL+"?changed",False),(206,[("ETag",'"changed"'),*hdr[1:]],URL,False),
            (206,hdr[1:],URL,False),(206,[("ETag",'W/"owned-1"'),*hdr[1:]],URL,False),
            (206,[("ETag",TAG),("Content-Range",f"bytes 9-18/{TOTAL}"),("Content-Length","10")],URL,False),
            (206,[("ETag",TAG),("Content-Range",f"bytes 10-19/{TOTAL+1}"),("Content-Length","10")],URL,False),
            (206,[*hdr,("Content-Length","10")],URL,False),(206,[*hdr,("Transfer-Encoding","chunked")],URL,True),
            (206,[*hdr,("Content-Encoding","gzip")],URL,False),(206,[*hdr,("Content-Type","multipart/byteranges")],URL,False)]:
            with self.subTest(status=status,values=values,url=url,chunked=chunked),self.assertRaises(Aria2TransferError):_validate_range_response(response(status,values,url,chunked),cp(),10,20)

    def test_disjoint_coverage_and_missing_intervals(self):
        checkpoint=cp(100)
        for a,b in [(70,90),(0,10),(30,50),(10,20)]:checkpoint.record(VerifiedSpan(a,b,b"x"*32))
        self.assertEqual(checkpoint.verified_bytes,60)
        self.assertEqual(list(checkpoint.missing()),[(20,30),(50,70),(90,100)])
        for a,b in [(0,1),(9,11),(49,51),(100,101),(-1,0),(50,50)]:
            with self.subTest(a=a,b=b),self.assertRaises(Aria2TransferError):checkpoint.record(VerifiedSpan(a,b,b"x"*32))

    def test_byte_recheck_does_not_admit_same_length_modified_local_content(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"owned.bin";p.write_bytes(b"abcdefghij")
            info=p.stat();checkpoint=RangeCheckpoint(URL,TAG,10,"owned.bin",{},(info.st_dev,info.st_ino))
            checkpoint.record(VerifiedSpan(0,4,hashlib.sha256(b"abcd").digest()))
            with p.open("r+b") as handle:self.assertTrue(checkpoint.verify_local(handle,final=False,cancelled=lambda:False))
            with p.open("r+b") as handle:
                handle.seek(1);handle.write(b"X");handle.flush()
            os.utime(p,ns=(info.st_atime_ns,info.st_mtime_ns))
            with p.open("r+b") as handle,self.assertRaisesRegex(Aria2TransferError,"区间字节变化"):
                checkpoint.verify_local(handle,final=False,cancelled=lambda:False)

    def test_final_verify_never_accepts_sparse_gap_and_honors_cancel(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"owned.bin";p.write_bytes(b"abcdefghij");info=p.stat()
            checkpoint=RangeCheckpoint(URL,TAG,10,"owned.bin",{},(info.st_dev,info.st_ino))
            checkpoint.record(VerifiedSpan(0,2,hashlib.sha256(b"ab").digest()))
            checkpoint.record(VerifiedSpan(8,10,hashlib.sha256(b"ij").digest()))
            with p.open("rb") as handle,self.assertRaisesRegex(Aria2TransferError,"覆盖不完整"):
                checkpoint.verify_local(handle,final=True,cancelled=lambda:False)
            with p.open("rb") as handle:self.assertFalse(checkpoint.verify_local(handle,final=True,cancelled=lambda:True))
            checkpoint.record(VerifiedSpan(2,8,hashlib.sha256(b"cdefgh").digest()))
            with p.open("rb") as handle:self.assertTrue(checkpoint.verify_local(handle,final=True,cancelled=lambda:False))
            self.assertIsNotNone(checkpoint.final_stamp)

    def test_range_redirect_refused_and_response_closed(self):
        class Fake:
            closed=False
            def close(self):self.closed=True
        fp=Fake()
        with self.assertRaises(Aria2TransferError):_NoRangeRedirect().redirect_request(Request(URL),fp,302,"Found",{},URL+"?change")
        self.assertTrue(fp.closed)


if __name__=="__main__":unittest.main(verbosity=2)
