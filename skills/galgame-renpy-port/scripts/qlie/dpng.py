"""QLiE `DPNG` 分块图片容器 → PIL Image。

布局（实测；与 GARbro DpngFormat 一致）：
    "DPNG" + u32 版本(1) + u32 块数 + u32 画布宽 + u32 画布高
    块 × N：u32 x, u32 y, u32 w, u32 h, u32 size, 8 字节保留, size 字节标准 PNG（size=0 为空块）
每块是一条横向 PNG，按 (x, y) 贴回画布。
"""
from __future__ import annotations

import io
import struct

MAGIC = b"DPNG"


def is_dpng(data: bytes) -> bool:
    return data[:4] == MAGIC


def decode(data: bytes):
    from PIL import Image

    if not is_dpng(data):
        raise ValueError("not a DPNG")
    _ver, count, width, height = struct.unpack_from("<4I", data, 4)
    off = 20
    tiles = []
    for _ in range(count):
        x, y, w, h, size = struct.unpack_from("<5I", data, off)
        off += 28
        if size == 0:          # 空块（全透明区域，w=0）：立绘 / 表情里常见
            continue
        img = Image.open(io.BytesIO(data[off: off + size]))
        img.load()
        if img.size != (w, h):
            raise ValueError(f"tile size mismatch {img.size} vs {(w, h)}")
        tiles.append((x, y, img))
        off += size
    if off != len(data):
        raise ValueError(f"DPNG trailing bytes: {len(data) - off}")
    mode = "RGBA" if any(t.mode in ("RGBA", "LA", "P") and ("A" in t.mode or "transparency" in t.info)
                         for _, _, t in tiles) else "RGB"
    canvas = Image.new(mode, (width, height), (0, 0, 0, 0) if mode == "RGBA" else (0, 0, 0))
    for x, y, t in tiles:
        canvas.paste(t.convert(mode), (x, y))
    return canvas


def to_png_bytes(data: bytes) -> bytes:
    img = decode(data)
    ## 全不透明的 RGBA→ RGB：省空间，也避免近不透明边缘在 Ren'Py 里混出黑边
    if img.mode == "RGBA" and img.getchannel("A").getextrema()[0] == 255:
        img = img.convert("RGB")
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=False, compress_level=6)
    return buf.getvalue()
