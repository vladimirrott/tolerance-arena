# SPDX-License-Identifier: EUPL-1.2
"""Offline replay of a counterexample bundle (issue 9).

Loading validates the manifest seal and file hashes, the specification, design, scenario and
result seals, the cross-references and the replay policy before any kernel query. Replay then
re-measures the stored scenario through the same verifier and compares the verdict exactly and
the distance within the declared 1e-5 mm. It imports no agent runtime, model, web server or
network client.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from pydantic import ValidationError

from tolerance_arena import evidence, verify
from tolerance_arena import models as m


class ReplayError(evidence.EvidenceError):
    """The replay input is missing, malformed, stale or tampered."""


@dataclass(frozen=True)
class ReplayedBundle:
    """The validated bundle documents."""

    directory: Path
    manifest: evidence.Manifest
    specification: dict[str, object]
    design: m.DesignRevision
    scenario_document: dict[str, object]
    scenario: m.Scenario
    result: m.VerificationResult
    counterexample: evidence.Counterexample


@dataclass(frozen=True)
class ReplayComparison:
    """The stored result against a fresh measurement of the same scenario."""

    bundle: ReplayedBundle
    replayed: verify.ClearanceResult
    stored_verdict: str
    replayed_verdict: str
    stored_distance_mm: float | None
    replayed_distance_mm: float | None
    distance_difference_mm: float | None
    tolerance_mm: float
    verdict_match: bool
    numerical_match: bool

    @property
    def matched(self) -> bool:
        return self.verdict_match and self.numerical_match

    @property
    def reason(self) -> str:
        if self.matched:
            return "match"
        if not self.verdict_match and not self.numerical_match:
            return "verdict and numerical mismatch"
        if not self.verdict_match:
            return "verdict mismatch"
        return "numerical mismatch"


def _read_model[ModelT: m.DomainModel](path: Path, model: type[ModelT], label: str) -> ModelT:
    try:
        return model.model_validate(evidence.load_json(path))
    except (ValidationError, ValueError) as exc:
        raise ReplayError(f"{label} is invalid: {exc}") from exc


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ReplayError(message)


def _check_replay_policy(
    policy: evidence.ReplayPolicy,
    spec: m.MechanismSpec,
    design: m.DesignRevision,
    scenario: m.Scenario,
    result: m.VerificationResult,
) -> None:
    """A resealed bundle still cannot move the fixture, a bound or a tolerance."""
    expected = {
        "fixture": verify.FIXTURE_NAME,
        "template_id": m.TEMPLATE_ID,
        "template_version": m.TEMPLATE_VERSION,
        "policy_hash": spec.policy_hash(),
        "design_hash": design.geometry_hash,
        "scenario_id": scenario.scenario_id,
        "result_id": result.result_id,
        "minimum_clearance_mm": verify.MINIMUM_CLEARANCE_MM,
        "oracle_tolerance_mm": verify.ORACLE_TOLERANCE_MM,
        "ambiguity_band_mm": verify.AMBIGUITY_BAND_MM,
        "distance_tolerance_mm": evidence.REPLAY_TOLERANCE_MM,
        "command": "arena replay",
    }
    for name, value in expected.items():
        actual = getattr(policy, name)
        if actual != value:
            raise ReplayError(
                f"stale replay policy: {name} is {actual!r}, this build requires {value!r}"
            )
    if spec.requirements[0].minimum_mm != policy.minimum_clearance_mm:
        raise ReplayError("stale replay policy: the specification requirement changed")
    constraint = result.constraints[0]
    if policy.expected_verdict != constraint.verdict:
        raise ReplayError("counterexample expected verdict does not match result.json")
    if constraint.measured_distance_mm is None or (
        policy.expected_distance_mm != constraint.measured_distance_mm
    ):
        raise ReplayError("counterexample expected distance does not match result.json")


def load_bundle(path: str | Path) -> ReplayedBundle:
    """Validate every hash, seal and cross-reference. No kernel query runs here."""
    source = Path(path)
    if not source.exists():
        raise ReplayError(f"{source} is not a bundle directory")
    root = source if source.is_dir() else source.parent
    if not root.is_dir():
        raise ReplayError(f"{root} is not a bundle directory")
    manifest_path = root / evidence.MANIFEST_FILE
    if not manifest_path.is_file():
        raise ReplayError(f"{evidence.MANIFEST_FILE} is missing from the bundle")
    manifest = _read_model(manifest_path, evidence.Manifest, "manifest.json")
    expected_files = set(evidence.EVIDENCE_FILES)
    optional_files = set(evidence.OPTIONAL_EVIDENCE_FILES)
    listed_files = set(manifest.files)
    if not expected_files <= listed_files or listed_files - expected_files - optional_files:
        raise ReplayError("manifest.json does not list exactly the evidence files")
    for name in sorted(listed_files):
        target = root / name
        if not target.is_file():
            raise ReplayError(f"{name} is missing from the bundle")
        if evidence.file_sha256(target) != manifest.files[name]:
            raise ReplayError(f"{name} does not match its manifest hash: tampered bundle")

    counterexample = _read_model(
        root / evidence.COUNTEREXAMPLE_FILE,
        evidence.Counterexample,
        "counterexample.json",
    )
    specification = evidence.load_json(root / evidence.SPECIFICATION_FILE)
    design = _read_model(root / evidence.DESIGN_FILE, m.DesignRevision, "design.json")
    scenario_document = evidence.load_json(root / evidence.SCENARIO_FILE)
    result = _read_model(root / evidence.RESULT_FILE, m.VerificationResult, "result.json")
    try:
        spec = m.parse_spec_document(specification)
        scenario = m.parse_scenario_document(spec, scenario_document)
        m.require_verifiable(spec, design, scenario)
    except (m.SpecError, ValueError) as exc:
        raise ReplayError(f"stale bundle inputs: {exc}") from exc

    expected_design = m.DesignRevision.from_spec(spec)
    _require(
        design.geometry_hash == expected_design.geometry_hash
        and design.revision_id == expected_design.revision_id,
        "design.json is not the design revision of specification.json",
    )
    _require(
        result.policy_hash == spec.policy_hash(),
        "result.json policy hash does not match specification.json",
    )
    _require(
        result.design_hash == design.geometry_hash,
        "result.json design hash does not match design.json",
    )
    _require(
        result.scenario.scenario_id == scenario.scenario_id,
        "result.json scenario does not match scenario.json",
    )
    _require(
        len(result.constraints) == 1,
        "a counterexample result has exactly one constraint",
    )
    _require(
        counterexample.policy_hash == spec.policy_hash(),
        "counterexample policy hash does not match specification.json",
    )
    _require(
        counterexample.design_hash == design.geometry_hash,
        "counterexample design hash does not match design.json",
    )
    _require(
        counterexample.scenario_id == scenario.scenario_id,
        "counterexample scenario id does not match scenario.json",
    )
    _require(
        counterexample.result_id == result.result_id,
        "counterexample result id does not match result.json",
    )
    _require(
        counterexample.specification_sha256 == manifest.files[evidence.SPECIFICATION_FILE],
        "counterexample specification hash does not match the manifest",
    )
    _require(
        counterexample.scenario_sha256 == manifest.files[evidence.SCENARIO_FILE],
        "counterexample scenario hash does not match the manifest",
    )
    _require(
        manifest.policy_hash == spec.policy_hash()
        and manifest.design_hash == design.geometry_hash
        and manifest.scenario_id == scenario.scenario_id
        and manifest.result_id == result.result_id
        and manifest.counterexample_id == counterexample.counterexample_id,
        "manifest.json references do not match the bundle",
    )
    _check_replay_policy(counterexample.replay, spec, design, scenario, result)
    return ReplayedBundle(
        directory=root,
        manifest=manifest,
        specification=specification,
        design=design,
        scenario_document=scenario_document,
        scenario=scenario,
        result=result,
        counterexample=counterexample,
    )


def _compare_measurement(
    stored_verdict: str,
    stored_distance: float | None,
    replayed: verify.ClearanceResult,
    tolerance_mm: float,
) -> tuple[str, float | None, float | None, bool, bool]:
    """The one comparison rule: exact verdict, distance within the declared tolerance."""
    replayed_distance = replayed.minimum_distance_mm
    difference = (
        abs(replayed_distance - stored_distance)
        if replayed_distance is not None and stored_distance is not None
        else None
    )
    numerical_match = difference is not None and difference <= tolerance_mm
    verdict_match = replayed.requirement_verdict == stored_verdict
    return (
        replayed.requirement_verdict,
        replayed_distance,
        difference,
        verdict_match,
        numerical_match,
    )


def replay_bundle(
    path: str | Path,
    measure: verify.MeasureFn | None = None,
) -> ReplayComparison:
    """Validate the bundle, re-measure the stored scenario and compare."""
    bundle = load_bundle(path)
    policy = bundle.counterexample.replay
    settings = verify.Settings(
        minimum_clearance_mm=policy.minimum_clearance_mm,
        oracle_tolerance_mm=policy.oracle_tolerance_mm,
        ambiguity_band_mm=policy.ambiguity_band_mm,
    )
    scenario = verify.validate_scenario(
        bundle.scenario.angle_deg,
        bundle.scenario.offset_mm,
    )
    replayed = verify.evaluate(scenario, measure, settings)
    constraint = bundle.result.constraints[0]
    replayed_verdict, replayed_distance, difference, verdict_match, numerical_match = (
        _compare_measurement(
            constraint.verdict,
            constraint.measured_distance_mm,
            replayed,
            policy.distance_tolerance_mm,
        )
    )
    return ReplayComparison(
        bundle=bundle,
        replayed=replayed,
        stored_verdict=constraint.verdict,
        replayed_verdict=cast(verify.Verdict, replayed_verdict),
        stored_distance_mm=constraint.measured_distance_mm,
        replayed_distance_mm=replayed_distance,
        distance_difference_mm=difference,
        tolerance_mm=policy.distance_tolerance_mm,
        verdict_match=verdict_match,
        numerical_match=numerical_match,
    )


@dataclass(frozen=True)
class VerificationReplay:
    """A stored typed result re-measured without a counterexample bundle."""

    result_id: str
    scenario_id: str
    stored_verdict: str
    replayed_verdict: str
    stored_distance_mm: float | None
    replayed_distance_mm: float | None
    distance_difference_mm: float | None
    tolerance_mm: float
    verdict_match: bool
    numerical_match: bool

    @property
    def matched(self) -> bool:
        return self.verdict_match and self.numerical_match

    @property
    def reason(self) -> str:
        if self.matched:
            return "match"
        if not self.verdict_match and not self.numerical_match:
            return "verdict and numerical mismatch"
        if not self.verdict_match:
            return "verdict mismatch"
        return "numerical mismatch"


def replay_verification_result(
    result: m.VerificationResult,
    measure: verify.MeasureFn | None = None,
    *,
    tolerance_mm: float = evidence.REPLAY_TOLERANCE_MM,
) -> VerificationReplay:
    """Re-measure the scenario of one stored typed result with the same comparison rule.

    A fixture verification is not a counterexample bundle, so there is no replay policy to
    validate. The stored result still names its scenario and settings, and the verifier runs the
    same way it does for ``arena verify``.
    """
    if len(result.constraints) != 1:
        raise ReplayError("a verification result has exactly one constraint")
    constraint = result.constraints[0]
    settings = verify.Settings(
        minimum_clearance_mm=result.query.settings.minimum_clearance_mm,
        oracle_tolerance_mm=result.query.settings.oracle_tolerance_mm,
        ambiguity_band_mm=result.query.settings.ambiguity_band_mm,
    )
    scenario = verify.validate_scenario(result.scenario.angle_deg, result.scenario.offset_mm)
    replayed = verify.evaluate(scenario, measure, settings)
    replayed_verdict, replayed_distance, difference, verdict_match, numerical_match = (
        _compare_measurement(
            constraint.verdict, constraint.measured_distance_mm, replayed, tolerance_mm
        )
    )
    return VerificationReplay(
        result_id=result.result_id,
        scenario_id=result.scenario.scenario_id,
        stored_verdict=constraint.verdict,
        replayed_verdict=replayed_verdict,
        stored_distance_mm=constraint.measured_distance_mm,
        replayed_distance_mm=replayed_distance,
        distance_difference_mm=difference,
        tolerance_mm=tolerance_mm,
        verdict_match=verdict_match,
        numerical_match=numerical_match,
    )


def verification_replay_document(comparison: VerificationReplay) -> dict[str, object]:
    """The JSON replay report for one stored verification."""
    return {
        "replay": comparison.reason,
        "matched": comparison.matched,
        "scenario_id": comparison.scenario_id,
        "result_id": comparison.result_id,
        "stored_verdict": comparison.stored_verdict,
        "replayed_verdict": comparison.replayed_verdict,
        "verdict_match": comparison.verdict_match,
        "stored_distance_mm": comparison.stored_distance_mm,
        "replayed_distance_mm": comparison.replayed_distance_mm,
        "distance_difference_mm": comparison.distance_difference_mm,
        "distance_tolerance_mm": comparison.tolerance_mm,
        "numerical_match": comparison.numerical_match,
        "checked_pair": list(verify.CHECKED_PAIR),
        "scope": verify_scope_statement(),
    }


def comparison_document(comparison: ReplayComparison) -> dict[str, object]:
    """The JSON replay report. Values come from the stored and replayed results."""
    return {
        "replay": comparison.reason,
        "matched": comparison.matched,
        "scenario_id": comparison.bundle.scenario.scenario_id,
        "policy_sha256": comparison.bundle.result.policy_hash,
        "design_sha256": comparison.bundle.result.design_hash,
        "result_id": comparison.bundle.result.result_id,
        "stored_verdict": comparison.stored_verdict,
        "replayed_verdict": comparison.replayed_verdict,
        "verdict_match": comparison.verdict_match,
        "stored_distance_mm": comparison.stored_distance_mm,
        "replayed_distance_mm": comparison.replayed_distance_mm,
        "distance_difference_mm": comparison.distance_difference_mm,
        "distance_tolerance_mm": comparison.tolerance_mm,
        "numerical_match": comparison.numerical_match,
        "checked_pair": list(verify.CHECKED_PAIR),
        "scope": verify_scope_statement(),
    }


def verify_scope_statement() -> str:
    return (
        "Replayed the stored scenario for the pair pin/obstacle only. Nothing else was checked: "
        "no other pairs, poses, offsets or assemblies."
    )


def distance_is_close(first: float, second: float, tolerance: float) -> bool:
    """Test helper with the replay comparison's exact rule."""
    return math.isclose(first, second, rel_tol=0.0, abs_tol=tolerance)
