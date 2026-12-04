"""
TradingFirm — PocketTrading's home-screen icon (R17): a plain dark tile with "PT" in the board's blue, until the owner gives
another. Pure Python (zlib only), so the two PNGs in static/ are rebuilt the same from this file:
    python3 services/pocket/tools/make_icons.py
Ground #0F1216 (the board's), letters #7FB0FF (the board's blue). The letters are drawn on a 5 × 7 grid each.
"""

import struct
import zlib
from pathlib import Path

GROUND = (0x0F, 0x12, 0x16)
BLUE = (0x7F, 0xB0, 0xFF)
#: Each letter's filled cells on its 5 × 7 grid, as (column, row).
P = {(0, r) for r in range(7)} | {(c, 0) for c in range(4)} | {(c, 3) for c in range(4)} | {(4, 1), (4, 2)}
T = {(c, 0) for c in range(5)} | {(2, r) for r in range(7)}


def pixels(size: int) -> list[bytearray]:
    unit = size // 16
    width = (5 + 2 + 5) * unit
    left, top = (size - width) // 2, (size - 7 * unit) // 2
    rows = [bytearray(GROUND * size) for _ in range(size)]
    for offset, cells in ((0, P), (7, T)):
        for col, row in cells:
            for y in range(top + row * unit, top + (row + 1) * unit):
                for x in range(left + (offset + col) * unit, left + (offset + col + 1) * unit):
                    rows[y][3 * x:3 * x + 3] = bytes(BLUE)
    return rows


def png(size: int) -> bytes:
    raw = b"".join(b"\x00" + bytes(row) for row in pixels(size))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


if __name__ == "__main__":
    out = Path(__file__).resolve().parent.parent / "static"
    for size in (180, 512):
        (out / f"icon-{size}.png").write_bytes(png(size))
        print(f"wrote static/icon-{size}.png")
