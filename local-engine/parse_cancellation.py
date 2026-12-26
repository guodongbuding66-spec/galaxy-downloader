"""Cooperative cancellation for one explicitly admitted parser request.

No token preserves the existing non-interactive API. Interactive HTTP
requests additionally own a connected-socket gate, so cancellation interrupts
slow response headers and bodies rather than waiting for an idle timeout.
"""
from __future__ import annotations
from contextlib import contextmanager
import threading
import time
import urllib.request

from http_open_gate import OpeningSocketGate


class ParseCancelled(RuntimeError):
    pass


def cancelled_result() -> dict:
    return {"success": False, "code": "PARSE_CANCELLED", "status": 499, "error": "本次解析已取消。"}


def ensure_active(cancel_event: threading.Event | None) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise ParseCancelled("本次解析已取消。")


def wait_active(seconds: float, cancel_event: threading.Event | None) -> None:
    if cancel_event is None:
        time.sleep(seconds)
    elif cancel_event.wait(seconds):
        ensure_active(cancel_event)


def invoke_parser(parser, source_url, browser, cancel_event):
    """Preserve old positional calls; stop between stages even on late results."""
    try:
        ensure_active(cancel_event)
        result = (parser(source_url, browser) if cancel_event is None
                  else parser(source_url, browser, cancel_event=cancel_event))
        ensure_active(cancel_event)
        return result
    except ParseCancelled:
        return cancelled_result()


class CancellationRequestHandler(urllib.request.BaseHandler):
    handler_order = 100

    def __init__(self, cancel_event: threading.Event):
        self.cancel_event = cancel_event

    def http_request(self, request):
        ensure_active(self.cancel_event)
        return request

    https_request = http_request


# Disjoint from "no supported media" or a page requiring DOM rendering.
# A different parser, login attempt, or browser is not a remedy for a
# confirmed source/network backoff or access refusal.
def terminal_parse_result(result: object) -> bool:
    return isinstance(result, dict) and not result.get("success") and result.get("code") in {
        "PARSE_CANCELLED", "SERVICE_UNAVAILABLE", "RATE_LIMITED",
        "AUTH_REQUIRED", "ACCESS_DENIED", "BROWSER_COOKIE_UNAVAILABLE",
        "BAD_REQUEST", "CONTENT_RESTRICTED", "DRM_PROTECTED", "NOT_FOUND", "CAPTCHA_REQUIRED",
    }


def transport_failure(status: int | None = None, *, timed_out: bool = False) -> dict:
    if status == 429:
        result = {"success": False, "code": "RATE_LIMITED", "status": 429,
                  "error": "来源服务正在限流，请稍后重试。"}
    elif timed_out or status in {408, 504}:
        result = {"success": False, "code": "SERVICE_UNAVAILABLE", "status": 504,
                  "error": "解析连接超时，请稍后重试。"}
    else:
        result = {"success": False, "code": "SERVICE_UNAVAILABLE", "status": 503,
                  "error": "来源或连接暂时不可用，请稍后重试。"}
    if status is not None:
        result["details"] = {"upstreamStatus": status}
    return result


def access_failure(status: int) -> dict:
    code = {401: "AUTH_REQUIRED", 403: "ACCESS_DENIED", 404: "NOT_FOUND",
            410: "NOT_FOUND", 451: "CONTENT_RESTRICTED"}[status]
    if status == 401:
        message = "来源需要登录授权。请使用已获授权的登录环境重新解析。"
    elif status in {404, 410}:
        message = f"来源返回 HTTP {status}，当前资源不可用。"
    else:
        message = f"来源拒绝访问（HTTP {status}），本次解析不会切换其他途径。"
    return {"success": False, "code": code, "status": status, "error": message}


@contextmanager
def open_parse_response(request, redirect_handler, *, timeout: float, cancel_event: threading.Event):
    """Own sockets and a finite total header/body budget for this parse.

    DNS/connect before a usable socket and browser-cookie database reads
    remain cooperative boundaries, not claimed to be instantly interruptible.
    """
    ensure_active(cancel_event)
    gate = OpeningSocketGate(cancel_event.is_set)
    finished = threading.Event()
    expired = threading.Event()
    deadline = time.monotonic() + timeout

    def monitor():
        while not finished.wait(.04):
            if cancel_event.is_set():
                gate.abort()
                return
            if time.monotonic() >= deadline:
                expired.set()
                gate.abort()
                return

    watcher = threading.Thread(target=monitor, name="GalaxyParseHttpGate", daemon=True)
    watcher.start()
    try:
        with gate.open(request, redirect_handler, timeout=timeout,
                       request_handlers=(CancellationRequestHandler(cancel_event),),
                       response_deadline=timeout) as response:
            ensure_active(cancel_event)
            yield response
            ensure_active(cancel_event)
            if expired.is_set() or time.monotonic() >= deadline:
                raise TimeoutError("Document response deadline expired")
    except Exception:
        ensure_active(cancel_event)
        if expired.is_set() or gate.expired:
            raise TimeoutError("Document response deadline expired") from None
        raise
    finally:
        finished.set()
        gate.release()
        watcher.join()
