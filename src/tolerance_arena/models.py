# SPDX-License-Identifier: EUPL-1.2
"""Versioned domain models for the typed verifier and evidence contract (issue 7).

Geometry relation, clearance verdict, execution state and campaign conclusion are separate types.
Models are frozen, parse YAML through ``safe_load`` and JSON through the same safe loader, reject
unknown fields and non-finite numbers, and hash canonically. The only supported geometry source in
M1 is the registered ``rotating_pin_v1`` trusted template; motion, search and STEP import are later
issues.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from tolerance_arena import hashing
from tolerance_arena.kernel_types import Point
from tolerance_arena.oracle import ANGLE_RANGE_DEG, OFFSET_RANGE_MM, RADIUS_RANGE_MM
from tolerance_arena.units import UnitError, canonical_unit, parse_quantity

SCHEMA_VERSION = "1.0"
TEMPLATE_ID = "rotating_pin_v1"
TEMPLATE_VERSION = "1.0"
FIXTURE_PROJECT_ID = "rotating-pin-demo"
EDITABLE_BINDING_ID = "obstacle_placement_radius"
EDITABLE_PARAMETER = "obstacle_placement_radius_mm"
PAIR_SCOPE_STATEMENT = (
    "Checked the pair pin/obstacle at this one pose only. Nothing else was checked: "
    "no other pairs, poses, offsets or assemblies."
)
GRID_SCOPE_PREFIX = "Sampled grid only"
MAX_SPEC_BYTES = 1_000_000

Verdict = Literal["satisfied", "violated", "indeterminate"]
Relation = Literal["separated", "touching", "overlapping", "unknown"]
ExecutionState = Literal[
    "queued", "running", "completed", "failed", "cancelled", "interrupted", "timed_out"
]
Conclusion = Literal["failure_found", "no_failure_found", "inconclusive"]
KernelStatus = Literal[
    "completed", "kernel_query_failed", "fixture_check_failed", "implausible_distance", "not_run"
]
ReasonCode = Literal[
    "kernel_query_failed",
    "fixture_check_failed",
    "native_reference_mismatch",
    "implausible_distance",
    "clearance_below_minimum",
    "within_ambiguity_band",
    "relation_unclassified",
]
SchemaVersion = Literal["1.0"]

Finite = Annotated[float, Field(strict=True, allow_inf_nan=False)]
PositiveFinite = Annotated[float, Field(strict=True, gt=0, allow_inf_nan=False)]
NonNegativeFinite = Annotated[float, Field(strict=True, ge=0, allow_inf_nan=False)]
StrictInt = Annotated[int, Field(strict=True)]
PositiveInt = Annotated[int, Field(strict=True, gt=0)]


class SpecError(ValueError):
    """Base class for a specification or scenario that cannot be admitted."""


class InvalidSpec(SpecError):
    """The document is malformed, inconsistent, stale or outside the fixture domain."""


class UnsupportedSpec(SpecError):
    """The document is well formed but this milestone does not implement it."""


class DomainModel(BaseModel):
    """Frozen, closed model. Numeric fields are strict: booleans and strings never coerce."""

    model_config = ConfigDict(frozen=True, extra="forbid", revalidate_instances="always")


def _mapping(value: object, label: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        raise InvalidSpec(f"{label} must be a mapping, got {type(value).__name__}")
    for key in value:
        if not isinstance(key, str):
            raise InvalidSpec(f"{label} has a non-string key {key!r}")
    return value


def _sequence(value: object, label: str) -> Sequence[object]:
    if isinstance(value, (str, bytes, bytearray)) or not isinstance(value, Sequence):
        raise InvalidSpec(f"{label} must be a list, got {value!r}")
    return value


def _quantity(value: object, dimension: Literal["length", "angle"], label: str) -> float:
    try:
        return parse_quantity(value, dimension)
    except UnitError as exc:
        raise InvalidSpec(f"{label}: {exc}") from exc


def _unit(value: object, dimension: Literal["length", "angle"], label: str) -> str:
    try:
        return canonical_unit(value, dimension)
    except UnitError as exc:
        raise InvalidSpec(f"{label}: {exc}") from exc


def _sorted_models(items: Sequence[object], key: str) -> tuple[object, ...]:
    return tuple(
        sorted(
            items,
            key=lambda item: str(item.get(key)) if isinstance(item, Mapping) else "",
        )
    )


class Units(DomainModel):
    length: str = "mm"
    input_angle: str = "deg"

    @model_validator(mode="before")
    @classmethod
    def _normalize(cls, data: object) -> object:
        if not isinstance(data, Mapping):
            return data
        out = dict(data)
        if "length" in out:
            if _unit(out["length"], "length", "units.length") != "mm":
                raise InvalidSpec("units.length must be mm: M1 normalises to millimetres")
            out["length"] = "mm"
        if "input_angle" in out:
            if _unit(out["input_angle"], "angle", "units.input_angle") != "deg":
                raise InvalidSpec("units.input_angle must be deg: M1 normalises to degrees")
            out["input_angle"] = "deg"
        return out


class GeometryParameters(DomainModel):
    pin_orbit_radius_mm: PositiveFinite
    pin_radius_mm: PositiveFinite
    obstacle_radius_mm: PositiveFinite
    cylinder_height_mm: PositiveFinite
    obstacle_placement_radius_mm: PositiveFinite
    obstacle_placement_angle_deg: Finite

    @model_validator(mode="before")
    @classmethod
    def _normalize(cls, data: object) -> object:
        if not isinstance(data, Mapping):
            return data
        out: dict[str, object] = {}
        for name, value in data.items():
            if not isinstance(name, str):
                raise InvalidSpec(f"parameter name {name!r} is not text")
            if name.endswith("_mm"):
                out[name] = _quantity(value, "length", f"parameters.{name}")
            elif name.endswith("_deg"):
                out[name] = _quantity(value, "angle", f"parameters.{name}")
            else:
                raise InvalidSpec(f"parameter {name!r} has no supported unit suffix")
        return out


@dataclass(frozen=True)
class RegisteredTemplate:
    template_id: str
    version: str
    parameters: GeometryParameters
    immutable_parameters: tuple[str, ...]
    design_bounds_mm: tuple[float, float]
    uncertainty_bounds_mm: tuple[float, float]


FIXTURE_PARAMETERS: dict[str, float] = {
    "pin_orbit_radius_mm": 40.0,
    "pin_radius_mm": 2.0,
    "obstacle_radius_mm": 2.0,
    "cylinder_height_mm": 8.0,
    "obstacle_placement_radius_mm": 46.0,
    "obstacle_placement_angle_deg": 45.0,
}
IMMUTABLE_PARAMETERS = (
    "pin_orbit_radius_mm",
    "pin_radius_mm",
    "obstacle_radius_mm",
    "cylinder_height_mm",
    "obstacle_placement_angle_deg",
)
_FIXTURE_TEMPLATE = RegisteredTemplate(
    template_id=TEMPLATE_ID,
    version=TEMPLATE_VERSION,
    parameters=GeometryParameters(**FIXTURE_PARAMETERS),
    immutable_parameters=IMMUTABLE_PARAMETERS,
    design_bounds_mm=(RADIUS_RANGE_MM[0], RADIUS_RANGE_MM[1]),
    uncertainty_bounds_mm=(OFFSET_RANGE_MM[0], OFFSET_RANGE_MM[1]),
)


def registered_template(template_id: object, version: object = None) -> RegisteredTemplate:
    """The registered template, or a refusal for an unknown or stale template."""
    if template_id != TEMPLATE_ID:
        raise InvalidSpec(f"unsupported geometry template {template_id!r}")
    if version is not None and version != TEMPLATE_VERSION:
        raise InvalidSpec(
            f"stale template version {version!r}: this build registers {TEMPLATE_VERSION!r}"
        )
    return _FIXTURE_TEMPLATE


class Geometry(DomainModel):
    source: Literal["trusted_template"]
    template_id: str
    template_version: str | None = None
    parameters: GeometryParameters

    @model_validator(mode="after")
    def _matches_the_registered_template(self) -> Geometry:
        registered_template(self.template_id, self.template_version)
        return self


class Binding(DomainModel):
    id: str = Field(min_length=1)
    kind: Literal["template_parameter"]
    parameter: str
    unit: str

    @model_validator(mode="before")
    @classmethod
    def _normalize(cls, data: object) -> object:
        if not isinstance(data, Mapping):
            return data
        out = dict(data)
        if "unit" in out:
            raw = out["unit"]
            try:
                out["unit"] = _unit(raw, "length", "binding unit")
            except InvalidSpec:
                out["unit"] = _unit(raw, "angle", "binding unit")
        return out


class Frame(DomainModel):
    origin_mm: tuple[Finite, Finite, Finite]
    orientation_quaternion_xyzw: tuple[Finite, Finite, Finite, Finite]

    @model_validator(mode="before")
    @classmethod
    def _normalize(cls, data: object) -> object:
        if not isinstance(data, Mapping):
            return data
        out = dict(data)
        if "origin_mm" in out:
            values = _sequence(out["origin_mm"], "origin_mm")
            if len(values) != 3:
                raise InvalidSpec("origin_mm needs three coordinates")
            out["origin_mm"] = tuple(_quantity(v, "length", "origin_mm") for v in values)
        return out

    @field_validator("orientation_quaternion_xyzw")
    @classmethod
    def _unit_quaternion(cls, value: tuple[float, ...]) -> tuple[float, ...]:
        norm = math.sqrt(sum(component * component for component in value))
        if not math.isclose(norm, 1.0, rel_tol=0.0, abs_tol=1e-9):
            raise ValueError(f"orientation_quaternion_xyzw must be a unit quaternion, norm {norm}")
        return value


class Joint(DomainModel):
    id: str = Field(min_length=1)
    type: Literal["fixed", "revolute"]
    parent: str
    child: str
    parent_frame: Frame
    child_frame: Frame
    axis: tuple[Finite, Finite, Finite]
    limits_deg: tuple[Finite, Finite]

    @model_validator(mode="before")
    @classmethod
    def _normalize(cls, data: object) -> object:
        if not isinstance(data, Mapping):
            return data
        out = dict(data)
        if "limits_deg" in out:
            values = _sequence(out["limits_deg"], "limits_deg")
            if len(values) != 2:
                raise InvalidSpec("limits_deg needs a lower and an upper bound")
            out["limits_deg"] = tuple(_quantity(v, "angle", "limits_deg") for v in values)
        return out

    @field_validator("axis")
    @classmethod
    def _unit_axis(cls, value: tuple[float, ...]) -> tuple[float, ...]:
        norm = math.sqrt(sum(component * component for component in value))
        if not math.isclose(norm, 1.0, rel_tol=0.0, abs_tol=1e-9):
            raise ValueError(f"axis must be a unit vector, norm {norm}")
        return value

    @field_validator("limits_deg")
    @classmethod
    def _ordered_limits(cls, value: tuple[float, float]) -> tuple[float, float]:
        low, high = value
        if not low <= high:
            raise ValueError(f"limits_deg are reversed: {low} > {high}")
        if low < ANGLE_RANGE_DEG[0] or high > ANGLE_RANGE_DEG[1]:
            raise ValueError(f"limits_deg {value} lie outside the fixture limits {ANGLE_RANGE_DEG}")
        return value


class Uncertainty(DomainModel):
    id: str = Field(min_length=1)
    target: str
    kind: Literal["bounded_offset"]
    bounds: tuple[Finite, Finite]

    @model_validator(mode="before")
    @classmethod
    def _normalize(cls, data: object) -> object:
        if not isinstance(data, Mapping):
            return data
        out = dict(data)
        if "bounds" in out:
            values = _sequence(out["bounds"], "bounds")
            if len(values) != 2:
                raise InvalidSpec("bounds need a lower and an upper value")
            out["bounds"] = tuple(_quantity(v, "length", "bounds") for v in values)
        return out

    @field_validator("bounds")
    @classmethod
    def _ordered_bounds(cls, value: tuple[float, float]) -> tuple[float, float]:
        if not value[0] <= value[1]:
            raise ValueError(f"bounds are reversed: {value[0]} > {value[1]}")
        return value


class Requirement(DomainModel):
    id: str = Field(min_length=1)
    type: Literal["minimum_clearance"]
    occurrences: tuple[str, str]
    minimum_mm: PositiveFinite

    @model_validator(mode="before")
    @classmethod
    def _normalize(cls, data: object) -> object:
        if not isinstance(data, Mapping):
            return data
        out = dict(data)
        if "minimum_mm" in out:
            out["minimum_mm"] = _quantity(out["minimum_mm"], "length", "minimum_mm")
        return out

    @field_validator("occurrences")
    @classmethod
    def _one_checkable_pair(cls, value: tuple[str, str]) -> tuple[str, str]:
        if len(value) != 2 or value[0] == value[1]:
            raise ValueError("occurrences must name two distinct occurrences")
        if any(name not in {"pin", "obstacle"} for name in value):
            raise ValueError(f"occurrences {value} are outside the checked pair pin/obstacle")
        return value


class AllowedContact(DomainModel):
    occurrences: tuple[str, str]
    region_id: str


class EditableParameter(DomainModel):
    target: str
    bounds: tuple[Finite, Finite]

    @model_validator(mode="before")
    @classmethod
    def _normalize(cls, data: object) -> object:
        if not isinstance(data, Mapping):
            return data
        out = dict(data)
        if "bounds" in out:
            values = _sequence(out["bounds"], "design bounds")
            if len(values) != 2:
                raise InvalidSpec("design bounds need a lower and an upper value")
            out["bounds"] = tuple(_quantity(v, "length", "design bounds") for v in values)
        return out

    @field_validator("bounds")
    @classmethod
    def _ordered_bounds(cls, value: tuple[float, float]) -> tuple[float, float]:
        if not value[0] <= value[1]:
            raise ValueError(f"design bounds are reversed: {value[0]} > {value[1]}")
        return value


class DesignSpace(DomainModel):
    editable_parameters: tuple[EditableParameter, ...]
    immutable_parameters: tuple[str, ...]


class SearchConfig(DomainModel):
    """Parsed but not executed: search belongs to a later issue."""

    strategy: Literal["differential_evolution", "grid", "random"]
    seed: StrictInt
    max_evaluations: PositiveInt
    max_wall_time_s: PositiveFinite


class MechanismSpec(DomainModel):
    schema_version: SchemaVersion
    project_id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{0,63}$")
    units: Units
    geometry: Geometry
    bindings: tuple[Binding, ...]
    joints: tuple[Joint, ...]
    uncertainties: tuple[Uncertainty, ...]
    requirements: tuple[Requirement, ...]
    allowed_contacts: tuple[AllowedContact, ...] = ()
    design_space: DesignSpace | None = None
    search: SearchConfig | None = None

    @model_validator(mode="before")
    @classmethod
    def _normalize(cls, data: object) -> object:
        if not isinstance(data, Mapping):
            return data
        out = dict(data)
        bindings = out.get("bindings")
        if isinstance(bindings, Mapping):
            converted = []
            for binding_id, body in bindings.items():
                if not isinstance(binding_id, str) or not isinstance(body, Mapping):
                    raise InvalidSpec("bindings must map an id to a binding object")
                converted.append({"id": binding_id, **dict(body)})
            out["bindings"] = _sorted_models(converted, "id")
        for field in ("uncertainties", "requirements"):
            value = out.get(field)
            if isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
                out[field] = _sorted_models(value, "id")
        design_space = out.get("design_space")
        if isinstance(design_space, Mapping):
            editable = design_space.get("editable_parameters")
            if isinstance(editable, Sequence) and not isinstance(editable, (str, bytes)):
                out["design_space"] = {
                    **dict(design_space),
                    "editable_parameters": _sorted_models(editable, "target"),
                }
        return out

    @model_validator(mode="after")
    def _references_resolve(self) -> MechanismSpec:
        template = registered_template(self.geometry.template_id, self.geometry.template_version)
        parameter_names = set(self.geometry.parameters.model_dump())
        bindings: dict[str, Binding] = {}
        for binding in self.bindings:
            if binding.id in bindings:
                raise ValueError(f"duplicate binding id {binding.id!r}")
            bindings[binding.id] = binding
            if binding.parameter not in parameter_names:
                raise ValueError(
                    f"binding {binding.id!r} names missing parameter {binding.parameter!r}: "
                    "stale binding"
                )
            expected_unit = "mm" if binding.parameter.endswith("_mm") else "deg"
            if binding.unit != expected_unit:
                raise ValueError(
                    f"binding {binding.id!r} unit {binding.unit!r} does not match "
                    f"{binding.parameter!r} ({expected_unit})"
                )
        if not self.joints:
            raise ValueError("at least one joint is required")
        if (
            len(self.joints) != 1
            or self.joints[0].id != "arm_hinge"
            or self.joints[0].type != "revolute"
            or self.joints[0].parent != "base"
            or self.joints[0].child != "pin"
        ):
            raise ValueError("unsupported joint set: M1 supports only the arm_hinge revolute joint")
        if not self.uncertainties:
            raise ValueError("at least one uncertainty is required")
        for uncertainty in self.uncertainties:
            target = bindings.get(uncertainty.target)
            if target is None:
                raise ValueError(
                    f"uncertainty {uncertainty.id!r} target {uncertainty.target!r} is not a binding"
                )
            if target.parameter != EDITABLE_PARAMETER:
                raise ValueError(
                    f"uncertainty {uncertainty.id!r} target {uncertainty.target!r} is unsupported"
                )
            low, high = template.uncertainty_bounds_mm
            if uncertainty.bounds[0] < low or uncertainty.bounds[1] > high:
                raise ValueError(
                    f"uncertainty {uncertainty.id!r} bounds {uncertainty.bounds} leave the "
                    f"fixture domain [{low}, {high}]"
                )
        if not self.requirements:
            raise ValueError("at least one requirement is required")
        requirement_ids = [requirement.id for requirement in self.requirements]
        if len(set(requirement_ids)) != len(requirement_ids):
            raise ValueError("requirement ids must be unique")
        if self.design_space is None:
            raise ValueError("design_space is required")
        editable_parameters: set[str] = set()
        for editable in self.design_space.editable_parameters:
            target = bindings.get(editable.target)
            if target is None:
                raise ValueError(f"editable target {editable.target!r} is not a binding")
            if target.parameter != EDITABLE_PARAMETER:
                raise ValueError(f"editable target {editable.target!r} is unsupported")
            low, high = template.design_bounds_mm
            if editable.bounds[0] < low or editable.bounds[1] > high:
                raise ValueError(
                    f"editable target {editable.target!r} bounds {editable.bounds} leave "
                    f"the registered design interval [{low}, {high}]"
                )
            editable_parameters.add(target.parameter)
        immutable = set(self.design_space.immutable_parameters)
        if immutable != set(template.immutable_parameters):
            raise ValueError(
                f"immutable parameters do not match the registered template: {sorted(immutable)}"
            )
        for contact in self.allowed_contacts:
            raise ValueError(
                f"allowed contact region_id {contact.region_id!r} is unresolved: "
                "M1 has no reviewed contact regions"
            )
        return self

    def policy_document(self) -> dict[str, object]:
        """The frozen engineering policy, without the current editable design value."""
        immutable = {name: getattr(self.geometry.parameters, name) for name in IMMUTABLE_PARAMETERS}
        return {
            "schema_version": self.schema_version,
            "project_id": self.project_id,
            "units": self.units,
            "template": {
                "id": self.geometry.template_id,
                "version": self.geometry.template_version or TEMPLATE_VERSION,
            },
            "bindings": self.bindings,
            "joints": self.joints,
            "uncertainties": self.uncertainties,
            "requirements": self.requirements,
            "allowed_contacts": self.allowed_contacts,
            "design_space": self.design_space,
            "immutable_parameters": immutable,
            "numerical_settings": NumericalSettings(),
        }

    def policy_hash(self) -> str:
        return hashing.canonical_sha256(self.policy_document())


class DesignRevision(DomainModel):
    schema_version: SchemaVersion = "1.0"
    revision_id: str = ""
    parent_revision_id: str | None = None
    template_id: str
    template_version: str
    parameters: GeometryParameters
    regeneration: str
    geometry_hash: str = ""

    @model_validator(mode="after")
    def _seal(self) -> DesignRevision:
        digest = hashing.canonical_sha256(self.model_dump(exclude={"revision_id", "geometry_hash"}))
        if self.geometry_hash and self.geometry_hash != digest:
            raise ValueError("geometry_hash does not match the design content")
        if self.revision_id and self.revision_id != f"rev-{digest}":
            raise ValueError("revision_id does not match the design content")
        object.__setattr__(self, "geometry_hash", digest)
        object.__setattr__(self, "revision_id", f"rev-{digest}")
        return self

    @classmethod
    def from_spec(cls, spec: MechanismSpec) -> DesignRevision:
        template = registered_template(spec.geometry.template_id, spec.geometry.template_version)
        return cls(
            template_id=template.template_id,
            template_version=template.version,
            parameters=spec.geometry.parameters,
            regeneration=f"trusted_template:{template.template_id}@{template.version}",
        )


class JointPosition(DomainModel):
    id: str
    angle_deg: Finite


class Deviation(DomainModel):
    id: str
    offset_mm: Finite


class Scenario(DomainModel):
    schema_version: SchemaVersion = "1.0"
    scenario_id: str = ""
    policy_hash: str
    design_hash: str
    joint_positions_deg: tuple[JointPosition, ...]
    deviations_mm: tuple[Deviation, ...]
    angle_deg: Finite
    offset_mm: Finite
    validity: Literal["valid"] = "valid"

    @model_validator(mode="after")
    def _seal(self) -> Scenario:
        digest = hashing.canonical_sha256(self.model_dump(exclude={"scenario_id"}))
        expected = f"scenario-{digest}"
        if self.scenario_id and self.scenario_id != expected:
            raise ValueError("scenario_id does not match the canonical scenario inputs")
        object.__setattr__(self, "scenario_id", expected)
        return self


class NumericalSettings(DomainModel):
    minimum_clearance_mm: PositiveFinite = 1.5
    oracle_tolerance_mm: PositiveFinite = 1e-5
    ambiguity_band_mm: PositiveFinite = 1e-5

    @model_validator(mode="after")
    def _band_is_narrower_than_the_requirement(self) -> NumericalSettings:
        if not self.ambiguity_band_mm < self.minimum_clearance_mm:
            raise ValueError("ambiguity_band_mm must be smaller than minimum_clearance_mm")
        return self


class VersionFact(DomainModel):
    name: str
    version: str


class QueryResult(DomainModel):
    kernel_status: KernelStatus
    relation: Relation
    minimum_distance_mm: NonNegativeFinite | None
    witness_points_mm: tuple[Point, Point] | None
    inclusion: bool = False
    settings: NumericalSettings
    native_error: str | None = None

    @model_validator(mode="after")
    def _query_is_coherent(self) -> QueryResult:
        if self.kernel_status == "completed":
            if self.minimum_distance_mm is None or self.witness_points_mm is None:
                raise ValueError("a completed query carries a distance and witness points")
            if self.native_error is not None:
                raise ValueError("a completed query has no native_error")
        else:
            if self.minimum_distance_mm is not None or self.witness_points_mm is not None:
                raise ValueError("a query that did not complete cannot carry a measurement")
            if self.relation != "unknown":
                raise ValueError("a query that did not complete has an unknown relation")
            if self.native_error is None:
                raise ValueError("a query that did not complete names its native_error")
        if self.inclusion and self.relation == "separated":
            raise ValueError("inclusion evidence cannot be a separated relation")
        if self.relation == "separated" and not (
            self.minimum_distance_mm is not None
            and self.minimum_distance_mm > self.settings.oracle_tolerance_mm
        ):
            raise ValueError("a separated relation needs a gap above the oracle tolerance")
        return self


class ConstraintResult(DomainModel):
    requirement_id: str
    verdict: Verdict
    measured_distance_mm: NonNegativeFinite | None
    threshold_mm: PositiveFinite
    reason_codes: tuple[ReasonCode, ...]


class Scope(DomainModel):
    kind: Literal["pair", "sampled_grid"]
    checked_pair: tuple[str, str]
    sampled: bool
    statement: str

    @field_validator("checked_pair")
    @classmethod
    def _one_pair(cls, value: tuple[str, str]) -> tuple[str, str]:
        if len(value) != 2 or not all(value) or value[0] == value[1]:
            raise ValueError("checked_pair must be two distinct non-empty occurrence names")
        return value

    @field_validator("statement")
    @classmethod
    def _no_global_claim(cls, value: str) -> str:
        lowered = value.lower()
        if "nothing else" not in lowered:
            raise ValueError("scope must state that nothing else was checked")
        if re.search(r"\b(safe|certified|collision[\s_-]*free)\b", lowered):
            raise ValueError("scope cannot claim whole-assembly safety")
        return value

    @model_validator(mode="after")
    def _grid_statement_matches_kind(self) -> Scope:
        if self.kind == "sampled_grid" and not self.statement.startswith(GRID_SCOPE_PREFIX):
            raise ValueError(f"a sampled-grid scope starts with {GRID_SCOPE_PREFIX!r}")
        if self.kind == "pair" and "pair" not in self.statement.lower():
            raise ValueError("a pair scope names the checked pair")
        return self


class VerificationResult(DomainModel):
    schema_version: SchemaVersion = "1.0"
    result_id: str = ""
    policy_hash: str
    design_hash: str
    scenario: Scenario
    execution: ExecutionState
    query: QueryResult
    constraints: tuple[ConstraintResult, ...]
    scope: Scope
    verifier: tuple[VersionFact, ...] = ()
    warnings: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _levels_agree(self) -> VerificationResult:
        if self.execution == "completed":
            if self.query.kernel_status != "completed":
                raise ValueError("a completed execution needs a completed kernel query")
        elif self.query.kernel_status == "completed":
            raise ValueError("an unfinished execution cannot carry a completed kernel query")
        if not self.constraints:
            raise ValueError("at least one constraint result is required")
        for constraint in self.constraints:
            if constraint.measured_distance_mm != self.query.minimum_distance_mm:
                raise ValueError("constraint measurement differs from the query measurement")
            if constraint.threshold_mm != self.query.settings.minimum_clearance_mm:
                raise ValueError("constraint threshold differs from the numerical settings")
            band = self.query.settings.ambiguity_band_mm
            distance = constraint.measured_distance_mm
            if constraint.verdict == "satisfied":
                if self.query.relation != "separated" or self.query.inclusion:
                    raise ValueError("only a separated relation without inclusion is satisfied")
                if distance is None or not distance > constraint.threshold_mm + band:
                    raise ValueError("a gap inside the ambiguity band is not satisfied")
                if constraint.reason_codes:
                    raise ValueError("a satisfied verdict has no reason codes")
            elif constraint.verdict == "violated":
                if distance is None or not distance < constraint.threshold_mm - band:
                    raise ValueError("a gap inside the ambiguity band is not violated")
        digest = hashing.canonical_sha256(self.model_dump(exclude={"result_id"}))
        if self.result_id and self.result_id != digest:
            raise ValueError("result_id does not match the result content")
        object.__setattr__(self, "result_id", digest)
        return self


class CampaignResult(DomainModel):
    schema_version: SchemaVersion = "1.0"
    campaign_id: str = ""
    execution: ExecutionState
    conclusion: Conclusion
    scope: Scope
    results: tuple[VerificationResult, ...]

    @model_validator(mode="after")
    def _conclusion_follows_the_results(self) -> CampaignResult:
        if not self.results:
            raise ValueError("an empty campaign cannot report a conclusion")
        if self.scope.kind != "sampled_grid":
            raise ValueError("a campaign scope is a sampled grid")
        if any(result.scope.checked_pair != self.scope.checked_pair for result in self.results):
            raise ValueError("a campaign and its results name the same checked pair")
        verdicts = [c.verdict for result in self.results for c in result.constraints]
        all_completed = all(result.execution == "completed" for result in self.results)
        if "violated" in verdicts:
            expected: Conclusion = "failure_found"
        elif "indeterminate" in verdicts or not all_completed:
            expected = "inconclusive"
        else:
            expected = "no_failure_found"
        if self.conclusion != expected:
            raise ValueError(
                f"campaign conclusion {self.conclusion!r} does not follow from the results: "
                f"expected {expected!r}"
            )
        if self.execution != "completed" and self.conclusion == "no_failure_found":
            raise ValueError("an unfinished campaign cannot report no_failure_found")
        digest = hashing.canonical_sha256(self.model_dump(exclude={"campaign_id"}))
        if self.campaign_id and self.campaign_id != digest:
            raise ValueError("campaign_id does not match the campaign content")
        object.__setattr__(self, "campaign_id", digest)
        return self


def _format_errors(exc: ValidationError) -> str:
    return "; ".join(
        f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}" for error in exc.errors()
    )


def parse_spec_document(document: object) -> MechanismSpec:
    """Validate one decoded YAML/JSON document as a :class:`MechanismSpec`."""
    data = _mapping(document, "specification")
    try:
        return MechanismSpec.model_validate(data)
    except ValidationError as exc:
        raise InvalidSpec(_format_errors(exc)) from exc


def _load_yaml(path: str | Path) -> object:
    source = Path(path)
    if source.stat().st_size > MAX_SPEC_BYTES:
        raise InvalidSpec(f"{source} is larger than {MAX_SPEC_BYTES} bytes")
    try:
        return yaml.safe_load(source.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise InvalidSpec(f"{source}: safe YAML loading failed: {exc}") from exc
    except UnicodeDecodeError as exc:
        raise InvalidSpec(f"{source}: not UTF-8: {exc}") from exc


def load_spec(path: str | Path) -> MechanismSpec:
    """Read and validate a YAML or JSON mechanism specification."""
    return parse_spec_document(_load_yaml(path))


def parse_scenario_document(spec: MechanismSpec, document: object) -> Scenario:
    """Validate concrete joint positions and deviations against ``spec``."""
    data = _mapping(document, "scenario")
    expected_keys = {"joint_positions_deg", "deviations_mm"}
    if set(data) != expected_keys:
        raise InvalidSpec(f"scenario needs exactly {sorted(expected_keys)}, got {sorted(data)}")
    raw_positions = _mapping(data["joint_positions_deg"], "joint_positions_deg")
    raw_deviations = _mapping(data["deviations_mm"], "deviations_mm")
    joint_ids = {joint.id for joint in spec.joints}
    uncertainty_ids = {uncertainty.id for uncertainty in spec.uncertainties}
    if set(raw_positions) != joint_ids:
        raise InvalidSpec(
            f"scenario joints {sorted(raw_positions)} do not match the spec joints "
            f"{sorted(joint_ids)}"
        )
    if set(raw_deviations) != uncertainty_ids:
        raise InvalidSpec(
            f"scenario deviations {sorted(raw_deviations)} do not match the spec "
            f"uncertainties {sorted(uncertainty_ids)}"
        )
    positions: list[JointPosition] = []
    for joint in spec.joints:
        value = _quantity(raw_positions[joint.id], "angle", f"joint_positions_deg.{joint.id}")
        low, high = joint.limits_deg
        if not low <= value <= high:
            raise InvalidSpec(
                f"joint {joint.id!r} position {value} is outside its limits [{low}, {high}]"
            )
        positions.append(JointPosition(id=joint.id, angle_deg=value))
    deviations: list[Deviation] = []
    for uncertainty in spec.uncertainties:
        value = _quantity(
            raw_deviations[uncertainty.id], "length", f"deviations_mm.{uncertainty.id}"
        )
        low, high = uncertainty.bounds
        if not low <= value <= high:
            raise InvalidSpec(
                f"deviation {uncertainty.id!r} value {value} is outside its bounds [{low}, {high}]"
            )
        deviations.append(Deviation(id=uncertainty.id, offset_mm=value))
    design = DesignRevision.from_spec(spec)
    return Scenario(
        policy_hash=spec.policy_hash(),
        design_hash=design.geometry_hash,
        joint_positions_deg=tuple(sorted(positions, key=lambda item: item.id)),
        deviations_mm=tuple(sorted(deviations, key=lambda item: item.id)),
        angle_deg=positions[0].angle_deg,
        offset_mm=deviations[0].offset_mm,
    )


def load_scenario(spec: MechanismSpec, path: str | Path) -> Scenario:
    """Read and validate a YAML or JSON scenario against ``spec``."""
    return parse_scenario_document(spec, _load_yaml(path))


def require_verifiable(spec: MechanismSpec, design: DesignRevision, scenario: Scenario) -> None:
    """M1 verifies the registered nominal design and one requirement only."""
    template = registered_template(spec.geometry.template_id, spec.geometry.template_version)
    if design.template_id != template.template_id or design.template_version != template.version:
        raise UnsupportedSpec("the design revision names a different template")
    if design.parameters != template.parameters:
        raise UnsupportedSpec(
            "M1 verifies the registered nominal design only; an edited design belongs to "
            "the repair issue"
        )
    if len(spec.requirements) != 1:
        raise UnsupportedSpec("M1 verifies exactly one requirement")
    if scenario.policy_hash != spec.policy_hash() or scenario.design_hash != design.geometry_hash:
        raise InvalidSpec("the scenario is bound to a different specification or design")


def fixture_document() -> dict[str, object]:
    """The documented ``rotating_pin_v1`` sidecar as plain data."""
    return {
        "schema_version": SCHEMA_VERSION,
        "project_id": FIXTURE_PROJECT_ID,
        "units": {"length": "mm", "input_angle": "deg"},
        "geometry": {
            "source": "trusted_template",
            "template_id": TEMPLATE_ID,
            "template_version": TEMPLATE_VERSION,
            "parameters": dict(FIXTURE_PARAMETERS),
        },
        "bindings": {
            EDITABLE_BINDING_ID: {
                "kind": "template_parameter",
                "parameter": EDITABLE_PARAMETER,
                "unit": "mm",
            }
        },
        "joints": [
            {
                "id": "arm_hinge",
                "type": "revolute",
                "parent": "base",
                "child": "pin",
                "parent_frame": {
                    "origin_mm": [0.0, 0.0, 0.0],
                    "orientation_quaternion_xyzw": [0.0, 0.0, 0.0, 1.0],
                },
                "child_frame": {
                    "origin_mm": [0.0, 0.0, 0.0],
                    "orientation_quaternion_xyzw": [0.0, 0.0, 0.0, 1.0],
                },
                "axis": [0.0, 0.0, 1.0],
                "limits_deg": [0.0, 90.0],
            }
        ],
        "uncertainties": [
            {
                "id": "placement_error",
                "target": EDITABLE_BINDING_ID,
                "kind": "bounded_offset",
                "bounds": [-1.2, 1.2],
            }
        ],
        "requirements": [
            {
                "id": "pin_obstacle_clearance",
                "type": "minimum_clearance",
                "occurrences": ["pin", "obstacle"],
                "minimum_mm": 1.50,
            }
        ],
        "allowed_contacts": [],
        "design_space": {
            "editable_parameters": [{"target": EDITABLE_BINDING_ID, "bounds": [46.0, 47.0]}],
            "immutable_parameters": list(IMMUTABLE_PARAMETERS),
        },
        "search": {
            "strategy": "differential_evolution",
            "seed": 42,
            "max_evaluations": 500,
            "max_wall_time_s": 120,
        },
    }


def fixture_spec(template: str = "rotating-pin") -> MechanismSpec:
    """The built-in fixture specification. Any other template is unsupported in M1."""
    if template not in {"rotating-pin", TEMPLATE_ID}:
        raise UnsupportedSpec(f"unknown fixture template {template!r}")
    return parse_spec_document(fixture_document())


def fixture_scenario_document() -> dict[str, object]:
    """The adverse example scenario from community spec section 5.2."""
    return {
        "joint_positions_deg": {"arm_hinge": 45.0},
        "deviations_mm": {"placement_error": -1.2},
    }
