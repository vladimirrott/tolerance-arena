# SPDX-License-Identifier: EUPL-1.2
"""The sampled reference gap refuses what it cannot trust and stays inside its stated bound.

``tolerance_arena.assembly.sample_truth`` places two meshes with its own numpy rigid transforms and
takes the nearest pair of surface samples with a KD-tree. It never calls the kernel's distance
query. These tests need no CAD kernel: every solid here is a mesh built in numpy, so each one has a
closed-form gap to compare with.
"""

from __future__ import annotations

import math

import numpy as np
import pytest
from scipy.spatial import cKDTree

from tolerance_arena.assembly import sample_truth as st
from tolerance_arena.assembly import types as t

CUBE_VERTICES = np.array(
    [(x, y, z) for x in (0.0, 1.0) for y in (0.0, 1.0) for z in (0.0, 1.0)], dtype=float
)
CUBE_TRIANGLES = np.array(
    [
        (0, 1, 3), (0, 3, 2),  # x = 0
        (4, 6, 7), (4, 7, 5),  # x = 1
        (0, 4, 5), (0, 5, 1),  # y = 0
        (2, 3, 7), (2, 7, 6),  # y = 1
        (0, 2, 6), (0, 6, 4),  # z = 0
        (1, 5, 7), (1, 7, 3),  # z = 1
    ],
    dtype=np.int64,
)  # fmt: skip


def cube(size: float = 1.0, at: tuple[float, float, float] = (0.0, 0.0, 0.0)) -> st.Mesh:
    return st.Mesh(CUBE_VERTICES * size + np.array(at), CUBE_TRIANGLES.copy())


def box(low: tuple[float, float, float], high: tuple[float, float, float]) -> st.Mesh:
    scale = np.array(high) - np.array(low)
    return st.Mesh(CUBE_VERTICES * scale + np.array(low), CUBE_TRIANGLES.copy())


def joint(**changes):
    values = dict(
        id="hinge",
        kind="revolute",
        fixed_part="post",
        moving_part="flap",
        axis=(0.0, 0.0, 1.0),
        origin_mm=(10.0, 0.0, 0.0),
        range=(0.0, 90.0),
    )
    values.update(changes)
    return t.JointSpec(**values)


def deviation(**changes):
    values = dict(id="shift", part="flap", direction=(1.0, 0.0, 0.0), range_mm=(-2.0, 2.0))
    values.update(changes)
    return t.DeviationSpec(**values)


def close(got, want, tol=1e-9):
    return np.allclose(
        np.asarray(got, dtype=float), np.asarray(want, dtype=float), atol=tol, rtol=0
    )


# --- the mesh ---------------------------------------------------------------------------------


def test_a_valid_mesh_keeps_its_arrays_read_only():
    mesh = cube()
    assert mesh.vertices.shape == (8, 3)
    assert mesh.triangles.shape == (12, 3)
    assert not mesh.vertices.flags.writeable
    assert not mesh.triangles.flags.writeable
    assert math.isclose(mesh.area(), 6.0, abs_tol=1e-12)


def test_a_mesh_copies_its_input_so_the_caller_cannot_edit_it_later():
    vertices = CUBE_VERTICES.copy()
    mesh = st.Mesh(vertices, CUBE_TRIANGLES.copy())
    vertices[:] = 99.0
    assert close(mesh.vertices, CUBE_VERTICES)


@pytest.mark.parametrize(
    ("vertices", "triangles", "word"),
    [
        (np.zeros((0, 3)), np.zeros((0, 3), dtype=int), "vertices"),
        (CUBE_VERTICES, np.zeros((0, 3), dtype=int), "triangles"),
        (CUBE_VERTICES[:, :2], CUBE_TRIANGLES, "vertices"),
        (CUBE_VERTICES, CUBE_TRIANGLES[:, :2], "triangles"),
        (CUBE_VERTICES.astype(bool), CUBE_TRIANGLES, "vertices"),
        (CUBE_VERTICES, CUBE_TRIANGLES.astype(float), "triangles"),
        (CUBE_VERTICES, CUBE_TRIANGLES + 100, "triangles"),
        (CUBE_VERTICES, CUBE_TRIANGLES - 1, "triangles"),
        (CUBE_VERTICES, CUBE_TRIANGLES + 1, "triangles"),
        (np.zeros((8, 3)), CUBE_TRIANGLES, "area"),
        ("not an array", CUBE_TRIANGLES, "vertices"),
    ],
)
def test_a_malformed_mesh_is_refused_with_the_field_named(vertices, triangles, word):
    with pytest.raises(st.SampleTruthError, match=word):
        st.Mesh(vertices, triangles)


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
def test_a_mesh_with_a_non_finite_vertex_is_refused(bad):
    vertices = CUBE_VERTICES.copy()
    vertices[3, 1] = bad
    with pytest.raises(st.SampleTruthError, match="finite"):
        st.Mesh(vertices, CUBE_TRIANGLES)


# --- the numpy rigid transform ----------------------------------------------------------------


def test_a_rotation_about_z_turns_x_into_y_and_keeps_the_origin_fixed():
    rigid = st.rotation_about((0.0, 0.0, 1.0), (0.0, 0.0, 0.0), 90.0)
    assert close(rigid.apply(np.array([[1.0, 0.0, 0.0]])), [[0.0, 1.0, 0.0]])
    about = st.rotation_about((0.0, 0.0, 1.0), (10.0, 5.0, 0.0), 90.0)
    assert close(about.apply(np.array([[10.0, 5.0, 3.0]])), [[10.0, 5.0, 3.0]])
    assert close(about.apply(np.array([[11.0, 5.0, 0.0]])), [[10.0, 6.0, 0.0]])


def test_a_rotation_about_a_tilted_axis_matches_rodrigues_by_hand():
    axis = (0.6, 0.0, 0.8)
    rigid = st.rotation_about(axis, (0.0, 0.0, 0.0), 180.0)
    point = np.array([[1.0, 2.0, 3.0]])
    along = np.dot(point[0], axis) * np.array(axis)
    assert close(rigid.apply(point)[0], 2.0 * along - point[0])


@pytest.mark.parametrize("axis", [(0.0, 0.0, 2.0), (0.0, 0.0, 0.0), (0.6, 0.0, 0.7)])
def test_a_rotation_axis_that_is_not_a_unit_vector_is_refused(axis):
    with pytest.raises(st.SampleTruthError, match="unit vector"):
        st.rotation_about(axis, (0.0, 0.0, 0.0), 10.0)


@pytest.mark.parametrize(
    ("axis", "origin", "angle"),
    [
        ((0.0, 0.0, 1.0), (0.0, math.nan, 0.0), 10.0),
        ((0.0, 0.0, 1.0), (0.0, 0.0, 0.0), math.inf),
        ((0.0, 0.0, 1.0), (0.0, 0.0, 0.0), True),
        ((0.0, 0.0, 1.0), (0.0, 0.0), 10.0),
        ((math.nan, 0.0, 1.0), (0.0, 0.0, 0.0), 10.0),
        ("z", (0.0, 0.0, 0.0), 10.0),
    ],
)
def test_a_malformed_rotation_is_refused(axis, origin, angle):
    with pytest.raises(st.SampleTruthError, match="rotation"):
        st.rotation_about(axis, origin, angle)


def test_a_translation_moves_every_point_by_the_vector():
    rigid = st.translation_by((1.0, -2.0, 3.0))
    assert close(rigid.apply(np.zeros((2, 3))), [[1.0, -2.0, 3.0], [1.0, -2.0, 3.0]])
    with pytest.raises(st.SampleTruthError, match="translation"):
        st.translation_by((1.0, math.nan, 0.0))


def test_a_rigid_transform_refuses_a_matrix_that_is_not_a_rotation():
    with pytest.raises(st.SampleTruthError, match="rotation"):
        st.Rigid(2.0 * np.eye(3), np.zeros(3))
    with pytest.raises(st.SampleTruthError, match="rotation"):
        st.Rigid(np.diag([1.0, 1.0, -1.0]), np.zeros(3))
    with pytest.raises(st.SampleTruthError, match="rotation"):
        st.Rigid(np.full((3, 3), math.nan), np.zeros(3))
    with pytest.raises(st.SampleTruthError, match="translation"):
        st.Rigid(np.eye(3), np.array([0.0, math.inf, 0.0]))
    with pytest.raises(st.SampleTruthError, match="rotation"):
        st.Rigid(np.eye(4), np.zeros(3))


@pytest.mark.parametrize("error", [1e-6, 1e-8])
def test_a_matrix_that_is_slightly_off_a_rotation_is_refused_but_rounding_noise_is_not(error):
    skewed = np.eye(3)
    skewed[0, 1] = error
    with pytest.raises(st.SampleTruthError, match="orthonormal"):
        st.Rigid(skewed, np.zeros(3))
    with pytest.raises(st.SampleTruthError, match="orthonormal"):
        st.Rigid((1.0 + error) * np.eye(3), np.zeros(3))
    st.Rigid(np.eye(3) * (1.0 + 1e-12), np.zeros(3))


@pytest.mark.parametrize(
    "bad",
    [
        np.array([["1.0", "2.0", "3.0"]]),
        np.array([[True, False, True]]),
        np.array([[1, 2, 3]], dtype=object),
    ],
    ids=["strings", "booleans", "objects"],
)
def test_points_that_are_not_numbers_are_refused_even_when_numpy_could_convert_them(bad):
    with pytest.raises(st.SampleTruthError, match="must hold numbers"):
        st.IDENTITY.apply(bad)


def test_then_applies_the_first_transform_first_and_inverse_undoes_it():
    turn = st.rotation_about((0.0, 0.0, 1.0), (0.0, 0.0, 0.0), 90.0)
    shift = st.translation_by((1.0, 0.0, 0.0))
    point = np.array([[1.0, 0.0, 0.0]])
    assert close(shift.then(turn).apply(point), [[0.0, 2.0, 0.0]])
    assert close(turn.then(shift).apply(point), [[1.0, 1.0, 0.0]])
    both = shift.then(turn)
    assert close(both.inverse().apply(both.apply(point)), point)


# --- the placement rule of the contract -------------------------------------------------------


def test_the_moving_part_is_placed_with_its_deviation_first_and_the_motion_second():
    spec, dev = joint(), deviation(part="flap")
    rigid = st.place(spec, dev, "flap", q=90.0, delta=1.0)
    # The point (11, 0, 0) is shifted to (12, 0, 0), then turned 90 degrees about (10, 0, 0).
    assert close(rigid.apply(np.array([[11.0, 0.0, 0.0]])), [[10.0, 2.0, 0.0]])
    # The other order would give (10, 1, 0) + (1, 0, 0) = (11, 1, 0).
    assert not close(rigid.apply(np.array([[11.0, 0.0, 0.0]])), [[11.0, 1.0, 0.0]])


def test_the_fixed_part_is_placed_with_its_deviation_only():
    spec = joint()
    on_fixed = st.place(spec, deviation(part="post"), "post", q=45.0, delta=1.5)
    assert close(on_fixed.apply(np.zeros((1, 3))), [[1.5, 0.0, 0.0]])
    on_moving = st.place(spec, deviation(part="flap"), "post", q=45.0, delta=1.5)
    assert close(on_moving.apply(np.array([[3.0, 4.0, 5.0]])), [[3.0, 4.0, 5.0]])


def test_a_moving_part_whose_deviation_sits_on_the_fixed_part_only_moves_with_the_joint():
    spec = joint()
    rigid = st.place(spec, deviation(part="post"), "flap", q=90.0, delta=1.5)
    assert close(rigid.apply(np.array([[11.0, 0.0, 0.0]])), [[10.0, 1.0, 0.0]])


def test_a_prismatic_joint_translates_after_the_deviation():
    spec = joint(kind="prismatic", axis=(0.0, 1.0, 0.0), range=(0.0, 40.0))
    dev = deviation(part="flap", direction=(0.0, 0.0, 1.0))
    rigid = st.place(spec, dev, "flap", q=12.5, delta=-1.0)
    assert close(rigid.apply(np.zeros((1, 3))), [[0.0, 12.5, -1.0]])


@pytest.mark.parametrize("q", [-0.001, 90.001, math.nan, math.inf, True, "45"])
def test_a_joint_value_outside_its_range_or_malformed_is_refused_never_clamped(q):
    with pytest.raises(st.SampleTruthError, match="joint value"):
        st.place(joint(), deviation(), "flap", q=q, delta=0.0)


@pytest.mark.parametrize("delta", [-2.001, 2.001, math.nan, -math.inf, False, None])
def test_a_deviation_outside_its_range_or_malformed_is_refused_never_clamped(delta):
    with pytest.raises(st.SampleTruthError, match="deviation"):
        st.place(joint(), deviation(), "flap", q=10.0, delta=delta)


def test_the_range_ends_are_valid_poses():
    st.place(joint(), deviation(), "flap", q=0.0, delta=-2.0)
    st.place(joint(), deviation(), "flap", q=90.0, delta=2.0)


def test_a_part_that_is_neither_fixed_nor_moving_is_refused():
    with pytest.raises(st.SampleTruthError, match="stranger"):
        st.place(joint(), deviation(), "stranger", q=10.0, delta=0.0)


# --- the settings and their error bound -------------------------------------------------------


def test_the_error_bound_is_twice_the_tessellation_plus_twice_the_covering_radius():
    settings = st.SamplingSettings(tessellation_tolerance_mm=0.005, spacing_mm=0.06)
    radius = 0.06 / math.sqrt(3.0)
    assert math.isclose(settings.covering_radius_mm, radius, rel_tol=1e-12)
    assert math.isclose(settings.error_bound_mm, 2 * 0.005 + 2 * radius, rel_tol=1e-12)


@pytest.mark.parametrize(
    "bad",
    [0.0, -0.001, math.nan, math.inf, True, "0.01", None, st.MAX_TESSELLATION_TOLERANCE_MM * 1.01],
)
def test_a_tessellation_tolerance_that_is_not_a_small_positive_number_is_refused(bad):
    with pytest.raises(st.SampleTruthError, match="tessellation_tolerance_mm"):
        st.SamplingSettings(tessellation_tolerance_mm=bad, spacing_mm=0.05)


@pytest.mark.parametrize(
    "bad", [0.0, -0.05, math.nan, math.inf, False, "0.05", None, st.MAX_SPACING_MM * 1.01]
)
def test_a_spacing_that_is_not_a_small_positive_number_is_refused(bad):
    with pytest.raises(st.SampleTruthError, match="spacing_mm"):
        st.SamplingSettings(tessellation_tolerance_mm=0.005, spacing_mm=bad)


def test_the_largest_allowed_settings_are_accepted():
    st.SamplingSettings(
        tessellation_tolerance_mm=st.MAX_TESSELLATION_TOLERANCE_MM, spacing_mm=st.MAX_SPACING_MM
    )


# --- the lattice of surface samples -----------------------------------------------------------


def right_triangle(legs: tuple[float, float] = (3.0, 4.0)) -> st.Mesh:
    vertices = np.array([(0.0, 0.0, 0.0), (legs[0], 0.0, 0.0), (0.0, legs[1], 0.0)])
    return st.Mesh(vertices, np.array([(0, 1, 2)]))


def test_a_triangle_is_cut_into_rows_parallel_to_its_longest_edge():
    spacing = 1.0
    samples = st.sample_surface(right_triangle(), spacing)
    radius = spacing / math.sqrt(3.0)
    row_gap, step = radius / math.sqrt(2.0), radius * math.sqrt(2.0)
    # The hypotenuse runs from (3, 0) to (0, 4); its third corner (0, 0) is 2.4 mm above it.
    rows = math.ceil(2.4 / row_gap)
    assert rows == 6
    widths = [5.0 * (1.0 - j / rows) for j in range(rows)]
    expected = 1 + sum(math.ceil(width / step) + 1 for width in widths)
    assert len(samples) == expected
    for corner in right_triangle().vertices:
        assert np.min(np.linalg.norm(samples - corner, axis=1)) < 1e-12


def test_every_mesh_vertex_is_one_of_the_samples():
    mesh = cube()
    samples = st.sample_surface(mesh, 0.3)
    for vertex in mesh.vertices:
        assert np.min(np.linalg.norm(samples - vertex, axis=1)) < 1e-12


def test_the_samples_lie_on_the_surface_and_include_the_face_interior():
    samples = st.sample_surface(right_triangle((10.0, 10.0)), 0.5)
    assert np.allclose(samples[:, 2], 0.0)
    assert np.all(samples[:, 0] + samples[:, 1] <= 10.0 + 1e-9)
    inside = samples[(samples[:, 0] > 0.1) & (samples[:, 1] > 0.1) & (samples.sum(axis=1) < 9.9)]
    assert len(inside) > 100


def test_a_triangle_whose_edges_are_short_keeps_only_its_three_corners():
    samples = st.sample_surface(right_triangle((0.3, 0.4)), 1.0)
    assert samples.shape == (3, 3)


def test_every_point_of_a_random_triangle_lies_within_the_covering_radius_of_a_sample():
    rng = np.random.default_rng(20261202)
    spacing = 0.7
    radius = spacing / math.sqrt(3.0)
    worst = 0.0
    for _ in range(60):
        corners = rng.uniform(-5.0, 5.0, size=(3, 3))
        if rng.random() < 0.5:  # a sliver with one obtuse corner
            corners[2] = corners[0] + 0.5 * (corners[1] - corners[0]) + rng.normal(0, 0.05, 3)
        mesh = st.Mesh(corners, np.array([(0, 1, 2)]))
        samples = st.sample_surface(mesh, spacing)
        weights = rng.dirichlet(np.ones(3), size=4000)
        probes = weights @ corners
        nearest = cKDTree(samples).query(probes)[0]
        worst = max(worst, float(nearest.max()))
    assert worst <= radius + 1e-9
    assert worst > 0.3 * radius  # the probe is dense enough to come close to the bound


def test_the_sample_count_is_capped_before_the_arrays_grow(monkeypatch):
    needed = len(st.sample_surface(right_triangle(), 1.0))
    monkeypatch.setattr(st, "MAX_SAMPLES", needed - 1)
    with pytest.raises(st.SampleTruthError, match="samples"):
        st.sample_surface(right_triangle(), 1.0)
    monkeypatch.setattr(st, "MAX_SAMPLES", needed)
    assert len(st.sample_surface(right_triangle(), 1.0)) == needed


def test_a_sliver_costs_samples_in_proportion_to_its_length_not_its_square():
    sliver = st.Mesh(
        np.array([(0.0, 0.0, 0.0), (60.0, 0.0, 0.0), (0.0, 0.2, 0.0)]), np.array([(0, 1, 2)])
    )
    assert len(st.sample_surface(sliver, 0.1)) < 5000
    # A lattice cut by its longest edge would need (60 / 0.1) ** 2 / 2 = 180 000 samples.


@pytest.mark.parametrize("bad", [0.0, -1.0, math.nan, math.inf, True, "1"])
def test_a_spacing_that_is_not_positive_and_finite_is_refused_when_sampling(bad):
    with pytest.raises(st.SampleTruthError, match="spacing_mm"):
        st.sample_surface(right_triangle(), bad)


def test_a_spacing_that_needs_more_rows_than_the_cap_is_refused_before_they_are_allocated():
    # The 3-4-5 triangle is 2.4 mm high, so this spacing asks for about 13 million rows, just over
    # the cap of 12 million. The refusal must come from the row count, not from the later total.
    with pytest.raises(st.SampleTruthError, match="would be needed"):
        st.sample_surface(right_triangle(), 4.5e-7)


# --- the sampled gap --------------------------------------------------------------------------

SETTINGS = st.SamplingSettings(tessellation_tolerance_mm=0.005, spacing_mm=0.08)


def surface(mesh: st.Mesh, settings: st.SamplingSettings = SETTINGS) -> st.PartSurface:
    return st.PartSurface(mesh, settings)


def test_two_unit_cubes_one_and_a_half_millimetres_apart_read_exactly_that():
    result = st.reference_gap(
        surface(cube()), surface(cube()), st.IDENTITY, st.translation_by((2.5, 0.0, 0.0))
    )
    assert math.isclose(result.gap_mm, 1.5, abs_tol=1e-9)
    assert math.isclose(result.point_on_fixed_mm[0], 1.0, abs_tol=1e-9)
    assert math.isclose(result.point_on_moving_mm[0], 2.5, abs_tol=1e-9)


def random_mesh(rng: np.random.Generator, count: int = 6) -> st.Mesh:
    vertices = rng.uniform(-1.5, 1.5, size=(3 * count, 3))
    return st.Mesh(vertices, np.arange(3 * count).reshape(count, 3))


def test_the_gap_equals_the_brute_force_minimum_over_both_placed_clouds():
    rng = np.random.default_rng(7)
    coarse = st.SamplingSettings(tessellation_tolerance_mm=0.005, spacing_mm=0.25)
    for _ in range(5):
        fixed_mesh, moving_mesh = random_mesh(rng), random_mesh(rng)
        axis = rng.normal(size=3)
        axis = tuple(axis / np.linalg.norm(axis))
        fixed_pose = st.rotation_about(axis, (0.2, -0.1, 0.4), 33.0).then(
            st.translation_by((4.0, 0.0, 0.0))
        )
        moving_pose = st.rotation_about(axis, (1.0, 1.0, 0.0), -71.0).then(
            st.translation_by((-3.0, 1.0, 2.0))
        )
        got = st.reference_gap(
            surface(fixed_mesh, coarse), surface(moving_mesh, coarse), fixed_pose, moving_pose
        )
        first = fixed_pose.apply(st.sample_surface(fixed_mesh, 0.25))
        second = moving_pose.apply(st.sample_surface(moving_mesh, 0.25))
        brute = np.linalg.norm(first[:, None, :] - second[None, :, :], axis=2).min()
        assert math.isclose(got.gap_mm, float(brute), abs_tol=1e-9)
        # The witnesses are the pair that realises the gap, in the world frame.
        assert math.isclose(
            float(
                np.linalg.norm(np.array(got.point_on_fixed_mm) - np.array(got.point_on_moving_mm))
            ),
            got.gap_mm,
            abs_tol=1e-9,
        )


def test_the_gap_does_not_change_when_both_parts_move_by_the_same_rigid_transform():
    base = st.reference_gap(
        surface(cube()), surface(cube()), st.IDENTITY, st.translation_by((2.5, 0.0, 0.0))
    )
    world = st.rotation_about((0.6, 0.0, 0.8), (3.0, 1.0, 0.0), 37.0)
    moved = st.reference_gap(
        surface(cube()),
        surface(cube()),
        world,
        st.translation_by((2.5, 0.0, 0.0)).then(world),
    )
    assert math.isclose(moved.gap_mm, base.gap_mm, abs_tol=1e-9)


def test_a_face_interior_is_sampled_so_a_probe_above_it_reads_the_height_not_the_corner():
    plate = st.Mesh(
        np.array([(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (0.0, 10.0, 0.0)]), np.array([(0, 1, 2)])
    )
    probe = st.Mesh(
        np.array([(2.99, 3.0, 1.0), (3.01, 3.0, 1.0), (3.0, 3.01, 1.0)]), np.array([(0, 1, 2)])
    )
    result = st.reference_gap(surface(plate), surface(probe), st.IDENTITY, st.IDENTITY)
    assert 1.0 <= result.gap_mm <= 1.0 + SETTINGS.error_bound_mm
    assert result.gap_mm < 1.001  # the nearest corner of the plate is 3.3 mm away


def test_a_part_surface_must_share_its_settings_with_the_other_part():
    other = st.SamplingSettings(tessellation_tolerance_mm=0.005, spacing_mm=0.1)
    with pytest.raises(st.SampleTruthError, match="settings"):
        st.reference_gap(surface(cube()), surface(cube(), other), st.IDENTITY, st.IDENTITY)


def test_a_part_surface_refuses_something_that_is_not_a_mesh_or_not_sampling_settings():
    with pytest.raises(st.SampleTruthError, match="needs a Mesh"):
        st.PartSurface("cube", SETTINGS)
    with pytest.raises(st.SampleTruthError, match="needs a Mesh"):
        st.PartSurface(cube().vertices, SETTINGS)
    with pytest.raises(st.SampleTruthError, match="SamplingSettings"):
        st.PartSurface(cube(), 0.08)
    with pytest.raises(st.SampleTruthError, match="SamplingSettings"):
        st.PartSurface(cube(), (0.005, 0.08))


def test_a_search_that_finds_no_sample_inside_its_bound_is_refused_not_read_as_far():
    tree = st.cKDTree(np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0]]))
    points = np.array([[5.0, 0.0, 0.0], [6.0, 0.0, 0.0]])
    with pytest.raises(st.SampleTruthError, match="bound"):
        st._nearest_pair(tree, points, 1.0)
    with pytest.raises(st.SampleTruthError, match="bound"):
        st._nearest_pair(tree, points[:0], 4.1)
    distance, moving_index, fixed_index = st._nearest_pair(tree, points, 4.1)
    assert (moving_index, fixed_index) == (0, 1)
    assert math.isclose(distance, 4.0, abs_tol=1e-12)


def pose_gap(fixed, moving, spec, dev, q, delta):
    return st.reference_pose_gap(surface(fixed), surface(moving), spec, dev, q, delta)


def test_a_prismatic_pose_gap_closes_by_the_joint_value():
    spec = joint(kind="prismatic", axis=(1.0, 0.0, 0.0), origin_mm=(0.0, 0.0, 0.0), range=(0, 4))
    for q in (0.0, 1.25, 4.0):
        got = pose_gap(cube(at=(5.0, 0.0, 0.0)), cube(), spec, deviation(part="post"), q, 0.0)
        assert math.isclose(got.gap_mm, 4.0 - q, abs_tol=1e-9)


def test_a_revolute_pose_gap_applies_the_deviation_before_the_rotation():
    arm = box((2.0, -0.5, 0.0), (12.0, 0.5, 1.0))
    stop = box((-3.0, 14.0, 0.0), (3.0, 16.0, 1.0))
    spec = joint(origin_mm=(0.0, 0.0, 0.0), range=(0.0, 90.0))
    along_x = deviation(part="flap", direction=(1.0, 0.0, 0.0), range_mm=(-1.0, 1.0))
    got = pose_gap(stop, arm, spec, along_x, 90.0, 1.0)
    # Shifted first to x in [3, 13], then turned onto +y: the tip reaches y = 13, a gap of 1.
    assert math.isclose(got.gap_mm, 1.0, abs_tol=1e-6)
    # Turned first and shifted after, the tip would stay at y = 12 and the gap would be 2.
    unshifted = pose_gap(stop, arm, spec, along_x, 90.0, 0.0)
    assert math.isclose(unshifted.gap_mm, 2.0, abs_tol=1e-6)


def test_a_deviation_on_the_fixed_part_moves_the_stop_not_the_arm():
    arm = box((2.0, -0.5, 0.0), (12.0, 0.5, 1.0))
    stop = box((-3.0, 14.0, 0.0), (3.0, 16.0, 1.0))
    spec = joint(origin_mm=(0.0, 0.0, 0.0), range=(0.0, 90.0))
    along_y = deviation(part="post", direction=(0.0, 1.0, 0.0), range_mm=(-1.0, 1.0))
    got = pose_gap(stop, arm, spec, along_y, 90.0, -0.75)
    assert math.isclose(got.gap_mm, 1.25, abs_tol=1e-6)


def test_a_pose_outside_the_ranges_is_refused_before_any_sampling_work():
    arm, stop = cube(), cube(at=(5.0, 0.0, 0.0))
    spec = joint(kind="prismatic", axis=(1.0, 0.0, 0.0), range=(0, 4))
    dev = deviation(part="post")
    with pytest.raises(st.SampleTruthError, match="joint value"):
        pose_gap(stop, arm, spec, dev, 4.5, 0.0)
    with pytest.raises(st.SampleTruthError, match="deviation"):
        pose_gap(stop, arm, spec, dev, 1.0, 2.5)


# --- the error bound against closed forms -----------------------------------------------------


def cylinder_mesh(
    radius: float, height: float, tolerance: float, center_xy: tuple[float, float], phase: float
) -> st.Mesh:
    """A vertical cylinder as an inscribed prism whose chord sag stays within ``tolerance``."""
    segments = max(8, math.ceil(math.pi / math.acos(1.0 - tolerance / radius)))
    angles = phase + 2.0 * math.pi * np.arange(segments) / segments
    ring = np.stack(
        [center_xy[0] + radius * np.cos(angles), center_xy[1] + radius * np.sin(angles)], axis=1
    )
    bottom = np.column_stack([ring, np.zeros(segments)])
    top = np.column_stack([ring, np.full(segments, height)])
    centers = np.array([(*center_xy, 0.0), (*center_xy, height)])
    vertices = np.vstack([bottom, top, centers])
    triangles = []
    for k in range(segments):
        a, b = k, (k + 1) % segments
        triangles += [(a, b, segments + b), (a, segments + b, segments + a)]
        triangles += [(2 * segments, b, a), (2 * segments + 1, segments + a, segments + b)]
    return st.Mesh(vertices, np.array(triangles))


CLOSED_FORM = st.SamplingSettings(tessellation_tolerance_mm=0.01, spacing_mm=0.1)


@pytest.mark.parametrize("phase", [0.0, 0.5, 1.3])
def test_two_parallel_cylinders_agree_with_the_closed_form_inside_the_stated_bound(phase):
    first = cylinder_mesh(4.0, 4.0, 0.01, (0.0, 0.0), 0.0)
    second = cylinder_mesh(2.5, 4.0, 0.01, (0.0, 0.0), phase)
    for center_distance in (7.0, 7.5, 9.3):
        got = st.reference_gap(
            st.PartSurface(first, CLOSED_FORM),
            st.PartSurface(second, CLOSED_FORM),
            st.IDENTITY,
            st.translation_by((center_distance, 0.0, 0.0)),
        )
        exact = center_distance - 4.0 - 2.5
        error = got.gap_mm - exact
        assert -2 * 0.01 <= error <= CLOSED_FORM.error_bound_mm
        assert error >= 0.0  # inscribed prisms sit inside the cylinders, so the gap only grows


def test_a_box_and_a_cylinder_agree_with_the_closed_form_in_a_tilted_frame():
    wall = box((-10.0, -10.0, 0.0), (10.0, 0.0, 4.0))
    pin = cylinder_mesh(1.5, 4.0, 0.01, (2.0, 3.5), 0.4)
    exact = 3.5 - 1.5  # the pin axis is 3.5 mm from the wall face y = 0
    tilt = st.rotation_about((0.0, 0.0, 1.0), (1.0, 2.0, 0.0), 29.0).then(
        st.translation_by((0.0, 0.0, 0.5))
    )
    for pose in (st.IDENTITY, tilt):
        got = st.reference_gap(
            st.PartSurface(wall, CLOSED_FORM), st.PartSurface(pin, CLOSED_FORM), pose, pose
        )
        assert -2 * 0.01 <= got.gap_mm - exact <= CLOSED_FORM.error_bound_mm


def test_the_bound_depends_on_the_spacing_a_coarse_lattice_breaks_the_fine_bound():
    first = cylinder_mesh(4.0, 4.0, 0.01, (0.0, 0.0), 0.0)
    second = cylinder_mesh(2.5, 4.0, 0.01, (0.0, 0.0), 0.0)
    pose = st.translation_by((7.5, 0.0, 0.61))  # the nearest pair is at a height with no vertex
    got = st.reference_gap(
        st.PartSurface(first, CLOSED_FORM), st.PartSurface(second, CLOSED_FORM), st.IDENTITY, pose
    )
    assert 0.0 <= got.gap_mm - 1.0 <= CLOSED_FORM.error_bound_mm
    coarse_first = st.sample_surface(first, 5.0)
    coarse_second = pose.apply(st.sample_surface(second, 5.0))
    pairs = np.linalg.norm(coarse_first[:, None, :] - coarse_second[None, :, :], axis=2)
    assert float(pairs.min()) - 1.0 > CLOSED_FORM.error_bound_mm


# --- the module stays free of the kernel ------------------------------------------------------


def test_the_reference_module_imports_no_cad_library():
    import ast
    import inspect

    tree = ast.parse(inspect.getsource(st))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert imported <= {
        "__future__",
        "math",
        "dataclasses",
        "itertools",
        "typing",
        "numpy",
        "scipy",
        "tolerance_arena",
    }
    assert not {"build123d", "OCP", "cadquery"} & imported


# --- the bounding-box pre-filter --------------------------------------------------------------


def triangle_at(
    x: float, y: float, z: float, size: float = 0.4
) -> list[tuple[float, float, float]]:
    return [(x, y, z), (x + size, y, z), (x, y + size, z)]


def test_a_moving_sample_far_from_the_fixed_surface_still_gives_the_exact_gap():
    # The fixed part is two small triangles 20 mm apart, so most of the space between them is empty.
    fixed_vertices = np.array(triangle_at(0.0, 0.0, 0.0) + triangle_at(20.0, 0.0, 0.0))
    fixed_mesh = st.Mesh(fixed_vertices, np.array([(0, 1, 2), (3, 4, 5)]))
    moving_mesh = st.Mesh(np.array(triangle_at(10.0, 8.0, 0.0)), np.array([(0, 1, 2)]))
    coarse = st.SamplingSettings(tessellation_tolerance_mm=0.005, spacing_mm=0.25)
    got = st.reference_gap(
        surface(fixed_mesh, coarse), surface(moving_mesh, coarse), st.IDENTITY, st.IDENTITY
    )
    first = st.sample_surface(fixed_mesh, 0.25)
    second = st.sample_surface(moving_mesh, 0.25)
    brute = np.linalg.norm(first[:, None, :] - second[None, :, :], axis=2).min()
    assert math.isclose(got.gap_mm, float(brute), abs_tol=1e-9)
    assert got.gap_mm > 12.0


@pytest.mark.parametrize("pilot", [1, 64])
def test_the_coarse_prefilter_keeps_every_sample_the_search_could_need(pilot, monkeypatch):
    # With one pilot sample the pilot bound is loose; the result must still be the exact minimum.
    monkeypatch.setattr(st, "PILOT_COARSE_SAMPLES", pilot)
    rng = np.random.default_rng(11)
    coarse = st.SamplingSettings(tessellation_tolerance_mm=0.005, spacing_mm=0.25)
    for _ in range(4):
        fixed_mesh, moving_mesh = random_mesh(rng, 3), random_mesh(rng, 3)
        pose = st.translation_by(tuple(rng.uniform(-6.0, 6.0, size=3)))
        got = st.reference_gap(
            surface(fixed_mesh, coarse), surface(moving_mesh, coarse), st.IDENTITY, pose
        )
        first = st.sample_surface(fixed_mesh, 0.25)
        second = pose.apply(st.sample_surface(moving_mesh, 0.25))
        brute = np.linalg.norm(first[:, None, :] - second[None, :, :], axis=2).min()
        assert math.isclose(got.gap_mm, float(brute), abs_tol=1e-9)


@pytest.mark.parametrize("level", range(len(st.LEVEL_SPACINGS_MM)))
def test_a_closest_pair_in_a_hole_of_the_coarse_samples_is_found_beside_a_better_aligned_pair(
    level,
):
    # The moving part is a large triangle. One fixed speck stands under a corner of it at 0.08 mm,
    # where the coarse samples are perfectly aligned. A second speck stands 0.05 mm below the
    # point of the triangle that is farthest from every sample of one coarse level. The closest
    # pair is at the second speck, but the coarse samples around it are the worst aligned ones,
    # so a search that prunes a level too tightly, or that looks too close around the survivors
    # of the level above, never reaches it.
    settings = st.SamplingSettings(tessellation_tolerance_mm=0.005, spacing_mm=0.02)
    moving_mesh = st.Mesh(
        np.array([(0.0, 0.0, 0.0), (6.0, 0.0, 0.0), (0.0, 6.0, 0.0)]), np.array([(0, 1, 2)])
    )
    spacing = st.LEVEL_SPACINGS_MM[level]
    coarse = st.sample_surface(moving_mesh, spacing)
    xs, ys = np.meshgrid(np.arange(1.0, 3.0, 0.02), np.arange(1.0, 3.0, 0.02))
    candidates = np.column_stack([xs.ravel(), ys.ravel(), np.zeros(xs.size)])
    distance_to_coarse = cKDTree(coarse).query(candidates)[0]
    hole = candidates[int(distance_to_coarse.argmax())]
    assert distance_to_coarse.max() > 0.5 * spacing / math.sqrt(3.0)  # a real hole at this level
    fine = st.sample_surface(moving_mesh, 0.02)
    below_hole = fine[int(cKDTree(fine).query(hole)[1])] - np.array([0.0, 0.0, 0.05])

    def speck(at: np.ndarray) -> np.ndarray:
        return np.array([at, at + (0.01, 0.0, 0.0), at + (0.0, 0.01, 0.0)])

    fixed_mesh = st.Mesh(
        np.vstack([speck(below_hole), speck(np.array([0.0, 0.0, -0.08]))]),
        np.array([(0, 1, 2), (3, 4, 5)]),
    )
    got = st.reference_gap(
        surface(fixed_mesh, settings), surface(moving_mesh, settings), st.IDENTITY, st.IDENTITY
    )
    first = st.sample_surface(fixed_mesh, 0.02)
    second = st.sample_surface(moving_mesh, 0.02)
    brute = float(cKDTree(first).query(second)[0].min())
    assert brute < 0.08 - 0.02  # the closest pair is the one in the hole, not the aligned corner
    assert math.isclose(got.gap_mm, brute, abs_tol=1e-9)
