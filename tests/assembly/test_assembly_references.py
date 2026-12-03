# SPDX-License-Identifier: EUPL-1.2
"""The closed-form reference distances of the assembly families, checked against hand values.

``assembly.references`` is pure Python. Every expected number below is worked out on paper (3-4-5
triangles, a gap along one axis, a symmetric diamond), so these tests guard the formulas without
the kernel. ``test_assembly_families_native.py`` compares the same formulas with the kernel.
"""

from __future__ import annotations

import math

import pytest

from tolerance_arena.assembly import references as r

SQRT2 = math.sqrt(2.0)


def test_a_point_inside_a_box_is_at_distance_zero():
    assert r.point_box_distance_mm((1.0, 1.0), (0.0, 4.0), (0.0, 2.0)) == 0.0


def test_a_point_on_the_boundary_of_a_box_is_at_distance_zero():
    assert r.point_box_distance_mm((4.0, 1.0), (0.0, 4.0), (0.0, 2.0)) == 0.0


def test_a_point_beside_a_face_measures_along_one_axis():
    assert r.point_box_distance_mm((7.0, 1.0), (0.0, 4.0), (0.0, 2.0)) == 3.0
    assert r.point_box_distance_mm((-2.0, 1.0), (0.0, 4.0), (0.0, 2.0)) == 2.0
    assert r.point_box_distance_mm((1.0, 6.0), (0.0, 4.0), (0.0, 2.0)) == 4.0
    assert r.point_box_distance_mm((1.0, -5.0), (0.0, 4.0), (0.0, 2.0)) == 5.0


def test_a_point_beyond_a_corner_measures_to_the_corner():
    assert r.point_box_distance_mm((7.0, 6.0), (0.0, 4.0), (0.0, 2.0)) == 5.0


def test_a_point_and_a_segment():
    start, end = (0.0, 0.0), (4.0, 0.0)
    assert r.point_segment_distance_mm((2.0, 3.0), start, end) == 3.0
    assert r.point_segment_distance_mm((7.0, 4.0), start, end) == 5.0
    assert r.point_segment_distance_mm((-3.0, 4.0), start, end) == 5.0
    assert r.point_segment_distance_mm((2.0, 0.0), start, end) == 0.0


def test_a_degenerate_segment_is_a_point():
    assert r.point_segment_distance_mm((3.0, 4.0), (0.0, 0.0), (0.0, 0.0)) == 5.0


def test_crossing_segments_are_at_distance_zero():
    assert r.segment_distance_mm((0.0, 0.0), (4.0, 4.0), (0.0, 4.0), (4.0, 0.0)) == 0.0


@pytest.mark.parametrize("flip_a", [False, True])
@pytest.mark.parametrize("flip_b", [False, True])
@pytest.mark.parametrize("swap", [False, True])
def test_crossing_segments_are_at_distance_zero_in_every_end_order(flip_a, flip_b, swap):
    first, second = ((0.0, 0.0), (4.0, 4.0)), ((0.0, 4.0), (4.0, 0.0))
    if flip_a:
        first = first[::-1]
    if flip_b:
        second = second[::-1]
    if swap:
        first, second = second, first
    assert r.segment_distance_mm(*first, *second) == 0.0


def test_segments_whose_lines_cross_outside_one_of_them_are_not_crossing():
    # The line through the short segment cuts the long one at (3, 3), outside the short segment.
    long, short = ((0.0, 0.0), (4.0, 4.0)), ((0.0, 6.0), (1.0, 5.0))
    assert r.segment_distance_mm(*long, *short) == pytest.approx(2.0 * SQRT2, abs=1e-12)
    assert r.segment_distance_mm(*short, *long) == pytest.approx(2.0 * SQRT2, abs=1e-12)


def test_segments_that_meet_at_an_end_or_a_tee_are_at_distance_zero():
    assert r.segment_distance_mm((0.0, 0.0), (2.0, 0.0), (2.0, 0.0), (2.0, 3.0)) == 0.0
    assert r.segment_distance_mm((0.0, 0.0), (4.0, 0.0), (2.0, 0.0), (2.0, 3.0)) == 0.0


def test_collinear_overlapping_segments_are_at_distance_zero():
    assert r.segment_distance_mm((0.0, 0.0), (4.0, 0.0), (3.0, 0.0), (9.0, 0.0)) == 0.0


def test_collinear_segments_with_a_gap_measure_the_gap():
    assert r.segment_distance_mm((0.0, 0.0), (4.0, 0.0), (6.5, 0.0), (9.0, 0.0)) == 2.5


def test_parallel_segments_measure_the_offset():
    assert r.segment_distance_mm((0.0, 0.0), (4.0, 0.0), (1.0, 3.0), (3.0, 3.0)) == 3.0


def test_skew_segments_measure_the_closest_end():
    assert r.segment_distance_mm((0.0, 0.0), (1.0, 0.0), (4.0, 4.0), (6.0, 9.0)) == 5.0


def square(x: float, y: float, side: float = 2.0) -> r.Polygon:
    return r.rectangle((x, x + side), (y, y + side))


def test_a_rectangle_has_counter_clockwise_corners():
    assert r.rectangle((0.0, 4.0), (1.0, 3.0)) == (
        (0.0, 1.0),
        (4.0, 1.0),
        (4.0, 3.0),
        (0.0, 3.0),
    )


def test_two_squares_with_a_gap_along_x():
    assert r.polygon_distance_mm(square(0.0, 0.0), square(5.0, 0.0)) == 3.0


def test_two_squares_with_a_gap_at_the_corner():
    assert r.polygon_distance_mm(square(0.0, 0.0), square(5.0, 6.0)) == 5.0


def test_squares_that_share_an_edge_or_a_corner_are_at_distance_zero():
    assert r.polygon_distance_mm(square(0.0, 0.0), square(2.0, 0.0)) == 0.0
    assert r.polygon_distance_mm(square(0.0, 0.0), square(2.0, 2.0)) == 0.0


def test_overlapping_squares_are_at_distance_zero():
    assert r.polygon_distance_mm(square(0.0, 0.0), square(1.0, 1.0)) == 0.0


def test_a_plus_shape_has_crossing_outlines_and_no_contained_corner():
    horizontal = r.rectangle((-5.0, 5.0), (-1.0, 1.0))
    vertical = r.rectangle((-1.0, 1.0), (-5.0, 5.0))
    assert r.polygon_distance_mm(horizontal, vertical) == 0.0


def test_a_rectangle_inside_another_is_at_distance_zero_in_both_orders():
    outer = r.rectangle((0.0, 10.0), (0.0, 10.0))
    inner = r.rectangle((4.0, 5.0), (4.0, 6.0))
    assert r.polygon_distance_mm(outer, inner) == 0.0
    assert r.polygon_distance_mm(inner, outer) == 0.0


def diamond(centre_x: float, centre_y: float, half_diagonal: float) -> r.Polygon:
    """A square turned 45 degrees: counter-clockwise from the left vertex."""
    return (
        (centre_x - half_diagonal, centre_y),
        (centre_x, centre_y - half_diagonal),
        (centre_x + half_diagonal, centre_y),
        (centre_x, centre_y + half_diagonal),
    )


def test_a_diamond_vertex_facing_a_square_face_measures_along_x():
    # The left vertex of the diamond sits at x = 6, and the square's right face at x = 2.
    unit = r.rectangle((-2.0, 2.0), (-2.0, 2.0))
    assert r.polygon_distance_mm(unit, diamond(6.0 + 2.0 * SQRT2, 0.0, 2.0 * SQRT2)) == (
        pytest.approx(4.0, abs=1e-12)
    )


def test_a_square_corner_facing_a_slanted_edge_measures_the_perpendicular():
    # The edge of the diamond that faces the corner (2, 2) lies on x + y = 12 - 2 sqrt 2, and the
    # foot of the perpendicular falls inside the edge, so the gap is (8 - 2 sqrt 2) / sqrt 2.
    unit = r.rectangle((-2.0, 2.0), (-2.0, 2.0))
    expected = 4.0 * SQRT2 - 2.0
    assert r.polygon_distance_mm(unit, diamond(6.0, 6.0, 2.0 * SQRT2)) == pytest.approx(
        expected, abs=1e-12
    )


def test_the_distance_does_not_depend_on_the_argument_order():
    first, second = square(0.0, 0.0), square(5.0, 6.0)
    assert r.polygon_distance_mm(first, second) == r.polygon_distance_mm(second, first)


def test_a_rotation_turns_counter_clockwise_about_a_point():
    x, y = r.rotate_point((3.0, 0.0), 90.0, (1.0, 0.0))
    assert (x, y) == pytest.approx((1.0, 2.0), abs=1e-12)


FLAP = {
    "flap_length_mm": 10.0,
    "flap_thickness_mm": 2.0,
    "post_x_mm": 13.0,
    "post_y_mm": 0.0,
    "post_radius_mm": 1.0,
}


def flap(**changes):
    return {**FLAP, **changes}


def test_a_flap_in_line_with_the_post_leaves_the_gap_minus_the_radius():
    assert r.hinged_flap_post_distance_mm(flap(), 0.0, 0.0) == 2.0


def test_the_flap_turns_away_from_the_post():
    # At 90 degrees the flap lies along y with x from -1 to 1; the post centre is 12 mm from it.
    assert r.hinged_flap_post_distance_mm(flap(), 90.0, 0.0) == 11.0


def test_the_flap_turns_toward_a_post_beside_its_path():
    # Post at (0, 13): the flap points at it after a quarter turn and lies 12 mm from it at q = 0.
    params = flap(post_x_mm=0.0, post_y_mm=13.0)
    assert r.hinged_flap_post_distance_mm(params, 90.0, 0.0) == 2.0
    assert r.hinged_flap_post_distance_mm(params, 0.0, 0.0) == 11.0


def test_the_flap_corner_that_trails_the_hinge_edge_measures_a_3_4_5_gap():
    # At q = 0 the flap spans x from 0 to 10, y from -1 to 1. The post (-3, 5) is 3 and 4 from the
    # corner (0, 1), a distance of 5, less the radius 1.
    params = flap(post_x_mm=-3.0, post_y_mm=5.0)
    assert r.hinged_flap_post_distance_mm(params, 0.0, 0.0) == 4.0


def test_the_flap_deviation_moves_the_post_along_x():
    assert r.hinged_flap_post_distance_mm(flap(), 0.0, -1.5) == 0.5
    assert r.hinged_flap_post_distance_mm(flap(), 0.0, 1.5) == 3.5


def test_a_post_that_overlaps_the_flap_is_at_distance_zero():
    # Centre 0.5 mm outside the tip, then on the tip face, then inside the flap.
    assert r.hinged_flap_post_distance_mm(flap(), 0.0, -2.5) == 0.0
    assert r.hinged_flap_post_distance_mm(flap(), 0.0, -3.0) == 0.0
    assert r.hinged_flap_post_distance_mm(flap(), 0.0, -8.0) == 0.0


def test_a_post_centre_inside_the_flap_is_at_distance_zero():
    assert r.hinged_flap_post_distance_mm(flap(post_x_mm=5.0, post_y_mm=0.5), 0.0, 0.0) == 0.0


def test_the_flap_edge_that_leads_the_swing_meets_a_post_at_the_corner():
    # Flap at 90 degrees: x in [-1, 1], y in [0, 10]. Post at (4, 13) is 3 mm and 3 mm from the
    # corner (1, 10), a distance of 3 sqrt 2, less the radius 1.
    params = flap(post_x_mm=4.0, post_y_mm=13.0)
    assert r.hinged_flap_post_distance_mm(params, 90.0, 0.0) == pytest.approx(
        3.0 * SQRT2 - 1.0, abs=1e-12
    )


BLOCK = {
    "block_length_mm": 6.0,
    "block_width_mm": 4.0,
    "post_x_mm": 20.0,
    "post_y_mm": 5.0,
    "post_radius_mm": 1.0,
}


def block(**changes):
    return {**BLOCK, **changes}


def test_a_block_far_from_the_post_measures_to_the_corner():
    # Block x in [0, 6], y in [-2, 2]; the post centre (20, 5) is 14 and 3 from the corner (6, 2).
    expected = math.hypot(14.0, 3.0) - 1.0
    assert r.sliding_block_post_distance_mm(block(), 0.0, 0.0) == pytest.approx(expected, abs=1e-12)


def test_a_block_beside_the_post_measures_across_the_gap():
    # After 17 mm the block spans x from 17 to 23, so the post is level with it: 3 mm less 1 mm.
    assert r.sliding_block_post_distance_mm(block(), 17.0, 0.0) == 2.0


def test_a_block_past_the_post_measures_to_the_trailing_corner():
    # After 30 mm the block spans x from 30 to 36; the corner (30, 2) is 10 and 3 from the post.
    expected = math.hypot(10.0, 3.0) - 1.0
    assert r.sliding_block_post_distance_mm(block(), 30.0, 0.0) == pytest.approx(
        expected, abs=1e-12
    )


def test_the_block_deviation_moves_the_post_along_y():
    assert r.sliding_block_post_distance_mm(block(), 17.0, -2.0) == 0.0
    assert r.sliding_block_post_distance_mm(block(), 17.0, -1.0) == 1.0
    assert r.sliding_block_post_distance_mm(block(), 17.0, 1.0) == 3.0


def test_a_post_centre_inside_the_block_is_at_distance_zero():
    assert r.sliding_block_post_distance_mm(block(post_y_mm=1.0), 17.0, 0.0) == 0.0


LEVER = {
    "lever_length_mm": 10.0,
    "lever_tail_mm": 2.0,
    "lever_width_mm": 2.0,
    "stop_radius_mm": 16.0,
    "stop_depth_mm": 4.0,
    "stop_width_mm": 6.0,
    "stop_angle_deg": 0.0,
}


def lever(**changes):
    return {**LEVER, **changes}


def test_a_lever_pointing_at_the_stop_leaves_the_gap_between_the_faces():
    # Lever tip at x = 10; the stop spans x from 14 to 18.
    assert r.lever_stop_distance_mm(lever(), 0.0, 0.0) == 4.0


def test_the_stop_deviation_moves_it_along_its_normal():
    assert r.lever_stop_distance_mm(lever(), 0.0, -1.5) == 2.5
    assert r.lever_stop_distance_mm(lever(), 0.0, 1.5) == 5.5


def test_the_normal_follows_the_stop_angle():
    # Stop at 90 degrees: centre (0, 16), inner face y = 14, normal +y.
    params = lever(stop_angle_deg=90.0)
    assert r.lever_stop_distance_mm(params, 90.0, 0.0) == pytest.approx(4.0, abs=1e-12)
    assert r.lever_stop_distance_mm(params, 90.0, -1.5) == pytest.approx(2.5, abs=1e-12)


def test_a_lever_turned_away_from_the_stop_measures_to_the_nearest_corner():
    # Lever at 90 degrees spans x from -1 to 1 and y from -2 to 10. Stop: x 14 to 18, y -3 to 3.
    distance = r.lever_stop_distance_mm(lever(), 90.0, 0.0)
    assert distance == pytest.approx(13.0, abs=1e-12)


def test_a_lever_that_reaches_the_stop_is_at_distance_zero():
    assert r.lever_stop_distance_mm(lever(lever_length_mm=15.0), 0.0, 0.0) == 0.0
    assert r.lever_stop_distance_mm(lever(lever_length_mm=14.0), 0.0, 0.0) == 0.0


def test_a_stop_swallowed_by_the_lever_is_at_distance_zero():
    swallowed = lever(lever_length_mm=40.0, lever_width_mm=10.0)
    assert r.lever_stop_distance_mm(swallowed, 0.0, 0.0) == 0.0


def test_a_lever_swallowed_by_the_stop_is_at_distance_zero():
    swallowed = lever(stop_depth_mm=30.0, stop_width_mm=30.0, stop_radius_mm=8.0)
    assert r.lever_stop_distance_mm(swallowed, 0.0, 0.0) == 0.0


def test_the_lever_tail_swings_through_the_opposite_side():
    # The tail reaches 2 mm behind the pivot; at 180 degrees it points at the stop.
    assert r.lever_stop_distance_mm(lever(), 180.0, 0.0) == pytest.approx(12.0, abs=1e-12)


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf, True, "3", None])
def test_a_reference_refuses_a_value_that_is_not_a_finite_number(bad):
    with pytest.raises(r.ReferenceInputError):
        r.hinged_flap_post_distance_mm(flap(), bad, 0.0)
    with pytest.raises(r.ReferenceInputError):
        r.sliding_block_post_distance_mm(block(), 0.0, bad)
    with pytest.raises(r.ReferenceInputError):
        r.lever_stop_distance_mm(lever(stop_angle_deg=bad), 0.0, 0.0)


def test_a_reference_refuses_a_parameter_that_is_missing():
    params = flap()
    del params["post_radius_mm"]
    with pytest.raises(r.ReferenceInputError, match="post_radius_mm"):
        r.hinged_flap_post_distance_mm(params, 0.0, 0.0)
