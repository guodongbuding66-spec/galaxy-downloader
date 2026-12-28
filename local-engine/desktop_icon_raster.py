"""Small deterministic antialiased RGBA vector rasterizer for native shell icons.

No Pillow/plugin or platform font dependency: round line caps/joins are rendered
into 4x4 subpixel masks and emitted as standard PNG for Tk 8.6 PhotoImage.
"""
from __future__ import annotations
import math
import struct
import zlib
from typing import Iterable

Point = tuple[float, float]
Path = tuple[Point, ...]
SAMPLE = 4
ALL = SAMPLE * SAMPLE


def circle(cx: float, cy: float, rx: float, ry: float, start=0., end=360., steps=48) -> Path:
    return tuple((cx+rx*math.cos(math.radians(start+(end-start)*i/steps)),
                  cy+ry*math.sin(math.radians(start+(end-start)*i/steps))) for i in range(steps+1))


def vector_png(side: int, layers: Iterable[tuple[str, float, tuple[Path, ...]]], *, viewbox: float = 16., gap: int = 0) -> bytes:
    """Render distinct stroke layers preserving transparent/partial alpha edges."""
    if not 8 <= side <= 128 or not 0 <= gap <= 32 or viewbox <= 0:
        raise ValueError("invalid icon dimensions")
    width = side + gap
    pixels = [(0., 0., 0., 0.) for _ in range(width*side)]  # premultiplied RGBA
    scale = side / viewbox
    for color, stroke, paths in layers:
        rgb = tuple(int(color[i:i+2],16)/255 for i in (1,3,5))
        radius = stroke * scale / 2
        mask = [0]*(width*side)
        for points in paths:
            for a,b in zip(points,points[1:]):
                ax,ay,bx,by=(a[0]*scale,a[1]*scale,b[0]*scale,b[1]*scale)
                dx,dy=bx-ax,by-ay
                length=dx*dx+dy*dy
                for y in range(max(0,math.floor(min(ay,by)-radius)),min(side,math.ceil(max(ay,by)+radius))):
                    for x in range(max(0,math.floor(min(ax,bx)-radius)),min(side,math.ceil(max(ax,bx)+radius))):
                        pos=y*width+x
                        coverage=mask[pos]
                        if coverage == (1<<ALL)-1:continue
                        for j in range(SAMPLE):
                            py=y+(j+.5)/SAMPLE
                            for i in range(SAMPLE):
                                bit=1<<(j*SAMPLE+i)
                                if coverage & bit:continue
                                px=x+(i+.5)/SAMPLE
                                t=max(0.,min(1.,((px-ax)*dx+(py-ay)*dy)/length)) if length else 0.
                                if (px-ax-t*dx)**2+(py-ay-t*dy)**2<=radius*radius:coverage|=bit
                        mask[pos]=coverage
        for i,bits in enumerate(mask):
            if not bits:continue
            a=bits.bit_count()/ALL
            r,g,b,oa=pixels[i]
            pixels[i]=(rgb[0]*a+r*(1-a),rgb[1]*a+g*(1-a),rgb[2]*a+b*(1-a),a+oa*(1-a))
    raw=bytearray()
    for y in range(side):
        raw.append(0)
        for r,g,b,a in pixels[y*width:(y+1)*width]:
            raw.extend(round(255*v/a) if a else 0 for v in (r,g,b))
            raw.append(round(255*a))
    def chunk(kind: bytes,data: bytes)->bytes:
        return struct.pack(">I",len(data))+kind+data+struct.pack(">I",zlib.crc32(kind+data)&0xffffffff)
    return b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",width,side,8,6,0,0,0))+chunk(b"IDAT",zlib.compress(raw,6))+chunk(b"IEND",b"")


NAV_PATHS: dict[str, tuple[Path, ...]] = {
    "在线": (circle(8,8,6,6),circle(8,8,2.8,6),((2,8),(14,8))),
    "复制": (((6,1.5),(14,1.5),(14,10)),((2,5),(10,5),(10,14.5),(2,14.5),(2,5))),
    "设置": (((2,4),(14,4)),((2,8),(14,8)),((2,12),(14,12)),((5,2.5),(5,5.5)),((10,6.5),(10,9.5)),((6,10.5),(6,13.5))),
    "日志": (((3,1.5),(11.5,1.5),(14,4),(14,14.5),(3,14.5),(3,1.5)),((11.5,1.5),(11.5,4),(14,4)),((6,6.5),(11,6.5)),((6,9),(11,9)),((6,11.5),(10,11.5))),
    "磁盘": (((2,3),(14,3),(14,13),(2,13),(2,3)),((2,9),(14,9)),((4.5,11),(6,11))),
    "工具": (((2.5,2.5),(6.3,2.5),(6.3,6.3),(2.5,6.3),(2.5,2.5)),((9.7,2.5),(13.5,2.5),(13.5,6.3),(9.7,6.3),(9.7,2.5)),((2.5,9.7),(6.3,9.7),(6.3,13.5),(2.5,13.5),(2.5,9.7)),((9.7,9.7),(13.5,9.7),(13.5,13.5),(9.7,13.5),(9.7,9.7))),
    "去水印": (((2,10),(8,3),(14,8),(8,14),(5,14),(2,10)),((6,6),(11,11)),((8,14),(15,14))),
}


def nav_png(key: str, side: int, gap: int, color: str)->bytes:
    return vector_png(side,((color,1.45,NAV_PATHS.get(key,NAV_PATHS["工具"])),),gap=gap)


def brand_png(side: int, ink: str, accent: str)->bytes:
    # Preserve Galaxy's established G/download-arrow identity with smoother
    # curves at native scale, rather than creating a new logo at every DPI.
    return vector_png(side,(
        (ink,1.55,(circle(8,8,6,6,42,318),((9.2,8),(13.5,8)))),
        (accent,1.5,(((10.8,4),(10.8,10.2)),((8.6,8),(10.8,10.2),(13,8)),((8.8,12.6),(13.7,12.6)))),
    ))
