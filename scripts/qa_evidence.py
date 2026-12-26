"""Optional screenshot + machine-readable assertion receipts for controlled UI tests.

Set GALAXY_QA_EVIDENCE_DIR to a fresh directory. Tests still fail independently
of screenshots; receipts are emitted only after the caller's real assertions.
Only controlled loopback browser pages are accepted. Do not use on user data.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

SAFE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,95}$")


def target(suite: str, case: str, page_url: str) -> Path | None:
    directory = os.environ.get("GALAXY_QA_EVIDENCE_DIR")
    if not directory:
        return None
    parsed = urlsplit(page_url)
    if parsed.scheme not in {"http", "https"} or parsed.hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise ValueError("Screenshot evidence only permits controlled loopback test pages")
    if not SAFE.fullmatch(suite) or not SAFE.fullmatch(case):
        raise ValueError("Invalid evidence identifier")
    out = Path(directory) / suite
    out.mkdir(parents=True, exist_ok=True)
    return out / case


def receipt(path: Path, png: bytes, outcome: str, viewport: dict | None,
            checks: dict) -> None:
    if outcome not in {"PASS", "FAIL", "EXPECTED_REJECTION"}:
        raise ValueError("Invalid outcome")
    if not png.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("Screenshot is not a PNG")
    # Create exclusive files, preserving earlier evidence rather than
    # overwriting it if a runner is accidentally pointed at an old directory.
    with Path(str(path) + ".png").open("xb") as f:
        f.write(png)
    row = {
        "case": path.name, "suite": path.parent.name, "outcome": outcome,
        "capturedUnixTime": time.time(), "viewport": viewport,
        "screenshot": path.name + ".png", "screenshotSha256": hashlib.sha256(png).hexdigest(),
        "checks": checks, "source": "controlled browser, real screenshot",
    }
    with Path(str(path) + ".json").open("x", encoding="utf-8") as f:
        json.dump(row, f, ensure_ascii=False, indent=2)
        f.write("\n")


async def capture(page, suite: str, case: str, *, outcome="PASS", checks=None):
    p = target(suite, case, page.url)
    if p is None:
        return
    png = await page.screenshot(type="png", animations="disabled", scale="css", timeout=12000)
    receipt(p, png, outcome, page.viewport_size, checks or {})


def capture_sync(page, suite: str, case: str, *, outcome="PASS", checks=None):
    p = target(suite, case, page.url)
    if p is None:
        return
    png = page.screenshot(type="png", animations="disabled", scale="css", timeout=12000)
    receipt(p, png, outcome, page.viewport_size, checks or {})


async def capture_failure(page, suite: str, case: str, error: BaseException):
    # Screenshot failure must not mask the original test failure or turn it
    # into a pass. No raw exception text or source URL is persisted.
    try:
        await capture(page, suite, case + "-failed", outcome="FAIL",
                      checks={"errorType": type(error).__name__})
    except Exception as screenshot_error:
        print(f"Could not capture failure screenshot: {type(screenshot_error).__name__}", file=sys.stderr)
