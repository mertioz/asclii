"""Icône Windows du lys carmin. Production au moment de la compilation, sans dépendance graphique."""

from __future__ import annotations

import math
import struct
import sys
import zlib
from pathlib import Path


def pixel(x, y, size):
    edge = math.hypot(max(0, abs(x) - 0.6), max(0, abs(y) - 0.6))
    if edge > 0.37:
        return (0, 0, 0, 0)
    r = math.hypot(x, y)
    if r < 0.088:
        return (255, 202, 189, 255)
    angle = math.atan2(y, x) + 0.24 - 0.41 * r
    petal = round(angle * 3 / math.pi)
    a = angle - petal * math.pi / 3
    u = (r * math.cos(a) - 0.1) / (0.77 - 0.126 * (petal % 2))
    if 0 < u < 1:
        v = (r * math.sin(a)) / (0.205 * math.sin(math.pi * u**1.25) ** 0.79)
        if abs(v) < 1:
            shine = 0.36 * (v < 0) + 0.27 * u + 0.19 * abs(v) + 0.13 * (1 - y)
            if size > 32 and abs(v + 0.10) < 0.06 and 0.15 < u < 0.83:
                shine = 1.06
            return (min(255, int(110 + 136 * shine)), int(5 + 65 * shine), int(35 + 60 * shine), 255)
    return (43, 16, 25, 255) if edge > 0.34 else (15, 8, 12, 255)


def chunk(name, data):
    return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))


def png(n):
    rows = bytearray()
    grid = 4 if n < 128 else 2
    for j in range(n):
        rows.append(0)
        for i in range(n):
            colors = [
                pixel((2 * i + (2 * a + 1) / grid) / n - 1, (2 * j + (2 * b + 1) / grid) / n - 1, n)
                for a in range(grid)
                for b in range(grid)
            ]
            rows.extend(sum(channel) // len(colors) for channel in zip(*colors, strict=True))
    header = struct.pack(">2I5B", n, n, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(rows, 9))
        + chunk(b"IEND", b"")
    )


def build(destination):
    sizes = [16, 24, 32, 48, 64, 128, 256]
    table = struct.pack("<3H", 0, 1, len(sizes))
    payload = bytearray()
    for size in sizes:
        image = png(size)
        table += struct.pack(
            "<4B2H2I", size % 256, size % 256, 0, 0, 1, 32, len(image), 6 + 16 * len(sizes) + len(payload)
        )
        payload.extend(image)
    destination.write_bytes(table + payload)


if __name__ == "__main__":
    build(Path(sys.argv[1]))
