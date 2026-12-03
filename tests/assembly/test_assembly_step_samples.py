# SPDX-License-Identifier: EUPL-1.2
"""The STEP sample mechanisms: files, sampled truth and the kernel as an independent witness.

``assets/step-samples/`` holds two mechanisms, each as one STEP file with two labelled solids and a
``.truth.json`` next to it. The truth file lists the sampled gap (``assembly.sample_truth``, no
kernel distance query) over a documented grid of poses and one planted interior pose that a
four-point grid misses. These tests re-import the files, regenerate them, recompute the sampled
gap from the files and compare every truth pose with the kernel distance after placing the parts
with a local helper that shares no code with the numpy placement.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import re
import subprocess
import sys
from functools import cache, lru_cache
from pathlib import Path

import numpy as np
import pytest
from build123d import Axis, GeomType, Solid, Vector

from tolerance_arena import native
from tolerance_arena.assembly import sample_truth, types

pytestmark = pytest.mark.native

ROOT = Path(__file__).resolve().parents[2]
SAMPLES = ROOT / "assets" / "step-samples"
NAMES = ("latch-hook", "drawer-carriage")
AGREEMENT_MM = 0.02
VOLUME_RELATIVE_TOLERANCE = 1e-6
BOX_TOLERANCE_MM = 1e-6
MAX_STEP_BYTES = 1_000_000
MIN_POSES = 200


@lru_cache(maxsize=1)
def script():
    path = ROOT / "scripts" / "make_step_samples.py"
    spec = importlib.util.spec_from_file_location("make_step_samples", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["make_step_samples"] = module
    spec.loader.exec_module(module)
    return module


@cache
def truth(name: str) -> dict:
    return json.loads((SAMPLES / f"{name}.truth.json").read_text(encoding="utf-8"))


@cache
def solids(name: str) -> dict[str, Solid]:
    return script().read_step(SAMPLES / f"{name}.step")


def specs(name: str) -> tuple[types.JointSpec, types.DeviationSpec, types.RequirementSpec]:
    document = truth(name)
    return (
        types.JointSpec(**document["joint"]),
        types.DeviationSpec(**document["deviation"]),
        types.RequirementSpec(**document["requirement"]),
    )


def kernel_place(solid, part, joint, deviation, q, delta):
    """Place a part with build123d moves only, following the placement rule of the contract."""
    moved = solid
    if part == deviation.part:
        moved = moved.translate(Vector(*(delta * component for component in deviation.direction)))
    if part == joint.moving_part:
        if joint.kind == "revolute":
            moved = moved.rotate(Axis(joint.origin_mm, joint.axis), q)
        else:
            moved = moved.translate(Vector(*(q * component for component in joint.axis)))
    return moved


def kernel_gap(name: str, q: float, delta: float) -> float:
    joint, deviation, _ = specs(name)
    parts = solids(name)
    first = kernel_place(parts[joint.fixed_part], joint.fixed_part, joint, deviation, q, delta)
    second = kernel_place(parts[joint.moving_part], joint.moving_part, joint, deviation, q, delta)
    return native.measure_distance(first, second).distance_mm


# --- the files ----------------------------------------------------------------------------------


@pytest.mark.parametrize("name", NAMES)
def test_each_step_file_is_small_and_reimports_as_two_valid_solids_with_the_documented_volumes(
    name,
):
    path = SAMPLES / f"{name}.step"
    assert 0 < path.stat().st_size < MAX_STEP_BYTES
    loaded = solids(name)
    documented = truth(name)["parts"]
    assert list(loaded) == [part["id"] for part in documented]
    assert len(loaded) == 2
    for index, part in enumerate(documented):
        solid = loaded[part["id"]]
        assert part["step_index"] == index
        assert solid.is_valid
        assert math.isclose(solid.volume, part["volume_mm3"], rel_tol=VOLUME_RELATIVE_TOLERANCE)
        box = solid.bounding_box()
        for corner, documented_corner in ((box.min, "min"), (box.max, "max")):
            got = [corner.X, corner.Y, corner.Z]
            want = part["bounding_box_mm"][documented_corner]
            assert max(abs(a - b) for a, b in zip(got, want, strict=True)) < BOX_TOLERANCE_MM


@pytest.mark.parametrize("name", NAMES)
def test_a_regenerated_step_file_reimports_to_the_same_volumes_and_bounding_boxes(name, tmp_path):
    module = script()
    mechanism = next(f() for f in module.MECHANISMS if f().name == name)
    built = mechanism.build()
    path = tmp_path / f"{name}.step"
    module.write_step(path, name, built)
    again = module.read_step(path)
    for part in truth(name)["parts"]:
        solid = again[part["id"]]
        assert solid.is_valid
        assert math.isclose(solid.volume, part["volume_mm3"], rel_tol=VOLUME_RELATIVE_TOLERANCE)
        box = solid.bounding_box()
        for corner, documented_corner in ((box.min, "min"), (box.max, "max")):
            got = [corner.X, corner.Y, corner.Z]
            want = part["bounding_box_mm"][documented_corner]
            assert max(abs(a - b) for a, b in zip(got, want, strict=True)) < BOX_TOLERANCE_MM


def test_a_fresh_run_of_the_generator_writes_the_committed_step_bytes(tmp_path):
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "make_step_samples.py"), "--step-only"]
        + ["--out", str(tmp_path)],
        capture_output=True,
        text=True,
        timeout=300,
        cwd=ROOT,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    for name in NAMES:
        fresh = hashlib.sha256((tmp_path / f"{name}.step").read_bytes()).hexdigest()
        committed = hashlib.sha256((SAMPLES / f"{name}.step").read_bytes()).hexdigest()
        print(f"{name}.step sha256 fresh {fresh[:16]} committed {committed[:16]}")
        assert fresh == committed


def test_without_a_pinned_timestamp_two_exports_differ_only_in_the_header_and_the_usage_ids(
    tmp_path,
):
    module = script()
    built = module.latch_hook().build()
    for label, solid in built.items():
        solid.label = label
    from build123d import Compound, export_step

    texts = []
    for index in range(2):
        path = tmp_path / f"free{index}.step"
        export_step(Compound(children=list(built.values()), label="latch-hook"), path)
        texts.append(path.read_text(encoding="utf-8").splitlines())
    start = next(index for index, line in enumerate(texts[0]) if line.startswith("FILE_NAME("))
    end = next(index for index in range(start, len(texts[0])) if texts[0][index].endswith(");"))
    header = set(range(start, end + 1))
    differing = [
        (index, one, two)
        for index, (one, two) in enumerate(zip(texts[0], texts[1], strict=True))
        if one != two
    ]
    stamp = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}")
    assert stamp.search("".join(texts[0][start : end + 1])), "the default header carries a time"
    assert differing, "the usage identifiers come from a counter, so two exports differ"
    for index, one, two in differing:
        assert index in header or "NEXT_ASSEMBLY_USAGE_OCCURRENCE(" in one, (one, two)


# --- the truth files ----------------------------------------------------------------------------


@pytest.mark.parametrize("name", NAMES)
def test_the_truth_file_holds_the_contract_fields_the_grid_and_the_error_bound(name):
    document = truth(name)
    joint, deviation, requirement = specs(name)
    assert document["mechanism"] == name
    assert document["step_file"] == f"{name}.step"
    assert document["reference"]["kernel_distance_used"] is False
    assert joint.kind in types.JOINT_KINDS
    assert requirement.type in types.REQUIREMENT_TYPES
    assert set(requirement.parts) == {joint.fixed_part, joint.moving_part}
    assert deviation.part in (joint.fixed_part, joint.moving_part)
    reference = document["reference"]
    tolerance = reference["tessellation"]["linear_deflection_mm"]
    spacing = reference["sampling"]["spacing_mm"]
    radius = spacing / math.sqrt(3.0)
    assert reference["tessellation"]["deflection_is_relative"] is False
    assert math.isclose(reference["sampling"]["covering_radius_mm"], radius, rel_tol=1e-12)
    assert math.isclose(reference["error_bound_mm"], 2 * tolerance + 2 * radius, rel_tol=1e-12)
    settings = sample_truth.SamplingSettings(tolerance, spacing)
    assert math.isclose(reference["error_bound_mm"], settings.error_bound_mm, rel_tol=1e-12)


@pytest.mark.parametrize("name", NAMES)
def test_the_truth_file_lists_every_pose_of_its_grid_inside_the_declared_ranges(name):
    document = truth(name)
    joint, deviation, requirement = specs(name)
    minimum = requirement.minimum_mm
    grid = document["grid"]
    poses = document["poses"]
    assert len(poses) >= MIN_POSES
    assert grid["pose_count"] == len(poses)
    assert len(poses) == len(grid["joint_values"]) * len(grid["deviation_values_mm"])
    seen = {(pose["q"], pose["delta_mm"]) for pose in poses}
    assert len(seen) == len(poses)
    assert seen == {(q, d) for q in grid["joint_values"] for d in grid["deviation_values_mm"]}
    assert grid["joint_values"][0] == joint.range[0] and grid["joint_values"][-1] == joint.range[1]
    low, high = deviation.range_mm
    assert grid["deviation_values_mm"][0] == low and grid["deviation_values_mm"][-1] == high
    for pose in poses:
        assert joint.range[0] <= pose["q"] <= joint.range[1]
        assert low <= pose["delta_mm"] <= high
        assert math.isfinite(pose["gap_mm"]) and pose["gap_mm"] > 0.0
        assert pose["below_requirement"] == (pose["gap_mm"] < minimum)


@pytest.mark.parametrize("name", NAMES)
def test_every_sampled_pose_agrees_with_the_kernel_distance_within_the_tolerance(name, capsys):
    document = truth(name)
    rows = []
    for pose in document["poses"]:
        kernel = kernel_gap(name, pose["q"], pose["delta_mm"])
        rows.append((pose["q"], pose["delta_mm"], pose["gap_mm"], kernel, pose["gap_mm"] - kernel))
    differences = np.array([row[4] for row in rows])
    worst = max(rows, key=lambda row: abs(row[4]))
    bound = document["reference"]["error_bound_mm"]
    with capsys.disabled():
        print(f"\n{name}: {len(rows)} poses, bound {bound:.4f} mm")
        print("   q      delta    sampled   kernel   sampled-kernel")
        for row in sorted(rows, key=lambda r: r[3])[:: max(1, len(rows) // 12)]:
            print(f"{row[0]:7.2f} {row[1]:8.3f} {row[2]:9.5f} {row[3]:9.5f} {row[4]:+12.6f}")
        print(
            f"max |sampled-kernel| {abs(differences).max():.6f} mm at q={worst[0]} "
            f"delta={worst[1]}; mean {differences.mean():+.6f}; "
            f"poses over {AGREEMENT_MM}: {int((abs(differences) > AGREEMENT_MM).sum())}"
        )
    assert abs(differences).max() <= AGREEMENT_MM
    assert abs(differences).max() <= bound
    # The meshes sit inside convex features and outside concave ones, so the sampled gap is not
    # biased far to one side: the mean stays well inside the stated bound.
    assert abs(differences.mean()) < bound / 2


@pytest.mark.parametrize("name", NAMES)
def test_the_planted_pose_is_below_the_requirement_while_the_four_point_grid_reads_above_it(
    name, capsys
):
    document = truth(name)
    joint, deviation, requirement = specs(name)
    planted = document["planted"]
    four = planted["four_point_grid"]
    low, high = joint.range
    minimum = requirement.minimum_mm
    assert low < planted["joint_value"] < high
    assert all(abs(planted["joint_value"] - q) > 1e-6 for q in four["joint_values"])
    assert len(four["joint_values"]) == 4
    assert four["joint_values"][0] == low and math.isclose(four["joint_values"][-1], high)
    assert planted["delta_mm"] == four["delta_mm"]
    assert deviation.range_mm[0] <= planted["delta_mm"] <= deviation.range_mm[1]
    kernel_planted = kernel_gap(name, planted["joint_value"], planted["delta_mm"])
    kernel_four = [kernel_gap(name, q, four["delta_mm"]) for q in four["joint_values"]]
    with capsys.disabled():
        print(
            f"\n{name}: requirement {minimum} mm at deviation {planted['delta_mm']} mm\n"
            f"  four-point grid q={four['joint_values']}\n"
            f"    sampled {four['gaps_mm']}  kernel {[round(v, 6) for v in kernel_four]}\n"
            f"  planted q={planted['joint_value']}: sampled {planted['gap_mm']} "
            f"kernel {kernel_planted:.6f}; below the requirement from "
            f"{planted['below_requirement_window']['from']} to "
            f"{planted['below_requirement_window']['to']}"
        )
    assert planted["gap_mm"] < minimum and kernel_planted < minimum
    assert all(value >= minimum for value in four["gaps_mm"])
    assert all(value >= minimum for value in kernel_four)
    assert four["reads_at_or_above_requirement"] is True and planted["below_requirement"] is True
    assert math.isclose(four["minimum_gap_mm"], min(four["gaps_mm"]), abs_tol=1e-9)
    window = planted["below_requirement_window"]
    assert window["from"] <= planted["joint_value"] <= window["to"]
    assert all(not window["from"] <= q <= window["to"] for q in four["joint_values"])
    for row in planted["scan"]:
        assert (row["gap_mm"] < minimum) == (window["from"] <= row["q"] <= window["to"])


@pytest.mark.parametrize("name", NAMES)
def test_the_deviation_is_what_exposes_the_violation_the_nominal_pose_stays_above(name):
    document = truth(name)
    _, _, requirement = specs(name)
    planted = document["planted"]
    nominal = kernel_gap(name, planted["joint_value"], 0.0)
    assert nominal >= requirement.minimum_mm
    assert kernel_gap(name, planted["joint_value"], planted["delta_mm"]) < requirement.minimum_mm


@pytest.mark.parametrize("name", NAMES)
def test_the_sampled_gap_recomputed_from_the_step_file_matches_the_truth_file(name):
    document = truth(name)
    joint, deviation, _ = specs(name)
    module = script()
    gap, counts = module.sampled_gaps(
        next(f() for f in module.MECHANISMS if f().name == name), solids(name)
    )
    assert counts == document["reference"]["sampling"]["samples_per_part"]
    planted = document["planted"]
    chosen = [(planted["joint_value"], planted["delta_mm"])]
    chosen += [
        (pose["q"], pose["delta_mm"]) for pose in document["poses"][:: len(document["poses"]) // 3]
    ]
    for q, delta in chosen:
        listed = next(
            (p["gap_mm"] for p in document["poses"] if p["q"] == q and p["delta_mm"] == delta),
            planted["gap_mm"],
        )
        assert math.isclose(gap(q, delta), listed, abs_tol=2e-6)


# --- the mechanisms are parts with real features ------------------------------------------------


def oblique(face) -> bool:
    normal = face.normal_at()
    return max(abs(normal.X), abs(normal.Y), abs(normal.Z)) < 1.0 - 1e-6


@pytest.mark.parametrize("name", NAMES)
def test_each_mechanism_has_bores_fillets_chamfers_slots_and_faces_off_the_axes(name):
    parts = solids(name)
    faces = [face for solid in parts.values() for face in solid.faces()]
    cylinders = [f for f in faces if f.geom_type == GeomType.CYLINDER]
    cones = [f for f in faces if f.geom_type == GeomType.CONE]
    planes = [f for f in faces if f.geom_type == GeomType.PLANE]
    assert len(cylinders) >= 10  # bores, fillets, posts
    assert len(cones) >= 2  # chamfered round edges
    assert any(oblique(face) for face in planes)  # chamfers and tilted flanks
    radii = sorted({round(face.radius, 6) for face in cylinders})
    assert len(radii) >= 4


def test_the_documented_features_are_present_by_name():
    arm, striker = solids("latch-hook")["arm"], solids("latch-hook")["striker"]
    module = script()
    bore = [
        f
        for f in arm.faces().filter_by(GeomType.CYLINDER)
        if math.isclose(f.radius, module.PIVOT_BORE_RADIUS_MM)
    ]
    throat = [
        f
        for f in arm.faces().filter_by(GeomType.CYLINDER)
        if math.isclose(f.radius, module.THROAT_RADIUS_MM)
    ]
    mouth = [
        f
        for f in arm.faces().filter_by(GeomType.CYLINDER)
        if math.isclose(f.radius, module.MOUTH_FILLET_MM)
    ]
    assert bore and throat and mouth
    assert any(
        math.isclose(f.radius, module.PIN_RADIUS_MM)
        for f in striker.faces().filter_by(GeomType.CYLINDER)
    )
    carriage, bracket = solids("drawer-carriage")["carriage"], solids("drawer-carriage")["bracket"]
    assert any(
        math.isclose(f.radius, module.SCREW_BORE_RADIUS_MM)
        for f in carriage.faces().filter_by(GeomType.CYLINDER)
    )
    assert any(
        math.isclose(f.radius, module.POST_RADIUS_MM)
        for f in bracket.faces().filter_by(GeomType.CYLINDER)
    )
    assert sum(1 for f in carriage.faces() if oblique(f)) >= 2  # the finger chamfers
    assert sum(1 for f in bracket.faces() if oblique(f)) >= 1  # the stop chamfer


# --- the generator helpers ----------------------------------------------------------------------


def test_the_grid_lands_on_both_ends_and_refuses_a_step_that_does_not_divide_the_range():
    module = script()
    values = module.grid(0.0, 30.0, 1.5)
    assert len(values) == 21 and values[0] == 0.0 and values[-1] == 30.0
    assert module.grid(-0.6, 0.6, 0.12)[5] == 0.0
    with pytest.raises(ValueError, match="does not divide"):
        module.grid(0.0, 30.0, 4.0)


def test_the_four_point_grid_is_the_two_ends_and_the_two_thirds_points():
    assert script().four_point_grid(0.0, 30.0) == pytest.approx([0.0, 10.0, 20.0, 30.0])
    assert script().four_point_grid(-3.0, 3.0) == pytest.approx([-3.0, -1.0, 1.0, 3.0])


def dip_at(centre: float, depth: float = 0.9, width: float = 1.2):
    """A smooth gap profile of 2.0 mm with one dip, standing in for a measured mechanism."""

    def gap(q: float, delta: float) -> float:
        return 2.0 - depth * math.exp(-(((q - centre) / width) ** 2))

    return gap


def fake_poses(module, gap, delta: float = 0.6) -> list[dict[str, float]]:
    return [
        {"q": q, "delta_mm": delta, "gap_mm": gap(q, delta)} for q in module.grid(0.0, 30.0, 1.5)
    ]


def test_the_planted_pose_sits_in_the_middle_of_the_dip_between_the_four_point_values():
    module = script()
    gap = dip_at(27.0)
    result = module.planted_pose(module.latch_hook(), gap, fake_poses(module, gap))
    assert result["joint_value"] == 27.0
    assert result["delta_mm"] == 0.6
    assert result["gap_mm"] == pytest.approx(1.1)
    window = result["below_requirement_window"]
    assert 26.0 < window["from"] < 27.0 < window["to"] < 28.0
    four = result["four_point_grid"]
    assert four["joint_values"] == pytest.approx([0.0, 10.0, 20.0, 30.0])
    assert four["minimum_gap_mm"] >= 1.5 and four["reads_at_or_above_requirement"] is True
    assert all(
        (row["gap_mm"] < 1.5) == (window["from"] <= row["q"] <= window["to"])
        for row in result["scan"]
    )


def test_the_planted_pose_uses_the_deviation_whose_grid_minimum_is_lowest():
    module = script()
    shallow, deep = dip_at(12.0, depth=0.3), dip_at(27.0)
    poses = fake_poses(module, shallow, delta=-0.6) + fake_poses(module, deep, delta=0.6)

    def gap(q: float, delta: float) -> float:
        return (deep if delta == 0.6 else shallow)(q, delta)

    assert module.planted_pose(module.latch_hook(), gap, poses)["delta_mm"] == 0.6


def test_the_planted_pose_is_refused_when_no_pose_of_the_scan_drops_below_the_requirement():
    module = script()
    gap = dip_at(27.0, depth=0.2)
    with pytest.raises(RuntimeError, match="never drops below"):
        module.planted_pose(module.latch_hook(), gap, fake_poses(module, gap))


def test_the_planted_pose_is_refused_when_the_dip_runs_past_the_end_of_the_scan():
    module = script()

    def wide(q: float, delta: float) -> float:
        return 1.0 if q > 22.0 else 2.0

    with pytest.raises(RuntimeError, match="runs past the scan"):
        module.planted_pose(module.latch_hook(), wide, fake_poses(module, wide))


def test_the_planted_pose_is_refused_when_the_four_point_grid_already_sees_the_violation():
    module = script()
    gap = dip_at(20.0)
    with pytest.raises(RuntimeError, match="four-point grid reads"):
        module.planted_pose(module.latch_hook(), gap, fake_poses(module, gap))


def test_the_planted_pose_is_refused_when_its_own_gap_is_not_below_the_requirement():
    module = script()
    gap = dip_at(27.0)
    # The scan finds two dips, so the middle of the window between them reads 2.0 mm.

    def two_dips(q: float, delta: float) -> float:
        return 1.4 if 24.0 <= q <= 25.5 or 28.0 <= q <= 29.0 else 2.0

    with pytest.raises(RuntimeError, match="the planted pose reads"):
        module.planted_pose(module.latch_hook(), two_dips, fake_poses(module, gap))


def test_a_step_round_trip_that_changes_the_parts_is_refused():
    module = script()
    built = module.latch_hook().build()
    module.check_roundtrip(built, dict(built))
    with pytest.raises(RuntimeError, match="differ"):
        module.check_roundtrip(built, {"arm": built["arm"]})
    with pytest.raises(RuntimeError, match="changed volume"):
        module.check_roundtrip(built, {"arm": built["striker"], "striker": built["striker"]})
    moved = {"arm": built["arm"].translate(Vector(1.0, 0.0, 0.0)), "striker": built["striker"]}
    with pytest.raises(RuntimeError, match="bounding box"):
        module.check_roundtrip(built, moved)


# --- the tessellation and the closed form -------------------------------------------------------


def test_the_tessellation_deflection_is_absolute_not_relative_to_the_size_of_the_part():
    module = script()
    radius = 40.0
    cylinder = Solid.make_cylinder(radius, 30.0)
    mesh = module.tessellate(cylinder, 0.005, 0.1)
    vertices = mesh.vertices
    radial = np.hypot(vertices[:, 0], vertices[:, 1])
    on_surface = np.isclose(radial, radius, atol=1e-6)
    sag = 0.0
    for triangle in mesh.triangles:
        if np.ptp(vertices[triangle][:, 2]) == 0.0:
            continue  # a cap triangle: its edges are chords across the disc, not across the wall
        for first, second in ((0, 1), (1, 2), (2, 0)):
            one, two = triangle[first], triangle[second]
            if on_surface[one] and on_surface[two]:
                middle = 0.5 * (vertices[one] + vertices[two])
                sag = max(sag, radius - float(np.hypot(middle[0], middle[1])))
    assert 0.0 < sag <= 0.005 + 1e-9, sag


def test_the_pipeline_from_step_solids_to_a_sampled_gap_matches_the_kernel_on_two_cylinders():
    module = script()
    big, small = Solid.make_cylinder(5.0, 10.0), Solid.make_cylinder(3.0, 10.0)
    shifted = small.translate(Vector(10.5, 0.0, 4.0))
    settings = sample_truth.SamplingSettings(0.005, 0.1)
    fixed = sample_truth.PartSurface(module.tessellate(big, 0.005, 0.1), settings)
    moving = sample_truth.PartSurface(module.tessellate(small, 0.005, 0.1), settings)
    sampled = sample_truth.reference_gap(
        fixed,
        moving,
        sample_truth.IDENTITY,
        sample_truth.translation_by((10.5, 0.0, 4.0)),
    ).gap_mm
    kernel = native.measure_distance(big, shifted).distance_mm
    assert kernel == pytest.approx(2.5, abs=1e-9)
    assert sampled >= 2.5 - 2 * 0.005 - 1e-9
    assert abs(sampled - 2.5) <= settings.error_bound_mm
    assert abs(sampled - kernel) <= AGREEMENT_MM


# --- running the poses in several processes -----------------------------------------------------


def test_poses_computed_in_several_processes_come_back_in_order_with_the_same_values():
    module = script()
    pairs = [(float(q), 0.1 * delta) for q in range(7) for delta in range(5)]

    def gap(q: float, delta: float) -> float:
        return 1.0 + 0.5 * q - 3.0 * delta

    single = module.run_poses(gap, pairs, jobs=1)
    several = module.run_poses(gap, pairs, jobs=3)
    assert single == [gap(q, delta) for q, delta in pairs]
    assert several == single


def test_a_pose_run_refuses_a_job_count_below_one_and_an_error_in_a_worker_is_not_swallowed():
    module = script()

    def failing(q: float, delta: float) -> float:
        raise ValueError(f"no gap at {q}")

    with pytest.raises(ValueError, match="jobs must be at least 1"):
        module.run_poses(failing, [(0.0, 0.0)], jobs=0)
    with pytest.raises(ValueError, match="no gap at 0.0"):
        module.run_poses(failing, [(0.0, 0.0), (1.0, 0.0)], jobs=2)
