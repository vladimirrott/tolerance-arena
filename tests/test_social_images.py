# SPDX-License-Identifier: EUPL-1.2
"""The social preview and the Devpost thumbnail come from one frame of the viewer capture.

`scripts/readme-media/social.sh` regenerates `assets/social-preview.png` (1280 by 640) and
`assets/devpost-thumbnail.png` (1500 by 1000) with the frame recorder of the hero clip. These tests
check the sizes of the committed images and the script itself; the script runs in the hero build
check by hand because it needs a browser.
"""

from __future__ import annotations

import struct
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "readme-media" / "social.sh"
SIZES = {"social-preview.png": (1280, 640), "devpost-thumbnail.png": (1500, 1000)}


def _png_size(path: Path) -> tuple[int, int]:
    head = path.read_bytes()[:24]
    assert head[:8] == b"\x89PNG\r\n\x1a\n" and head[12:16] == b"IHDR", f"{path.name} is not a PNG"
    return struct.unpack(">II", head[16:24])


@pytest.mark.parametrize("name", sorted(SIZES))
def test_the_committed_image_has_its_size(name: str) -> None:
    assert _png_size(ROOT / "assets" / name) == SIZES[name]


def test_the_script_exists_and_has_valid_syntax() -> None:
    assert SCRIPT.is_file()
    check = subprocess.run(["bash", "-n", str(SCRIPT)], capture_output=True, text=True, check=False)
    assert check.returncode == 0, check.stderr


def test_the_script_names_both_images_and_the_sizes_it_captures() -> None:
    text = SCRIPT.read_text(encoding="utf-8")
    for name, (width, height) in SIZES.items():
        assert name in text
        assert f"{width}x{height}" in text
    assert "hero-frames.cjs" in text


def test_the_script_refuses_an_unknown_argument() -> None:
    result = subprocess.run(
        ["bash", str(SCRIPT), "--nope"], capture_output=True, text=True, check=False
    )
    assert result.returncode == 2
    assert "unknown argument" in result.stderr
