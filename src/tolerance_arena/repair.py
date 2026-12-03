# SPDX-License-Identifier: EUPL-1.2
"""Reviewed repair proposal, frozen paired validation and offline comparison replay (issue 16).

The controller in this module owns the workflow. A proposal is advisory until an explicit
controller action creates a candidate and evaluates it. A later explicit action runs the frozen
90-case plan for the original and selected candidate. Only then may a separate controller action
make the candidate active.

The fixed policy, allowed bindings and apply/undo ledger come from ``repair_policy``. The verdict
comes from ``verify``. This module adds the design-specific evaluation identity, the 180-evaluation
reservation inside a 200-credit repair cap, source-case screening, synchronized comparison data,
and a sealed bundle that replays both designs without a model or network.
"""

from __future__ import annotations

import json
import math
import platform
import re
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Literal, cast

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from scipy.stats import qmc

from tolerance_arena import hashing, repair_policy, verify
from tolerance_arena import models as m
from tolerance_arena.kernel_types import NativeMeasurement
from tolerance_arena.oracle import (
    ANGLE_RANGE_DEG,
    OFFSET_RANGE_MM,
    RADIUS_RANGE_MM,
)

SCHEMA_VERSION: Literal["1.0"] = "1.0"
DEFAULT_SEED = 20261201
GRID_ATTEMPTS = 57
SOBOL_ATTEMPTS = 32
PLAN_ATTEMPTS = 90
EVALUATION_CAP = 200
PAIRED_RESERVATION = 180
MAX_SOURCE_SCREENINGS = 8
OPTIONAL_EVALUATIONS = EVALUATION_CAP - PAIRED_RESERVATION
ADVISORY_GUARD_MM = 0.05
REPLAY_TOLERANCE_MM = 1e-5
DEFAULT_BINDING_ID = repair_policy.DEFAULT_BINDING_ID
DEFAULT_PARAMETER = repair_policy.DEFAULT_PARAMETER
COMPARISON_FILE = "comparison.json"
PLAN_FILE = "validation_cases.json"
MANIFEST_FILE = "manifest.json"
CAD_TO_VIEW: Literal["p_view = 0.001 * (x, z, -y)"] = "p_view = 0.001 * (x, z, -y)"
SCOPE_STATEMENT = (
    "Declared finite validation cases only: 90 cases per design for the pair pin/obstacle. "
    "Nothing else was checked: no poses between cases, other pairs, offsets or assemblies."
)
INCOMPLETE_SCOPE_STATEMENT = (
    "Declared finite validation cases, incomplete: the stored plan stopped before all 90 cases "
    "per design completed. Nothing else was checked, and no complete validation is claimed."
)

Finite = Annotated[float, Field(strict=True, allow_inf_nan=False)]
PositiveFinite = Annotated[float, Field(strict=True, gt=0, allow_inf_nan=False)]
NonNegativeFinite = Annotated[float, Field(strict=True, ge=0, allow_inf_nan=False)]
NonEmptyStr = Annotated[str, Field(strict=True, min_length=1)]
Sha256 = Annotated[str, Field(strict=True, pattern=r"^[0-9a-f]{64}$")]
ResultId = Annotated[str, Field(strict=True, pattern=r"^res-[0-9a-f]{16}$")]
ProposalId = Annotated[str, Field(strict=True, pattern=r"^rprop-[0-9a-f]{16}$")]
CaseId = Annotated[str, Field(strict=True, pattern=r"^cmp-[0-9a-f]{16}$")]
AttemptId = Annotated[str, Field(strict=True, pattern=r"^attempt-[0-9a-f]{16}$")]


class RepairError(ValueError):
    """A repair proposal, plan, comparison or bundle cannot be admitted."""


class InvalidProposal(RepairError):
    """The proposal is stale, unsupported, ungrounded or outside its declared range."""


class InvalidPlan(RepairError):
    """The frozen validation plan or the fixed policy it belongs to was altered."""


class RepairBudgetExhausted(RepairError):
    """The repair allowance cannot pay for another dispatched evaluation."""


class ReplayMismatch(RepairError):
    """The comparison bundle cannot be replayed as stored."""


class NotReady(RepairError):
    """The requested controller action needs an earlier review step."""


class RepairModel(BaseModel):
    """Frozen, closed model. Strict scalars: booleans and strings never coerce to numbers."""

    model_config = ConfigDict(
        frozen=True, extra="forbid", revalidate_instances="always", strict=True
    )

    @model_validator(mode="before")
    @classmethod
    def _json_lists_become_tuples(cls, data: object) -> object:
        """JSON arrays are lists, while the strict model uses tuples for frozen sequences."""
        if isinstance(data, dict):
            return {
                key: tuple(value) if isinstance(value, list) else value
                for key, value in data.items()
            }
        return data


def file_sha256(path: str | Path) -> str:
    import hashlib

    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _digest(prefix: str, value: object, length: int = 16) -> str:
    return f"{prefix}-{hashing.canonical_sha256(value)[:length]}"


def comparison_case_id(scenario: verify.Scenario) -> str:
    """The shared id for the same numerical scenario on both designs."""
    scenario = verify.validate_scenario(scenario.angle_deg, scenario.offset_mm)
    return _digest(
        "cmp",
        {"angle_deg": scenario.angle_deg + 0.0, "offset_mm": scenario.offset_mm + 0.0},
    )


def attempt_id(*parts: object) -> str:
    """A controller-generated attempt id. It is never accepted from a model."""
    return _digest("attempt", parts)


def _versions() -> dict[str, str]:
    return {
        "numpy": verify.distribution_version("numpy"),
        "scipy": verify.distribution_version("scipy"),
    }


class PlannedCase(RepairModel):
    """One frozen plan position. The same comparison case id is used on both designs."""

    case_id: NonEmptyStr
    comparison_case_id: CaseId
    kind: Literal["grid", "sobol", "source_replay"]
    angle_deg: Finite
    angle_rad: Finite
    offset_mm: Finite

    @model_validator(mode="after")
    def _coherent(self) -> PlannedCase:
        verify.validate_scenario(self.angle_deg, self.offset_mm)
        if not math.isclose(self.angle_rad, math.radians(self.angle_deg), abs_tol=1e-15):
            raise ValueError("angle_rad is not the radian form of angle_deg")
        if self.comparison_case_id != comparison_case_id(
            verify.Scenario(angle_deg=self.angle_deg, offset_mm=self.offset_mm)
        ):
            raise ValueError("comparison_case_id does not match the scenario")
        return self

    def validation_case(self) -> repair_policy.ValidationCase:
        return repair_policy.ValidationCase(
            case_id=self.case_id, angle_deg=self.angle_deg, offset_mm=self.offset_mm
        )


def planned_validation_cases(
    source_scenario: verify.Scenario, *, seed: int = DEFAULT_SEED
) -> tuple[PlannedCase, ...]:
    """The exact ordered 90 cases, generated before any proposal.

    Grid angles are converted to radians once. Sobol points are mapped from the unit square to
    radians and millimetres, then the degree value is derived for the verifier boundary.
    """
    source = verify.validate_scenario(source_scenario.angle_deg, source_scenario.offset_mm)
    cases: list[PlannedCase] = []

    def add(
        case_id: str,
        kind: Literal["grid", "sobol", "source_replay"],
        angle: object,
        offset: object,
    ) -> None:
        scenario = verify.validate_scenario(angle, offset)
        cases.append(
            PlannedCase(
                case_id=case_id,
                comparison_case_id=comparison_case_id(scenario),
                kind=kind,
                angle_deg=scenario.angle_deg,
                angle_rad=math.radians(scenario.angle_deg),
                offset_mm=scenario.offset_mm,
            )
        )

    index = 0
    for angle in range(0, 91, 5):
        for offset in (-1.2, 0.0, 1.2):
            add(f"grid-{index:03d}", "grid", float(angle), offset)
            index += 1
    sobol = qmc.Sobol(d=2, scramble=True, seed=seed)
    points = sobol.random_base2(m=5)
    for index, point in enumerate(points):
        angle_rad = (math.pi / 2.0) * float(point[0])
        angle_deg = math.degrees(angle_rad)
        offset = -1.2 + 2.4 * float(point[1])
        add(f"sobol-{index:03d}", "sobol", angle_deg, offset)
    add("source-replay", "source_replay", source.angle_deg, source.offset_mm)
    return tuple(cases)


class ValidationPlan(RepairModel):
    """The sealed 90-case plan and the generator facts needed to reproduce it."""

    schema_version: Literal["1.0"] = SCHEMA_VERSION
    source_counterexample_id: NonEmptyStr
    seed: int = Field(strict=True)
    generator: dict[str, object]
    versions: dict[str, str]
    attempts_per_design: int = Field(strict=True)
    cases: tuple[PlannedCase, ...]
    plan_hash: Sha256 | Literal[""] = ""

    @model_validator(mode="after")
    def _seal(self) -> ValidationPlan:
        if self.attempts_per_design != PLAN_ATTEMPTS:
            raise ValueError(f"a paired plan has exactly {PLAN_ATTEMPTS} attempts per design")
        if len(self.cases) != PLAN_ATTEMPTS:
            raise ValueError(f"a paired plan has exactly {PLAN_ATTEMPTS} cases")
        ids = [case.case_id for case in self.cases]
        if len(set(ids)) != len(ids):
            raise ValueError("plan case ids must be unique")
        kinds = [case.kind for case in self.cases]
        if (
            kinds.count("grid") != GRID_ATTEMPTS
            or kinds.count("sobol") != SOBOL_ATTEMPTS
            or kinds[-1:] != ["source_replay"]
        ):
            raise ValueError("the plan must be 57 grid cases, 32 Sobol cases, then the source")
        digest = self.content_hash()
        if self.plan_hash and self.plan_hash != digest:
            raise ValueError("plan_hash does not match the frozen validation cases")
        object.__setattr__(self, "plan_hash", digest)
        return self

    def document(self) -> dict[str, object]:
        return {
            "schema_version": self.schema_version,
            "source_counterexample_id": self.source_counterexample_id,
            "seed": self.seed,
            "generator": self.generator,
            "versions": self.versions,
            "attempts_per_design": self.attempts_per_design,
            "cases": self.cases,
        }

    def content_hash(self) -> str:
        return hashing.canonical_sha256(self.document())


def freeze_validation_plan(
    policy: repair_policy.RepairPolicy,
    source: SourceCase,
    *,
    seed: int = DEFAULT_SEED,
) -> ValidationPlan:
    """Freeze the plan and require the policy's pre-proposal cases to equal it."""
    expected = planned_validation_cases(source.scenario, seed=seed)
    if policy.frozen_validation.cases != tuple(case.validation_case() for case in expected):
        raise InvalidPlan("the policy's frozen validation cases are not the required 90-case plan")
    plan = ValidationPlan(
        source_counterexample_id=source.counterexample_id,
        seed=seed,
        generator={
            "grid": {
                "angles_deg": [float(value) for value in range(0, 91, 5)],
                "offsets_mm": [-1.2, 0.0, 1.2],
                "order": "angle_then_offset",
            },
            "sobol": {
                "family": "scipy.stats.qmc.Sobol",
                "d": 2,
                "scramble": True,
                "seed": seed,
                "random_base2_m": 5,
                "points": SOBOL_ATTEMPTS,
                "mapping": "angle_rad=(pi/2)*u[0]; offset_mm=-1.2+2.4*u[1]",
            },
            "source_replay": "one explicit source counterexample at the same scenario",
        },
        versions=_versions(),
        attempts_per_design=PLAN_ATTEMPTS,
        cases=expected,
    )
    validate_plan(plan, policy, source)
    return plan


def validate_plan(
    plan: ValidationPlan,
    policy: repair_policy.RepairPolicy,
    source: SourceCase,
    *,
    expected_hash: str | None = None,
) -> None:
    """Re-derive the plan, its hash and the policy's frozen cases, or refuse."""
    if not isinstance(plan, ValidationPlan):
        raise InvalidPlan(f"plan must be a ValidationPlan, got {type(plan).__name__}")
    if plan.source_counterexample_id != source.counterexample_id:
        raise InvalidPlan("the plan names another source counterexample")
    if plan.seed != DEFAULT_SEED:
        raise InvalidPlan("the repair campaign uses the registered Sobol seed 20261201")
    if plan.plan_hash != plan.content_hash():
        raise InvalidPlan("the frozen validation plan hash does not match its cases")
    if expected_hash is not None and plan.plan_hash != expected_hash:
        raise InvalidPlan("the frozen validation plan hash is stale")
    expected = planned_validation_cases(source.scenario, seed=plan.seed)
    if plan.cases != expected:
        raise InvalidPlan("the frozen validation cases differ from the declared generator")
    if policy.frozen_validation.cases != tuple(case.validation_case() for case in expected):
        raise InvalidPlan("the policy's frozen validation cases differ from the plan")


class RepairResult(RepairModel):
    """One design-specific verifier result and its controller-issued identity."""

    result_id: ResultId
    evaluation_key: Sha256
    policy_hash: Sha256
    design_revision_id: NonEmptyStr
    design_hash: Sha256
    comparison_case_id: CaseId
    attempt_id: AttemptId
    scenario: verify.Scenario
    verifier: tuple[m.VersionFact, ...]
    clearance: verify.ClearanceResult

    @model_validator(mode="after")
    def _identity_matches_the_inputs(self) -> RepairResult:
        if self.scenario != self.clearance.scenario:
            raise ValueError("the repair result scenario differs from the clearance scenario")
        expected_key = evaluation_key(
            policy_hash=self.policy_hash,
            design_revision_id=self.design_revision_id,
            design_hash=self.design_hash,
            scenario=self.scenario,
            verifier=self.verifier,
            settings=self.clearance.settings,
            nominal_radius_mm=self.clearance.nominal_radius_mm,
        )
        if self.evaluation_key != expected_key:
            raise ValueError("evaluation_key does not match the result inputs")
        if self.result_id != result_id_for(expected_key):
            raise ValueError("result_id does not match the evaluation key")
        return self


class SourceCase(RepairModel):
    """The confirmed original violation the repair must address."""

    counterexample_id: NonEmptyStr
    scenario: verify.Scenario
    result: RepairResult

    @model_validator(mode="after")
    def _confirmed_violation(self) -> SourceCase:
        if self.scenario != self.result.scenario:
            raise ValueError("the source scenario differs from the source result")
        if self.result.clearance.requirement_verdict != "violated":
            raise ValueError("a repair source case must be a confirmed violation")
        if self.result.clearance.native_error is not None:
            raise ValueError("a failed native query is not a confirmed source violation")
        return self


_NUMBER_TOKEN = re.compile(
    r"(?:(?<![\w.])[+-])?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?",
    re.ASCII,
)
_RESULT_ID_IN_TEXT = re.compile(r"\bres-[0-9a-f]{16}\b")


def evidence_document(result: RepairResult) -> dict[str, object]:
    """The measured numbers and provenance a repair explanation may cite."""
    clearance = result.clearance
    return {
        "result_id": result.result_id,
        "design_revision_id": result.design_revision_id,
        "policy_hash": result.policy_hash,
        "scenario": {
            "angle_deg": result.scenario.angle_deg,
            "offset_mm": result.scenario.offset_mm,
        },
        "verdict": clearance.requirement_verdict,
        "reason_codes": clearance.reason_codes,
        "gap_mm": clearance.minimum_distance_mm,
        "reference_gap_mm": clearance.reference_distance_mm,
        "abs_difference_mm": clearance.abs_difference_mm,
        "minimum_clearance_mm": clearance.minimum_clearance_mm,
        "oracle_tolerance_mm": clearance.settings.oracle_tolerance_mm,
        "ambiguity_band_mm": clearance.settings.ambiguity_band_mm,
        "relation": clearance.relation,
        "native_error": clearance.native_error,
        "nominal_radius_mm": clearance.nominal_radius_mm,
        "witness_points_mm": clearance.witness_points_mm,
    }


def _stored_numbers(value: object) -> set[Decimal]:
    numbers: set[Decimal] = set()
    if isinstance(value, bool):
        return numbers
    if isinstance(value, int | float):
        numbers.add(Decimal(str(value)))
    elif isinstance(value, Mapping):
        for item in value.values():
            numbers |= _stored_numbers(item)
    elif isinstance(value, Sequence) and not isinstance(value, str | bytes | bytearray):
        for item in value:
            numbers |= _stored_numbers(item)
    return numbers


def _prose_numbers(text: str) -> list[tuple[str, Decimal]]:
    without_ids = _RESULT_ID_IN_TEXT.sub(" ", text)
    return [
        (match.group(0), Decimal(match.group(0))) for match in _NUMBER_TOKEN.finditer(without_ids)
    ]


def validate_explanation_numbers(
    text: str,
    evidence_ids: Sequence[str],
    evidence: Sequence[RepairResult],
) -> None:
    """Require cited ids to be approved and every prose number to be a stored number.

    Evidence ids are removed before numbers are read, so their hexadecimal digits are not prose.
    A number is read wherever its ASCII digits sit, so `9.9mm` and `gap9.9` count. A non-ASCII
    numeral (a full-width digit, a superscript, a fraction glyph) is refused, since the reader
    cannot tell what it stands for. A number spelled out in words is not read: the check is a
    guard on digits, and the proposed value is a separate typed field, not prose.
    """
    if not evidence_ids:
        raise InvalidProposal("unknown_evidence_id: an explanation cites no result id")
    known = {result.result_id: result for result in evidence}
    unknown = [key for key in evidence_ids if key not in known]
    if unknown:
        raise InvalidProposal(
            f"unknown_evidence_id: cited ids that no approved source result carries: {unknown}"
        )
    for char in text:
        if ord(char) > 127 and unicodedata.category(char) in {"Nd", "Nl", "No"}:
            raise InvalidProposal(
                f"unsupported_number: {char!r} is a non-ASCII numeral that the number check "
                "cannot read"
            )
    allowed: set[Decimal] = set()
    for key in evidence_ids:
        allowed |= _stored_numbers(evidence_document(known[key]))
    for token, number in _prose_numbers(text):
        if number not in allowed:
            raise InvalidProposal(
                f"unsupported_number: {token} is not a number in the cited stored results"
            )


def evaluation_key(
    *,
    policy_hash: str,
    design_revision_id: str,
    design_hash: str,
    scenario: verify.Scenario,
    verifier: Sequence[m.VersionFact],
    settings: verify.Settings,
    nominal_radius_mm: float,
) -> str:
    return hashing.canonical_sha256(
        {
            "policy_hash": policy_hash,
            "design_revision_id": design_revision_id,
            "design_hash": design_hash,
            "scenario": {
                "angle_deg": scenario.angle_deg + 0.0,
                "offset_mm": scenario.offset_mm + 0.0,
            },
            "verifier": tuple(verifier),
            "settings": settings,
            "nominal_radius_mm": nominal_radius_mm + 0.0,
        }
    )


def result_id_for(key: str) -> str:
    return f"res-{key[:16]}"


def verifier_facts() -> tuple[m.VersionFact, ...]:
    return tuple(
        m.VersionFact(name=name, version=version)
        for name, version in sorted(verify.environment().items())
    )


RepairMeasure = Callable[[verify.Scenario, float], NativeMeasurement]


def evaluate_design(
    scenario: verify.Scenario,
    nominal_radius_mm: float,
    *,
    policy: repair_policy.RepairPolicy,
    design: repair_policy.RepairRevision,
    comparison_case_id: str,
    attempt_id: str,
    measure: RepairMeasure | None = None,
    settings: verify.Settings | None = None,
    verifier: Sequence[m.VersionFact] | None = None,
) -> RepairResult:
    """Measure one design through the shared verifier and bind the result to that design."""
    checked_scenario = verify.validate_scenario(scenario.angle_deg, scenario.offset_mm)
    radius = verify.validate_nominal_radius(nominal_radius_mm)
    if design.policy_hash != policy.policy_hash():
        raise InvalidProposal("the design revision belongs to another policy")
    settings = settings or verify.Settings(
        minimum_clearance_mm=policy.requirement.minimum_clearance_mm
    )
    facts = tuple(verifier) if verifier is not None else verifier_facts()
    clearance = verify.evaluate(
        checked_scenario,
        None if measure is None else lambda item: measure(item, radius),
        settings,
        nominal_radius_mm=radius,
    )
    key = evaluation_key(
        policy_hash=policy.policy_hash(),
        design_revision_id=design.revision_id,
        design_hash=design.design_revision_hash(),
        scenario=checked_scenario,
        verifier=facts,
        settings=settings,
        nominal_radius_mm=radius,
    )
    return RepairResult(
        result_id=result_id_for(key),
        evaluation_key=key,
        policy_hash=policy.policy_hash(),
        design_revision_id=design.revision_id,
        design_hash=design.design_revision_hash(),
        comparison_case_id=comparison_case_id,
        attempt_id=attempt_id,
        scenario=checked_scenario,
        verifier=facts,
        clearance=clearance,
    )


class RepairProposal(RepairModel):
    """One typed proposal and its controller-issued id. It has no geometry authority."""

    candidate: repair_policy.RepairCandidate
    proposal_id: ProposalId
    provenance: Literal["model", "manual"]

    @model_validator(mode="after")
    def _sealed(self) -> RepairProposal:
        if len(self.candidate.changes) != 1:
            raise ValueError("exactly one binding change is allowed per proposal")
        expected = _digest("rprop", {"candidate": self.candidate, "provenance": self.provenance})
        if self.proposal_id != expected:
            raise ValueError("proposal_id does not match the proposal content")
        return self


def _proposal_id(candidate: repair_policy.RepairCandidate, provenance: str) -> str:
    return _digest("rprop", {"candidate": candidate, "provenance": provenance})


def make_proposal(
    candidate: repair_policy.RepairCandidate, *, provenance: Literal["model", "manual"]
) -> RepairProposal:
    return RepairProposal(
        candidate=candidate,
        proposal_id=_proposal_id(candidate, provenance),
        provenance=provenance,
    )


def proposal_from_values(
    campaign: RepairCampaign,
    *,
    binding_id: str | None = None,
    new_nominal_value_mm: object = None,
    changes: Sequence[repair_policy.BindingChange] | None = None,
    rationale: str,
    evidence_ids: Sequence[str],
    provenance: Literal["model", "manual"],
) -> RepairProposal:
    """Build and validate one proposal. The controller supplies source, base and policy hashes."""
    if changes is None:
        if binding_id is None:
            raise InvalidProposal("one binding_id is required")
        changes = (
            repair_policy.BindingChange(
                binding_id=binding_id,
                new_nominal_value_mm=cast(float, new_nominal_value_mm),
            ),
        )
    if len(changes) != 1:
        raise InvalidProposal("a proposal names exactly one binding change")
    candidate = repair_policy.RepairCandidate(
        source_counterexample_id=campaign.source.counterexample_id,
        base_design_revision_id=campaign.original.revision_id,
        policy_hash=campaign.policy.policy_hash(),
        changes=tuple(changes),
        rationale=rationale,
        evidence_ids=tuple(evidence_ids),
    )
    proposal = make_proposal(candidate, provenance=provenance)
    review_proposal(proposal, campaign)
    return proposal


class ReviewedChange(RepairModel):
    binding_id: NonEmptyStr
    parameter: NonEmptyStr
    previous_value_mm: Finite
    new_nominal_value_mm: Finite
    delta_mm: Finite
    unit: Literal["mm"]
    minimum: Finite
    maximum: Finite


class ProposalReview(RepairModel):
    """Everything the user reviews before an explicit evaluation action."""

    proposal_id: ProposalId
    source_counterexample_id: NonEmptyStr
    base_design_revision_id: NonEmptyStr
    policy_hash: Sha256
    changes: tuple[ReviewedChange, ...]
    design_note: NonEmptyStr
    checked_pair: tuple[str, str]
    minimum_clearance_mm: PositiveFinite
    angle_bounds_deg: tuple[Finite, Finite]
    offset_bounds_mm: tuple[Finite, Finite]
    advisory_guard_mm: PositiveFinite
    evidence_ids: tuple[NonEmptyStr, ...]
    provenance: Literal["model", "manual"]


def _invalid_from_policy(exc: repair_policy.RepairPolicyError) -> InvalidProposal:
    return InvalidProposal(str(exc))


def review_proposal(proposal: RepairProposal, campaign: RepairCampaign) -> ProposalReview:
    """Validate a proposal without creating a candidate or dispatching geometry."""
    if not isinstance(proposal, RepairProposal):
        raise InvalidProposal(f"proposal must be a RepairProposal, got {type(proposal).__name__}")
    if proposal.candidate.source_counterexample_id != campaign.source.counterexample_id:
        raise InvalidProposal("source_counterexample_id does not match the campaign source")
    if len(proposal.candidate.changes) != 1:
        raise InvalidProposal("a proposal names exactly one binding change")
    if not proposal.candidate.evidence_ids:
        raise InvalidProposal("a proposal needs at least one cited result id")
    approved = {result.result_id for result in campaign.approved_evidence()}
    unknown = [key for key in proposal.candidate.evidence_ids if key not in approved]
    if unknown:
        raise InvalidProposal(f"cited ids are not approved source evidence: {unknown}")
    try:
        repair_policy.validate_candidate(proposal.candidate, campaign.policy, campaign.original)
    except repair_policy.RepairPolicyError as exc:
        raise _invalid_from_policy(exc) from exc
    allowed = {binding.binding_id: binding for binding in campaign.policy.allowed_bindings}
    reviewed: list[ReviewedChange] = []
    for change in proposal.candidate.changes:
        binding = allowed[change.binding_id]
        previous = campaign.original.value_of(change.binding_id)
        if previous is None:
            raise InvalidProposal(f"the original has no value for {change.binding_id!r}")
        reviewed.append(
            ReviewedChange(
                binding_id=binding.binding_id,
                parameter=binding.parameter,
                previous_value_mm=previous,
                new_nominal_value_mm=change.new_nominal_value_mm,
                delta_mm=change.new_nominal_value_mm - previous,
                unit=binding.unit,
                minimum=binding.minimum,
                maximum=binding.maximum,
            )
        )
    return ProposalReview(
        proposal_id=proposal.proposal_id,
        source_counterexample_id=campaign.source.counterexample_id,
        base_design_revision_id=campaign.original.revision_id,
        policy_hash=campaign.policy.policy_hash(),
        changes=tuple(reviewed),
        design_note=campaign.policy.design_note,
        checked_pair=campaign.policy.requirement.checked_pair,
        minimum_clearance_mm=campaign.policy.requirement.minimum_clearance_mm,
        angle_bounds_deg=campaign.policy.angle_bounds_deg,
        offset_bounds_mm=campaign.policy.offset_bounds_mm,
        advisory_guard_mm=ADVISORY_GUARD_MM,
        evidence_ids=tuple(proposal.candidate.evidence_ids),
        provenance=proposal.provenance,
    )


class RepairBudget(RepairModel):
    """The repair-phase allowance. The 180-evaluation reservation exists from the start."""

    evaluation_cap: int = Field(default=EVALUATION_CAP, strict=True)
    reserved: int = Field(default=PAIRED_RESERVATION, strict=True)
    source_screenings: int = Field(default=0, strict=True, ge=0)
    paired_attempts: int = Field(default=0, strict=True, ge=0)

    @model_validator(mode="after")
    def _within_the_cap(self) -> RepairBudget:
        if self.evaluation_cap != EVALUATION_CAP or self.reserved != PAIRED_RESERVATION:
            raise ValueError("the repair cap and paired reservation are fixed")
        if self.source_screenings > MAX_SOURCE_SCREENINGS:
            raise ValueError("at most eight source screenings are allowed")
        if self.source_screenings + self.paired_attempts > self.evaluation_cap:
            raise ValueError("the repair evaluation cap was exceeded")
        return self

    @property
    def optional_remaining(self) -> int:
        return OPTIONAL_EVALUATIONS - self.source_screenings

    @property
    def total_spent(self) -> int:
        return self.source_screenings + self.paired_attempts

    def charge_screening(self) -> RepairBudget:
        if self.source_screenings >= MAX_SOURCE_SCREENINGS:
            raise RepairBudgetExhausted("source_screenings exhausted")
        if self.optional_remaining <= 0:
            raise RepairBudgetExhausted("optional_evaluations exhausted")
        return self.model_copy(update={"source_screenings": self.source_screenings + 1})

    def charge_paired(self) -> RepairBudget:
        if self.total_spent >= self.evaluation_cap:
            raise RepairBudgetExhausted("evaluation_credits exhausted")
        return self.model_copy(update={"paired_attempts": self.paired_attempts + 1})


class SourceCaseComparison(RepairModel):
    """The source-case result, kept separate from the full paired validation."""

    source_counterexample_id: NonEmptyStr
    original_result_id: ResultId
    candidate_result_id: ResultId
    original_gap_mm: NonNegativeFinite | None
    candidate_gap_mm: NonNegativeFinite | None
    required_gap_mm: PositiveFinite
    source_case_fixed: bool | None
    reason: Literal["satisfied", "violated", "indeterminate", "failed", "not_evaluated"]
    request_id: NonEmptyStr | None = None
    original_result: RepairResult
    candidate_result: RepairResult | None

    @model_validator(mode="after")
    def _truth_matches_the_candidate(self) -> SourceCaseComparison:
        if self.original_result.result_id != self.original_result_id:
            raise ValueError("the original source result id does not match its result")
        if self.candidate_result is None:
            if self.source_case_fixed is not None or self.reason != "not_evaluated":
                raise ValueError("an unevaluated source case has no result")
        else:
            if self.candidate_result.result_id != self.candidate_result_id:
                raise ValueError("the candidate result id does not match its result")
            verdict = self.candidate_result.clearance.requirement_verdict
            expected: bool | None
            if self.candidate_result.clearance.native_error is not None:
                expected = None
            elif verdict == "satisfied":
                expected = True
            elif verdict == "violated":
                expected = False
            else:
                expected = None
            if self.source_case_fixed is not expected:
                raise ValueError("source_case_fixed does not follow the candidate verdict")
            if self.reason != (
                "failed" if self.candidate_result.clearance.native_error is not None else verdict
            ):
                raise ValueError("the source-case reason does not follow the candidate result")
            if self.candidate_gap_mm != self.candidate_result.clearance.minimum_distance_mm:
                raise ValueError("the candidate source gap differs from its result")
        if self.original_gap_mm != self.original_result.clearance.minimum_distance_mm:
            raise ValueError("the original source gap differs from its result")
        if self.candidate_result is not None:
            if self.required_gap_mm != self.candidate_result.clearance.minimum_clearance_mm:
                raise ValueError("the source requirement differs from the candidate result")
        elif self.required_gap_mm <= 0:
            raise ValueError("the source requirement is not positive")
        return self


class DesignValidation(RepairModel):
    """One design's outcome and counts over the frozen plan."""

    design_revision_id: NonEmptyStr
    design_hash: Sha256
    outcome: Literal["failure_found", "no_failure_found", "inconclusive"]
    attempts_required: int = Field(strict=True)
    attempted: int = Field(strict=True, ge=0)
    completed: int = Field(strict=True, ge=0)
    failed: int = Field(strict=True, ge=0)
    indeterminate: int = Field(strict=True, ge=0)
    satisfied: int = Field(strict=True, ge=0)
    violated: int = Field(strict=True, ge=0)
    missing: int = Field(strict=True, ge=0)
    guard_outcome: Literal["met", "not_met", "indeterminate", "incomplete"]
    results: tuple[RepairResult, ...]

    @model_validator(mode="after")
    def _counts_match_the_results(self) -> DesignValidation:
        if self.attempted != len(self.results):
            raise ValueError("attempted differs from the stored result count")
        if self.attempted + self.missing != self.attempts_required:
            raise ValueError("attempted plus missing differs from the required attempts")
        completed = [r for r in self.results if r.clearance.native_error is None]
        failed = [r for r in self.results if r.clearance.native_error is not None]
        if self.completed != len(completed) or self.failed != len(failed):
            raise ValueError("completed and failed counts differ from the results")
        verdicts = [r.clearance.requirement_verdict for r in completed]
        if self.indeterminate != verdicts.count("indeterminate"):
            raise ValueError("indeterminate count differs from the results")
        if self.satisfied != verdicts.count("satisfied"):
            raise ValueError("satisfied count differs from the results")
        if self.violated != verdicts.count("violated"):
            raise ValueError("violated count differs from the results")
        if self.outcome != design_outcome(self.results, self.missing):
            raise ValueError("the design outcome does not follow the stored results")
        if self.guard_outcome != guard_outcome(self.results, self.missing):
            raise ValueError("the advisory guard outcome does not follow the stored results")
        return self


class PairedCase(RepairModel):
    """The two design results at one shared comparison case."""

    case_id: NonEmptyStr
    comparison_case_id: CaseId
    scenario: verify.Scenario
    original_result: RepairResult | None
    candidate_result: RepairResult | None

    @model_validator(mode="after")
    def _same_case_on_both_sides(self) -> PairedCase:
        for result in (self.original_result, self.candidate_result):
            if result is None:
                continue
            if result.comparison_case_id != self.comparison_case_id:
                raise ValueError("a paired result has another comparison case id")
            if result.scenario != self.scenario:
                raise ValueError("a paired result has another scenario")
        if (
            self.original_result is not None
            and self.candidate_result is not None
            and self.original_result.design_hash == self.candidate_result.design_hash
        ):
            raise ValueError("paired results must belong to different designs")
        return self


class PairedValidation(RepairModel):
    """The frozen plan's execution state and both design outcomes."""

    plan_hash: Sha256
    execution: Literal["completed", "interrupted"]
    stop_reason: Literal["completed", "cancelled"]
    attempts_required_per_design: int = Field(strict=True)
    original: DesignValidation
    candidate: DesignValidation
    pairs: tuple[PairedCase, ...]
    scope: Literal["declared_finite_validation_cases"] = "declared_finite_validation_cases"
    scope_statement: NonEmptyStr
    request_id: NonEmptyStr | None = None

    @model_validator(mode="after")
    def _coherent(self) -> PairedValidation:
        if self.attempts_required_per_design != PLAN_ATTEMPTS:
            raise ValueError("paired validation requires 90 attempts per design")
        if len(self.pairs) > PLAN_ATTEMPTS:
            raise ValueError("paired validation holds at most 90 case pairs")
        complete = (
            self.original.attempted == PLAN_ATTEMPTS and self.candidate.attempted == PLAN_ATTEMPTS
        )
        if self.execution == "completed" and not complete:
            raise ValueError("a completed paired validation has all 180 attempts")
        if self.execution == "interrupted" and complete:
            raise ValueError("an interrupted paired validation is missing an attempt")
        return self


class RepairCampaign(RepairModel):
    """The controller state from confirmed source to proposal, validation and selection."""

    policy: repair_policy.RepairPolicy
    original: repair_policy.RepairRevision
    source: SourceCase
    plan: ValidationPlan
    proposal: RepairProposal | None = None
    candidate: repair_policy.ValidatedCandidate | None = None
    source_screening: SourceCaseComparison | None = None
    source_deliveries: dict[str, SourceCaseComparison] = Field(default_factory=dict)
    selected: bool = False
    paired_validation: PairedValidation | None = None
    budget: RepairBudget = Field(default_factory=RepairBudget)
    model_metadata: dict[str, object] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _coherent(self) -> RepairCampaign:
        policy_hash = self.policy.policy_hash()
        if self.original.policy_hash != policy_hash:
            raise ValueError("the original revision belongs to another policy")
        if self.source.result.policy_hash != policy_hash:
            raise ValueError("the source result belongs to another policy")
        if self.source.result.design_revision_id != self.original.revision_id:
            raise ValueError("the source result belongs to another original design")
        if self.plan.source_counterexample_id != self.source.counterexample_id:
            raise ValueError("the plan names another source counterexample")
        if self.proposal is not None and self.proposal.candidate.policy_hash != policy_hash:
            raise ValueError("the proposal belongs to another policy")
        if self.candidate is not None and self.candidate.policy_hash != policy_hash:
            raise ValueError("the candidate belongs to another policy")
        if self.paired_validation is not None and (
            self.paired_validation.plan_hash != self.plan.plan_hash
        ):
            raise ValueError("the paired validation belongs to another plan")
        return self

    def approved_evidence(self) -> tuple[RepairResult, ...]:
        return (self.source.result,)


def create_campaign(
    *,
    policy: repair_policy.RepairPolicy,
    original: repair_policy.RepairRevision,
    source: SourceCase,
    seed: int = DEFAULT_SEED,
) -> RepairCampaign:
    """Freeze the 90-case plan before any proposal exists."""
    if original.policy_hash != policy.policy_hash():
        raise InvalidPlan("the original revision belongs to another policy")
    if source.result.policy_hash != policy.policy_hash():
        raise InvalidPlan("the source result belongs to another policy")
    if source.result.design_revision_id != original.revision_id:
        raise InvalidPlan("the source result belongs to another original design")
    plan = freeze_validation_plan(policy, source, seed=seed)
    return RepairCampaign(policy=policy, original=original, source=source, plan=plan)


def proposal_scope(campaign: RepairCampaign) -> repair_policy.ProposalScope:
    """The proposal boundary: bindings and ranges only, never the frozen cases."""
    return repair_policy.proposal_scope(campaign.policy)


def with_proposal(campaign: RepairCampaign, proposal: RepairProposal) -> RepairCampaign:
    """Attach a reviewed proposal. A later evaluation creates the candidate revision."""
    if campaign.paired_validation is not None:
        raise NotReady("a new proposal after final validation needs a new campaign")
    review_proposal(proposal, campaign)
    return RepairCampaign.model_validate(
        campaign.model_dump()
        | {
            "proposal": proposal,
            "candidate": None,
            "source_screening": None,
            "source_deliveries": {},
            "selected": False,
        }
    )


def edit_proposal(
    campaign: RepairCampaign,
    *,
    binding_id: str,
    new_nominal_value_mm: object,
    rationale: str = "Manual user edit of the reviewed proposal.",
) -> RepairCampaign:
    """An explicit user edit with manual provenance, not another model invocation."""
    if campaign.proposal is None:
        raise NotReady("there is no proposal to edit")
    proposal = proposal_from_values(
        campaign,
        binding_id=binding_id,
        new_nominal_value_mm=new_nominal_value_mm,
        rationale=rationale,
        evidence_ids=campaign.proposal.candidate.evidence_ids,
        provenance="manual",
    )
    return with_proposal(campaign, proposal)


def create_candidate(campaign: RepairCampaign) -> repair_policy.ValidatedCandidate:
    """Create the immutable candidate after the explicit evaluation action."""
    if campaign.proposal is None:
        raise NotReady("a proposal is required before candidate creation")
    review_proposal(campaign.proposal, campaign)
    try:
        return repair_policy.validate_candidate(
            campaign.proposal.candidate, campaign.policy, campaign.original
        )
    except repair_policy.RepairPolicyError as exc:
        raise _invalid_from_policy(exc) from exc


def _candidate_radius(campaign: RepairCampaign) -> float:
    if campaign.candidate is None:
        raise NotReady("the candidate revision has not been created")
    if campaign.candidate.changed_bindings != (DEFAULT_BINDING_ID,):
        raise InvalidProposal(
            "native paired comparison in this issue supports only obstacle_placement_radius"
        )
    radius = campaign.candidate.revision.value_of(DEFAULT_BINDING_ID)
    if radius is None:
        raise InvalidProposal("the candidate has no obstacle placement radius")
    return verify.validate_nominal_radius(radius)


def screen_source_case(
    campaign: RepairCampaign,
    measure: RepairMeasure | None = None,
    *,
    request_id: str | None = None,
) -> RepairCampaign:
    """Explicitly create the candidate and make one fresh source-case evaluation."""
    if request_id is not None and request_id in campaign.source_deliveries:
        stored = campaign.source_deliveries[request_id]
        return RepairCampaign.model_validate(campaign.model_dump() | {"source_screening": stored})
    if campaign.proposal is None:
        raise NotReady("a proposal is required before source-case evaluation")
    candidate = campaign.candidate
    if candidate is None:
        candidate = create_candidate(campaign)
    if candidate.changed_bindings != (DEFAULT_BINDING_ID,):
        raise InvalidProposal(
            "native source screening in this issue supports only obstacle_placement_radius"
        )
    budget = campaign.budget.charge_screening()
    radius = candidate.revision.value_of(DEFAULT_BINDING_ID)
    if radius is None:
        raise InvalidProposal("the candidate has no obstacle placement radius")
    case_id = comparison_case_id(campaign.source.scenario)
    candidate_result = evaluate_design(
        campaign.source.scenario,
        radius,
        policy=campaign.policy,
        design=candidate.revision,
        comparison_case_id=case_id,
        attempt_id=attempt_id(
            "source-screening",
            campaign.plan.plan_hash,
            campaign.proposal.proposal_id,
            budget.source_screenings,
        ),
        measure=measure,
    )
    fixed: bool | None
    if candidate_result.clearance.native_error is not None:
        fixed = None
    elif candidate_result.clearance.requirement_verdict == "satisfied":
        fixed = True
    elif candidate_result.clearance.requirement_verdict == "violated":
        fixed = False
    else:
        fixed = None
    reason = (
        "failed"
        if candidate_result.clearance.native_error is not None
        else candidate_result.clearance.requirement_verdict
    )
    screening = SourceCaseComparison(
        source_counterexample_id=campaign.source.counterexample_id,
        original_result_id=campaign.source.result.result_id,
        candidate_result_id=candidate_result.result_id,
        original_gap_mm=campaign.source.result.clearance.minimum_distance_mm,
        candidate_gap_mm=candidate_result.clearance.minimum_distance_mm,
        required_gap_mm=candidate_result.clearance.minimum_clearance_mm,
        source_case_fixed=fixed,
        reason=reason,
        request_id=request_id,
        original_result=campaign.source.result,
        candidate_result=candidate_result,
    )
    deliveries = dict(campaign.source_deliveries)
    if request_id is not None:
        deliveries[request_id] = screening
    return RepairCampaign.model_validate(
        campaign.model_dump()
        | {
            "candidate": candidate,
            "source_screening": screening,
            "source_deliveries": deliveries,
            "budget": budget,
        }
    )


def select_candidate(campaign: RepairCampaign) -> RepairCampaign:
    """The user selects the screened candidate for final paired validation."""
    if campaign.candidate is None or campaign.source_screening is None:
        raise NotReady("a screened candidate is required before selection")
    return RepairCampaign.model_validate(campaign.model_dump() | {"selected": True})


def design_outcome(
    results: Sequence[RepairResult], missing: int
) -> Literal["failure_found", "no_failure_found", "inconclusive"]:
    if any(
        result.clearance.native_error is None and result.clearance.requirement_verdict == "violated"
        for result in results
    ):
        return "failure_found"
    if missing or any(
        result.clearance.native_error is not None
        or result.clearance.requirement_verdict == "indeterminate"
        for result in results
    ):
        return "inconclusive"
    if len(results) == PLAN_ATTEMPTS and all(
        result.clearance.requirement_verdict == "satisfied" for result in results
    ):
        return "no_failure_found"
    return "inconclusive"


def _guard_status(result: RepairResult) -> Literal["met", "not_met", "indeterminate"]:
    clearance = result.clearance
    if clearance.native_error is not None or clearance.minimum_distance_mm is None:
        return "indeterminate"
    distance = clearance.minimum_distance_mm
    threshold = clearance.minimum_clearance_mm + ADVISORY_GUARD_MM
    band = clearance.settings.ambiguity_band_mm
    if distance > threshold + band and clearance.relation == "separated":
        return "met"
    if distance < threshold - band:
        return "not_met"
    return "indeterminate"


def guard_outcome(
    results: Sequence[RepairResult], missing: int
) -> Literal["met", "not_met", "indeterminate", "incomplete"]:
    if missing or any(result.clearance.native_error is not None for result in results):
        return "incomplete"
    statuses = [_guard_status(result) for result in results]
    if any(status == "not_met" for status in statuses):
        return "not_met"
    if any(status == "indeterminate" for status in statuses):
        return "indeterminate"
    if len(results) == PLAN_ATTEMPTS and all(status == "met" for status in statuses):
        return "met"
    return "incomplete"


def _design_validation(
    design: repair_policy.RepairRevision, results: Sequence[RepairResult]
) -> DesignValidation:
    completed = [result for result in results if result.clearance.native_error is None]
    failed = [result for result in results if result.clearance.native_error is not None]
    verdicts = [result.clearance.requirement_verdict for result in completed]
    missing = PLAN_ATTEMPTS - len(results)
    return DesignValidation(
        design_revision_id=design.revision_id,
        design_hash=design.design_revision_hash(),
        outcome=design_outcome(results, missing),
        attempts_required=PLAN_ATTEMPTS,
        attempted=len(results),
        completed=len(completed),
        failed=len(failed),
        indeterminate=verdicts.count("indeterminate"),
        satisfied=verdicts.count("satisfied"),
        violated=verdicts.count("violated"),
        missing=missing,
        guard_outcome=guard_outcome(results, missing),
        results=tuple(results),
    )


def _unsupported_binding(campaign: RepairCampaign) -> None:
    if campaign.candidate is None or campaign.candidate.changed_bindings != (DEFAULT_BINDING_ID,):
        raise InvalidProposal(
            "native paired comparison in this issue supports only obstacle_placement_radius"
        )


def run_paired_validation(
    campaign: RepairCampaign,
    measure: RepairMeasure | None = None,
    *,
    request_id: str | None = None,
    should_stop: Callable[[], bool] | None = None,
) -> RepairCampaign:
    """Run the selected original and candidate through the frozen plan, once."""
    existing = campaign.paired_validation
    if existing is not None:
        if request_id is not None and existing.request_id == request_id:
            return campaign
        raise NotReady("paired validation already ran in this campaign")
    if not campaign.selected or campaign.candidate is None:
        raise NotReady("paired validation needs an explicitly selected candidate")
    _unsupported_binding(campaign)
    radius = _candidate_radius(campaign)
    original_results: list[RepairResult] = []
    candidate_results: list[RepairResult] = []
    pairs: list[PairedCase] = []
    budget = campaign.budget
    interrupted = False
    stop = should_stop or (lambda: False)

    for case in campaign.plan.cases:
        if stop():
            interrupted = True
            break
        scenario = verify.validate_scenario(case.angle_deg, case.offset_mm)
        original = evaluate_design(
            scenario,
            46.0,
            policy=campaign.policy,
            design=campaign.original,
            comparison_case_id=case.comparison_case_id,
            attempt_id=attempt_id("paired-original", campaign.plan.plan_hash, case.case_id),
            measure=measure,
        )
        budget = budget.charge_paired()
        original_results.append(original)
        if stop():
            interrupted = True
            break
        candidate = evaluate_design(
            scenario,
            radius,
            policy=campaign.policy,
            design=campaign.candidate.revision,
            comparison_case_id=case.comparison_case_id,
            attempt_id=attempt_id("paired-candidate", campaign.plan.plan_hash, case.case_id),
            measure=measure,
        )
        budget = budget.charge_paired()
        candidate_results.append(candidate)
        pairs.append(
            PairedCase(
                case_id=case.case_id,
                comparison_case_id=case.comparison_case_id,
                scenario=scenario,
                original_result=original,
                candidate_result=candidate,
            )
        )
    if interrupted:
        if len(original_results) > len(pairs):
            case = campaign.plan.cases[len(pairs)]
            pairs.append(
                PairedCase(
                    case_id=case.case_id,
                    comparison_case_id=case.comparison_case_id,
                    scenario=verify.validate_scenario(case.angle_deg, case.offset_mm),
                    original_result=original_results[-1],
                    candidate_result=None,
                )
            )
    original_validation = _design_validation(campaign.original, original_results)
    candidate_validation = _design_validation(campaign.candidate.revision, candidate_results)
    paired = PairedValidation(
        plan_hash=campaign.plan.plan_hash,
        execution="interrupted" if interrupted else "completed",
        stop_reason="cancelled" if interrupted else "completed",
        attempts_required_per_design=PLAN_ATTEMPTS,
        original=original_validation,
        candidate=candidate_validation,
        pairs=tuple(pairs),
        scope_statement=INCOMPLETE_SCOPE_STATEMENT if interrupted else SCOPE_STATEMENT,
        request_id=request_id,
    )
    return RepairCampaign.model_validate(
        campaign.model_dump()
        | {
            "paired_validation": paired,
            "budget": budget,
        }
    )


class GeometryComparison(RepairModel):
    """Trusted geometry placement for synchronized before/after views."""

    original_revision_id: NonEmptyStr
    candidate_revision_id: NonEmptyStr
    nominal_original_mm: Finite
    nominal_candidate_mm: Finite
    nominal_delta_mm: Finite
    obstacle_angle_deg: Finite
    displacement_mm: tuple[Finite, Finite, Finite]
    cad_to_view: Literal["p_view = 0.001 * (x, z, -y)"] = CAD_TO_VIEW


class CurvePoint(RepairModel):
    """One measured point of one design's clearance curve."""

    case_id: NonEmptyStr
    comparison_case_id: CaseId
    result_id: ResultId
    angle_deg: Finite
    offset_mm: Finite
    gap_mm: NonNegativeFinite | None
    verdict: Literal["satisfied", "violated", "indeterminate"]


class RepairComparison(RepairModel):
    """The self-contained comparison document used by the bundle and replay."""

    schema_version: Literal["1.0"] = SCHEMA_VERSION
    comparison_id: NonEmptyStr
    policy: repair_policy.RepairPolicy
    original: repair_policy.RepairRevision
    candidate: repair_policy.ValidatedCandidate
    proposal: RepairProposal
    review: ProposalReview
    source: SourceCase
    plan: ValidationPlan
    source_case_comparison: SourceCaseComparison
    source_case_fixed: bool | None
    paired_validation: PairedValidation
    original_curve: tuple[CurvePoint, ...]
    candidate_curve: tuple[CurvePoint, ...]
    geometry: GeometryComparison
    budget: RepairBudget
    model_metadata: dict[str, object]
    environment: dict[str, object]
    scope: Literal["declared_finite_validation_cases"] = "declared_finite_validation_cases"
    scope_statement: NonEmptyStr

    @model_validator(mode="after")
    def _coherent(self) -> RepairComparison:
        if self.source_case_fixed != self.source_case_comparison.source_case_fixed:
            raise ValueError("source_case_fixed differs from the source-case comparison")
        if self.candidate.revision.policy_hash != self.policy.policy_hash():
            raise ValueError("the comparison candidate belongs to another policy")
        if self.paired_validation.plan_hash != self.plan.plan_hash:
            raise ValueError("the comparison carries another plan")
        expected = len(self.paired_validation.pairs)
        if len(self.original_curve) != expected or len(self.candidate_curve) != expected:
            raise ValueError("both clearance curves must hold one point per paired case")
        for point in self.original_curve:
            if point.result_id not in {
                result.result_id for result in self.paired_validation.original.results
            }:
                raise ValueError("the original curve names an unknown result")
        for point in self.candidate_curve:
            if point.result_id not in {
                result.result_id for result in self.paired_validation.candidate.results
            }:
                raise ValueError("the candidate curve names an unknown result")
        return self


def _curve_point(case_id: str, result: RepairResult) -> CurvePoint:
    return CurvePoint(
        case_id=case_id,
        comparison_case_id=result.comparison_case_id,
        result_id=result.result_id,
        angle_deg=result.scenario.angle_deg,
        offset_mm=result.scenario.offset_mm,
        gap_mm=result.clearance.minimum_distance_mm,
        verdict=result.clearance.requirement_verdict,
    )


def _geometry(campaign: RepairCampaign) -> GeometryComparison:
    if campaign.candidate is None:
        raise NotReady("the candidate has not been created")
    original = campaign.original.value_of(DEFAULT_BINDING_ID)
    candidate = campaign.candidate.revision.value_of(DEFAULT_BINDING_ID)
    if original is None or candidate is None:
        raise InvalidProposal("the comparison needs the obstacle placement radius")
    delta = candidate - original
    component = delta * math.cos(math.pi / 4)
    return GeometryComparison(
        original_revision_id=campaign.original.revision_id,
        candidate_revision_id=campaign.candidate.revision.revision_id,
        nominal_original_mm=original,
        nominal_candidate_mm=candidate,
        nominal_delta_mm=delta,
        obstacle_angle_deg=45.0,
        displacement_mm=(component, component, 0.0),
    )


def build_comparison(campaign: RepairCampaign) -> RepairComparison:
    """Assemble the synchronized comparison from stored results, with no new measurement."""
    if campaign.proposal is None or campaign.candidate is None:
        raise NotReady("a reviewed candidate is required")
    if campaign.source_screening is None:
        raise NotReady("a source-case result is required")
    if campaign.paired_validation is None:
        raise NotReady("paired validation is required")
    review = review_proposal(campaign.proposal, campaign)
    original_curve: list[CurvePoint] = []
    candidate_curve: list[CurvePoint] = []
    for pair in campaign.paired_validation.pairs:
        if pair.original_result is not None:
            original_curve.append(_curve_point(pair.case_id, pair.original_result))
        if pair.candidate_result is not None:
            candidate_curve.append(_curve_point(pair.case_id, pair.candidate_result))
    complete = campaign.paired_validation.execution == "completed"
    return RepairComparison(
        comparison_id=_digest(
            "comparison",
            {
                "policy": campaign.policy.policy_hash(),
                "plan": campaign.plan.plan_hash,
                "original": campaign.original.revision_id,
                "candidate": campaign.candidate.revision.revision_id,
                "proposal": campaign.proposal.proposal_id,
            },
        ),
        policy=campaign.policy,
        original=campaign.original,
        candidate=campaign.candidate,
        proposal=campaign.proposal,
        review=review,
        source=campaign.source,
        plan=campaign.plan,
        source_case_comparison=campaign.source_screening,
        source_case_fixed=campaign.source_screening.source_case_fixed,
        paired_validation=campaign.paired_validation,
        original_curve=tuple(original_curve),
        candidate_curve=tuple(candidate_curve),
        geometry=_geometry(campaign),
        budget=campaign.budget,
        model_metadata=dict(campaign.model_metadata),
        environment={"verifier": verify.environment(), "platform": platform.platform()},
        scope_statement=SCOPE_STATEMENT if complete else INCOMPLETE_SCOPE_STATEMENT,
    )


class Manifest(RepairModel):
    """The sealed file list of a comparison bundle."""

    schema_version: Literal["1.0"] = SCHEMA_VERSION
    kind: Literal["repair_comparison"] = "repair_comparison"
    files: dict[str, Sha256]
    seal: Sha256 | Literal[""] = ""

    @model_validator(mode="after")
    def _seal(self) -> Manifest:
        digest = hashing.canonical_sha256(self.model_dump(exclude={"seal"}))
        if self.seal and self.seal != digest:
            raise ValueError("manifest seal does not match its content")
        object.__setattr__(self, "seal", digest)
        return self


@dataclass(frozen=True)
class LoadedComparison:
    directory: Path
    manifest: Manifest
    comparison: RepairComparison


def _write_json(path: Path, value: object, *, exclusive: bool = True) -> None:
    data = hashing.canonical_bytes(value) + b"\n"
    if exclusive:
        with path.open("xb") as handle:
            handle.write(data)
    else:
        path.write_bytes(data)


def write_validation_plan(directory: str | Path, plan: ValidationPlan) -> Path:
    """Write ``validation_cases.json`` before a proposal exists."""
    if plan.plan_hash != plan.content_hash():
        raise InvalidPlan("the frozen plan hash does not match its cases")
    root = Path(directory)
    root.mkdir(parents=True, exist_ok=True)
    path = root / PLAN_FILE
    if path.exists():
        if path.read_bytes() != hashing.canonical_bytes(plan) + b"\n":
            raise InvalidPlan("a different validation_cases.json already exists")
        return path
    _write_json(path, plan)
    return path


def write_bundle(
    directory: str | Path,
    campaign: RepairCampaign,
    *,
    model_metadata: Mapping[str, object] | None = None,
) -> RepairComparison:
    """Write the self-contained comparison bundle, without overwriting evidence."""
    comparison = build_comparison(campaign)
    if model_metadata is not None:
        comparison = RepairComparison.model_validate(
            comparison.model_dump() | {"model_metadata": dict(model_metadata)}
        )
    root = Path(directory)
    if root.exists() and not root.is_dir():
        raise RepairError(f"{root} is not a directory")
    root.mkdir(parents=True, exist_ok=True)
    write_validation_plan(root, comparison.plan)
    comparison_path = root / COMPARISON_FILE
    manifest_path = root / MANIFEST_FILE
    if comparison_path.exists() or manifest_path.exists():
        raise RepairError("a comparison bundle already exists here")
    _write_json(comparison_path, comparison)
    files = {name: file_sha256(root / name) for name in (COMPARISON_FILE, PLAN_FILE)}
    manifest = Manifest(files=files)
    _write_json(manifest_path, manifest)
    return comparison


def _read_json(path: Path) -> dict[str, object]:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RepairError(f"{path.name} cannot be read: {exc}") from exc
    if not isinstance(document, dict):
        raise RepairError(f"{path.name} must hold a JSON object")
    return {str(key): item for key, item in document.items()}


def _require_fixed_policy(comparison: RepairComparison) -> None:
    policy = comparison.policy
    requirement = policy.requirement
    if (
        requirement.checked_pair != ("pin", "obstacle")
        or requirement.minimum_clearance_mm != verify.MINIMUM_CLEARANCE_MM
        or policy.angle_bounds_deg != ANGLE_RANGE_DEG
        or policy.offset_bounds_mm != OFFSET_RANGE_MM
    ):
        raise InvalidPlan("the fixed requirement or declared bounds were altered")
    allowed = {binding.binding_id: binding for binding in policy.allowed_bindings}
    binding = allowed.get(DEFAULT_BINDING_ID)
    if (
        binding is None
        or binding.parameter != DEFAULT_PARAMETER
        or binding.unit != "mm"
        or (binding.minimum, binding.maximum) != RADIUS_RANGE_MM
    ):
        raise InvalidPlan("the default editable binding was altered")
    if comparison.candidate.changed_bindings != (DEFAULT_BINDING_ID,):
        raise InvalidPlan("this comparison changes a binding the native repair does not support")
    original_radius = comparison.original.value_of(DEFAULT_BINDING_ID)
    if original_radius != 46.0:
        raise InvalidPlan("the original design is not the registered 46.0 mm revision")
    if comparison.original.template_id != "rotating_pin_v1":
        raise InvalidPlan("the comparison uses another trusted template")
    if comparison.original.template_version != "1.0":
        raise InvalidPlan("the comparison uses another template version")


def _validate_loaded(comparison: RepairComparison) -> None:
    _require_fixed_policy(comparison)
    validate_plan(comparison.plan, comparison.policy, comparison.source)
    if comparison.source.result.design_revision_id != comparison.original.revision_id:
        raise InvalidPlan("the source result belongs to another original revision")
    if comparison.source.result.policy_hash != comparison.policy.policy_hash():
        raise InvalidPlan("the source result belongs to another policy")
    try:
        expected = repair_policy.validate_candidate(
            comparison.proposal.candidate, comparison.policy, comparison.original
        )
    except repair_policy.RepairPolicyError as exc:
        raise InvalidPlan(f"the stored proposal no longer validates: {exc}") from exc
    if expected.revision.revision_id != comparison.candidate.revision.revision_id:
        raise InvalidPlan("the candidate revision differs from the validated proposal")
    if comparison.candidate.revision.policy_hash != comparison.policy.policy_hash():
        raise InvalidPlan("the candidate belongs to another policy")
    if comparison.source_case_comparison.candidate_result is None:
        raise InvalidPlan("the source-case comparison has no candidate result")
    candidate_result = comparison.source_case_comparison.candidate_result
    if candidate_result.design_revision_id != comparison.candidate.revision.revision_id:
        raise InvalidPlan("the source-case candidate result belongs to another design")
    if comparison.paired_validation.plan_hash != comparison.plan.plan_hash:
        raise InvalidPlan("the paired validation names another plan")
    for result in comparison.paired_validation.original.results:
        if (
            result.policy_hash != comparison.policy.policy_hash()
            or result.design_revision_id != comparison.original.revision_id
        ):
            raise InvalidPlan("an original paired result has the wrong identity")
    for result in comparison.paired_validation.candidate.results:
        if (
            result.policy_hash != comparison.policy.policy_hash()
            or result.design_revision_id != comparison.candidate.revision.revision_id
        ):
            raise InvalidPlan("a candidate paired result has the wrong identity")
    expected_pairs = min(
        len(comparison.paired_validation.original.results),
        len(comparison.paired_validation.candidate.results),
    )
    if len(comparison.paired_validation.pairs) != expected_pairs:
        raise InvalidPlan("the pair rows do not match the stored results")
    for result, design in _stored_results(comparison):
        if result.clearance.nominal_radius_mm != _design_radius(design):
            raise InvalidPlan(
                "a stored result was measured at a nominal radius that its design revision "
                "does not carry"
            )


def load_bundle(directory: str | Path) -> LoadedComparison:
    """Validate hashes, seals, plan, policy, revisions and cross-references before replay."""
    root = Path(directory)
    if not root.is_dir():
        raise RepairError(f"{root} is not a comparison bundle directory")
    paths = {name: root / name for name in (COMPARISON_FILE, PLAN_FILE, MANIFEST_FILE)}
    for name, path in paths.items():
        if not path.is_file():
            raise RepairError(f"{name} is missing from the comparison bundle")
    try:
        manifest = Manifest.model_validate(_read_json(paths[MANIFEST_FILE]))
        if set(manifest.files) != {COMPARISON_FILE, PLAN_FILE}:
            raise RepairError("manifest.json does not list exactly the comparison files")
        for name, digest in manifest.files.items():
            if file_sha256(paths[name]) != digest:
                raise RepairError(f"{name} does not match its manifest hash: tampered bundle")
        plan = ValidationPlan.model_validate(_read_json(paths[PLAN_FILE]))
        comparison = RepairComparison.model_validate(_read_json(paths[COMPARISON_FILE]))
    except ValidationError as exc:
        raise RepairError(f"invalid comparison bundle: {exc}") from exc
    if comparison.plan != plan:
        raise InvalidPlan("validation_cases.json differs from the comparison plan")
    _validate_loaded(comparison)
    return LoadedComparison(directory=root, manifest=manifest, comparison=comparison)


@dataclass(frozen=True)
class ReplayCheck:
    role: str
    case_id: str
    result_id: str
    stored_verdict: str
    replayed_verdict: str
    stored_distance_mm: float | None
    replayed_distance_mm: float | None
    verdict_match: bool
    numerical_match: bool
    result_id_match: bool

    @property
    def matched(self) -> bool:
        return self.verdict_match and self.numerical_match and self.result_id_match


@dataclass(frozen=True)
class ReplayComparison:
    bundle: LoadedComparison
    checks: tuple[ReplayCheck, ...]
    mismatches: tuple[str, ...]
    complete: bool
    original_results: int
    candidate_results: int

    @property
    def matched(self) -> bool:
        return not self.mismatches


def _check_replay(
    role: str,
    case_id: str,
    stored: RepairResult,
    replayed: RepairResult,
) -> ReplayCheck:
    stored_distance = stored.clearance.minimum_distance_mm
    replayed_distance = replayed.clearance.minimum_distance_mm
    numerical = (
        stored_distance is None
        and replayed_distance is None
        or stored_distance is not None
        and replayed_distance is not None
        and abs(stored_distance - replayed_distance) <= REPLAY_TOLERANCE_MM
    )
    return ReplayCheck(
        role=role,
        case_id=case_id,
        result_id=stored.result_id,
        stored_verdict=stored.clearance.requirement_verdict,
        replayed_verdict=replayed.clearance.requirement_verdict,
        stored_distance_mm=stored_distance,
        replayed_distance_mm=replayed_distance,
        verdict_match=stored.clearance.requirement_verdict
        == replayed.clearance.requirement_verdict,
        numerical_match=numerical,
        result_id_match=stored.result_id == replayed.result_id,
    )


def _design_radius(design: repair_policy.RepairRevision) -> float:
    radius = design.value_of(DEFAULT_BINDING_ID)
    if radius is None:
        raise InvalidPlan("a design revision carries no obstacle placement radius")
    return verify.validate_nominal_radius(radius)


def _stored_results(
    comparison: RepairComparison,
) -> list[tuple[RepairResult, repair_policy.RepairRevision]]:
    """Every stored result with the design revision it claims to measure."""
    original = comparison.original
    candidate = comparison.candidate.revision
    stored = [(comparison.source.result, original)]
    screening = comparison.source_case_comparison
    stored.append((screening.original_result, original))
    if screening.candidate_result is not None:
        stored.append((screening.candidate_result, candidate))
    stored += [(result, original) for result in comparison.paired_validation.original.results]
    stored += [(result, candidate) for result in comparison.paired_validation.candidate.results]
    for pair in comparison.paired_validation.pairs:
        if pair.original_result is not None:
            stored.append((pair.original_result, original))
        if pair.candidate_result is not None:
            stored.append((pair.candidate_result, candidate))
    return stored


def _replay_one(
    stored: RepairResult,
    *,
    comparison: RepairComparison,
    design: repair_policy.RepairRevision,
    measure: RepairMeasure | None,
) -> RepairResult:
    return evaluate_design(
        stored.scenario,
        _design_radius(design),
        policy=comparison.policy,
        design=design,
        comparison_case_id=stored.comparison_case_id,
        attempt_id=stored.attempt_id,
        measure=measure,
        settings=stored.clearance.settings,
        verifier=stored.verifier,
    )


def replay_bundle(
    directory: str | Path,
    measure: RepairMeasure | None = None,
) -> ReplayComparison:
    """Reconstruct both designs and re-measure every stored result, without a model."""
    bundle = load_bundle(directory)
    comparison = bundle.comparison
    checks: list[ReplayCheck] = []
    mismatches: list[str] = []
    original_results = 0
    candidate_results = 0

    def check(
        role: str,
        case_id: str,
        stored: RepairResult,
        design: repair_policy.RepairRevision,
    ) -> None:
        nonlocal original_results, candidate_results
        replayed = _replay_one(stored, comparison=comparison, design=design, measure=measure)
        result = _check_replay(role, case_id, stored, replayed)
        checks.append(result)
        if role == "original":
            original_results += 1
        else:
            candidate_results += 1
        if not result.matched:
            mismatches.append(
                f"{role} {case_id}: verdict {result.stored_verdict}/"
                f"{result.replayed_verdict}, distance {result.stored_distance_mm}/"
                f"{result.replayed_distance_mm}, result id match {result.result_id_match}"
            )

    check("original", "source", comparison.source.result, comparison.original)
    candidate_source = comparison.source_case_comparison.candidate_result
    if candidate_source is None:
        mismatches.append("source screening has no candidate result")
    else:
        check(
            "candidate",
            "source-screening",
            candidate_source,
            comparison.candidate.revision,
        )
    for pair in comparison.paired_validation.pairs:
        if pair.original_result is not None:
            check("original", pair.case_id, pair.original_result, comparison.original)
        if pair.candidate_result is not None:
            check(
                "candidate",
                pair.case_id,
                pair.candidate_result,
                comparison.candidate.revision,
            )
    complete = (
        comparison.paired_validation.execution == "completed"
        and comparison.paired_validation.original.attempted == PLAN_ATTEMPTS
        and comparison.paired_validation.candidate.attempted == PLAN_ATTEMPTS
        and len(comparison.paired_validation.pairs) == PLAN_ATTEMPTS
    )
    return ReplayComparison(
        bundle=bundle,
        checks=tuple(checks),
        mismatches=tuple(mismatches),
        complete=complete,
        original_results=original_results,
        candidate_results=candidate_results,
    )


def replay_document(replay: ReplayComparison) -> dict[str, object]:
    comparison = replay.bundle.comparison
    return {
        "replay": "match" if replay.matched else "mismatch",
        "matched": replay.matched,
        "complete": replay.complete,
        "model_required": False,
        "comparison_id": comparison.comparison_id,
        "plan_hash": comparison.plan.plan_hash,
        "original_results": replay.original_results,
        "candidate_results": replay.candidate_results,
        "checks": len(replay.checks),
        "mismatches": list(replay.mismatches),
        "source_case_fixed": comparison.source_case_fixed,
        "original_outcome": comparison.paired_validation.original.outcome,
        "candidate_outcome": comparison.paired_validation.candidate.outcome,
        "scope_statement": (SCOPE_STATEMENT if replay.complete else INCOMPLETE_SCOPE_STATEMENT),
    }


def apply_reviewed(
    ledger: repair_policy.RevisionLedger,
    campaign: RepairCampaign,
) -> repair_policy.RevisionLedger:
    """Apply the reviewed candidate after a completed comparison. The model cannot call this."""
    if campaign.candidate is None:
        raise NotReady("there is no reviewed candidate to apply")
    if campaign.paired_validation is None:
        raise NotReady("a completed paired comparison is required before apply")
    if campaign.paired_validation.execution != "completed":
        raise NotReady("a completed paired comparison is required before apply")
    if ledger.original.revision_id != campaign.original.revision_id:
        raise InvalidProposal("the ledger belongs to another original revision")
    return ledger.apply(campaign.candidate)


def undo_applied(
    ledger: repair_policy.RevisionLedger,
) -> repair_policy.RevisionLedger:
    """Restore the original as active, retaining the candidate history and evidence."""
    return ledger.undo()
