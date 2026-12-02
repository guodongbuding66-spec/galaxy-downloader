"""Narrow Chrome/Edge/Firefox Native Messaging adapter.

The browser enforces the exact extension IDs in the installed host manifest.
This adapter accepts no shell commands, cookie access, path or custom endpoint.
All requests go to the existing local Galaxy bridge on a fixed loopback port.
"""
from __future__ import annotations
import ipaddress
import json
import re
import struct
import sys
import urllib.error
import urllib.parse
import urllib.request

HOST_NAME = "com.galaxy_downloader.local_engine"
BASE = "http://127.0.0.1:17836"
MAX_INPUT = 32 * 1024
MAX_BRIDGE = 8 * 1024 * 1024
MAX_OUTPUT = 512 * 1024
QUALITIES = {"best", "2160p", "1440p", "1080p", "720p", "480p", "audio-only"}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def public_url(value):
    if not isinstance(value, str) or len(value) > 8192 or any(ord(c) < 32 for c in value):
        raise ValueError("无效链接")
    p = urllib.parse.urlsplit(value)
    host = p.hostname
    if p.scheme not in {"http", "https"} or not host or p.username or p.password:
        raise ValueError("仅支持公开 HTTP(S) 链接")
    if host.lower().rstrip(".") in {"localhost", "localhost.localdomain"} or "." not in host and ":" not in host:
        raise ValueError("不支持本机地址")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
    if address is not None and not address.is_global:
        raise ValueError("不支持非公开 IP 地址")
    if address is None and (re.fullmatch(r"[0-9.]+", host) or re.fullmatch(r"(?:0x[0-9a-f]+\.?)+", host, re.I) or host.lower().rstrip(".").endswith((".localhost", ".local", ".internal"))):
        raise ValueError("不支持非公开或非标准地址")
    return value


def bridge(path, payload=None, timeout=5):
    if path not in {"/status", "/parse", "/download"}:
        raise ValueError("Unsupported bridge route")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(BASE + path, data=data, headers={"Content-Type": "application/json", "Accept": "application/json"})
    try:
        response = opener.open(req, timeout=timeout)
    except urllib.error.HTTPError as error:
        response = error
    except (OSError, urllib.error.URLError) as error:
        raise RuntimeError("本机引擎不可连接，请先启动 Galaxy Local Engine") from error
    with response:
        body = response.read(MAX_BRIDGE + 1)
        if len(body) > MAX_BRIDGE:
            raise ValueError("本机响应超出限制")
        result = json.loads(body)
        if not isinstance(result, dict):
            raise ValueError("本机响应格式错误")
        if response.status >= 400:
            raise RuntimeError(str(result.get("error") or result.get("message") or "本机请求失败")[:1000])
        return result


def clip(value, size):
    return str(value or "")[:size]


def dispatch(message, call=bridge):
    if not isinstance(message, dict):
        raise ValueError("需要 JSON 对象")
    op = message.get("op")
    if op == "status":
        result = call("/status")
        if not result.get("ok"):
            raise RuntimeError("本机服务未就绪")
        return {"ok": True, "version": clip(result.get("version"), 50), "ytDlpReady": bool(result.get("ytDlpReady"))}
    if op == "parse":
        url = public_url(message.get("url"))
        result = call("/parse", {"url": url, "browser": "none"}, timeout=90)
        if not result.get("success") or not isinstance(result.get("data"), dict):
            raise RuntimeError(clip(result.get("error") or "解析失败", 1000))
        data = result["data"]
        return {"ok": True, "title": clip(data.get("title"), 300), "caption": clip(data.get("textContent") or data.get("desc"), 50000),
                "author": clip(data.get("author"), 300), "publishedAt": clip(data.get("publishedAt"), 50), "platform": clip(data.get("platform"), 100)}
    if op == "download":
        url = public_url(message.get("url"))
        quality = message.get("quality")
        if not isinstance(quality, str) or quality not in QUALITIES:
            raise ValueError("不支持的下载质量")
        result = call("/download", {"sourceUrl": url, "videoQuality": quality, "audioQuality": "best", "browser": "none",
                    "includeAudio": True, "collectionMode": "single", "includeSubtitle": False, "includeCover": False}, timeout=15)
        if not result.get("ok") or result.get("accepted") is False:
            raise RuntimeError(clip(result.get("message") or "下载未被接受", 1000))
        return {"ok": True, "message": clip(result.get("message") or "任务已提交", 1000)}
    raise ValueError("不支持的操作")


def read_exact(stream, n):
    parts = bytearray()
    while len(parts) < n:
        part = stream.read(n - len(parts))
        if not part:
            raise EOFError("Incomplete native message")
        parts.extend(part)
    return bytes(parts)


def read_message(stream):
    header = stream.read(4)
    if not header:
        return None
    if len(header) < 4:
        header += read_exact(stream, 4 - len(header))
    size = struct.unpack("=I", header)[0]
    if not 0 < size <= MAX_INPUT:
        raise ValueError("Invalid native message length")
    return json.loads(read_exact(stream, size))


def write_message(stream, message):
    body = json.dumps(message, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(body) > MAX_OUTPUT:
        body = b'{"ok":false,"error":"Response too large"}'
    stream.write(struct.pack("=I", len(body)))
    stream.write(body)
    stream.flush()


def main():
    if sys.platform == "win32":
        import msvcrt
        import os
        msvcrt.setmode(sys.stdin.fileno(), os.O_BINARY)
        msvcrt.setmode(sys.stdout.fileno(), os.O_BINARY)
    try:
        message = read_message(sys.stdin.buffer)
        if message is None:
            return 0
        result = dispatch(message)
    except Exception as error:
        result = {"ok": False, "error": clip(error, 1000)}
    write_message(sys.stdout.buffer, result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
