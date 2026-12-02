# SPDX-License-Identifier: EUPL-1.2
"""The gap-versus-angle figure in the README is drawn from the analytic oracle, and the committed
files must equal what the generator draws now, so the picture cannot drift from the numbers."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def load():
    path = ROOT / "scripts" / "make_gap_plot.py"
    spec = importlib.util.spec_from_file_location("make_gap_plot", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["make_gap_plot"] = module
    spec.loader.exec_module(module)
    return module


def test_the_shifted_curve_dips_to_08_mm_at_45_degrees_and_the_nominal_one_to_2_mm():
    plot = load()
    assert plot.minimum_gap(-1.2) == pytest.approx((45.0, 0.8), abs=1e-9)
    assert plot.minimum_gap(0.0) == pytest.approx((45.0, 2.0), abs=1e-9)


def test_the_four_grid_angles_all_stay_above_8_mm_while_the_fifth_is_below_the_requirement():
    plot = load()
    sampled = [plot.gap(angle, -1.2) for angle in (0, 30, 60, 90)]
    assert min(sampled) == pytest.approx(8.04831268601, abs=1e-9)
    assert plot.gap(45, -1.2) < 1.5


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_the_figure_marks_four_misses_one_find_and_the_requirement_line(theme):
    svg = load().render(theme)
    assert svg.count('class="miss"') == 4
    assert svg.count('class="found"') == 1
    assert "requirement 1.5 mm" in svg
    assert "0.8 mm" in svg and "<title>" in svg and "<desc>" in svg


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_the_committed_figure_equals_the_generated_one(theme):
    committed = (ROOT / "assets" / f"gap-{theme}.svg").read_text()
    assert committed == load().render(theme), "run: .venv/bin/python scripts/make_gap_plot.py"
