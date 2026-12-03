# SPDX-License-Identifier: EUPL-1.2
"""The assembly families against the real kernel: contract, bounds, 200 poses and the planted pose.

The kernel is the measured truth. For each family these tests build the solids, place them with a
small local helper that follows the placement rule of ``assembly.types`` using only build123d
locations (the pose and measurement code of issue 51 is not used), measure with
``native.measure_distance`` and compare with the closed-form reference.
"""

from __future__ import annotations

import math
import random
import re
from pathlib import Path

import pytest
from build123d import Axis, Location

from tolerance_arena import native
from tolerance_arena.assembly import families as f
from tolerance_arena.assembly import types as t

pytestmark = pytest.mark.native

FAMILY_IDS = ("hinged-flap-post", "sliding-block-post", "lever-stop")
DOCS = Path(__file__).resolve().parents[2] / "docs" / "assembly-families.md"
AGREEMENT_MM = 1e-6
CONTACT_BAND_MM = 0.05
CONTACT_LEVELS_MM = (1e-9, 0.005, CONTACT_BAND_MM)
MINIMUM_POSES = 200

# A change to the planted parameters that lets the moving part reach the fixed part.
REACH = {
    "hinged-flap-post": {"flap_length_mm": 48.0},
    "sliding-block-post": {"post_y_mm": 5.0},
    "lever-stop": {"lever_length_mm": 44.0},
}


def placed(assembly, q, delta):
    """Every part placed by the rule in ``assembly.types``, with build123d locations only."""
    joint, deviation = assembly.joint, assembly.deviation
    shapes = {}
    for name, solid in assembly.parts.items():
        shape = solid
        if name == deviation.part:
            shape = shape.moved(Location(tuple(delta * c for c in deviation.direction)))
        if name == joint.moving_part:
            if joint.kind == "revolute":
                shape = shape.rotate(Axis(joint.origin_mm, joint.axis), q)
            else:
                shape = shape.moved(Location(tuple(q * c for c in joint.axis)))
        shapes[name] = shape
    return shapes


def kernel_gap(assembly, q, delta):
    shapes = placed(assembly, q, delta)
    first, second = assembly.requirement.parts
    return native.measure_distance(shapes[first], shapes[second]).distance_mm


def crossings(function, low, high, level, steps=720):
    """Joint positions where ``function`` equals ``level``, one per sign change, by bisection."""
    points = [low + (high - low) * k / steps for k in range(steps)] + [high]
    found = []
    for a, b in zip(points, points[1:], strict=False):
        if (function(a) < level) == (function(b) < level):
            continue
        for _ in range(60):
            middle = (a + b) / 2.0
            if (function(middle) < level) == (function(a) < level):
                a = middle
            else:
                b = middle
        found.append((a + b) / 2.0)
    return found


def random_params(family_id, rng):
    return {p.name: rng.uniform(p.low, p.high) for p in f.family(family_id).parameters}


def poses_of(family_id, params, *, q_count, rng, contact=True, random_poses=0):
    """(q, delta, label) triples: a grid with both range ends, contact poses and random poses."""
    q_low, q_high = f.joint_range(family_id, params)
    d_low, d_high = f.deviation_range(family_id, params)
    deltas = (d_low, d_low / 2.0, 0.0, d_high / 2.0, d_high)
    qs = [q_low + (q_high - q_low) * k / (q_count - 1) for k in range(q_count - 1)] + [q_high]
    poses = [(q, d, "grid") for q in qs for d in deltas]
    for delta in deltas if contact else ():

        def reference(q, delta=delta):
            return f.reference_distance(family_id, params, q, delta)

        for level in CONTACT_LEVELS_MM:
            for q in crossings(reference, q_low, q_high, level):
                poses.append((q, delta, f"contact {level:g}"))
                if level == CONTACT_LEVELS_MM[0]:
                    # Just past the touching position, on whichever side the parts overlap.
                    poses += [
                        (inside, delta, "overlap")
                        for inside in (q - 0.01, q + 0.01)
                        if q_low <= inside <= q_high and reference(inside) == 0.0
                    ]
    poses += [
        (
            min(q_high, rng.uniform(q_low, q_high)),
            min(d_high, rng.uniform(d_low, d_high)),
            "random",
        )
        for _ in range(random_poses)
    ]
    return poses


def compare(family_id, params, poses):
    """Kernel versus reference at every pose: rows of (label, q, delta, reference, kernel)."""
    assembly = f.build(family_id, params)
    rows = []
    for q, delta, label in poses:
        reference = f.reference_distance(family_id, params, q, delta)
        rows.append((label, q, delta, reference, kernel_gap(assembly, q, delta)))
    return rows


# --- the contract of a built assembly


def box_extents(solid):
    box = solid.bounding_box()
    return (
        (box.min.X, box.max.X),
        (box.min.Y, box.max.Y),
        (box.min.Z, box.max.Z),
    )


def assert_box(solid, x, y, z, volume):
    for got, want in zip(box_extents(solid), (x, y, z), strict=True):
        assert got == pytest.approx(want, abs=1e-6)
    assert solid.volume == pytest.approx(volume, rel=1e-9)


def assert_cylinder(solid, centre, radius, height):
    assert_box(
        solid,
        (centre[0] - radius, centre[0] + radius),
        (centre[1] - radius, centre[1] + radius),
        (0.0, height),
        math.pi * radius**2 * height,
    )


def test_the_hinged_flap_post_assembly_matches_its_parameters():
    params = dict(f.planted("hinged-flap-post").params)
    built = f.build("hinged-flap-post", params)
    assert isinstance(built, t.Assembly)
    assert built.id == "hinged-flap-post"
    assert built.source == "family hinged-flap-post version 1"
    assert set(built.parts) == {"flap", "post"}
    assert_box(built.parts["flap"], (0.0, 41.5), (-1.0, 1.0), (0.0, 10.0), 41.5 * 2.0 * 10.0)
    assert_cylinder(built.parts["post"], (32.0, 32.0), 2.0, 10.0)
    joint = built.joint
    assert (joint.kind, joint.fixed_part, joint.moving_part) == ("revolute", "post", "flap")
    assert (joint.axis, joint.origin_mm, joint.range) == (
        (0.0, 0.0, 1.0),
        (0.0, 0.0, 0.0),
        (0.0, 90.0),
    )
    deviation = built.deviation
    assert (deviation.part, deviation.direction, deviation.range_mm) == (
        "post",
        (1.0, 0.0, 0.0),
        (-1.2, 1.2),
    )
    assert built.requirement.parts == ("flap", "post")
    assert built.requirement.minimum_mm == 1.5
    assert built.requirement.type == "minimum_clearance"


def test_the_sliding_block_post_assembly_matches_its_parameters():
    params = dict(f.planted("sliding-block-post").params)
    built = f.build("sliding-block-post", params)
    assert built.id == "sliding-block-post"
    assert built.source == "family sliding-block-post version 1"
    assert set(built.parts) == {"block", "post"}
    assert_box(built.parts["block"], (0.0, 12.0), (-4.0, 4.0), (0.0, 10.0), 12.0 * 8.0 * 10.0)
    assert_cylinder(built.parts["post"], (66.0, 8.4), 2.0, 10.0)
    joint = built.joint
    assert (joint.kind, joint.fixed_part, joint.moving_part) == ("prismatic", "post", "block")
    assert (joint.axis, joint.origin_mm, joint.range) == (
        (1.0, 0.0, 0.0),
        (0.0, 0.0, 0.0),
        (0.0, 120.0),
    )
    deviation = built.deviation
    assert (deviation.part, deviation.direction, deviation.range_mm) == (
        "post",
        (0.0, 1.0, 0.0),
        (-1.2, 1.2),
    )
    assert built.requirement.parts == ("block", "post")
    assert built.requirement.minimum_mm == 1.5


def test_the_lever_stop_assembly_matches_its_parameters():
    params = dict(f.planted("lever-stop").params)
    built = f.build("lever-stop", params)
    assert built.id == "lever-stop"
    assert built.source == "family lever-stop version 1"
    assert set(built.parts) == {"lever", "stop"}
    assert_box(built.parts["lever"], (-5.0, 40.0), (-2.0, 2.0), (0.0, 10.0), 45.0 * 4.0 * 10.0)
    stop = built.parts["stop"]
    angle = math.radians(45.0)
    centre = stop.center()
    assert (centre.X, centre.Y, centre.Z) == pytest.approx(
        (45.5 * math.cos(angle), 45.5 * math.sin(angle), 5.0), abs=1e-9
    )
    assert stop.volume == pytest.approx(6.0 * 10.0 * 10.0, rel=1e-9)
    extent = (6.0 * abs(math.cos(angle)) + 10.0 * abs(math.sin(angle))) / 2.0
    assert box_extents(stop)[0] == pytest.approx((centre.X - extent, centre.X + extent), abs=1e-6)
    joint = built.joint
    assert (joint.kind, joint.fixed_part, joint.moving_part) == ("revolute", "stop", "lever")
    assert (joint.axis, joint.origin_mm, joint.range) == (
        (0.0, 0.0, 1.0),
        (0.0, 0.0, 0.0),
        (0.0, 90.0),
    )
    deviation = built.deviation
    assert deviation.part == "stop"
    assert deviation.direction == pytest.approx((math.cos(angle), math.sin(angle), 0.0), abs=1e-12)
    assert deviation.range_mm == (-1.2, 1.2)
    assert built.requirement.parts == ("lever", "stop")


def test_the_lever_stop_normal_follows_the_stop_angle():
    for angle in (-180.0, -90.0, 0.0, 90.0, 180.0):
        params = {**f.planted("lever-stop").params, "stop_angle_deg": angle}
        built = f.build("lever-stop", params)
        radians = math.radians(angle)
        assert built.deviation.direction == pytest.approx(
            (math.cos(radians), math.sin(radians), 0.0), abs=1e-12
        )
        centre = built.parts["stop"].center()
        assert (centre.X, centre.Y) == pytest.approx(
            (45.5 * math.cos(radians), 45.5 * math.sin(radians)), abs=1e-9
        )


@pytest.mark.parametrize("family_id", FAMILY_IDS)
def test_the_requirement_and_both_ranges_follow_their_parameters(family_id):
    limit = f.family(family_id).joint_limit
    params = {
        **f.planted(family_id).params,
        "minimum_mm": 2.5,
        "max_deviation_mm": 0.7,
        limit: 33.0,
    }
    built = f.build(family_id, params)
    assert built.requirement.minimum_mm == 2.5
    assert built.deviation.range_mm == (-0.7, 0.7)
    assert built.joint.range == (0.0, 33.0)
    assert built.deviation.part == built.joint.fixed_part
    assert built.requirement.parts == (built.joint.moving_part, built.joint.fixed_part)


@pytest.mark.parametrize("family_id", FAMILY_IDS)
def test_every_parameter_at_either_bound_builds_valid_solids(family_id):
    base = dict(f.planted(family_id).params)
    built = 0
    for parameter in f.family(family_id).parameters:
        for edge in (parameter.low, parameter.high):
            assembly = f.build(family_id, {**base, parameter.name: edge})
            for name, solid in assembly.parts.items():
                assert solid.is_valid, (parameter.name, edge, name)
                assert solid.volume > 0.0, (parameter.name, edge, name)
            built += 1
    assert built == 2 * len(f.family(family_id).parameters)


@pytest.mark.parametrize("family_id", FAMILY_IDS)
def test_two_builds_share_no_solid(family_id):
    params = dict(f.planted(family_id).params)
    first, second = f.build(family_id, params), f.build(family_id, params)
    for name in first.parts:
        assert first.parts[name] is not second.parts[name]


# --- the kernel against the reference


@pytest.mark.parametrize("family_id", FAMILY_IDS)
def test_the_kernel_distance_equals_the_reference_on_at_least_200_poses(family_id):
    rng = random.Random(20261202)
    planted = dict(f.planted(family_id).params)
    rows = compare(family_id, planted, poses_of(family_id, planted, q_count=17, rng=rng))
    reach = {**planted, **REACH[family_id]}
    rows += compare(family_id, reach, poses_of(family_id, reach, q_count=9, rng=rng))
    for _ in range(4):
        params = random_params(family_id, rng)
        rows += compare(
            family_id,
            params,
            poses_of(family_id, params, q_count=2, rng=rng, contact=False, random_poses=4),
        )

    worst = max(rows, key=lambda row: abs(row[3] - row[4]))
    contact = [row for row in rows if 0.0 < row[3] <= CONTACT_BAND_MM]
    overlap = [row for row in rows if row[3] == 0.0]
    print(
        f"\n{family_id}: {len(rows)} poses, {len(contact)} within {CONTACT_BAND_MM:g} mm of "
        f"contact, {len(overlap)} overlapping; largest |kernel - reference| = "
        f"{abs(worst[3] - worst[4]):.3e} mm at {worst[0]} q={worst[1]:.6g} delta={worst[2]:.6g}"
    )
    assert len(rows) >= MINIMUM_POSES
    assert len(contact) >= 8, "too few poses next to contact"
    assert len(overlap) >= 8, "too few overlapping poses"
    for label, q, delta, reference, kernel in rows:
        assert abs(kernel - reference) <= AGREEMENT_MM, (label, q, delta, reference, kernel)


@pytest.mark.parametrize("family_id", FAMILY_IDS)
def test_the_poses_include_both_range_ends_and_both_deviation_ends(family_id):
    params = dict(f.planted(family_id).params)
    poses = poses_of(family_id, params, q_count=17, rng=random.Random(0))
    q_ends, d_ends = f.joint_range(family_id, params), f.deviation_range(family_id, params)
    for q in q_ends:
        for delta in d_ends:
            assert (q, delta, "grid") in poses


@pytest.mark.parametrize("family_id", FAMILY_IDS)
def test_the_kernel_agrees_with_the_reference_for_every_contact_level(family_id):
    params = {**f.planted(family_id).params, **REACH[family_id]}
    rng = random.Random(1)
    poses = poses_of(family_id, params, q_count=2, rng=rng)
    levels = {label for _, _, label in poses if label.startswith("contact")}
    assert levels == {f"contact {level:g}" for level in CONTACT_LEVELS_MM}
    for label, q, delta, reference, kernel in compare(family_id, params, poses):
        if label.startswith("contact"):
            level = float(label.split()[1])
            assert reference == pytest.approx(level, abs=1e-8), (label, q, delta)
            assert abs(kernel - reference) <= AGREEMENT_MM, (label, q, delta, reference, kernel)


# --- the planted pose against the kernel


def planted_rows(family_id):
    planted = f.planted(family_id)
    assembly = f.build(family_id, planted.params)
    rows = []
    for q in (*planted.grid_q, planted.interior_q):
        reference = f.reference_distance(family_id, planted.params, q, planted.adverse_delta_mm)
        rows.append((q, reference, kernel_gap(assembly, q, planted.adverse_delta_mm)))
    return planted, rows


@pytest.mark.parametrize("family_id", FAMILY_IDS)
def test_the_kernel_reads_the_grid_at_or_above_the_requirement_and_the_interior_pose_below(
    family_id,
):
    planted, rows = planted_rows(family_id)
    print(
        f"\n{family_id}: requirement {planted.minimum_mm:g} mm, "
        f"delta {planted.adverse_delta_mm:g} mm"
    )
    print("  q          reference     kernel")
    for q, reference, kernel in rows:
        print(f"  {q:<9g}  {reference:<12.6f}  {kernel:.6f}")
    for q, reference, kernel in rows:
        assert abs(kernel - reference) <= AGREEMENT_MM, (q, reference, kernel)
    *grid, (interior_q, _, interior_kernel) = rows
    assert interior_q == planted.interior_q
    assert len(grid) == 4
    assert all(kernel >= planted.minimum_mm for _, _, kernel in grid), grid
    assert interior_kernel < planted.minimum_mm, interior_kernel


@pytest.mark.parametrize("family_id", FAMILY_IDS)
def test_the_document_states_the_kernel_numbers_next_to_the_reference(family_id):
    section = DOCS.read_text().split(f"## `{family_id}`", 1)[1].split("\n## ", 1)[0]
    _, rows = planted_rows(family_id)
    for q, reference, kernel in rows:
        row = rf"\| {q:g} \| {reference:.4f} \| {kernel:.4f} \|"
        assert re.search(row, section), (q, reference, kernel)
