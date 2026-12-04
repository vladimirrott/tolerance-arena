# SPDX-License-Identifier: EUPL-1.2
"""The analyze routes of the local API: the mechanism catalog and the assembly runs.

``GET /api/v1/mechanisms`` lists what the browser can analyze: the built-in rotating pin, the three
mechanism families at their planted parameters and the STEP samples with their sidecars. Every
declared value (pair, requirement, joint, deviation, parameter bounds) is read from the family
table or the sidecar. Nothing is typed in here.

``POST /api/v1/runs`` with ``"kind": "assembly"`` starts one analysis of one mechanism: a single
pose (``verify``), a grid (``sweep``) or a bounded search (``search``). The runner calls the same
functions as ``arena assembly verify``, ``sweep`` and ``search`` (``assembly.results``,
``assembly.pipeline``, ``assembly.bundle``), so the browser and the terminal share one measurement
path, the supervised kernel child with its deadline and the search ledger. The client names a
mechanism by id. It never names a path: a sidecar is found only through the catalog.

The heavy modules (the kernel, the family builders) load inside functions, so importing the API
costs what it cost before.
"""

from __future__ import annotations

import copy
import math
import re
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

from tolerance_arena import evidence, hashing, search, verify
from tolerance_arena import ledger as lg
from tolerance_arena import models as m
from tolerance_arena.assembly import results, sidecar
from tolerance_arena.assembly import types as t

PIN_ID = "rotating-pin"
ANALYSES = ("verify", "sweep", "search")
PIN_ANALYSES = ("verify", "search")
STRATEGIES = ("seeded", "sobol", "differential-evolution")
MAX_SEARCH_BUDGET = 500
MAX_SEED = 0xFFFFFFFF
Q_COUNT_RANGE = (2, 9)
DELTA_COUNT_RANGE = (1, 5)
MAX_GRID_POINTS = 40
SEARCH_WALL_TIME_S = 900.0
DEFAULT_BUDGET = 100
DEFAULT_SEED = 42
DEFAULT_Q_COUNT = 4
DEFAULT_DELTA_COUNT = 3
SAMPLE_SUFFIX = ".assembly.yaml"
SAMPLE_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,40}\Z")
MESSAGE_LIMIT = 200
_PATH = re.compile(r"(?:[A-Za-z]:)?(?:[/\\][\w.\-~ ]+){2,}")


class Refusal(Exception):
    """A request the analyze routes refuse. It carries the HTTP status and an error code."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


class RunCancelled(Exception):
    """Raised by the counting measure function once the run's cancel flag is set."""


def safe_message(text: object, *, limit: int = MESSAGE_LIMIT) -> str:
    """Printable ASCII, no filesystem path, cut to ``limit``. Error text reaches the browser."""
    return verify.printable_ascii(_PATH.sub("<path>", str(text)), limit=limit)


def _plain_number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _plain_int(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


# --- the catalog ----------------------------------------


@dataclass(frozen=True)
class Mechanism:
    """One entry of the catalog: the public document and what the runner needs."""

    id: str
    kind: str
    document: Mapping[str, Any]
    q_range: tuple[float, float]
    delta_range: tuple[float, float]
    analyses: tuple[str, ...]
    sidecar: Path | None = field(default=None, compare=False)


def _title(identifier: str) -> str:
    text = identifier.replace("-", " ")
    return text[:1].upper() + text[1:]


def _document(
    *,
    identifier: str,
    kind: str,
    summary: str,
    pair: tuple[str, str],
    requirement_id: str,
    minimum_mm: float,
    joint: Mapping[str, Any],
    deviation_id: str,
    delta_range: tuple[float, float],
    analyses: tuple[str, ...],
    extra: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    document: dict[str, Any] = {
        "id": identifier,
        "kind": kind,
        "title": _title(identifier),
        "summary": summary,
        "checked_pair": list(pair),
        "requirement": {
            "id": requirement_id,
            "type": "minimum_clearance",
            "parts": list(pair),
            "minimum_mm": minimum_mm,
            "text": f"{pair[0]}-{pair[1]} gap >= {minimum_mm:g} mm",
        },
        "joint": dict(joint),
        "deviation": {"id": deviation_id, "range_mm": list(delta_range)},
        "length_unit": "mm",
        "analyses": list(analyses),
    }
    document.update(extra or {})
    return document


def _pin_entry() -> Mechanism:
    spec = m.fixture_spec()
    joint, deviation, requirement = spec.joints[0], spec.uncertainties[0], spec.requirements[0]
    q_range = (float(joint.limits_deg[0]), float(joint.limits_deg[1]))
    delta_range = (float(deviation.bounds[0]), float(deviation.bounds[1]))
    document = _document(
        identifier=PIN_ID,
        kind="fixture",
        summary="A pin turns on a hinge toward a fixed obstacle. This is the built-in fixture.",
        pair=verify.CHECKED_PAIR,
        requirement_id=requirement.id,
        minimum_mm=float(requirement.minimum_mm),
        joint={"id": joint.id, "kind": "revolute", "unit": "deg", "range": list(q_range)},
        deviation_id=deviation.id,
        delta_range=delta_range,
        analyses=PIN_ANALYSES,
    )
    return Mechanism(PIN_ID, "fixture", document, q_range, delta_range, PIN_ANALYSES)


def _family_entry(family_id: str) -> Mechanism:
    from tolerance_arena.assembly import families

    chosen = families.family(family_id)
    planted = families.planted(family_id)
    assembly = families.build(family_id, dict(planted.params))
    joint, deviation, requirement = assembly.joint, assembly.deviation, assembly.requirement
    unit = "deg" if joint.kind == "revolute" else "mm"
    parameters = [
        {
            "name": parameter.name,
            "value": planted.params[parameter.name],
            "unit": parameter.unit,
            "low": parameter.low,
            "high": parameter.high,
            "description": parameter.description,
        }
        for parameter in chosen.parameters
    ]
    q_range = (float(joint.range[0]), float(joint.range[1]))
    delta_range = (float(deviation.range_mm[0]), float(deviation.range_mm[1]))
    document = _document(
        identifier=family_id,
        kind="family",
        summary=chosen.summary,
        pair=requirement.parts,
        requirement_id=requirement.id,
        minimum_mm=requirement.minimum_mm,
        joint={"id": joint.id, "kind": joint.kind, "unit": unit, "range": list(q_range)},
        deviation_id=deviation.id,
        delta_range=delta_range,
        analyses=ANALYSES,
        extra={"parameters": parameters, "family_version": chosen.version},
    )
    return Mechanism(family_id, "family", document, q_range, delta_range, ANALYSES)


def _sample_entry(path: Path, identifier: str) -> Mechanism | None:
    try:
        declared = sidecar.parse_sidecar_bytes(path.read_bytes())
    except (OSError, sidecar.SidecarError):
        return None
    joint, deviation, requirement = declared.joint, declared.deviation, declared.requirement
    unit = "deg" if joint.kind == "revolute" else "mm"
    files: list[str] = []
    for part in declared.parts:
        if part.file not in files:
            files.append(part.file)
    q_range = (float(joint.range[0]), float(joint.range[1]))
    delta_range = (float(deviation.range_mm[0]), float(deviation.range_mm[1]))
    document = _document(
        identifier=identifier,
        kind="step-sample",
        summary=f"A STEP assembly read from its sidecar ({path.name}).",
        pair=requirement.parts,
        requirement_id=requirement.id,
        minimum_mm=requirement.minimum_mm,
        joint={"id": joint.id, "kind": joint.kind, "unit": unit, "range": list(q_range)},
        deviation_id=deviation.id,
        delta_range=delta_range,
        analyses=ANALYSES,
        extra={
            "step_files": files,
            "sidecar_file": path.name,
            "parts": [{"id": part.id, "file": part.file} for part in declared.parts],
        },
    )
    return Mechanism(identifier, "step-sample", document, q_range, delta_range, ANALYSES, path)


class Catalog:
    """The mechanisms a client may name. Built once, on first use."""

    def __init__(self, samples_dir: str | Path | None) -> None:
        self._samples_dir = Path(samples_dir) if samples_dir is not None else None
        self._entries: dict[str, Mechanism] | None = None
        self._lock = threading.Lock()

    def _build(self) -> dict[str, Mechanism]:
        from tolerance_arena.assembly import families

        entries: dict[str, Mechanism] = {PIN_ID: _pin_entry()}
        for family_id in families.family_ids():
            entries[family_id] = _family_entry(family_id)
        folder = self._samples_dir
        if folder is not None and folder.is_dir() and not folder.is_symlink():
            for path in sorted(folder.glob(f"*{SAMPLE_SUFFIX}"), key=lambda p: p.name):
                identifier = path.name.removesuffix(SAMPLE_SUFFIX)
                if path.is_symlink() or not path.is_file() or identifier in entries:
                    continue
                if SAMPLE_ID.fullmatch(identifier) is None:
                    continue
                entry = _sample_entry(path, identifier)
                if entry is not None:
                    entries[identifier] = entry
        return entries

    def entries(self) -> dict[str, Mechanism]:
        with self._lock:
            if self._entries is None:
                self._entries = self._build()
            return self._entries

    def documents(self) -> list[dict[str, Any]]:
        return [copy.deepcopy(dict(entry.document)) for entry in self.entries().values()]

    def get(self, mechanism_id: object) -> Mechanism | None:
        if type(mechanism_id) is not str or SAMPLE_ID.fullmatch(mechanism_id) is None:
            return None
        return self.entries().get(mechanism_id)


# --- request parsing ----------------------------------------


def linspace(low: float, high: float, count: int) -> list[float]:
    """``count`` values from ``low`` to ``high``, both ends exact. One value is the midpoint."""
    if count == 1:
        return [low + (high - low) / 2.0]
    step = (high - low) / (count - 1)
    values = [low + index * step for index in range(count)]
    values[-1] = high
    return [0.0 if value == 0.0 else value for value in values]


def limits_document() -> dict[str, Any]:
    """The limits the refusals enforce and the defaults the form starts from."""
    return {
        "q_count": list(Q_COUNT_RANGE),
        "delta_count": list(DELTA_COUNT_RANGE),
        "max_grid_points": MAX_GRID_POINTS,
        "budget": [1, MAX_SEARCH_BUDGET],
        "seed": [0, MAX_SEED],
        "strategies": list(STRATEGIES),
        "defaults": {
            "budget": DEFAULT_BUDGET,
            "seed": DEFAULT_SEED,
            "strategy": "seeded",
            "q_count": DEFAULT_Q_COUNT,
            "delta_count": DEFAULT_DELTA_COUNT,
        },
    }


def parse_search_fields(payload: Mapping[str, object]) -> dict[str, object]:
    """Budget, seed and strategy of a search, each checked against its limit."""
    budget = _plain_int(payload.get("budget"))
    if budget is None or not 1 <= budget <= MAX_SEARCH_BUDGET:
        raise Refusal(
            422, "invalid_budget", f"budget must be an integer from 1 to {MAX_SEARCH_BUDGET}"
        )
    seed = _plain_int(payload.get("seed"))
    if seed is None or not 0 <= seed <= MAX_SEED:
        raise Refusal(422, "invalid_seed", f"seed must be an integer from 0 to {MAX_SEED}")
    strategy = payload.get("strategy")
    if type(strategy) is not str or strategy not in STRATEGIES:
        raise Refusal(422, "invalid_strategy", f"strategy must be one of {', '.join(STRATEGIES)}")
    return {"budget": budget, "seed": seed, "strategy": strategy}


def parse_assembly_request(
    payload: Mapping[str, object], catalog: Catalog
) -> tuple[Mechanism, dict[str, object]]:
    """The mechanism and the normalized request of an assembly run, or a ``Refusal``."""
    mechanism = catalog.get(payload.get("mechanism"))
    if mechanism is None:
        raise Refusal(422, "unknown_mechanism", "the mechanism is not in the catalog")
    analysis = payload.get("analysis")
    if type(analysis) is not str or analysis not in ANALYSES:
        raise Refusal(422, "invalid_request", "analysis must be verify, sweep or search")
    if analysis not in mechanism.analyses:
        raise Refusal(
            422, "unsupported_analysis", f"{mechanism.id} does not offer a {analysis} analysis"
        )
    fields = {
        "verify": {"q", "delta_mm"},
        "sweep": {"q_count", "delta_count"},
        "search": {"budget", "seed", "strategy"},
    }[analysis]
    if set(payload) != {"kind", "mechanism", "analysis"} | fields:
        raise Refusal(
            422,
            "invalid_request",
            f"a {analysis} run needs kind, mechanism, analysis and " + ", ".join(sorted(fields)),
        )
    request: dict[str, object] = {"mechanism": mechanism.id, "analysis": analysis}
    if analysis == "verify":
        q, delta = _plain_number(payload["q"]), _plain_number(payload["delta_mm"])
        unit = mechanism.document["joint"]["unit"]
        if q is None or not mechanism.q_range[0] <= q <= mechanism.q_range[1]:
            raise Refusal(
                422,
                "invalid_pose",
                f"the joint value must be a number from {mechanism.q_range[0]:g} "
                f"to {mechanism.q_range[1]:g} {unit}",
            )
        if delta is None or not mechanism.delta_range[0] <= delta <= mechanism.delta_range[1]:
            raise Refusal(
                422,
                "invalid_pose",
                f"the deviation must be a number from {mechanism.delta_range[0]:g} "
                f"to {mechanism.delta_range[1]:g} mm",
            )
        request.update({"q": q, "delta_mm": delta})
    elif analysis == "sweep":
        q_count, delta_count = _plain_int(payload["q_count"]), _plain_int(payload["delta_count"])
        if q_count is None or not Q_COUNT_RANGE[0] <= q_count <= Q_COUNT_RANGE[1]:
            raise Refusal(
                422,
                "invalid_grid",
                f"q_count must be an integer from {Q_COUNT_RANGE[0]} to {Q_COUNT_RANGE[1]}",
            )
        if delta_count is None or not DELTA_COUNT_RANGE[0] <= delta_count <= DELTA_COUNT_RANGE[1]:
            raise Refusal(
                422,
                "invalid_grid",
                "delta_count must be an integer from "
                f"{DELTA_COUNT_RANGE[0]} to {DELTA_COUNT_RANGE[1]}",
            )
        if q_count * delta_count > MAX_GRID_POINTS:
            raise Refusal(422, "invalid_grid", f"the grid may hold at most {MAX_GRID_POINTS} poses")
        request.update(
            {
                "q_count": q_count,
                "delta_count": delta_count,
                "q_values": linspace(*mechanism.q_range, q_count),
                "delta_values_mm": linspace(*mechanism.delta_range, delta_count),
            }
        )
    else:
        request.update(parse_search_fields(payload))
    return mechanism, request


def planned_poses(request: Mapping[str, object]) -> int | None:
    analysis = request.get("analysis")
    if analysis == "verify":
        return 1
    if analysis == "sweep":
        return cast(int, request["q_count"]) * cast(int, request["delta_count"])
    return None


# --- progress and records ----------------------------------------


class Progress:
    """Counts measure calls and publishes the count in the run record."""

    def __init__(self, registry: Any, run: Any, planned: int | None, budget: int | None) -> None:
        self._registry = registry
        self._run = run
        self._planned = planned
        self._budget = budget
        self._measured = 0
        self._lock = threading.Lock()

    def document(self) -> dict[str, int | None]:
        return {"measured": self._measured, "planned": self._planned, "budget": self._budget}

    def publish(self) -> None:
        self._registry.update(self._run.run_id, progress=self.document())

    def wrap(self, measure: Callable[[Any], Any], *, stop_on_cancel: bool) -> Callable[[Any], Any]:
        def counted(scenario: Any) -> Any:
            if stop_on_cancel and self._run.cancel_event.is_set():
                raise RunCancelled()
            try:
                return measure(scenario)
            finally:
                with self._lock:
                    self._measured += 1
                    self.publish()

        return counted


def run_identity(record: Mapping[str, Any]) -> tuple[str, str | None]:
    """The mechanism id and the analysis of a stored run, whichever kind wrote it."""
    kind = record.get("kind")
    request = record.get("request")
    if kind == "assembly" and isinstance(request, Mapping):
        return str(request.get("mechanism")), cast("str | None", request.get("analysis"))
    return PIN_ID, cast("str | None", kind)


def write_json(path: Path, value: object) -> None:
    payload = hashing.canonical_bytes(value)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_bytes(payload)
    temporary.replace(path)


def read_json(path: Path) -> Any:
    import json

    def reject(name: str) -> Any:
        raise ValueError(f"non-finite JSON constant {name}")

    return json.loads(path.read_text(encoding="utf-8"), parse_constant=reject)


def _plain_file(path: Path) -> bool:
    return path.is_file() and not path.is_symlink()


def stored_result(directory: Path) -> results.AssemblyClearanceResult | None:
    """The focus result of a pose or sweep run, or ``None`` when it is missing or invalid."""
    path = directory / "result.json"
    if not _plain_file(path):
        return None
    try:
        return results.AssemblyClearanceResult.model_validate(read_json(path))
    except (OSError, ValueError, TypeError):
        return None


def _focus(points: tuple[results.AssemblyClearanceResult, ...]) -> results.AssemblyClearanceResult:
    """The violated pose with the smallest gap, else the smallest gap, else the first pose."""

    def key(point: results.AssemblyClearanceResult) -> tuple[int, float]:
        distance = point.minimum_distance_mm
        return (
            0 if point.requirement_verdict == "violated" else 1,
            math.inf if distance is None else distance,
        )

    return min(points, key=key)


def _finding(result: results.AssemblyClearanceResult, result_id: str | None) -> dict[str, Any]:
    return {
        "scenario": {
            "q": result.scenario.q,
            "delta_mm": result.scenario.delta_mm,
            "joint_unit": result.joint_unit,
        },
        "verdict": result.requirement_verdict,
        "distance_mm": result.minimum_distance_mm,
        "threshold_mm": result.minimum_clearance_mm,
        "witness_points_mm": (
            [list(point) for point in result.witness_points_mm]
            if result.witness_points_mm is not None
            else None
        ),
        "reason_codes": list(result.reason_codes),
        "result_id": result_id,
    }


def findings_document(directory: Path, record: Mapping[str, Any]) -> dict[str, Any]:
    """The findings of an assembly run, read from the stored evidence. Raises ``Refusal``."""
    analysis = run_identity(record)[1]
    base = {
        "run_id": record.get("run_id"),
        "status": record.get("status"),
        "conclusion": record.get("conclusion"),
        "scope": record.get("scope"),
        "grid": None,
        "focus": None,
    }
    if analysis == "search":
        path = directory / "ledger.json"
        try:
            book = lg.SearchLedger.open(path) if _plain_file(path) else None
        except (OSError, ValueError):
            book = None
        if book is None:
            raise Refusal(409, "evidence_missing", "ledger.json is missing or invalid")
        found: list[dict[str, Any]] = []
        for stored in book.findings():
            try:
                confirmation = results.AssemblyClearanceResult.model_validate(
                    stored["confirmation"]
                )
            except (KeyError, ValueError, TypeError):
                raise Refusal(409, "evidence_invalid", "a stored finding is invalid") from None
            found.append(_finding(confirmation, hashing.canonical_sha256(confirmation)))
        best = min(
            found,
            key=lambda item: math.inf if item["distance_mm"] is None else item["distance_mm"],
            default=None,
        )
        return {**base, "findings": found, "focus": best}
    focus = stored_result(directory)
    if focus is None:
        raise Refusal(409, "evidence_missing", "result.json is missing or invalid")
    if analysis == "verify":
        shown = _finding(focus, record.get("result_id"))
        violated = focus.requirement_verdict == "violated"
        return {**base, "findings": [shown] if violated else [], "focus": shown}
    sweep_path = directory / "sweep.json"
    try:
        swept = (
            results.AssemblySweepResult.model_validate(read_json(sweep_path))
            if _plain_file(sweep_path)
            else None
        )
    except (OSError, ValueError, TypeError):
        swept = None
    if swept is None:
        raise Refusal(409, "evidence_missing", "sweep.json is missing or invalid")
    grid = {
        "joint_unit": swept.joint_unit,
        "q_values": list(swept.q_values),
        "delta_values_mm": list(swept.delta_values_mm),
        "cells": [
            {
                "q": point.scenario.q,
                "delta_mm": point.scenario.delta_mm,
                "verdict": point.requirement_verdict,
                "distance_mm": point.minimum_distance_mm,
            }
            for point in swept.results
        ],
    }
    found = [
        _finding(point, hashing.canonical_sha256(point))
        for point in swept.results
        if point.requirement_verdict == "violated"
    ]
    shown = _finding(focus, hashing.canonical_sha256(focus))
    return {**base, "grid": grid, "findings": found, "focus": shown}


# --- the runner ----------------------------------------

Exporter = Callable[[Any, float, float, Path], dict[str, str]]
MeasurerFactory = Callable[[Any], Any]
BUNDLE_ARTIFACTS = {
    "evidence-manifest.json": "bundle/manifest.json",
    "counterexample.json": "bundle/counterexample.json",
    "result.json": "bundle/result.json",
    "scenario.json": "bundle/scenario.json",
    "bundle-specification.json": "bundle/specification.json",
    "provenance.json": "bundle/provenance.json",
    "events.jsonl": "bundle/events.jsonl",
    "report.md": "bundle/report.md",
}


def summary_document(
    *,
    poses: int,
    measured: int,
    kernel_failures: int,
    violated: int | None,
    indeterminate: int | None,
    satisfied: int | None,
    minimum_gap_mm: float | None,
    threshold_mm: float,
    native_error: str | None = None,
    native_detail: str | None = None,
) -> dict[str, Any]:
    """The totals of a finished run.

    ``poses`` counts what the run asked for: a pose, a grid point or an evaluation credit. A search
    also spends credits on confirmations and on queries that failed, so ``measured`` (poses with a
    measured gap) and ``kernel_failures`` (queries that returned no gap) say what came back.
    """
    return {
        "poses": poses,
        "measured": measured,
        "kernel_failures": kernel_failures,
        "violated": violated,
        "indeterminate": indeterminate,
        "satisfied": satisfied,
        "minimum_gap_mm": minimum_gap_mm,
        "threshold_mm": threshold_mm,
        "native_error": native_error,
        "native_detail": native_detail,
    }


def ledger_measurements(book: lg.SearchLedger) -> tuple[int, int]:
    """(poses the kernel measured, kernel queries that failed) over the ledger of one search.

    A cache hit makes no query and a confirmation measures a pose that is already counted, so
    neither is a measured pose. A retry that answers counts for the pose it stands for.
    """
    measured = 0
    failed = 0
    for entry in book.entries():
        if entry.kind != "evaluation" or entry.cache_hit or entry.result is None:
            continue
        if entry.result.get("native_error") is not None:
            failed += 1
        elif not entry.confirmation:
            measured += 1
    return measured, failed


class AssemblyRunner:
    """Runs one assembly analysis on the run's own thread and records the evidence."""

    def __init__(
        self,
        registry: Any,
        catalog: Catalog,
        *,
        exporter: Exporter,
        measurer_factory: MeasurerFactory | None = None,
        reader: sidecar.Reader | None = None,
    ) -> None:
        self.registry = registry
        self.catalog = catalog
        self.exporter = exporter
        self.measurer_factory = measurer_factory
        self.reader = reader

    # -- helpers

    def open_handle(self, mechanism: Mechanism) -> Any:
        from tolerance_arena.assembly import families, pipeline

        if mechanism.kind == "family":
            return pipeline.open_family(mechanism.id, dict(families.planted(mechanism.id).params))
        if mechanism.sidecar is None:
            raise pipeline.SourceError("refused: this mechanism has no assembly source")
        return pipeline.open_sidecar(mechanism.sidecar, self.reader)

    def _measurer(self, handle: Any) -> Any:
        if self.measurer_factory is not None:
            return self.measurer_factory(handle)
        from tolerance_arena.assembly import pipeline

        return pipeline.Measurer(handle)

    def _export(
        self, run: Any, handle: Any, focus: results.AssemblyClearanceResult
    ) -> tuple[dict[str, str], str | None]:
        from tolerance_arena import meshes
        from tolerance_arena.assembly import pose
        from tolerance_arena.kernel_types import FixtureError, NativeQueryError

        if focus.minimum_distance_mm is None:
            return {}, None
        try:
            return (
                self.exporter(handle, focus.scenario.q, focus.scenario.delta_mm, run.directory),
                None,
            )
        except (
            FixtureError,
            NativeQueryError,
            meshes.MeshExportError,
            pose.PoseError,
            t.AssemblyError,
            OSError,
            ValueError,
        ) as exc:
            return {}, safe_message(exc)

    # -- the thread

    def run(self, run: Any) -> None:
        run_id = run.run_id
        try:
            if run.cancel_event.is_set():
                self.registry.update(run_id, status="cancelled")
                return
            request = run.snapshot()["request"]
            mechanism = self.catalog.get(request["mechanism"])
            if mechanism is None:
                raise Refusal(422, "unknown_mechanism", "the mechanism is not in the catalog")
            handle = self.open_handle(mechanism)
            measurer = self._measurer(handle)
            try:
                analysis = request["analysis"]
                if analysis == "verify":
                    self._verify(run, handle, measurer, request)
                elif analysis == "sweep":
                    self._sweep(run, handle, measurer, request)
                else:
                    self._search(run, handle, measurer, request)
            finally:
                measurer.close()
        except RunCancelled:
            self.registry.update(run_id, status="cancelled")
        except Exception as exc:  # noqa: BLE001 - a run failure is recorded, never raised
            self.registry.update(
                run_id,
                status="failed",
                error={
                    "code": "run_failed",
                    "message": safe_message(f"{type(exc).__name__}: {exc}"),
                },
            )

    def _verify(self, run: Any, handle: Any, measurer: Any, request: Mapping[str, Any]) -> None:
        context = handle.context
        progress = Progress(self.registry, run, 1, None)
        progress.publish()
        scenario = context.scenario(request["q"], request["delta_mm"])
        counted = progress.wrap(measurer, stop_on_cancel=True)
        result = results.evaluate(context, scenario, counted, context.settings(), handle.reference)
        write_json(run.directory / "result.json", result)
        artifacts = {"run.json": "run.json", "result.json": "result.json"}
        exported, mesh_error = self._export(run, handle, result)
        artifacts.update(exported)
        self.registry.update(
            run_id := run.run_id,
            status="completed",
            verdict=result.requirement_verdict,
            result_id=hashing.canonical_sha256(result),
            conclusion=verify.aggregate_conclusion([result.requirement_verdict]),
            scope=results.scope_text(context.pair_label()),
            summary=summary_document(
                poses=1,
                measured=int(result.native_error is None),
                kernel_failures=int(result.native_error is not None),
                violated=int(result.requirement_verdict == "violated"),
                indeterminate=int(result.requirement_verdict == "indeterminate"),
                satisfied=int(result.requirement_verdict == "satisfied"),
                minimum_gap_mm=result.minimum_distance_mm,
                threshold_mm=result.minimum_clearance_mm,
                native_error=result.native_error,
                native_detail=result.native_detail,
            ),
            artifacts=artifacts,
            mesh_error=mesh_error,
        )
        del run_id

    def _sweep(self, run: Any, handle: Any, measurer: Any, request: Mapping[str, Any]) -> None:
        context = handle.context
        planned = planned_poses(request)
        progress = Progress(self.registry, run, planned, None)
        progress.publish()
        counted = progress.wrap(measurer, stop_on_cancel=True)
        swept = results.sweep(
            context,
            request["q_values"],
            request["delta_values_mm"],
            counted,
            context.settings(),
            handle.reference,
        )
        focus = _focus(swept.results)
        write_json(run.directory / "sweep.json", swept)
        write_json(run.directory / "result.json", focus)
        artifacts = {
            "run.json": "run.json",
            "sweep.json": "sweep.json",
            "result.json": "result.json",
        }
        exported, mesh_error = self._export(run, handle, focus)
        artifacts.update(exported)
        self.registry.update(
            run.run_id,
            status="completed",
            verdict=focus.requirement_verdict,
            result_id=hashing.canonical_sha256(focus),
            conclusion=swept.campaign_conclusion,
            scope=swept.scope_statement,
            summary=summary_document(
                poses=swept.points_evaluated,
                measured=sum(point.native_error is None for point in swept.results),
                kernel_failures=sum(point.native_error is not None for point in swept.results),
                violated=swept.violated,
                indeterminate=swept.indeterminate,
                satisfied=swept.satisfied,
                minimum_gap_mm=swept.minimum_measured_distance_mm,
                threshold_mm=swept.settings.minimum_clearance_mm,
            ),
            artifacts=artifacts,
            mesh_error=mesh_error,
        )

    def _search(self, run: Any, handle: Any, measurer: Any, request: Mapping[str, Any]) -> None:
        from tolerance_arena.assembly import bundle, pipeline

        context = handle.context
        budget = search.SearchBudget(
            max_evaluations=cast(int, request["budget"]),
            seed=cast(int, request["seed"]),
            strategy=cast(search.Strategy, request["strategy"]),
            max_wall_time_s=SEARCH_WALL_TIME_S,
        )
        progress = Progress(self.registry, run, None, budget.max_evaluations)
        progress.publish()
        counted = progress.wrap(measurer, stop_on_cancel=False)
        book = lg.SearchLedger.create(run.directory / "ledger.json", budget.max_evaluations)
        outcome = pipeline.run_search(
            context,
            handle.reference,
            counted,
            budget,
            book,
            should_stop=run.cancel_event.is_set,
        )
        artifacts = {"run.json": "run.json", "ledger.json": "ledger.json"}
        result_id: str | None = None
        verdict: str | None = None
        mesh_error: str | None = None
        minimum_gap: float | None = None
        if outcome.findings:
            best = min(
                outcome.findings,
                key=lambda finding: (
                    finding.confirmation.minimum_distance_mm
                    if finding.confirmation.minimum_distance_mm is not None
                    else math.inf
                ),
            )
            written = bundle.write_bundle(
                run.directory / "bundle",
                handle=handle,
                result=best.confirmation,
                outcome=outcome,
                command="arena serve: bounded assembly search",
            )
            artifacts.update(BUNDLE_ARTIFACTS)
            result_id = written.manifest.result_id
            verdict = best.confirmation.requirement_verdict
            minimum_gap = best.confirmation.minimum_distance_mm
            exported, mesh_error = self._export(run, handle, best.confirmation)
            artifacts.update(exported)
        status = "cancelled" if outcome.status == "cancelled" else "completed"
        measured, kernel_failures = ledger_measurements(book)
        self.registry.update(
            run.run_id,
            status=status,
            verdict=verdict,
            result_id=result_id,
            conclusion=outcome.conclusion,
            scope=outcome.scope_statement,
            search_status=outcome.status,
            summary=summary_document(
                poses=outcome.evaluations,
                measured=measured,
                kernel_failures=kernel_failures,
                violated=len(outcome.findings),
                indeterminate=None,
                satisfied=None,
                minimum_gap_mm=minimum_gap,
                threshold_mm=context.minimum_mm,
            ),
            artifacts=artifacts,
            mesh_error=mesh_error,
        )

    # -- replay

    def replay(self, run: Any) -> dict[str, Any]:
        """Measure the stored pose again and compare. Raises ``Refusal`` when nothing is stored."""
        from tolerance_arena.assembly import bundle, pipeline
        from tolerance_arena.assembly import replay as bundle_replay

        record = run.snapshot()
        request = record["request"]
        if request["analysis"] == "search":
            directory = run.directory / "bundle"
            if not directory.is_dir() or directory.is_symlink():
                raise Refusal(409, "not_replayable", "this search wrote no counterexample")
            try:
                comparison = bundle_replay.replay_bundle(
                    directory, reader=self.reader, measurer_factory=self._measurer
                )
            except (bundle.BundleError, pipeline.SourceError, OSError, ValueError) as exc:
                raise Refusal(409, "not_replayable", safe_message(exc)) from None
            document = bundle_replay.comparison_document(comparison)
            document["result_id"] = comparison.bundle.manifest.result_id
            return document
        stored = stored_result(run.directory)
        if stored is None:
            raise Refusal(409, "not_replayable", "this run has no stored result")
        mechanism = self.catalog.get(request["mechanism"])
        if mechanism is None:
            raise Refusal(409, "not_replayable", "the mechanism is no longer in the catalog")
        try:
            handle = self.open_handle(mechanism)
            measurer = self._measurer(handle)
            try:
                context = handle.context
                again = results.evaluate(
                    context,
                    context.scenario(stored.scenario.q, stored.scenario.delta_mm),
                    measurer,
                    stored.settings,
                    handle.reference,
                )
            finally:
                measurer.close()
        except (pipeline.SourceError, verify.InvalidScenario, t.AssemblyError, OSError) as exc:
            raise Refusal(409, "not_replayable", safe_message(exc)) from None
        tolerance = evidence.REPLAY_TOLERANCE_MM
        difference = (
            abs(again.minimum_distance_mm - stored.minimum_distance_mm)
            if again.minimum_distance_mm is not None and stored.minimum_distance_mm is not None
            else None
        )
        verdict_match = again.requirement_verdict == stored.requirement_verdict
        numerical_match = difference is not None and difference <= tolerance
        matched = verdict_match and numerical_match
        if matched:
            reason = "match"
        elif not verdict_match and not numerical_match:
            reason = "verdict and numerical mismatch"
        elif not verdict_match:
            reason = "verdict mismatch"
        else:
            reason = "numerical mismatch"
        return {
            "replay": reason,
            "matched": matched,
            "result_id": record.get("result_id"),
            "stored_verdict": stored.requirement_verdict,
            "replayed_verdict": again.requirement_verdict,
            "stored_distance_mm": stored.minimum_distance_mm,
            "replayed_distance_mm": again.minimum_distance_mm,
            "distance_difference_mm": difference,
            "distance_tolerance_mm": tolerance,
            "checked_pair": list(stored.checked_pair),
            "scope": bundle_replay.scope_statement(stored.checked_pair),
        }
