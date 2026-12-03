# SPDX-License-Identifier: EUPL-1.2
"""The design-rule scan: each refused pattern bites, the limits stay allowed."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "check_design.py"


def load_module():
    spec = importlib.util.spec_from_file_location("check_design", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def rules_for(module, text: str) -> set[str]:
    return {finding.rule for finding in module.scan_text(text, "sample.css")}


def test_the_repository_web_tree_passes():
    module = load_module()
    assert module.main(["--web-dir", str(ROOT / "web")]) == 0


def test_each_refused_pattern_is_reported():
    module = load_module()
    samples = {
        "gradient": ".x { background: linear-gradient(90deg, red, blue); }",
        "backdrop-filter": ".x { backdrop-filter: blur(4px); }",
        "side-border": ".x { border-left: 2px solid var(--color-border); }",
        "panel-radius": ".x { border-radius: 16px; }",
        "inter-font": ".x { font-family: Inter, sans-serif; }",
    }
    for rule, text in samples.items():
        assert rule in rules_for(module, text), rule
    assert "gradient" in rules_for(module, ".x { background: radial-gradient(red, blue); }")
    assert "side-border" in rules_for(module, ".x { border-inline-end-width: 3px; }")
    assert "inter-font" in rules_for(module, "const theme = { fontFamilyBase: '\"Inter\"' };")
    assert "inter-font" in rules_for(module, '@import "@fontsource/inter/400.css";')


def test_the_limits_and_the_plex_stack_stay_allowed():
    module = load_module()
    allowed = """
    .panel {
      border-left: 1px solid var(--color-border);
      border-right: 1px solid var(--color-border);
      border-radius: 12px;
      font-family: "IBM Plex Sans", "Helvetica Neue", Arial, sans-serif;
      background: var(--color-surface);
    }
    .round { border-radius: 50%; }
    """
    assert rules_for(module, allowed) == set()


def test_a_scratch_tree_with_one_planted_violation_exits_non_zero(tmp_path):
    module = load_module()
    planted = tmp_path / "web" / "src" / "styles" / "planted.css"
    planted.parent.mkdir(parents=True)
    planted.write_text(".x { border-left: 4px solid; }\n", encoding="utf-8")
    done = subprocess.run(
        [sys.executable, str(SCRIPT), "--web-dir", str(tmp_path / "web")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 1
    assert "side-border" in done.stdout
    assert "planted.css" in done.stdout
    assert module.main(["--web-dir", str(tmp_path / "web")]) == 1


def test_a_clean_scratch_tree_exits_zero(tmp_path):
    module = load_module()
    source = tmp_path / "web" / "src"
    source.mkdir(parents=True)
    (source / "clean.css").write_text(".x { color: var(--color-text); }\n", encoding="utf-8")
    assert module.main(["--web-dir", str(tmp_path / "web")]) == 0


def test_a_built_demo_folder_is_not_scanned(tmp_path):
    module = load_module()
    web = tmp_path / "web"
    (web / "src").mkdir(parents=True)
    (web / "src" / "ok.css").write_text("body { color: red; }\n")
    built = web / "dist-demo" / "assets"
    built.mkdir(parents=True)
    (built / "vendor.css").write_text("a { background: linear-gradient(red, blue); }\n")
    assert module.main(["--web-dir", str(web)]) == 0
    (web / "src" / "bad.css").write_text("a { background: linear-gradient(red, blue); }\n")
    assert module.main(["--web-dir", str(web)]) == 1


@pytest.mark.parametrize("parent", [".cache", "dist", "node_modules"])
def test_a_web_dir_below_a_skipped_name_is_still_scanned(tmp_path, parent):
    module = load_module()
    web = tmp_path / parent / "web"
    (web / "src").mkdir(parents=True)
    (web / "src" / "bad.css").write_text(".x { border-left: 4px solid; }\n", encoding="utf-8")
    assert module.main(["--web-dir", str(web)]) == 1
