from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from contextlib import contextmanager
from http.client import IncompleteRead
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse
from urllib.request import HTTPRedirectHandler, Request

from PIL import Image, ImageFile

from aria2_output_guard import Aria2TransferError
from direct_http_stream import _response_blocks, _validated_size
from http_open_gate import OpeningSocketGate
from image_output_guard import ImageWorkspace, available_image_path
from image_png_guard import PNG_SIGNATURE, PngIntegrityError, verify_png_frames
from native_media_output import MediaOutputError, _dir_identity
from url_policy import PublicUrlError, validated_public_http_url

MAX_IMAGES_PER_JOB = 300
MAX_IMAGE_BYTES = 2 * 1024 * 1024 * 1024
MAX_BATCH_BYTES = 20 * 1024 * 1024 * 1024
MIN_FREE_BYTES = 512 * 1024 * 1024
DISK_CHECK_INTERVAL_BYTES = 8 * 1024 * 1024
ZIP_RESERVE_OVERHEAD_BYTES = 16 * 1024 * 1024
CHUNK_BYTES = 512 * 1024
REQUEST_TIMEOUT_SECONDS = 35
MAX_DOWNLOAD_ATTEMPTS = 3
MAX_IMAGE_DECODE_PIXELS = 89_478_485
MAX_IMAGE_DECODE_FRAMES = 1000
MAX_IMAGE_TOTAL_DECODE_PIXELS = 512_000_000
_IMAGE_FORMATS = {"JPEG": "jpg", "MPO": "jpg", "PNG": "png", "GIF": "gif", "WEBP": "webp", "AVIF": "avif", "BMP": "bmp"}
RETRYABLE_HTTP_STATUS = {408, 425, 429, 500, 502, 503, 504}
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36"
)

_IMAGE_JOB_LOCK = threading.Lock()
_IMAGE_CONTROL_LOCK = threading.Lock()
_IMAGE_HTTP_GATE: OpeningSocketGate | None = None
_STATE_LOCK = threading.Lock()
_IMAGE_JOB_CANCEL = threading.Event()
_IMAGE_JOB_STATE: dict[str, Any] = {
    "busy": False,
    "progress": 0,
    "completed": 0,
    "total": 0,
    "status": "Ready",
    "detail": "Waiting for an image download job",
    "lastPath": None,
}


class ImageJobCancelled(RuntimeError):
    pass


class ImageIntegrityError(ValueError):
    pass


class ImageAccessError(ValueError):
    """An access-policy refusal is terminal for every variant of this image."""



def _app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def _download_dir() -> Path:
    target = _app_dir() / "downloads"
    target.mkdir(parents=True, exist_ok=True)
    return target


def _ffmpeg_executable() -> Path | None:
    names = ("ffmpeg.exe", "ffmpeg")
    for directory in (_app_dir() / "ffmpeg" / "bin", _app_dir() / "bin", _app_dir()):
        for name in names:
            candidate = directory / name
            if candidate.exists() and candidate.is_file():
                return candidate
    return None


def _set_state(**values: Any) -> None:
    with _STATE_LOCK:
        _IMAGE_JOB_STATE.update(values)


def image_job_status() -> dict[str, Any]:
    with _STATE_LOCK:
        return dict(_IMAGE_JOB_STATE)


def _safe_filename(value: object, fallback: str = "images") -> str:
    text = str(value or "").strip()
    text = re.sub(r'[\x00-\x1f\x7f<>:"/\\|?*]+', "-", text)
    text = re.sub(r"\s+", " ", text).strip(" .-")[:120]
    return text or fallback


def _origin_referer(value: object) -> str | None:
    source = str(value or "").strip()
    if not source:
        return None
    try:
        public = validated_public_http_url(source)
        parsed = urlparse(public)
    except (PublicUrlError, ValueError):
        return None
    port = f":{parsed.port}" if parsed.port else ""
    return f"{parsed.scheme}://{parsed.hostname}{port}/"


def _default_referer(hostname: str) -> str | None:
    host = hostname.lower().rstrip(".")
    mappings = (
        (("mmbiz.qpic.cn",), "https://mp.weixin.qq.com/"),
        (("xhscdn.com", "xiaohongshu.com"), "https://www.xiaohongshu.com/"),
        (("douyinpic.com",), "https://www.douyin.com/"),
        (("tiktokcdn.com", "tiktokcdn-us.com"), "https://www.tiktok.com/"),
        (("cdninstagram.com", "fbcdn.net"), "https://www.instagram.com/"),
        (("twimg.com",), "https://x.com/"),
    )
    for suffixes, referer in mappings:
        if any(host == suffix or host.endswith(f".{suffix}") for suffix in suffixes):
            return referer
    return None


def _wechat_original_candidate(value: str) -> str | None:
    try:
        parsed = urlparse(value)
    except ValueError:
        return None
    host = (parsed.hostname or "").lower()
    if not (host == "mmbiz.qpic.cn" or host.endswith(".mmbiz.qpic.cn")):
        return None
    parts = parsed.path.rstrip("/").split("/")
    if not parts or not parts[-1].isdigit() or parts[-1] == "0":
        return None
    parts[-1] = "0"
    query = [(key, val) for key, val in parse_qsl(parsed.query, keep_blank_values=True) if key.lower() != "tp"]
    return urlunparse(parsed._replace(path="/".join(parts), query=urlencode(query)))


def _image_candidates(value: str) -> list[str]:
    original = _wechat_original_candidate(value)
    result: list[str] = []
    for candidate in (original, value):
        if candidate and candidate not in result:
            result.append(candidate)
    return result


def _dedupe_images(values: list[object]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for raw in values:
        value = str(raw or "").strip()
        if not value or value in seen:
            continue
        seen.add(value)
        result.append(value)
    return result


def _http_origin(url: str) -> tuple[str, str, int]:
    try:
        parsed = urlparse(url)
        scheme = parsed.scheme.lower()
        if (scheme not in {"http", "https"} or not parsed.hostname or
                parsed.username is not None or parsed.password is not None):
            raise ValueError("not an uncredentialed HTTP(S) URL")
        return scheme, parsed.hostname.lower(), parsed.port if parsed.port is not None else (443 if scheme == "https" else 80)
    except ValueError as exc:
        raise ImageAccessError("图片地址必须是无嵌入凭据的公网 HTTP(S) URL。") from exc

class _PublicRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        try:
            _raise_if_cancelled()
            previous, following = _http_origin(req.full_url), _http_origin(str(newurl))
            if previous[0] == "https" and following[0] != "https":
                raise ImageAccessError("图片 HTTPS 降级重定向已阻止。")
            validated_public_http_url(str(newurl))
            _raise_if_cancelled()
        except Exception:
            if fp is not None:
                fp.close()
            raise
        redirect = super().redirect_request(req, fp, code, msg, headers, newurl)
        if redirect is not None and previous != following:
            for header in ("Cookie", "Authorization", "Proxy-authorization", "Referer", "Origin"):
                redirect.remove_header(header)
        return redirect


@contextmanager
def _open_image_response(request):
    """Only the active image worker owns this connected-socket gate."""
    global _IMAGE_HTTP_GATE
    gate = OpeningSocketGate(_IMAGE_JOB_CANCEL.is_set)
    with _IMAGE_CONTROL_LOCK:
        _IMAGE_HTTP_GATE = gate
    try:
        _raise_if_cancelled()
        with gate.open(request, _PublicRedirectHandler(), timeout=REQUEST_TIMEOUT_SECONDS,
                       response_deadline=REQUEST_TIMEOUT_SECONDS) as response:
            _raise_if_cancelled()
            yield response
            _raise_if_cancelled()
    except Exception:
        _raise_if_cancelled()
        if gate.expired:
            raise TimeoutError("图片 HTTP 响应头超时。") from None
        raise
    finally:
        gate.release()
        with _IMAGE_CONTROL_LOCK:
            if _IMAGE_HTTP_GATE is gate:
                _IMAGE_HTTP_GATE = None


def _sniff_extension(first: bytes, content_type: str, source_url: str) -> str | None:
    """Legacy type/name hint. Never use it as evidence to publish image bytes."""
    content_type = content_type.split(";", 1)[0].strip().lower()
    by_type = {
        "image/jpeg": "jpg",
        "image/jpg": "jpg",
        "image/png": "png",
        "image/gif": "gif",
        "image/webp": "webp",
        "image/avif": "avif",
        "image/bmp": "bmp",
    }
    if content_type in by_type:
        return by_type[content_type]
    if first.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if first.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if first.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    if first.startswith(b"BM"):
        return "bmp"
    if len(first) >= 12 and first[:4] == b"RIFF" and first[8:12] == b"WEBP":
        return "webp"
    if len(first) >= 12 and first[4:8] == b"ftyp" and first[8:12] in {b"avif", b"avis"}:
        return "avif"

    parsed = urlparse(source_url)
    wx_fmt = dict(parse_qsl(parsed.query, keep_blank_values=True)).get("wx_fmt", "").lower()
    if wx_fmt in {"jpeg", "jpg", "png", "gif", "webp", "avif", "bmp"}:
        return "jpg" if wx_fmt in {"jpeg", "jpg"} else wx_fmt
    match = re.search(r"\.([a-z0-9]{2,5})$", parsed.path, re.I)
    if match:
        ext = match.group(1).lower()
        if ext in {"jpeg", "jpg", "png", "gif", "webp", "avif", "bmp"}:
            return "jpg" if ext == "jpeg" else ext
    return None


def _source_prefers_jpeg(value: str) -> bool:
    parsed = urlparse(value)
    query = dict(parse_qsl(parsed.query, keep_blank_values=True))
    hint = str(query.get("wx_fmt") or query.get("format") or "").lower()
    if hint in {"jpg", "jpeg"}:
        return True
    return bool(re.search(r"\.jpe?g$", parsed.path, re.I))


def _unique_path(directory: Path, stem: str, extension: str) -> Path:
    return available_image_path(Path(directory), stem, extension)


def _raise_if_cancelled() -> None:
    if _IMAGE_JOB_CANCEL.is_set():
        raise ImageJobCancelled("Image download cancelled")


def _retryable_error(error: Exception) -> bool:
    if isinstance(error, HTTPError):
        return error.code in RETRYABLE_HTTP_STATUS
    if isinstance(error, (URLError, TimeoutError, ConnectionError, IncompleteRead)):
        return True
    return False


def _retry_delay(error: Exception, attempt: int) -> float:
    if isinstance(error, HTTPError):
        retry_after = error.headers.get("Retry-After") if error.headers else None
        if retry_after:
            try:
                return min(10.0, max(0.25, float(retry_after)))
            except ValueError:
                pass
    return min(4.0, 0.5 * (2 ** attempt))


def _wait_for_retry(seconds: float) -> None:
    if _IMAGE_JOB_CANCEL.wait(timeout=seconds):
        raise ImageJobCancelled("Image download cancelled")


def _ensure_free_space(directory: Path, expected_bytes: int = 0) -> None:
    free = shutil.disk_usage(directory).free
    required = MIN_FREE_BYTES + max(0, expected_bytes)
    if free < required:
        raise OSError("Not enough free disk space for the image download")


def _verify_gif_blocks(source, size: int) -> None:
    """Prove GIF framing, which Pillow may accept without a final trailer.

    Image/extension chains must end in a zero-length data sub-block and
    the complete GIF data stream must end in its distinct trailer byte.
    Never search for 0x3b blindly inside compressed data or a comment.
    """
    def read_exact(length: int) -> bytes:
        if source.tell() + length > size:
            raise ImageIntegrityError("GIF 图片块不完整。")
        value = source.read(length)
        if len(value) != length:
            raise ImageIntegrityError("GIF 图片块不完整。")
        return value

    def skip(length: int) -> None:
        if source.tell() + length > size:
            raise ImageIntegrityError("GIF 图片数据或扩展块被截断。")
        source.seek(length, os.SEEK_CUR)

    def color_table(packed: int) -> None:
        if packed & 0x80:
            skip(3 * (2 ** ((packed & 0x07) + 1)))

    def sub_blocks() -> None:
        while True:
            _raise_if_cancelled()
            length = read_exact(1)[0]
            if length == 0:
                return
            skip(length)

    source.seek(0)
    if read_exact(6) not in {b"GIF87a", b"GIF89a"}:
        raise ImageIntegrityError("GIF 文件头无效。")
    descriptor = read_exact(7)
    color_table(descriptor[4])
    frames = 0
    while True:
        _raise_if_cancelled()
        marker = read_exact(1)[0]
        if marker == 0x3B:
            if not frames or source.tell() != size:
                raise ImageIntegrityError("GIF 图片结束标记或帧数据不完整。")
            source.seek(0)
            return
        if marker == 0x21:  # Extension introducer, label and data sub-blocks.
            read_exact(1)
            sub_blocks()
        elif marker == 0x2C:  # Image descriptor, optional palette, LZW blocks.
            descriptor = read_exact(9)
            color_table(descriptor[8])
            code_size = read_exact(1)[0]
            if code_size < 2 or code_size > 8:
                raise ImageIntegrityError("GIF LZW 图片数据头无效。")
            sub_blocks()
            frames += 1
            if frames > MAX_IMAGE_DECODE_FRAMES:
                raise ImageIntegrityError("GIF 帧数超出安全核验上限。")
        else:
            raise ImageIntegrityError("GIF 图片块或结束标记无效。")


def _verify_image(workspace: ImageWorkspace, path: Path) -> tuple[str, tuple[int, int], tuple[int, ...]]:
    """Confirm decoder format and complete frames; MIME/extension alone is not proof."""
    before = workspace.stamp(path)
    if ImageFile.LOAD_TRUNCATED_IMAGES:
        raise ImageIntegrityError("图片解码器处于允许截断的非安全模式。")
    try:
        expected_png_frames = None
        with workspace.read(path) as source:
            if source.read(8) == PNG_SIGNATURE:
                # Pillow.verify() can read a full declared chunk into
                # memory and stop before IEND. The bounded independent
                # scanner covers every CRC and APNG frame before decode.
                expected_png_frames = verify_png_frames(
                    source, before[3], max_frames=MAX_IMAGE_DECODE_FRAMES,
                    max_pixels=MAX_IMAGE_DECODE_PIXELS, max_total_pixels=MAX_IMAGE_TOTAL_DECODE_PIXELS,
                    check_cancelled=_raise_if_cancelled,
                )
            source.seek(0)
            with Image.open(source) as image:
                image_format = str(image.format or "").upper()
                extension = _IMAGE_FORMATS.get(image_format)
                if extension is None:
                    raise ImageIntegrityError("响应不是受支持的真实图片格式。")
                width, height = image.size
                if min(width, height) <= 0 or width * height > MAX_IMAGE_DECODE_PIXELS:
                    raise ImageIntegrityError("图片像素超出安全核验上限。")
                if (extension == "png") != (expected_png_frames is not None):
                    raise ImageIntegrityError("PNG 图片签名与实际解码格式不一致。")
                if expected_png_frames is None:
                    image.verify()
        # Structural checks do not prove that pixel data and every frame
        # can actually be decoded. Never accept a viewer's static fallback
        # for a physically present animation.
        with workspace.read(path) as source:
            if extension == "gif":
                _verify_gif_blocks(source, before[3])
            with Image.open(source) as image:
                total_pixels = 0
                index = 0
                while True:
                    _raise_if_cancelled()
                    try:
                        image.seek(index)
                    except EOFError:
                        break
                    pixels = image.width * image.height
                    total_pixels += pixels
                    if (pixels <= 0 or pixels > MAX_IMAGE_DECODE_PIXELS
                            or index >= MAX_IMAGE_DECODE_FRAMES
                            or total_pixels > MAX_IMAGE_TOTAL_DECODE_PIXELS):
                        raise ImageIntegrityError("图片帧数或累计解码像素超出安全核验上限。")
                    image.load()
                    index += 1
                if not index:
                    raise ImageIntegrityError("图片没有可完整解码的数据。")
                if expected_png_frames is not None and index != expected_png_frames:
                    raise ImageIntegrityError("PNG/APNG 实际完整解码帧数与图片结构不一致。")
        if workspace.stamp(path) != before:
            raise MediaOutputError("图片在完整解码检查期间发生变化。")
        return extension, (width, height), before
    except PngIntegrityError as exc:
        raise ImageIntegrityError(str(exc)) from exc
    except (Image.DecompressionBombError, OSError, SyntaxError) as exc:
        raise ImageIntegrityError("图片无法完整解码，成品未发布。") from exc


def _download_attempt(candidate: str, destination_dir: Path, destination_identity: tuple[int, int],
                      stem: str, source_referer: str | None, limit: int,
                      owner: ImageWorkspace | None) -> tuple[Path, int]:
    workspace = ImageWorkspace(destination_dir, destination_identity)
    path = workspace.directory / "response.part"
    try:
        _raise_if_cancelled()
        validated = validated_public_http_url(candidate)
        _http_origin(validated)
        parsed = urlparse(validated)
        headers = {
            "User-Agent": USER_AGENT,
            "Accept": "image/jpeg,image/png,image/gif,image/webp,image/avif,image/*;q=0.8,*/*;q=0.1",
            "Accept-Encoding": "identity",
        }
        referer = source_referer or _default_referer(parsed.hostname or "")
        if referer:
            headers["Referer"] = referer
        request = Request(validated, headers=headers, method="GET")
        digest = hashlib.sha256()
        total = 0
        next_disk_check = DISK_CHECK_INTERVAL_BYTES
        with _open_image_response(request) as response:
            try:
                declared = _validated_size(response)
            except Aria2TransferError as exc:
                raise ImageIntegrityError(f"图片响应无法确认完整文件：{exc}") from exc
            if declared is not None and (declared <= 0 or declared > limit):
                raise ImageIntegrityError("图片响应长度超出本次安全下载上限或为空。")
            workspace.check()
            _ensure_free_space(destination_dir, declared or 0)
            with workspace.create(path.name) as handle:
                for block in _response_blocks(response):
                    _raise_if_cancelled()
                    total += len(block)
                    if total > limit or (declared is not None and total > declared):
                        raise ImageIntegrityError("图片响应字节超过声明或本次安全下载上限。")
                    if declared is None and total >= next_disk_check:
                        _ensure_free_space(destination_dir, CHUNK_BYTES)
                        while next_disk_check <= total:
                            next_disk_check += DISK_CHECK_INTERVAL_BYTES
                    digest.update(block)
                    handle.write(block)
                handle.flush()
        _raise_if_cancelled()
        if declared is not None and total != declared:
            raise ConnectionError("图片响应提前结束，未达到声明的完整长度。")
        if not total:
            raise ImageIntegrityError("图片响应为空。")
        extension, _dimensions, stamp = _verify_image(workspace, path)
        _raise_if_cancelled()
        if stamp[3] != total:
            raise MediaOutputError("图片暂存长度在解码后发生变化。")
        workspace.check()
        destination = _unique_path(destination_dir, stem, extension)
        published = workspace.publish(path, destination, _IMAGE_JOB_CANCEL.is_set,
                                      expected_sha=digest.hexdigest(), validated_stamp=stamp)
        if owner is not None:
            owner.adopt(destination, published, digest.hexdigest())
    except Exception as exc:
        cleaned = workspace.cleanup()
        if _IMAGE_JOB_CANCEL.is_set() or isinstance(exc, ImageJobCancelled):
            raise ImageJobCancelled("图片下载已取消" + ("" if cleaned else workspace.recovery_note())) from exc
        if not cleaned:
            raise MediaOutputError(str(exc) + workspace.recovery_note()) from exc
        raise
    workspace.cleanup()
    return destination, total


def _download_one(raw_url: str, destination_dir: Path, stem: str, source_referer: str | None,
                  *, owner: ImageWorkspace | None = None, limit: int = MAX_IMAGE_BYTES) -> tuple[Path, int]:
    destination_dir = Path(destination_dir).absolute()
    destination_identity = _dir_identity(destination_dir)
    if owner is not None:
        owner.check()
        if destination_dir != owner.directory or destination_identity != owner.identity:
            raise MediaOutputError("图片任务不属于原暂存目录。")
    limit = min(MAX_IMAGE_BYTES, limit)
    if limit <= 0:
        raise ImageIntegrityError("图片批量下载已达到安全容量上限。")
    last_error: Exception | None = None
    for candidate in _image_candidates(validated_public_http_url(raw_url)):
        for attempt in range(MAX_DOWNLOAD_ATTEMPTS):
            try:
                return _download_attempt(candidate, destination_dir, destination_identity, stem, source_referer, limit, owner)
            except ImageJobCancelled:
                raise
            except (MediaOutputError, PublicUrlError, ImageAccessError):
                # Identity/collision and access-policy refusals never
                # trigger an automatic retry or another image variant.
                raise
            except Exception as exc:  # noqa: BLE001
                last_error = exc
                if isinstance(exc, HTTPError):
                    exc.close()
                    if exc.code in {401, 403, 451}:
                        raise
                if attempt + 1 < MAX_DOWNLOAD_ATTEMPTS and _retryable_error(exc):
                    _wait_for_retry(_retry_delay(exc, attempt))
                    continue
                if isinstance(exc, HTTPError) and exc.code == 429:
                    raise
                break
    raise last_error or ImageIntegrityError("图片下载失败。")


def _conversion_traits(workspace: ImageWorkspace, path: Path):
    """Use actual decoded frames/alpha, never extension or FFmpeg exit alone.

    Digest static decoded pixels in bounded image tiles. Equal alpha
    minima/maxima alone would miss changed transparency or an unwanted
    matte. Exact RGBA also prevents a supposedly lossless PNG conversion
    from replacing an original with visibly different decoded colors.
    """
    with workspace.read(path) as source, Image.open(source) as image:
        dimensions = image.size
        try:
            image.seek(1)
        except EOFError:
            image.seek(0)
        else:
            return dimensions, True, False, False, None
        # Metadata can change displayed orientation or color even while
        # raw RGBA matches, and a compatibility conversion is not an
        # explicit request to discard EXIF/ICC/XMP.
        metadata = any(image.info.get(key) for key in ("exif", "icc_profile", "xmp", "XML:com.adobe.xmp"))
        try:
            metadata = metadata or bool(image.getexif())
        except (OSError, SyntaxError, ValueError):
            metadata = True
        if metadata:
            return dimensions, False, True, False, None
        _raise_if_cancelled()
        image.load()
        transparent = False
        digest = hashlib.sha256()
        width, height = dimensions
        for y in range(0, height, 256):
            for x in range(0, width, 4096):
                _raise_if_cancelled()
                tile = image.crop((x, y, min(width, x + 4096), min(height, y + 256))).convert("RGBA")
                transparent |= tile.getchannel("A").getextrema()[0] < 255
                digest.update(tile.tobytes())
        return dimensions, False, False, transparent, digest.hexdigest()


def _convert_modern_image(path: Path, original_url: str, workspace: ImageWorkspace) -> tuple[Path, str | None]:
    # Conversion is optional but can never run against a public final path.
    if path.suffix.lower() not in {".webp", ".avif"}:
        return path, None
    ffmpeg = _ffmpeg_executable()
    if not ffmpeg:
        return path, None
    _raise_if_cancelled()
    original_stamp = workspace.stamp(path)
    dimensions, animated, metadata, transparent, original_pixels = _conversion_traits(workspace, path)
    if animated:
        return path, "animation preserved in its original format"
    if metadata:
        return path, "orientation/color/description metadata preserved in its original format"
    # An upstream URL suffix or format query is not a user request for a
    # lossy transcode. Only adopt exact decoded PNG, otherwise keep the
    # verified original bytes.
    wants_jpeg = _source_prefers_jpeg(original_url)
    extension = "png"
    _ensure_free_space(path.parent, min(MAX_IMAGE_BYTES, max(original_stamp[3] * 4, 64 * 1024 * 1024)))
    output = _unique_path(workspace.directory, path.stem, extension)
    command = [str(ffmpeg), "-hide_banner", "-loglevel", "error", "-n", "-i", str(path)]
    command.extend(["-frames:v", "1", "-fs", str(MAX_IMAGE_BYTES), str(output)])
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    process: subprocess.Popen[bytes] | None = None
    try:
        workspace.check()
        with tempfile.TemporaryFile(dir=workspace.directory) as stderr:
            process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=stderr,
                                       creationflags=creationflags)
            deadline = time.monotonic() + 180
            while process.poll() is None:
                if _IMAGE_JOB_CANCEL.wait(timeout=0.15) or time.monotonic() >= deadline:
                    process.kill()
                    process.wait(timeout=3)
                    _raise_if_cancelled()
                    return path, "conversion did not complete; verified original preserved"
            # FFmpeg may report a refused -n output as exit zero. The
            # uncreated/occupied path is never adopted as our own output.
            stderr.seek(0, os.SEEK_END)
            if process.returncode != 0 or stderr.tell() != 0:
                return path, "conversion did not complete; verified original preserved"
        if workspace.stamp(path) != original_stamp:
            raise MediaOutputError("原图在格式转换时发生变化。")
        workspace.adopt(output)
        workspace.mark_verified(output, _IMAGE_JOB_CANCEL.is_set)
        actual, converted_dimensions, stamp = _verify_image(workspace, output)
        if actual != extension or stamp[3] > MAX_IMAGE_BYTES or converted_dimensions != dimensions:
            raise ImageIntegrityError("格式转换成品无法完整验证。")
        checked_dimensions, converted_animation, converted_metadata, converted_transparency, converted_pixels = _conversion_traits(workspace, output)
        if (checked_dimensions != dimensions or converted_animation or converted_metadata
                or converted_transparency != transparent or converted_pixels != original_pixels):
            raise ImageIntegrityError("格式转换会改变像素、透明通道、帧数或尺寸。")
        return output, ("exact PNG saved; URL hint did not request lossy JPEG" if wants_jpeg else None)
    except ImageJobCancelled:
        raise
    except (OSError, ImageIntegrityError):
        # Recover the previously verified original, including alpha and
        # animation. Do not report a lossy/partial conversion as completed.
        return path, "conversion did not preserve image integrity; verified original preserved"
    finally:
        if process is not None and process.poll() is None:
            process.kill()
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                pass


def _archive_text(payload: dict[str, Any]) -> str:
    title = str(payload.get("title") or "Images").strip()
    lines = [title]
    author = str(payload.get("author") or "").strip()
    published = str(payload.get("publishedAt") or "").strip()
    source = str(payload.get("sourceUrl") or "").strip()
    description = str(payload.get("description") or "").strip()
    if author:
        lines.append(f"Author: {author}")
    if published:
        lines.append(f"Published: {published}")
    if source:
        lines.append(f"Source: {source}")
    if description:
        lines.extend(["", description])
    return "\n".join(lines).strip()


def _archive_markdown(payload: dict[str, Any], files: list[tuple[str, Path]]) -> str:
    title = str(payload.get("title") or "Images").strip()
    markdown = str(payload.get("markdownContent") or "").strip()
    if not markdown:
        description = str(payload.get("description") or "").strip()
        markdown = f"# {title}"
        if description:
            markdown += f"\n\n{description}"
        for _url, path in files:
            markdown += f"\n\n![]({path.name})"
    for original_url, path in files:
        markdown = markdown.replace(original_url, path.name)
    return markdown.strip() + "\n"


def _run_image_job(payload: dict[str, Any]) -> None:
    workspace: ImageWorkspace | None = None
    downloaded: list[tuple[str, Path]] = []
    total_bytes = 0
    conversion_notes: dict[str, int] = {}
    final_path = None
    terminal = {"status": "Download failed", "detail": "Image download failed"}

    try:
        _raise_if_cancelled()
        images = _dedupe_images(list(payload.get("images", [])))[:MAX_IMAGES_PER_JOB]
        title = _safe_filename(payload.get("title"), "images")
        archive_format = str(payload.get("archiveFormat") or "zip").strip().lower()
        if archive_format not in {"zip", "cbz"}:
            archive_format = "zip"
        package = bool(payload.get("package", False)) or archive_format == "cbz"
        referer = _origin_referer(payload.get("sourceUrl"))
        _raise_if_cancelled()
        if not images:
            raise ValueError("No image URLs were supplied")
        downloads = Path(_download_dir()).absolute()
        workspace = ImageWorkspace(downloads)
        _set_state(
            busy=True, progress=0, completed=0, total=len(images),
            status="Downloading images", detail="Downloading original images directly to this computer",
            lastPath=None,
        )

        for index, image_url in enumerate(images, start=1):
            _raise_if_cancelled()
            workspace.check()
            stem = f"{title}-{index}"
            path, _downloaded_size = _download_one(image_url, workspace.directory, stem, referer,
                                                   owner=workspace, limit=MAX_BATCH_BYTES-total_bytes)
            path, conversion_note = _convert_modern_image(path, image_url, workspace)
            if conversion_note:
                conversion_notes[conversion_note] = conversion_notes.get(conversion_note, 0) + 1
            _raise_if_cancelled()
            final_size = workspace.stamp(path)[3]
            if total_bytes + final_size > MAX_BATCH_BYTES:
                raise ValueError("Image batch exceeds the local safety limit")
            total_bytes += final_size
            if package:
                downloaded.append((image_url, path))
            else:
                destination = _unique_path(downloads, stem, path.suffix.lstrip("."))
                workspace.publish(path, destination, _IMAGE_JOB_CANCEL.is_set)
                final_path = destination
            _set_state(completed=index, progress=min(99, round(index * 100 / len(images))),
                       detail=f"Verified {index} of {len(images)} images" if package else f"Saved {index} of {len(images)} images",
                       lastPath=str(final_path) if final_path is not None else None)

        if package:
            _raise_if_cancelled()
            workspace.check()
            _ensure_free_space(downloads, total_bytes + ZIP_RESERVE_OVERHEAD_BYTES)
            # Create the complete ZIP/CBZ, including metadata, in the private
            # same-volume workspace. Never append to a public archive path.
            archive_path = workspace.directory / ("archive." + archive_format)
            from image_archive_policy import build_image_archive_metadata
            text = _archive_text(payload)
            markdown = _archive_markdown(payload, downloaded)
            metadata_payload = {**payload, "archiveFormat": archive_format,
                                "images": [url for url, _path in downloaded]}
            metadata = build_image_archive_metadata(metadata_payload, [path.name for _, path in downloaded])
            with workspace.create(archive_path.name) as handle:
                with zipfile.ZipFile(handle, "w", compression=zipfile.ZIP_STORED) as archive:
                    for _source, path in downloaded:
                        _raise_if_cancelled()
                        expected_sha, receipt_stamp = workspace.receipt(path)
                        digest = hashlib.sha256()
                        with workspace.read(path) as source, archive.open(path.name, "w",
                                force_zip64=receipt_stamp[3] >= zipfile.ZIP64_LIMIT) as member:
                            while True:
                                _raise_if_cancelled()
                                block = source.read(CHUNK_BYTES)
                                if not block:
                                    break
                                digest.update(block)
                                member.write(block)
                        if digest.hexdigest() != expected_sha:
                            raise MediaOutputError("图片在压缩包写入时发生变化。")
                    if text:
                        archive.writestr(f"{title}.txt", text.encode("utf-8"))
                    archive.writestr(f"{title}.md", markdown.encode("utf-8"))
                    archive.writestr("metadata.json", json.dumps(metadata, ensure_ascii=False, indent=2).encode("utf-8"))
            archive_stamp = workspace.stamp(archive_path)
            workspace.mark_verified(archive_path, _IMAGE_JOB_CANCEL.is_set, validated_stamp=archive_stamp)
            # Verify each actual member and its bytes while cancellation is
            # still possible. Only after this gate can an archive be public.
            with workspace.read(archive_path) as source, zipfile.ZipFile(source, "r") as archive:
                names = archive.namelist()
                expected_names = [path.name for _, path in downloaded]
                expected_names.extend(([f"{title}.txt"] if text else []) + [f"{title}.md", "metadata.json"])
                if names != expected_names or len(names) != len(set(names)):
                    raise ImageIntegrityError("图片包成员不完整或名称重复。")
                for _url, path in downloaded:
                    digest = hashlib.sha256()
                    with archive.open(path.name) as member:
                        while True:
                            _raise_if_cancelled()
                            block = member.read(CHUNK_BYTES)
                            if not block:
                                break
                            digest.update(block)
                    if digest.hexdigest() != workspace.receipt(path)[0]:
                        raise ImageIntegrityError("图片包成员字节核验失败。")
                if json.loads(archive.read("metadata.json").decode("utf-8")) != metadata:
                    raise ImageIntegrityError("图片包元数据核验失败。")
                if archive.read(f"{title}.md") != markdown.encode("utf-8") or (
                        text and archive.read(f"{title}.txt") != text.encode("utf-8")):
                    raise ImageIntegrityError("图片包文字核验失败。")
            # A losing publication retains the complete verified archive,
            # not a second copy of every verified input.
            for name in tuple(workspace.owned):
                if name != archive_path.name:
                    workspace.remove(workspace.directory / name)
            destination = _unique_path(downloads, title, archive_format)
            workspace.publish(archive_path, destination, _IMAGE_JOB_CANCEL.is_set)
            final_path = destination

        # Atomic output publication is the commit point. A cancellation
        # immediately after it cannot turn a verified completed file into a
        # false cancellation, and it never triggers a rollback of user files.
        conversion_summary = "".join(f"; {count} image(s): {note}" for note, count in conversion_notes.items())
        terminal = {"status": "Completed", "progress": 100, "detail": f"Saved to {final_path}{conversion_summary}",
                    "lastPath": str(final_path)}
    except ImageJobCancelled as exc:
        terminal = {"status": "Cancelled", "detail": str(exc)}
    except Exception as exc:  # noqa: BLE001
        terminal = {"status": "Cancelled" if _IMAGE_JOB_CANCEL.is_set() else "Download failed", "detail": str(exc)}
    finally:
        if workspace is not None and not workspace.cleanup():
            terminal["detail"] += workspace.recovery_note()
        with _IMAGE_CONTROL_LOCK:
            _set_state(busy=False, **terminal)
            _IMAGE_JOB_CANCEL.clear()
            _IMAGE_JOB_LOCK.release()


def start_image_download_job(payload: dict[str, Any]) -> tuple[bool, str]:
    images = payload.get("images")
    if not isinstance(images, list) or not images:
        return False, "At least one image URL is required"
    if len(images) > MAX_IMAGES_PER_JOB:
        return False, f"A maximum of {MAX_IMAGES_PER_JOB} images is allowed per job"
    with _IMAGE_CONTROL_LOCK:
        if not _IMAGE_JOB_LOCK.acquire(blocking=False):
            return False, "Galaxy Local Engine is already processing an image job"
        _IMAGE_JOB_CANCEL.clear()
        _set_state(busy=True, progress=0, completed=0, total=len(images), lastPath=None,
                   status="Preparing images", detail="Preparing the original-image download")
        try:
            thread = threading.Thread(target=_run_image_job, args=(dict(payload),),
                                      name="GalaxyImageDownload", daemon=True)
            thread.start()
        except Exception:
            _set_state(busy=False, status="Download failed", detail="Image worker could not start")
            _IMAGE_JOB_LOCK.release()
            raise
    return True, "Image download job accepted"


def cancel_image_download_job() -> tuple[bool, str]:
    with _IMAGE_CONTROL_LOCK:
        if not _IMAGE_JOB_LOCK.locked():
            return False, "No image download job is running"
        _IMAGE_JOB_CANCEL.set()
        gate = _IMAGE_HTTP_GATE
        _set_state(status="Cancelling", detail="Stopping the current image download job")
    if gate is not None:
        gate.abort()
    return True, "Image download cancellation requested"
