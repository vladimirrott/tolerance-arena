# SPDX-License-Identifier: EUPL-1.2
"""Tiny valid-looking PNG and JPEG byte strings for the sketch intake tests (issue 24).

Only the header fields the intake reads are real. The pixel data is a stub, because the intake
never decodes an image: it forwards the bytes to the vision request and reads the size from the
header.
"""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
GATE = REPO / "docs" / "sketch-live-gate"
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _chunk(kind: bytes, payload: bytes) -> bytes:
    body = kind + payload
    return struct.pack(">I", len(payload)) + body + struct.pack(">I", zlib.crc32(body))


def png_bytes(width: int = 8, height: int = 8, *, padding: int = 0) -> bytes:
    """A PNG whose IHDR claims ``width`` by ``height``, with ``padding`` bytes after IEND."""
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        PNG_SIGNATURE
        + _chunk(b"IHDR", header)
        + _chunk(b"IDAT", zlib.compress(b"\x00"))
        + _chunk(b"IEND", b"")
        + b"\x00" * padding
    )


def jpeg_bytes(width: int = 8, height: int = 8, *, padding: int = 0) -> bytes:
    """A JPEG with a JFIF header and one baseline frame header, then ``padding`` bytes."""
    jfif = b"\xff\xe0" + struct.pack(">H", 16) + b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    frame = b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, height, width, 1) + b"\x01\x11\x00"
    return b"\xff\xd8" + jfif + frame + b"\xff\xd9" + b"\x00" * padding
