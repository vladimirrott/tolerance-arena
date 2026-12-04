# SPDX-License-Identifier: EUPL-1.2
"""The local HTTP API and run registry (issue 11).

The issue says "FastAPI routes". This repository has no FastAPI in ``uv.lock`` and the engine must
install and run offline, so the decided reading is a standard library
``http.server.ThreadingHTTPServer`` bound to ``127.0.0.1`` that calls framework-free handlers.
A handler takes decoded JSON and returns a status and a JSON body, the shape
``omissions_api.py`` uses. No dependency is added. The two omission routes are mounted here.

Routes under ``/api/v1``:

- ``GET /mechanisms`` lists what the browser can analyze (``api_analyze.py``).
- ``GET /runs`` lists the stored runs, newest first.
- ``POST /runs`` starts a fixture verification, a bounded search for a specification or, with
  ``"kind": "assembly"``, one analysis (pose, sweep or search) of a catalog mechanism.
- ``GET /runs/<id>/status`` and ``GET /runs/<id>/findings`` read the stored evidence.
- ``POST /runs/<id>/replay`` and ``POST /runs/<id>/cancel``.
- ``GET /runs/<id>/artifacts/<name>`` serves only a listed file inside the run directory.
- ``POST /evaluate`` returns the verifier's typed result for one pose.

Evidence files are the only store. A new server rebuilds its run list from the run directory.
The server sends no ``Access-Control-Allow-Origin`` header, checks Host and Origin, caps the
request body and accepts no websocket.
"""

from __future__ import annotations

import copy
import json
import math
import mimetypes
import re
import sys
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path, PurePosixPath
from typing import Any, cast
from urllib.parse import unquote, urlsplit

from tolerance_arena import (
    api_adversary,
    api_analyze,
    evidence,
    hashing,
    meshes,
    omissions_api,
    replay,
    search,
    verify,
)
from tolerance_arena import ledger as lg
from tolerance_arena import models as m
from tolerance_arena.bindings import realize
from tolerance_arena.fixture import build_realized
from tolerance_arena.kernel_types import FixtureError
from tolerance_arena.oracle import ANGLE_RANGE_DEG, OFFSET_RANGE_MM
from tolerance_arena.worker import CadWorker

HOST = "127.0.0.1"
DEFAULT_PORT = 8765
MAX_BODY_BYTES = 256 * 1024
EVALUATE_RATE_PER_SECOND = 200.0
EVALUATE_BURST = 200.0
RUNS_ROUTE = "/api/v1/runs"
MECHANISMS_ROUTE = "/api/v1/mechanisms"
DETERMINISM_ROUTE = "/api/v1/determinism"
ADVERSARY_ROUTE = "/api/v1/adversary"
RUN_KINDS = frozenset({"verify", "search", "assembly"})
EVALUATE_ROUTE = "/api/v1/evaluate"
RUN_ID = re.compile(r"run-[0-9a-f]{12}\Z")
ARTIFACT_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z")
TERMINAL_STATUSES = frozenset({"completed", "cancelled", "failed", "interrupted"})
JSON_CONTENT_TYPE = "application/json; charset=utf-8"

Measure = verify.MeasureFn
Exporter = Callable[[Path, float, float], dict[str, str]]


@dataclass(frozen=True)
class FileResponse:
    """A listed artifact. The HTTP layer writes the bytes; handlers stay JSON-shaped."""

    status: int
    content: bytes
    content_type: str


Response = omissions_api.ApiResponse | FileResponse


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _reject_constant(name: str) -> Any:
    raise ValueError(f"non-finite JSON constant {name}")


def _json_bytes(value: object) -> bytes:
    return json.dumps(value, allow_nan=False, separators=(",", ":")).encode("utf-8")


def _write_json(path: Path, value: object) -> None:
    """Write canonical JSON atomically, so a reader sees the old file or the new one."""
    payload = hashing.canonical_bytes(value)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_bytes(payload)
    temporary.replace(path)


def _read_json(path: Path) -> object:
    return json.loads(path.read_text(encoding="utf-8"), parse_constant=_reject_constant)


def _error(status: int, code: str, message: str) -> omissions_api.ApiResponse:
    return omissions_api.ApiResponse(status, {"error": {"code": code, "message": message}})


def fixture_document() -> dict[str, object]:
    """The fixture bounds and numerical settings the web units panel renders."""
    return {
        "name": verify.FIXTURE_NAME,
        "checked_pair": list(verify.CHECKED_PAIR),
        "angle_bounds_deg": [float(ANGLE_RANGE_DEG[0]), float(ANGLE_RANGE_DEG[1])],
        "offset_bounds_mm": [float(OFFSET_RANGE_MM[0]), float(OFFSET_RANGE_MM[1])],
        "minimum_clearance_mm": verify.MINIMUM_CLEARANCE_MM,
        "oracle_tolerance_mm": verify.ORACLE_TOLERANCE_MM,
        "ambiguity_band_mm": verify.AMBIGUITY_BAND_MM,
        "length_unit": "mm",
        "angle_unit": "deg",
    }


def host_allowed(host: object, port: int) -> bool:
    """Only the origin this server binds. A missing or foreign Host is refused."""
    return type(host) is str and host == f"{HOST}:{port}"


def origin_allowed(origin: object, port: int) -> bool:
    """An absent Origin is a non-browser caller; a present one must be this origin."""
    if origin is None:
        return True
    return type(origin) is str and origin == f"http://{HOST}:{port}"


def artifact_name_ok(name: object) -> bool:
    """One plain file name: no separator, no ``..``, no control character."""
    return (
        type(name) is str
        and ARTIFACT_NAME.fullmatch(name) is not None
        and ".." not in name
        and "\\" not in name
    )


def _relative_artifact_ok(relative: object) -> bool:
    """The stored path behind a listed name. It may use a sub-directory, never leave it."""
    if type(relative) is not str or not relative or relative.startswith("/"):
        return False
    if "\\" in relative or "\x00" in relative:
        return False
    path = PurePosixPath(relative)
    return all(part not in {"", ".", ".."} for part in path.parts)


def _safe_artifact_path(root: Path, relative: object) -> Path | None:
    """Resolve a listed relative path inside ``root``, refusing links and escapes."""
    if not _relative_artifact_ok(relative) or root.is_symlink() or not root.is_dir():
        return None
    assert isinstance(relative, str)
    target = root.joinpath(*PurePosixPath(relative).parts)
    if target.is_symlink() or not target.is_file():
        return None
    current = target
    while True:
        if current.is_symlink():
            return None
        if current == root:
            break
        parent = current.parent
        if parent == current:
            return None
        current = parent
    try:
        target.resolve().relative_to(root.resolve())
    except (OSError, ValueError):
        return None
    return target


@dataclass(eq=False)
class Run:
    """One run directory and the in-memory state a running thread needs."""

    run_id: str
    directory: Path
    record: dict[str, Any]
    cancel_event: threading.Event = field(default_factory=threading.Event)
    thread: threading.Thread | None = None
    lock: threading.RLock = field(default_factory=threading.RLock)

    def snapshot(self) -> dict[str, Any]:
        with self.lock:
            return copy.deepcopy(self.record)


def _terminal_result(entry: Path) -> m.VerificationResult | None:
    path = entry / "result.json"
    if path.is_symlink() or not path.is_file():
        return None
    try:
        return m.VerificationResult.model_validate(_read_json(path))
    except (OSError, ValueError, TypeError):
        return None


def _open_ledger(entry: Path) -> lg.SearchLedger | None:
    path = entry / "ledger.json"
    if path.is_symlink() or not path.is_file():
        return None
    try:
        return lg.SearchLedger.open(path)
    except (OSError, ValueError):
        return None


class RunRegistry:
    """The run directories. There is no database: this is rebuilt from disk."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self._runs: dict[str, Run] = {}
        self._lock = threading.RLock()
        self._load()

    def _load(self) -> None:
        for entry in sorted(self.root.iterdir(), key=lambda path: path.name):
            if entry.is_symlink() or not entry.is_dir() or not RUN_ID.fullmatch(entry.name):
                continue
            record_path = entry / "run.json"
            if record_path.is_symlink() or not record_path.is_file():
                continue
            try:
                raw = _read_json(record_path)
            except (OSError, ValueError, UnicodeDecodeError):
                continue
            if type(raw) is not dict or raw.get("run_id") != entry.name:
                continue
            if raw.get("kind") not in RUN_KINDS:
                continue
            changed = self._reconcile(entry, raw)
            artifacts = raw.get("artifacts")
            clean: dict[str, str] = {}
            if isinstance(artifacts, dict):
                for name, relative in artifacts.items():
                    if artifact_name_ok(name) and _relative_artifact_ok(relative):
                        clean[name] = relative
            if clean != artifacts:
                raw["artifacts"] = clean
                changed = True
            if changed:
                _write_json(record_path, raw)
            self._runs[entry.name] = Run(entry.name, entry, raw)

    def _reconcile(self, entry: Path, record: dict[str, Any]) -> bool:
        """Evidence decides the restored state. A stale `running` becomes `interrupted`."""
        changed = False
        status = record.get("status")
        kind = record.get("kind")
        if kind == "verify":
            result = _terminal_result(entry)
            if result is not None:
                constraint = result.constraints[0]
                restored = {
                    "status": "completed",
                    "verdict": constraint.verdict,
                    "result_id": result.result_id,
                    "conclusion": verify.aggregate_conclusion([constraint.verdict]),
                    "scope": result.scope.statement,
                }
                for key, value in restored.items():
                    if record.get(key) != value:
                        record[key] = value
                        changed = True
            elif status == "running":
                record["status"] = "interrupted"
                record["error"] = {
                    "code": "server_restarted",
                    "message": "the server stopped while this run was active",
                }
                changed = True
            elif status == "completed":
                record["status"] = "failed"
                record["error"] = {
                    "code": "evidence_missing",
                    "message": "result.json is missing or invalid",
                }
                changed = True
        elif kind == "assembly" and api_analyze.run_identity(record)[1] != "search":
            if status == "running":
                record["status"] = "interrupted"
                record["error"] = {
                    "code": "server_restarted",
                    "message": "the server stopped while this run was active",
                }
                changed = True
            elif status == "completed" and api_analyze.stored_result(entry) is None:
                record["status"] = "failed"
                record["error"] = {
                    "code": "evidence_missing",
                    "message": "result.json is missing or invalid",
                }
                changed = True
        else:
            book = _open_ledger(entry)
            if book is not None:
                if record.get("search_status") != book.status:
                    record["search_status"] = book.status
                    changed = True
                if book.status == "cancelled":
                    restored_status: str | None = "cancelled"
                elif book.status == "running":
                    restored_status = "interrupted" if status == "running" else status
                else:
                    restored_status = "completed"
                if restored_status is not None and record.get("status") != restored_status:
                    record["status"] = restored_status
                    changed = True
            elif status == "running":
                record["status"] = "interrupted"
                record["error"] = {
                    "code": "server_restarted",
                    "message": "the server stopped while this run was active",
                }
                changed = True
            elif status == "completed":
                record["status"] = "failed"
                record["error"] = {
                    "code": "evidence_missing",
                    "message": "ledger.json is missing or invalid",
                }
                changed = True
        return changed

    def create(self, kind: str, request: dict[str, object]) -> str:
        if kind not in RUN_KINDS:
            raise ValueError(f"unknown run kind {kind!r}")
        run_id = f"run-{uuid.uuid4().hex[:12]}"
        directory = self.root / run_id
        directory.mkdir(parents=True, exist_ok=False)
        record: dict[str, Any] = {
            "schema_version": "1",
            "run_id": run_id,
            "kind": kind,
            "status": "running",
            "created_at": _now(),
            "updated_at": _now(),
            "request": copy.deepcopy(request),
            "fixture": fixture_document(),
            "artifacts": {"run.json": "run.json"},
            "result_id": None,
            "verdict": None,
            "conclusion": None,
            "scope": None,
            "search_status": None,
            "progress": None,
            "summary": None,
            "error": None,
        }
        _write_json(directory / "run.json", record)
        run = Run(run_id, directory, record)
        with self._lock:
            self._runs[run_id] = run
        return run_id

    def get(self, run_id: object) -> Run | None:
        if type(run_id) is not str or RUN_ID.fullmatch(run_id) is None:
            return None
        with self._lock:
            return self._runs.get(run_id)

    def runs(self) -> list[Run]:
        with self._lock:
            return sorted(
                self._runs.values(),
                key=lambda run: (str(run.record.get("created_at", "")), run.run_id),
            )

    def update(self, run_id: str, **fields: object) -> dict[str, Any]:
        run = self.get(run_id)
        if run is None:
            raise KeyError(run_id)
        with run.lock:
            run.record.update(fields)
            run.record["updated_at"] = _now()
            snapshot = copy.deepcopy(run.record)
            _write_json(run.directory / "run.json", snapshot)
            return snapshot

    def artifact(self, run_id: object, name: object) -> tuple[Path | None, str | None]:
        """Return a listed file, or an error code. The name is never joined unchecked."""
        run = self.get(run_id)
        if run is None:
            return None, "not_found"
        if not artifact_name_ok(name):
            return None, "invalid_artifact"
        record = run.snapshot()
        relative = record["artifacts"].get(name)
        if relative is None:
            return None, "not_found"
        path = _safe_artifact_path(run.directory, relative)
        if path is None:
            return None, "invalid_artifact"
        return path, None


class _TokenBucket:
    """A small per-client token bucket. The clock is injected so the limit is testable."""

    def __init__(self, rate: float, burst: float, clock: Callable[[], float]) -> None:
        if not math.isfinite(rate) or rate <= 0 or not math.isfinite(burst) or burst <= 0:
            raise ValueError("rate and burst must be positive finite numbers")
        self._rate = rate
        self._burst = burst
        self._clock = clock
        self._buckets: dict[str, tuple[float, float]] = {}
        self._lock = threading.Lock()

    def allow(self, client: str) -> bool:
        now = self._clock()
        with self._lock:
            tokens, updated = self._buckets.get(client, (self._burst, now))
            tokens = min(self._burst, tokens + max(0.0, now - updated) * self._rate)
            if tokens < 1.0:
                self._buckets[client] = (tokens, now)
                return False
            self._buckets[client] = (tokens - 1.0, now)
            return True


class _InFlight:
    """At most one evaluate query per client."""

    def __init__(self) -> None:
        self._clients: set[str] = set()
        self._lock = threading.Lock()

    def acquire(self, client: str) -> bool:
        with self._lock:
            if client in self._clients:
                return False
            self._clients.add(client)
            return True

    def release(self, client: str) -> None:
        with self._lock:
            self._clients.discard(client)


def export_assembly_pose(handle: Any, q: float, delta: float, directory: Path) -> dict[str, str]:
    """Export the assembly at one pose with ``arena assembly export-meshes``'s own function."""
    from tolerance_arena.assembly import export

    manifest = export.export_pose(handle.assembly, q, delta, directory / "meshes")
    artifacts = {"mesh-manifest.json": "meshes/manifest.json"}
    for piece in manifest["pieces"]:
        name = piece["file_name"]
        if artifact_name_ok(name):
            artifacts[name] = f"meshes/{name}"
    return artifacts


def export_meshes_for_pose(directory: Path, angle_deg: float, offset_mm: float) -> dict[str, str]:
    """Export the measured pose once, with the manifest's single CAD-to-view conversion."""
    scenario = verify.validate_scenario(angle_deg, offset_mm)
    pin, obstacle = build_realized(realize(scenario.angle_deg, scenario.offset_mm))
    target = directory / "meshes"
    manifest = meshes.export_meshes(
        [meshes.NamedSolid("pin", pin), meshes.NamedSolid("obstacle", obstacle)],
        target,
        pose={
            "fixture": verify.FIXTURE_NAME,
            "angle_deg": scenario.angle_deg,
            "offset_mm": scenario.offset_mm,
        },
    )
    artifacts = {"mesh-manifest.json": "meshes/manifest.json"}
    for piece in manifest["pieces"]:
        name = piece["file_name"]
        if artifact_name_ok(name):
            artifacts[name] = f"meshes/{name}"
    return artifacts


class ApiApp:
    """The router, handlers, run registry and evaluate limits. One instance per server."""

    def __init__(
        self,
        run_dir: str | Path,
        *,
        measure: Measure | None = None,
        exporter: Exporter | None = None,
        web_dir: str | Path | None = None,
        port: int = DEFAULT_PORT,
        clock: Callable[[], float] | None = None,
        rate_per_second: float = EVALUATE_RATE_PER_SECOND,
        burst: float = EVALUATE_BURST,
        samples_dir: str | Path | None = None,
        evidence_root: str | Path | None = None,
        assembly_reader: Any = None,
        measurer_factory: api_analyze.MeasurerFactory | None = None,
        assembly_exporter: api_analyze.Exporter | None = None,
    ) -> None:
        self.registry = RunRegistry(run_dir)
        self.catalog = api_analyze.Catalog(samples_dir)
        self.evidence_root = Path(evidence_root) if evidence_root is not None else None
        self._evidence: dict[str, dict[str, Any]] = {}
        self._evidence_lock = threading.Lock()
        self.analyze = api_analyze.AssemblyRunner(
            self.registry,
            self.catalog,
            exporter=assembly_exporter or export_assembly_pose,
            measurer_factory=measurer_factory,
            reader=assembly_reader,
        )
        self._assembly_lock = threading.Lock()
        self.web_dir = Path(web_dir) if web_dir is not None else None
        self.port = port
        self._measure = measure
        self._exporter: Exporter = exporter or export_meshes_for_pose
        self._worker: CadWorker | None = None
        self._worker_lock = threading.Lock()
        self._rate = _TokenBucket(rate_per_second, burst, clock or time.monotonic)
        self._in_flight = _InFlight()
        self._closed = False

    def measure_scenario(self, scenario: verify.Scenario) -> Any:
        if self._measure is not None:
            return self._measure(scenario)
        with self._worker_lock:
            if self._worker is None:
                self._worker = CadWorker()
            worker = self._worker
        return worker.measure(scenario)

    def close(self) -> None:
        self._closed = True
        for run in self.registry.runs():
            run.cancel_event.set()
        if self._worker is not None:
            self._worker.close()
            self._worker = None

    def wait_for_run(self, run_id: str, timeout: float = 30.0) -> bool:
        """Test and shutdown helper: wait for the run thread and report a terminal state."""
        run = self.registry.get(run_id)
        if run is None:
            return False
        thread = run.thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout)
        return run.snapshot().get("status") in TERMINAL_STATUSES

    def _start(self, run_id: str, target: Callable[[str], None]) -> None:
        run = self.registry.get(run_id)
        if run is None:
            return
        thread = threading.Thread(
            target=target, args=(run_id,), name=f"arena-{run_id}", daemon=True
        )
        run.thread = thread
        thread.start()

    # --- run creation ---------------------------------------------------------------------

    def create_run(self, payload: object) -> omissions_api.ApiResponse:
        if type(payload) is not dict:
            return _error(422, "invalid_request", "the body must be a JSON object")
        kind = payload.get("kind")
        if kind == "assembly":
            return self._create_assembly(payload)
        if kind == "verify":
            if set(payload) != {"kind", "angle_deg", "offset_mm"}:
                return _error(
                    422, "invalid_request", "a fixture run needs kind, angle_deg and offset_mm"
                )
            try:
                scenario = verify.validate_scenario(
                    payload.get("angle_deg"), payload.get("offset_mm")
                )
            except verify.InvalidScenario as exc:
                return _error(422, "invalid_pose", str(exc))
            run_id = self.registry.create(
                "verify",
                {"angle_deg": scenario.angle_deg, "offset_mm": scenario.offset_mm},
            )
            self.registry.update(run_id, progress={"measured": 0, "planned": 1, "budget": None})
            self._start(run_id, self._run_fixture)
            return self._accepted(run_id)
        if kind == "search":
            return self._create_search(payload)
        return _error(422, "invalid_request", "kind must be verify, search or assembly")

    def _create_assembly(self, payload: dict[str, object]) -> omissions_api.ApiResponse:
        """One analysis of one catalog mechanism. The pin runs through its own fixture path."""
        try:
            mechanism, request = api_analyze.parse_assembly_request(payload, self.catalog)
        except api_analyze.Refusal as refusal:
            return _error(refusal.status, refusal.code, refusal.message)
        if mechanism.id == api_analyze.PIN_ID:
            if request["analysis"] == "verify":
                return self.create_run(
                    {
                        "kind": "verify",
                        "angle_deg": request["q"],
                        "offset_mm": request["delta_mm"],
                    }
                )
            return self._create_search(
                {
                    "kind": "search",
                    "spec": m.fixture_document(),
                    "budget": request["budget"],
                    "seed": request["seed"],
                    "strategy": request["strategy"],
                }
            )
        with self._assembly_lock:
            for other in self.registry.runs():
                snapshot = other.snapshot()
                if snapshot.get("kind") == "assembly" and snapshot.get("status") == "running":
                    return _error(
                        409, "busy", "another analysis is running: wait for it or cancel it"
                    )
            run_id = self.registry.create("assembly", request)
            run = self.registry.get(run_id)
            assert run is not None
            self.registry.update(
                run_id,
                progress={
                    "measured": 0,
                    "planned": api_analyze.planned_poses(request),
                    "budget": request.get("budget"),
                },
            )
            thread = threading.Thread(
                target=self.analyze.run, args=(run,), name=f"arena-{run_id}", daemon=True
            )
            run.thread = thread
            thread.start()
        return self._accepted(run_id)

    def _create_search(self, payload: dict[str, object]) -> omissions_api.ApiResponse:
        if set(payload) - {"kind", "spec", "budget", "seed", "strategy"} or "spec" not in payload:
            return _error(
                422,
                "invalid_request",
                "a search run needs spec and optional budget, seed and strategy",
            )
        try:
            spec = m.parse_spec_document(payload["spec"])
            design = m.DesignRevision.from_spec(spec)
            search.SearchSpace.from_spec(spec)
            joint = spec.joints[0]
            uncertainty = spec.uncertainties[0]
            nominal = m.parse_scenario_document(
                spec,
                {
                    "joint_positions_deg": {
                        joint.id: (joint.limits_deg[0] + joint.limits_deg[1]) / 2.0
                    },
                    "deviations_mm": {
                        uncertainty.id: (uncertainty.bounds[0] + uncertainty.bounds[1]) / 2.0
                    },
                },
            )
            m.require_verifiable(spec, design, nominal)
            config = spec.search
            raw_strategy = payload.get("strategy")
            strategy = (
                raw_strategy
                if raw_strategy is not None
                else (config.strategy.replace("_", "-") if config else "seeded")
            )
            budget_value = payload.get("budget")
            seed_value = payload.get("seed")
            if budget_value is not None and (
                isinstance(budget_value, bool) or not isinstance(budget_value, int)
            ):
                return _error(422, "invalid_request", "budget must be an integer")
            if seed_value is not None and (
                isinstance(seed_value, bool) or not isinstance(seed_value, int)
            ):
                return _error(422, "invalid_request", "seed must be an integer")
            budget = search.SearchBudget(
                max_evaluations=(
                    budget_value
                    if budget_value is not None
                    else (config.max_evaluations if config else 500)
                ),
                seed=seed_value if seed_value is not None else (config.seed if config else 42),
                strategy=cast(search.Strategy, strategy),
                max_wall_time_s=config.max_wall_time_s if config else None,
            )
        except (m.SpecError, ValueError, TypeError) as exc:
            return _error(422, "invalid_specification", str(exc))
        request = {
            "spec": spec.model_dump(mode="json"),
            "budget": budget.max_evaluations,
            "seed": budget.seed,
            "strategy": budget.strategy,
        }
        run_id = self.registry.create("search", request)
        self.registry.update(
            run_id, progress={"measured": 0, "planned": None, "budget": budget.max_evaluations}
        )
        self._start(run_id, self._run_search)
        return self._accepted(run_id)

    def _accepted(self, run_id: str) -> omissions_api.ApiResponse:
        return omissions_api.ApiResponse(
            202,
            {
                "run_id": run_id,
                "status": "running",
                "status_url": f"{RUNS_ROUTE}/{run_id}/status",
                "findings_url": f"{RUNS_ROUTE}/{run_id}/findings",
            },
        )

    # --- the worker threads ----------------------------------------------------------------

    def _run_fixture(self, run_id: str) -> None:
        run = self.registry.get(run_id)
        if run is None:
            return
        try:
            if run.cancel_event.is_set():
                self.registry.update(run_id, status="cancelled")
                return
            request = run.snapshot()["request"]
            scenario = verify.validate_scenario(request["angle_deg"], request["offset_mm"])
            counter = api_analyze.Progress(self.registry, run, 1, None)
            clearance = verify.evaluate(
                scenario, counter.wrap(self.measure_scenario, stop_on_cancel=False)
            )
            if run.cancel_event.is_set():
                self.registry.update(run_id, status="cancelled")
                return
            spec = m.fixture_spec()
            typed_scenario = m.parse_scenario_document(
                spec,
                {
                    "joint_positions_deg": {spec.joints[0].id: scenario.angle_deg},
                    "deviations_mm": {spec.uncertainties[0].id: scenario.offset_mm},
                },
            )
            verification = evidence.typed_verification(spec, typed_scenario, clearance)
            _write_json(run.directory / "result.json", verification)
            artifacts = {"run.json": "run.json", "result.json": "result.json"}
            mesh_error: str | None = None
            if clearance.minimum_distance_mm is not None:
                try:
                    artifacts.update(
                        self._exporter(run.directory, scenario.angle_deg, scenario.offset_mm)
                    )
                except (FixtureError, meshes.MeshExportError, OSError, ValueError) as exc:
                    mesh_error = verify.printable_ascii(str(exc), limit=200)
            self.registry.update(
                run_id,
                status="completed",
                verdict=clearance.requirement_verdict,
                result_id=verification.result_id,
                conclusion=verify.aggregate_conclusion([clearance.requirement_verdict]),
                scope=verification.scope.statement,
                summary=api_analyze.summary_document(
                    poses=1,
                    measured=int(clearance.native_error is None),
                    kernel_failures=int(clearance.native_error is not None),
                    violated=int(clearance.requirement_verdict == "violated"),
                    indeterminate=int(clearance.requirement_verdict == "indeterminate"),
                    satisfied=int(clearance.requirement_verdict == "satisfied"),
                    minimum_gap_mm=clearance.minimum_distance_mm,
                    threshold_mm=clearance.minimum_clearance_mm,
                    native_error=clearance.native_error,
                    native_detail=clearance.native_detail,
                ),
                artifacts=artifacts,
                mesh_error=mesh_error,
            )
        except Exception as exc:  # noqa: BLE001 - a run failure is recorded, never raised
            self.registry.update(
                run_id,
                status="failed",
                error={
                    "code": "run_failed",
                    "message": verify.printable_ascii(f"{type(exc).__name__}: {exc}", limit=200),
                },
            )

    def _run_search(self, run_id: str) -> None:
        run = self.registry.get(run_id)
        if run is None:
            return
        try:
            request = run.snapshot()["request"]
            spec = m.parse_spec_document(request["spec"])
            space = search.SearchSpace.from_spec(spec)
            budget = search.SearchBudget(
                max_evaluations=cast(int, request["budget"]),
                seed=cast(int, request["seed"]),
                strategy=cast(search.Strategy, request["strategy"]),
                max_wall_time_s=spec.search.max_wall_time_s if spec.search else None,
            )
            _write_json(run.directory / "specification.json", spec)
            book = lg.SearchLedger.create(run.directory / "ledger.json", budget.max_evaluations)
            counter = api_analyze.Progress(self.registry, run, None, budget.max_evaluations)
            outcome = search.run_search(
                budget,
                space,
                book,
                counter.wrap(self.measure_scenario, stop_on_cancel=False),
                should_stop=run.cancel_event.is_set,
            )
            artifacts = {
                "run.json": "run.json",
                "ledger.json": "ledger.json",
                "specification.json": "specification.json",
            }
            result_id: str | None = None
            verdict: str | None = None
            mesh_error: str | None = None
            best_gap: float | None = None
            if outcome.findings:
                best = min(
                    outcome.findings,
                    key=lambda finding: (
                        finding.confirmation.minimum_distance_mm
                        if finding.confirmation.minimum_distance_mm is not None
                        else math.inf
                    ),
                )
                bundle_dir = run.directory / "bundle"
                written = evidence.write_bundle(
                    bundle_dir,
                    spec=spec,
                    scenario_document=evidence.scenario_document_for(spec, best.scenario),
                    clearance=best.result,
                    outcome=outcome,
                    command="arena serve: bounded search",
                )
                bundle_artifacts = {
                    "evidence-manifest.json": "bundle/manifest.json",
                    "counterexample.json": "bundle/counterexample.json",
                    "result.json": "bundle/result.json",
                    "scenario.json": "bundle/scenario.json",
                    "bundle-specification.json": "bundle/specification.json",
                    "design.json": "bundle/design.json",
                    "events.jsonl": "bundle/events.jsonl",
                    "report.md": "bundle/report.md",
                }
                artifacts.update(bundle_artifacts)
                result_id = written.manifest.result_id
                verdict = best.confirmation.requirement_verdict
                best_gap = best.confirmation.minimum_distance_mm
                try:
                    artifacts.update(
                        self._exporter(
                            run.directory,
                            best.scenario.angle_deg,
                            best.scenario.offset_mm,
                        )
                    )
                except (FixtureError, meshes.MeshExportError, OSError, ValueError) as exc:
                    mesh_error = verify.printable_ascii(str(exc), limit=200)
            status = "cancelled" if outcome.status == "cancelled" else "completed"
            measured, kernel_failures = api_analyze.ledger_measurements(book)
            self.registry.update(
                run_id,
                status=status,
                verdict=verdict,
                result_id=result_id,
                conclusion=outcome.conclusion,
                scope=outcome.scope_statement,
                search_status=outcome.status,
                summary=api_analyze.summary_document(
                    poses=outcome.evaluations,
                    measured=measured,
                    kernel_failures=kernel_failures,
                    violated=len(outcome.findings),
                    indeterminate=None,
                    satisfied=None,
                    minimum_gap_mm=best_gap,
                    threshold_mm=verify.MINIMUM_CLEARANCE_MM,
                ),
                artifacts=artifacts,
                mesh_error=mesh_error,
            )
        except Exception as exc:  # noqa: BLE001 - a run failure is recorded, never raised
            self.registry.update(
                run_id,
                status="failed",
                error={
                    "code": "run_failed",
                    "message": verify.printable_ascii(f"{type(exc).__name__}: {exc}", limit=200),
                },
            )

    # --- read handlers ---------------------------------------------------------------------

    def status(self, run_id: object) -> omissions_api.ApiResponse:
        run = self.registry.get(run_id)
        if run is None:
            return _error(404, "not_found", f"no run {run_id}")
        record = run.snapshot()
        mechanism, analysis = api_analyze.run_identity(record)
        request = record.get("request")
        if isinstance(request, dict) and "spec" in request:
            request = {key: value for key, value in request.items() if key != "spec"}
            request["specification_sha256"] = hashing.canonical_sha256(record["request"]["spec"])
        return omissions_api.ApiResponse(
            200,
            {
                "run_id": run.run_id,
                "kind": record.get("kind"),
                "status": record.get("status"),
                "created_at": record.get("created_at"),
                "updated_at": record.get("updated_at"),
                "request": request,
                "mechanism": mechanism,
                "analysis": analysis,
                "progress": record.get("progress"),
                "summary": record.get("summary"),
                "fixture": record.get("fixture") if record.get("kind") != "assembly" else None,
                "verdict": record.get("verdict"),
                "result_id": record.get("result_id"),
                "conclusion": record.get("conclusion"),
                "scope": record.get("scope"),
                "search_status": record.get("search_status"),
                "artifacts": sorted(record.get("artifacts", {})),
                "error": record.get("error"),
                "mesh_error": record.get("mesh_error"),
            },
        )

    def list_runs(self) -> omissions_api.ApiResponse:
        """Every stored run, newest first, with the fields a run list shows."""
        rows: list[dict[str, Any]] = []
        for run in self.registry.runs():
            record = run.snapshot()
            mechanism, analysis = api_analyze.run_identity(record)
            rows.append(
                {
                    "run_id": run.run_id,
                    "kind": record.get("kind"),
                    "mechanism": mechanism,
                    "analysis": analysis,
                    "status": record.get("status"),
                    "verdict": record.get("verdict"),
                    "conclusion": record.get("conclusion"),
                    "search_status": record.get("search_status"),
                    "created_at": record.get("created_at"),
                    "updated_at": record.get("updated_at"),
                    "progress": record.get("progress"),
                    "error": record.get("error"),
                }
            )
        rows.sort(key=lambda row: (str(row["created_at"]), str(row["run_id"])), reverse=True)
        return omissions_api.ApiResponse(200, {"runs": rows})

    def findings(self, run_id: object) -> omissions_api.ApiResponse:
        run = self.registry.get(run_id)
        if run is None:
            return _error(404, "not_found", f"no run {run_id}")
        record = run.snapshot()
        if record.get("kind") == "assembly":
            try:
                return omissions_api.ApiResponse(
                    200, api_analyze.findings_document(run.directory, record)
                )
            except api_analyze.Refusal as refusal:
                return _error(refusal.status, refusal.code, refusal.message)
        if record.get("kind") == "verify":
            return self._fixture_findings(run, record)
        return self._search_findings(run, record)

    def _fixture_findings(self, run: Run, record: dict[str, Any]) -> omissions_api.ApiResponse:
        result = _terminal_result(run.directory)
        if result is None:
            return _error(409, "evidence_missing", "result.json is missing or invalid")
        constraint = result.constraints[0]
        findings: list[dict[str, object]] = []
        if constraint.verdict == "violated":
            findings.append(
                {
                    "scenario": {
                        "angle_deg": result.scenario.angle_deg,
                        "offset_mm": result.scenario.offset_mm,
                    },
                    "verdict": constraint.verdict,
                    "distance_mm": constraint.measured_distance_mm,
                    "threshold_mm": constraint.threshold_mm,
                    "witness_points_mm": result.query.witness_points_mm,
                    "reason_codes": list(constraint.reason_codes),
                    "result_id": result.result_id,
                }
            )
        return omissions_api.ApiResponse(
            200,
            {
                "run_id": run.run_id,
                "status": record.get("status"),
                "conclusion": record.get("conclusion"),
                "scope": result.scope.statement,
                "findings": findings,
            },
        )

    def _search_findings(self, run: Run, record: dict[str, Any]) -> omissions_api.ApiResponse:
        book = _open_ledger(run.directory)
        if book is None:
            return _error(409, "evidence_missing", "ledger.json is missing or invalid")
        spec_path = run.directory / "specification.json"
        spec: m.MechanismSpec | None = None
        if spec_path.is_file() and not spec_path.is_symlink():
            try:
                spec = m.parse_spec_document(_read_json(spec_path))
            except (OSError, ValueError, m.SpecError):
                spec = None
        findings: list[dict[str, object]] = []
        for stored in book.findings():
            try:
                confirmation = verify.ClearanceResult.model_validate(stored["confirmation"])
                result_id: str | None = None
                if spec is not None:
                    scenario_document = evidence.scenario_document_for(spec, confirmation.scenario)
                    typed_scenario = m.parse_scenario_document(spec, scenario_document)
                    result_id = evidence.typed_verification(
                        spec, typed_scenario, confirmation
                    ).result_id
            except (KeyError, ValueError, m.SpecError, evidence.EvidenceError):
                return _error(409, "evidence_invalid", "a stored finding is invalid")
            findings.append(
                {
                    "scenario": {
                        "angle_deg": confirmation.scenario.angle_deg,
                        "offset_mm": confirmation.scenario.offset_mm,
                    },
                    "verdict": confirmation.requirement_verdict,
                    "distance_mm": confirmation.minimum_distance_mm,
                    "threshold_mm": confirmation.minimum_clearance_mm,
                    "witness_points_mm": confirmation.witness_points_mm,
                    "reason_codes": list(confirmation.reason_codes),
                    "result_id": result_id,
                }
            )
        return omissions_api.ApiResponse(
            200,
            {
                "run_id": run.run_id,
                "status": record.get("status"),
                "conclusion": record.get("conclusion"),
                "scope": record.get("scope"),
                "findings": findings,
            },
        )

    def replay_run(self, run_id: object) -> Response:
        run = self.registry.get(run_id)
        if run is None:
            return _error(404, "not_found", f"no run {run_id}")
        record = run.snapshot()
        if record.get("kind") == "assembly":
            try:
                return omissions_api.ApiResponse(200, self.analyze.replay(run))
            except api_analyze.Refusal as refusal:
                return _error(refusal.status, refusal.code, refusal.message)
        if record.get("kind") == "search":
            bundle = run.directory / "bundle"
            if not bundle.is_dir() or bundle.is_symlink():
                return _error(409, "not_replayable", "this search wrote no counterexample")
            try:
                comparison = replay.replay_bundle(bundle, self.measure_scenario)
            except (evidence.EvidenceError, replay.ReplayError, OSError, ValueError) as exc:
                return _error(409, "not_replayable", str(exc))
            return omissions_api.ApiResponse(200, replay.comparison_document(comparison))
        result = _terminal_result(run.directory)
        if result is None:
            return _error(409, "not_replayable", "this run has no stored result")
        try:
            comparison_result = replay.replay_verification_result(result, self.measure_scenario)
        except (replay.ReplayError, verify.InvalidScenario, ValueError) as exc:
            return _error(409, "not_replayable", str(exc))
        return omissions_api.ApiResponse(
            200, replay.verification_replay_document(comparison_result)
        )

    def cancel(self, run_id: object) -> omissions_api.ApiResponse:
        run = self.registry.get(run_id)
        if run is None:
            return _error(404, "not_found", f"no run {run_id}")
        with run.lock:
            status = run.record.get("status")
            if status != "running":
                return _error(409, "run_terminal", f"the run is {status}")
            run.cancel_event.set()
            run.record["cancel_requested"] = True
            run.record["updated_at"] = _now()
            _write_json(run.directory / "run.json", copy.deepcopy(run.record))
        return omissions_api.ApiResponse(200, {"run_id": run.run_id, "status": "cancelling"})

    # --- evaluate --------------------------------------------------------------------------

    def evaluate(self, payload: object, client: str) -> omissions_api.ApiResponse:
        if type(payload) is not dict or set(payload) != {"angle_deg", "offset_mm"}:
            return _error(422, "invalid_pose", "the body must hold exactly angle_deg and offset_mm")
        try:
            scenario = verify.validate_scenario(payload.get("angle_deg"), payload.get("offset_mm"))
        except verify.InvalidScenario as exc:
            return _error(422, "invalid_pose", str(exc))
        if not self._rate.allow(client):
            return _error(429, "rate_limited", "the evaluate rate limit is exhausted")
        if not self._in_flight.acquire(client):
            return _error(429, "query_in_flight", "one evaluate query is already in flight")
        try:
            spec = m.fixture_spec()
            typed_scenario = m.parse_scenario_document(
                spec,
                {
                    "joint_positions_deg": {spec.joints[0].id: scenario.angle_deg},
                    "deviations_mm": {spec.uncertainties[0].id: scenario.offset_mm},
                },
            )
            clearance = verify.evaluate(scenario, self.measure_scenario)
            verification = evidence.typed_verification(spec, typed_scenario, clearance)
            return omissions_api.ApiResponse(200, {"result": verification.model_dump(mode="json")})
        except Exception as exc:  # noqa: BLE001 - an unexpected failure has no verdict
            return _error(
                500,
                "internal_error",
                verify.printable_ascii(f"{type(exc).__name__}: {exc}", limit=200),
            )
        finally:
            self._in_flight.release(client)

    # --- evidence ---------------------------------------------------------------------------

    def evidence_document(self, route: str) -> Response:
        """The determinism or the adversary document, built once from the checkout's records.

        The records are committed files, so the document cannot change while the server runs.
        A copy without them (an installed package) answers 404, and a damaged record answers 500
        with the reason stripped of paths.
        """
        if self.evidence_root is None:
            return _error(
                404,
                "records_not_available",
                "the evaluation records belong to a source checkout; this install has none",
            )
        build = (
            api_adversary.determinism_document
            if route == DETERMINISM_ROUTE
            else api_adversary.adversary_document
        )
        with self._evidence_lock:
            document = self._evidence.get(route)
            if document is None:
                try:
                    document = build(self.evidence_root)
                except (api_adversary.AdversaryDataError, OSError, ValueError, KeyError) as exc:
                    return _error(
                        500,
                        "evidence_unreadable",
                        "the evidence documents could not be built from the records: "
                        + api_analyze.safe_message(exc),
                    )
                self._evidence[route] = document
        return omissions_api.ApiResponse(200, document)

    # --- router ----------------------------------------------------------------------------

    def dispatch(self, method: str, path: str, payload: object, *, client: str = HOST) -> Response:
        """Route one decoded request. Unknown path is 404, known path other method is 405."""
        method = method.upper()
        try:
            route = unquote(urlsplit(path).path)
        except ValueError:
            return _error(400, "invalid_path", "the request path is invalid")

        if route in {omissions_api.REPORT_ROUTE, omissions_api.ADOPT_ROUTE}:
            return omissions_api.dispatch(method, route, payload)
        if route == EVALUATE_ROUTE:
            if method != "POST":
                return _error(405, "method_not_allowed", f"{method} is not allowed on {route}")
            return self.evaluate(payload, client)
        if route == MECHANISMS_ROUTE:
            if method != "GET":
                return _error(405, "method_not_allowed", f"{method} is not allowed on {route}")
            return omissions_api.ApiResponse(
                200,
                {
                    "mechanisms": self.catalog.documents(),
                    "limits": api_analyze.limits_document(),
                },
            )
        if route in {DETERMINISM_ROUTE, ADVERSARY_ROUTE}:
            if method != "GET":
                return _error(405, "method_not_allowed", f"{method} is not allowed on {route}")
            return self.evidence_document(route)
        if route == RUNS_ROUTE:
            if method == "GET":
                return self.list_runs()
            if method != "POST":
                return _error(405, "method_not_allowed", f"{method} is not allowed on {route}")
            return self.create_run(payload)
        if route.startswith(RUNS_ROUTE + "/"):
            parts = route[len(RUNS_ROUTE) + 1 :].split("/")
            if (
                len(parts) == 2
                and parts[0]
                and parts[1]
                in {
                    "status",
                    "findings",
                    "replay",
                    "cancel",
                }
            ):
                run_id, action = parts
                if action in {"status", "findings"}:
                    if method != "GET":
                        return _error(
                            405, "method_not_allowed", f"{method} is not allowed on {route}"
                        )
                    return self.status(run_id) if action == "status" else self.findings(run_id)
                if method != "POST":
                    return _error(405, "method_not_allowed", f"{method} is not allowed on {route}")
                return self.replay_run(run_id) if action == "replay" else self.cancel(run_id)
            if len(parts) == 3 and parts[0] and parts[1] == "artifacts":
                if method != "GET":
                    return _error(405, "method_not_allowed", f"{method} is not allowed on {route}")
                return self.artifact(parts[0], parts[2])
        return _error(404, "not_found", f"no route for {route}")

    def artifact(self, run_id: object, name: object) -> Response:
        path, problem = self.registry.artifact(run_id, name)
        if problem == "not_found":
            return _error(404, "not_found", f"no artifact {name} for run {run_id}")
        if problem is not None or path is None:
            return _error(400, "invalid_artifact", f"{name} is not a listed plain file")
        try:
            content = path.read_bytes()
        except OSError:
            return _error(404, "not_found", f"no artifact {name} for run {run_id}")
        content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        if path.suffix == ".json":
            content_type = "application/json"
        elif path.suffix == ".md":
            content_type = "text/markdown; charset=utf-8"
        elif path.suffix == ".glb":
            content_type = "model/gltf-binary"
        return FileResponse(200, content, content_type)


class ApiHTTPServer(ThreadingHTTPServer):
    """Loopback only. The application and the web directory live on the server object."""

    daemon_threads = True
    allow_reuse_address = True

    def __init__(
        self,
        address: tuple[str, int],
        handler: type[BaseHTTPRequestHandler],
        app: ApiApp,
    ) -> None:
        self.app = app
        super().__init__(address, handler)


class ApiRequestHandler(BaseHTTPRequestHandler):
    """HTTP/1.1 adapter. All decisions stay in ``ApiApp`` or the checks below."""

    protocol_version = "HTTP/1.1"
    server_version = "ToleranceArena"
    sys_version = ""
    disable_nagle_algorithm = True

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        self._handle()

    def do_HEAD(self) -> None:  # noqa: N802
        self._handle(head_only=True)

    def do_POST(self) -> None:  # noqa: N802
        self._handle()

    def do_PUT(self) -> None:  # noqa: N802
        self._handle()

    def do_DELETE(self) -> None:  # noqa: N802
        self._handle()

    def do_PATCH(self) -> None:  # noqa: N802
        self._handle()

    def do_OPTIONS(self) -> None:  # noqa: N802
        self._handle()

    @property
    def app(self) -> ApiApp:
        return cast(ApiHTTPServer, self.server).app

    @property
    def port(self) -> int:
        return int(cast(ApiHTTPServer, self.server).server_address[1])

    def log_message(self, fmt: str, *args: object) -> None:
        sys.stderr.write("api: " + (fmt % args) + "\n")

    def _handle(self, head_only: bool = False) -> None:
        try:
            parsed = urlsplit(self.path)
        except ValueError:
            self._send(_error(400, "invalid_path", "the request path is invalid"), head_only)
            return
        hosts = self.headers.get_all("Host") or []
        if len(hosts) != 1:
            self._send(
                _error(400, "invalid_host", "exactly one Host header is required"), head_only
            )
            return
        if not host_allowed(hosts[0], self.port):
            self._send(_error(403, "cross_origin", "the Host is not this server"), head_only)
            return
        origins = self.headers.get_all("Origin") or []
        if len(origins) > 1 or (origins and not origin_allowed(origins[0], self.port)):
            self._send(_error(403, "cross_origin", "the Origin is not this server"), head_only)
            return
        if parsed.path.startswith("/api/"):
            self._handle_api(parsed.path, head_only)
            return
        if self.command in {"GET", "HEAD"} and self.app.web_dir is not None:
            self._handle_static(parsed.path, head_only)
            return
        self._send(_error(404, "not_found", f"no route for {parsed.path}"), head_only)

    def _handle_api(self, path: str, head_only: bool) -> None:
        payload: object = None
        if self.command in {"POST", "PUT", "PATCH", "DELETE"}:
            if self.headers.get("Transfer-Encoding") is not None:
                self._send(
                    _error(400, "invalid_body", "a chunked request body is not accepted"),
                    head_only,
                )
                return
            raw_length = self.headers.get("Content-Length")
            try:
                length = 0 if raw_length is None else int(raw_length)
            except ValueError:
                self._send(
                    _error(400, "invalid_body", "Content-Length is not an integer"), head_only
                )
                return
            if length < 0:
                self._send(_error(400, "invalid_body", "Content-Length is negative"), head_only)
                return
            if length > MAX_BODY_BYTES:
                self.close_connection = True
                self._send(
                    _error(413, "body_too_large", f"the body limit is {MAX_BODY_BYTES} bytes"),
                    head_only,
                )
                return
            body = self.rfile.read(length) if length else b""
            if len(body) != length:
                self._send(_error(400, "invalid_body", "the body ended early"), head_only)
                return
            if body:
                try:
                    payload = json.loads(body.decode("utf-8"), parse_constant=_reject_constant)
                except (UnicodeDecodeError, ValueError):
                    self._send(_error(400, "invalid_json", "the body is not valid JSON"), head_only)
                    return
        try:
            response = self.app.dispatch(
                self.command, path, payload, client=str(self.client_address[0])
            )
        except Exception as exc:  # noqa: BLE001 - an unexpected failure has no verdict
            response = _error(
                500,
                "internal_error",
                verify.printable_ascii(f"{type(exc).__name__}: {exc}", limit=200),
            )
        self._send(response, head_only)

    def _handle_static(self, path: str, head_only: bool) -> None:
        root = self.app.web_dir
        if root is None:
            self._send(_error(404, "not_found", "the web app is not built"), head_only)
            return
        relative = "index.html" if path in {"", "/"} else unquote(path).lstrip("/")
        if (
            not relative
            or "\\" in relative
            or "\x00" in relative
            or any(part in {"", ".", ".."} for part in PurePosixPath(relative).parts)
        ):
            self._send(_error(404, "not_found", "no such file"), head_only)
            return
        target = root.joinpath(*PurePosixPath(relative).parts)
        try:
            resolved_root = root.resolve()
            resolved = target.resolve()
            resolved.relative_to(resolved_root)
        except (OSError, ValueError):
            self._send(_error(404, "not_found", "no such file"), head_only)
            return
        if target.is_symlink() or not target.is_file():
            self._send(_error(404, "not_found", "no such file"), head_only)
            return
        current = target
        while True:
            if current.is_symlink():
                self._send(_error(404, "not_found", "no such file"), head_only)
                return
            if current == root:
                break
            parent = current.parent
            if parent == current:
                self._send(_error(404, "not_found", "no such file"), head_only)
                return
            current = parent
        try:
            content = target.read_bytes()
        except OSError:
            self._send(_error(404, "not_found", "no such file"), head_only)
            return
        content_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        if target.suffix == ".js":
            content_type = "text/javascript"
        elif target.suffix == ".css":
            content_type = "text/css"
        elif target.suffix == ".html":
            content_type = "text/html; charset=utf-8"
        self._send(FileResponse(200, content, content_type), head_only)

    def _send(self, response: Response, head_only: bool = False) -> None:
        body: bytes
        content_type: str
        if isinstance(response, FileResponse):
            body = response.content
            content_type = response.content_type
        else:
            try:
                body = _json_bytes(response.body)
            except (TypeError, ValueError):
                body = _json_bytes(
                    {"error": {"code": "internal_error", "message": "a result is not finite"}}
                )
                response = omissions_api.ApiResponse(500, json.loads(body))
            content_type = JSON_CONTENT_TYPE
        self.send_response(response.status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        if not head_only and body:
            self.wfile.write(body)


def make_server(
    app: ApiApp,
    port: int = DEFAULT_PORT,
    *,
    host: str = HOST,
    web_dir: str | Path | None = None,
) -> ApiHTTPServer:
    """Bind the loopback server. A non-loopback host is refused."""
    if host != HOST:
        raise ValueError(f"the local API binds {HOST} only, not {host!r}")
    if not isinstance(port, int) or isinstance(port, bool) or not 0 <= port <= 65535:
        raise ValueError(f"port must be an integer from 0 to 65535, got {port!r}")
    if web_dir is not None:
        app.web_dir = Path(web_dir)
    return ApiHTTPServer((host, port), ApiRequestHandler, app)


def serve(
    *,
    host: str = HOST,
    port: int = DEFAULT_PORT,
    run_dir: str | Path,
    web_dir: str | Path | None = None,
    samples_dir: str | Path | None = None,
    evidence_root: str | Path | None = None,
) -> int:
    """Run the local API until interrupted. Used by ``arena serve``."""
    if host != HOST:
        raise ValueError(f"the local API binds {HOST} only, not {host!r}")
    app = ApiApp(
        run_dir,
        web_dir=web_dir,
        port=port,
        samples_dir=samples_dir,
        evidence_root=evidence_root,
    )
    server = make_server(app, port, host=host)
    actual_port = int(server.server_address[1])
    print(
        f"ToleranceArena local API on http://{HOST}:{actual_port} (run directory {Path(run_dir)})",
        flush=True,
    )
    try:
        server.serve_forever(poll_interval=0.2)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        app.close()
    return 0


__all__ = [
    "API_PREFIX",
    "ApiApp",
    "ApiHTTPServer",
    "ApiRequestHandler",
    "DEFAULT_PORT",
    "EVALUATE_ROUTE",
    "MECHANISMS_ROUTE",
    "FileResponse",
    "HOST",
    "MAX_BODY_BYTES",
    "RUNS_ROUTE",
    "Run",
    "RunRegistry",
    "artifact_name_ok",
    "export_assembly_pose",
    "export_meshes_for_pose",
    "fixture_document",
    "host_allowed",
    "make_server",
    "origin_allowed",
    "serve",
]

API_PREFIX = "/api/v1"
