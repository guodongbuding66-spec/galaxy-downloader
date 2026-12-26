"""Actual Image Bridge/worker integrity and atomic publication with authored PNGs.

Only loopback fixture URLs are admitted in this test. No Pillow, disk-space,
decoder, URL policy, TLS, or image-job safety limit is lowered. Separate
processes create the owned conflicting entries and race final publication.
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
import urllib.error
import urllib.request
from unittest.mock import patch
import zipfile

from PIL import Image
from native_test_runtime import isolated_runtime

SOURCE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE / "local-engine"))
SENTINEL = b"owned existing file must never be changed"
VICTIM = b"owned separate file must never be changed"


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def authored_png(seed: int) -> bytes:
    buffer = BytesIO()
    Image.frombytes("RGB", (432, 432), random.Random(seed).randbytes(432*432*3)).save(buffer, format="PNG")
    return buffer.getvalue()


def owned_process_write(path: Path, data: bytes):
    subprocess.run([sys.executable, "-c",
                    'from pathlib import Path;import sys;Path(sys.argv[1]).open("xb").write(bytes.fromhex(sys.argv[2]))',
                    str(path), data.hex()], check=True, timeout=5)


def check_png(path: Path, expected: bytes):
    assert not path.is_symlink()
    actual = path.read_bytes()
    assert actual == expected, (path.name, len(actual), digest(actual), digest(expected))
    with Image.open(path) as image:
        image.load()
        assert image.size == (432, 432)


def check_archive(path: Path, bodies: list[bytes], urls: list[str], archive_format: str):
    assert not path.is_symlink()
    with zipfile.ZipFile(path) as archive:
        assert archive.testzip() is None
        metadata = json.loads(archive.read("metadata.json"))
        assert metadata["archiveFormat"] == archive_format
        assert metadata["author"] == "Owned fixture author"
        assert [item["originalImageUrl"] for item in metadata["images"]] == urls
        names = [item["localFile"] for item in metadata["images"]]
        assert names == ["owned-1.png", "owned-2.png"], names
        for name, body in zip(names, bodies):
            assert archive.read(name) == body
        assert archive.namelist() == [*names, "owned.txt", "owned.md", "metadata.json"]
    return metadata


def wait_until(predicate, timeout=10):
    deadline = time.monotonic() + timeout
    while not predicate() and time.monotonic() < deadline:
        time.sleep(.015)
    assert predicate(), "real worker/fixture timeout"


def concurrent_child(destination: Path, url: str, marker: Path, release: Path, result: Path):
    """A separate interpreter with the real image worker and atomic publisher."""
    import image_download as image
    import image_output_guard as guard
    actual_publish = guard._publish_no_replace

    def publish(source, target, *args, **kwargs):
        if target.parent == destination:
            marker.write_text("ready", encoding="utf-8")
            wait_until(release.exists, 8)
        return actual_publish(source, target, *args, **kwargs)

    with (patch.object(image, "_download_dir", return_value=destination),
          patch.object(image, "validated_public_http_url", side_effect=lambda value: value if value == url else (_ for _ in ()).throw(AssertionError("not owned"))),
          patch.object(guard, "_publish_no_replace", side_effect=publish)):
        accepted, message = image.start_image_download_job({"images": [url], "title": "owned"})
        assert accepted, message
        wait_until(lambda: not image._IMAGE_JOB_LOCK.locked(), 12)
        status = image.image_job_status()
        result.write_text(json.dumps({
            "status": status["status"], "progress": status["progress"],
            "lastName": Path(status["lastPath"]).name if status.get("lastPath") else None,
        }), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screens", type=Path)
    parser.add_argument("--group", choices=("all", "transport", "archive"), default="all")
    parser.add_argument("--worker", nargs=5)
    args = parser.parse_args()
    if args.worker:
        destination, url, marker, release, result = args.worker
        concurrent_child(Path(destination), url, Path(marker), Path(release), Path(result))
        return
    assert args.screens is not None
    evidence = args.screens.resolve()
    evidence.mkdir(parents=True, exist_ok=False)
    report = {"cases": [], "capabilitySkips": [], "diskReserveBytes": 512*1024*1024}
    with tempfile.TemporaryDirectory(prefix="galaxy-owned-image-safety-", dir=evidence.parent) as tmp:
        root = Path(tmp)
        os.environ.update({
            **isolated_runtime(root / "runtime"),
            "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost",
            "HTTP_PROXY": "http://127.0.0.1:9", "HTTPS_PROXY": "http://127.0.0.1:9",
            "http_proxy": "http://127.0.0.1:9", "https_proxy": "http://127.0.0.1:9",
            "ALL_PROXY": "http://127.0.0.1:9",
        })
        import entrypoint
        import image_download as image
        import image_output_guard as guard
        import image_bridge

        png, second = authored_png(82), authored_png(83)
        assert len(png) > image.CHUNK_BYTES
        (evidence / "owned-source.png").write_bytes(png)
        (evidence / "owned-source-two.png").write_bytes(second)
        report.update(sourceSha256=digest(png), secondSourceSha256=digest(second), sourceBytes=len(png))
        release, entered = threading.Event(), threading.Event()
        requests: list[tuple[str, str | None]] = []
        request_lock = threading.Lock()
        route_counts = {}

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass
            def do_GET(self):
                path = self.path
                with request_lock:
                    requests.append((path, self.headers.get("Referer")))
                    route_counts[path] = route_counts.get(path, 0)+1
                    count = route_counts[path]
                if path == "/redirect":
                    self.send_response(302)
                    self.send_header("Location", f"http://localhost:{server.server_port}/full")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                if path == "/blocked-redirect":
                    self.send_response(302)
                    self.send_header("Location", origin + "/not-owned")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                if path == "/denied" or path == "/throttled":
                    self.send_response(403 if path == "/denied" else 429)
                    self.send_header("Retry-After", "0")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                if path == "/slow-header":
                    try:
                        self.connection.sendall(b"HTTP/1.1 200 OK\r\nX-Owned: ")
                        entered.set()
                        while not release.wait(.04):
                            self.connection.sendall(b"x")
                    except OSError:
                        pass
                    return

                cut = image.CHUNK_BYTES//2
                body = second if path == "/second" else png
                declared = len(body)
                if path in {"/truncated", "/retry"} and (path == "/truncated" or count == 1):
                    body = png[:cut]
                elif path == "/partial206":
                    body = png[:cut]
                    declared = len(body)
                elif path == "/bad-image":
                    body = png[:cut]
                    declared = len(body)
                elif path == "/bad-iend":
                    body = png[:-4]
                    declared = len(body)
                elif path == "/html":
                    body = b"<html>Owned fixture is not a valid image</html>"
                    declared = len(body)

                self.send_response(206 if path in {"/partial206", "/full206"} else 200)
                self.send_header("Content-Type", "image/png")
                if path in {"/partial206", "/full206"}:
                    self.send_header("Content-Range", f"bytes 0-{len(body)-1}/{len(png)}")
                if path in {"/chunked", "/bad-chunked"}:
                    self.send_header("Transfer-Encoding", "chunked")
                else:
                    self.send_header("Content-Length", str(declared))
                if path == "/bad-length":
                    self.send_header("Content-Length", str(declared))
                if path == "/encoded":
                    self.send_header("Content-Encoding", "gzip")
                self.end_headers()
                try:
                    if path in {"/chunked", "/bad-chunked"}:
                        for offset in range(0, len(body), 65536):
                            block = body[offset:offset+65536]
                            self.wfile.write(f"{len(block):x}\r\n".encode() + block + b"\r\n")
                        self.wfile.write(b"0\r\n\r\n" if path == "/chunked" else b"0\r\n")
                    elif path == "/split":
                        self.wfile.write(body[:image.CHUNK_BYTES])
                        self.wfile.flush()
                        entered.set()
                        if release.wait(12):
                            self.wfile.write(body[image.CHUNK_BYTES:])
                    elif path == "/slow-body":
                        entered.set()
                        while not release.wait(.04):
                            self.wfile.write(b"x")
                            self.wfile.flush()
                    else:
                        self.wfile.write(body)
                except OSError:
                    pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        origin = f"http://127.0.0.1:{server.server_port}"
        allowed_paths = {
            "/full", "/second", "/truncated", "/retry", "/partial206", "/full206", "/bad-image",
            "/bad-iend", "/html", "/chunked", "/bad-chunked", "/bad-length", "/encoded", "/split",
            "/denied", "/throttled", "/slow-header", "/slow-body", "/redirect", "/blocked-redirect",
            "/page",
        }
        def validate(url):
            from url_policy import PublicUrlError
            if url == f"http://localhost:{server.server_port}/full":
                return url
            if not url.startswith(origin) or url.removeprefix(origin) not in allowed_paths:
                raise PublicUrlError("non-fixture URL rejected by test")
            return url

        bridge = image_bridge.ImageBridge("owned-image-safety")
        with patch.object(image_bridge, "IMAGE_BRIDGE_PORT", 0):
            assert bridge.start()
        bridge_url = f"http://127.0.0.1:{bridge._server.server_port}"
        local = urllib.request.build_opener(urllib.request.ProxyHandler({}))

        def bridge_call(path, payload=None):
            data = None if payload is None else json.dumps(payload).encode()
            request = urllib.request.Request(bridge_url+path, data=data,
                                             headers={"Content-Type": "application/json"} if data else {})
            with local.open(request, timeout=5) as answer:
                return answer.status, json.load(answer)

        def status():
            code, value = bridge_call("/status")
            assert code == 200 and value["imageDownloads"]
            return value

        def complete(expected):
            wait_until(lambda: not status()["busy"] and not image._IMAGE_JOB_LOCK.locked(), 12)
            current = status()
            assert current["status"] == expected, current
            # Report public bridge values but not fixture absolute paths.
            result = {key: current[key] for key in ("status", "progress", "completed", "total", "busy")}
            result["lastName"] = Path(current["lastPath"]).name if current.get("lastPath") else None
            result["detail"] = str(current.get("detail", "")).replace(str(root), "<owned>")
            return result

        def reset_route(path):
            with request_lock:
                route_counts[path] = 0

        def run(name, paths, expected, *, directory=None, setup=None, during=None,
                archive_format=None, patches=(), verify=None):
            if directory is None:
                directory = root / name
                directory.mkdir()
            if setup:
                setup(directory)
            # This is a genuine disk preflight using the unchanged reserve.
            free = shutil.disk_usage(directory).free
            reserve = image.MIN_FREE_BYTES + (image.ZIP_RESERVE_OVERHEAD_BYTES if archive_format else 0)
            assert free > reserve + len(png)*max(1, len(paths))*2, ("insufficient real disk for fixture", name, free, reserve)
            entered.clear()
            release.clear()
            first_request = len(requests)
            payload = {
                "images": [origin+p for p in paths], "title": "owned",
                "sourceUrl": origin+"/page", "author": "Owned fixture author",
                "description": "Self-authored image safety fixture", "package": archive_format is not None,
                "archiveFormat": archive_format or "zip",
            }
            import contextlib
            with contextlib.ExitStack() as stack:
                stack.enter_context(patch.object(image, "_download_dir", return_value=directory))
                stack.enter_context(patch.object(image, "validated_public_http_url", side_effect=validate))
                for factory in patches:
                    stack.enter_context(factory(directory))
                try:
                    code, answer = bridge_call("/download-images", payload)
                    assert code == 202 and answer["accepted"], answer
                    if during:
                        during(directory)
                    result = complete(expected)
                finally:
                    release.set()
            result.update(name=name, requestPaths=[path for path, _ in requests[first_request:]],
                          freeBefore=free)
            if verify:
                verify(directory, result)
            report["cases"].append(result)
            print(name, result["status"], result["requestPaths"], flush=True)
            return directory, result

        def verified_final(directory, result, expected=png, name=None):
            assert result["progress"] == 100 and result["completed"] == 1
            actual = directory / result["lastName"]
            if name:
                assert actual.name == name, actual
            check_png(actual, expected)
            assert not list(directory.glob(".galaxy-image-*"))
            result["sha256"] = digest(actual.read_bytes())

        def no_output(directory, result):
            assert result["progress"] < 100 and result["lastName"] is None
            assert not list(directory.glob("*.png")) and not list(directory.glob("*.part"))
            assert not list(directory.glob(".galaxy-image-*"))

        def late(directory):
            wait_until(entered.is_set)
            wait_until(lambda: any(path.stat().st_size >= image.CHUNK_BYTES
                                   for path in directory.rglob("response.part") if path.is_file()))
            owned_process_write(directory / "owned-1.png", SENTINEL)
            release.set()

        def verify_late(directory, result):
            assert (directory / "owned-1.png").read_bytes() == SENTINEL
            verified_final(directory, result, name="owned-1-2.png")

        def verify_part(directory, result):
            assert (directory / "owned-1.png.part").read_bytes() == SENTINEL
            verified_final(directory, result, name="owned-1-2.png")

        def collision_observer(directory, extension):
            actual = image._unique_path
            def select(parent, stem, suffix):
                selected = actual(parent, stem, suffix)
                if parent == directory and suffix == extension:
                    owned_process_write(selected, SENTINEL)
                return selected
            return patch.object(image, "_unique_path", side_effect=select)

        def direct_collision(directory, result):
            assert result["progress"] < 100 and result["lastName"] is None
            assert (directory/"owned-1.png").read_bytes() == SENTINEL
            retained = list(directory.rglob("owned-1.png"))
            retained = [path for path in retained if path.parent != directory]
            assert len(retained) == 1
            check_png(retained[0], png)
            result["retainedVerifiedSha"] = digest(retained[0].read_bytes())

        try:
            if args.group in {"all", "transport"}:
                run("complete200", ["/full"], "Completed", verify=lambda d, r: verified_final(d, r))
                run("late-final", ["/split"], "Completed", during=late, verify=verify_late)
                run("foreign-part", ["/full"], "Completed",
                    setup=lambda d: (d/"owned-1.png.part").write_bytes(SENTINEL), verify=verify_part)
                def symlink_part(directory):
                    (directory/"outside-owned.bin").write_bytes(VICTIM)
                    (directory/"owned-1.png.part").symlink_to("outside-owned.bin")
                def verify_symlink_part(directory, result):
                    assert (directory/"outside-owned.bin").read_bytes() == VICTIM
                    assert (directory/"owned-1.png.part").is_symlink()
                    verified_final(directory, result, name="owned-1-2.png")
                def dangling(directory):
                    (directory/"owned-1.png").symlink_to("absent-owned-entry")
                def verify_dangling(directory, result):
                    assert (directory/"owned-1.png").is_symlink()
                    assert not (directory/"owned-1.png").exists()
                    verified_final(directory, result, name="owned-1-2.png")
                for name, setup, verification in (
                    ("part-symlink", symlink_part, verify_symlink_part),
                    ("dangling-final", dangling, verify_dangling),
                ):
                    probe = root / (name+"-capability")
                    try:
                        probe.symlink_to("absent-owned-entry")
                        probe.unlink()
                    except OSError as exc:
                        report["capabilitySkips"].append({"case": name, "reason": str(exc)})
                    else:
                        run(name, ["/full"], "Completed", setup=setup, verify=verification)
                collision, _ = run("atomic-late-final", ["/full"], "Download failed",
                                   patches=(lambda d: collision_observer(d, "png"),), verify=direct_collision)
                # Explicit retry after a publication race chooses another
                # final name; original sentinel and retained file are intact.
                def retry_collision(directory, result):
                    assert (directory/"owned-1.png").read_bytes() == SENTINEL
                    check_png(directory/result["lastName"], png)
                    assert result["lastName"] == "owned-1-2.png"
                run("collision-retry", ["/full"], "Completed", directory=collision, verify=retry_collision)

                for name, path in (("truncated", "/truncated"), ("partial206", "/partial206"),
                                    ("bad-image", "/bad-image"), ("missing-iend-crc", "/bad-iend"),
                                    ("html-masquerade", "/html"), ("bad-chunk-framing", "/bad-chunked"),
                                    ("duplicate-length", "/bad-length"), ("encoded-response", "/encoded"),
                                    ("blocked-redirect", "/blocked-redirect")):
                    _, result = run(name, [path], "Download failed", verify=no_output)
                    if name == "truncated":
                        assert result["requestPaths"] == [path]*image.MAX_DOWNLOAD_ATTEMPTS
                    else:
                        assert result["requestPaths"] == [path]
                _, blocked = run("blocked-redirect-no-variant-fallback", ["/blocked-redirect"], "Download failed",
                    patches=(lambda d: patch.object(image, "_image_candidates",
                                                     return_value=[origin+"/blocked-redirect", origin+"/full"]),),
                    verify=no_output)
                assert blocked["requestPaths"] == ["/blocked-redirect"]
                run("full206", ["/full206"], "Completed", verify=lambda d, r: verified_final(d, r))
                run("complete-chunked", ["/chunked"], "Completed", verify=lambda d, r: verified_final(d, r))
                reset_route("/retry")
                _, retry = run("transport-retry", ["/retry"], "Completed", verify=lambda d, r: verified_final(d, r))
                assert retry["requestPaths"] == ["/retry", "/retry"]
                _, redirect = run("safe-cross-origin", ["/redirect"], "Completed", verify=lambda d, r: verified_final(d, r))
                assert redirect["requestPaths"] == ["/redirect", "/full"]
                assert requests[-2][1] == origin+"/" and requests[-1][1] is None
                for path, count in (("/denied", 1), ("/throttled", image.MAX_DOWNLOAD_ATTEMPTS)):
                    _, denied = run(path[1:]+"-no-variant-fallback", [path], "Download failed",
                                    patches=(lambda d, path=path: patch.object(image, "_image_candidates",
                                                                                return_value=[origin+path, origin+"/full"]),),
                                    verify=no_output)
                    assert denied["requestPaths"] == [path]*count

                for path in ("/slow-header", "/slow-body"):
                    def cancel_during(directory, path=path):
                        wait_until(entered.is_set)
                        if path == "/slow-body":
                            wait_until(lambda: any(directory.rglob("response.part")))
                        time.sleep(.1)
                        begin = time.monotonic()
                        code, answer = bridge_call("/cancel-images", {})
                        assert code == 202 and answer["cancelled"]
                        wait_until(lambda: not image._IMAGE_JOB_LOCK.locked(), 1.5)
                        report.setdefault("cancelSeconds", {})[path] = round(time.monotonic()-begin, 4)
                    directory, cancelled = run(path[1:]+"-cancel", [path], "Cancelled", during=cancel_during,
                                               verify=no_output)
                    assert cancelled["requestPaths"] == [path]
                    run(path[1:]+"-retry", ["/full"], "Completed", directory=directory,
                        verify=lambda d, r: verified_final(d, r))

                replacement_phase = []
                def replace_root(directory):
                    moved = directory.with_name(directory.name+"-moved")
                    script = """from pathlib import Path
import sys,json
p=Path(sys.argv[1])
try:
    p.rename(sys.argv[2])
except OSError as error:
    print(json.dumps({"winerror":getattr(error,"winerror",None)}))
    sys.exit(17)
p.mkdir()
(p/"user.bin").write_bytes(b"owned existing file must never be changed")
"""
                    subprocess.run([sys.executable, "-c", script, str(directory), str(moved)],
                                   check=True, timeout=5, capture_output=True, text=True)

                def move_root(directory):
                    wait_until(entered.is_set)
                    wait_until(lambda: any(path.stat().st_size>=image.CHUNK_BYTES
                                           for path in directory.rglob("response.part") if path.is_file()))
                    try:
                        replace_root(directory)
                    except subprocess.CalledProcessError as error:
                        # Windows may forbid moving the ancestor of an open
                        # file. Verify this was the actual OS refusal, then
                        # repeat the attack after the real file closes, at
                        # the final name selection; never skip the gate.
                        if (os.name != "nt" or error.returncode != 17 or
                                json.loads(error.stdout).get("winerror") not in {5, 32, 33}):
                            raise
                        assert directory.is_dir() and not directory.with_name(directory.name+"-moved").exists()
                        replacement_phase.append("OS-refused-open-file-move")
                    else:
                        replacement_phase.append("while-writing")
                    release.set()

                def close_then_move(directory):
                    actual = image._unique_path
                    def select(parent, stem, suffix):
                        destination = actual(parent, stem, suffix)
                        if parent == directory and replacement_phase == ["OS-refused-open-file-move"]:
                            replace_root(directory)
                            replacement_phase.append("after-close-before-publish")
                        return destination
                    return patch.object(image, "_unique_path", side_effect=select)

                def verify_root_moved(directory, result):
                    assert result["progress"] < 100 and result["lastName"] is None
                    assert {entry.name for entry in directory.iterdir()} == {"user.bin"}
                    assert (directory/"user.bin").read_bytes() == SENTINEL
                    assert not list(directory.with_name(directory.name+"-moved").glob("*.png"))
                    assert replacement_phase in (["while-writing"], ["OS-refused-open-file-move","after-close-before-publish"])
                    result["actualRootReplacementPhase"] = replacement_phase
                run("root-replaced", ["/split"], "Download failed", during=move_root,
                    patches=(close_then_move,), verify=verify_root_moved)

                # Two independent downloader processes contend for the exact
                # same name after choosing it, with different authored bytes.
                concurrent = root/"concurrent"
                concurrent.mkdir()
                release_file = root/"concurrent-release"
                processes = []
                for index, path in enumerate(("/full", "/second")):
                    processes.append(subprocess.Popen(
                        [sys.executable, str(Path(__file__).resolve()), "--worker",
                         str(concurrent), origin+path, str(root/f"ready-{index}"),
                         str(release_file), str(root/f"result-{index}.json")],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    ))
                try:
                    wait_until(lambda: all((root/f"ready-{index}").exists() for index in range(2)), 10)
                    release_file.write_text("publish", encoding="utf-8")
                    for process in processes:
                        assert process.wait(timeout=10) == 0
                    results = [json.loads((root/f"result-{index}.json").read_text()) for index in range(2)]
                    winners = [index for index, value in enumerate(results) if value["status"]=="Completed"]
                    assert len(winners) == 1 and sum(value["status"]=="Download failed" for value in results)==1
                    winner = winners[0]
                    loser = 1-winner
                    expected = [png, second]
                    check_png(concurrent/"owned-1.png", expected[winner])
                    retained = [path for path in concurrent.rglob("owned-1.png") if path.parent != concurrent]
                    assert len(retained)==1
                    check_png(retained[0], expected[loser])
                    report["cases"].append({"name": "two-independent-processes", "status": "PASS",
                                            "winnerSha": digest(expected[winner]), "retainedSha": digest(expected[loser]),
                                            "realProcessResults": results})
                finally:
                    release_file.touch(exist_ok=True)
                    for process in processes:
                        if process.poll() is None:
                            process.kill()
                        process.wait(timeout=5)

                def verify_mixed(directory, result):
                    assert result["completed"] == 1 and result["progress"] < 100
                    check_png(directory/"owned-1.png", png)
                    assert not (directory/"owned-2.png").exists()
                run("nonpackage-partial-batch", ["/full", "/bad-image"], "Download failed",
                    verify=verify_mixed)

            if args.group in {"all", "archive"}:
                urls = [origin+"/full", origin+"/second"]
                for extension in ("zip", "cbz"):
                    def verify_archive(directory, result, extension=extension):
                        assert result["progress"]==100 and result["completed"]==2
                        path = directory/result["lastName"]
                        assert path.suffix=="."+extension
                        check_archive(path, [png, second], urls, extension)
                        shutil.copyfile(path, evidence/("verified."+extension))
                    run(extension+"-complete", ["/full", "/second"], "Completed",
                        archive_format=extension, verify=verify_archive)

                    def verify_archive_collision(directory, result, extension=extension):
                        assert result["progress"]<100 and result["lastName"] is None
                        assert (directory/("owned."+extension)).read_bytes()==SENTINEL
                        retained=list(directory.rglob("archive."+extension))
                        assert len(retained)==1
                        check_archive(retained[0], [png, second], urls, extension)
                        shutil.copyfile(retained[0], evidence/("retained-conflict."+extension))
                    run(extension+"-late-collision", ["/full", "/second"], "Download failed",
                        archive_format=extension, patches=(lambda d, ext=extension: collision_observer(d,ext),),
                        verify=verify_archive_collision)

                replacement_bytes = []
                def replaced_after_publish(directory):
                    actual_publish = guard._publish_no_replace
                    def replace(source,target,*a,**kw):
                        result=actual_publish(source,target,*a,**kw)
                        if target.parent==directory and target.suffix==".zip":
                            target.rename(directory/"real-owned-archive.zip")
                            with zipfile.ZipFile(target,"x") as archive:
                                archive.writestr("owned-user-keep.txt",b"user file: preserve")
                            replacement_bytes.append(target.read_bytes())
                        return result
                    return patch.object(guard,"_publish_no_replace",side_effect=replace)

                def verify_replaced(directory,result):
                    assert result["progress"]<100 and result["lastName"] is None
                    assert (directory/"owned.zip").read_bytes()==replacement_bytes[0]
                    with zipfile.ZipFile(directory/"owned.zip") as archive:
                        assert archive.namelist()==["owned-user-keep.txt"]
                    check_archive(directory/"real-owned-archive.zip",[png,second],urls,"zip")
                    result["unrelatedArchiveSha"]=digest(replacement_bytes[0])
                run("archive-user-replaced-after-commit",["/full","/second"],"Download failed",
                    archive_format="zip", patches=(replaced_after_publish,), verify=verify_replaced)

                def cancel_before_archive(directory):
                    actual_publish=guard._publish_no_replace
                    def cancel(source,target,*a,**kw):
                        if target.parent==directory and target.suffix==".zip":
                            code, answer=bridge_call("/cancel-images",{})
                            assert code==202 and answer["cancelled"]
                        return actual_publish(source,target,*a,**kw)
                    return patch.object(guard,"_publish_no_replace",side_effect=cancel)
                def verify_archive_cancel(directory,result):
                    assert result["progress"]<100 and result["lastName"] is None
                    assert not list(directory.glob("*.zip"))
                    archives=list(directory.rglob("archive.zip"))
                    assert len(archives)==1
                    check_archive(archives[0],[png,second],urls,"zip")
                run("archive-cancel-before-publication",["/full","/second"],"Cancelled",
                    archive_format="zip",patches=(cancel_before_archive,),verify=verify_archive_cancel)
        finally:
            release.set()
            if image._IMAGE_JOB_LOCK.locked():
                image.cancel_image_download_job()
                wait_until(lambda:not image._IMAGE_JOB_LOCK.locked(),5)
            bridge.stop()
            server.shutdown()
            server.server_close()
            thread.join(2)
            (evidence/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    print(f"PASS: {len(report['cases'])} actual owned image cases; explicit OS capability skips: {len(report['capabilitySkips'])}",flush=True)


if __name__ == "__main__":
    main()
