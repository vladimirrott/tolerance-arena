# SPDX-License-Identifier: EUPL-1.2
"""Versioned domain models, canonical hashes and separated result levels (issue 7).

The fixture document mirrors community spec section 5.2. The tests cover safe parsing, immutable
models, binding and scope validation, the two hash properties, unit spelling, threshold ambiguity,
inclusion, failed native queries and the campaign aggregation rule.
"""

from __future__ import annotations

import copy
import json

import pytest
import yaml
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from tolerance_arena import hashing, models, units

FIXTURE_YAML = """
schema_version: "1.0"
project_id: rotating-pin-demo
units:
  length: mm
  input_angle: deg
geometry:
  source: trusted_template
  template_id: rotating_pin_v1
  template_version: "1.0"
  parameters:
    pin_orbit_radius_mm: 40.0
    pin_radius_mm: 2.0
    obstacle_radius_mm: 2.0
    cylinder_height_mm: 8.0
    obstacle_placement_radius_mm: 46.0
    obstacle_placement_angle_deg: 45.0
bindings:
  obstacle_placement_radius:
    kind: template_parameter
    parameter: obstacle_placement_radius_mm
    unit: mm
joints:
  - id: arm_hinge
    type: revolute
    parent: base
    child: pin
    parent_frame:
      origin_mm: [0.0, 0.0, 0.0]
      orientation_quaternion_xyzw: [0.0, 0.0, 0.0, 1.0]
    child_frame:
      origin_mm: [0.0, 0.0, 0.0]
      orientation_quaternion_xyzw: [0.0, 0.0, 0.0, 1.0]
    axis: [0.0, 0.0, 1.0]
    limits_deg: [0.0, 90.0]
uncertainties:
  - id: placement_error
    target: obstacle_placement_radius
    kind: bounded_offset
    bounds: [-1.2, 1.2]
requirements:
  - id: pin_obstacle_clearance
    type: minimum_clearance
    occurrences: [pin, obstacle]
    minimum_mm: 1.50
allowed_contacts: []
design_space:
  editable_parameters:
    - target: obstacle_placement_radius
      bounds: [46.0, 47.0]
  immutable_parameters:
    - pin_orbit_radius_mm
    - pin_radius_mm
    - obstacle_radius_mm
    - cylinder_height_mm
    - obstacle_placement_angle_deg
search:
  strategy: differential_evolution
  seed: 42
  max_evaluations: 500
  max_wall_time_s: 120
"""


def fixture_document() -> dict:
    return yaml.safe_load(FIXTURE_YAML)


def scenario_document() -> dict:
    return {"joint_positions_deg": {"arm_hinge": 45.0}, "deviations_mm": {"placement_error": -1.2}}


def make_scope(kind="pair") -> models.Scope:
    if kind == "pair":
        return models.Scope(
            kind="pair",
            checked_pair=("pin", "obstacle"),
            sampled=True,
            statement=models.PAIR_SCOPE_STATEMENT,
        )
    return models.Scope(
        kind="sampled_grid",
        checked_pair=("pin", "obstacle"),
        sampled=True,
        statement=(
            "Sampled grid only: 2 points (1 angles x 2 offsets) for the pair pin/obstacle. "
            "This says nothing about angles or offsets between grid points, other occurrence "
            "pairs, or any assembly. Nothing else was checked."
        ),
    )


def make_verification(
    *,
    spec=None,
    design=None,
    scenario=None,
    execution="completed",
    relation="separated",
    distance=2.0,
    inclusion=False,
    kernel_status="completed",
    verdict="satisfied",
    reasons=(),
    threshold=1.5,
    scope=None,
):
    spec = spec or models.fixture_spec()
    design = design or models.DesignRevision.from_spec(spec)
    scenario = scenario or models.parse_scenario_document(spec, scenario_document())
    settings = models.NumericalSettings(minimum_clearance_mm=threshold)
    query = models.QueryResult(
        kernel_status=kernel_status,
        relation=relation,
        minimum_distance_mm=distance,
        witness_points_mm=None if distance is None else ((0.0, 0.0, 0.0), (distance, 0.0, 0.0)),
        inclusion=inclusion,
        settings=settings,
        native_error=None if kernel_status == "completed" else kernel_status,
    )
    constraint = models.ConstraintResult(
        requirement_id="pin_obstacle_clearance",
        verdict=verdict,
        measured_distance_mm=distance,
        threshold_mm=threshold,
        reason_codes=tuple(reasons),
    )
    return models.VerificationResult(
        policy_hash=spec.policy_hash(),
        design_hash=design.geometry_hash,
        scenario=scenario,
        execution=execution,
        query=query,
        constraints=(constraint,),
        scope=scope or make_scope(),
        verifier=(models.VersionFact(name="tolerance-arena", version="0.1.0"),),
    )


def make_campaign(results, conclusion, *, scope=None):
    return models.CampaignResult(
        execution="completed",
        conclusion=conclusion,
        scope=scope or make_scope("sampled_grid"),
        results=tuple(results),
    )


# --- safe parsing and versioned models ---------------------------------------------------------


def test_the_fixture_document_parses():
    spec = models.parse_spec_document(fixture_document())
    assert spec.schema_version == "1.0"
    assert spec.project_id == "rotating-pin-demo"
    assert spec.geometry.template_id == "rotating_pin_v1"
    assert spec.geometry.parameters.pin_radius_mm == 2.0
    assert spec.bindings[0].id == "obstacle_placement_radius"
    assert spec.requirements[0].minimum_mm == 1.5
    assert spec.search is not None and spec.search.seed == 42


def test_the_built_in_fixture_is_the_documented_sidecar():
    built = models.fixture_spec()
    parsed = models.parse_spec_document(fixture_document())
    assert hashing.canonical_bytes(built) == hashing.canonical_bytes(parsed)
    assert built.policy_hash() == parsed.policy_hash()
    design = models.DesignRevision.from_spec(built)
    assert design.parameters.obstacle_placement_radius_mm == 46.0
    assert len(design.geometry_hash) == 64


def test_models_are_frozen_all_the_way_down():
    spec = models.fixture_spec()
    design = models.DesignRevision.from_spec(spec)
    with pytest.raises(ValidationError):
        spec.project_id = "other"
    with pytest.raises(ValidationError):
        design.parameters.pin_radius_mm = 3.0
    with pytest.raises(ValidationError):
        spec.requirements[0].minimum_mm = 2.0


def test_unknown_fields_and_versions_are_refused():
    doc = fixture_document()
    doc["surprise"] = 1
    with pytest.raises(models.InvalidSpec):
        models.parse_spec_document(doc)
    doc = fixture_document()
    doc["schema_version"] = "2.0"
    with pytest.raises(models.InvalidSpec):
        models.parse_spec_document(doc)


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("units", "length"), "inch"),
        (("geometry", "source"), "step"),
        (("geometry", "template_id"), "unknown_v1"),
        (("geometry", "template_version"), "0.9"),
        (("geometry", "parameters", "pin_radius_mm"), True),
        (("geometry", "parameters", "pin_radius_mm"), "nan"),
        (("requirements", 0, "minimum_mm"), 0),
        (("requirements", 0, "minimum_mm"), -1.5),
    ],
)
def test_bad_documents_are_refused(path, value):
    doc = fixture_document()
    target = doc
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    with pytest.raises(models.InvalidSpec):
        models.parse_spec_document(doc)


def test_yaml_is_loaded_safely_and_json_is_accepted(tmp_path):
    hostile = tmp_path / "hostile.yaml"
    hostile.write_text("!!python/object/apply:os.getcwd []\n", encoding="utf-8")
    with pytest.raises(models.InvalidSpec):
        models.load_spec(hostile)
    two = tmp_path / "two.yaml"
    two.write_text("---\na: 1\n---\nb: 2\n", encoding="utf-8")
    with pytest.raises(models.InvalidSpec):
        models.load_spec(two)
    as_json = tmp_path / "mechanism.json"
    as_json.write_text(json.dumps(fixture_document()), encoding="utf-8")
    assert models.load_spec(as_json).project_id == "rotating-pin-demo"


# --- bindings, scopes and unsupported input ----------------------------------------------------


@pytest.mark.parametrize(
    ("mutate", "needle"),
    [
        (
            lambda d: d["bindings"]["obstacle_placement_radius"].update(parameter="gone_mm"),
            "parameter",
        ),
        (lambda d: d["bindings"]["obstacle_placement_radius"].update(unit="m"), "unit"),
        (lambda d: d["geometry"]["parameters"].pop("obstacle_placement_radius_mm"), "parameters"),
        (lambda d: d["uncertainties"][0].update(target="missing"), "target"),
        (lambda d: d["uncertainties"][0].update(bounds=[1.2, -1.2]), "bounds"),
        (lambda d: d["uncertainties"][0].update(bounds=[-1.3, 1.2]), "bounds"),
        (lambda d: d["requirements"][0].update(occurrences=[]), "occurrences"),
        (lambda d: d["requirements"][0].update(occurrences=["pin"]), "occurrences"),
        (lambda d: d["requirements"][0].update(occurrences=["pin", "pin"]), "occurrences"),
        (lambda d: d["requirements"][0].update(occurrences=["pin", "base"]), "occurrences"),
        (lambda d: d.update(requirements=[]), "requirement"),
        (lambda d: d.update(bindings={}), "binding"),
        (lambda d: d["design_space"]["editable_parameters"][0].update(target="missing"), "target"),
        (
            lambda d: d["design_space"]["editable_parameters"][0].update(bounds=[45.0, 47.0]),
            "bounds",
        ),
        (lambda d: d["design_space"]["immutable_parameters"].pop(), "immutable"),
        (lambda d: d["design_space"]["immutable_parameters"].append("extra_mm"), "immutable"),
        (lambda d: d.update(joints=[]), "joint"),
        (lambda d: d["joints"].append(copy.deepcopy(d["joints"][0])), "joint"),
        (lambda d: d["joints"][0].update(limits_deg=[0.0, 100.0]), "limits"),
        (lambda d: d["joints"][0].update(axis=[0.0, 0.0, 0.0]), "axis"),
        (
            lambda d: d["joints"][0]["parent_frame"].update(
                orientation_quaternion_xyzw=[0.0, 0.0, 0.0, 2.0]
            ),
            "quaternion",
        ),
        (
            lambda d: d.update(
                allowed_contacts=[{"occurrences": ["pin", "obstacle"], "region_id": "nowhere"}]
            ),
            "region",
        ),
    ],
)
def test_invalid_bindings_and_scopes_are_refused(mutate, needle):
    doc = fixture_document()
    mutate(doc)
    with pytest.raises(models.InvalidSpec) as caught:
        models.parse_spec_document(doc)
    assert needle in str(caught.value).lower()


def test_an_unsupported_shape_source_is_refused_by_the_fixture_command_helper():
    with pytest.raises(models.UnsupportedSpec):
        models.fixture_spec("assembly")


# --- canonical hashes --------------------------------------------------------------------------


def test_the_hash_ignores_key_order_and_unit_spelling():
    doc = fixture_document()
    spec = models.parse_spec_document(doc)
    reordered = dict(reversed(list(doc.items())))
    reordered["geometry"] = dict(reversed(list(doc["geometry"].items())))
    reordered["geometry"]["parameters"] = dict(
        reversed(list(doc["geometry"]["parameters"].items()))
    )
    assert hashing.canonical_bytes(models.parse_spec_document(reordered)) == (
        hashing.canonical_bytes(spec)
    )

    respelled = fixture_document()
    respelled["requirements"][0]["minimum_mm"] = "0.0015 m"
    respelled["geometry"]["parameters"]["obstacle_placement_radius_mm"] = "46000 um"
    respelled["joints"][0]["limits_deg"] = ["0 deg", "90°"]
    respelled["uncertainties"][0]["bounds"] = ["-0.0012 m", "1200 um"]
    respelled["design_space"]["editable_parameters"][0]["bounds"] = ["46000 um", "0.047 m"]
    assert hashing.canonical_bytes(models.parse_spec_document(respelled)) == (
        hashing.canonical_bytes(spec)
    )


def test_a_requirement_change_changes_the_policy_hash_not_the_design_hash():
    spec = models.fixture_spec()
    doc = fixture_document()
    doc["requirements"][0]["minimum_mm"] = 1.6
    changed = models.parse_spec_document(doc)
    assert changed.policy_hash() != spec.policy_hash()
    assert models.DesignRevision.from_spec(changed).geometry_hash == (
        models.DesignRevision.from_spec(spec).geometry_hash
    )


def test_a_bound_change_changes_the_policy_hash():
    spec = models.fixture_spec()
    doc = fixture_document()
    doc["uncertainties"][0]["bounds"] = [-1.1, 1.2]
    assert models.parse_spec_document(doc).policy_hash() != spec.policy_hash()


def test_an_editable_design_value_changes_only_the_design_hash():
    spec = models.fixture_spec()
    doc = fixture_document()
    doc["geometry"]["parameters"]["obstacle_placement_radius_mm"] = 46.5
    changed = models.parse_spec_document(doc)
    assert changed.policy_hash() == spec.policy_hash()
    assert models.DesignRevision.from_spec(changed).geometry_hash != (
        models.DesignRevision.from_spec(spec).geometry_hash
    )


def test_an_immutable_geometry_value_changes_both_hashes():
    spec = models.fixture_spec()
    doc = fixture_document()
    doc["geometry"]["parameters"]["pin_radius_mm"] = 2.1
    changed = models.parse_spec_document(doc)
    assert changed.policy_hash() != spec.policy_hash()
    assert models.DesignRevision.from_spec(changed).geometry_hash != (
        models.DesignRevision.from_spec(spec).geometry_hash
    )


def test_the_scenario_id_comes_from_canonical_inputs():
    spec = models.fixture_spec()
    first = models.parse_scenario_document(spec, scenario_document())
    reordered = {
        "deviations_mm": {"placement_error": "-0.0012 m"},
        "joint_positions_deg": {"arm_hinge": "45 deg"},
    }
    second = models.parse_scenario_document(spec, reordered)
    assert first.scenario_id == second.scenario_id
    assert first.angle_deg == 45.0 and first.offset_mm == -1.2
    other = models.parse_scenario_document(
        spec, {"joint_positions_deg": {"arm_hinge": 45.0}, "deviations_mm": {"placement_error": 0}}
    )
    assert other.scenario_id != first.scenario_id


@pytest.mark.parametrize(
    "document",
    [
        {},
        {"joint_positions_deg": {"arm_hinge": 45.0}},
        {"joint_positions_deg": {"arm_hinge": 45.0}, "deviations_mm": {}},
        {"joint_positions_deg": {"other": 45.0}, "deviations_mm": {"placement_error": 0}},
        {"joint_positions_deg": {"arm_hinge": 91.0}, "deviations_mm": {"placement_error": 0}},
        {"joint_positions_deg": {"arm_hinge": 45.0}, "deviations_mm": {"placement_error": 1.3}},
        {"joint_positions_deg": {"arm_hinge": True}, "deviations_mm": {"placement_error": 0}},
        {
            "joint_positions_deg": {"arm_hinge": 45.0},
            "deviations_mm": {"placement_error": 0},
            "extra": 1,
        },
    ],
)
def test_bad_scenarios_are_refused(document):
    with pytest.raises(models.InvalidSpec):
        models.parse_scenario_document(models.fixture_spec(), document)


# --- result levels stay separate ---------------------------------------------------------------


def test_a_completed_separated_gap_above_the_band_is_satisfied():
    result = make_verification(distance=2.0, verdict="satisfied")
    assert result.execution == "completed"
    assert result.query.relation == "separated"
    assert result.constraints[0].verdict == "satisfied"
    assert result.result_id


def test_a_failed_execution_never_satisfies():
    with pytest.raises(ValidationError):
        make_verification(
            execution="failed",
            relation="unknown",
            distance=None,
            kernel_status="kernel_query_failed",
            verdict="satisfied",
            reasons=("kernel_query_failed",),
        )


def test_a_failed_execution_is_indeterminate_with_no_measurement():
    result = make_verification(
        execution="failed",
        relation="unknown",
        distance=None,
        kernel_status="kernel_query_failed",
        verdict="indeterminate",
        reasons=("kernel_query_failed",),
    )
    assert result.query.minimum_distance_mm is None
    assert result.constraints[0].verdict == "indeterminate"


@pytest.mark.parametrize("verdict", ["satisfied", "violated"])
def test_an_unknown_relation_above_the_band_is_never_satisfied_or_violated(verdict):
    with pytest.raises(ValidationError):
        make_verification(
            relation="unknown",
            distance=2.0,
            verdict=verdict,
            reasons=() if verdict == "satisfied" else ("clearance_below_minimum",),
        )


def test_inclusion_evidence_is_not_a_separated_relation():
    with pytest.raises(ValidationError):
        models.QueryResult(
            kernel_status="completed",
            relation="separated",
            minimum_distance_mm=2.0,
            witness_points_mm=((0.0, 0.0, 0.0), (2.0, 0.0, 0.0)),
            inclusion=True,
            settings=models.NumericalSettings(),
        )


def test_inclusion_with_a_positive_gap_stays_indeterminate():
    result = make_verification(
        relation="unknown",
        distance=2.0,
        inclusion=True,
        verdict="indeterminate",
        reasons=("relation_unclassified",),
    )
    assert result.constraints[0].verdict == "indeterminate"


@pytest.mark.parametrize("distance", [1.5, 1.50001, 1.49999])
def test_threshold_ambiguity_cannot_be_called_either_way(distance):
    with pytest.raises(ValidationError):
        make_verification(distance=distance, verdict="satisfied")
    with pytest.raises(ValidationError):
        make_verification(distance=distance, verdict="violated")


def test_a_gap_just_above_the_band_is_satisfied():
    result = make_verification(distance=1.50002, verdict="satisfied")
    assert result.constraints[0].verdict == "satisfied"


def test_a_gap_below_the_band_is_violated_and_keeps_the_unknown_relation_reason():
    result = make_verification(
        relation="unknown",
        distance=0.8,
        verdict="violated",
        reasons=("clearance_below_minimum", "relation_unclassified"),
    )
    assert result.constraints[0].verdict == "violated"


def test_a_result_id_is_deterministic_and_binds_the_content():
    first = make_verification()
    second = make_verification()
    assert first.result_id == second.result_id
    with pytest.raises(ValidationError):
        models.VerificationResult(
            **{
                **first.model_dump(),
                "result_id": "0" * 64,
            }
        )


# --- campaign aggregation ----------------------------------------------------------------------


def test_one_violation_is_a_pair_scoped_finding_not_an_assembly_claim():
    violated = make_verification(
        relation="unknown",
        distance=0.8,
        verdict="violated",
        reasons=("clearance_below_minimum", "relation_unclassified"),
        scope=make_scope("sampled_grid"),
    )
    indeterminate = make_verification(
        execution="failed",
        relation="unknown",
        distance=None,
        kernel_status="kernel_query_failed",
        verdict="indeterminate",
        reasons=("kernel_query_failed",),
        scope=make_scope("sampled_grid"),
    )
    campaign = make_campaign([violated, indeterminate], "failure_found")
    assert campaign.conclusion == "failure_found"
    assert campaign.scope.checked_pair == ("pin", "obstacle")
    document = campaign.model_dump_json()
    assert "nothing else" in document.lower()
    assert "certified" not in document.lower()
    assert "collision_free" not in document.lower()
    assert "safe" not in document.lower()


def test_all_satisfied_points_are_no_failure_found_with_the_sampled_scope():
    campaign = make_campaign(
        [make_verification(scope=make_scope("sampled_grid"))], "no_failure_found"
    )
    assert campaign.conclusion == "no_failure_found"
    assert campaign.scope.sampled is True
    assert "Sampled grid only" in campaign.scope.statement


def test_a_failed_required_evaluation_makes_the_campaign_inconclusive():
    failed = make_verification(
        execution="failed",
        relation="unknown",
        distance=None,
        kernel_status="kernel_query_failed",
        verdict="indeterminate",
        reasons=("kernel_query_failed",),
        scope=make_scope("sampled_grid"),
    )
    campaign = make_campaign([failed], "inconclusive")
    assert campaign.conclusion == "inconclusive"


def test_no_failure_found_cannot_hide_an_indeterminate_point():
    indeterminate = make_verification(
        relation="unknown",
        distance=2.0,
        inclusion=True,
        verdict="indeterminate",
        reasons=("relation_unclassified",),
        scope=make_scope("sampled_grid"),
    )
    with pytest.raises(ValidationError):
        make_campaign([indeterminate], "no_failure_found")


def test_an_empty_campaign_has_no_conclusion():
    with pytest.raises(ValidationError):
        make_campaign([], "no_failure_found")


def test_a_scope_statement_cannot_claim_whole_assembly_safety():
    with pytest.raises(ValidationError):
        models.Scope(
            kind="pair",
            checked_pair=("pin", "obstacle"),
            sampled=True,
            statement="The pair pin/obstacle is SAFE and nothing else needs checking.",
        )


@settings(max_examples=100, deadline=None)
@given(
    verdicts=st.lists(
        st.sampled_from(["satisfied", "violated", "indeterminate"]), min_size=1, max_size=6
    )
)
def test_property_the_campaign_conclusion_follows_the_verdicts(verdicts):
    expected = (
        "failure_found"
        if "violated" in verdicts
        else "inconclusive"
        if "indeterminate" in verdicts
        else "no_failure_found"
    )
    results = []
    for verdict in verdicts:
        if verdict == "satisfied":
            results.append(make_verification(scope=make_scope("sampled_grid")))
        elif verdict == "violated":
            results.append(
                make_verification(
                    relation="unknown",
                    distance=0.8,
                    verdict="violated",
                    reasons=("clearance_below_minimum", "relation_unclassified"),
                    scope=make_scope("sampled_grid"),
                )
            )
        else:
            results.append(
                make_verification(
                    relation="unknown",
                    distance=2.0,
                    inclusion=True,
                    verdict="indeterminate",
                    reasons=("relation_unclassified",),
                    scope=make_scope("sampled_grid"),
                )
            )
    campaign = make_campaign(results, expected)
    assert campaign.conclusion == expected


# --- Correctness properties, ordinary Hypothesis versions -------------------------------------


@settings(max_examples=100, deadline=None)
@given(
    unit=st.sampled_from(["mm", "millimetres", "cm", "m", "um", "µm"]),
    reverse=st.booleans(),
)
def test_property_the_canonical_hash_ignores_key_order_and_unit_spelling(unit, reverse):
    doc = fixture_document()
    doc["requirements"][0]["minimum_mm"] = f"{units.length_from_mm(1.5, unit)} {unit}"
    if reverse:
        doc = dict(reversed(list(doc.items())))
        doc["geometry"] = dict(reversed(list(doc["geometry"].items())))
        doc["geometry"]["parameters"] = dict(reversed(list(doc["geometry"]["parameters"].items())))
    assert hashing.canonical_bytes(models.parse_spec_document(doc)) == hashing.canonical_bytes(
        models.fixture_spec()
    )


@settings(max_examples=100, deadline=None)
@given(
    field=st.sampled_from(["requirement", "uncertainty", "design_bound", "editable", "immutable"]),
    delta=st.floats(0.01, 0.9, allow_nan=False, allow_infinity=False),
)
def test_property_an_engineering_change_changes_the_policy_or_design_hash(field, delta):
    baseline = models.fixture_spec()
    baseline_design = models.DesignRevision.from_spec(baseline)
    doc = fixture_document()
    if field == "requirement":
        doc["requirements"][0]["minimum_mm"] = 1.5 + delta
    elif field == "uncertainty":
        doc["uncertainties"][0]["bounds"] = [-1.2, 1.2 - delta]
    elif field == "design_bound":
        doc["design_space"]["editable_parameters"][0]["bounds"] = [46.0, 47.0 - delta]
    elif field == "editable":
        doc["geometry"]["parameters"]["obstacle_placement_radius_mm"] = 46.0 + delta
    else:
        doc["geometry"]["parameters"]["pin_radius_mm"] = 2.0 + delta
    changed = models.parse_spec_document(doc)
    changed_design = models.DesignRevision.from_spec(changed)
    if field == "editable":
        assert changed.policy_hash() == baseline.policy_hash()
        assert changed_design.geometry_hash != baseline_design.geometry_hash
    elif field == "immutable":
        assert changed.policy_hash() != baseline.policy_hash()
        assert changed_design.geometry_hash != baseline_design.geometry_hash
    else:
        assert changed.policy_hash() != baseline.policy_hash()
        assert changed_design.geometry_hash == baseline_design.geometry_hash


@settings(max_examples=100, deadline=None)
@given(
    relation=st.sampled_from(["touching", "overlapping", "unknown"]),
    distance=st.floats(1.50002, 5.0, allow_nan=False, allow_infinity=False),
)
def test_property_an_unclassified_relation_never_satisfies(relation, distance):
    with pytest.raises(ValidationError):
        make_verification(relation=relation, distance=distance, verdict="satisfied")


@settings(max_examples=100, deadline=None)
@given(
    verdict=st.sampled_from(["satisfied", "violated"]),
    distance=st.floats(1.5 - 1e-5, 1.5 + 1e-5, allow_nan=False, allow_infinity=False),
)
def test_property_the_ambiguity_band_never_classifies(verdict, distance):
    with pytest.raises(ValidationError):
        make_verification(distance=distance, verdict=verdict)
