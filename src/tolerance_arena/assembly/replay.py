# SPDX-License-Identifier: EUPL-1.2
"""Offline replay of an assembly bundle (AP-08).

``replay_bundle`` validates the bundle, re-hashes the sidecar and the STEP files (or compares the
family version) and opens the assembly again, all before the first measurement. A changed or
missing source is refused with the reason. Replay then measures the stored pose once and compares
the verdict exactly and the distance within the stored tolerance. It imports no agent runtime,
model client, web server or network client, and it never replaces the stored result.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tolerance_arena import verify
from tolerance_arena.assembly import bundle, pipeline, provenance, results, sidecar


class ReplayError(bundle.BundleError):
    """The replay input is missing, malformed, stale, tampered or its source changed."""


@dataclass(frozen=True)
class ReplayComparison:
    """The stored result against a fresh measurement of the same scenario."""

    bundle: bundle.LoadedBundle
    replayed: results.AssemblyClearanceResult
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


def _open(
    loaded: bundle.LoadedBundle,
    sidecar_path: str | Path | None,
    reader: sidecar.Reader | None,
) -> pipeline.Handle:
    origin = loaded.provenance
    try:
        if origin.kind == "family":
            assert origin.family is not None
            return pipeline.open_family(origin.family.id, dict(origin.family.parameters))
        assert origin.sidecar is not None
        return pipeline.open_sidecar(
            sidecar_path if sidecar_path is not None else origin.sidecar.path, reader
        )
    except pipeline.SourceError as exc:
        raise ReplayError(str(exc)) from None


def replay_bundle(
    path: str | Path,
    *,
    sidecar_path: str | Path | None = None,
    reader: sidecar.Reader | None = None,
    measurer_factory: Callable[[pipeline.Handle], Any] | None = None,
) -> ReplayComparison:
    """Validate the bundle and its sources, re-measure the stored pose and compare."""
    try:
        loaded = bundle.load_bundle(path)
    except bundle.BundleError as exc:
        raise ReplayError(str(exc)) from None
    try:
        provenance.recheck(loaded.provenance, sidecar_path=sidecar_path)
    except provenance.ProvenanceError as exc:
        raise ReplayError(str(exc)) from None
    handle = _open(loaded, sidecar_path, reader)
    if handle.context.document() != loaded.specification:
        raise ReplayError("the assembly no longer matches the stored specification.json")
    policy = loaded.counterexample.replay
    settings = verify.Settings(
        minimum_clearance_mm=policy.minimum_clearance_mm,
        oracle_tolerance_mm=policy.oracle_tolerance_mm,
        ambiguity_band_mm=policy.ambiguity_band_mm,
    )
    scenario = handle.context.scenario(
        loaded.counterexample.scenario_q, loaded.counterexample.scenario_delta_mm
    )
    measurer = (measurer_factory or pipeline.Measurer)(handle)
    try:
        replayed = results.evaluate(handle.context, scenario, measurer, settings, handle.reference)
    finally:
        measurer.close()
    stored = loaded.result
    stored_distance = stored.minimum_distance_mm
    replayed_distance = replayed.minimum_distance_mm
    difference = (
        abs(replayed_distance - stored_distance)
        if replayed_distance is not None and stored_distance is not None
        else None
    )
    return ReplayComparison(
        bundle=loaded,
        replayed=replayed,
        stored_verdict=stored.requirement_verdict,
        replayed_verdict=replayed.requirement_verdict,
        stored_distance_mm=stored_distance,
        replayed_distance_mm=replayed_distance,
        distance_difference_mm=difference,
        tolerance_mm=policy.distance_tolerance_mm,
        verdict_match=replayed.requirement_verdict == stored.requirement_verdict,
        numerical_match=difference is not None and difference <= policy.distance_tolerance_mm,
    )


def scope_statement(pair: tuple[str, str]) -> str:
    return (
        f"Replayed the stored scenario for the pair {pair[0]}/{pair[1]} only. Nothing else was "
        "checked: no other pairs, poses, deviations or assemblies."
    )


def comparison_document(comparison: ReplayComparison) -> dict[str, object]:
    """The JSON replay report. Values come from the stored and replayed results."""
    stored = comparison.bundle
    return {
        "replay": comparison.reason,
        "matched": comparison.matched,
        "assembly_id": stored.result.assembly_id,
        "source_kind": stored.provenance.kind,
        "scenario_q": stored.counterexample.scenario_q,
        "scenario_delta_mm": stored.counterexample.scenario_delta_mm,
        "stored_verdict": comparison.stored_verdict,
        "replayed_verdict": comparison.replayed_verdict,
        "verdict_match": comparison.verdict_match,
        "stored_distance_mm": comparison.stored_distance_mm,
        "replayed_distance_mm": comparison.replayed_distance_mm,
        "distance_difference_mm": comparison.distance_difference_mm,
        "distance_tolerance_mm": comparison.tolerance_mm,
        "numerical_match": comparison.numerical_match,
        "reference_source": comparison.replayed.reference_source,
        "checked_pair": list(stored.result.checked_pair),
        "scope": scope_statement(stored.result.checked_pair),
    }
