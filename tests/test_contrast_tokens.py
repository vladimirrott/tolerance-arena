# SPDX-License-Identifier: EUPL-1.2
"""The token contrast script: WCAG math, both themes, and a failing exit on a weak pair."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "contrast_tokens.py"
TOKENS = ROOT / "web" / "src" / "theme" / "tokens.css"


def load_module():
    spec = importlib.util.spec_from_file_location("contrast_tokens", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_black_on_white_is_21_and_order_does_not_matter():
    module = load_module()
    assert module.contrast_ratio("#000000", "#ffffff") == 21.0
    assert module.contrast_ratio("#ffffff", "#000000") == 21.0


def test_a_mid_gray_matches_the_wcag_reference_value():
    module = load_module()
    assert abs(module.contrast_ratio("#777777", "#ffffff") - 4.478089453577214) < 1e-12


def test_the_parser_reads_dark_and_light_custom_properties():
    module = load_module()
    tokens = module.parse_tokens(
        ":root { --color-text: #112233; --color-background: #ffffff; }\n"
        ':root[data-theme="light"] { --color-text: #445566; }\n'
    )
    assert tokens["dark"]["--color-text"] == "#112233"
    assert tokens["light"]["--color-text"] == "#445566"
    assert tokens["light"]["--color-background"] == "#ffffff"


def test_every_declared_pair_passes_in_both_modes():
    module = load_module()
    results = module.check_tokens(TOKENS.read_text(encoding="utf-8"))
    assert results
    assert {result.mode for result in results} == {"dark", "light"}
    failures = [result for result in results if not result.passed]
    assert failures == []


def test_a_weakened_pair_is_reported_with_its_mode_and_ratio():
    module = load_module()
    weakened = TOKENS.read_text(encoding="utf-8").replace(
        "--color-text: #1b2128", "--color-text: #999999"
    )
    results = module.check_tokens(weakened)
    failures = [result for result in results if not result.passed]
    assert failures
    assert any(result.mode == "light" and "body text" in result.label for result in failures)
    assert all(result.ratio < result.required for result in failures)


def test_the_cli_names_both_modes_and_exits_non_zero_on_a_weak_token(tmp_path):
    module = load_module()
    weak = tmp_path / "tokens.css"
    weak.write_text(
        ":root { --color-text: #888888; --color-background: #ffffff; }\n",
        encoding="utf-8",
    )
    done = subprocess.run(
        [sys.executable, str(SCRIPT), "--tokens", str(weak)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 1
    assert "dark" in done.stdout
    assert "FAIL" in done.stdout
    assert module.main(["--tokens", str(TOKENS)]) == 0


def test_the_guide_and_the_small_status_words_are_covered():
    module = load_module()
    labels = {pair.label for pair in module.PAIRS}
    assert {
        "body text on the guide background",
        "muted text on the guide background",
        "caution text on surface",
        "clear text on surface",
        "violation text on surface",
        "gap text on surface",
    } <= labels


def test_a_dark_guide_background_that_hides_the_text_is_reported():
    module = load_module()
    weakened = TOKENS.read_text(encoding="utf-8").replace(
        "--color-guide-bg: #edf3f8", "--color-guide-bg: #6b7f90"
    )
    failures = [result for result in module.check_tokens(weakened) if not result.passed]
    assert any(result.mode == "light" and "guide background" in result.label for result in failures)
