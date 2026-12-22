"""Small screen previews for the layout page (no image library needed)."""
from __future__ import annotations

import struct
import zlib

WIDTH = 320          # preview width per screen, in pixels
MAX_BYTES = 600_000  # previews larger than this are skipped; frames between devices are capped at 1 MiB


def thumb_size(w: int, h: int, max_w: int = WIDTH):
    tw = max(1, min(int(max_w), int(w)))
    return tw, max(1, round(h * tw / max(1, w)))


def png(width: int, height: int, rgb: bytes) -> bytes:
    """Encode 8-bit RGB pixels (row by row, no padding) as a PNG file."""
    stride = width * 3
    raw = b"".join(b"\x00" + rgb[y * stride:(y + 1) * stride] for y in range(height))

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


def bgra_to_rgb(bgra: bytes, pixels: int) -> bytes:
    rgb = bytearray(pixels * 3)
    rgb[0::3] = bgra[2::4]
    rgb[1::3] = bgra[1::4]
    rgb[2::3] = bgra[0::4]
    return bytes(rgb)
