# SPDX-License-Identifier: EUPL-1.2
"""Per-clip GIF options of build.sh: `# colors`, `# fps`, `# width`, `# max-bytes`.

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
DEFAULTS = {
    "colors": "64",
    "fps": "12",
    "width": "960",
    "max-bytes": "3000000",
    "mp4-max-bytes": "0",
}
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
    (media / "demo.record.sh").write_text(
        f"#!/usr/bin/env bash\n# needs: ffmpeg\n{header}\nexit 1\n"
    )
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


def _clip_tree(tmp_path: Path, header: str, seconds: int = 2) -> Path:
    """A scratch tree whose clip records a still 320 by 240 video and the text it must show."""
    tree = _scratch_tree(tmp_path, header)
    script = tree / "scripts" / "readme-media" / "demo.record.sh"
    script.write_text(
        "#!/usr/bin/env bash\n"
        f"# length: {seconds}\n# needs: ffmpeg\n{header}\n"
        "set -euo pipefail\n"
        'echo anything > "$RM_TEXT"\n'
        "ffmpeg -v error -y -f lavfi "
        f"-i color=c=0x101418:s=320x240:r=15:d={seconds + 1} "
        '-pix_fmt yuv420p "$RM_MASTER"\n'
    )
    return tree


def _build(tree: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(tree / "scripts" / "readme-media" / "build.sh"), "--only", "demo"],
        cwd=tree,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def _probe(path: Path, *entries: str) -> list[str]:
    result = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-count_frames",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=" + ",".join(entries),
            "-of",
            "csv=p=0",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip().split(",")


needs_ffmpeg = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="needs ffmpeg and ffprobe",
)


@needs_ffmpeg
def test_the_options_shape_the_gif_width_and_frame_rate(tmp_path: Path) -> None:
    tree = _clip_tree(tmp_path, "# colors: 32\n# fps: 5\n# width: 100\n# max-bytes: 500000")
    result = _build(tree)
    assert result.returncode == 0, result.stdout + result.stderr
    gif = tree / "assets" / "media" / "demo.gif"
    width, frames = _probe(gif, "width", "nb_read_frames")
    assert int(width) == 100
    assert int(frames) == 10  # two seconds at five frames per second
    assert (tree / "assets" / "media" / "demo.png").is_file()


@needs_ffmpeg
def test_the_default_gif_keeps_twelve_frames_per_second_and_960_pixels_at_most(
    tmp_path: Path,
) -> None:
    tree = _clip_tree(tmp_path, "")
    result = _build(tree)
    assert result.returncode == 0, result.stdout + result.stderr
    width, frames = _probe(tree / "assets" / "media" / "demo.gif", "width", "nb_read_frames")
    assert int(width) == 320  # a picture narrower than the limit is not enlarged
    assert int(frames) == 24


@needs_ffmpeg
def test_the_build_refuses_a_gif_over_the_declared_byte_limit(tmp_path: Path) -> None:
    tree = _clip_tree(tmp_path, "# max-bytes: 1")
    result = _build(tree)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "over the 1 this clip allows" in result.stderr, result.stderr
    assert not (tree / "assets" / "media" / "demo.gif").exists()


@needs_ffmpeg
def test_a_clip_that_declares_an_mp4_limit_gets_an_mp4_within_it(tmp_path: Path) -> None:
    tree = _clip_tree(tmp_path, "# mp4-max-bytes: 200000")
    result = _build(tree)
    assert result.returncode == 0, result.stdout + result.stderr
    mp4 = tree / "assets" / "media" / "demo.mp4"
    assert 0 < mp4.stat().st_size <= 200000
    assert _probe(mp4, "codec_name", "pix_fmt")[:2] == ["h264", "yuv420p"]


@needs_ffmpeg
def test_a_clip_without_an_mp4_limit_gets_no_mp4_and_a_too_small_limit_is_refused(
    tmp_path: Path,
) -> None:
    plain = _clip_tree(tmp_path / "a", "")
    assert _build(plain).returncode == 0
    assert not (plain / "assets" / "media" / "demo.mp4").exists()
    tiny = _clip_tree(tmp_path / "b", "# mp4-max-bytes: 1")
    result = _build(tiny)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "over the 1 this clip allows" in result.stderr
    assert not (tiny / "assets" / "media" / "demo.mp4").exists()
