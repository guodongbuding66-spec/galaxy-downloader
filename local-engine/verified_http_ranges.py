"""Opt-in, session-only strong HTTP validator ranges; no guessed identity.

Strong ETags express the origin's version assertion, not a trusted checksum.
Accept only exact same-URL, same-ETag, identity-encoded 206 responses, and
record each complete disjoint span with a local SHA-256. Verify retained
bytes before reusing them and all coverage again before publication.
"""
from __future__ import annotations

from bisect import bisect_left
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
import hashlib
from http.client import HTTPException, IncompleteRead
import os
from pathlib import Path
import re
import shutil
import stat
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urldefrag
from urllib.request import HTTPRedirectHandler, Request

from aria2_output_guard import Aria2TransferError, _entry_stamp, _reparse
from direct_http_stream import (SingleHttpResponseTransfer, _CHUNK, _TIMEOUT, _content_length,
                                _origin, _request_headers, _response_blocks)
from http_open_gate import OpeningSocketGate

PREFIX_BYTES = 1024*1024
RANGE_BYTES = 2*1024*1024
MAX_RANGE_CONNECTIONS = 4
MAX_RANGE_SPANS = 65_536
_STRONG_ETAG = re.compile(r'"[\x21\x23-\x7e]{1,512}"')
_RANGE = re.compile(r"bytes ([0-9]{1,19})-([0-9]{1,19})/([0-9]{1,19})",re.IGNORECASE)
_CONDITIONAL = {"if-match","if-none-match","if-unmodified-since","if-modified-since","if-range"}


def _header_fingerprint(headers: dict[str,str]) -> bytes:
    # Never export/persist these inputs; only compare the in-session hash.
    value=b"\0".join((k+":"+v).encode("utf-8") for k,v in sorted(headers.items()))
    return hashlib.sha256(value).digest()


def _strong_etag(response) -> str | None:
    values=response.headers.get_all("ETag",[])
    if len(values)==1 and _STRONG_ETAG.fullmatch(values[0].strip()):
        return values[0].strip()
    return None


@dataclass(frozen=True, order=True)
class VerifiedSpan:
    start: int
    end: int  # exclusive
    digest: bytes = field(compare=False,repr=False)


class RangeCheckpoint:
    """Volatile, bound to one private inode and the exact response identity."""
    def __init__(self, url: str, etag: str, total: int, name: str,
                 headers: dict[str,str], file_identity: tuple[int,int]):
        self.url,self.etag,self.total,self.name=url,etag,total,name
        self.headers_fingerprint=_header_fingerprint(headers)
        self.file_identity=file_identity
        self._spans: list[VerifiedSpan]=[]
        self._bytes=0
        self._lock=threading.RLock()
        self.valid=True
        self.final_stamp: tuple[int,...] | None=None

    @property
    def verified_bytes(self) -> int:
        with self._lock:return self._bytes

    def spans(self) -> tuple[VerifiedSpan,...]:
        with self._lock:return tuple(self._spans)

    def record(self, span: VerifiedSpan) -> None:
        with self._lock:
            if not (0<=span.start<span.end<=self.total) or len(span.digest)!=32 or len(self._spans)>=MAX_RANGE_SPANS:
                raise Aria2TransferError("已核验区间超出安全范围。")
            index=bisect_left(self._spans,span)
            if (index and self._spans[index-1].end>span.start) or (index<len(self._spans) and self._spans[index].start<span.end):
                raise Aria2TransferError("核验区间重叠，拒绝发布。")
            self._spans.insert(index,span)
            self._bytes+=span.end-span.start

    def missing(self):
        point=0
        for span in (*self.spans(),VerifiedSpan(self.total,self.total,b"")):
            while point<span.start:
                end=min(span.start,point+RANGE_BYTES)
                yield point,end
                point=end
            point=span.end

    def verify_local(self, handle, *, final: bool, cancelled) -> bool:
        """Re-read every committed span; stat metadata alone is not proof."""
        before=os.fstat(handle.fileno())
        if ((before.st_dev,before.st_ino)!=self.file_identity or not stat.S_ISREG(before.st_mode) or
                before.st_nlink!=1 or _reparse(before)):
            raise Aria2TransferError("强 ETag 暂存文件身份已变化，停止续传。")
        cursor=0
        spans=self.spans()
        for span in spans:
            if cancelled():return False
            if final and span.start!=cursor:
                raise Aria2TransferError("文件区间覆盖不完整，停止发布。")
            handle.seek(span.start)
            digest=hashlib.sha256();left=span.end-span.start
            while left:
                if cancelled():return False
                amount=min(left,_CHUNK);block=handle.read(amount)
                if len(block)!=amount:
                    raise Aria2TransferError("已核验的本地暂存区间缺失。")
                digest.update(block);left-=amount
            if digest.digest()!=span.digest:
                raise Aria2TransferError("已核验的本地暂存区间字节变化，不能继续或发布。")
            cursor=span.end
        after=os.fstat(handle.fileno())
        if _entry_stamp(before)!=_entry_stamp(after):
            raise Aria2TransferError("暂存文件在核验时变化，停止续传。")
        if final:
            if cursor!=self.total or self.verified_bytes!=self.total or after.st_size!=self.total:
                raise Aria2TransferError("文件区间覆盖或实际长度不完整，停止发布。")
            self.final_stamp=_entry_stamp(after)
        return True


def _eligible(response,total: int|None,headers: dict[str,str]) -> str|None:
    """Use actual initial GET metadata, never HEAD or mere Range support."""
    if (response.status!=200 or total is None or total<2*PREFIX_BYTES or
            (total-PREFIX_BYTES+RANGE_BYTES-1)//RANGE_BYTES+1>MAX_RANGE_SPANS or
            _CONDITIONAL.intersection(headers)):
        return None
    accept=response.headers.get_all("Accept-Ranges",[])
    vary=response.headers.get_all("Vary",[])
    if len(accept)!=1 or accept[0].strip().lower()!="bytes" or any("*" in [s.strip() for s in v.split(",")] for v in vary):
        return None
    return _strong_etag(response)


class _NoRangeRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        fp.close()
        raise Aria2TransferError("区间响应尝试重定向，不能验证同一最终资源，未执行重定向。")


def _validate_range_response(response, checkpoint: RangeCheckpoint,start: int,end: int) -> None:
    if response.status!=206 or urldefrag(response.geturl())[0]!=checkpoint.url:
        raise Aria2TransferError("服务端未返回同一资源的 HTTP 206 区间；停止拼接。")
    if _strong_etag(response)!=checkpoint.etag:
        raise Aria2TransferError("强 ETag 缺失、变弱或已经变化；停止拼接。")
    if response.headers.get_all("Transfer-Encoding",[]) or response.chunked:
        raise Aria2TransferError("区间响应传输编码不明确，停止拼接。")
    codings=response.headers.get_all("Content-Encoding",[])
    if codings and (len(codings)!=1 or codings[0].strip().lower()!="identity"):
        raise Aria2TransferError("区间响应表示编码已变化，停止拼接。")
    if len(response.headers.get_all("Content-Type",[]))>1 or response.headers.get_content_type().lower().startswith("multipart/"):
        raise Aria2TransferError("多部分区间无法验证单一文件，停止拼接。")
    fields=response.headers.get_all("Content-Range",[])
    match=_RANGE.fullmatch(fields[0].strip()) if len(fields)==1 else None
    if not match or tuple(map(int,match.groups()))!=(start,end-1,checkpoint.total) or _content_length(response)!=end-start:
        raise Aria2TransferError("区间范围、总长或响应长度与预期不一致，停止拼接。")


class _RangeOpeningDeadline(OSError):
    pass


class VerifiedETagTransfer(SingleHttpResponseTransfer):
    """R19 single response unless an actual strong validator is eligible."""
    def __init__(self, source, stage, file_name, headers, on_progress, *, connections: int,
                 checkpoint: RangeCheckpoint|None, enable_ranges: bool):
        super().__init__(source,stage,file_name,headers,on_progress)
        self.connections=max(1,min(MAX_RANGE_CONNECTIONS,connections))
        self.checkpoint=checkpoint
        self.enable_ranges=enable_ranges
        self._abort=threading.Event()
        self._range_gates=set()
        self._write_lock=threading.Lock()
        self.range_active_connections=0

    def _stop_ranges(self) -> None:
        self._abort.set()
        with self._lock:gates=tuple(self._range_gates)
        for gate in gates:gate.abort()

    def terminate(self) -> None:
        super().terminate();self._stop_ranges()

    def _download_response(self,response,total,name):
        headers=_request_headers(self.headers)
        etag=_eligible(response,total,headers) if self.enable_ranges else None
        if not etag:
            return super()._download_response(response,total,name)
        # Bind to the actually opened final effective URL. All subsequent
        # ranges go directly there, never follow another redirect.
        url=urldefrag(response.geturl())[0];_origin(url)
        path=self.stage/name
        with path.open("xb+") as handle:
            info=os.fstat(handle.fileno())
            if not info.st_ino or info.st_nlink!=1 or _reparse(info):
                raise Aria2TransferError("无法验证本任务强 ETag 暂存文件身份。")
            prefix=0;digest=hashlib.sha256();self.on_progress(0,"","")
            while prefix<PREFIX_BYTES:
                if self._cancel.is_set():return 143,"已停止；首个核验区间尚未完成。"
                block=response.read(min(_CHUNK,PREFIX_BYTES-prefix))
                if not block:return 2,"初始完整响应中断，未确认完整首个区间。"
                if self._cancel.is_set():return 143,"已停止；首个核验区间尚未完成。"
                if handle.write(block)!=len(block):
                    raise Aria2TransferError("无法安全写入本地首个核验区间。")
                digest.update(block);prefix+=len(block)
            handle.flush()
            checkpoint=RangeCheckpoint(url,etag,total,name,headers,(info.st_dev,info.st_ino))
            checkpoint.record(VerifiedSpan(0,prefix,digest.digest()))
            self.checkpoint=checkpoint
            self.range_active_connections=1
            self.on_progress(min(99,int(100*prefix/total)),"","")
            if self.connections==1 or total<8*PREFIX_BYTES:
                # Do not impose extra requests on a single-connection or
                # small task. The remaining bytes of this same initial 200
                # can be recorded in bounded local spans. A later pause can
                # still resume only the complete verified prefix/spans.
                return self._finish_initial_response(response,handle,checkpoint)
            # Intentional end of the initial full GET after exactly the proven
            # prefix. Later ranges are separate fully checked representations.
            response.close()
            with self._lock:self._socket=None
            if self._cancel.is_set():return 143,"已暂停并保留已核验区间。"
            return self._ranges(handle,headers)

    def _finish_initial_response(self,response,handle,cp)->tuple[int,str]:
        position=PREFIX_BYTES;started=time.monotonic();self.range_active_connections=1
        while position<cp.total:
            end=min(cp.total,position+RANGE_BYTES);cursor=position;digest=hashlib.sha256()
            while cursor<end:
                if self._cancel.is_set():return 143,"已停止；完整核验区间保留。"
                block=response.read(min(_CHUNK,end-cursor))
                if not block:return 2,"初始响应中断；完整核验区间保留。"
                if self._cancel.is_set():return 143,"已停止；完整核验区间保留。"
                if handle.write(block)!=len(block):
                    cp.valid=False;raise Aria2TransferError("无法安全写入本地核验区间。")
                digest.update(block);cursor+=len(block)
            handle.flush();cp.record(VerifiedSpan(position,end,digest.digest()));position=end
            rate=(position-PREFIX_BYTES)/max(.001,time.monotonic()-started)
            self.on_progress(min(99,int(100*position/cp.total)),f"{rate/1024:.1f}KiB" if rate else "",
                             str(int((cp.total-position)/rate))+"s" if rate else "")
        self.range_active_connections=0
        try:
            if not cp.verify_local(handle,final=True,cancelled=self._cancel.is_set):
                return 143,"已停止；核验区间保留。"
        except Aria2TransferError:
            cp.valid=False;raise
        return 0,""

    def _fetch(self,handle,headers,start,end)->VerifiedSpan|None:
        if self._cancel.is_set() or self._abort.is_set():return None
        cp=self.checkpoint
        assert cp is not None
        range_headers={**headers,"Range":f"bytes={start}-{end-1}","If-Match":cp.etag}
        request=Request(cp.url,headers=range_headers,method="GET")
        gate=OpeningSocketGate(lambda:self._cancel.is_set() or self._abort.is_set())
        with self._lock:self._range_gates.add(gate)
        try:
            with gate.open(request,_NoRangeRedirect(),timeout=_TIMEOUT) as response:
                if self._cancel.is_set() or self._abort.is_set():return None
                _validate_range_response(response,cp,start,end)
                received=0;digest=hashlib.sha256();blocks=iter(_response_blocks(response))
                while True:
                    if self._cancel.is_set() or self._abort.is_set():return None
                    try:block=next(blocks)
                    except StopIteration:break
                    if self._cancel.is_set() or self._abort.is_set():return None
                    if received+len(block)>end-start:
                        raise Aria2TransferError("区间响应实际字节超出声明范围。")
                    with self._write_lock:
                        handle.seek(start+received)
                        if handle.write(block)!=len(block):
                            raise OSError("short local write")
                    digest.update(block);received+=len(block)
                if received!=end-start:
                    raise IncompleteRead(b"",end-start-received)
                return VerifiedSpan(start,end,digest.digest())
        except HTTPError as exc:
            exc.close()
            if exc.code in {408,500,502,503,504}:
                raise OSError("transient HTTP range failure") from exc
            raise Aria2TransferError(f"区间请求 HTTP {exc.code}，不能验证同一版本；未发布文件。") from exc
        except (HTTPException,URLError,TimeoutError,OSError) as exc:
            if gate.expired:
                raise _RangeOpeningDeadline("range response header deadline") from exc
            raise
        finally:
            gate.release()
            with self._lock:self._range_gates.discard(gate)

    def _ranges(self,handle,headers)->tuple[int,str]:
        cp=self.checkpoint
        assert cp is not None and cp.valid
        started=time.monotonic();initial=cp.verified_bytes
        jobs=iter(cp.missing());pending=set();permanent=None;transient=False;opening_deadline=False
        def enqueue(pool):
            if self._cancel.is_set() or self._abort.is_set():return
            try:start,end=next(jobs)
            except StopIteration:return
            pending.add(pool.submit(self._fetch,handle,headers,start,end))
        def progress():
            gained=cp.verified_bytes-initial
            rate=gained/max(.001,time.monotonic()-started)
            eta=str(int((cp.total-cp.verified_bytes)/rate))+"s" if rate else ""
            with self._lock:self.range_active_connections=sum(gate.has_socket for gate in self._range_gates)
            self.on_progress(min(99,int(100*cp.verified_bytes/cp.total)),f"{rate/1024:.1f}KiB" if rate else "",eta)
        with ThreadPoolExecutor(max_workers=self.connections,thread_name_prefix="GalaxyETag") as pool:
            for _ in range(self.connections):enqueue(pool)
            progress()
            while pending:
                done,_=wait(pending,return_when=FIRST_COMPLETED)
                for future in done:
                    pending.remove(future)
                    try:
                        span=future.result()
                        if span is not None:cp.record(span)
                    except Aria2TransferError as exc:
                        permanent=exc;self._stop_ranges()
                    except (HTTPException,URLError,TimeoutError,OSError) as exc:
                        if not self._cancel.is_set():
                            transient=True
                            opening_deadline=opening_deadline or isinstance(exc,_RangeOpeningDeadline)
                        self._stop_ranges()
                    except Exception:
                        permanent=Aria2TransferError("无法安全解析或记录核验区间。");self._stop_ranges()
                if not self._abort.is_set() and not self._cancel.is_set():
                    for _ in done:enqueue(pool)
                progress()
        # Every worker and socket has finished before reading or publishing.
        self.range_active_connections=0
        try:handle.flush()
        except OSError as exc:
            cp.valid=False;raise Aria2TransferError("无法安全写入已核验区间。") from exc
        if permanent is not None:
            cp.valid=False
            raise permanent
        if self._cancel.is_set():return 143,"已停止；完整核验区间保留，未完成区间将重新请求。"
        if opening_deadline:return 2,"核验区间连接及响应头总时限已到；完整区间保留，未发布文件。"
        if transient:return 2,"核验区间连接中断，完整区间已保留。"
        try:
            if not cp.verify_local(handle,final=True,cancelled=self._cancel.is_set):
                return 143,"已停止；核验区间保留。"
        except Aria2TransferError:
            cp.valid=False
            raise
        return 0,""

    def run(self)->tuple[int,str]:
        if self.checkpoint is None:
            return super().run()
        code=1;cp=self.checkpoint
        try:
            headers=_request_headers(self.headers)
            if not cp.valid or _header_fingerprint(headers)!=cp.headers_fingerprint:
                cp.valid=False
                raise Aria2TransferError("本任务强 ETag 或原始请求条件已变化，不能继续。")
            path=self.stage/cp.name
            flags=os.O_RDWR|getattr(os,"O_NOFOLLOW",0)|getattr(os,"O_BINARY",0)
            with os.fdopen(os.open(path,flags),"r+b") as handle:
                try:
                    if not cp.verify_local(handle,final=False,cancelled=self._cancel.is_set):
                        return 143,"已停止本地断点核验。"
                except Aria2TransferError:
                    cp.valid=False
                    raise
                if cp.total-cp.verified_bytes>shutil.disk_usage(self.stage).free:
                    raise Aria2TransferError("核验区间所需磁盘空间不足；旧核验区间保留。")
                code,detail=self._ranges(handle,headers)
                return code,detail
        except (HTTPException,URLError,TimeoutError,OSError):
            if self._cancel.is_set():return 143,"已停止。"
            return 2,"本任务核验区间连接或写入中断；未发布文件。"
        finally:
            self._code=code
