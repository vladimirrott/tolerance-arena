# SPDX-License-Identifier: EUPL-1.2
"""Immutable repair policy, design revision and candidate validation (issue 10).

Community spec 6.5 and the 2026-11-28 amendment allow one editable binding by default and at
most three declared bindings, each with its own inclusive range. The policy hash covers the
requirement, the motion and uncertainty bounds, the allowed bindings, the frozen validation
cases and the design note. The design-revision hash covers the geometry edit only, so the two
hashes move independently.

Frozen validation cases are hashed before any proposal exists. ``proposal_scope`` is the only
path to a proposal step and exposes the allowed bindings and ranges, never the frozen cases.
This module performs no AI call, geometry regeneration, comparison run or API route.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from tolerance_arena import hashing
from tolerance_arena.oracle import ANGLE_RANGE_DEG, OFFSET_RANGE_MM, RADIUS_RANGE_MM

SCHEMA_VERSION: Literal["1.0"] = "1.0"
MAX_ALLOWED_BINDINGS = 3
DEFAULT_BINDING_ID = "obstacle_placement_radius"
DEFAULT_PARAMETER = "obstacle_placement_radius_mm"
DEFAULT_DESIGN_NOTE = (
    "One editable binding: the nominal obstacle placement radius in [46.0, 47.0] mm. "
    "The manufacturing offset stays relative to the selected nominal radius."
)
DEFAULT_ORIGINAL_VALUES: dict[str, float] = {
    "obstacle_placement_radius": 46.0,
}

Finite = Annotated[float, Field(strict=True, allow_inf_nan=False)]
PositiveFinite = Annotated[float, Field(strict=True, allow_inf_nan=False, gt=0)]
NonEmptyStr = Annotated[str, Field(strict=True, min_length=1)]
Sha256 = Annotated[str, Field(strict=True, pattern=r"^[0-9a-f]{64}$")]


class RepairPolicyError(ValueError):
    """A repair policy, revision or candidate cannot be admitted."""


class InvalidPolicy(RepairPolicyError):
    """The policy or frozen validation set is malformed, infeasible or tampered."""


class InvalidCandidate(RepairPolicyError):
    """The candidate is stale, tampered, unsupported, out of range or no design change."""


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


class AllowedBinding(RepairModel):
    """One declared editable binding and its inclusive canonical range."""

    binding_id: NonEmptyStr
    parameter: NonEmptyStr
    unit: Literal["mm"] = "mm"
    minimum: Finite
    maximum: Finite

    @model_validator(mode="after")
    def _feasible_range(self) -> Self:
        if self.minimum > self.maximum:
            raise ValueError(
                f"binding {self.binding_id!r} has an infeasible range: "
                f"{self.minimum} > {self.maximum}"
            )
        return self

    def contains(self, value: float) -> bool:
        return self.minimum <= value <= self.maximum


class ClearanceRequirement(RepairModel):
    """The fixed clearance requirement the repair must preserve."""

    requirement_id: NonEmptyStr = "clearance"
    checked_pair: tuple[NonEmptyStr, NonEmptyStr] = ("pin", "obstacle")
    minimum_clearance_mm: PositiveFinite = 1.5
    statement: NonEmptyStr = "pin-obstacle gap >= 1.5 mm"


class ValidationCase(RepairModel):
    """One frozen validation case. The proposal step never receives it."""

    case_id: NonEmptyStr
    angle_deg: Finite
    offset_mm: Finite


class FrozenValidationSet(RepairModel):
    """The ordered validation cases and the canonical hash taken before a proposal."""

    schema_version: Literal["1.0"] = "1.0"
    cases: tuple[ValidationCase, ...]
    cases_sha256: Sha256 | Literal[""] = ""

    @model_validator(mode="after")
    def _seal(self) -> Self:
        if not self.cases:
            raise ValueError("at least one frozen validation case is required before a proposal")
        ids = [item.case_id for item in self.cases]
        if len(set(ids)) != len(ids):
            raise ValueError("frozen validation case ids must be unique")
        digest = self.content_hash()
        if self.cases_sha256 and self.cases_sha256 != digest:
            raise ValueError("cases_sha256 does not match the frozen validation cases")
        object.__setattr__(self, "cases_sha256", digest)
        return self

    def document(self) -> dict[str, object]:
        return {"schema_version": self.schema_version, "cases": self.cases}

    def content_hash(self) -> str:
        """A fresh canonical hash, so a ``model_copy`` tamper cannot hide."""
        return hashing.canonical_sha256(self.document())


def freeze_validation_cases(
    cases: Sequence[ValidationCase | Mapping[str, object]],
) -> FrozenValidationSet:
    """Freeze the cases and their canonical hash before any proposal exists."""
    converted: list[ValidationCase] = []
    for item in cases:
        if isinstance(item, ValidationCase):
            converted.append(item)
            continue
        if not isinstance(item, Mapping):
            raise InvalidPolicy(f"a validation case must be a mapping, got {item!r}")
        try:
            converted.append(ValidationCase.model_validate(dict(item)))
        except ValidationError as exc:
            raise InvalidPolicy(f"invalid frozen validation case: {exc}") from exc
    return FrozenValidationSet(cases=tuple(converted))


def _check_bounds(value: tuple[float, float], label: str) -> tuple[float, float]:
    low, high = value
    if low > high:
        raise ValueError(f"{label} are infeasible: {low} > {high}")
    return value


class RepairPolicy(RepairModel):
    """The fixed engineering policy a repair must preserve."""

    schema_version: Literal["1.0"] = SCHEMA_VERSION
    requirement: ClearanceRequirement = ClearanceRequirement()
    angle_bounds_deg: tuple[Finite, Finite] = ANGLE_RANGE_DEG
    offset_bounds_mm: tuple[Finite, Finite] = OFFSET_RANGE_MM
    allowed_bindings: tuple[AllowedBinding, ...]
    design_note: NonEmptyStr
    frozen_validation: FrozenValidationSet

    @model_validator(mode="after")
    def _admissible(self) -> Self:
        if not 1 <= len(self.allowed_bindings) <= MAX_ALLOWED_BINDINGS:
            raise ValueError(
                f"a repair policy declares one to {MAX_ALLOWED_BINDINGS} allowed bindings, "
                f"got {len(self.allowed_bindings)}"
            )
        ids = [binding.binding_id for binding in self.allowed_bindings]
        if len(set(ids)) != len(ids):
            raise ValueError("allowed binding ids must be unique")
        _check_bounds(self.angle_bounds_deg, "angle bounds")
        _check_bounds(self.offset_bounds_mm, "offset bounds")
        return self

    def policy_document(self) -> dict[str, object]:
        """The frozen engineering policy, without the current editable design values."""
        return {
            "schema_version": self.schema_version,
            "requirement": self.requirement,
            "angle_bounds_deg": self.angle_bounds_deg,
            "offset_bounds_mm": self.offset_bounds_mm,
            "allowed_bindings": self.allowed_bindings,
            "design_note": self.design_note,
            "frozen_validation": self.frozen_validation.document(),
        }

    def policy_hash(self) -> str:
        return hashing.canonical_sha256(self.policy_document())

    @property
    def policy_id(self) -> str:
        return f"pol-{self.policy_hash()}"


def default_allowed_bindings() -> tuple[AllowedBinding, ...]:
    """The section 6.5 default: one editable nominal obstacle placement radius."""
    return (
        AllowedBinding(
            binding_id=DEFAULT_BINDING_ID,
            parameter=DEFAULT_PARAMETER,
            unit="mm",
            minimum=RADIUS_RANGE_MM[0],
            maximum=RADIUS_RANGE_MM[1],
        ),
    )


def default_policy(
    *,
    frozen_validation: FrozenValidationSet,
    requirement: ClearanceRequirement | None = None,
    allowed_bindings: Sequence[AllowedBinding] | None = None,
    design_note: str = DEFAULT_DESIGN_NOTE,
    angle_bounds_deg: tuple[float, float] = ANGLE_RANGE_DEG,
    offset_bounds_mm: tuple[float, float] = OFFSET_RANGE_MM,
) -> RepairPolicy:
    """The default single-binding policy, or a policy with explicitly declared bindings."""
    return RepairPolicy(
        requirement=requirement if requirement is not None else ClearanceRequirement(),
        angle_bounds_deg=angle_bounds_deg,
        offset_bounds_mm=offset_bounds_mm,
        allowed_bindings=(
            tuple(allowed_bindings) if allowed_bindings is not None else default_allowed_bindings()
        ),
        design_note=design_note,
        frozen_validation=frozen_validation,
    )


class ParameterValue(RepairModel):
    """One nominal design value in a design revision."""

    binding_id: NonEmptyStr
    value_mm: Finite


class RepairRevision(RepairModel):
    """One immutable design revision. Its hash covers the geometry edit only."""

    schema_version: Literal["1.0"] = SCHEMA_VERSION
    template_id: NonEmptyStr = "rotating_pin_v1"
    template_version: NonEmptyStr = "1.0"
    policy_hash: NonEmptyStr
    parameters: tuple[ParameterValue, ...]
    regeneration: NonEmptyStr = "trusted_template:rotating_pin_v1@1.0"
    parent_revision_id: NonEmptyStr | None = None

    @model_validator(mode="after")
    def _unique_parameters(self) -> Self:
        if not self.parameters:
            raise ValueError("a design revision needs at least one nominal parameter value")
        ids = [item.binding_id for item in self.parameters]
        if len(set(ids)) != len(ids):
            raise ValueError("design revision parameter binding ids must be unique")
        return self

    def geometry_document(self) -> dict[str, object]:
        """The geometry identity only: no policy hash, parent, revision id or evidence."""
        return {
            "template_id": self.template_id,
            "template_version": self.template_version,
            "parameters": self.parameters,
            "regeneration": self.regeneration,
        }

    def design_revision_hash(self) -> str:
        return hashing.canonical_sha256(self.geometry_document())

    @property
    def revision_id(self) -> str:
        return f"rev-{self.design_revision_hash()}"

    def value_of(self, binding_id: str) -> float | None:
        for item in self.parameters:
            if item.binding_id == binding_id:
                return item.value_mm
        return None


def _finite_value(value: object, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise InvalidPolicy(f"{label} must be a finite number, got {value!r}")
    return float(value)


def original_revision(
    policy: RepairPolicy,
    *,
    values: Mapping[str, object] | None = None,
) -> RepairRevision:
    """The original revision for ``policy``.

    The default binding starts at 46.0 mm. Any other declared binding needs an explicit value.
    A value outside its declared range is an infeasible range and is refused, never clipped.
    """
    if not isinstance(policy, RepairPolicy):
        raise InvalidPolicy(f"policy must be a RepairPolicy, got {type(policy).__name__}")
    supplied = dict(values or {})
    declared = {binding.binding_id for binding in policy.allowed_bindings}
    unknown = sorted(set(supplied) - declared)
    if unknown:
        raise InvalidPolicy(f"original values name undeclared binding(s): {unknown}")
    parameters: list[ParameterValue] = []
    for binding in policy.allowed_bindings:
        raw = supplied.get(binding.binding_id, DEFAULT_ORIGINAL_VALUES.get(binding.binding_id))
        if raw is None:
            raise InvalidPolicy(f"binding {binding.binding_id!r} needs an explicit original value")
        value = _finite_value(raw, f"original value for {binding.binding_id!r}")
        if not binding.contains(value):
            raise InvalidPolicy(
                f"infeasible_range: original value {value} for {binding.binding_id!r} is "
                f"outside [{binding.minimum}, {binding.maximum}]"
            )
        parameters.append(ParameterValue(binding_id=binding.binding_id, value_mm=value))
    return RepairRevision(
        policy_hash=policy.policy_hash(),
        parameters=tuple(parameters),
    )


class BindingChange(RepairModel):
    """One requested nominal value for a declared binding."""

    binding_id: NonEmptyStr
    new_nominal_value_mm: Finite


class RepairCandidate(RepairModel):
    """A typed proposal. It has no authority until ``validate_candidate`` admits it."""

    schema_version: Literal["1.0"] = SCHEMA_VERSION
    source_counterexample_id: NonEmptyStr
    base_design_revision_id: NonEmptyStr
    policy_hash: Sha256
    changes: tuple[BindingChange, ...]
    rationale: NonEmptyStr
    evidence_ids: tuple[NonEmptyStr, ...] = ()

    @model_validator(mode="after")
    def _bounded_changes(self) -> Self:
        if not 1 <= len(self.changes) <= MAX_ALLOWED_BINDINGS:
            raise ValueError(
                f"a candidate changes one to {MAX_ALLOWED_BINDINGS} bindings, "
                f"got {len(self.changes)}"
            )
        ids = [change.binding_id for change in self.changes]
        if len(set(ids)) != len(ids):
            raise ValueError("a candidate may name a binding only once")
        return self


class ValidatedCandidate(RepairModel):
    """A candidate admitted against one policy and one original revision."""

    candidate: RepairCandidate
    revision: RepairRevision
    policy_hash: Sha256
    design_revision_hash: Sha256
    changed_bindings: tuple[NonEmptyStr, ...]

    @model_validator(mode="after")
    def _coherent(self) -> Self:
        if not self.changed_bindings:
            raise ValueError("a validated candidate changes at least one binding")
        if self.revision.policy_hash != self.policy_hash:
            raise ValueError("the candidate revision is bound to another policy")
        if self.revision.design_revision_hash() != self.design_revision_hash:
            raise ValueError("the candidate revision hash does not match its geometry")
        return self


def validate_candidate(
    candidate: RepairCandidate,
    policy: RepairPolicy,
    original: RepairRevision,
) -> ValidatedCandidate:
    """Admit ``candidate`` against ``policy`` and ``original``, or raise ``InvalidCandidate``.

    The candidate keeps the policy hash and the original revision. Only declared bindings may
    change, each new value must be finite, inside its declared range and different from the
    original. Nothing is clipped or coerced.
    """
    if not isinstance(candidate, RepairCandidate):
        raise InvalidCandidate(
            f"candidate must be a RepairCandidate, got {type(candidate).__name__}"
        )
    if not isinstance(policy, RepairPolicy):
        raise InvalidCandidate(f"policy must be a RepairPolicy, got {type(policy).__name__}")
    if not isinstance(original, RepairRevision):
        raise InvalidCandidate(f"original must be a RepairRevision, got {type(original).__name__}")
    if candidate.policy_hash != policy.policy_hash():
        raise InvalidCandidate(
            "policy_hash_mismatch: the candidate was made for a different fixed policy"
        )
    if original.policy_hash != policy.policy_hash():
        raise InvalidCandidate(
            "stale_original_policy: the original revision belongs to a different policy"
        )
    if candidate.base_design_revision_id != original.revision_id:
        raise InvalidCandidate(
            "stale_base_revision: the candidate was based on a different design revision"
        )

    allowed = {binding.binding_id: binding for binding in policy.allowed_bindings}
    values = {item.binding_id: item.value_mm for item in original.parameters}
    changed: list[str] = []
    for item in candidate.changes:
        binding = allowed.get(item.binding_id)
        if binding is None:
            raise InvalidCandidate(
                f"unsupported_binding: {item.binding_id!r} is not declared by this policy"
            )
        current = original.value_of(item.binding_id)
        if current is None:
            raise InvalidCandidate(
                f"unsupported_binding: the original revision has no value for {item.binding_id!r}"
            )
        if item.new_nominal_value_mm == current:
            raise InvalidCandidate(f"no_design_change: {item.binding_id!r} is already {current}")
        if not binding.contains(item.new_nominal_value_mm):
            raise InvalidCandidate(
                f"out_of_range: {item.binding_id!r} value {item.new_nominal_value_mm} is "
                f"outside [{binding.minimum}, {binding.maximum}]"
            )
        values[item.binding_id] = item.new_nominal_value_mm
        changed.append(item.binding_id)

    parameters = tuple(
        ParameterValue(binding_id=item.binding_id, value_mm=values[item.binding_id])
        for item in original.parameters
    )
    revision = RepairRevision(
        template_id=original.template_id,
        template_version=original.template_version,
        policy_hash=policy.policy_hash(),
        parameters=parameters,
        regeneration=original.regeneration,
        parent_revision_id=original.revision_id,
    )
    return ValidatedCandidate(
        candidate=candidate,
        revision=revision,
        policy_hash=policy.policy_hash(),
        design_revision_hash=revision.design_revision_hash(),
        changed_bindings=tuple(changed),
    )


class ProposalScope(RepairModel):
    """The only view a proposal step receives: declared bindings and ranges.

    It has no frozen-case, requirement, bound or design-note field, so a proposal cannot read
    the held-out validation data through it.
    """

    allowed_bindings: tuple[AllowedBinding, ...]


def proposal_scope(policy: RepairPolicy) -> ProposalScope:
    """Project ``policy`` to the allowed bindings and ranges, or refuse.

    This is the explicit function boundary between the frozen policy and the proposal step.
    The frozen validation set must exist and match its stored hash before a scope is returned.
    """
    if not isinstance(policy, RepairPolicy):
        raise InvalidPolicy(f"policy must be a RepairPolicy, got {type(policy).__name__}")
    frozen = policy.frozen_validation
    if not frozen.cases or frozen.cases_sha256 != frozen.content_hash():
        raise InvalidPolicy("the frozen validation set is missing or does not match its hash")
    return ProposalScope(
        allowed_bindings=tuple(
            AllowedBinding(
                binding_id=binding.binding_id,
                parameter=binding.parameter,
                unit=binding.unit,
                minimum=binding.minimum,
                maximum=binding.maximum,
            )
            for binding in policy.allowed_bindings
        )
    )


class FileDigest(RepairModel):
    """One original file and its SHA-256, kept so a repair cannot rewrite history."""

    name: NonEmptyStr
    sha256: Sha256


class EvidenceArtifact(RepairModel):
    """One stored evidence artifact and its SHA-256."""

    name: NonEmptyStr
    sha256: Sha256
    result_id: NonEmptyStr | None = None


class RevisionLedger(RepairModel):
    """The original revision, candidate history and the active revision.

    Applying a candidate changes only the active reference. The original revision, the original
    file digests and the evidence are immutable, and ``undo`` restores the original as active.
    """

    policy: RepairPolicy
    original: RepairRevision
    original_files: tuple[FileDigest, ...] = ()
    evidence: tuple[EvidenceArtifact, ...] = ()
    candidates: tuple[RepairRevision, ...] = ()
    active_revision_id: NonEmptyStr | Literal[""] = ""

    @model_validator(mode="after")
    def _coherent(self) -> Self:
        if self.original.policy_hash != self.policy.policy_hash():
            raise ValueError("the original revision belongs to a different policy")
        revision_ids = [self.original.revision_id]
        for candidate_revision in self.candidates:
            if candidate_revision.policy_hash != self.policy.policy_hash():
                raise ValueError("a stored candidate belongs to a different policy")
            revision_ids.append(candidate_revision.revision_id)
        if len(set(revision_ids)) != len(revision_ids):
            raise ValueError("stored revision ids must be unique")
        if not self.active_revision_id:
            object.__setattr__(self, "active_revision_id", self.original.revision_id)
        elif self.active_revision_id not in revision_ids:
            raise ValueError("the active revision is not in this ledger")
        return self

    def apply(self, validated: ValidatedCandidate) -> RevisionLedger:
        """Make ``validated`` active and keep it in history, or refuse."""
        if not isinstance(validated, ValidatedCandidate):
            raise InvalidCandidate(
                f"validated must be a ValidatedCandidate, got {type(validated).__name__}"
            )
        if validated.policy_hash != self.policy.policy_hash():
            raise InvalidCandidate(
                "policy_hash_mismatch: the candidate was validated for a different policy"
            )
        if validated.revision.policy_hash != self.policy.policy_hash():
            raise InvalidCandidate(
                "policy_hash_mismatch: the candidate revision belongs to a different policy"
            )
        if validated.revision.parent_revision_id != self.original.revision_id:
            raise InvalidCandidate(
                "stale_base_revision: the candidate was not based on this original revision"
            )
        if validated.revision.revision_id == self.original.revision_id:
            raise InvalidCandidate("no_design_change: the candidate is the original revision")
        known = {item.revision_id for item in self.candidates}
        candidates = self.candidates
        if validated.revision.revision_id not in known:
            candidates = (*candidates, validated.revision)
        return RevisionLedger(
            policy=self.policy,
            original=self.original,
            original_files=self.original_files,
            evidence=self.evidence,
            candidates=candidates,
            active_revision_id=validated.revision.revision_id,
        )

    def undo(self) -> RevisionLedger:
        """Restore the original revision as active. Stored history is retained."""
        return RevisionLedger(
            policy=self.policy,
            original=self.original,
            original_files=self.original_files,
            evidence=self.evidence,
            candidates=self.candidates,
            active_revision_id=self.original.revision_id,
        )
