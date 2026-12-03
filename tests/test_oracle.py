# SPDX-License-Identifier: EUPL-1.2
"""The analytic oracle for rotating_pin_v1. No CAD kernel is involved (CV-03, CV-05)."""

from __future__ import annotations

import ast
import math
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from tolerance_arena.oracle import reference_clearance_mm

ORACLE_SOURCE = Path(__file__).resolve().parents[1] / "src" / "tolerance_arena" / "oracle.py"


def test_nominal_pose_gap_is_2_mm():
    # q = 45 deg puts both centres on the same ray: 46 - 40 - (2 + 2) = 2 mm.
    assert reference_clearance_mm(45.0, 0.0) == pytest.approx(2.0, abs=1e-12)


def test_adverse_pose_gap_is_0_8_mm():
    # delta = -1.2 mm: 44.8 - 40 - 4 = 0.8 mm.
    assert reference_clearance_mm(45.0, -1.2) == pytest.approx(0.8, abs=1e-12)


def test_design_radius_is_a_parameter():
    # Spec section 6.5: radius 46.8 mm at the adverse pose gives 46.8 - 1.2 - 40 - 4 = 1.6 mm.
    assert reference_clearance_mm(45.0, -1.2, 46.8) == pytest.approx(1.6, abs=1e-12)


def test_gap_at_exact_1_5_mm_threshold():
    # delta = -0.5 mm: 45.5 - 40 - 4 = 1.5 mm. The decision band is tested against this pose.
    assert reference_clearance_mm(45.0, -0.5) == pytest.approx(1.5, abs=1e-12)


def test_coarse_grid_misses_the_violation():
    # Worked by hand for delta = -1.2: centre separation at q = 30 and 60 deg is about 12.05 mm,
    # so the gap is about 8.05 mm, and q = 0 and 90 deg are larger. No coarse point is near 1.5.
    gaps = [reference_clearance_mm(q, -1.2) for q in (0, 30, 60, 90)]
    assert min(gaps) == pytest.approx(8.048, abs=2e-3)
    assert all(gap > 1.5 for gap in gaps)


def test_whole_domain_stays_above_0_8_mm_and_reaches_it_at_45_deg():
    # Triangle inequality: centre separation >= r - 40, so gap >= r - 44 = 0.8 mm for r = 44.8.
    gaps = {
        (q / 2, d / 10): reference_clearance_mm(q / 2, d / 10)
        for q in range(0, 181)
        for d in (-12, -6, 0, 6, 12)
    }
    assert min(gaps.values()) >= 0.8 - 1e-9
    assert min(gaps, key=lambda pose: gaps[pose]) == (45.0, -1.2)


@settings(max_examples=200, deadline=None)
@given(
    q_deg=st.floats(0.0, 90.0),
    first=st.floats(-1.2, 1.2),
    second=st.floats(-1.2, 1.2),
)
def test_property_the_gap_never_shrinks_when_the_obstacle_moves_outward(q_deg, first, second):
    """Property 7: at a fixed angle the centre distance grows with the offset (1e-9 mm slack)."""
    inner, outer = sorted((first, second))
    inner_gap = reference_clearance_mm(q_deg, inner)
    outer_gap = reference_clearance_mm(q_deg, outer)
    # Two offsets 5e-15 mm apart can differ by one ulp in the other direction.
    assert inner_gap <= outer_gap or math.isclose(inner_gap, outer_gap, rel_tol=0.0, abs_tol=1e-12)


@pytest.mark.parametrize(
    "q_deg, delta_mm, radius_mm",
    [
        (-0.001, 0.0, 46.0),
        (90.001, 0.0, 46.0),
        (45.0, -1.2001, 46.0),
        (45.0, 1.2001, 46.0),
        (45.0, 0.0, 45.999),
        (45.0, 0.0, 47.001),
    ],
)
def test_out_of_bounds_scenarios_are_rejected(q_deg, delta_mm, radius_mm):
    with pytest.raises(ValueError):
        reference_clearance_mm(q_deg, delta_mm, radius_mm)


@pytest.mark.parametrize(
    "bad",
    [math.nan, math.inf, -math.inf, True, False, "45", None, [45.0]],
)
def test_non_numeric_and_non_finite_values_are_rejected_in_every_position(bad):
    with pytest.raises(ValueError):
        reference_clearance_mm(bad, 0.0)
    with pytest.raises(ValueError):
        reference_clearance_mm(45.0, bad)
    with pytest.raises(ValueError):
        reference_clearance_mm(45.0, 0.0, bad)


def test_integers_are_accepted_as_numbers():
    assert reference_clearance_mm(45, 0) == pytest.approx(2.0, abs=1e-12)


def test_oracle_imports_no_geometry_code():
    tree = ast.parse(ORACLE_SOURCE.read_text(encoding="utf-8"))
    imported = {
        alias.name.split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    } | {
        node.module.split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module and node.level == 0
    }
    assert imported <= {"math", "__future__"}, f"oracle must stay independent, imports {imported}"


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
def test_non_finite_values_are_named_as_such(bad):
    with pytest.raises(ValueError, match="non-finite"):
        reference_clearance_mm(bad, 0.0)
