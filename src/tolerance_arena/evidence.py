# SPDX-License-Identifier: EUPL-1.2
"""The counterexample evidence bundle (community spec 5.3, issue 9).

A bundle freezes the problem, the concrete scenario, the typed result, the environment and the
replay policy. Canonical JSON and a manifest of SHA-256 hashes make an edit visible. The bundle
holds no model, no prompt and no provider payload. Replay is the only consumer of the
counterexample, and it validates every binding before a kernel query.
"""

from __future__ import annotations

import hashlib
import json
import platform
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator

from tolerance_arena import hashing, report, verify
from tolerance_arena import models as m
from tolerance_arena.search import SearchOutcome

SCHEMA_VERSION: m.SchemaVersion = "1.0"
MANIFEST_FILE = "manifest.json"
SPECIFICATION_FILE = "specification.json"
DESIGN_FILE = "design.json"
SCENARIO_FILE = "scenario.json"
RESULT_FILE = "result.json"
COUNTEREXAMPLE_FILE = "counterexample.json"
EVENTS_FILE = "events.jsonl"
REPORT_FILE = "report.md"
REDUCTION_FILE = "reduction.json"
REDUCTION_LEDGER_FILE = "reduction-ledger.json"
REDUCTION_METHOD: Literal["offset_magnitude_step"] = "offset_magnitude_step"
EVIDENCE_FILES = (
    SPECIFICATION_FILE,
    DESIGN_FILE,
    SCENARIO_FILE,
    RESULT_FILE,
    COUNTEREXAMPLE_FILE,
    EVENTS_FILE,
    REPORT_FILE,
)
OPTIONAL_EVIDENCE_FILES = (REDUCTION_FILE, REDUCTION_LEDGER_FILE)
BUNDLE_FILES = (MANIFEST_FILE, *EVIDENCE_FILES, *OPTIONAL_EVIDENCE_FILES)
REPLAY_TOLERANCE_MM = 1e-5


class EvidenceError(ValueError):
    """A bundle cannot be written or is missing, malformed, stale or tampered."""


class ReplayPolicy(m.DomainModel):
    """What replay must reproduce and the numerical settings it must use."""

    command: str = "arena replay"
    fixture: str = "rotating_pin_v1"
    template_id: str
    template_version: str
    policy_hash: str
    design_hash: str
    scenario_id: str
    result_id: str
    expected_verdict: m.Verdict
    expected_distance_mm: m.NonNegativeFinite
    distance_tolerance_mm: m.PositiveFinite = REPLAY_TOLERANCE_MM
    minimum_clearance_mm: m.PositiveFinite
    oracle_tolerance_mm: m.PositiveFinite
    ambiguity_band_mm: m.PositiveFinite


class Counterexample(m.DomainModel):
    """The replay input: references, file hashes and the replay policy."""

    schema_version: m.SchemaVersion = SCHEMA_VERSION
    counterexample_id: str = ""
    scenario_file: str = SCENARIO_FILE
    result_file: str = RESULT_FILE
    specification_sha256: str
    scenario_sha256: str
    policy_hash: str
    design_hash: str
    scenario_id: str
    result_id: str
    replay: ReplayPolicy

    @model_validator(mode="after")
    def _seal(self) -> Counterexample:
        digest = hashing.canonical_sha256(self.model_dump(exclude={"counterexample_id"}))
        expected = f"cx-{digest}"
        if self.counterexample_id and self.counterexample_id != expected:
            raise ValueError("counterexample_id does not match the counterexample content")
        object.__setattr__(self, "counterexample_id", expected)
        return self


class ReductionStep(m.DomainModel):
    """One measured offset on the reduction grid. The verdict came from the verifier."""

    index: int = Field(ge=0)
    angle_deg: m.Finite
    offset_mm: m.Finite
    measured_distance_mm: m.NonNegativeFinite | None
    verdict: m.Verdict
    reason_codes: tuple[m.ReasonCode, ...]
    scenario_id: str = Field(min_length=1)


class ReductionRecord(m.DomainModel):
    """The original and reduced scenarios, the ordered steps and the accounting."""

    schema_version: m.SchemaVersion = SCHEMA_VERSION
    method: Literal["offset_magnitude_step"] = REDUCTION_METHOD
    angle_deg: m.Finite
    original_scenario: dict[str, object]
    original_scenario_id: str
    original_result: dict[str, object]
    original_offset_mm: m.Finite
    original_distance_mm: m.NonNegativeFinite | None
    reduced_scenario: dict[str, object]
    reduced_scenario_id: str
    reduced_offset_mm: m.Finite
    reduced_distance_mm: m.NonNegativeFinite
    step_mm: m.PositiveFinite
    step_budget: int = Field(gt=0)
    steps: tuple[ReductionStep, ...]
    next_smaller_offset_mm: m.Finite | None = None
    next_smaller_distance_mm: m.NonNegativeFinite | None = None
    next_smaller_verdict: m.Verdict | None = None
    already_minimal: bool
    credits_spent: int = Field(ge=0)
    native_queries: int = Field(ge=0)
    ledger_file: str = REDUCTION_LEDGER_FILE
    reduction_id: str = ""

    @model_validator(mode="after")
    def _seal_and_consistent(self) -> ReductionRecord:
        if not self.steps:
            raise ValueError("a reduction records at least one measured step")
        last = self.steps[-1]
        if last.verdict != "violated":
            raise ValueError("the last reduction step must be the first violating step")
        if last.offset_mm != self.reduced_offset_mm:
            raise ValueError("reduced_offset_mm is not the last reduction step")
        if last.measured_distance_mm != self.reduced_distance_mm:
            raise ValueError("reduced_distance_mm is not the last reduction step")
        if self.step_budget < len(self.steps):
            raise ValueError("the reduction used more steps than its budget")
        if self.credits_spent != len(self.steps) or self.native_queries != len(self.steps):
            raise ValueError("every reduction step spends one credit and one native query")
        if self.next_smaller_offset_mm is None:
            if self.next_smaller_verdict is not None or self.next_smaller_distance_mm is not None:
                raise ValueError("a missing next smaller step cannot carry a result")
        else:
            if self.next_smaller_verdict is None or self.next_smaller_verdict == "violated":
                raise ValueError("the next smaller step must not be violated")
            if not abs(self.next_smaller_offset_mm) < abs(self.reduced_offset_mm):
                raise ValueError("the next smaller step is not smaller")
        if self.already_minimal and self.reduced_offset_mm != self.original_offset_mm:
            raise ValueError("an already minimal reduction keeps the stored offset")
        digest = hashing.canonical_sha256(self.model_dump(exclude={"reduction_id"}))
        expected = f"reduction-{digest}"
        if self.reduction_id and self.reduction_id != expected:
            raise ValueError("reduction_id does not match the reduction content")
        object.__setattr__(self, "reduction_id", expected)
        return self


@dataclass(frozen=True)
class BundleProvenance:
    """Manifest algorithm, budget and completion reason for a non-search bundle."""

    algorithm: dict[str, object]
    budget: dict[str, object]
    completion_reason: str


class Manifest(m.DomainModel):
    """Schema, command, environment, algorithm, budgets and file hashes."""

    schema_version: m.SchemaVersion = SCHEMA_VERSION
    command: str
    environment: dict[str, str]
    algorithm: dict[str, object]
    budget: dict[str, object]
    completion_reason: str
    files: dict[str, str]
    policy_hash: str
    design_hash: str
    scenario_id: str
    result_id: str
    counterexample_id: str
    seal: str = ""

    @model_validator(mode="after")
    def _seal(self) -> Manifest:
        digest = hashing.canonical_sha256(self.model_dump(exclude={"seal"}))
        if self.seal and self.seal != digest:
            raise ValueError("manifest seal does not match its content")
        object.__setattr__(self, "seal", digest)
        return self


@dataclass(frozen=True)
class WrittenBundle:
    """The directory and the two documents a caller may want to inspect."""

    directory: Path
    counterexample: Counterexample
    manifest: Manifest


def file_sha256(path: str | Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def scenario_document_for(spec: m.MechanismSpec, scenario: verify.Scenario) -> dict[str, object]:
    """The concrete scenario in the section 5.2 sidecar shape."""
    if len(spec.joints) != 1 or len(spec.uncertainties) != 1:
        raise EvidenceError("the bundle writer supports one joint and one uncertainty")
    return {
        "joint_positions_deg": {spec.joints[0].id: scenario.angle_deg},
        "deviations_mm": {spec.uncertainties[0].id: scenario.offset_mm},
    }


def typed_verification(
    spec: m.MechanismSpec,
    scenario: m.Scenario,
    clearance: verify.ClearanceResult,
) -> m.VerificationResult:
    """The typed result for ``clearance``, with the same bindings as ``arena verify --spec``."""
    if (
        clearance.scenario.angle_deg != scenario.angle_deg
        or clearance.scenario.offset_mm != scenario.offset_mm
    ):
        raise EvidenceError("the clearance result and the typed scenario are different scenarios")
    requirement = spec.requirements[0]
    settings = verify.Settings(minimum_clearance_mm=requirement.minimum_mm)
    design = m.DesignRevision.from_spec(spec)
    if clearance.native_error is None:
        execution: m.ExecutionState = "completed"
        kernel_status: m.KernelStatus = "completed"
    else:
        execution = "failed"
        kernel_status = (
            "fixture_check_failed"
            if clearance.reason_codes == ("fixture_check_failed",)
            else "kernel_query_failed"
        )
    query = m.QueryResult(
        kernel_status=kernel_status,
        relation=clearance.relation,
        minimum_distance_mm=clearance.minimum_distance_mm,
        witness_points_mm=clearance.witness_points_mm,
        inclusion=False,
        settings=m.NumericalSettings(
            minimum_clearance_mm=settings.minimum_clearance_mm,
            oracle_tolerance_mm=settings.oracle_tolerance_mm,
            ambiguity_band_mm=settings.ambiguity_band_mm,
        ),
        native_error=clearance.native_error,
    )
    constraint = m.ConstraintResult(
        requirement_id=requirement.id,
        verdict=clearance.requirement_verdict,
        measured_distance_mm=clearance.minimum_distance_mm,
        threshold_mm=settings.minimum_clearance_mm,
        reason_codes=clearance.reason_codes,
    )
    return m.VerificationResult(
        policy_hash=spec.policy_hash(),
        design_hash=design.geometry_hash,
        scenario=scenario,
        execution=execution,
        query=query,
        constraints=(constraint,),
        scope=m.Scope(
            kind="pair",
            checked_pair=verify.CHECKED_PAIR,
            sampled=True,
            statement=m.PAIR_SCOPE_STATEMENT,
        ),
        verifier=tuple(
            m.VersionFact(name=name, version=version)
            for name, version in sorted(verify.environment().items())
        ),
    )


def _canonical_json(value: object) -> bytes:
    return hashing.canonical_bytes(value)


def _write_json(path: Path, value: object) -> None:
    path.write_bytes(_canonical_json(value))


def write_bundle(
    directory: str | Path,
    *,
    spec: m.MechanismSpec,
    scenario_document: dict[str, object],
    clearance: verify.ClearanceResult,
    outcome: SearchOutcome | None = None,
    command: str,
    provenance: BundleProvenance | None = None,
    reduction: ReductionRecord | None = None,
    extra_documents: Mapping[str, object] | None = None,
    replace: bool = False,
) -> WrittenBundle:
    """Write the bundle files, or refuse a result that is not a confirmed violation.

    A search passes ``outcome`` and writes the eight base files. A reduction passes
    ``provenance``, ``reduction`` and the ledger document, and sets ``replace`` so the stored
    case is rewritten with the reduced one. The original scenario and result stay in
    ``reduction.json``.
    """
    if clearance.requirement_verdict != "violated" or clearance.native_error is not None:
        raise EvidenceError("a counterexample needs a confirmed violation")
    if (outcome is None) == (provenance is None):
        raise EvidenceError("give exactly one of outcome or provenance")
    extra = dict(extra_documents or {})
    unknown = set(extra) - set(OPTIONAL_EVIDENCE_FILES)
    if unknown:
        raise EvidenceError(f"unknown bundle document: {', '.join(sorted(unknown))}")
    if REDUCTION_FILE in extra:
        raise EvidenceError("pass the reduction record as reduction, not as a document")
    root = Path(directory)
    if root.exists() and not root.is_dir():
        raise EvidenceError(f"{root} is not a directory")
    linked = [name for name in BUNDLE_FILES if (root / name).is_symlink()]
    if linked:
        raise EvidenceError(f"bundle file is a symbolic link: {', '.join(sorted(linked))}")
    if not replace:
        existing = [name for name in BUNDLE_FILES if (root / name).exists()]
        if existing:
            raise EvidenceError(f"bundle file already exists: {', '.join(sorted(existing))}")
    root.mkdir(parents=True, exist_ok=True)

    design = m.DesignRevision.from_spec(spec)
    scenario = m.parse_scenario_document(spec, scenario_document)
    verification = typed_verification(spec, scenario, clearance)
    if verification.constraints[0].verdict != "violated":
        raise EvidenceError("a counterexample needs a confirmed violation")

    specification_path = root / SPECIFICATION_FILE
    design_path = root / DESIGN_FILE
    scenario_path = root / SCENARIO_FILE
    result_path = root / RESULT_FILE
    _write_json(specification_path, spec)
    _write_json(design_path, design)
    _write_json(scenario_path, scenario_document)
    _write_json(result_path, verification)

    replay = ReplayPolicy(
        command="arena replay",
        fixture=verify.FIXTURE_NAME,
        template_id=spec.geometry.template_id,
        template_version=spec.geometry.template_version or m.TEMPLATE_VERSION,
        policy_hash=verification.policy_hash,
        design_hash=verification.design_hash,
        scenario_id=scenario.scenario_id,
        result_id=verification.result_id,
        expected_verdict=verification.constraints[0].verdict,
        expected_distance_mm=clearance.minimum_distance_mm,
        distance_tolerance_mm=REPLAY_TOLERANCE_MM,
        minimum_clearance_mm=verification.query.settings.minimum_clearance_mm,
        oracle_tolerance_mm=verification.query.settings.oracle_tolerance_mm,
        ambiguity_band_mm=verification.query.settings.ambiguity_band_mm,
    )
    counterexample = Counterexample(
        specification_sha256=file_sha256(specification_path),
        scenario_sha256=file_sha256(scenario_path),
        policy_hash=verification.policy_hash,
        design_hash=verification.design_hash,
        scenario_id=scenario.scenario_id,
        result_id=verification.result_id,
        replay=replay,
    )
    _write_json(root / COUNTEREXAMPLE_FILE, counterexample)

    if outcome is not None:
        events = tuple(getattr(outcome, "events", ()))
        event_lines = b"".join(_canonical_json(event) + b"\n" for event in events)
        (root / EVENTS_FILE).write_bytes(event_lines)

    if reduction is not None:
        _write_json(root / REDUCTION_FILE, reduction)
    for name, document in extra.items():
        _write_json(root / name, document)

    page = report.render_markdown(report.load_bundle(root))
    (root / REPORT_FILE).write_text(page, encoding="utf-8")

    files = {name: file_sha256(root / name) for name in EVIDENCE_FILES}
    if reduction is not None:
        files[REDUCTION_FILE] = file_sha256(root / REDUCTION_FILE)
    for name in extra:
        files[name] = file_sha256(root / name)
    if provenance is not None:
        algorithm = dict(provenance.algorithm)
        budget = dict(provenance.budget)
        completion_reason = provenance.completion_reason
    else:
        assert outcome is not None
        algorithm = {
            "strategy": outcome.strategy,
            "seed": outcome.seed,
            "sequence": dict(outcome.sequence),
            "latency_s": outcome.latency_s,
            "status": outcome.status,
            "stop_reason": outcome.stop_reason,
        }
        budget = {
            "max_evaluations": outcome.budget,
            "credits_spent": outcome.credits_spent,
            "native_queries": outcome.native_queries,
            "evaluations": outcome.evaluations,
            "rejected_requests": outcome.rejected_requests,
            "retries": outcome.retries,
            "cache_hits": outcome.cache_hits,
            "confirmation_queries": outcome.confirmation_queries,
            "polishing_evaluations": outcome.polishing_evaluations,
            "findings": len(outcome.findings),
        }
        completion_reason = outcome.stop_reason
    manifest = Manifest(
        command=command,
        environment={
            **verify.environment(),
            "os": platform.platform(),
            "machine": platform.machine(),
        },
        algorithm=algorithm,
        budget=budget,
        completion_reason=completion_reason,
        files=files,
        policy_hash=verification.policy_hash,
        design_hash=verification.design_hash,
        scenario_id=scenario.scenario_id,
        result_id=verification.result_id,
        counterexample_id=counterexample.counterexample_id,
    )
    _write_json(root / MANIFEST_FILE, manifest)
    return WrittenBundle(directory=root, counterexample=counterexample, manifest=manifest)


def outcome_document(outcome: SearchOutcome) -> dict[str, object]:
    """The JSON summary of a search outcome, used by the CLI and the manifest."""
    return {
        "strategy": outcome.strategy,
        "seed": outcome.seed,
        "budget": outcome.budget,
        "status": outcome.status,
        "stop_reason": outcome.stop_reason,
        "credits_spent": outcome.credits_spent,
        "native_queries": outcome.native_queries,
        "evaluations": outcome.evaluations,
        "rejected_requests": outcome.rejected_requests,
        "retries": outcome.retries,
        "cache_hits": outcome.cache_hits,
        "confirmation_queries": outcome.confirmation_queries,
        "polishing_evaluations": outcome.polishing_evaluations,
        "latency_s": outcome.latency_s,
        "sequence": dict(outcome.sequence),
    }


def load_json(path: Path) -> dict[str, object]:
    """Read one JSON object, with a stable error for the replay path."""
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise EvidenceError(f"{path.name} cannot be read: {exc}") from exc
    if not isinstance(document, dict):
        raise EvidenceError(f"{path.name} must hold a JSON object")
    return {str(key): item for key, item in document.items()}
