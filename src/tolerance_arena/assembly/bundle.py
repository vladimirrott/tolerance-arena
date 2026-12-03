# SPDX-License-Identifier: EUPL-1.2
"""The evidence bundle of an assembly counterexample (AP-07, AP-08.3).

The layout follows the pin bundle (``evidence.py``): canonical JSON, a manifest with the SHA-256 of
every evidence file, a sealed counterexample that holds the replay policy. Three things differ.
``provenance.json`` names the sidecar and STEP hashes or the family id, version and parameters. The
manifest carries ``kind: "assembly"``, which the pin loader does not accept, and the loader here
refuses a manifest without it. The counterexample binds the hash of every other evidence file, so a
manifest recomputed after an edit no longer agrees with it. A bundle that was changed and resealed
consistently in every document cannot be told from a genuine one by hashes; replay then
re-measures and the comparison decides.
"""

from __future__ import annotations

import json
import platform
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from pydantic import ValidationError, model_validator

from tolerance_arena import evidence, hashing, verify
from tolerance_arena import models as m
from tolerance_arena.assembly import pipeline, provenance, report
from tolerance_arena.assembly.results import AssemblyClearanceResult
from tolerance_arena.search import SearchOutcome

SPECIFICATION_FILE = "specification.json"
SCENARIO_FILE = "scenario.json"
RESULT_FILE = "result.json"
PROVENANCE_FILE = "provenance.json"
COUNTEREXAMPLE_FILE = "counterexample.json"
EVENTS_FILE = "events.jsonl"
REPORT_FILE = "report.md"
MANIFEST_FILE = "manifest.json"
EVIDENCE_FILES = (
    SPECIFICATION_FILE,
    SCENARIO_FILE,
    RESULT_FILE,
    PROVENANCE_FILE,
    COUNTEREXAMPLE_FILE,
    EVENTS_FILE,
    REPORT_FILE,
)
BOUND_FILES = tuple(name for name in EVIDENCE_FILES if name != COUNTEREXAMPLE_FILE)
BUNDLE_FILES = (MANIFEST_FILE, *EVIDENCE_FILES)
REPLAY_COMMAND = "arena assembly replay"
SCHEMA_VERSION: m.SchemaVersion = "1.0"


class BundleError(evidence.EvidenceError):
    """A bundle cannot be written, or is missing, malformed, stale or tampered."""


class AssemblyReplayPolicy(m.DomainModel):
    """What replay must reproduce and the numerical settings it must use."""

    command: str = REPLAY_COMMAND
    assembly_id: str
    requirement_id: str
    reference_source: Literal["analytic", "remeasure"]
    expected_verdict: m.Verdict
    expected_distance_mm: m.NonNegativeFinite
    distance_tolerance_mm: m.PositiveFinite = evidence.REPLAY_TOLERANCE_MM
    minimum_clearance_mm: m.PositiveFinite
    oracle_tolerance_mm: m.PositiveFinite
    ambiguity_band_mm: m.PositiveFinite


class AssemblyCounterexample(m.DomainModel):
    """The replay input: the stored pose, the replay policy and the hash of every bound file."""

    schema_version: m.SchemaVersion = SCHEMA_VERSION
    counterexample_id: str = ""
    assembly_id: str
    scenario_q: m.Finite
    scenario_delta_mm: m.Finite
    files: dict[str, str]
    replay: AssemblyReplayPolicy

    @model_validator(mode="after")
    def _seal(self) -> AssemblyCounterexample:
        digest = hashing.canonical_sha256(self.model_dump(exclude={"counterexample_id"}))
        expected = f"cx-{digest}"
        if self.counterexample_id and self.counterexample_id != expected:
            raise ValueError("counterexample_id does not match the counterexample content")
        object.__setattr__(self, "counterexample_id", expected)
        return self


class AssemblyManifest(evidence.Manifest):
    """The pin manifest plus ``kind``, so the pin loader refuses it and this loader requires it."""

    kind: Literal["assembly"] = "assembly"


@dataclass(frozen=True)
class WrittenBundle:
    directory: Path
    counterexample: AssemblyCounterexample
    manifest: AssemblyManifest


@dataclass(frozen=True)
class LoadedBundle:
    """The validated documents of a bundle."""

    directory: Path
    manifest: AssemblyManifest
    counterexample: AssemblyCounterexample
    specification: dict[str, Any]
    scenario: dict[str, Any]
    result: AssemblyClearanceResult
    provenance: provenance.Provenance
    documents: report.Documents


def canonical(value: object) -> bytes:
    return hashing.canonical_bytes(value)


def scenario_document(handle: pipeline.Handle, q: float, delta_mm: float) -> dict[str, object]:
    context = handle.context
    return {
        "joint": context.joint_id,
        "joint_kind": context.joint_kind,
        "joint_unit": context.joint_unit,
        "q": q,
        "deviation": context.deviation_id,
        "delta_mm": delta_mm,
    }


def _policy_for(result: AssemblyClearanceResult, requirement_id: str) -> AssemblyReplayPolicy:
    if result.minimum_distance_mm is None or result.reference_source == "none":
        raise BundleError("a counterexample needs a confirmed violation")
    return AssemblyReplayPolicy(
        assembly_id=result.assembly_id,
        requirement_id=requirement_id,
        reference_source=result.reference_source,
        expected_verdict=result.requirement_verdict,
        expected_distance_mm=result.minimum_distance_mm,
        minimum_clearance_mm=result.settings.minimum_clearance_mm,
        oracle_tolerance_mm=result.settings.oracle_tolerance_mm,
        ambiguity_band_mm=result.settings.ambiguity_band_mm,
    )


def _read_json(path: Path) -> dict[str, Any]:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BundleError(f"{path.name} cannot be read: {exc}") from exc
    if not isinstance(document, dict):
        raise BundleError(f"{path.name} must hold a JSON object")
    return document


def write_bundle(
    directory: str | Path,
    *,
    handle: pipeline.Handle,
    result: AssemblyClearanceResult,
    outcome: SearchOutcome,
    command: str,
) -> WrittenBundle:
    """Write the eight bundle files, or refuse a result that is not a confirmed violation."""
    if result.requirement_verdict != "violated" or result.native_error is not None:
        raise BundleError("a counterexample needs a confirmed violation")
    context = handle.context
    if result.assembly_id != context.assembly_id or result.checked_pair != context.pair:
        raise BundleError("the result is not a result of this assembly")
    root = Path(directory)
    if root.exists() and not root.is_dir():
        raise BundleError(f"{root} is not a directory")
    existing = [name for name in BUNDLE_FILES if (root / name).exists()]
    if existing:
        raise BundleError(f"bundle file already exists: {', '.join(sorted(existing))}")
    root.mkdir(parents=True, exist_ok=True)

    specification = context.document()
    scenario = scenario_document(handle, result.scenario.q, result.scenario.delta_mm)
    (root / SPECIFICATION_FILE).write_bytes(canonical(specification))
    (root / SCENARIO_FILE).write_bytes(canonical(scenario))
    (root / RESULT_FILE).write_bytes(canonical(result))
    (root / PROVENANCE_FILE).write_bytes(canonical(handle.provenance))
    (root / EVENTS_FILE).write_bytes(
        b"".join(canonical(event) + b"\n" for event in getattr(outcome, "events", ()))
    )
    documents = report.Documents(
        specification=_read_json(root / SPECIFICATION_FILE),
        scenario=_read_json(root / SCENARIO_FILE),
        result=_read_json(root / RESULT_FILE),
        provenance=_read_json(root / PROVENANCE_FILE),
    )
    (root / REPORT_FILE).write_text(report.render(documents, "markdown"), encoding="utf-8")

    bound = {name: evidence.file_sha256(root / name) for name in BOUND_FILES}
    counterexample = AssemblyCounterexample(
        assembly_id=context.assembly_id,
        scenario_q=result.scenario.q,
        scenario_delta_mm=result.scenario.delta_mm,
        files=bound,
        replay=_policy_for(result, context.requirement_id),
    )
    (root / COUNTEREXAMPLE_FILE).write_bytes(canonical(counterexample))
    files = {name: evidence.file_sha256(root / name) for name in EVIDENCE_FILES}
    manifest = AssemblyManifest(
        command=command,
        environment={
            **verify.environment(),
            "os": platform.platform(),
            "machine": platform.machine(),
        },
        algorithm={
            "strategy": outcome.strategy,
            "seed": outcome.seed,
            "sequence": dict(outcome.sequence),
            "latency_s": outcome.latency_s,
            "status": outcome.status,
            "stop_reason": outcome.stop_reason,
        },
        budget={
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
        },
        completion_reason=outcome.stop_reason,
        files=files,
        policy_hash=files[SPECIFICATION_FILE],
        design_hash=files[PROVENANCE_FILE],
        scenario_id=files[SCENARIO_FILE],
        result_id=files[RESULT_FILE],
        counterexample_id=counterexample.counterexample_id,
    )
    (root / MANIFEST_FILE).write_bytes(canonical(manifest))
    return WrittenBundle(directory=root, counterexample=counterexample, manifest=manifest)


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise BundleError(message)


def load_bundle(path: str | Path) -> LoadedBundle:
    """Validate every hash, seal and cross-reference. No measurement runs here."""
    source = Path(path)
    if not source.exists():
        raise BundleError(f"{source} is not a bundle directory")
    root = source if source.is_dir() else source.parent
    manifest_path = root / MANIFEST_FILE
    if not manifest_path.is_file():
        raise BundleError(f"{MANIFEST_FILE} is missing from the bundle")
    raw = _read_json(manifest_path)
    if raw.get("kind") != "assembly":
        raise BundleError("not an assembly bundle: manifest.json has no kind 'assembly'")
    try:
        manifest = AssemblyManifest.model_validate(raw)
    except (ValidationError, ValueError) as exc:
        raise BundleError(f"manifest.json is invalid: {exc}") from exc
    _require(
        set(manifest.files) == set(EVIDENCE_FILES),
        "manifest.json does not list exactly the evidence files",
    )
    for name in EVIDENCE_FILES:
        target = root / name
        _require(target.is_file(), f"{name} is missing from the bundle")
        _require(
            evidence.file_sha256(target) == manifest.files[name],
            f"{name} does not match its manifest hash: tampered bundle",
        )
    try:
        counterexample = AssemblyCounterexample.model_validate(
            _read_json(root / COUNTEREXAMPLE_FILE)
        )
        specification = _read_json(root / SPECIFICATION_FILE)
        scenario = _read_json(root / SCENARIO_FILE)
        result_document = _read_json(root / RESULT_FILE)
        result = AssemblyClearanceResult.model_validate(result_document)
        provenance_document = _read_json(root / PROVENANCE_FILE)
        origin = provenance.Provenance.model_validate(provenance_document)
    except (ValidationError, ValueError) as exc:
        if isinstance(exc, BundleError):
            raise
        raise BundleError(f"a bundle document is invalid: {exc}") from exc

    _require(
        counterexample.files == {name: manifest.files[name] for name in BOUND_FILES},
        "the counterexample file hashes do not match the manifest: tampered bundle",
    )
    _require(
        manifest.counterexample_id == counterexample.counterexample_id
        and manifest.policy_hash == manifest.files[SPECIFICATION_FILE]
        and manifest.design_hash == manifest.files[PROVENANCE_FILE]
        and manifest.scenario_id == manifest.files[SCENARIO_FILE]
        and manifest.result_id == manifest.files[RESULT_FILE],
        "manifest.json references do not match the bundle",
    )
    requirement = specification.get("requirement")
    joint = specification.get("joint")
    _require(
        isinstance(requirement, dict) and isinstance(joint, dict),
        "specification.json has no requirement and joint",
    )
    assert isinstance(requirement, dict) and isinstance(joint, dict)
    ids = {
        specification.get("assembly_id"),
        result.assembly_id,
        origin.assembly_id,
        counterexample.assembly_id,
        counterexample.replay.assembly_id,
    }
    _require(len(ids) == 1, "the assembly id differs between the bundle documents")
    _require(
        list(result.checked_pair) == requirement.get("parts")
        and result.settings.minimum_clearance_mm == requirement.get("minimum_mm")
        and counterexample.replay.requirement_id == requirement.get("id")
        and result.joint_unit == joint.get("unit"),
        "result.json does not belong to specification.json",
    )
    _require(
        scenario.get("q") == result.scenario.q == counterexample.scenario_q
        and scenario.get("delta_mm") == result.scenario.delta_mm == counterexample.scenario_delta_mm
        and scenario.get("joint_unit") == result.joint_unit,
        "scenario.json does not match result.json and the counterexample",
    )
    _require(
        result.requirement_verdict == "violated" and result.native_error is None,
        "a counterexample needs a confirmed violation",
    )
    expected_source = "analytic" if origin.kind == "family" else "remeasure"
    _require(
        result.reference_source == expected_source,
        f"the result used a {result.reference_source} reference, a {origin.kind} bundle uses "
        f"{expected_source}",
    )
    policy = counterexample.replay
    expected_policy = {
        "command": REPLAY_COMMAND,
        "distance_tolerance_mm": evidence.REPLAY_TOLERANCE_MM,
        "oracle_tolerance_mm": verify.ORACLE_TOLERANCE_MM,
        "ambiguity_band_mm": verify.AMBIGUITY_BAND_MM,
        "reference_source": result.reference_source,
        "expected_verdict": result.requirement_verdict,
        "minimum_clearance_mm": result.settings.minimum_clearance_mm,
        "expected_distance_mm": result.minimum_distance_mm,
    }
    for name, value in expected_policy.items():
        actual = getattr(policy, name)
        _require(
            actual == value,
            f"stale replay policy: {name} is {actual!r}, this build requires {value!r}",
        )
    documents = report.Documents(
        specification=specification,
        scenario=scenario,
        result=result_document,
        provenance=provenance_document,
    )
    _require(
        (root / REPORT_FILE).read_text(encoding="utf-8") == report.render(documents, "markdown"),
        "report.md is not the report of the stored records",
    )
    return LoadedBundle(
        directory=root,
        manifest=manifest,
        counterexample=counterexample,
        specification=specification,
        scenario=scenario,
        result=result,
        provenance=origin,
        documents=documents,
    )
