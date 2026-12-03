# SPDX-License-Identifier: EUPL-1.2
"""The assembly families: named parameters, closed bounds, refusals, reference and planted poses.

Everything here is kernel-free. ``build`` is stubbed wherever a refusal must happen before any
solid exists, so a refusal that came too late would fail loudly. The tests that build solids and
ask the kernel live in ``test_assembly_families_native.py``.
"""

from __future__ import annotations

import math
import re
from pathlib import Path

import pytest

from tolerance_arena.assembly import families as f
from tolerance_arena.assembly import references as r
from tolerance_arena.assembly import types as t

FAMILY_IDS = ("hinged-flap-post", "sliding-block-post", "lever-stop")
DOCS = Path(__file__).resolve().parents[2] / "docs" / "assembly-families.md"
JOINT_KINDS = {
    "hinged-flap-post": "revolute",
    "sliding-block-post": "prismatic",
    "lever-stop": "revolute",
}
JOINT_LIMIT = {
    "hinged-flap-post": "swing_deg",
    "sliding-block-post": "travel_mm",
    "lever-stop": "swing_deg",
}


def planted_params(family_id):
    return dict(f.planted(family_id).params)


def just_below(value):
    return math.nextafter(value, -math.inf)


def just_above(value):
    return math.nextafter(value, math.inf)


@pytest.fixture
def no_kernel(monkeypatch):
    """Any attempt to build a solid fails the test: a refusal must come first."""

    def reached(*_args, **_kwargs):
        raise AssertionError("a solid was built for a refused input")

    monkeypatch.setattr(f, "_BUILDERS", dict.fromkeys(FAMILY_IDS, reached))


# --- the registry


def test_the_registry_lists_the_three_families_in_a_fixed_order():
    assert f.family_ids() == FAMILY_IDS


@pytest.mark.parametrize("family_id", FAMILY_IDS)
def test_a_family_has_an_id_a_version_a_summary_and_a_joint(family_id):
    family = f.family(family_id)
    assert family.id == family_id
    assert family.version == "1"
    assert family.summary
    assert family.joint_kind == JOINT_KINDS[family_id]
    assert family.joint_limit == JOINT_LIMIT[family_id]


@pytest.mark.parametrize("family_id", FAMILY_IDS)
def test_every_parameter_name_carries_a_unit_suffix(family_id):
    for parameter in f.family(family_id).parameters:
        assert parameter.name.endswith(("_mm", "_deg")), parameter.name
        assert parameter.unit == parameter.name.rsplit("_", 1)[1]
        assert parameter.description


@pytest.mark.parametrize("family_id", FAMILY_IDS)
def test_parameter_names_are_unique_and_include_the_shared_ones(family_id):
    names = [parameter.name for parameter in f.family(family_id).parameters]
    assert len(names) == len(set(names))
    assert {"max_deviation_mm", "minimum_mm", JOINT_LIMIT[family_id]} <= set(names)


@pytest.mark.parametrize("family_id", FAMILY_IDS)
def test_every_bound_is_finite_ordered_and_closed(family_id):
    for parameter in f.family(family_id).parameters:
        assert math.isfinite(parameter.low) and math.isfinite(parameter.high)
        assert parameter.low < parameter.high, parameter.name


@pytest.mark.parametrize("family_id", FAMILY_IDS)
def test_the_bounds_stay_inside_what_the_contract_accepts(family_id):
    limits = {p.name: p for p in f.family(family_id).parameters}
    assert limits["max_deviation_mm"].high <= t.MAX_DEVIATION_MM
    limit = limits[JOINT_LIMIT[family_id]]
    cap = t.MAX_PRISMATIC_MM if JOINT_KINDS[family_id] == "prismatic" else t.MAX_REVOLUTE_DEG
    assert 0.0 < limit.low and limit.high <= cap


def test_an_unknown_family_id_is_refused_by_every_entry_point():
    params = planted_params("hinged-flap-post")
    for call in (
        lambda: f.family("hinged-flap"),
        lambda: f.build("hinged-flap", params),
        lambda: f.validate_params("hinged-flap", params),
        lambda: f.reference_distance("hinged-flap", params, 0.0, 0.0),
        lambda: f.planted("hinged-flap"),
        lambda: f.joint_range("hinged-flap", params),
        lambda: f.deviation_range("hinged-flap", params),
    ):
        with pytest.raises(f.FamilyError, match="hinged-flap"):
            call()


@pytest.mark.parametrize(
    "bad", ["", None, 3, ("lever-stop",), ["lever-stop"], {}, "Lever-Stop", "lever-stop "]
)
def test_a_family_id_that_is_not_exactly_a_known_id_is_refused(bad):
    with pytest.raises(f.FamilyError):
        f.family(bad)


def test_a_family_error_is_an_assembly_error():
    assert issubclass(f.FamilyError, t.AssemblyError)


# --- parameter validation


@pytest.mark.parametrize("family_id", FAMILY_IDS)
def test_the_planted_parameters_are_complete_and_valid(family_id):
    params = planted_params(family_id)
    assert set(params) == {p.name for p in f.family(family_id).parameters}
    assert f.validate_params(family_id, params) == params


@pytest.mark.parametrize("family_id", FAMILY_IDS)
def test_every_bound_is_accepted_and_the_value_just_outside_is_refused(family_id):
    base = planted_params(family_id)
    for parameter in f.family(family_id).parameters:
        for edge in (parameter.low, parameter.high):
            accepted = f.validate_params(family_id, {**base, parameter.name: edge})
            assert accepted[parameter.name] == edge
        for outside in (just_below(parameter.low), just_above(parameter.high)):
            with pytest.raises(f.FamilyError, match=parameter.name):
                f.validate_params(family_id, {**base, parameter.name: outside})


@pytest.mark.parametrize("family_id", FAMILY_IDS)
def test_a_value_far_outside_is_refused_and_not_clamped(family_id):
    base = planted_params(family_id)
    for parameter in f.family(family_id).parameters:
        for outside in (parameter.low - 1000.0, parameter.high + 1000.0):
            with pytest.raises(f.FamilyError, match=parameter.name):
                f.validate_params(family_id, {**base, parameter.name: outside})


@pytest.mark.parametrize("family_id", FAMILY_IDS)
def test_a_value_that_is_not_a_finite_number_is_refused(family_id):
    base = planted_params(family_id)
    for parameter in f.family(family_id).parameters:
        for bad in (math.nan, math.inf, -math.inf, True, False, "1", None, [1.0], 1 + 2j):
            with pytest.raises(f.FamilyError, match=parameter.name):
                f.validate_params(family_id, {**base, parameter.name: bad})


@pytest.mark.parametrize("family_id", FAMILY_IDS)
def test_an_integer_is_accepted_and_returned_as_a_float(family_id):
    base = planted_params(family_id)
    name = f.family(family_id).joint_limit
    values = f.validate_params(family_id, {**base, name: 45})
    assert values[name] == 45.0
    assert type(values[name]) is float


@pytest.mark.parametrize("family_id", FAMILY_IDS)
def test_an_unknown_parameter_is_refused_by_name(family_id):
    params = {**planted_params(family_id), "post_colour_mm": 1.0}
    with pytest.raises(f.FamilyError, match="post_colour_mm"):
        f.validate_params(family_id, params)


@pytest.mark.parametrize("family_id", FAMILY_IDS)
def test_a_misspelled_parameter_is_refused_as_unknown_and_as_missing(family_id):
    params = planted_params(family_id)
    params["minimum_millimetres"] = params.pop("minimum_mm")
    with pytest.raises(f.FamilyError) as raised:
        f.validate_params(family_id, params)
    assert "minimum_millimetres" in str(raised.value)
    assert "minimum_mm" in str(raised.value)


@pytest.mark.parametrize("family_id", FAMILY_IDS)
def test_a_missing_parameter_is_refused_by_name(family_id):
    for parameter in f.family(family_id).parameters:
        params = planted_params(family_id)
        del params[parameter.name]
        with pytest.raises(f.FamilyError, match=parameter.name):
            f.validate_params(family_id, params)


@pytest.mark.parametrize("family_id", FAMILY_IDS)
def test_parameters_that_are_not_a_mapping_are_refused(family_id):
    values = list(planted_params(family_id).values())
    for bad in (None, values, "minimum_mm", 3.0):
        with pytest.raises(f.FamilyError, match="mapping"):
            f.validate_params(family_id, bad)


@pytest.mark.parametrize("family_id", FAMILY_IDS)
def test_validation_returns_a_copy_the_caller_cannot_use_to_change_the_family(family_id):
    params = planted_params(family_id)
    values = f.validate_params(family_id, params)
    values["minimum_mm"] = 999.0
    assert f.validate_params(family_id, params)["minimum_mm"] == params["minimum_mm"]


@pytest.mark.parametrize("family_id", FAMILY_IDS)
def test_build_refuses_a_bad_parameter_before_any_solid_exists(family_id, no_kernel):
    base = planted_params(family_id)
    with pytest.raises(f.FamilyError, match="minimum_mm"):
        f.build(family_id, {**base, "minimum_mm": 0.0})
    with pytest.raises(f.FamilyError, match="mapping"):
        f.build(family_id, None)
    del base["minimum_mm"]
    with pytest.raises(f.FamilyError, match="minimum_mm"):
        f.build(family_id, base)


def test_build_refuses_an_unknown_family_before_any_solid_exists(no_kernel):
    with pytest.raises(f.FamilyError, match="no-such-family"):
        f.build("no-such-family", {})


# --- ranges


@pytest.mark.parametrize("family_id", FAMILY_IDS)
def test_the_joint_range_starts_at_zero_and_ends_at_the_family_limit(family_id):
    params = planted_params(family_id)
    assert f.joint_range(family_id, params) == (0.0, params[JOINT_LIMIT[family_id]])


@pytest.mark.parametrize("family_id", FAMILY_IDS)
def test_the_deviation_range_is_symmetric_about_zero(family_id):
    params = planted_params(family_id)
    a = params["max_deviation_mm"]
    assert f.deviation_range(family_id, params) == (-a, a)


@pytest.mark.parametrize("family_id", FAMILY_IDS)
def test_a_range_query_refuses_bad_parameters(family_id):
    params = {**planted_params(family_id), "minimum_mm": 0.0}
    with pytest.raises(f.FamilyError, match="minimum_mm"):
        f.joint_range(family_id, params)
    with pytest.raises(f.FamilyError, match="minimum_mm"):
        f.deviation_range(family_id, params)


# --- the reference


REFERENCE_FUNCTIONS = {
    "hinged-flap-post": r.hinged_flap_post_distance_mm,
    "sliding-block-post": r.sliding_block_post_distance_mm,
    "lever-stop": r.lever_stop_distance_mm,
}


@pytest.mark.parametrize("family_id", FAMILY_IDS)
def test_the_family_reference_is_the_closed_form_of_that_family(family_id):
    params = planted_params(family_id)
    low, high = f.joint_range(family_id, params)
    for q in (low, (low + high) / 3.0, (low + high) / 2.0, high):
        for delta in f.deviation_range(family_id, params):
            assert f.reference_distance(family_id, params, q, delta) == REFERENCE_FUNCTIONS[
                family_id
            ](params, q, delta)


def test_the_three_references_differ_for_the_same_pose():
    values = {
        family_id: f.reference_distance(family_id, planted_params(family_id), 10.0, 0.0)
        for family_id in FAMILY_IDS
    }
    assert len(set(values.values())) == 3


@pytest.mark.parametrize("family_id", FAMILY_IDS)
def test_the_reference_accepts_both_ends_of_both_ranges(family_id):
    params = planted_params(family_id)
    (q_low, q_high), (d_low, d_high) = (
        f.joint_range(family_id, params),
        f.deviation_range(family_id, params),
    )
    for q in (q_low, q_high):
        for delta in (d_low, d_high):
            assert f.reference_distance(family_id, params, q, delta) >= 0.0


@pytest.mark.parametrize("family_id", FAMILY_IDS)
def test_the_reference_refuses_a_joint_position_just_outside_the_range(family_id):
    params = planted_params(family_id)
    low, high = f.joint_range(family_id, params)
    for outside in (just_below(low), just_above(high), low - 5.0, high + 5.0):
        with pytest.raises(f.FamilyError, match=r"^q must"):
            f.reference_distance(family_id, params, outside, 0.0)


@pytest.mark.parametrize("family_id", FAMILY_IDS)
def test_the_reference_refuses_a_deviation_just_outside_the_range(family_id):
    params = planted_params(family_id)
    low, high = f.deviation_range(family_id, params)
    mid = f.joint_range(family_id, params)[1] / 2.0
    for outside in (just_below(low), just_above(high), low - 1.0, high + 1.0):
        with pytest.raises(f.FamilyError, match=r"^delta must"):
            f.reference_distance(family_id, params, mid, outside)


@pytest.mark.parametrize("family_id", FAMILY_IDS)
def test_the_reference_refuses_a_pose_that_is_not_a_finite_number(family_id):
    params = planted_params(family_id)
    for bad in (math.nan, math.inf, -math.inf, True, "1", None):
        with pytest.raises(f.FamilyError, match=r"^q must"):
            f.reference_distance(family_id, params, bad, 0.0)
        with pytest.raises(f.FamilyError, match=r"^delta must"):
            f.reference_distance(family_id, params, 1.0, bad)


@pytest.mark.parametrize("family_id", FAMILY_IDS)
def test_the_reference_refuses_bad_parameters_even_for_a_good_pose(family_id):
    params = {**planted_params(family_id), "max_deviation_mm": 5.5}
    with pytest.raises(f.FamilyError, match="max_deviation_mm"):
        f.reference_distance(family_id, params, 1.0, 0.0)


@pytest.mark.parametrize("family_id", FAMILY_IDS)
def test_the_reference_honours_a_changed_deviation_range(family_id):
    params = {**planted_params(family_id), "max_deviation_mm": 0.5}
    mid = f.joint_range(family_id, params)[1] / 2.0
    assert f.reference_distance(family_id, params, mid, 0.5) >= 0.0
    with pytest.raises(f.FamilyError, match=r"^delta must"):
        f.reference_distance(family_id, params, mid, 0.6)


# --- the planted violation


SWEEP_STEPS = 900


def sweep(family_id, params, delta):
    """(q, gap) at 900 even steps over the joint range, both ends included."""
    low, high = f.joint_range(family_id, params)
    qs = [low + (high - low) * k / SWEEP_STEPS for k in range(SWEEP_STEPS)] + [high]
    return [(q, f.reference_distance(family_id, params, q, delta)) for q in qs]


def sweep_minimum(family_id, params, delta):
    return min(gap for _, gap in sweep(family_id, params, delta))


def window_edges(family_id, params, delta, level):
    """The first and last joint position, to 1e-9, where the gap is below ``level``."""
    points = sweep(family_id, params, delta)
    below = [k for k, (_, gap) in enumerate(points) if gap < level]
    assert below, "no pose is below the level"
    edges = []
    for inside, outside in ((below[0], below[0] - 1), (below[-1], below[-1] + 1)):
        a, b = points[inside][0], points[outside][0]
        for _ in range(60):
            middle = (a + b) / 2.0
            if f.reference_distance(family_id, params, middle, delta) < level:
                a = middle
            else:
                b = middle
        edges.append((a + b) / 2.0)
    return tuple(edges)


def planted_numbers(family_id):
    planted = f.planted(family_id)
    grid = [
        f.reference_distance(family_id, planted.params, q, planted.adverse_delta_mm)
        for q in planted.grid_q
    ]
    interior = f.reference_distance(
        family_id, planted.params, planted.interior_q, planted.adverse_delta_mm
    )
    return planted, grid, interior


@pytest.mark.parametrize("family_id", FAMILY_IDS)
def test_planted_returns_the_parameters_the_requirement_and_the_pose(family_id):
    planted = f.planted(family_id)
    assert planted.family_id == family_id
    assert planted.minimum_mm == planted.params["minimum_mm"]
    assert planted.minimum_mm == 1.5
    assert f.validate_params(family_id, planted.params) == dict(planted.params)


@pytest.mark.parametrize("family_id", FAMILY_IDS)
def test_planted_hands_out_a_copy_of_the_parameters(family_id):
    first = f.planted(family_id)
    with pytest.raises(TypeError):
        first.params["minimum_mm"] = 99.0  # type: ignore[index]
    assert f.planted(family_id).params["minimum_mm"] == 1.5


@pytest.mark.parametrize("family_id", FAMILY_IDS)
def test_the_adverse_deviation_is_the_lower_end_of_the_deviation_range(family_id):
    planted = f.planted(family_id)
    assert planted.adverse_delta_mm == f.deviation_range(family_id, planted.params)[0]
    assert planted.adverse_delta_mm < 0.0


@pytest.mark.parametrize("family_id", FAMILY_IDS)
def test_the_grid_has_four_points_spread_evenly_over_the_joint_range(family_id):
    planted = f.planted(family_id)
    low, high = f.joint_range(family_id, planted.params)
    step = (high - low) / 3.0
    assert len(planted.grid_q) == 4
    assert planted.grid_q[0] == low
    assert planted.grid_q[-1] == high
    for k, q in enumerate(planted.grid_q):
        assert q == pytest.approx(low + k * step, abs=1e-12)


@pytest.mark.parametrize("family_id", FAMILY_IDS)
def test_the_interior_pose_lies_strictly_between_two_grid_points(family_id):
    planted = f.planted(family_id)
    assert planted.grid_q[1] < planted.interior_q < planted.grid_q[2]
    middle = (planted.grid_q[1] + planted.grid_q[2]) / 2.0
    assert abs(planted.interior_q - middle) <= (planted.grid_q[2] - planted.grid_q[1]) / 4.0


@pytest.mark.parametrize("family_id", FAMILY_IDS)
def test_the_grid_reads_at_or_above_the_requirement_and_the_interior_pose_below_it(family_id):
    planted, grid, interior = planted_numbers(family_id)
    cells = "  ".join(f"q={q:g}: {d:.4f}" for q, d in zip(planted.grid_q, grid, strict=True))
    print(
        f"\n{family_id} requirement {planted.minimum_mm:g} mm, delta {planted.adverse_delta_mm:g}"
    )
    print(f"  grid      {cells}")
    print(f"  interior  q={planted.interior_q:g}: {interior:.4f}")
    assert all(d >= planted.minimum_mm for d in grid), grid
    assert interior < planted.minimum_mm, interior


@pytest.mark.parametrize("family_id", FAMILY_IDS)
def test_the_planted_violation_comes_from_the_deviation_and_the_nominal_pose_passes(family_id):
    planted = f.planted(family_id)
    nominal = sweep_minimum(family_id, planted.params, 0.0)
    adverse = sweep_minimum(family_id, planted.params, planted.adverse_delta_mm)
    favourable = sweep_minimum(family_id, planted.params, -planted.adverse_delta_mm)
    assert nominal >= planted.minimum_mm, nominal
    assert adverse < planted.minimum_mm, adverse
    assert adverse < nominal < favourable


@pytest.mark.parametrize("family_id", FAMILY_IDS)
def test_the_violation_is_confined_to_one_window_that_holds_no_grid_point(family_id):
    planted = f.planted(family_id)
    first, last = window_edges(
        family_id, planted.params, planted.adverse_delta_mm, planted.minimum_mm
    )
    assert planted.grid_q[1] < first < planted.interior_q < last < planted.grid_q[2]
    for q, gap in sweep(family_id, planted.params, planted.adverse_delta_mm):
        assert (gap < planted.minimum_mm) == (first < q < last), (q, gap)


# --- the document


def test_the_document_names_every_family_version_and_parameter_with_its_bounds():
    text = DOCS.read_text()
    for family_id in FAMILY_IDS:
        family = f.family(family_id)
        assert f"## `{family_id}`" in text
        assert f"Version {family.version}" in text
        for parameter in family.parameters:
            row = rf"^\| `{parameter.name}` \| {parameter.low:g} \| {parameter.high:g} \|"
            assert re.search(row, text, flags=re.M), f"{family_id}: {parameter.name}"


@pytest.mark.parametrize("family_id", FAMILY_IDS)
def test_the_document_states_the_planted_numbers(family_id):
    text = DOCS.read_text()
    section = text.split(f"## `{family_id}`", 1)[1].split("\n## ", 1)[0]
    planted, grid, interior = planted_numbers(family_id)
    for q, distance in zip(planted.grid_q, grid, strict=True):
        assert f"{q:g} | {distance:.4f}" in section, (q, distance)
    assert f"{planted.interior_q:g} | {interior:.4f}" in section
    assert f"{planted.minimum_mm:g} mm" in section
    assert f"{planted.adverse_delta_mm:g} mm" in section


@pytest.mark.parametrize("family_id", FAMILY_IDS)
def test_the_document_states_the_window_and_the_smallest_gaps(family_id):
    text = DOCS.read_text()
    section = text.split(f"## `{family_id}`", 1)[1].split("\n## ", 1)[0]
    planted = f.planted(family_id)
    first, last = window_edges(
        family_id, planted.params, planted.adverse_delta_mm, planted.minimum_mm
    )
    nominal = sweep_minimum(family_id, planted.params, 0.0)
    adverse = sweep_minimum(family_id, planted.params, planted.adverse_delta_mm)
    assert f"from {first:.1f} to {last:.1f}" in section, (first, last)
    assert f"{nominal:.3f} mm at delta 0" in section, nominal
    assert f"{adverse:.3f} mm at delta {planted.adverse_delta_mm:g}" in section, adverse
