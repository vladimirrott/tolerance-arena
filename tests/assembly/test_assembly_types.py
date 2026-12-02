"""The shared assembly contract: every constructor refuses what the pipeline cannot use."""

from __future__ import annotations

import math

import pytest

from tolerance_arena.assembly import types as t

PARTS = {"post": object(), "flap": object()}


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
        parts=PARTS,
        joint=joint(),
        deviation=deviation(),
        requirement=requirement(),
        source="test",
    )
    values.update(changes)
    return t.Assembly(**values)


def test_a_valid_assembly_keeps_its_fields():
    built = assembly()
    assert built.joint.kind == "revolute"
    assert built.requirement.parts == ("flap", "post")
    assert set(built.parts) == {"post", "flap"}


def test_the_parts_mapping_is_read_only():
    built = assembly()
    with pytest.raises(TypeError):
        built.parts["extra"] = object()  # type: ignore[index]


def test_the_caller_dict_is_copied_not_shared():
    mine = dict(PARTS)
    built = assembly(parts=mine)
    mine["extra"] = object()
    assert "extra" not in built.parts


@pytest.mark.parametrize("kind", ["fixed", "cylindrical", "", "Revolute"])
def test_an_unknown_joint_kind_is_refused(kind):
    with pytest.raises(t.AssemblyError, match="kind"):
        joint(kind=kind)


@pytest.mark.parametrize("axis", [(0.0, 0.0, 2.0), (0.0, 0.0, 0.0), (1.0, 1.0, 0.0)])
def test_a_non_unit_axis_is_refused(axis):
    with pytest.raises(t.AssemblyError, match="axis"):
        joint(axis=axis)


@pytest.mark.parametrize("axis", [(0.0, 0.0), (0.0, 0.0, 1.0, 0.0), "abc", None])
def test_an_axis_that_is_not_three_numbers_is_refused(axis):
    with pytest.raises(t.AssemblyError, match="axis"):
        joint(axis=axis)


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
def test_a_non_finite_number_is_refused_everywhere(bad):
    with pytest.raises(t.AssemblyError, match="origin_mm"):
        joint(origin_mm=(bad, 0.0, 0.0))
    with pytest.raises(t.AssemblyError, match="range"):
        joint(range=(0.0, bad))
    with pytest.raises(t.AssemblyError, match="range_mm"):
        deviation(range_mm=(bad, 1.0))
    with pytest.raises(t.AssemblyError, match="minimum_mm"):
        requirement(minimum_mm=bad)


def test_a_bool_is_not_a_number():
    with pytest.raises(t.AssemblyError, match="range"):
        joint(range=(False, True))


def test_a_reversed_range_is_refused():
    with pytest.raises(t.AssemblyError, match="reversed"):
        joint(range=(90.0, 0.0))
    with pytest.raises(t.AssemblyError, match="reversed"):
        deviation(range_mm=(1.2, -1.2))


def test_a_range_of_one_value_is_allowed():
    assert joint(range=(30.0, 30.0)).range == (30.0, 30.0)


def test_a_revolute_range_beyond_one_turn_is_refused():
    with pytest.raises(t.AssemblyError, match="360"):
        joint(range=(0.0, 361.0))
    with pytest.raises(t.AssemblyError, match="360"):
        joint(range=(-361.0, 0.0))
    assert joint(range=(-360.0, 360.0)).range == (-360.0, 360.0)


def test_a_prismatic_range_is_in_millimetres_and_bounded():
    built = joint(kind="prismatic", range=(0.0, 25.0), axis=(1.0, 0.0, 0.0))
    assert built.range == (0.0, 25.0)
    with pytest.raises(t.AssemblyError, match="10000"):
        joint(kind="prismatic", range=(0.0, 10001.0), axis=(1.0, 0.0, 0.0))


def test_a_deviation_range_beyond_one_hundred_millimetres_is_refused():
    with pytest.raises(t.AssemblyError, match="100"):
        deviation(range_mm=(-101.0, 0.0))


def test_a_deviation_direction_must_be_a_unit_vector():
    with pytest.raises(t.AssemblyError, match="direction"):
        deviation(direction=(1.0, 1.0, 0.0))


@pytest.mark.parametrize("name", ["", None, 3])
def test_ids_must_be_non_empty_text(name):
    with pytest.raises(t.AssemblyError, match="id"):
        joint(id=name)
    with pytest.raises(t.AssemblyError, match="id"):
        deviation(id=name)
    with pytest.raises(t.AssemblyError, match="id"):
        requirement(id=name)


def test_a_requirement_needs_two_distinct_parts_and_a_positive_minimum():
    with pytest.raises(t.AssemblyError, match="distinct"):
        requirement(parts=("post", "post"))
    with pytest.raises(t.AssemblyError, match="two"):
        requirement(parts=("post",))
    with pytest.raises(t.AssemblyError, match="minimum_mm"):
        requirement(minimum_mm=0.0)
    with pytest.raises(t.AssemblyError, match="minimum_mm"):
        requirement(minimum_mm=-1.0)


def test_only_the_minimum_clearance_requirement_exists():
    with pytest.raises(t.AssemblyError, match="type"):
        requirement(type="maximum_distance")


def test_a_joint_cannot_join_a_part_to_itself():
    with pytest.raises(t.AssemblyError, match="itself"):
        joint(fixed_part="post", moving_part="post")


def test_an_assembly_refuses_a_name_that_is_not_a_part():
    with pytest.raises(t.AssemblyError, match="ghost"):
        assembly(joint=joint(moving_part="ghost"))
    with pytest.raises(t.AssemblyError, match="ghost"):
        assembly(joint=joint(fixed_part="ghost"))
    with pytest.raises(t.AssemblyError, match="ghost"):
        assembly(deviation=deviation(part="ghost"))
    with pytest.raises(t.AssemblyError, match="ghost"):
        assembly(requirement=requirement(parts=("flap", "ghost")))


def test_an_assembly_needs_at_least_two_parts():
    with pytest.raises(t.AssemblyError, match="two parts"):
        assembly(parts={"post": object()})


def test_a_part_id_must_be_non_empty_text():
    with pytest.raises(t.AssemblyError, match="part id"):
        assembly(parts={"": object(), "flap": object()})


def test_the_source_text_is_required():
    with pytest.raises(t.AssemblyError, match="source"):
        assembly(source="")


def test_the_value_types_are_frozen():
    with pytest.raises(AttributeError):
        joint().range = (0.0, 1.0)  # type: ignore[misc]
