"""Streaming PNG/APNG framing and frame receipts for original-image jobs.

Pillow can display the default PNG image after malformed APNG controls.
That useful viewer fallback cannot prove a complete original animation.
Independently enforce the W3C PNG Third Edition (4.9.2, 5.6, 11.3.6)
frame relationship and every chunk CRC before actual pixel decoding.
"""
from __future__ import annotations

from typing import Callable, BinaryIO
import struct
import zlib


PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
CRC_BLOCK_BYTES = 512 * 1024
_FIXED_LENGTHS = {b"IHDR": 13, b"acTL": 8, b"fcTL": 26, b"IEND": 0}


class PngIntegrityError(ValueError):
    pass


def verify_png_frames(
    source: BinaryIO, size: int, *,
    max_frames: int, max_pixels: int, max_total_pixels: int,
    check_cancelled: Callable[[], None],
) -> int:
    """Return expected complete decoded canvas count, including a default.

    Chunk payload/CRC checking uses fixed-size reads, no decompression,
    no frame list, and no allocation proportional to untrusted lengths
    or frame declarations. The caller must still actually decode every
    frame and compare the returned count.
    """
    def fail(detail: str):
        raise PngIntegrityError(f"PNG/APNG 图片结构无法确认：{detail}")

    def read_exact(length: int) -> bytes:
        if length < 0 or source.tell() + length > size:
            fail("图片块被截断。")
        value = source.read(length)
        if len(value) != length:
            fail("图片块被截断。")
        return value

    source.seek(0)
    if read_exact(8) != PNG_SIGNATURE:
        fail("文件头无效。")
    width = height = 0
    seen_header = seen_palette = seen_idat = idat_closed = False
    idat_bytes = 0
    declared: int | None = None
    frame_count = sequence = 0
    # None: static/default image without frame control. IDAT: default
    # canvas participates as animation frame 0. fdAT: separate frame.
    frame_kind: bytes | None = None
    first_is_default = False
    frame_data_bytes = 0
    frame_chunks = 0

    def finish_frame():
        if frame_kind is not None and (frame_chunks < 1 or frame_data_bytes <= 0):
            fail("动画帧缺少图像数据。")

    def sequence_number(prefix: bytes):
        nonlocal sequence
        value = struct.unpack_from(">I", prefix)[0]
        if value != sequence or value > 0x7FFF_FFFF:
            fail("动画帧控制和数据序号不连续。")
        sequence += 1

    while True:
        check_cancelled()
        length, kind = struct.unpack(">I4s", read_exact(8))
        if length > 0x7FFF_FFFF or source.tell() + length + 4 > size:
            fail("图片块长度无效或被截断。")
        if any(not (65 <= c <= 90 or 97 <= c <= 122) for c in kind):
            fail("图片块类型无效。")
        if not seen_header and kind != b"IHDR":
            fail("IHDR 不在文件开头。")
        if kind[0] < 97 and kind not in {b"IHDR", b"PLTE", b"IDAT", b"IEND"}:
            fail("包含未知关键图片块。")
        if seen_idat and kind != b"IDAT":
            idat_closed = True

        # Read only the fixed-size fields necessary for validation; CRC
        # covers the entire payload of every chunk, including IEND.
        if kind in _FIXED_LENGTHS and length != _FIXED_LENGTHS[kind]:
            fail("图片控制块长度无效。")
        if kind == b"fdAT" and length < 4:
            fail("动画数据块缺少序号。")
        prefix_len = _FIXED_LENGTHS.get(kind, 4 if kind == b"fdAT" else 0)
        prefix = read_exact(prefix_len)
        crc = zlib.crc32(prefix, zlib.crc32(kind))
        remaining = length - prefix_len
        while remaining:
            check_cancelled()
            block = read_exact(min(remaining, CRC_BLOCK_BYTES))
            crc = zlib.crc32(block, crc)
            remaining -= len(block)
        if struct.unpack(">I", read_exact(4))[0] != crc:
            fail("图片块 CRC 校验失败。")

        if kind == b"IHDR":
            if seen_header:
                fail("IHDR 重复。")
            seen_header = True
            width, height = struct.unpack_from(">II", prefix)
            if not width or not height or width * height > max_pixels:
                fail("图片尺寸超出安全核验上限。")
        elif kind == b"PLTE":
            if seen_palette or seen_idat or length < 3 or length > 768 or length % 3:
                fail("图片调色板位置或长度无效。")
            seen_palette = True
        elif kind == b"acTL":
            if declared is not None or seen_idat:
                fail("动画控制块重复或位于图片数据之后。")
            declared, plays = struct.unpack(">II", prefix)
            if not 1 <= declared <= max_frames or plays > 0x7FFF_FFFF:
                fail("动画声明帧数或循环次数无效。")
            if frame_count > declared:
                fail("动画声明帧数少于实际帧。")
            if width * height * declared > max_total_pixels:
                fail("动画累计解码像素超出安全核验上限。")
        elif kind == b"fcTL":
            # acTL and the first fcTL may occur in either order before
            # IDAT; require acTL by end and prior to the first IDAT.
            sequence_number(prefix)
            finish_frame()
            frame_count += 1
            if frame_count > max_frames or (declared is not None and frame_count > declared):
                fail("动画实际帧数超过声明或安全核验上限。")
            fw, fh, x, y = struct.unpack_from(">IIII", prefix, 4)
            if (not fw or not fh or x + fw > width or y + fh > height
                    or prefix[24] > 2 or prefix[25] > 1):
                fail("动画帧尺寸、位置或合成参数无效。")
            if not seen_idat:
                if frame_count != 1 or (fw, fh, x, y) != (width, height, 0, 0):
                    fail("使用默认图片数据的动画首帧必须等于完整画布。")
                first_is_default = True
                frame_kind = b"IDAT"
            else:
                frame_kind = b"fdAT"
            frame_chunks = frame_data_bytes = 0
        elif kind == b"IDAT":
            if idat_closed or frame_kind == b"fdAT":
                fail("默认图片数据块不连续。")
            if frame_count and declared is None:
                fail("动画缺少在图片数据之前的控制块。")
            if not seen_idat and declared is not None:
                count_with_default = declared + (0 if first_is_default else 1)
                if count_with_default > max_frames or width * height * count_with_default > max_total_pixels:
                    fail("含独立默认图的帧数或累计解码像素超出安全核验上限。")
            seen_idat = True
            idat_bytes += length
            if frame_kind == b"IDAT":
                frame_chunks += 1
                frame_data_bytes += length
        elif kind == b"fdAT":
            if not seen_idat or declared is None or frame_kind != b"fdAT":
                fail("动画数据没有相应的帧控制或默认图片。")
            sequence_number(prefix)
            frame_chunks += 1
            # Spec permits individual fdAT chunks with only the sequence;
            # the aggregate compressed datastream must not be empty.
            frame_data_bytes += length - 4
        elif kind == b"IEND":
            if source.tell() != size or not seen_idat or idat_bytes <= 0:
                fail("图片结束位置或默认图片数据不完整。")
            finish_frame()
            if declared is None:
                if frame_count or sequence:
                    fail("动画块缺少动画声明。")
                decoded_count = 1
            else:
                if frame_count != declared:
                    fail("动画声明帧数与实际帧控制数不一致。")
                decoded_count = declared + (0 if first_is_default else 1)
            if (decoded_count > max_frames
                    or width * height * decoded_count > max_total_pixels):
                fail("动画帧数或累计解码像素超出安全核验上限。")
            source.seek(0)
            return decoded_count
