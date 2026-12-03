"""Guards of the assembly contract that ``test_assembly_types.py`` leaves to the mutation run.

Each test pins one edge of a guard in ``assembly/types.py``: the width of the unit-vector
tolerance, a number written as text, a range with the wrong number of ends, the upper edge of the
deviation bound, a requirement that does not hold a pair, the assembly id and a parts container that
is not a mapping.
"""

from __future__ import annotations

import pytest

from tolerance_arena.assembly import types as t


def joint(**changes):
    values = dict(
        id="hinge",
        kind="revolute",
        fixed_part="post",
        moving_part="flap",
        axis=(0.0, 0.0, 1.0),
        origin_mm=(0.0, 0.0, 0.0),
        range=(0.0, 90.0),
    )
    values.update(changes)
    return t.JointSpec(**values)


def deviation(**changes):
    values = dict(id="shift", part="post", direction=(1.0, 0.0, 0.0), range_mm=(-1.2, 1.2))
    values.update(changes)
    return t.DeviationSpec(**values)


def requirement(**changes):
    values = dict(id="gap", type="minimum_clearance", parts=("flap", "post"), minimum_mm=1.5)
    values.update(changes)
    return t.RequirementSpec(**values)


def assembly(**changes):
    values = dict(
        id="demo",
        parts={"post": object(), "flap": object()},
        joint=joint(),
        deviation=deviation(),
        requirement=requirement(),
        source="test",
    )
    values.update(changes)
    return t.Assembly(**values)


def test_the_unit_vector_tolerance_is_a_billionth():
    assert joint(axis=(1.0000000005, 0.0, 0.0)).axis == (1.0000000005, 0.0, 0.0)
    assert deviation(direction=(0.0, 0.9999999995, 0.0)).direction == (0.0, 0.9999999995, 0.0)
    with pytest.raises(t.AssemblyError, match="unit vector"):
        joint(axis=(1.000001, 0.0, 0.0))
    with pytest.raises(t.AssemblyError, match="unit vector"):
        deviation(direction=(0.0, 0.999999, 0.0))


def test_an_integer_axis_is_accepted_and_stored_as_floats():
    built = joint(axis=(0, 0, 1))
    assert built.axis == (0.0, 0.0, 1.0)
    assert all(type(component) is float for component in built.axis)


def test_a_number_written_as_text_is_refused():
    with pytest.raises(t.AssemblyError, match="origin_mm"):
        joint(origin_mm=("1", "2", "3"))
    with pytest.raises(t.AssemblyError, match="range_mm"):
        deviation(range_mm=("0", "1"))
    with pytest.raises(t.AssemblyError, match="minimum_mm"):
        requirement(minimum_mm="1.5")


@pytest.mark.parametrize("bounds", [(0.0,), (0.0, 1.0, 2.0), (), None, "ab", 5])
def test_a_range_needs_exactly_a_lower_and_an_upper_bound(bounds):
    with pytest.raises(t.AssemblyError, match="lower and an upper bound"):
        joint(range=bounds)
    with pytest.raises(t.AssemblyError, match="lower and an upper bound"):
        deviation(range_mm=bounds)


def test_a_deviation_range_may_reach_one_hundred_millimetres_and_not_beyond():
    assert deviation(range_mm=(-100.0, 100.0)).range_mm == (-100.0, 100.0)
    with pytest.raises(t.AssemblyError, match="100"):
        deviation(range_mm=(0.0, 100.5))
    with pytest.raises(t.AssemblyError, match="100"):
        deviation(range_mm=(-100.5, 0.0))


def test_a_prismatic_range_may_reach_ten_thousand_millimetres_either_way():
    built = joint(kind="prismatic", axis=(1.0, 0.0, 0.0), range=(-10000.0, 10000.0))
    assert built.range == (-10000.0, 10000.0)
    with pytest.raises(t.AssemblyError, match="10000"):
        joint(kind="prismatic", axis=(1.0, 0.0, 0.0), range=(-10001.0, 0.0))


@pytest.mark.parametrize("parts", [None, 7, "ab", {"flap", "post"}, {"flap": 1, "post": 2}])
def test_requirement_parts_must_be_a_tuple_or_a_list_of_two_names(parts):
    with pytest.raises(t.AssemblyError, match="requirement parts"):
        requirement(parts=parts)


def test_requirement_parts_may_be_a_list_and_are_stored_as_a_tuple():
    assert requirement(parts=["flap", "post"]).parts == ("flap", "post")


def test_a_requirement_part_name_must_be_text():
    with pytest.raises(t.AssemblyError, match="requirement part"):
        requirement(parts=("flap", 3))
    with pytest.raises(t.AssemblyError, match="requirement part"):
        requirement(parts=("", "post"))


def test_the_first_requirement_part_must_belong_to_the_assembly():
    with pytest.raises(t.AssemblyError, match="ghost"):
        assembly(requirement=requirement(parts=("ghost", "post")))


@pytest.mark.parametrize("name", ["", None, 3])
def test_the_assembly_id_must_be_non_empty_text(name):
    with pytest.raises(t.AssemblyError, match="assembly id"):
        assembly(id=name)


@pytest.mark.parametrize("name", [None, 3])
def test_the_source_must_be_text(name):
    with pytest.raises(t.AssemblyError, match="source"):
        assembly(source=name)


@pytest.mark.parametrize("parts", [None, [("post", object()), ("flap", object())], 5])
def test_the_parts_must_be_a_mapping(parts):
    with pytest.raises(t.AssemblyError, match="two parts"):
        assembly(parts=parts)


def test_a_joint_names_must_be_text():
    with pytest.raises(t.AssemblyError, match="joint fixed_part"):
        joint(fixed_part="")
    with pytest.raises(t.AssemblyError, match="joint moving_part"):
        joint(moving_part=None)
    with pytest.raises(t.AssemblyError, match="deviation part"):
        deviation(part="")


def test_a_part_id_that_is_not_text_is_refused():
    with pytest.raises(t.AssemblyError, match="part id"):
        assembly(parts={3: object(), "post": object(), "flap": object()})
