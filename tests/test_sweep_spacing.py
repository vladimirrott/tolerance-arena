# SPDX-License-Identifier: EUPL-1.2
"""A sampled sweep states its grid, its adjacent spacing and its grid-only scope (MV-05)."""

from __future__ import annotations

import json

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from kernel_stubs import measurement, perfect_kernel

from tolerance_arena import cli, verify
from tolerance_arena.bindings import Variation
from tolerance_arena.oracle import reference_clearance_mm


def test_sweep_reports_the_grid_and_the_adjacent_spacing():
    result = verify.sweep([0.0, 30.0, 60.0, 90.0], [-1.2, 0.0], perfect_kernel)
    assert result.angles_deg == (0.0, 30.0, 60.0, 90.0)
    assert result.offsets_mm == (-1.2, 0.0)
    assert result.angle_spacing_deg == (30.0, 30.0, 30.0)
    assert result.offset_spacing_mm == (1.2,)
    assert result.points_evaluated == 8
    assert "angle spacing 30, 30, 30 deg" in result.scope_statement
    assert "offset spacing 1.2 mm" in result.scope_statement
    assert "only" in result.scope_statement.lower()
    assert "between grid points" in result.scope_statement


def test_a_single_angle_or_offset_has_no_adjacent_spacing():
    result = verify.sweep([45.0], [-1.2], perfect_kernel)
    assert result.angle_spacing_deg == ()
    assert result.offset_spacing_mm == ()
    assert "single angle" in result.scope_statement
    assert "single offset" in result.scope_statement


def test_non_uniform_grids_state_every_adjacent_spacing():
    result = verify.sweep([0.0, 30.0, 45.0, 90.0], [-1.2, 0.5, 1.2], perfect_kernel)
    assert result.angle_spacing_deg == (30.0, 15.0, 45.0)
    assert result.offset_spacing_mm == (1.7, 0.7)
    assert "30, 15, 45 deg" in result.scope_statement
    assert "1.7, 0.7 mm" in result.scope_statement


def test_sweep_json_carries_the_spacing_and_the_grid(capsys):
    code = cli.main(
        ["sweep", "--angles-deg", "0,30,60,90", "--offsets-mm=-1.2", "--json"],
        measure=perfect_kernel,
    )
    document = json.loads(capsys.readouterr().out)
    assert code == 0
    assert document["angles_deg"] == [0.0, 30.0, 60.0, 90.0]
    assert document["offsets_mm"] == [-1.2]
    assert document["angle_spacing_deg"] == [30.0, 30.0, 30.0]
    assert document["offset_spacing_mm"] == []
    assert document["variation"] == {
        "coating_mm": 0.0,
        "orbit_growth_mm": 0.0,
        "angular_play_deg": 0.0,
    }


def test_the_coarse_grid_misses_and_the_grid_with_45_degrees_finds_the_failure():
    coarse = verify.sweep([0.0, 30.0, 60.0, 90.0], [-1.2], perfect_kernel)
    assert coarse.campaign_conclusion == "no_failure_found"
    assert coarse.minimum_measured_distance_mm == pytest.approx(8.0483, abs=2e-3)
    fine = verify.sweep([0.0, 15.0, 30.0, 45.0, 60.0, 75.0, 90.0], [-1.2], perfect_kernel)
    assert fine.campaign_conclusion == "failure_found"
    assert fine.minimum_measured_distance_mm == pytest.approx(0.8, abs=1e-12)


def test_variation_is_recorded_on_the_sweep_and_changes_the_measured_gap():
    variation = Variation(coating_mm=0.1)

    def measure(scenario):
        return measurement(
            reference_clearance_mm(
                scenario.angle_deg, scenario.offset_mm, coating_mm=variation.coating_mm
            )
        )

    base = verify.sweep([45.0], [0.0], perfect_kernel)
    coated = verify.sweep([45.0], [0.0], measure, variation=variation)
    assert coated.variation == variation
    assert coated.results[0].variation == variation
    assert base.minimum_measured_distance_mm - coated.minimum_measured_distance_mm == pytest.approx(
        0.2, abs=1e-12
    )


@settings(max_examples=100, deadline=None)
@given(
    angles=st.lists(st.floats(0.0, 90.0), min_size=1, max_size=3, unique=True),
    offsets=st.lists(st.floats(-1.2, 1.2), min_size=1, max_size=2, unique=True),
    extra_angles=st.lists(st.floats(0.0, 90.0), max_size=2),
    extra_offsets=st.lists(st.floats(-1.2, 1.2), max_size=2),
)
def test_property_adding_grid_points_never_removes_a_failure(
    angles, offsets, extra_angles, extra_offsets
):
    small = verify.sweep(angles, offsets, perfect_kernel)
    large = verify.sweep(
        sorted(set(angles) | set(extra_angles)),
        sorted(set(offsets) | set(extra_offsets)),
        perfect_kernel,
    )
    if small.campaign_conclusion == "failure_found":
        assert large.campaign_conclusion == "failure_found"


def test_a_spacing_that_is_not_the_grid_spacing_is_refused():
    result = verify.sweep([0.0, 30.0, 60.0], [-1.2, 0.0], perfect_kernel)
    document = result.model_dump(mode="json")
    with pytest.raises(ValueError):
        verify.SweepResult.model_validate(document | {"angle_spacing_deg": [30.0]})
    with pytest.raises(ValueError):
        verify.SweepResult.model_validate(document | {"offset_spacing_mm": [0.6, 0.6]})


def test_a_scope_statement_without_spacing_is_refused():
    result = verify.sweep([0.0, 30.0], [0.0], perfect_kernel)
    document = result.model_dump(mode="json")
    with pytest.raises(ValueError):
        verify.SweepResult.model_validate(
            document | {"scope_statement": "Sampled grid only: 2 points, nothing between them."}
        )


def test_a_sweep_whose_results_carry_another_variation_is_refused():
    result = verify.sweep([45.0], [0.0], perfect_kernel)
    document = result.model_dump(mode="json")
    other = dict(document["results"][0])
    other["variation"] = {"coating_mm": 0.1, "orbit_growth_mm": 0.0, "angular_play_deg": 0.0}
    other["reference_distance_mm"] = reference_clearance_mm(45.0, 0.0, coating_mm=0.1)
    other["minimum_distance_mm"] = other["reference_distance_mm"]
    other["abs_difference_mm"] = 0.0
    document["minimum_measured_distance_mm"] = other["reference_distance_mm"]
    with pytest.raises(ValueError):
        verify.SweepResult.model_validate(document | {"results": [other]})
