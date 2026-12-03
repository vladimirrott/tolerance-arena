# SPDX-License-Identifier: EUPL-1.2
"""The demo build checker (issue 17): origins, data files and the 0.8 mm banner.

The demo is a static replay under /tolerance-arena/demo/. These tests drive the checker
on small synthetic builds, so each guard is shown to go red on its own bad input.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "check_demo.py"
LINK = "https://github.com/vladimirrott/tolerance-arena"


def load_module():
    spec = importlib.util.spec_from_file_location("check_demo", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def good_build(tmp_path: Path) -> Path:
    """A build the checker accepts: one page, one script that names one data file."""
    out = tmp_path / "demo"
    (out / "assets").mkdir(parents=True)
    (out / "recorded" / "pose").mkdir(parents=True)
    glb = b"glTF-bytes"
    (out / "recorded" / "pose" / "pin.glb").write_bytes(glb)
    manifest = {
        "pieces": [
            {"name": "pin", "file_name": "pin.glb", "sha256": hashlib.sha256(glb).hexdigest()}
        ]
    }
    (out / "recorded" / "pose" / "manifest.json").write_text(json.dumps(manifest))
    (out / "index.html").write_text(
        '<!doctype html><link rel="stylesheet" href="./assets/a.css">'
        '<script type="module" src="./assets/a.js"></script>'
        f'<a href="{LINK}/blob/main/docs/install.md">install</a>'
    )
    (out / "assets" / "a.css").write_text("body{color:red}")
    (out / "assets" / "a.js").write_text('fetch("recorded/pose/manifest.json");')
    return out


def test_a_good_build_has_no_problems(tmp_path):
    module = load_module()
    assert module.check_build(good_build(tmp_path)) == []


@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("index.html", '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=X">'),
        ("index.html", '<script src="https://cdn.example.com/x.js"></script>'),
        ("index.html", '<script src="//cdn.example.com/x.js"></script>'),
        ("index.html", f'<link rel="stylesheet" href="{LINK}/x.css">'),
        ("assets/a.css", '@import url("https://fonts.googleapis.com/css");'),
        ("assets/a.css", "@font-face{src:url(//fonts.gstatic.com/x.woff2)}"),
        ("assets/a.js", 'fetch("https://api.example.com/run");'),
        ("assets/a.js", 'new WebSocket("wss://example.com/ws");'),
    ],
)
def test_another_origin_is_refused(tmp_path, name, text):
    module = load_module()
    out = good_build(tmp_path)
    target = out / name
    target.write_text(target.read_text() + text)
    problems = module.check_build(out)
    assert any("origin" in p for p in problems), problems


def test_a_github_link_is_allowed_only_as_a_plain_anchor(tmp_path):
    module = load_module()
    out = good_build(tmp_path)
    assert module.find_origin_problems(f'<a href="{LINK}">x</a>', "index.html") == []
    assert module.find_origin_problems(f'<img src="{LINK}/x.png">', "index.html") != []
    assert (
        module.find_origin_problems(
            f'<a href="{LINK}/x" ping="https://t.example/">x</a>', "index.html"
        )
        != []
    )
    assert module.find_origin_problems('<a href="https://evil.example/">x</a>', "index.html") != []
    assert out.exists()


def test_a_missing_data_file_is_refused(tmp_path):
    module = load_module()
    out = good_build(tmp_path)
    (out / "assets" / "a.js").write_text(
        'fetch("recorded/pose/manifest.json");fetch("recorded/gone.json");'
    )
    problems = module.check_build(out)
    assert any("recorded/gone.json" in p and "missing" in p for p in problems), problems


def test_a_build_that_fetches_no_data_proves_nothing(tmp_path):
    module = load_module()
    out = good_build(tmp_path)
    (out / "assets" / "a.js").write_text("console.log(1);")
    problems = module.check_build(out)
    assert any("no data file" in p for p in problems), problems


def test_a_manifest_piece_that_is_missing_or_altered_is_refused(tmp_path):
    module = load_module()
    out = good_build(tmp_path)
    (out / "recorded" / "pose" / "pin.glb").write_bytes(b"altered")
    assert any("sha256" in p for p in module.check_build(out))
    (out / "recorded" / "pose" / "pin.glb").unlink()
    assert any("pin.glb" in p and "missing" in p for p in module.check_build(out))


def test_an_empty_or_absent_build_directory_is_refused(tmp_path):
    module = load_module()
    assert module.check_build(tmp_path / "nope") != []
    empty = tmp_path / "empty"
    empty.mkdir()
    assert module.check_build(empty) != []


def test_the_banner_text_must_be_in_the_page_bundle(tmp_path):
    module = load_module()
    out = good_build(tmp_path)
    problems = module.check_content(out)
    assert any("Recorded kernel output" in p for p in problems), problems
    (out / "assets" / "a.js").write_text(
        'x="Recorded kernel output. This page replays results; it does not run a live verify.";'
        'y="arena verify";w="docs/install.md"'
    )
    assert module.check_content(out) == []


def test_main_exit_codes(tmp_path):
    module = load_module()
    out = good_build(tmp_path)
    assert module.main(["--dist", str(out), "--no-content"]) == 0
    (out / "assets" / "a.js").write_text('fetch("https://x.example/");')
    assert module.main(["--dist", str(out), "--no-content"]) == 1
    assert module.main(["--dist", str(tmp_path / "absent")]) == 1


def test_the_build_must_carry_the_recorded_violation(tmp_path):
    module = load_module()
    out = good_build(tmp_path)
    problems = module.check_violation(out)
    assert any("verify" in p for p in problems), problems
    record = out / "recorded" / "verify-45-m1.2.json"
    good = {"requirement_verdict": "violated", "minimum_distance_mm": 0.7999999999999959}
    record.write_text(json.dumps(good))
    assert module.check_violation(out) == []
    for bad in (
        {"requirement_verdict": "satisfied", "minimum_distance_mm": 0.8},
        {"requirement_verdict": "violated", "minimum_distance_mm": 1.4},
    ):
        record.write_text(json.dumps(bad))
        assert module.check_violation(out) != [], bad
    record.write_text("not json")
    assert module.check_violation(out) != []


def test_the_repository_recording_is_the_0_8_mm_violation():
    module = load_module()
    build = ROOT / "web" / "public-demo"
    assert module.check_violation(build) == []
