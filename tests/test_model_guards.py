# SPDX-License-Identifier: EUPL-1.2
"""Direct tests for the validation guards (issue 7 mutation coverage).

Each guard in ``units.py``, ``hashing.py`` and ``models.py`` has a test here or in
``tests/test_models.py`` and a matching ``TV`` mutant in ``scripts/mutation_check.py``.
"""

from __future__ import annotations

import copy

import pytest
from pydantic import ValidationError
from test_models import fixture_document, make_scope, make_verification, scenario_document

from tolerance_arena import hashing, models, units

# --- units -------------------------------------------------------------------------------------


def test_an_unknown_dimension_is_refused():
    with pytest.raises(units.UnitError):
        units.parse_quantity(1.0, "volume")


def test_a_non_text_unit_is_refused():
    with pytest.raises(units.UnitError):
        units.canonical_unit(1, "length")


# --- model input boundaries --------------------------------------------------------------------


def test_a_spec_must_be_a_mapping_with_string_keys():
    with pytest.raises(models.InvalidSpec):
        models.parse_spec_document([])
    with pytest.raises(models.InvalidSpec):
        models.parse_spec_document({1: "one"})


def test_a_spec_file_over_the_size_limit_is_refused(tmp_path):
    path = tmp_path / "huge.yaml"
    path.write_text("#" + "x" * models.MAX_SPEC_BYTES, encoding="utf-8")
    with pytest.raises(models.InvalidSpec) as caught:
        models.load_spec(path)
    assert "larger" in str(caught.value)


def test_units_must_already_be_the_canonical_system():
    doc = fixture_document()
    doc["units"]["length"] = "m"
    with pytest.raises(models.InvalidSpec):
        models.parse_spec_document(doc)
    doc = fixture_document()
    doc["units"]["input_angle"] = "rad"
    with pytest.raises(models.InvalidSpec):
        models.parse_spec_document(doc)


def test_a_parameter_without_a_supported_unit_suffix_is_refused():
    doc = fixture_document()
    doc["geometry"]["parameters"]["pin_radius"] = doc["geometry"]["parameters"].pop("pin_radius_mm")
    with pytest.raises(models.InvalidSpec) as caught:
        models.parse_spec_document(doc)
    assert "suffix" in str(caught.value)


def test_missing_geometry_parameters_are_named():
    doc = fixture_document()
    del doc["geometry"]["parameters"]["pin_radius_mm"]
    with pytest.raises(models.InvalidSpec) as caught:
        models.parse_spec_document(doc)
    assert "parameters" in str(caught.value)


def test_an_origin_needs_three_coordinates():
    doc = fixture_document()
    doc["joints"][0]["parent_frame"]["origin_mm"] = [0.0, 0.0]
    with pytest.raises(models.InvalidSpec) as caught:
        models.parse_spec_document(doc)
    assert "three" in str(caught.value)


def test_limits_need_two_ordered_values_inside_the_fixture():
    doc = fixture_document()
    doc["joints"][0]["limits_deg"] = [0.0]
    with pytest.raises(models.InvalidSpec) as caught:
        models.parse_spec_document(doc)
    assert "lower and an upper" in str(caught.value)
    doc = fixture_document()
    doc["joints"][0]["limits_deg"] = [90.0, 0.0]
    with pytest.raises(models.InvalidSpec):
        models.parse_spec_document(doc)


def test_uncertainty_bounds_need_two_values():
    doc = fixture_document()
    doc["uncertainties"][0]["bounds"] = [0.0]
    with pytest.raises(models.InvalidSpec) as caught:
        models.parse_spec_document(doc)
    assert "lower and an upper" in str(caught.value)


def test_design_bounds_must_be_ordered():
    doc = fixture_document()
    doc["design_space"]["editable_parameters"][0]["bounds"] = [47.0, 46.0]
    with pytest.raises(models.InvalidSpec):
        models.parse_spec_document(doc)
    doc = fixture_document()
    doc["design_space"]["editable_parameters"][0]["bounds"] = [46.0]
    with pytest.raises(models.InvalidSpec) as caught:
        models.parse_spec_document(doc)
    assert "lower and an upper" in str(caught.value)


def test_empty_joints_and_uncertainties_say_so():
    doc = fixture_document()
    doc["joints"] = []
    with pytest.raises(models.InvalidSpec) as caught:
        models.parse_spec_document(doc)
    assert "at least one joint" in str(caught.value)
    doc = fixture_document()
    doc["uncertainties"] = []
    with pytest.raises(models.InvalidSpec) as caught:
        models.parse_spec_document(doc)
    assert "at least one uncertainty" in str(caught.value)


def test_an_unsupported_uncertainty_target_is_named():
    doc = fixture_document()
    doc["bindings"]["pin_radius"] = {
        "kind": "template_parameter",
        "parameter": "pin_radius_mm",
        "unit": "mm",
    }
    doc["uncertainties"][0]["target"] = "pin_radius"
    with pytest.raises(models.InvalidSpec) as caught:
        models.parse_spec_document(doc)
    assert "unsupported" in str(caught.value)


def test_an_unsupported_editable_target_is_named():
    doc = fixture_document()
    doc["bindings"]["pin_radius"] = {
        "kind": "template_parameter",
        "parameter": "pin_radius_mm",
        "unit": "mm",
    }
    doc["design_space"]["editable_parameters"].append(
        {"target": "pin_radius", "bounds": [1.0, 2.0]}
    )
    with pytest.raises(models.InvalidSpec) as caught:
        models.parse_spec_document(doc)
    assert "unsupported" in str(caught.value)


def test_duplicate_requirement_ids_are_refused():
    doc = fixture_document()
    doc["requirements"].append(copy.deepcopy(doc["requirements"][0]))
    with pytest.raises(models.InvalidSpec) as caught:
        models.parse_spec_document(doc)
    assert "unique" in str(caught.value)


def test_a_missing_design_space_is_refused():
    doc = fixture_document()
    del doc["design_space"]
    with pytest.raises(models.InvalidSpec) as caught:
        models.parse_spec_document(doc)
    assert "design_space" in str(caught.value)


def test_duplicate_binding_ids_are_refused():
    doc = fixture_document()
    doc["bindings"] = [
        {
            "id": "obstacle_placement_radius",
            "kind": "template_parameter",
            "parameter": "obstacle_placement_radius_mm",
            "unit": "mm",
        },
        {
            "id": "obstacle_placement_radius",
            "kind": "template_parameter",
            "parameter": "obstacle_placement_radius_mm",
            "unit": "mm",
        },
    ]
    with pytest.raises(ValidationError):
        models.MechanismSpec.model_validate(doc)


# --- hashes and ids ----------------------------------------------------------------------------


def test_design_hash_and_revision_id_are_checked():
    design = models.DesignRevision.from_spec(models.fixture_spec())
    with pytest.raises(ValidationError):
        models.DesignRevision.model_validate(design.model_copy(update={"geometry_hash": "0" * 64}))
    with pytest.raises(ValidationError):
        models.DesignRevision.model_validate(
            design.model_copy(update={"revision_id": "rev-" + "0" * 64})
        )


def test_a_scenario_id_is_checked():
    scenario = models.parse_scenario_document(models.fixture_spec(), scenario_document())
    with pytest.raises(ValidationError):
        models.Scenario.model_validate(
            scenario.model_copy(update={"scenario_id": "scenario-" + "0" * 64})
        )


def test_the_ambiguity_band_must_be_narrower_than_the_requirement():
    with pytest.raises(ValidationError):
        models.NumericalSettings(minimum_clearance_mm=1.5, ambiguity_band_mm=1.5)


# --- query result guards -----------------------------------------------------------------------


def query(**changes):
    base = {
        "kernel_status": "completed",
        "relation": "separated",
        "minimum_distance_mm": 2.0,
        "witness_points_mm": ((0.0, 0.0, 0.0), (2.0, 0.0, 0.0)),
        "inclusion": False,
        "settings": models.NumericalSettings(),
        "native_error": None,
    }
    return models.QueryResult(**{**base, **changes})


def test_a_completed_query_needs_a_measurement():
    with pytest.raises(ValidationError):
        query(minimum_distance_mm=None, witness_points_mm=None, relation="unknown")


def test_a_completed_query_has_no_native_error():
    with pytest.raises(ValidationError):
        query(native_error="kernel_not_done")


def test_an_unfinished_query_carries_no_measurement():
    with pytest.raises(ValidationError):
        query(
            kernel_status="kernel_query_failed",
            relation="unknown",
            native_error="kernel_not_done",
        )


def test_an_unfinished_query_has_an_unknown_relation():
    with pytest.raises(ValidationError):
        query(
            kernel_status="kernel_query_failed",
            relation="touching",
            minimum_distance_mm=None,
            witness_points_mm=None,
            native_error="kernel_not_done",
        )


def test_an_unfinished_query_names_its_native_error():
    with pytest.raises(ValidationError):
        query(
            kernel_status="kernel_query_failed",
            relation="unknown",
            minimum_distance_mm=None,
            witness_points_mm=None,
            native_error=None,
        )


def test_separated_needs_a_gap_above_the_oracle_tolerance():
    with pytest.raises(ValidationError):
        query(minimum_distance_mm=1e-6, witness_points_mm=((0.0, 0.0, 0.0), (1e-6, 0.0, 0.0)))


# --- scope guards ------------------------------------------------------------------------------


def test_a_checked_pair_is_two_distinct_names():
    with pytest.raises(ValidationError):
        models.Scope(
            kind="pair",
            checked_pair=("pin", "pin"),
            sampled=True,
            statement=models.PAIR_SCOPE_STATEMENT,
        )


def test_a_scope_must_say_nothing_else_was_checked():
    with pytest.raises(ValidationError):
        models.Scope(
            kind="pair",
            checked_pair=("pin", "obstacle"),
            sampled=True,
            statement="Checked the pair pin/obstacle.",
        )


def test_a_grid_scope_starts_with_the_sampled_prefix():
    with pytest.raises(ValidationError):
        models.Scope(
            kind="sampled_grid",
            checked_pair=("pin", "obstacle"),
            sampled=True,
            statement="Two points for the pair pin/obstacle. Nothing else was checked.",
        )


def test_a_pair_scope_names_the_pair():
    with pytest.raises(ValidationError):
        models.Scope(
            kind="pair",
            checked_pair=("pin", "obstacle"),
            sampled=True,
            statement="One pose only. Nothing else was checked.",
        )


# --- verification and campaign guards ----------------------------------------------------------


def test_a_completed_execution_needs_a_completed_query():
    with pytest.raises(ValidationError):
        make_verification(
            execution="completed",
            relation="unknown",
            distance=None,
            kernel_status="kernel_query_failed",
            verdict="indeterminate",
            reasons=("kernel_query_failed",),
        )


def test_an_unfinished_execution_cannot_carry_a_completed_query():
    with pytest.raises(ValidationError):
        make_verification(execution="failed", verdict="indeterminate")


def test_a_verification_needs_a_constraint():
    base = make_verification()
    with pytest.raises(ValidationError):
        models.VerificationResult(
            **{**base.model_dump(exclude={"result_id", "constraints"}), "constraints": ()}
        )


def test_a_constraint_measurement_must_match_the_query():
    base = make_verification()
    constraint = base.constraints[0].model_copy(update={"measured_distance_mm": 2.5})
    with pytest.raises(ValidationError):
        models.VerificationResult(
            **{
                **base.model_dump(exclude={"result_id", "constraints"}),
                "constraints": (constraint,),
            }
        )


def test_a_constraint_threshold_must_match_the_settings():
    base = make_verification()
    constraint = base.constraints[0].model_copy(update={"threshold_mm": 0.5})
    with pytest.raises(ValidationError):
        models.VerificationResult(
            **{
                **base.model_dump(exclude={"result_id", "constraints"}),
                "constraints": (constraint,),
            }
        )


def test_a_satisfied_verdict_has_no_reason_codes():
    with pytest.raises(ValidationError):
        make_verification(verdict="satisfied", reasons=("relation_unclassified",))


def test_a_campaign_scope_is_a_sampled_grid():
    result = make_verification()
    with pytest.raises(ValidationError):
        models.CampaignResult(
            execution="completed",
            conclusion="no_failure_found",
            scope=make_scope("pair"),
            results=(result,),
        )


def test_a_campaign_and_its_results_name_the_same_pair():
    other_scope = models.Scope(
        kind="sampled_grid",
        checked_pair=("pin", "other"),
        sampled=True,
        statement=("Sampled grid only: 1 points for the pair pin/other. Nothing else was checked."),
    )
    result = make_verification(scope=other_scope)
    with pytest.raises(ValidationError):
        models.CampaignResult(
            execution="completed",
            conclusion="no_failure_found",
            scope=make_scope("sampled_grid"),
            results=(result,),
        )


def test_an_unfinished_campaign_cannot_report_no_failure_found():
    result = make_verification(scope=make_scope("sampled_grid"))
    with pytest.raises(ValidationError):
        models.CampaignResult(
            execution="failed",
            conclusion="no_failure_found",
            scope=make_scope("sampled_grid"),
            results=(result,),
        )


def test_a_campaign_id_is_checked():
    campaign = models.CampaignResult(
        execution="completed",
        conclusion="no_failure_found",
        scope=make_scope("sampled_grid"),
        results=(make_verification(scope=make_scope("sampled_grid")),),
    )
    with pytest.raises(ValidationError):
        models.CampaignResult.model_validate(campaign.model_copy(update={"campaign_id": "0" * 64}))


def test_verify_refuses_a_multi_requirement_spec():
    spec = models.fixture_spec()
    doc = fixture_document()
    doc["requirements"].append(
        {
            "id": "other",
            "type": "minimum_clearance",
            "occurrences": ["pin", "obstacle"],
            "minimum_mm": 2.0,
        }
    )
    multi = models.parse_spec_document(doc)
    design = models.DesignRevision.from_spec(multi)
    scenario = models.parse_scenario_document(multi, scenario_document())
    with pytest.raises(models.UnsupportedSpec):
        models.require_verifiable(multi, design, scenario)
    assert spec.policy_hash() != multi.policy_hash()


def test_verify_refuses_a_scenario_bound_to_another_policy():
    spec = models.fixture_spec()
    scenario = models.parse_scenario_document(spec, scenario_document())
    doc = fixture_document()
    doc["requirements"][0]["minimum_mm"] = 1.6
    changed = models.parse_spec_document(doc)
    with pytest.raises(models.InvalidSpec):
        models.require_verifiable(changed, models.DesignRevision.from_spec(changed), scenario)


def test_canonical_hashing_refuses_a_non_string_key_and_non_json_values():
    with pytest.raises(TypeError):
        hashing.canonical_bytes({1: "one"})
    with pytest.raises((TypeError, ValueError)):
        hashing.canonical_bytes(object())


def test_verify_refuses_a_design_from_another_template():
    spec = models.fixture_spec()
    design = models.DesignRevision.from_spec(spec)
    scenario = models.parse_scenario_document(spec, scenario_document())
    other = design.model_copy(update={"template_id": "other_v1"})
    with pytest.raises(models.UnsupportedSpec):
        models.require_verifiable(spec, other, scenario)


def test_the_mapping_and_sequence_helpers_name_the_problem():
    with pytest.raises(models.InvalidSpec) as caught:
        models._mapping([], "specification")
    assert "must be a mapping" in str(caught.value)
    with pytest.raises(models.InvalidSpec) as caught:
        models._mapping({1: "one"}, "specification")
    assert "non-string key" in str(caught.value)
    with pytest.raises(models.InvalidSpec) as caught:
        models._sequence("abc", "origin_mm")
    assert "must be a list" in str(caught.value)


# --- issue 15: guards not covered by the typed-verifier mutants -------------------------------


def test_a_geometry_parameter_name_must_be_text():
    doc = fixture_document()
    doc["geometry"]["parameters"][3] = 4.0
    with pytest.raises(models.InvalidSpec, match="not text"):
        models.parse_spec_document(doc)


@pytest.mark.parametrize("bindings", [{3: {}}, {"broken": 3}])
def test_a_binding_mapping_needs_text_ids_and_mapping_bodies(bindings):
    doc = fixture_document()
    doc["bindings"] = bindings
    with pytest.raises(models.InvalidSpec, match="bindings must map an id to a binding object"):
        models.parse_spec_document(doc)


def test_a_scope_pair_cannot_have_an_empty_occurrence():
    with pytest.raises(ValidationError, match="non-empty"):
        models.Scope(
            kind="pair",
            checked_pair=("", "obstacle"),
            sampled=True,
            statement=models.PAIR_SCOPE_STATEMENT,
        )


def test_binding_unit_normalization_falls_back_to_angle_units():
    binding = models.Binding(
        id="angular_play",
        kind="template_parameter",
        parameter="angular_play_deg",
        unit="deg",
    )
    assert binding.unit == "deg"


def test_verifiable_design_checks_the_template_version_separately():
    spec = models.fixture_spec()
    scenario = models.parse_scenario_document(spec, models.fixture_scenario_document())
    design = models.DesignRevision.from_spec(spec)
    changed = design.model_copy(update={"template_version": "0.0"})
    with pytest.raises(models.UnsupportedSpec, match="template"):
        models.require_verifiable(spec, changed, scenario)


def test_verifiable_scenario_checks_the_design_hash_separately():
    spec = models.fixture_spec()
    scenario = models.parse_scenario_document(spec, models.fixture_scenario_document())
    design = models.DesignRevision.from_spec(spec)
    changed = scenario.model_copy(update={"design_hash": "0" * 64})
    with pytest.raises(models.InvalidSpec, match="different specification or design"):
        models.require_verifiable(spec, design, changed)


def test_a_non_utf8_spec_file_is_refused(tmp_path):
    path = tmp_path / "bad.yaml"
    path.write_bytes(b"\xff")
    with pytest.raises(models.InvalidSpec, match="UTF-8"):
        models.load_spec(path)


@pytest.mark.parametrize(
    ("model", "document"),
    [
        (models.Units, {"length": "mm", "input_angle": "deg"}),
        (models.GeometryParameters, dict(models.FIXTURE_PARAMETERS)),
        (
            models.Binding,
            {
                "id": "binding",
                "kind": "template_parameter",
                "parameter": "angular_play_deg",
                "unit": "deg",
            },
        ),
        (
            models.Frame,
            {
                "origin_mm": (0.0, 0.0, 0.0),
                "orientation_quaternion_xyzw": (0.0, 0.0, 0.0, 1.0),
            },
        ),
        (
            models.Joint,
            {
                "id": "arm_hinge",
                "type": "revolute",
                "parent": "base",
                "child": "pin",
                "parent_frame": {
                    "origin_mm": (0.0, 0.0, 0.0),
                    "orientation_quaternion_xyzw": (0.0, 0.0, 0.0, 1.0),
                },
                "child_frame": {
                    "origin_mm": (0.0, 0.0, 0.0),
                    "orientation_quaternion_xyzw": (0.0, 0.0, 0.0, 1.0),
                },
                "axis": (0.0, 0.0, 1.0),
                "limits_deg": (0.0, 90.0),
            },
        ),
        (
            models.Uncertainty,
            {
                "id": "placement_error",
                "target": "obstacle_placement_radius",
                "kind": "bounded_offset",
                "bounds": (-1.2, 1.2),
            },
        ),
        (
            models.Requirement,
            {
                "id": "clearance",
                "type": "minimum_clearance",
                "occurrences": ("pin", "obstacle"),
                "minimum_mm": 1.5,
            },
        ),
        (
            models.EditableParameter,
            {"target": "obstacle_placement_radius", "bounds": (46.0, 47.0)},
        ),
        (models.MechanismSpec, fixture_document()),
    ],
)
def test_model_normalizers_reject_non_mapping_input(model, document):
    with pytest.raises(ValidationError):
        model.model_validate(list(document.items()))
