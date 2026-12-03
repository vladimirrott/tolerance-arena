# SPDX-License-Identifier: EUPL-1.2
"""Repair policy, frozen validation boundary and candidate identity (issue 10).

The ordinary Hypothesis versions of the Correctness properties live at the end of this file.
No CAD, model, network or provider credential is used.
"""

from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from tolerance_arena import hashing, repair_policy


def case(case_id: str = "case-1", angle_deg: float = 45.0, offset_mm: float = -1.2):
    return repair_policy.ValidationCase(case_id=case_id, angle_deg=angle_deg, offset_mm=offset_mm)


def frozen(*cases):
    return repair_policy.freeze_validation_cases(cases or (case(),))


def policy(**overrides):
    overrides.setdefault("frozen_validation", frozen())
    return repair_policy.default_policy(**overrides)


def test_the_default_policy_declares_one_allowed_binding():
    p = policy()
    assert len(p.allowed_bindings) == 1
    binding = p.allowed_bindings[0]
    assert binding.binding_id == "obstacle_placement_radius"
    assert binding.parameter == "obstacle_placement_radius_mm"
    assert (binding.minimum, binding.maximum) == (46.0, 47.0)
    assert p.policy_hash() == p.policy_hash()


def test_at_most_three_bindings_with_unique_ids():
    bindings = tuple(
        repair_policy.AllowedBinding(
            binding_id=f"b{index}",
            parameter=f"p{index}",
            unit="mm",
            minimum=1.0,
            maximum=2.0,
        )
        for index in range(4)
    )
    with pytest.raises(ValidationError):
        repair_policy.RepairPolicy(
            requirement=repair_policy.ClearanceRequirement(),
            allowed_bindings=bindings,
            design_note="note",
            frozen_validation=frozen(),
        )
    duplicate = bindings[:2] + (bindings[0],)
    with pytest.raises(ValidationError):
        repair_policy.RepairPolicy(
            requirement=repair_policy.ClearanceRequirement(),
            allowed_bindings=duplicate,
            design_note="note",
            frozen_validation=frozen(),
        )


def test_an_infeasible_allowed_range_is_rejected():
    with pytest.raises(ValidationError):
        repair_policy.AllowedBinding(
            binding_id="b",
            parameter="p",
            unit="mm",
            minimum=47.0,
            maximum=46.0,
        )


def test_frozen_validation_cases_are_hashed_before_a_proposal_exists():
    first = case("first")
    second = case("second", angle_deg=30.0)
    frozen_set = repair_policy.freeze_validation_cases((first, second))
    assert frozen_set.cases == (first, second)
    assert frozen_set.cases_sha256 == frozen_set.content_hash()
    assert frozen_set.cases_sha256 == hashing.canonical_sha256(
        {"schema_version": "1.0", "cases": (first, second)}
    )
    with pytest.raises(ValidationError):
        repair_policy.freeze_validation_cases(())


def test_a_forged_frozen_hash_is_rejected():
    frozen_set = frozen()
    forged = frozen_set.model_copy(update={"cases_sha256": "0" * 64})
    with pytest.raises(ValidationError):
        repair_policy.RepairPolicy(
            requirement=repair_policy.ClearanceRequirement(),
            allowed_bindings=repair_policy.default_allowed_bindings(),
            design_note="note",
            frozen_validation=forged,
        )


def test_the_policy_hash_covers_requirement_bounds_cases_and_design_note():
    baseline = policy()
    changed_requirement = baseline.model_copy(
        update={
            "requirement": baseline.requirement.model_copy(update={"minimum_clearance_mm": 1.6})
        }
    )
    changed_bounds = baseline.model_copy(update={"offset_bounds_mm": (-1.0, 1.0)})
    changed_cases = baseline.model_copy(
        update={"frozen_validation": frozen(case("other", angle_deg=10.0))}
    )
    changed_note = baseline.model_copy(update={"design_note": "a different note"})
    assert baseline.policy_hash() != changed_requirement.policy_hash()
    assert baseline.policy_hash() != changed_bounds.policy_hash()
    assert baseline.policy_hash() != changed_cases.policy_hash()
    assert baseline.policy_hash() != changed_note.policy_hash()


def test_the_original_revision_uses_the_default_nominal_value():
    p = policy()
    original = repair_policy.original_revision(p)
    assert original.value_of("obstacle_placement_radius") == 46.0
    assert original.policy_hash == p.policy_hash()
    assert original.revision_id == f"rev-{original.design_revision_hash()}"
    assert original.parent_revision_id is None


def test_a_design_edit_changes_only_the_revision_hash():
    p = policy()
    original = repair_policy.original_revision(p)
    edited = original.model_copy(
        update={
            "parameters": (
                repair_policy.ParameterValue(binding_id="obstacle_placement_radius", value_mm=46.8),
            )
        }
    )
    assert edited.design_revision_hash() != original.design_revision_hash()
    assert edited.revision_id != original.revision_id
    assert p.policy_hash() == p.policy_hash()


def test_a_policy_edit_changes_only_the_policy_hash():
    p = policy()
    original = repair_policy.original_revision(p)
    edited_policy = repair_policy.default_policy(
        frozen_validation=frozen(),
        requirement=repair_policy.ClearanceRequirement(minimum_clearance_mm=1.6),
    )
    edited_original = repair_policy.original_revision(edited_policy)
    assert edited_policy.policy_hash() != p.policy_hash()
    assert edited_original.design_revision_hash() == original.design_revision_hash()


def test_a_custom_binding_needs_an_original_value_inside_its_range():
    custom = repair_policy.AllowedBinding(
        binding_id="pin_radius",
        parameter="pin_radius_mm",
        unit="mm",
        minimum=1.5,
        maximum=2.5,
    )
    p = policy(allowed_bindings=(custom,))
    with pytest.raises(repair_policy.InvalidPolicy):
        repair_policy.original_revision(p)
    with pytest.raises(repair_policy.InvalidPolicy):
        repair_policy.original_revision(p, values={"pin_radius": 3.0})
    original = repair_policy.original_revision(p, values={"pin_radius": 2.0})
    assert original.value_of("pin_radius") == 2.0


def change(binding_id: str, value: float):
    return repair_policy.BindingChange(binding_id=binding_id, new_nominal_value_mm=value)


def candidate(p, original, *changes, **overrides):
    payload = {
        "source_counterexample_id": "cx-1",
        "base_design_revision_id": original.revision_id,
        "policy_hash": p.policy_hash(),
        "changes": tuple(changes),
        "rationale": "Increase the nominal radius.",
        "evidence_ids": ("res-0123456789abcdef",),
    }
    payload.update(overrides)
    return repair_policy.RepairCandidate(**payload)


def two_binding_policy():
    pin = repair_policy.AllowedBinding(
        binding_id="pin_radius",
        parameter="pin_radius_mm",
        unit="mm",
        minimum=1.5,
        maximum=2.5,
    )
    return policy(allowed_bindings=repair_policy.default_allowed_bindings() + (pin,))


def test_a_valid_candidate_changes_only_the_allowed_binding():
    p = policy()
    original = repair_policy.original_revision(p)
    validated = repair_policy.validate_candidate(
        candidate(p, original, change("obstacle_placement_radius", 46.8)), p, original
    )
    revision = validated.revision
    assert revision.value_of("obstacle_placement_radius") == 46.8
    assert original.value_of("obstacle_placement_radius") == 46.0
    assert revision.policy_hash == p.policy_hash()
    assert revision.parent_revision_id == original.revision_id
    assert revision.design_revision_hash() != original.design_revision_hash()
    assert validated.changed_bindings == ("obstacle_placement_radius",)


def test_stale_identity_and_policy_tampering_are_rejected():
    p = policy()
    original = repair_policy.original_revision(p)
    stale = candidate(
        p,
        original,
        change("obstacle_placement_radius", 46.8),
        base_design_revision_id=f"rev-{'0' * 64}",
    )
    with pytest.raises(repair_policy.InvalidCandidate, match="stale_base_revision"):
        repair_policy.validate_candidate(stale, p, original)

    mismatched = candidate(
        p, original, change("obstacle_placement_radius", 46.8), policy_hash="0" * 64
    )
    with pytest.raises(repair_policy.InvalidCandidate, match="policy_hash_mismatch"):
        repair_policy.validate_candidate(mismatched, p, original)

    tampered_policy = repair_policy.default_policy(
        frozen_validation=frozen(),
        requirement=repair_policy.ClearanceRequirement(minimum_clearance_mm=1.4),
    )
    with pytest.raises(repair_policy.InvalidCandidate, match="policy_hash_mismatch"):
        repair_policy.validate_candidate(
            candidate(p, original, change("obstacle_placement_radius", 46.8)),
            tampered_policy,
            original,
        )

    other_policy = repair_policy.default_policy(
        frozen_validation=frozen(),
        requirement=repair_policy.ClearanceRequirement(minimum_clearance_mm=1.6),
    )
    other_original = repair_policy.original_revision(other_policy)
    with pytest.raises(repair_policy.InvalidCandidate, match="stale_original_policy"):
        repair_policy.validate_candidate(
            candidate(p, original, change("obstacle_placement_radius", 46.8)),
            p,
            other_original,
        )


def test_an_invalid_edit_is_rejected():
    p = policy()
    original = repair_policy.original_revision(p)
    with pytest.raises(repair_policy.InvalidCandidate, match="unsupported_binding"):
        repair_policy.validate_candidate(
            candidate(p, original, change("pin_radius", 2.1)), p, original
        )
    with pytest.raises(repair_policy.InvalidCandidate, match="out_of_range"):
        repair_policy.validate_candidate(
            candidate(p, original, change("obstacle_placement_radius", 47.5)), p, original
        )
    with pytest.raises(repair_policy.InvalidCandidate, match="out_of_range"):
        repair_policy.validate_candidate(
            candidate(p, original, change("obstacle_placement_radius", 45.9)), p, original
        )
    with pytest.raises(repair_policy.InvalidCandidate, match="no_design_change"):
        repair_policy.validate_candidate(
            candidate(p, original, change("obstacle_placement_radius", 46.0)), p, original
        )
    with pytest.raises(ValidationError):
        repair_policy.BindingChange(
            binding_id="obstacle_placement_radius", new_nominal_value_mm=True
        )
    with pytest.raises(ValidationError):
        repair_policy.BindingChange(
            binding_id="obstacle_placement_radius", new_nominal_value_mm=float("nan")
        )
    with pytest.raises(ValidationError):
        repair_policy.BindingChange(
            binding_id="obstacle_placement_radius", new_nominal_value_mm=float("inf")
        )


def test_a_candidate_needs_one_to_three_unique_changes():
    p = policy()
    original = repair_policy.original_revision(p)
    with pytest.raises(ValidationError):
        repair_policy.RepairCandidate(
            source_counterexample_id="cx-1",
            base_design_revision_id=original.revision_id,
            policy_hash=p.policy_hash(),
            changes=(),
            rationale="none",
        )
    with pytest.raises(ValidationError):
        candidate(
            p,
            original,
            change("obstacle_placement_radius", 46.8),
            change("obstacle_placement_radius", 46.9),
        )
    with pytest.raises(ValidationError):
        candidate(
            p,
            original,
            change("obstacle_placement_radius", 46.8),
            change("a", 1.0),
            change("b", 1.0),
            change("c", 1.0),
        )


def test_a_two_binding_candidate_needs_both_declared_and_in_range():
    p = two_binding_policy()
    original = repair_policy.original_revision(p, values={"pin_radius": 2.0})
    validated = repair_policy.validate_candidate(
        candidate(
            p,
            original,
            change("obstacle_placement_radius", 46.8),
            change("pin_radius", 2.1),
        ),
        p,
        original,
    )
    assert validated.revision.value_of("obstacle_placement_radius") == 46.8
    assert validated.revision.value_of("pin_radius") == 2.1
    assert validated.changed_bindings == ("obstacle_placement_radius", "pin_radius")
    with pytest.raises(repair_policy.InvalidCandidate, match="out_of_range"):
        repair_policy.validate_candidate(
            candidate(
                p,
                original,
                change("obstacle_placement_radius", 46.8),
                change("pin_radius", 2.6),
            ),
            p,
            original,
        )
    with pytest.raises(repair_policy.InvalidCandidate, match="unsupported_binding"):
        repair_policy.validate_candidate(
            candidate(
                p,
                original,
                change("obstacle_placement_radius", 46.8),
                change("obstacle_radius", 2.1),
            ),
            p,
            original,
        )


def test_the_proposal_scope_exposes_only_allowed_bindings_and_ranges():
    p = repair_policy.default_policy(
        frozen_validation=frozen(case("FROZEN-SENTINEL")),
        requirement=repair_policy.ClearanceRequirement(statement="REQUIREMENT-SENTINEL"),
        design_note="DESIGN-NOTE-SENTINEL",
    )
    scope = repair_policy.proposal_scope(p)
    assert set(type(scope).model_fields) == {"allowed_bindings"}
    assert scope.allowed_bindings == p.allowed_bindings
    document = hashing.canonical_bytes(scope)
    assert b"FROZEN-SENTINEL" not in document
    assert b"DESIGN-NOTE-SENTINEL" not in document
    assert b"REQUIREMENT-SENTINEL" not in document


def test_frozen_cases_change_the_policy_hash_but_not_the_proposal_scope():
    first = policy()
    second = policy(frozen_validation=frozen(case("another", angle_deg=5.0)))
    assert first.policy_hash() != second.policy_hash()
    assert hashing.canonical_bytes(repair_policy.proposal_scope(first)) == hashing.canonical_bytes(
        repair_policy.proposal_scope(second)
    )


def test_the_proposal_scope_refuses_a_forged_empty_frozen_set():
    p = policy()
    forged = p.model_copy(
        update={"frozen_validation": p.frozen_validation.model_copy(update={"cases": ()})}
    )
    with pytest.raises(repair_policy.InvalidPolicy):
        repair_policy.proposal_scope(forged)


def ledger_for(p=None, original=None):
    p = p or policy()
    original = original or repair_policy.original_revision(p)
    files = (
        repair_policy.FileDigest(name="design.json", sha256="1" * 64),
        repair_policy.FileDigest(name="specification.json", sha256="2" * 64),
    )
    evidence = (
        repair_policy.EvidenceArtifact(
            name="result.json", sha256="3" * 64, result_id="res-0123456789abcdef"
        ),
    )
    return repair_policy.RevisionLedger(
        policy=p,
        original=original,
        original_files=files,
        evidence=evidence,
    )


def test_apply_and_undo_leave_the_original_files_and_evidence_intact():
    p = policy()
    original = repair_policy.original_revision(p)
    ledger = ledger_for(p, original)
    validated = repair_policy.validate_candidate(
        candidate(p, original, change("obstacle_placement_radius", 46.8)), p, original
    )
    before = (
        hashing.canonical_bytes(ledger.original),
        hashing.canonical_bytes(ledger.original_files),
        hashing.canonical_bytes(ledger.evidence),
    )
    applied = ledger.apply(validated)
    assert applied.active_revision_id == validated.revision.revision_id
    assert applied.candidates == (validated.revision,)
    assert (
        hashing.canonical_bytes(applied.original),
        hashing.canonical_bytes(applied.original_files),
        hashing.canonical_bytes(applied.evidence),
    ) == before

    restored = applied.undo()
    assert restored.active_revision_id == original.revision_id
    assert restored.candidates == (validated.revision,)
    assert (
        hashing.canonical_bytes(restored.original),
        hashing.canonical_bytes(restored.original_files),
        hashing.canonical_bytes(restored.evidence),
    ) == before


def test_the_ledger_rejects_a_foreign_policy_and_an_unknown_active_revision():
    p = policy()
    original = repair_policy.original_revision(p)
    other_policy = repair_policy.default_policy(
        frozen_validation=frozen(),
        requirement=repair_policy.ClearanceRequirement(minimum_clearance_mm=1.6),
    )
    with pytest.raises(ValidationError):
        repair_policy.RevisionLedger(
            policy=other_policy,
            original=original,
            original_files=(),
            evidence=(),
        )
    with pytest.raises(ValidationError):
        repair_policy.RevisionLedger(
            policy=p,
            original=original,
            original_files=(),
            evidence=(),
            active_revision_id=f"rev-{'0' * 64}",
        )
    other_original = repair_policy.original_revision(other_policy)
    foreign = repair_policy.validate_candidate(
        candidate(other_policy, other_original, change("obstacle_placement_radius", 46.8)),
        other_policy,
        other_original,
    )
    with pytest.raises(repair_policy.InvalidCandidate, match="policy_hash_mismatch"):
        ledger_for(p, original).apply(foreign)


def test_apply_is_idempotent_for_the_same_candidate_and_undo_keeps_history():
    p = policy()
    original = repair_policy.original_revision(p)
    ledger = ledger_for(p, original)
    validated = repair_policy.validate_candidate(
        candidate(p, original, change("obstacle_placement_radius", 46.8)), p, original
    )
    once = ledger.apply(validated)
    twice = once.apply(validated)
    assert twice.candidates == once.candidates
    assert twice.active_revision_id == once.active_revision_id
    assert ledger.undo().active_revision_id == original.revision_id


# --- Correctness properties, ordinary Hypothesis versions -------------------------------------


@st.composite
def policy_and_original(draw, min_bindings=1, max_bindings=3):
    count = draw(st.integers(min_value=min_bindings, max_value=max_bindings))
    ids = draw(
        st.lists(
            st.sampled_from(["obstacle_placement_radius", "pin_radius", "obstacle_radius"]),
            min_size=count,
            max_size=count,
            unique=True,
        )
    )
    bindings = []
    values = {}
    ranges = {}
    for binding_id in ids:
        low = draw(st.floats(-10.0, 10.0, allow_nan=False, allow_infinity=False))
        width = draw(st.floats(0.5, 5.0, allow_nan=False, allow_infinity=False))
        high = low + width
        original_value = draw(st.floats(low, high, allow_nan=False, allow_infinity=False))
        bindings.append(
            repair_policy.AllowedBinding(
                binding_id=binding_id,
                parameter=f"{binding_id}_mm",
                unit="mm",
                minimum=low,
                maximum=high,
            )
        )
        values[binding_id] = original_value
        ranges[binding_id] = (low, high)
    frozen_set = repair_policy.freeze_validation_cases(
        [
            repair_policy.ValidationCase(
                case_id=draw(st.text(alphabet="abcdef", min_size=1, max_size=8)),
                angle_deg=draw(st.floats(-1000.0, 1000.0, allow_nan=False, allow_infinity=False)),
                offset_mm=draw(st.floats(-1000.0, 1000.0, allow_nan=False, allow_infinity=False)),
            )
        ]
    )
    p = repair_policy.default_policy(
        frozen_validation=frozen_set,
        allowed_bindings=tuple(bindings),
        design_note=draw(st.text(alphabet="abcXYZ ", min_size=1, max_size=20)),
    )
    return p, repair_policy.original_revision(p, values=values), ranges


@st.composite
def valid_changes(draw, p, original, ranges):
    ids = [binding.binding_id for binding in p.allowed_bindings]
    chosen = draw(st.lists(st.sampled_from(ids), min_size=1, max_size=len(ids), unique=True))
    changes = []
    for binding_id in chosen:
        low, high = ranges[binding_id]
        current = original.value_of(binding_id)
        assert current is not None
        new_value = draw(
            st.floats(low, high, allow_nan=False, allow_infinity=False).filter(
                lambda value, current=current: value != current
            )
        )
        changes.append(
            repair_policy.BindingChange(binding_id=binding_id, new_nominal_value_mm=new_value)
        )
    return tuple(changes)


@settings(max_examples=100, deadline=None)
@given(data=st.data())
def test_property_a_valid_candidate_changes_only_declared_bindings(data):
    p, original, ranges = data.draw(policy_and_original())
    changes = data.draw(valid_changes(p, original, ranges))
    validated = repair_policy.validate_candidate(candidate(p, original, *changes), p, original)
    changed = {item.binding_id for item in changes}
    assert validated.changed_bindings == tuple(item.binding_id for item in changes)
    assert validated.policy_hash == p.policy_hash()
    assert validated.revision.policy_hash == p.policy_hash()
    assert validated.revision.design_revision_hash() != original.design_revision_hash()
    for binding in p.allowed_bindings:
        value = validated.revision.value_of(binding.binding_id)
        if binding.binding_id in changed:
            assert value != original.value_of(binding.binding_id)
        else:
            assert value == original.value_of(binding.binding_id)


@settings(max_examples=100, deadline=None)
@given(data=st.data())
def test_property_the_policy_hash_binds_the_fixed_policy(data):
    p, original, ranges = data.draw(policy_and_original())
    changes = data.draw(valid_changes(p, original, ranges))
    kind = data.draw(
        st.sampled_from(["requirement", "angle", "offset", "binding", "frozen", "note"])
    )
    if kind == "requirement":
        mutated = p.model_copy(
            update={
                "requirement": p.requirement.model_copy(
                    update={"minimum_clearance_mm": p.requirement.minimum_clearance_mm + 0.25}
                )
            }
        )
    elif kind == "angle":
        mutated = p.model_copy(update={"angle_bounds_deg": (0.0, 89.0)})
    elif kind == "offset":
        mutated = p.model_copy(update={"offset_bounds_mm": (-1.0, 1.0)})
    elif kind == "binding":
        first = p.allowed_bindings[0]
        widened = repair_policy.AllowedBinding(
            binding_id=first.binding_id,
            parameter=first.parameter,
            unit=first.unit,
            minimum=first.minimum,
            maximum=first.maximum + 1.0,
        )
        mutated = p.model_copy(update={"allowed_bindings": (widened,) + p.allowed_bindings[1:]})
    elif kind == "frozen":
        mutated = p.model_copy(
            update={
                "frozen_validation": repair_policy.freeze_validation_cases(
                    [repair_policy.ValidationCase(case_id="new-case", angle_deg=1.0, offset_mm=0.0)]
                )
            }
        )
    else:
        mutated = p.model_copy(update={"design_note": p.design_note + " changed"})
    assert mutated.policy_hash() != p.policy_hash()
    with pytest.raises(repair_policy.InvalidCandidate, match="policy_hash_mismatch"):
        repair_policy.validate_candidate(candidate(p, original, *changes), mutated, original)


@settings(max_examples=100, deadline=None)
@given(data=st.data())
def test_property_the_design_revision_hash_moves_independently(data):
    p, original, ranges = data.draw(policy_and_original())
    changes = data.draw(valid_changes(p, original, ranges))
    validated = repair_policy.validate_candidate(candidate(p, original, *changes), p, original)
    assert validated.revision.design_revision_hash() != original.design_revision_hash()
    assert validated.revision.revision_id != original.revision_id
    assert p.policy_hash() == p.policy_hash()

    edited_policy = repair_policy.default_policy(
        frozen_validation=p.frozen_validation,
        allowed_bindings=p.allowed_bindings,
        design_note=p.design_note,
        requirement=repair_policy.ClearanceRequirement(
            minimum_clearance_mm=p.requirement.minimum_clearance_mm + 0.5
        ),
    )
    edited_original = original.model_copy(update={"policy_hash": edited_policy.policy_hash()})
    assert edited_policy.policy_hash() != p.policy_hash()
    assert edited_original.design_revision_hash() == original.design_revision_hash()


@st.composite
def one_binding_policy(draw):
    low = draw(st.floats(-10.0, 10.0, allow_nan=False, allow_infinity=False))
    width = draw(st.floats(0.5, 5.0, allow_nan=False, allow_infinity=False))
    high = low + width
    original_value = draw(st.floats(low, high, allow_nan=False, allow_infinity=False))
    binding = repair_policy.AllowedBinding(
        binding_id="pin_radius",
        parameter="pin_radius_mm",
        unit="mm",
        minimum=low,
        maximum=high,
    )
    p = repair_policy.default_policy(
        frozen_validation=frozen(case("c", angle_deg=1.0, offset_mm=0.0)),
        allowed_bindings=(binding,),
    )
    original = repair_policy.original_revision(p, values={"pin_radius": original_value})
    return p, original, binding


@settings(max_examples=100, deadline=None)
@given(data=st.data())
def test_property_an_out_of_range_value_is_rejected(data):
    p, original, binding = data.draw(one_binding_policy())
    if data.draw(st.booleans()):
        value = data.draw(
            st.floats(
                min_value=binding.maximum + 1e-3,
                max_value=binding.maximum + 100.0,
                allow_nan=False,
                allow_infinity=False,
            )
        )
    else:
        value = data.draw(
            st.floats(
                min_value=binding.minimum - 100.0,
                max_value=binding.minimum - 1e-3,
                allow_nan=False,
                allow_infinity=False,
            )
        )
    with pytest.raises(repair_policy.InvalidCandidate, match="out_of_range"):
        repair_policy.validate_candidate(
            candidate(p, original, change("pin_radius", value)), p, original
        )


@settings(max_examples=100, deadline=None)
@given(data=st.data())
def test_property_stale_and_tampered_identities_are_rejected(data):
    p, original, ranges = data.draw(policy_and_original())
    changes = data.draw(valid_changes(p, original, ranges))
    with pytest.raises(repair_policy.InvalidCandidate, match="stale_base_revision"):
        repair_policy.validate_candidate(
            candidate(
                p,
                original,
                *changes,
                base_design_revision_id=original.revision_id + "-stale",
            ),
            p,
            original,
        )
    with pytest.raises(repair_policy.InvalidCandidate, match="policy_hash_mismatch"):
        repair_policy.validate_candidate(
            candidate(p, original, *changes, policy_hash="0" * 64), p, original
        )
    other_policy = repair_policy.default_policy(
        frozen_validation=p.frozen_validation,
        allowed_bindings=p.allowed_bindings,
        design_note=p.design_note,
        requirement=repair_policy.ClearanceRequirement(
            minimum_clearance_mm=p.requirement.minimum_clearance_mm + 0.5
        ),
    )
    other_original = original.model_copy(update={"policy_hash": other_policy.policy_hash()})
    with pytest.raises(repair_policy.InvalidCandidate, match="stale_original_policy"):
        repair_policy.validate_candidate(candidate(p, original, *changes), p, other_original)


@settings(max_examples=100, deadline=None)
@given(data=st.data())
def test_property_apply_and_undo_preserve_the_original(data):
    p, original, ranges = data.draw(policy_and_original())
    changes = data.draw(valid_changes(p, original, ranges))
    validated = repair_policy.validate_candidate(candidate(p, original, *changes), p, original)
    files = tuple(
        repair_policy.FileDigest(
            name=data.draw(st.text(alphabet="abc", min_size=1, max_size=8)),
            sha256=data.draw(st.text(alphabet="0123456789abcdef", min_size=64, max_size=64)),
        )
        for _ in range(data.draw(st.integers(min_value=0, max_value=3)))
    )
    evidence = tuple(
        repair_policy.EvidenceArtifact(
            name=data.draw(st.text(alphabet="xyz", min_size=1, max_size=8)),
            sha256=data.draw(st.text(alphabet="0123456789abcdef", min_size=64, max_size=64)),
        )
        for _ in range(data.draw(st.integers(min_value=0, max_value=3)))
    )
    ledger = repair_policy.RevisionLedger(
        policy=p,
        original=original,
        original_files=files,
        evidence=evidence,
    )
    before = (
        hashing.canonical_bytes(ledger.original),
        hashing.canonical_bytes(ledger.original_files),
        hashing.canonical_bytes(ledger.evidence),
    )
    applied = ledger.apply(validated)
    assert applied.active_revision_id == validated.revision.revision_id
    assert (
        hashing.canonical_bytes(applied.original),
        hashing.canonical_bytes(applied.original_files),
        hashing.canonical_bytes(applied.evidence),
    ) == before
    restored = applied.undo()
    assert restored.active_revision_id == original.revision_id
    assert (
        hashing.canonical_bytes(restored.original),
        hashing.canonical_bytes(restored.original_files),
        hashing.canonical_bytes(restored.evidence),
    ) == before


@settings(max_examples=100, deadline=None)
@given(data=st.data())
def test_property_the_proposal_boundary_exposes_only_bindings_and_ranges(data):
    note = "NOTE-" + data.draw(st.text(alphabet="abcdef", min_size=1, max_size=10))
    case_id = "CASE-" + data.draw(st.text(alphabet="abcdef", min_size=1, max_size=10))
    statement = "REQ-" + data.draw(st.text(alphabet="abcdef", min_size=1, max_size=10))
    p = repair_policy.default_policy(
        frozen_validation=repair_policy.freeze_validation_cases(
            [
                repair_policy.ValidationCase(
                    case_id=case_id,
                    angle_deg=data.draw(
                        st.floats(-100.0, 100.0, allow_nan=False, allow_infinity=False)
                    ),
                    offset_mm=data.draw(
                        st.floats(-100.0, 100.0, allow_nan=False, allow_infinity=False)
                    ),
                )
            ]
        ),
        requirement=repair_policy.ClearanceRequirement(statement=statement),
        design_note=note,
    )
    scope = repair_policy.proposal_scope(p)
    document = hashing.canonical_bytes(scope)
    assert set(type(scope).model_fields) == {"allowed_bindings"}
    for sentinel in (note, case_id, statement):
        assert sentinel.encode() not in document
    other = repair_policy.default_policy(
        frozen_validation=repair_policy.freeze_validation_cases(
            [repair_policy.ValidationCase(case_id=case_id + "-other", angle_deg=2.0, offset_mm=0.0)]
        ),
        requirement=repair_policy.ClearanceRequirement(statement=statement),
        design_note=note,
    )
    assert other.policy_hash() != p.policy_hash()
    assert hashing.canonical_bytes(repair_policy.proposal_scope(other)) == document
    forged = p.model_copy(
        update={"frozen_validation": p.frozen_validation.model_copy(update={"cases": ()})}
    )
    with pytest.raises(repair_policy.InvalidPolicy):
        repair_policy.proposal_scope(forged)


@settings(max_examples=100, deadline=None)
@given(
    first=st.floats(46.0, 47.0, allow_nan=False, allow_infinity=False).filter(
        lambda value: value != 46.0
    ),
    second=st.floats(1.5, 2.5, allow_nan=False, allow_infinity=False).filter(
        lambda value: value != 2.0
    ),
    bad_second=st.floats(2.500001, 5.0, allow_nan=False, allow_infinity=False),
)
def test_property_a_two_binding_candidate_needs_both_declared_and_in_range(
    first, second, bad_second
):
    p = two_binding_policy()
    original = repair_policy.original_revision(p, values={"pin_radius": 2.0})
    validated = repair_policy.validate_candidate(
        candidate(
            p,
            original,
            change("obstacle_placement_radius", first),
            change("pin_radius", second),
        ),
        p,
        original,
    )
    assert validated.revision.value_of("obstacle_placement_radius") == first
    assert validated.revision.value_of("pin_radius") == second
    with pytest.raises(repair_policy.InvalidCandidate, match="out_of_range"):
        repair_policy.validate_candidate(
            candidate(
                p,
                original,
                change("obstacle_placement_radius", first),
                change("pin_radius", bad_second),
            ),
            p,
            original,
        )
    with pytest.raises(repair_policy.InvalidCandidate, match="unsupported_binding"):
        repair_policy.validate_candidate(
            candidate(
                p,
                original,
                change("obstacle_placement_radius", first),
                change("obstacle_radius", second),
            ),
            p,
            original,
        )


def test_duplicate_frozen_case_ids_and_a_forged_stored_hash_are_rejected():
    with pytest.raises(ValidationError):
        repair_policy.FrozenValidationSet(cases=(case("same"), case("same")))
    with pytest.raises(ValidationError):
        repair_policy.FrozenValidationSet(cases=(case(),), cases_sha256="0" * 64)
    with pytest.raises(repair_policy.InvalidPolicy):
        repair_policy.freeze_validation_cases([42])


def test_reversed_motion_and_uncertainty_bounds_are_rejected():
    with pytest.raises(ValidationError):
        repair_policy.default_policy(frozen_validation=frozen(), angle_bounds_deg=(90.0, 0.0))
    with pytest.raises(ValidationError):
        repair_policy.default_policy(frozen_validation=frozen(), offset_bounds_mm=(1.2, -1.2))


def test_a_revision_needs_unique_nonempty_parameters():
    with pytest.raises(ValidationError):
        repair_policy.RepairRevision(policy_hash="0" * 64, parameters=())
    with pytest.raises(ValidationError):
        repair_policy.RepairRevision(
            policy_hash="0" * 64,
            parameters=(
                repair_policy.ParameterValue(binding_id="obstacle_placement_radius", value_mm=46.0),
                repair_policy.ParameterValue(binding_id="obstacle_placement_radius", value_mm=46.8),
            ),
        )


def test_original_values_must_be_declared_and_typed():
    p = policy()
    with pytest.raises(repair_policy.InvalidPolicy):
        repair_policy.original_revision(p, values={"not_declared": 1.0})
    wide = repair_policy.AllowedBinding(
        binding_id="custom",
        parameter="custom_mm",
        unit="mm",
        minimum=0.0,
        maximum=2.0,
    )
    wide_policy = policy(allowed_bindings=(wide,))
    with pytest.raises(repair_policy.InvalidPolicy):
        repair_policy.original_revision(wide_policy, values={"custom": True})
    with pytest.raises(repair_policy.InvalidPolicy):
        repair_policy.original_revision(wide_policy, values={"custom": "1.0"})
    with pytest.raises(repair_policy.InvalidPolicy):
        repair_policy.original_revision(wide_policy, values={"custom": float("nan")})
    with pytest.raises(repair_policy.InvalidPolicy):
        repair_policy.original_revision(42)


def test_a_custom_binding_without_a_default_needs_a_value_in_a_wide_range():
    custom = repair_policy.AllowedBinding(
        binding_id="custom",
        parameter="custom_mm",
        unit="mm",
        minimum=-100.0,
        maximum=100.0,
    )
    p = policy(allowed_bindings=(custom,))
    with pytest.raises(repair_policy.InvalidPolicy):
        repair_policy.original_revision(p)


def test_a_candidate_naming_a_declared_binding_missing_from_the_original_is_rejected():
    p = two_binding_policy()
    original = repair_policy.RepairRevision(
        policy_hash=p.policy_hash(),
        parameters=(
            repair_policy.ParameterValue(binding_id="obstacle_placement_radius", value_mm=46.0),
        ),
    )
    with pytest.raises(repair_policy.InvalidCandidate, match="unsupported_binding"):
        repair_policy.validate_candidate(
            candidate(p, original, change("pin_radius", 2.1)), p, original
        )


def test_validated_candidate_coherence_guards():
    p = policy()
    original = repair_policy.original_revision(p)
    valid = repair_policy.validate_candidate(
        candidate(p, original, change("obstacle_placement_radius", 46.8)), p, original
    )
    with pytest.raises(ValidationError):
        repair_policy.ValidatedCandidate(
            candidate=valid.candidate,
            revision=valid.revision,
            policy_hash=valid.policy_hash,
            design_revision_hash=valid.design_revision_hash,
            changed_bindings=(),
        )
    bad_revision = valid.revision.model_copy(update={"policy_hash": "f" * 64})
    with pytest.raises(ValidationError):
        repair_policy.ValidatedCandidate(
            candidate=valid.candidate,
            revision=bad_revision,
            policy_hash=valid.policy_hash,
            design_revision_hash=bad_revision.design_revision_hash(),
            changed_bindings=("obstacle_placement_radius",),
        )
    with pytest.raises(ValidationError):
        repair_policy.ValidatedCandidate(
            candidate=valid.candidate,
            revision=valid.revision,
            policy_hash=valid.policy_hash,
            design_revision_hash="0" * 64,
            changed_bindings=("obstacle_placement_radius",),
        )


def test_apply_rejects_forged_policy_parent_and_unchanged_revisions():
    p = policy()
    original = repair_policy.original_revision(p)
    ledger = ledger_for(p, original)
    valid = repair_policy.validate_candidate(
        candidate(p, original, change("obstacle_placement_radius", 46.8)), p, original
    )
    forged_revision = valid.model_copy(
        update={"revision": valid.revision.model_copy(update={"policy_hash": "f" * 64})}
    )
    with pytest.raises(repair_policy.InvalidCandidate, match="policy_hash_mismatch"):
        ledger.apply(forged_revision)
    forged_validated = valid.model_copy(update={"policy_hash": "f" * 64})
    with pytest.raises(repair_policy.InvalidCandidate, match="policy_hash_mismatch"):
        ledger.apply(forged_validated)
    forged_parent = valid.model_copy(
        update={
            "revision": valid.revision.model_copy(update={"parent_revision_id": f"rev-{'0' * 64}"})
        }
    )
    with pytest.raises(repair_policy.InvalidCandidate, match="stale_base_revision"):
        ledger.apply(forged_parent)
    unchanged_revision = original.model_copy(update={"parent_revision_id": original.revision_id})
    unchanged = repair_policy.ValidatedCandidate(
        candidate=valid.candidate,
        revision=unchanged_revision,
        policy_hash=p.policy_hash(),
        design_revision_hash=unchanged_revision.design_revision_hash(),
        changed_bindings=("obstacle_placement_radius",),
    )
    with pytest.raises(repair_policy.InvalidCandidate, match="no_design_change"):
        ledger.apply(unchanged)


def test_the_ledger_rejects_foreign_and_duplicate_candidate_revisions():
    p = policy()
    original = repair_policy.original_revision(p)
    other_policy = repair_policy.default_policy(
        frozen_validation=frozen(),
        requirement=repair_policy.ClearanceRequirement(minimum_clearance_mm=1.6),
    )
    foreign = repair_policy.original_revision(other_policy)
    foreign = foreign.model_copy(
        update={
            "parameters": (
                repair_policy.ParameterValue(binding_id="obstacle_placement_radius", value_mm=46.5),
            )
        }
    )
    with pytest.raises(ValidationError):
        repair_policy.RevisionLedger(policy=p, original=original, candidates=(foreign,))
    valid = repair_policy.validate_candidate(
        candidate(p, original, change("obstacle_placement_radius", 46.8)), p, original
    )
    with pytest.raises(ValidationError):
        repair_policy.RevisionLedger(
            policy=p,
            original=original,
            candidates=(valid.revision, valid.revision),
        )


def test_public_entry_points_reject_wrong_types():
    p = policy()
    original = repair_policy.original_revision(p)
    with pytest.raises(repair_policy.InvalidPolicy):
        repair_policy.proposal_scope(42)
    with pytest.raises(repair_policy.InvalidCandidate):
        repair_policy.validate_candidate(42, p, original)
    with pytest.raises(repair_policy.InvalidCandidate):
        repair_policy.validate_candidate(
            candidate(p, original, change("obstacle_placement_radius", 46.8)),
            42,
            original,
        )
    with pytest.raises(repair_policy.InvalidCandidate):
        repair_policy.validate_candidate(
            candidate(p, original, change("obstacle_placement_radius", 46.8)), p, 42
        )
    with pytest.raises(repair_policy.InvalidCandidate):
        ledger_for(p, original).apply(42)


def test_each_policy_field_moves_the_policy_hash():
    baseline = policy()
    first = baseline.allowed_bindings[0]
    widened = repair_policy.AllowedBinding(
        binding_id=first.binding_id,
        parameter=first.parameter,
        unit=first.unit,
        minimum=first.minimum,
        maximum=first.maximum + 1.0,
    )
    mutations = {
        "requirement": baseline.model_copy(
            update={
                "requirement": baseline.requirement.model_copy(
                    update={"minimum_clearance_mm": 1.75}
                )
            }
        ),
        "angle_bounds_deg": baseline.model_copy(update={"angle_bounds_deg": (0.0, 80.0)}),
        "offset_bounds_mm": baseline.model_copy(update={"offset_bounds_mm": (-1.0, 1.0)}),
        "allowed_bindings": baseline.model_copy(update={"allowed_bindings": (widened,)}),
        "frozen_validation": baseline.model_copy(
            update={"frozen_validation": frozen(case("new", angle_deg=1.0))}
        ),
        "design_note": baseline.model_copy(update={"design_note": "new note"}),
    }
    for name, mutated in mutations.items():
        assert mutated.policy_hash() != baseline.policy_hash(), name


def test_an_undeclared_binding_is_rejected_even_when_the_original_has_a_value():
    p = policy()
    original = repair_policy.RepairRevision(
        policy_hash=p.policy_hash(),
        parameters=(
            repair_policy.ParameterValue(binding_id="obstacle_placement_radius", value_mm=46.0),
            repair_policy.ParameterValue(binding_id="pin_radius", value_mm=2.0),
        ),
    )
    with pytest.raises(repair_policy.InvalidCandidate, match="unsupported_binding"):
        repair_policy.validate_candidate(
            candidate(p, original, change("pin_radius", 2.1)), p, original
        )
