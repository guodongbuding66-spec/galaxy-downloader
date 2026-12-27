"""Real ImageBridge format, frame, alpha and optional conversion regression.

Every image and animation is authored by this test. The local admission
adapter permits only its own loopback URLs. No image decoder, HTTP integrity
rule, disk reserve, or output safety threshold is disabled.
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
import subprocess
import sys
import tempfile
import threading
import time
from urllib.request import build_opener, ProxyHandler, Request
from unittest.mock import patch

from PIL import Image, ImageDraw, features
from native_test_runtime import isolated_runtime

SOURCE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE / "local-engine"))


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def properties(data: bytes) -> dict:
    with Image.open(BytesIO(data)) as image:
        orientation = image.getexif().get(274)
        metadata = {key: sha(value if isinstance(value, bytes) else str(value).encode())
                    for key in ("exif", "icc_profile", "xmp") if (value := image.info.get(key))}
        info = {"format": image.format, "sha": sha(data), "bytes": len(data),
                "orientation": orientation, "metadata": metadata, "frames": []}
        for index in range(getattr(image, "n_frames", 1)):
            image.seek(index)
            image.load()
            rgba = image.convert("RGBA")
            alpha = rgba.getchannel("A")
            info["frames"].append({"size": list(image.size), "rgbaSha": sha(rgba.tobytes()),
                                   "alpha": list(alpha.getextrema()), "alphaSha": sha(alpha.tobytes()),
                                   "duration": image.info.get("duration")})
        return info


def authored_images():
    # The two frames are visibly different and contain 0, intermediate and
    # fully opaque alpha samples. All are newly generated, not downloaded.
    a = Image.new("RGBA", (80, 64), (128, 40, 60, 0))
    draw = ImageDraw.Draw(a)
    draw.rectangle((2, 2, 45, 50), fill=(30, 255, 100, 128))
    draw.rectangle((15, 20, 78, 60), fill=(255, 128, 0, 255))
    b = Image.new("RGBA", a.size, (0, 50, 180, 255))
    ImageDraw.Draw(b).rectangle((2, 3, 49, 41), fill=(145, 28, 190, 60))
    opaque = a.convert("RGB")
    motion = {"save_all": True, "append_images": [b], "duration": [120, 210], "loop": 0}
    spec = [
        ("still.jpg", "JPEG", opaque, {}),
        ("progressive.jpg", "JPEG", opaque, {"progressive": True}),
        ("still.gif", "GIF", a, {"comment": b"owned ; trailer-like comment"}),
        ("animation.gif", "GIF", a, {**motion, "comment": b"owned GIF ; comment"}),
        ("still.bmp", "BMP", opaque, {}),
        ("alpha.bmp", "BMP", a, {}),
        ("still.png", "PNG", a, {}),
        ("animation.png", "PNG", a, motion),
    ]
    skips = []
    if features.check("webp"):
        exif = Image.Exif()
        exif[274] = 6
        spec += [
            ("opaque.webp", "WEBP", opaque, {"lossless": True}),
            ("transparent.webp", "WEBP", a, {"lossless": True}),
            ("animation.webp", "WEBP", a, {**motion, "lossless": True}),
            ("orientation.webp", "WEBP", opaque, {"lossless": True, "exif": exif.tobytes()}),
        ]
        if features.check("littlecms2"):
            from PIL import ImageCms
            icc = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
            spec.append(("color-profile.webp", "WEBP", opaque, {"lossless": True, "icc_profile": icc}))
        else:
            skips.append("ICC fixture generator unavailable; color-profile case not exercised")
    else:
        skips.append("WebP decoder/encoder unavailable in this Pillow build")
    if features.check("avif"):
        spec += [
            ("opaque.avif", "AVIF", opaque, {}),
            ("transparent.avif", "AVIF", a, {}),
            ("animation.avif", "AVIF", a, motion),
        ]
    else:
        skips.append("AVIF decoder/encoder unavailable in this Pillow build")
    # Native original-image download has not declared TIFF support. The
    # real multi-page TIFF must fail clearly, not masquerade as another type.
    if features.check("libtiff"):
        spec.append(("multipage.tiff", "TIFF", a, {"save_all": True, "append_images": [b]}))
    else:
        skips.append("TIFF decoder unavailable; unsupported-format case not exercised")
    result = {}
    for name, format_, image, options in spec:
        stream = BytesIO()
        image.save(stream, format=format_, **options)
        result[name] = stream.getvalue()
    return result, skips


def wait(predicate, timeout=12):
    deadline = time.monotonic() + timeout
    while not predicate() and time.monotonic() < deadline:
        time.sleep(.01)
    assert predicate(), "real worker timeout"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screens", required=True, type=Path)
    parser.add_argument("--require-ffmpeg", action="store_true")
    args = parser.parse_args()
    evidence = args.screens.resolve()
    evidence.mkdir(parents=True, exist_ok=False)
    data, skips = authored_images()
    ffmpeg = shutil.which("ffmpeg")
    if args.require_ffmpeg:
        assert ffmpeg, "actual FFmpeg executable required"
    if not ffmpeg:
        skips.append("FFmpeg unavailable; conversion cases not run")
    report = {"pillow": Image.__version__, "capabilitySkips": skips, "cases": [],
              "sources": {name: properties(body) for name, body in data.items()}}
    if ffmpeg:
        report["ffmpeg"] = subprocess.check_output([ffmpeg, "-version"], text=True).splitlines()[0]
    for name, body in data.items():
        (evidence / ("source-" + name)).write_bytes(body)
    with tempfile.TemporaryDirectory(prefix="galaxy-owned-formats-", dir=evidence.parent) as temporary:
        root = Path(temporary)
        os.environ.update({**isolated_runtime(root / "runtime"),
                           "HTTP_PROXY": "http://127.0.0.1:9", "HTTPS_PROXY": "http://127.0.0.1:9",
                           "http_proxy": "http://127.0.0.1:9", "https_proxy": "http://127.0.0.1:9",
                           "ALL_PROXY": "http://127.0.0.1:9",
                           "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost"})
        import entrypoint
        import image_download as image
        import image_bridge

        routes = {"/" + name: body for name, body in data.items()}
        for name, body in data.items():
            routes["/cut1/" + name] = body[:-1]
            routes["/cut2/" + name] = body[:-2]
        # Reinsert only the trailer after removing the distinct data-block
        # terminator: a naive endswith(0x3b) check would falsely pass this.
        routes["/gif-forged-trailer"] = data["animation.gif"][:-2] + b"\x3b"
        routes["/actual-gif.jpg"] = data["animation.gif"]
        routes["/fake-gif.gif"] = b"GIF89a<html>owned but not an image</html>"
        routes["/slow.gif"] = data["animation.gif"]
        for name, body in data.items():
            if name.endswith((".avif", ".webp")) and name.startswith(("opaque", "transparent", "animation")):
                routes["/" + name + ".jpg"] = body

        # Generate a larger owned still only for a genuine FFmpeg process
        # cancellation. Its input remains within the original disk reserve.
        if ffmpeg and "opaque.webp" in data:
            noisy = Image.frombytes("RGB", (1024, 1024), random.Random(84).randbytes(1024 * 1024 * 3))
            output = BytesIO()
            noisy.save(output, format="WEBP", lossless=True)
            routes["/cancel-conversion.webp"] = output.getvalue()

        requests = []
        entered = threading.Event()
        release = threading.Event()

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass
            def do_GET(self):
                requests.append(self.path)
                body = routes[self.path]
                self.send_response(200)
                # Deliberately inaccurate MIME; the actual decoder must
                # choose the format and no non-image can become a success.
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                try:
                    if self.path == "/slow.gif":
                        entered.set()
                        for index in range(len(body)):
                            if release.wait(.035):
                                break
                            self.wfile.write(body[index:index+1])
                            self.wfile.flush()
                    else:
                        self.wfile.write(body)
                except OSError:
                    pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        origin = f"http://127.0.0.1:{server.server_port}"
        def validate(value):
            assert value.startswith(origin) and value.removeprefix(origin) in routes, value
            return value
        bridge = image_bridge.ImageBridge("owned-image-formats")
        with patch.object(image_bridge, "IMAGE_BRIDGE_PORT", 0):
            assert bridge.start()
        bridge_origin = f"http://127.0.0.1:{bridge._server.server_port}"
        local = build_opener(ProxyHandler({}))
        def call(path, payload=None):
            request = Request(bridge_origin + path, data=json.dumps(payload).encode() if payload is not None else None,
                              headers={"Content-Type": "application/json"})
            with local.open(request, timeout=5) as response:
                return response.status, json.load(response)

        def run(path, expected, *, convert=False, cancel=None):
            folder = root / f"case-{len(report['cases']):03}"
            folder.mkdir()
            body = routes[path]
            free = shutil.disk_usage(folder).free
            reserve = image.MIN_FREE_BYTES + (64 * 1024**2 if convert else 0)
            assert free > reserve + len(body)*4, ("real disk space gate", free, reserve, path)
            calls = []
            process_started = threading.Event()
            actual_popen = image.subprocess.Popen
            def observe(*positional, **kwargs):
                process = actual_popen(*positional, **kwargs)
                calls.append((process, tuple(str(x) for x in positional[0])))
                process_started.set()
                return process

            before = len(requests)
            entered.clear()
            release.clear()
            accepted_cancel_seconds = None
            with patch.object(image, "_download_dir", return_value=folder), \
                    patch.object(image, "validated_public_http_url", side_effect=validate), \
                    patch.object(image, "_ffmpeg_executable", return_value=Path(ffmpeg) if convert else None), \
                    patch.object(image.subprocess, "Popen", side_effect=observe):
                status, reply = call("/download-images", {"images": [origin + path], "title": "owned"})
                assert status == 202 and reply["accepted"], reply
                if cancel is not None:
                    wait(process_started.is_set if cancel == "ffmpeg" else entered.is_set)
                    if cancel == "ffmpeg":
                        assert len(calls) == 1 and calls[0][0].poll() is None, "real FFmpeg must still be executing"
                    begin = time.monotonic()
                    status, reply = call("/cancel-images", {})
                    assert status == 202 and reply["cancelled"], reply
                    wait(lambda: not image._IMAGE_JOB_LOCK.locked(), 2)
                    accepted_cancel_seconds = time.monotonic() - begin
                wait(lambda: not image._IMAGE_JOB_LOCK.locked(), 30)
                status, result = call("/status")
                assert status == 200 and not result["busy"]
            release.set()
            assert result["status"] == expected, result
            assert requests[before:] == [path], requests[before:]
            item = {"path": path, "convert": convert, "status": result["status"],
                    "progress": result["progress"], "completed": result["completed"],
                    "detail": str(result["detail"]).replace(str(root), "<owned>"),
                    "inputSha": sha(body), "freeBefore": free,
                    "realFfmpeg": [{"pid": p.pid, "returncode": p.returncode, "program": Path(command[0]).name,
                                    "argv": [argument.replace(str(root), "<owned>") for argument in command[1:]]}
                                   for p, command in calls]}
            if accepted_cancel_seconds is not None:
                item["cancelSeconds"] = accepted_cancel_seconds
            if expected == "Completed":
                assert result["progress"] == 100 and result["completed"] == 1
                actual = Path(result["lastPath"])
                assert actual.parent == folder and actual.is_file() and not actual.is_symlink()
                saved = actual.read_bytes()
                item["output"] = properties(saved)
                if not convert:
                    assert saved == body
                else:
                    original = properties(body)
                    if item["output"]["format"] == "PNG":
                        assert len(original["frames"]) == 1 and not original["metadata"]
                        assert item["output"]["frames"][0]["rgbaSha"] == original["frames"][0]["rgbaSha"]
                        assert item["output"]["frames"][0]["size"] == original["frames"][0]["size"]
                        assert item["output"]["frames"][0]["alphaSha"] == original["frames"][0]["alphaSha"]
                    else:
                        assert saved == body and item["output"] == original
                        assert "preserved" in item["detail"]
                    if len(original["frames"]) > 1 or original["metadata"]:
                        assert saved == body and not calls
                    # Every attempted conversion must have exactly one
                    # genuine subprocess, no fake output or repeated source.
                    else:
                        assert len(calls) == 1, item
                    if args.require_ffmpeg and original["format"] == "WEBP" and len(original["frames"]) == 1 and not original["metadata"]:
                        assert item["output"]["format"] == "PNG", item
                    assert item["output"]["format"] != "JPEG", item
                assert set(p for p in folder.iterdir() if p.is_file()) == {actual}
                artifact = evidence / f"actual-{len(report['cases']):03}{actual.suffix}"
                artifact.write_bytes(saved)
                item["artifact"] = artifact.name
            else:
                assert result["progress"] < 100 and result["completed"] == 0 and not result["lastPath"], result
                assert not any(p.is_file() for p in folder.iterdir()), list(folder.iterdir())
                if cancel == "ffmpeg":
                    assert calls and calls[0][0].poll() is not None
            assert not list(folder.glob(".galaxy-image-*")) or (
                # A failed optional FFmpeg may retain a private unadopted
                # partial; it is never published nor silently removed.
                cancel == "ffmpeg" or (convert and any(c["returncode"] != 0 for c in item["realFfmpeg"])))
            report["cases"].append(item)
            print(path, convert, item["status"], item.get("output", {}).get("format"), flush=True)
            return item

        try:
            for name in data:
                run("/" + name, "Download failed" if name.endswith(".tiff") else "Completed")
                for cut in ("/cut1/", "/cut2/"):
                    run(cut + name, "Download failed")
            run("/gif-forged-trailer", "Download failed")
            mismatch = run("/actual-gif.jpg", "Completed")
            assert mismatch["output"]["format"] == "GIF"
            run("/fake-gif.gif", "Download failed")
            run("/slow.gif", "Cancelled", cancel="network")
            run("/animation.gif", "Completed")
            if ffmpeg:
                for name in data:
                    if name.endswith((".webp", ".avif")):
                        run("/" + name, "Completed", convert=True)
                        if "/" + name + ".jpg" in routes:
                            run("/" + name + ".jpg", "Completed", convert=True)
                if "/cancel-conversion.webp" in routes:
                    run("/cancel-conversion.webp", "Cancelled", convert=True, cancel="ffmpeg")
                    run("/opaque.webp", "Completed", convert=True)
        finally:
            release.set()
            if image._IMAGE_JOB_LOCK.locked():
                image.cancel_image_download_job()
                wait(lambda: not image._IMAGE_JOB_LOCK.locked(), 5)
            bridge.stop()
            server.shutdown()
            server.server_close()
            thread.join(2)
            (evidence / "report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"PASS {len(report['cases'])} actual owned format cases; explicit capability skips {len(skips)}")


if __name__ == "__main__":
    main()
