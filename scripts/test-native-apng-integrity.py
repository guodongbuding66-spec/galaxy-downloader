"""Actual original-image bridge APNG/frame integrity with authored images.

W3C PNG Third Edition, sections 4.9.2, 5.6 and 11.3.6:
https://www.w3.org/TR/png-3/
No network except the owned loopback fixture, decoder/size/space policy
unchanged. Frame counts, actual output bytes and complete decoded frames
are verified, including a legitimate separate default image.
"""
from __future__ import annotations

import argparse
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
import os
from pathlib import Path
import random
import shutil
import struct
import sys
import tempfile
import threading
import time
from urllib.request import Request, ProxyHandler, build_opener
from unittest.mock import patch
import zlib

from PIL import Image
from native_test_runtime import isolated_runtime

SOURCE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE / "local-engine"))
SIGNATURE = b"\x89PNG\r\n\x1a\n"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def chunk(kind, data):
    return struct.pack(">I4s", len(data), kind) + data + struct.pack(">I", zlib.crc32(kind + data))


def chunks(data):
    cursor = 8
    result = []
    while cursor < len(data):
        length, kind = struct.unpack_from(">I4s", data, cursor)
        result.append((kind, data[cursor + 8:cursor + 8 + length]))
        cursor += 12 + length
    assert cursor == len(data)
    return result


def build(items):
    return SIGNATURE + b"".join(chunk(kind, data) for kind, data in items)


def encoded(image, **options):
    stream = BytesIO()
    image.save(stream, format="PNG", **options)
    return stream.getvalue()


def change_control(items, kind, change):
    return build([(k, change(v) if k == kind else v) for k, v in items])


def resequence(items):
    output = []
    sequence = 0
    for kind, value in items:
        if kind in {b"fcTL", b"fdAT"}:
            value = struct.pack(">I", sequence) + value[4:]
            sequence += 1
        output.append((kind, value))
    return output


def corrupt_crc(data, desired):
    cursor = 8
    while cursor < len(data):
        length, kind = struct.unpack_from(">I4s", data, cursor)
        limit = cursor + 12 + length
        if kind == desired:
            return data[:limit - 1] + bytes([data[limit - 1] ^ 1]) + data[limit:]
        cursor = limit
    raise AssertionError(desired)


def actual_frames(data):
    with Image.open(BytesIO(data)) as image:
        output = []
        for n in range(getattr(image, "n_frames", 1)):
            image.seek(n)
            image.load()
            output.append({"size": list(image.size), "rgbaSha": sha(image.convert("RGBA").tobytes()),
                           "duration": image.info.get("duration")})
        return {"defaultImage": bool(image.info.get("default_image")), "frames": output}


def wait(predicate, timeout=12):
    deadline = time.monotonic() + timeout
    while not predicate() and time.monotonic() < deadline:
        time.sleep(.01)
    assert predicate(), "real worker timeout"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screens", required=True, type=Path)
    args = parser.parse_args()
    output = args.screens.resolve()
    output.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="galaxy-owned-apng-", dir=output.parent) as temporary:
        folder = Path(temporary)
        os.environ.update({**isolated_runtime(folder / "runtime"), "HTTP_PROXY": "http://127.0.0.1:9",
                           "HTTPS_PROXY": "http://127.0.0.1:9", "http_proxy": "http://127.0.0.1:9",
                           "https_proxy": "http://127.0.0.1:9", "ALL_PROXY": "http://127.0.0.1:9",
                           "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost"})
        import entrypoint
        import image_download as image
        import image_bridge
        from image_png_guard import verify_png_frames, CRC_BLOCK_BYTES

        a = Image.new("RGBA", (40, 32), (20, 60, 80, 255))
        b = Image.new("RGBA", a.size, (250, 170, 20, 120))
        c = Image.new("RGBA", a.size, (20, 40, 230, 200))
        partial = a.copy()
        partial.paste((180, 130, 10, 60), (9, 8, 18, 20))
        static = encoded(a)
        valid = encoded(a, save_all=True, append_images=[b], duration=[100, 200], loop=0)
        default = encoded(a, save_all=True, append_images=[b, c], default_image=True, duration=[100, 200], loop=0)
        one_default = encoded(a, save_all=True, append_images=[b], default_image=True, duration=[250], loop=0)
        subrect = encoded(a, save_all=True, append_images=[partial], duration=[80, 170], loop=0)
        items = chunks(valid)
        static_items = chunks(static)
        ctl = next(v for k, v in items if k == b"fcTL")
        one = build([static_items[0], (b"acTL", struct.pack(">II", 1, 0)), (b"fcTL", ctl), *static_items[1:]])
        swap = list(items)
        ac = next(i for i, (k, v) in enumerate(swap) if k == b"acTL")
        fc = next(i for i, (k, v) in enumerate(swap) if k == b"fcTL")
        swap[ac], swap[fc] = swap[fc], swap[ac]

        # Multiple contiguous IDAT chunks and multiple fdAT chunks with
        # an empty payload (the sequence number is still mandatory).
        split_idat = []
        for kind, value in items:
            if kind == b"IDAT":
                cut = len(value) // 2
                split_idat.extend([(kind, value[:cut]), (kind, b""), (kind, value[cut:])])
            else:
                split_idat.append((kind, value))
        split_frames = []
        for kind, value in items:
            if kind == b"fdAT":
                payload = value[4:]
                cut = len(payload) // 2
                split_frames.extend([(kind, b"\0"*4 + payload[:cut]), (kind, b"\0"*4),
                                     (kind, b"\0"*4 + payload[cut:])])
            else:
                split_frames.append((kind, value))
        split_data = build(resequence(split_frames))
        with_ancillary = list(chunks(split_data))
        first_fdat = next(i for i, (k, _) in enumerate(with_ancillary) if k == b"fdAT")
        with_ancillary.insert(first_fdat+1, (b"tEXt", b"owned\0between two legal frame-data chunks"))
        interleaved_ancillary = build(with_ancillary)
        # Legal ancillary placement according to the PNG partial ordering,
        # independent of whether the installed decoder supports this.
        assert verify_png_frames(BytesIO(interleaved_ancillary), len(interleaved_ancillary),
                                 max_frames=image.MAX_IMAGE_DECODE_FRAMES,
                                 max_pixels=image.MAX_IMAGE_DECODE_PIXELS,
                                 max_total_pixels=image.MAX_IMAGE_TOTAL_DECODE_PIXELS,
                                 check_cancelled=lambda: None) == 2
        # Valid non-animated default image, with ancillary data and CRC.
        ancillary = build([static_items[0], (b"ruSt", b"owned private ancillary"), *static_items[1:]])
        # Delay denominator zero is legal and means 100; first frame
        # previous-disposal is rendered as background by the spec.
        legal_controls = change_control(items, b"fcTL", lambda v: v[:22] + b"\0\0" + v[24:])
        # Actual full boundary using tiny distinct pixels, not a lower
        # mocked frame limit.
        assert image.MAX_IMAGE_DECODE_FRAMES == 1000
        tiny = [Image.new("RGBA", (1, 1), (n % 256, n // 256, 30, 255)) for n in range(1001)]
        limit_valid = encoded(tiny[0], save_all=True, append_images=tiny[1:1000], duration=10, loop=0)
        limit_default = encoded(tiny[0], save_all=True, append_images=tiny[1:1001],
                                default_image=True, duration=10, loop=0)
        # One real IDAT larger than the parser's read bound. Combine
        # encoder IDAT payloads without changing the compressed bytes.
        noisy = Image.frombytes("RGB", (432, 432), random.Random(86).randbytes(432*432*3))
        numbered = chunks(encoded(noisy))
        combined = b"".join(v for k, v in numbered if k == b"IDAT")
        assert len(combined) > CRC_BLOCK_BYTES
        large = build([numbered[0], (b"IDAT", combined), numbered[-1]])
        class BoundedReader(BytesIO):
            high = 0
            count = 0
            def read(self, length=-1):
                assert 0 <= length <= CRC_BLOCK_BYTES, length
                self.high = max(self.high, length)
                self.count += 1
                return super().read(length)
        reader = BoundedReader(large)
        assert verify_png_frames(reader, len(large), max_frames=image.MAX_IMAGE_DECODE_FRAMES,
                                 max_pixels=image.MAX_IMAGE_DECODE_PIXELS,
                                 max_total_pixels=image.MAX_IMAGE_TOTAL_DECODE_PIXELS,
                                 check_cancelled=lambda: None) == 1
        report = {"cases": [], "maxPngReadBytes": reader.high, "actualReadCalls": reader.count,
                  "largeIdatBytes": len(combined), "unchangedFrameLimit": image.MAX_IMAGE_DECODE_FRAMES}

        good = {
            "static": static, "apng-two": valid, "apng-separate-default-two": default,
            "apng-separate-default-one": one_default, "apng-one": one,
            "apng-subrectangle": subrect, "apng-fctl-before-actl": build(swap),
            "apng-many-idat-zero": build(split_idat), "apng-many-fdat-zero": split_data,
            "apng-legal-delay-denominator-zero": legal_controls, "static-unknown-ancillary": ancillary,
            "apng-1000-frames": limit_valid, "large-single-idat": large,
        }
        def declared(n):
            return change_control(items, b"acTL", lambda v: struct.pack(">I", n) + v[4:])
        bad = {
            "apng-declared-zero": declared(0), "apng-declared-one": declared(1),
            "apng-declared-three": declared(3), "apng-declared-1001": declared(1001),
            "apng-declared-huge": declared(0x7fff_ffff),
            "apng-separate-default-1001-decoded": limit_default,
            "apng-orphan-controls": build([(k, v) for k, v in items if k != b"acTL"]),
            "apng-duplicate-control": build([x for k, v in items for x in ([(k, v), (k, v)] if k == b"acTL" else [(k, v)])]),
            "apng-late-control": build([x for k, v in items for x in ([(k, v), (b"acTL", items[ac][1])] if k == b"IDAT" else [(k, v)] if k != b"acTL" else [])]),
            "apng-sequence-gap": change_control(items, b"fdAT", lambda v: struct.pack(">I", 77) + v[4:]),
            "apng-sequence-duplicate": change_control(items, b"fdAT", lambda v: struct.pack(">I", 1) + v[4:]),
            "apng-missing-data": build([(k, v) for k, v in items if k != b"fdAT"]),
            "apng-empty-frame-data": change_control(items, b"fdAT", lambda v: v[:4]),
            "apng-short-fdat": change_control(items, b"fdAT", lambda v: v[:3]),
            "apng-short-fctl": change_control(items, b"fcTL", lambda v: v[:-1]),
            "apng-short-actl": change_control(items, b"acTL", lambda v: v[:-1]),
            "apng-invalid-disposal": change_control(items, b"fcTL", lambda v: v[:24] + b"\x03" + v[25:]),
            "apng-invalid-blend": change_control(items, b"fcTL", lambda v: v[:25] + b"\x02"),
            "apng-outside-canvas": change_control(items, b"fcTL", lambda v: v[:4] + struct.pack(">I", a.width + 1) + v[8:]),
            "apng-invalid-default-frame-offset": change_control(items, b"fcTL", lambda v: v[:12] + struct.pack(">I", 1) + v[16:]),
            "static-unknown-critical": build([static_items[0], (b"ABCD", b"owned"), *static_items[1:]]),
            "static-trailing": static + b"owned",
            "nonconsecutive-idat": build([p for k,v in static_items for p in
                ([(k,v[:len(v)//2]), (b"tEXt", b"owned\0not legal between IDAT"), (k,v[len(v)//2:])] if k==b"IDAT" else [(k,v)])]),
            "apng-cumulative-pixel-limit": change_control(chunks(declared(1000)), b"IHDR",
                lambda v: struct.pack(">II", 800, 800)+v[8:]),
        }
        for kind in (b"acTL", b"fcTL", b"fdAT", b"IDAT", b"IHDR", b"IEND"):
            bad["crc-" + kind.decode()] = corrupt_crc(valid, kind)
        bad["crc-ancillary"] = corrupt_crc(ancillary, b"ruSt")

        # Use the installed decoder independently, never assign a static
        # success to a well-framed but unsupported animation layout.
        try:
            interleaved_decoded = actual_frames(interleaved_ancillary)
        except (OSError, SyntaxError, ValueError) as exc:
            report["decoderCapabilityLimit"] = {
                "case": "apng-ancillary-between-fdat", "structureFrames": 2,
                "actualDecoder": type(exc).__name__ + ": " + str(exc),
            }
            bad["apng-ancillary-between-fdat"] = interleaved_ancillary
        else:
            if len(interleaved_decoded["frames"]) == 2:
                good["apng-ancillary-between-fdat"] = interleaved_ancillary
            else:
                report["decoderCapabilityLimit"] = {
                    "case": "apng-ancillary-between-fdat", "structureFrames": 2,
                    "actualDecodedFrames": len(interleaved_decoded["frames"]),
                }
                bad["apng-ancillary-between-fdat"] = interleaved_ancillary
        routes = {"/" + name: data for name, data in {**good, **bad, "cancel-crc": large}.items()}
        requests = []
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args): pass
            def do_GET(self):
                requests.append(self.path)
                body = routes[self.path]
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                try:
                    self.wfile.write(body)
                except OSError:
                    pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        origin = f"http://127.0.0.1:{server.server_port}"
        def admit(url):
            assert url.startswith(origin) and url.removeprefix(origin) in routes, url
            return url
        bridge = image_bridge.ImageBridge("owned-apng-integrity")
        with patch.object(image_bridge, "IMAGE_BRIDGE_PORT", 0):
            assert bridge.start()
        local = build_opener(ProxyHandler({}))
        bridge_url = f"http://127.0.0.1:{bridge._server.server_port}"
        def call(path, payload=None):
            request = Request(bridge_url + path, data=json.dumps(payload).encode() if payload is not None else None,
                              headers={"Content-Type": "application/json"})
            with local.open(request, timeout=5) as response:
                return response.status, json.load(response)

        entered = threading.Event()
        released = threading.Event()
        real_scan = image.verify_png_frames
        def observe_scan(*positional, **kwargs):
            original_check = kwargs["check_cancelled"]
            count = 0
            def check():
                nonlocal count
                count += 1
                if count == 4:
                    entered.set()
                    assert released.wait(5)
                original_check()
            kwargs["check_cancelled"] = check
            return real_scan(*positional, **kwargs)

        def run(name, desired):
            path = "/" + name
            body = routes[path]
            (output / (name + "-input.png")).write_bytes(body)
            dest = folder / name
            if dest.exists():
                dest = dest.with_name(dest.name + "-retry")
            dest.mkdir()
            free = shutil.disk_usage(dest).free
            assert free > image.MIN_FREE_BYTES + len(body)*4, ("real disk gate", free)
            before = len(requests)
            cancellation_time = None
            with patch.object(image, "_download_dir", return_value=dest), \
                    patch.object(image, "validated_public_http_url", side_effect=admit), \
                    patch.object(image, "verify_png_frames", side_effect=observe_scan if desired == "Cancelled" else real_scan):
                status, response = call("/download-images", {"images": [origin+path], "title": "owned"})
                assert status == 202 and response["accepted"]
                if desired == "Cancelled":
                    wait(entered.is_set)
                    start = time.monotonic()
                    status, response = call("/cancel-images", {})
                    assert status == 202 and response["cancelled"]
                    released.set()
                    wait(lambda: not image._IMAGE_JOB_LOCK.locked(), 2)
                    cancellation_time = time.monotonic() - start
                wait(lambda: not image._IMAGE_JOB_LOCK.locked(), 30)
                status, state = call("/status")
                assert status == 200
            assert requests[before:] == [path] and state["status"] == desired and not state["busy"], state
            result = {"name": name, "status": state["status"], "progress": state["progress"],
                      "inputSha": sha(body), "inputBytes": len(body), "freeBefore": free,
                      "detail": str(state["detail"]).replace(str(folder), "<owned>")}
            if desired == "Completed":
                assert state["progress"] == 100 and state["completed"] == 1
                actual = Path(state["lastPath"])
                assert actual.parent == dest and actual.is_file() and not actual.is_symlink()
                actual_bytes = actual.read_bytes()
                assert actual_bytes == body
                result["outputSha"] = sha(actual_bytes)
                expected_frames = actual_frames(body)
                assert actual_frames(actual_bytes) == expected_frames
                result["decoded"] = expected_frames
                (output / (name + "-output.png")).write_bytes(actual_bytes)
                assert list(dest.iterdir()) == [actual]
            else:
                assert state["progress"] < 100 and not state["lastPath"] and state["completed"] == 0
                assert not list(dest.iterdir())
            if cancellation_time is not None:
                result["actualCrcCancelSeconds"] = cancellation_time
            report["cases"].append(result)
            print(name, desired, len(result.get("decoded", {}).get("frames", [])), flush=True)

        try:
            for name in good:
                run(name, "Completed")
            assert len(next(r for r in report["cases"] if r["name"] == "apng-1000-frames")["decoded"]["frames"]) == 1000
            for name in bad:
                run(name, "Download failed")
            run("cancel-crc", "Cancelled")
            run("apng-two", "Completed")
        finally:
            released.set()
            if image._IMAGE_JOB_LOCK.locked():
                image.cancel_image_download_job()
                wait(lambda: not image._IMAGE_JOB_LOCK.locked(), 5)
            bridge.stop()
            server.shutdown()
            server.server_close()
            thread.join(2)
            (output / "report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"PASS {len(report['cases'])} actual PNG/APNG cases; bounded largest read {report['maxPngReadBytes']} bytes")


if __name__ == "__main__":
    main()
