# SPDX-License-Identifier: EUPL-1.2
"""Per-clip GIF options of scripts/readme-media/build.sh: `# colors`, `# fps`, `# width`, `# max-bytes`.

The option reader is `options.sh FILE KEY`. It prints the declared value or the default (the value
the clips used before the options existed) and refuses a value outside its range. The last tests run
the whole build on a scratch tree to show it reads the options before it records anything.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
OPTIONS = ROOT / "scripts" / "readme-media" / "options.sh"
DEFAULTS = {"colors": "64", "fps": "12", "width": "960", "max-bytes": "3000000", "mp4-max-bytes": "0"}
VALID = {"colors": 192, "fps": 15, "width": 960, "max-bytes": 9_000_000, "mp4-max-bytes": 6_000_000}
LIMITS = {
    "colors": (2, 256),
    "fps": (1, 15),
    "width": (1, 1600),
    "max-bytes": (1, 9_000_000),
    "mp4-max-bytes": (0, 6_000_000),
}


def _read(clip: Path, key: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(OPTIONS), str(clip), key],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize("key", sorted(DEFAULTS))
def test_an_undeclared_option_has_the_old_default(tmp_path: Path, key: str) -> None:
    clip = tmp_path / "clip.record.sh"
    clip.write_text("# length: 5\n")
    result = _read(clip, key)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == DEFAULTS[key]


@pytest.mark.parametrize("key", sorted(VALID))
def test_a_declared_option_is_read(tmp_path: Path, key: str) -> None:
    clip = tmp_path / "clip.record.sh"
    clip.write_text(f"# length: 5\n# {key}: {VALID[key]}\n")
    result = _read(clip, key)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == str(VALID[key])


@pytest.mark.parametrize("key", sorted(LIMITS))
def test_the_edge_values_are_accepted(tmp_path: Path, key: str) -> None:
    low, high = LIMITS[key]
    for value in (low, high):
        clip = tmp_path / f"{key}-{value}.record.sh"
        clip.write_text(f"# {key}: {value}\n")
        result = _read(clip, key)
        assert result.returncode == 0, (key, value, result.stderr)
        assert result.stdout.strip() == str(value)


@pytest.mark.parametrize("key", sorted(LIMITS))
@pytest.mark.parametrize("side", ["below", "above"])
def test_a_value_out_of_range_is_refused(tmp_path: Path, key: str, side: str) -> None:
    low, high = LIMITS[key]
    value = low - 1 if side == "below" else high + 1
    clip = tmp_path / "clip.record.sh"
    clip.write_text(f"# {key}: {value}\n")
    result = _read(clip, key)
    assert result.returncode != 0, (key, value)
    assert f"invalid {key}: {value}" in result.stderr
    assert result.stdout == ""


@pytest.mark.parametrize("key", sorted(LIMITS))
@pytest.mark.parametrize("text", ["abc", "12.5", "-3", "0x10", "99999999999999999999"])
def test_a_value_that_is_not_a_whole_number_is_refused(tmp_path: Path, key: str, text: str) -> None:
    clip = tmp_path / "clip.record.sh"
    clip.write_text(f"# {key}: {text}\n")
    assert _read(clip, key).returncode != 0, (key, text)


def test_an_unknown_option_is_refused(tmp_path: Path) -> None:
    clip = tmp_path / "clip.record.sh"
    clip.write_text("# length: 5\n")
    result = _read(clip, "gamma")
    assert result.returncode != 0
    assert "unknown clip option" in result.stderr


def _scratch_tree(tmp_path: Path, header: str) -> Path:
    """A copy of the build with one clip whose header is `header`, and a stub arena."""
    tree = tmp_path / "tree"
    media = tree / "scripts" / "readme-media"
    media.mkdir(parents=True)
    for name in ("build.sh", "options.sh", "flashes.awk"):
        shutil.copy2(ROOT / "scripts" / "readme-media" / name, media / name)
    (media / "demo.record.sh").write_text(f"#!/usr/bin/env bash\n# needs: ffmpeg\n{header}\nexit 1\n")
    (media / "demo.expect").write_text("anything\n")
    bin_dir = tree / ".venv" / "bin"
    bin_dir.mkdir(parents=True)
    arena = bin_dir / "arena"
    arena.write_text("#!/bin/sh\nexit 0\n")
    arena.chmod(0o755)
    return tree


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="the build looks for ffmpeg first")
@pytest.mark.parametrize("key", sorted(LIMITS))
def test_the_build_refuses_a_bad_option_before_it_records(tmp_path: Path, key: str) -> None:
    bad = LIMITS[key][1] + 1
    tree = _scratch_tree(tmp_path, f"# length: 5\n# {key}: {bad}")
    result = subprocess.run(
        ["bash", str(tree / "scripts" / "readme-media" / "build.sh"), "--only", "demo"],
        cwd=tree,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 1, (result.stdout, result.stderr)
    assert f"invalid {key}: {bad}" in result.stderr, result.stderr
    assert "record.sh failed" not in result.stderr, "the build recorded before it read the option"
