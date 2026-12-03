# SPDX-License-Identifier: EUPL-1.2
"""The sidecar parser of issue 50: a strict document, units, identifiers and typed specs.

Nothing here touches a file or the kernel. Each refusal test names the field it expects, so removing
the guard that raises it turns the test red.
"""

from __future__ import annotations

import math

import pytest
import yaml
from assembly_sidecar_docs import SHA_A, SHA_B, changed, doc, text, without
from hypothesis import given, settings
from hypothesis import strategies as st

from tolerance_arena.assembly import sidecar as sc
from tolerance_arena.assembly import types as t


def refused(source: str) -> sc.SidecarError:
    with pytest.raises(sc.SidecarError) as caught:
        sc.parse_sidecar(source)
    return caught.value


def refused_doc(document: dict) -> sc.SidecarError:
    return refused(text(document))


# --- the valid document ---------------------------------------------------------------------


def test_a_valid_document_parses_to_typed_specs():
    parsed = sc.parse_sidecar(text())
    assert [part.id for part in parsed.parts] == ["pin", "block"]
    assert parsed.parts[0].file == "pin.step" and parsed.parts[0].sha256 == SHA_A
    assert parsed.parts[0].solid == 0 and parsed.parts[1].solid == "block"
    assert parsed.parts[1].sha256 == SHA_B
    assert isinstance(parsed.joint, t.JointSpec) and parsed.joint.kind == "revolute"
    assert parsed.joint.fixed_part == "block" and parsed.joint.range == (0.0, 90.0)
    assert parsed.deviation == t.DeviationSpec("shift", "block", (0, 1, 0), (-0.5, 0.5))
    assert parsed.requirement == t.RequirementSpec(
        "gap", "minimum_clearance", ("pin", "block"), 1.5
    )


def test_a_prismatic_joint_range_is_millimetres():
    document = changed(("joint", "type"), "prismatic")
    document["joint"]["range"] = [0, 12.5]
    assert sc.parse_sidecar(text(document)).joint.range == (0.0, 12.5)


# --- strict document ------------------------------------------------------------------------


def test_the_sidecar_text_limit_is_one_mebibyte():
    assert sc.MAX_SIDECAR_BYTES == 1 << 20
    padded = text() + "#" * (sc.MAX_SIDECAR_BYTES - len(text().encode()))
    assert len(padded.encode()) == sc.MAX_SIDECAR_BYTES
    sc.parse_sidecar(padded)
    error = refused(padded + "#")
    assert error.field == "sidecar" and "1048576" in str(error)


def test_text_that_is_not_utf8_is_refused_by_name():
    with pytest.raises(sc.SidecarError) as caught:
        sc.parse_sidecar_bytes(b"schema_version: 1\n\xff\xfe")
    assert caught.value.field == "sidecar" and "UTF-8" in str(caught.value)


@pytest.mark.parametrize("source", ["", "- 1\n- 2\n", "just text\n", "42\n"])
def test_the_document_must_be_a_mapping(source):
    assert refused(source).field == "sidecar"


def test_malformed_yaml_is_refused_by_name():
    error = refused("schema_version: [1\n")
    assert error.field == "sidecar" and "YAML" in str(error)


def test_a_deeply_nested_document_is_refused_not_a_crash():
    error = refused("schema_version: " + "[" * 20000)
    assert error.field == "sidecar"


def test_a_python_object_tag_is_refused_not_constructed():
    error = refused(
        text().replace("schema_version: 1", "schema_version: !!python/object:os.system 1")
    )
    assert error.field == "sidecar"


def test_an_unknown_top_level_key_is_refused_by_name():
    document = doc()
    document["extras"] = 1
    error = refused_doc(document)
    assert error.field == "extras" and "unknown key" in str(error)


@pytest.mark.parametrize(
    ("path", "field"),
    [
        (("units",), "units.colour"),
        (("parts", 0), "parts[0].colour"),
        (("parts", 1, "step"), "parts[1].step.colour"),
        (("joint",), "joint.colour"),
        (("deviation",), "deviation.colour"),
        (("requirement",), "requirement.colour"),
    ],
)
def test_an_unknown_nested_key_is_refused_with_its_path(path, field):
    document = doc()
    node = document
    for step in path:
        node = node[step]
    node["colour"] = "red"
    error = refused_doc(document)
    assert error.field == field and "unknown key" in str(error)


def test_a_duplicate_key_is_refused_by_name():
    source = text() + "joint:\n  id: other\n"
    error = refused(source)
    assert error.field == "joint" and "duplicate key" in str(error)


def test_a_duplicate_nested_key_is_refused_by_name():
    source = text().replace("minimum_mm: 1.5", "minimum_mm: 1.5\n  minimum_mm: 2.5")
    error = refused(source)
    assert error.field == "minimum_mm" and "duplicate key" in str(error)


def test_a_yaml_alias_is_refused():
    source = text().replace("minimum_mm: 1.5", "minimum_mm: &m 1.5\n  extra: *m")
    error = refused(source)
    assert error.field == "sidecar" and "alias" in str(error)


def test_a_key_that_is_not_text_is_refused():
    error = refused(text() + "7: x\n")
    assert error.field == "sidecar" and "key" in str(error)


def test_a_second_document_is_refused():
    error = refused(text() + "---\nschema_version: 1\n")
    assert error.field == "sidecar" and "one document" in str(error)


def test_a_missing_key_is_refused_by_name():
    for path, field in (
        (("units",), "units"),
        (("parts",), "parts"),
        (("joint",), "joint"),
        (("deviation",), "deviation"),
        (("requirement",), "requirement"),
        (("schema_version",), "schema_version"),
        (("units", "angle"), "units.angle"),
        (("joint", "axis"), "joint.axis"),
        (("deviation", "range_mm"), "deviation.range_mm"),
        (("requirement", "minimum_mm"), "requirement.minimum_mm"),
        (("parts", 0, "step", "sha256"), "parts[0].step.sha256"),
        (("parts", 1, "id"), "parts[1].id"),
    ):
        error = refused_doc(without(path))
        assert error.field == field and "missing" in str(error), field


@pytest.mark.parametrize("version", [2, 0, 1.0, True, "1", None])
def test_only_schema_version_one_is_accepted(version):
    error = refused_doc(changed(("schema_version",), version))
    assert error.field == "schema_version"


# --- numbers --------------------------------------------------------------------------------

BAD_NUMBERS = [math.nan, math.inf, -math.inf, True, False, "1.5", None, [1], {"a": 1}]
NUMBER_FIELDS = [
    (("joint", "axis", 0), "joint.axis[0]"),
    (("joint", "axis", 2), "joint.axis[2]"),
    (("joint", "origin_mm", 1), "joint.origin_mm[1]"),
    (("joint", "range", 0), "joint.range[0]"),
    (("joint", "range", 1), "joint.range[1]"),
    (("deviation", "direction", 1), "deviation.direction[1]"),
    (("deviation", "range_mm", 0), "deviation.range_mm[0]"),
    (("deviation", "range_mm", 1), "deviation.range_mm[1]"),
    (("requirement", "minimum_mm"), "requirement.minimum_mm"),
]


@pytest.mark.parametrize(("path", "field"), NUMBER_FIELDS)
@pytest.mark.parametrize("bad", BAD_NUMBERS, ids=repr)
def test_a_number_that_is_not_finite_is_refused_by_name(path, field, bad):
    error = refused_doc(changed(path, bad))
    assert error.field == field


def test_non_finite_numbers_written_as_yaml_literals_are_refused():
    for literal in (".nan", ".inf", "-.inf"):
        error = refused(text().replace("minimum_mm: 1.5", f"minimum_mm: {literal}"))
        assert error.field == "requirement.minimum_mm"


@pytest.mark.parametrize(
    ("path", "field"),
    [
        (("joint", "axis"), "joint.axis"),
        (("joint", "origin_mm"), "joint.origin_mm"),
        (("joint", "range"), "joint.range"),
        (("deviation", "direction"), "deviation.direction"),
        (("deviation", "range_mm"), "deviation.range_mm"),
    ],
)
def test_a_list_of_the_wrong_length_is_refused_by_name(path, field):
    for bad in ([], [1], [0, 0, 0, 0, 0], "abc", 5):
        assert refused_doc(changed(path, bad)).field == field


def test_a_non_unit_axis_names_the_axis():
    error = refused_doc(changed(("joint", "axis"), [0, 0, 2]))
    assert error.field == "joint" and "axis" in str(error) and "unit" in str(error)


def test_a_non_unit_deviation_direction_names_the_direction():
    error = refused_doc(changed(("deviation", "direction"), [1, 1, 0]))
    assert error.field == "deviation" and "direction" in str(error)


def test_a_reversed_joint_range_names_the_range():
    error = refused_doc(changed(("joint", "range"), [90, 0]))
    assert error.field == "joint" and "range" in str(error) and "reversed" in str(error)


def test_a_reversed_deviation_range_names_the_range():
    error = refused_doc(changed(("deviation", "range_mm"), [0.5, -0.5]))
    assert error.field == "deviation" and "range_mm" in str(error) and "reversed" in str(error)


def test_an_out_of_bounds_range_is_refused_by_the_contract_and_named():
    assert refused_doc(changed(("joint", "range"), [0, 400])).field == "joint"
    assert refused_doc(changed(("deviation", "range_mm"), [-200, 0])).field == "deviation"


def test_a_requirement_minimum_that_is_not_positive_is_refused():
    error = refused_doc(changed(("requirement", "minimum_mm"), 0))
    assert error.field == "requirement" and "minimum_mm" in str(error)


# --- identifiers, types and relations -------------------------------------------------------


@pytest.mark.parametrize(
    "bad", ["", " ", "a b", "-x", ".x", "x" * 65, "x\ny", "../x", "é", 5, None, True, ["a"]]
)
@pytest.mark.parametrize(
    ("path", "field"),
    [
        (("parts", 0, "id"), "parts[0].id"),
        (("joint", "id"), "joint.id"),
        (("deviation", "id"), "deviation.id"),
        (("requirement", "id"), "requirement.id"),
    ],
)
def test_an_identifier_outside_the_safe_set_is_refused_by_name(path, field, bad):
    assert refused_doc(changed(path, bad)).field == field


def test_an_identifier_of_sixty_four_characters_is_accepted():
    name = "a" + "b" * 63
    document = changed(("joint", "id"), name)
    assert sc.parse_sidecar(text(document)).joint.id == name


def test_an_unknown_joint_type_is_refused_by_name():
    assert refused_doc(changed(("joint", "type"), "ball")).field == "joint.type"
    assert refused_doc(changed(("joint", "type"), 3)).field == "joint.type"


def test_an_unknown_requirement_type_is_refused_by_name():
    assert refused_doc(changed(("requirement", "type"), "maximum")).field == "requirement.type"


@pytest.mark.parametrize(
    ("path", "field"),
    [
        (("joint", "fixed_part"), "joint.fixed_part"),
        (("joint", "moving_part"), "joint.moving_part"),
        (("deviation", "part"), "deviation.part"),
        (("requirement", "parts", 0), "requirement.parts[0]"),
        (("requirement", "parts", 1), "requirement.parts[1]"),
    ],
)
def test_an_unknown_part_id_is_refused_by_name(path, field):
    error = refused_doc(changed(path, "ghost"))
    assert error.field == field and "ghost" in str(error) and "pin" in str(error)


def test_a_joint_that_joins_a_part_to_itself_is_refused():
    error = refused_doc(changed(("joint", "moving_part"), "block"))
    assert error.field == "joint" and "itself" in str(error)


def test_a_requirement_that_names_one_part_twice_is_refused():
    error = refused_doc(changed(("requirement", "parts"), ["pin", "pin"]))
    assert error.field == "requirement" and "distinct" in str(error)


def test_a_requirement_parts_list_of_the_wrong_length_is_refused():
    assert refused_doc(changed(("requirement", "parts"), ["pin"])).field == "requirement.parts"
    assert refused_doc(changed(("requirement", "parts"), "pin")).field == "requirement.parts"


def test_a_part_named_twice_is_refused_by_name():
    document = changed(("parts", 1, "id"), "pin")
    error = refused_doc(document)
    assert error.field == "parts[1].id" and "twice" in str(error)


def test_fewer_than_two_parts_are_refused():
    document = doc()
    document["parts"] = document["parts"][:1]
    error = refused_doc(document)
    assert error.field == "parts" and "two" in str(error)


def test_more_than_sixteen_parts_are_refused():
    document = doc()
    document["parts"] = [
        {"id": f"p{i}", "step": {"file": f"p{i}.step", "sha256": SHA_A, "solid": 0}}
        for i in range(17)
    ]
    document["joint"]["fixed_part"] = "p0"
    document["joint"]["moving_part"] = "p1"
    document["deviation"]["part"] = "p0"
    document["requirement"]["parts"] = ["p0", "p1"]
    error = refused_doc(document)
    assert error.field == "parts" and "17" in str(error) and "16" in str(error)
    document["parts"] = document["parts"][:16]
    assert len(sc.parse_sidecar(text(document)).parts) == 16


def test_parts_must_be_a_list():
    assert refused_doc(changed(("parts",), {"id": "pin"})).field == "parts"


# --- the step reference ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad", ["", "A" * 64, "a" * 63, "a" * 65, "g" * 64, "a" * 63 + " ", 7, None, ["a" * 64]]
)
def test_a_sha256_that_is_not_lowercase_hex_is_refused_by_name(bad):
    error = refused_doc(changed(("parts", 0, "step", "sha256"), bad))
    assert error.field == "parts[0].step.sha256"


@pytest.mark.parametrize("bad", [True, False, -1, 1.5, "", None, [0], {"a": 0}])
def test_a_solid_selector_must_be_an_index_or_a_name(bad):
    error = refused_doc(changed(("parts", 1, "step", "solid"), bad))
    assert error.field == "parts[1].step.solid"


@pytest.mark.parametrize("bad", ["", 5, None, ["a.step"]])
def test_a_step_file_must_be_non_empty_text(bad):
    assert refused_doc(changed(("parts", 0, "step", "file"), bad)).field == "parts[0].step.file"


def test_a_numeric_looking_solid_name_stays_a_name():
    parsed = sc.parse_sidecar(text(changed(("parts", 1, "step", "solid"), "7")))
    assert parsed.parts[1].solid == "7"


# --- units ----------------------------------------------------------------------------------


@pytest.mark.parametrize("bad", ["furlong", "", 5, None, "mm mm"])
def test_a_wrong_length_unit_is_refused_by_name(bad):
    assert refused_doc(changed(("units", "length"), bad)).field == "units.length"


@pytest.mark.parametrize("bad", ["grad", "", 5, None, "mm"])
def test_a_wrong_angle_unit_is_refused_by_name(bad):
    assert refused_doc(changed(("units", "angle"), bad)).field == "units.angle"


def test_a_length_unit_given_for_the_angle_is_refused():
    assert refused_doc(changed(("units", "angle"), "m")).field == "units.angle"


def metre_radian_document() -> dict:
    document = doc()
    document["units"] = {"length": "m", "angle": "rad"}
    document["joint"]["origin_mm"] = [0.001, 0.002, 0.003]
    document["joint"]["range"] = [0, math.pi / 2]
    document["deviation"]["range_mm"] = [-0.0005, 0.0005]
    document["requirement"]["minimum_mm"] = 0.0015
    return document


def test_metres_and_radians_are_converted_to_millimetres_and_degrees():
    parsed = sc.parse_sidecar(text(metre_radian_document()))
    assert parsed.joint.origin_mm == pytest.approx((1.0, 2.0, 3.0), rel=1e-12)
    assert parsed.joint.range == pytest.approx((0.0, 90.0), rel=1e-12)
    assert parsed.deviation.range_mm == pytest.approx((-0.5, 0.5), rel=1e-12)
    assert parsed.requirement.minimum_mm == pytest.approx(1.5, rel=1e-12)
    assert parsed.joint.axis == (0.0, 0.0, 1.0)  # unit vectors have no unit


def test_a_prismatic_range_uses_the_length_unit_not_the_angle_unit():
    document = metre_radian_document()
    document["joint"]["type"] = "prismatic"
    document["joint"]["range"] = [0.0, 0.012]
    assert sc.parse_sidecar(text(document)).joint.range == pytest.approx((0.0, 12.0), rel=1e-12)


def test_a_unit_spelling_is_accepted_and_written_back_canonical():
    document = doc()
    document["units"] = {"length": "Millimetres", "angle": "degrees"}
    parsed = sc.parse_sidecar(text(document))
    assert parsed.joint.range == (0.0, 90.0)
    written = yaml.safe_load(parsed.to_text())
    assert written["units"] == {"length": "mm", "angle": "deg"}


def test_a_converted_value_that_overflows_is_refused_by_name():
    document = changed(("requirement", "minimum_mm"), 1e308)
    document["units"]["length"] = "m"
    document["deviation"]["range_mm"] = [0, 0.0001]
    assert refused_doc(document).field == "requirement.minimum_mm"


# --- writing back ---------------------------------------------------------------------------


def test_to_text_keeps_the_schema_order_and_the_canonical_units():
    written = yaml.safe_load(sc.parse_sidecar(text()).to_text())
    assert list(written) == [
        "schema_version",
        "units",
        "parts",
        "joint",
        "deviation",
        "requirement",
    ]
    assert written["units"] == {"length": "mm", "angle": "deg"}
    assert written["parts"][1]["step"]["solid"] == "block"
    assert written["parts"][0]["step"]["solid"] == 0


def test_a_numeric_name_written_back_stays_a_name():
    parsed = sc.parse_sidecar(text(changed(("parts", 1, "step", "solid"), "7")))
    assert sc.parse_sidecar(parsed.to_text()) == parsed


# --- properties -----------------------------------------------------------------------------

IDS = st.from_regex(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,15}", fullmatch=True)
UNIT_AXES = st.sampled_from(
    [
        [1.0, 0.0, 0.0],
        [0.0, -1.0, 0.0],
        [0.0, 0.0, 1.0],
        [0.6, 0.8, 0.0],
        [0.0, 0.8, -0.6],
        [math.sqrt(0.5), 0.0, math.sqrt(0.5)],
    ]
)
COORD = st.floats(min_value=-1e4, max_value=1e4, allow_nan=False, allow_infinity=False)


@st.composite
def ordered(draw, limit):
    low = draw(st.floats(min_value=-limit, max_value=limit, allow_nan=False))
    high = draw(st.floats(min_value=low, max_value=limit, allow_nan=False))
    return [low, high]


@st.composite
def valid_documents(draw):
    ids = draw(st.lists(IDS, min_size=2, max_size=5, unique=True))
    kind = draw(st.sampled_from(["revolute", "prismatic"]))
    first, second = draw(st.permutations(ids))[:2]
    solids = st.one_of(st.integers(min_value=0, max_value=9), IDS)
    return {
        "schema_version": 1,
        "units": {"length": "mm", "angle": "deg"},
        "parts": [
            {
                "id": name,
                "step": {
                    "file": f"{name}.step",
                    "sha256": draw(st.text("0123456789abcdef", min_size=64, max_size=64)),
                    "solid": draw(solids),
                },
            }
            for name in ids
        ],
        "joint": {
            "id": draw(IDS),
            "type": kind,
            "fixed_part": first,
            "moving_part": second,
            "axis": draw(UNIT_AXES),
            "origin_mm": [draw(COORD), draw(COORD), draw(COORD)],
            "range": draw(ordered(350.0 if kind == "revolute" else 900.0)),
        },
        "deviation": {
            "id": draw(IDS),
            "part": draw(st.sampled_from(ids)),
            "direction": draw(UNIT_AXES),
            "range_mm": draw(ordered(99.0)),
        },
        "requirement": {
            "id": draw(IDS),
            "type": "minimum_clearance",
            "parts": [first, second],
            "minimum_mm": draw(st.floats(min_value=1e-6, max_value=1e3, allow_nan=False)),
        },
    }


@settings(max_examples=150, deadline=None)
@given(valid_documents())
def test_property_a_sidecar_written_back_loads_equal(document):
    parsed = sc.parse_sidecar(text(document))
    again = sc.parse_sidecar(parsed.to_text())
    assert again == parsed
    assert again.to_text() == parsed.to_text()


NUMBER_PATHS = [path for path, _ in NUMBER_FIELDS]
FIELD_OF = dict(NUMBER_FIELDS)


@settings(max_examples=150, deadline=None)
@given(st.sampled_from(NUMBER_PATHS), st.sampled_from(BAD_NUMBERS))
def test_property_every_refusal_names_its_field_for_a_bad_number(path, bad):
    error = refused_doc(changed(path, bad))
    assert error.field == FIELD_OF[path]
    assert str(error).startswith(FIELD_OF[path] + ":")


SECTIONS = ["units", "joint", "deviation", "requirement"]
ALLOWED = {
    "units": {"length", "angle"},
    "joint": {"id", "type", "fixed_part", "moving_part", "axis", "origin_mm", "range"},
    "deviation": {"id", "part", "direction", "range_mm"},
    "requirement": {"id", "type", "parts", "minimum_mm"},
}


@settings(max_examples=100, deadline=None)
@given(st.sampled_from(SECTIONS), st.from_regex(r"[a-z_]{1,10}", fullmatch=True), st.integers())
def test_property_every_refusal_names_its_field_for_an_unknown_key(section, key, value):
    if key in ALLOWED[section]:
        return
    document = doc()
    document[section][key] = value
    error = refused_doc(document)
    assert error.field == f"{section}.{key}"
    assert str(error).startswith(f"{section}.{key}:")


@settings(max_examples=100, deadline=None)
@given(valid_documents())
def test_property_units_convert_and_never_guess(document):
    """The same sidecar in metres and radians is the same value as in millimetres and degrees."""
    base = sc.parse_sidecar(text(document))
    scaled = _in_metres_and_radians(document)
    converted = sc.parse_sidecar(text(scaled))
    for got, want in zip(_numbers(converted), _numbers(base), strict=True):
        assert got == pytest.approx(want, rel=1e-12, abs=1e-12)
    assert converted.parts == base.parts


def _in_metres_and_radians(document: dict) -> dict:
    import copy

    out = copy.deepcopy(document)
    out["units"] = {"length": "m", "angle": "rad"}
    joint, deviation, requirement = out["joint"], out["deviation"], out["requirement"]
    joint["origin_mm"] = [value / 1000.0 for value in joint["origin_mm"]]
    if joint["type"] == "revolute":
        joint["range"] = [value * math.pi / 180.0 for value in joint["range"]]
    else:
        joint["range"] = [value / 1000.0 for value in joint["range"]]
    deviation["range_mm"] = [value / 1000.0 for value in deviation["range_mm"]]
    requirement["minimum_mm"] = requirement["minimum_mm"] / 1000.0
    return out


def _numbers(parsed: sc.Sidecar) -> list[float]:
    return [
        *parsed.joint.origin_mm,
        *parsed.joint.range,
        *parsed.deviation.range_mm,
        parsed.requirement.minimum_mm,
    ]
