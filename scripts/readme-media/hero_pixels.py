#!/usr/bin/env python3
# SPDX-License-Identifier: EUPL-1.2
"""Read pixels of a viewer frame without an imaging library.

    hero_pixels.py violation FRAME.png [NEUTRAL.png]

Counts the pixels of FRAME.png that have the violation colour of the viewer: the red of the
clearance shell, where green and blue are about equal and the red channel clearly leads. (The
orange obstacle has a blue channel well below its green one, so it does not count.) With a second
frame the first must hold at least four times as many and at least MIN_PIXELS, or the command exits
with status 1. It reads 8-bit RGB and RGBA PNGs that are not interlaced, which is what the
Playwright screenshot writes.
"""

from __future__ import annotations

import struct
import sys
import zlib
from pathlib import Path

MIN_PIXELS = 400
RED_LEAD = 40
GREEN_BLUE_SPREAD = 25


class PngError(ValueError):
    pass


def read_png(path: Path) -> tuple[int, int, list[bytes], int]:
    """Width, height, rows of raw channel bytes and the channel count (3 or 4)."""
    data = Path(path).read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise PngError(f"{path} is not a PNG")
    pos = 8
    header = b""
    idat = b""
    while pos < len(data):
        length, kind = struct.unpack(">I4s", data[pos : pos + 8])
        body = data[pos + 8 : pos + 8 + length]
        pos += 12 + length
        if kind == b"IHDR":
            header = body
        elif kind == b"IDAT":
            idat += body
    width, height, depth, color, _, _, interlace = struct.unpack(">IIBBBBB", header)
    if depth != 8 or color not in (2, 6) or interlace != 0:
        raise PngError(f"{path}: only 8-bit RGB or RGBA without interlacing is read")
    channels = 3 if color == 2 else 4
    stride = width * channels
    raw = zlib.decompress(idat)
    rows: list[bytes] = []
    previous = bytearray(stride)
    at = 0
    for _ in range(height):
        kind_byte = raw[at]
        line = bytearray(raw[at + 1 : at + 1 + stride])
        at += 1 + stride
        for i in range(stride):
            left = line[i - channels] if i >= channels else 0
            up = previous[i]
            corner = previous[i - channels] if i >= channels else 0
            if kind_byte == 1:
                line[i] = (line[i] + left) & 255
            elif kind_byte == 2:
                line[i] = (line[i] + up) & 255
            elif kind_byte == 3:
                line[i] = (line[i] + (left + up) // 2) & 255
            elif kind_byte == 4:
                estimate = left + up - corner
                distance = [abs(estimate - left), abs(estimate - up), abs(estimate - corner)]
                best = distance.index(min(distance))
                line[i] = (line[i] + (left, up, corner)[best]) & 255
            elif kind_byte != 0:
                raise PngError(f"{path}: unknown filter {kind_byte}")
        rows.append(bytes(line))
        previous = line
    return width, height, rows, channels


def count_violation(path: Path, region: tuple[int, int, int, int] | None = None) -> int:
    """Pixels with the violation colour inside region (x0, y0, x1, y1), default the whole frame."""
    width, height, rows, channels = read_png(path)
    x0, y0, x1, y1 = region or (0, 0, width, height)
    count = 0
    for y in range(max(y0, 0), min(y1, height)):
        row = rows[y]
        for x in range(max(x0, 0), min(x1, width)):
            r, g, b = row[x * channels], row[x * channels + 1], row[x * channels + 2]
            if r - max(g, b) >= RED_LEAD and abs(g - b) <= GREEN_BLUE_SPREAD:
                count += 1
    return count


def main(argv: list[str]) -> int:
    if len(argv) not in (3, 4) or argv[1] != "violation":
        print("usage: hero_pixels.py violation FRAME.png [NEUTRAL.png]", file=sys.stderr)
        return 2
    final = count_violation(Path(argv[2]))
    print(f"violation-coloured pixels in {Path(argv[2]).name}: {final}")
    if len(argv) == 4:
        neutral = count_violation(Path(argv[3]))
        print(f"violation-coloured pixels in {Path(argv[3]).name}: {neutral}")
        if final < MIN_PIXELS or final < 4 * max(neutral, 1):
            print("!! the last frame does not show the violation colour", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
