"""One framed HTTP representation for unverified direct-file downloads.

aria2 can assemble multiple ranges even with split=1/max-tries=1 when an
origin returns an unsolicited partial 206. Never infer that the resulting
bytes belong to one entity without a trusted digest. The session owns the
private staging directory; this transport writes one exclusive file there.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
from http.client import HTTPException, IncompleteRead
import os
import re
import shutil
import socket
import stat
import threading
import time
from pathlib import Path
from typing import Callable
from urllib.error import HTTPError, URLError
from urllib.parse import unquote, unquote_to_bytes, urlsplit
from urllib.request import HTTPRedirectHandler, Request

from aria2_output_guard import Aria2TransferError, _entry_stamp, _reparse, safe_output_basename
from url_policy import PublicUrlError, validated_public_http_url
from http_open_gate import OpeningSocketGate

_CHUNK = 256 * 1024
_TIMEOUT = 10.0
_NAME_TOKEN = re.compile(r"^[!#$%&'*+.^_`|~0-9A-Za-z-]+$")
_FULL_RANGE = re.compile(r"bytes 0-([0-9]{1,19})/([0-9]{1,19})", re.IGNORECASE)
_CONTROLLED_HEADERS = {"range", "if-range", "host", "connection", "proxy-connection",
                       "content-length", "transfer-encoding", "accept-encoding", "upgrade", "proxy-authorization"}
_PUBLIC_HEADERS = {"user-agent", "accept", "accept-language", "accept-encoding"}


def _origin(url: str) -> tuple[str, str, int]:
    try:
        parsed = urlsplit(url)
        if (parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname or
                parsed.username is not None or parsed.password is not None):
            raise ValueError("not a credential-free HTTP(S) URL")
        return parsed.scheme.lower(), parsed.hostname.lower(), parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
    except ValueError as exc:
        raise Aria2TransferError("无 SHA-256 的直接下载仅支持有效 HTTP(S) 完整响应。") from exc


def _request_headers(values: tuple[str, ...]) -> dict[str, str]:
    headers: dict[str, str] = {}
    for value in values:
        name, sep, body = value.partition(":")
        name = name.strip().lower()
        if not sep or not _NAME_TOKEN.fullmatch(name) or name in headers or any(c in body for c in ("\r", "\n", "\0")):
            raise Aria2TransferError("自定义 HTTP 请求头无效或重复。")
        if name == "accept-encoding" and body.strip().lower()=="identity":
            headers[name]="identity"
            continue
        if name in _CONTROLLED_HEADERS:
            raise Aria2TransferError("无 SHA-256 的完整下载不允许自定义 Range、连接或响应编码控制请求头。")
        headers[name] = body.strip()
    headers.setdefault("user-agent", "Galaxy Local Engine")
    headers.setdefault("accept", "*/*")
    headers["accept-encoding"] = "identity"
    return headers


class _SafeRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        old_origin, new_origin = _origin(req.full_url), _origin(newurl)
        if old_origin == new_origin:
            return super().redirect_request(req, fp, code, msg, headers, newurl)
        if old_origin[0] == "https" and new_origin[0] != "https":
            raise Aria2TransferError("不允许跨源 HTTPS 降级重定向。")
        # No custom credential, cookie, referer or arbitrary header crosses
        # an origin. Require an explicit new task if such a redirect is needed.
        if any(key.lower() not in _PUBLIC_HEADERS for key in req.headers):
            raise Aria2TransferError("含自定义请求头的跨源重定向未执行；请核实目标地址后新建任务。")
        try:
            validated_public_http_url(newurl)
        except PublicUrlError as exc:
            raise Aria2TransferError("跨源重定向的目标不是已验证的公网 HTTP(S) 地址。") from exc
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _content_length(response) -> int | None:
    values = response.headers.get_all("Content-Length", [])
    if len(values) > 1 or (values and not re.fullmatch(r"[0-9]{1,19}", values[0].strip())):
        raise Aria2TransferError("响应文件长度无效或重复。")
    return int(values[0].strip()) if values else None


def _validated_size(response) -> int | None:
    length = _content_length(response)
    transfers = response.headers.get_all("Transfer-Encoding", [])
    chunked = bool(transfers and len(transfers)==1 and transfers[0].strip().lower()=="chunked")
    if transfers and (not chunked or length is not None or not response.chunked):
        raise Aria2TransferError("响应传输编码不明确，无法确认完整文件。")
    codings = response.headers.get_all("Content-Encoding", [])
    if codings and (len(codings) != 1 or codings[0].strip().lower() != "identity"):
        raise Aria2TransferError("响应使用非透明内容编码，无法按原始文件确认完整字节。")
    if len(response.headers.get_all("Content-Type", [])) > 1 or response.headers.get_content_type().lower().startswith("multipart/"):
        raise Aria2TransferError("拒绝多部分响应，不能确认单一完整文件。")
    ranges = response.headers.get_all("Content-Range", [])
    if response.status == 206:
        match = _FULL_RANGE.fullmatch(ranges[0].strip()) if len(ranges)==1 else None
        if not match or length is None or int(match[1])+1 != int(match[2]) or length != int(match[2]) or length <= 0:
            raise Aria2TransferError("服务器只返回部分 HTTP 206，未提供可信 SHA-256，不能拼接为完整文件。")
    elif response.status != 200 or ranges:
        raise Aria2TransferError(f"HTTP {response.status} 不是完整文件响应。")
    if length is None and not chunked:
        raise Aria2TransferError("响应缺少可核验的长度或分块结束标记，无法确认文件完整。")
    return length


def _disposition_filename(value: str) -> str | None:
    # RFC 6266 permits one fallback filename plus one filename*. HTTP does
    # not define RFC 2231 continuations. Split on unquoted semicolons so a
    # literal semicolon in a quoted local filename is not a parameter.
    pieces = []
    start=0; quoted=False; escaped=False
    for index,char in enumerate(value):
        if escaped:
            escaped=False
        elif char=="\\" and quoted:
            escaped=True
        elif char=='"':
            quoted=not quoted
        elif char==";" and not quoted:
            pieces.append(value[start:index]);start=index+1
    if quoted or escaped:
        raise Aria2TransferError("响应文件名引号未闭合。")
    pieces.append(value[start:])
    names: dict[str,str] = {}
    for piece in pieces[1:]:
        key,sep,raw=piece.partition("=")
        key=key.strip().lower()
        if key.startswith("filename*") and key!="filename*":
            raise Aria2TransferError("响应文件名使用未验证的延续参数。")
        if key not in {"filename","filename*"}:
            continue
        if not sep or key in names:
            raise Aria2TransferError("响应包含重复或无效文件名参数。")
        names[key]=raw.strip()
    if "filename*" in names:
        try:
            charset,_language,encoded=names["filename*"].split("'",2)
            if charset.lower() not in {"utf-8","iso-8859-1"} or not encoded or re.search(r"%(?![0-9a-fA-F]{2})",encoded):
                raise ValueError("invalid extended filename")
            return unquote_to_bytes(encoded).decode(charset,errors="strict")
        except (ValueError,UnicodeError,LookupError) as exc:
            raise Aria2TransferError("响应扩展文件名编码无效。") from exc
    raw=names.get("filename")
    if raw is None:
        return None
    if raw.startswith('"') and raw.endswith('"'):
        raw=raw[1:-1]
    # A portable basename cannot contain a backslash or quote; never decode
    # a path separator into a different innocent-looking local filename.
    if not raw or "\\" in raw or '"' in raw:
        raise Aria2TransferError("响应文件名无效。")
    return raw


def _response_name(response, explicit_name: str) -> str:
    if explicit_name:
        return safe_output_basename(explicit_name)
    dispositions = response.headers.get_all("Content-Disposition", [])
    if len(dispositions)>1:
        raise Aria2TransferError("响应包含重复文件名声明。")
    name = _disposition_filename(dispositions[0]) if dispositions else None
    if not name:
        name = unquote(urlsplit(response.geturl()).path.rsplit("/", 1)[-1],errors="strict") or "download.bin"
    return safe_output_basename(name)


def _response_blocks(response):
    if not response.chunked:
        while True:
            data=response.read(_CHUNK)
            if not data:return
            yield data
    # http.client's generic chunk decoder tolerates a missing terminal blank
    # trailer line and discards arbitrary two bytes as the chunk delimiter.
    # The parsed HTTPResponse's body stream is already positioned after the
    # headers. Verify the complete transfer framing rather than accepting EOF
    # as a valid terminal marker. Bound extensions/trailers, stream large
    # chunks in fixed-size blocks; never buffer an entire HTTP chunk.
    stream=response.fp
    if stream is None:
        raise HTTPException("missing chunk stream")
    while True:
        line=stream.readline(4097)
        if len(line)>4096 or not line.endswith(b"\r\n"):
            raise HTTPException("invalid chunk size line")
        size_part=line[:-2].split(b";",1)[0]
        if not re.fullmatch(rb"[0-9a-fA-F]{1,16}",size_part):
            raise HTTPException("invalid chunk size")
        size=int(size_part,16)
        if size==0:
            trailer_bytes=0
            for _ in range(65):
                trailer=stream.readline(4097);trailer_bytes+=len(trailer)
                if trailer==b"\r\n":return
                if (len(trailer)>4096 or trailer_bytes>65536 or not trailer.endswith(b"\r\n") or
                        b":" not in trailer):
                    raise HTTPException("incomplete chunk trailers")
                name=trailer.split(b":",1)[0].lower()
                if (not re.fullmatch(rb"[!#$%&'*+.^_`|~0-9a-z-]+",name) or
                        name in {b"content-length",b"transfer-encoding",b"content-range",b"content-encoding",b"content-disposition"}):
                    raise HTTPException("invalid chunk trailer field")
            raise HTTPException("too many chunk trailer fields")
        while size:
            amount=min(size,_CHUNK)
            block=stream.read(amount)
            if len(block)!=amount:
                raise IncompleteRead(block,amount-len(block))
            size-=amount
            yield block
        if stream.read(2)!=b"\r\n":
            raise HTTPException("invalid chunk delimiter")


@dataclass(frozen=True)
class LocalResponseReceipt:
    """Volatile proof of actual received bytes in this one private artifact.

    The local digest is not a remotely trusted file SHA-256 or a basis for
    resuming a different HTTP response.
    """
    name: str
    stamp: tuple[int, ...]
    digest: bytes


def _response_file_identity(info: os.stat_result) -> tuple[int, int]:
    if (not info.st_ino or not stat.S_ISREG(info.st_mode) or
            info.st_nlink != 1 or _reparse(info)):
        raise Aria2TransferError("无法验证本任务单流暂存文件身份，未发布文件。")
    return info.st_dev, info.st_ino


class SingleHttpResponseTransfer:
    """A cancellable worker with a process-like terminate/poll interface.

    Socket shutdown is best effort (the read/connect timeout is the fallback).
    No source URL, headers, raw response, or contents enter errors or logs.
    """
    def __init__(self, source: str, stage: Path, file_name: str, headers: tuple[str, ...],
                 on_progress: Callable[[int, str, str], None]):
        self.source, self.stage, self.file_name = source, stage, file_name
        self.headers, self.on_progress = headers, on_progress
        self._cancel = threading.Event()
        self._lock = threading.Lock()
        self._socket: socket.socket | None = None
        self._opening_gate: OpeningSocketGate | None = None
        self._code: int | None = None
        self.local_receipt: LocalResponseReceipt | None = None

    def poll(self) -> int | None:
        return self._code

    def terminate(self) -> None:
        self._cancel.set()
        with self._lock:
            sock = self._socket
            gate = self._opening_gate
        if gate is not None:gate.abort()
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except (OSError, AttributeError):
                pass

    def _download_response(self, response, total: int | None, name: str) -> tuple[int, str]:
        dest = self.stage / name
        received=0; started=time.monotonic(); next_update=started; next_space_check=8*1024*1024
        network_digest=hashlib.sha256()
        self.on_progress(0,"","")
        with dest.open("xb") as handle:
            writer_identity=_response_file_identity(os.fstat(handle.fileno()))
            blocks=iter(_response_blocks(response))
            while True:
                if self._cancel.is_set():
                    return 143, "已停止单流下载。"
                try:
                    chunk=next(blocks)
                except StopIteration:
                    break
                if self._cancel.is_set():
                    return 143, "已停止单流下载。"
                received += len(chunk)
                if total is not None and received > total:
                    raise Aria2TransferError("响应数据超过声明长度，停止发布。")
                if total is None and received >= next_space_check:
                    if shutil.disk_usage(self.stage).free < 2*_CHUNK:
                        raise Aria2TransferError("磁盘空间不足，保留本次暂存。")
                    next_space_check=received+8*1024*1024
                if handle.write(chunk) != len(chunk):
                    raise Aria2TransferError("单流下载未完整写入本地文件；保留本次暂存，未发布文件。")
                network_digest.update(chunk)
                now=time.monotonic()
                if now>=next_update:
                    rate=received/max(.001,now-started)
                    eta=str(int((total-received)/rate))+"s" if total and rate else ""
                    self.on_progress(min(99,int(100*received/total)) if total else 0,
                                     f"{rate/1024:.1f}KiB",eta)
                    next_update=now+.2
            if self._cancel.is_set():
                return 143, "已停止单流下载。"
            if total is not None and received != total:
                return 2, "单流响应中断，未达到声明文件长度，已保留暂存。"
            handle.flush()
            # Received network bytes are not proof that the local file
            # has all of them. Match the actual flushed length even for a
            # complete chunked response without a declared total.
            written=os.fstat(handle.fileno())
            if written.st_size != received:
                raise Aria2TransferError("本地实际文件长度与完整接收字节不一致；保留暂存，未发布文件。")
            if _response_file_identity(written)!=writer_identity:
                raise Aria2TransferError("本任务单流暂存文件身份已变化，未发布文件。")
        # Close the writer first (some filesystems finalize write timestamps
        # on close). Reopen only its exact inode, hash the actual bytes in
        # bounded blocks, and bind the receipt to the stable final file stamp.
        # A later pathname manifest cannot substitute another artifact.
        self.local_receipt=self._verify_received_file(dest,name,writer_identity,received,network_digest.digest())
        if self.local_receipt is None or self._cancel.is_set():
            return 143, "已停止单流本地字节核验；未发布文件。"
        return 0, ""

    def _verify_received_file(self, dest: Path, name: str, identity: tuple[int, int],
                              received: int, digest: bytes) -> LocalResponseReceipt | None:
        if self._cancel.is_set():return None
        def checked(info: os.stat_result) -> tuple[int, ...]:
            if _response_file_identity(info)!=identity or info.st_size!=received:
                raise Aria2TransferError("本任务单流暂存文件已更换或长度变化；保留暂存，未发布文件。")
            return _entry_stamp(info)
        try:
            expected_stamp=checked(dest.lstat())
            flags=(os.O_RDONLY|getattr(os,"O_NOFOLLOW",0)|getattr(os,"O_BINARY",0)|
                   getattr(os,"O_NONBLOCK",0))
            with os.fdopen(os.open(dest,flags),"rb") as handle:
                if checked(os.fstat(handle.fileno()))!=expected_stamp:
                    raise Aria2TransferError("本任务单流暂存文件在打开核验前已变化，未发布文件。")
                actual=hashlib.sha256();remaining=received
                while remaining:
                    if self._cancel.is_set():return None
                    amount=min(remaining,_CHUNK);block=handle.read(amount)
                    if len(block)!=amount:
                        raise Aria2TransferError("本任务单流暂存文件在核验时不完整，未发布文件。")
                    actual.update(block);remaining-=amount
                if self._cancel.is_set():return None
                if (handle.read(1) or checked(os.fstat(handle.fileno()))!=expected_stamp or
                        checked(dest.lstat())!=expected_stamp or actual.digest()!=digest):
                    raise Aria2TransferError("本地暂存字节与实际完整 HTTP 响应不一致或文件已变化；保留暂存，未发布文件。")
            return LocalResponseReceipt(name,expected_stamp,digest)
        except OSError as exc:
            raise Aria2TransferError("无法核验本任务单流暂存字节；保留暂存，未发布文件。") from exc

    def run(self) -> tuple[int, str]:
        code = 1
        gate=OpeningSocketGate(self._cancel.is_set)
        with self._lock:self._opening_gate=gate
        try:
            if self._cancel.is_set():
                return 143, "已停止单流下载。"
            _origin(self.source)
            request = Request(self.source, headers=_request_headers(self.headers), method="GET")
            with gate.open(request, _SafeRedirect(), timeout=_TIMEOUT) as response:
                # Standard urllib response's underlying socket; if unavailable,
                # cooperative cancellation still has the finite read timeout.
                with self._lock:
                    self._socket = getattr(getattr(getattr(response, "fp", None), "raw", None), "_sock", None)
                if self._cancel.is_set():
                    return 143, "已停止单流下载。"
                total = _validated_size(response)
                name = _response_name(response,self.file_name)
                if total is not None and total > shutil.disk_usage(self.stage).free:
                    raise Aria2TransferError("本任务所需磁盘空间不足，未写入目标文件。")
                code, detail = self._download_response(response,total,name)
            return code, detail
        except HTTPError as exc:
            # HTTP status only; never display signed URLs or auth headers.
            exc.close()
            if exc.code not in {408, 500, 502, 503, 504}:
                raise Aria2TransferError(f"单流下载 HTTP {exc.code}；未发布文件，不自动尝试访问限制。") from exc
            return 2, f"单流下载 HTTP {exc.code}；未发布文件。"
        except (ValueError, UnicodeError, TypeError) as exc:
            raise Aria2TransferError("无法安全构建或解析单流 HTTP 响应。") from exc
        except (IncompleteRead, HTTPException, URLError, TimeoutError, OSError):
            if self._cancel.is_set():
                return 143, "已停止单流下载。"
            if gate.expired:
                return 2, "连接及 HTTP 响应头总时限已到，未发布文件。"
            return 2, "单流连接或写入中断，未发布文件；保留本次暂存。"
        finally:
            gate.release()
            with self._lock:
                self._socket=None
                self._opening_gate=None
            self._code=code
