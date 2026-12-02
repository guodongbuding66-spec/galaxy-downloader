"""Smoke-test the real packaged native host's stdio binary boundary."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import struct
import subprocess


def call(exe: Path, raw: bytes) -> dict:
    result = subprocess.run([str(exe.resolve())], input=raw, capture_output=True, timeout=30, check=True)
    if len(result.stdout) < 4:
        raise AssertionError(f"Missing response frame: {result.stderr[:200]!r}")
    size = struct.unpack("=I", result.stdout[:4])[0]
    assert size == len(result.stdout) - 4 and 0 < size <= 512 * 1024, "Invalid native output frame"
    response = json.loads(result.stdout[4:])
    assert isinstance(response, dict)
    return response


def frame(message: dict) -> bytes:
    raw = json.dumps(message).encode("utf-8")
    return struct.pack("=I", len(raw)) + raw


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("executable", type=Path)
    args = parser.parse_args()
    # Invalid operations must fail before network access; no need to run a live engine.
    fixtures = [
        frame({"op": "unknown"}),
        frame({"op": "download", "url": "file:///tmp/file", "quality": "best"}),
        frame({"op": "asr-transcribe", "mediaId": "../private"}),
        struct.pack("=I", 32769),
    ]
    for raw in fixtures:
        response = call(args.executable, raw)
        assert response.get("ok") is False and response.get("error"), response
    print("Packaged native host: 4/4 binary framing and rejection checks passed")


if __name__ == "__main__":
    main()
