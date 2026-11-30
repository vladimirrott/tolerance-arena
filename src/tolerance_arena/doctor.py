# SPDX-License-Identifier: EUPL-1.2
"""``arena doctor``: the environment and the capabilities this build advertises.

A capability is something the tool claims to do. Each one is checked by doing it once, here, on
this machine. A check that raises, returns a wrong value or does not exist reads as ``missing``, and
a report with no capability at all is never ``ok``: a doctor that checks nothing proves nothing.
"""

from __future__ import annotations

import math
import os
import platform
import signal
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Literal, Protocol

from tolerance_arena import fixture, native
from tolerance_arena import verify as v
from tolerance_arena.kernel_types import NativeMeasurement, NativeQueryError
from tolerance_arena.oracle import reference_clearance_mm
from tolerance_arena.worker import WorkerLimits, WorkerStats

RELATION_POLICY = (
    "separated only; touching, overlap and inclusion report unknown; "
    "an invalid shape is a failed query"
)
NOT_ADVERTISED = (
    "step_import",
    "glb_export",
    "pairs_other_than_pin_obstacle",
    "intersection_and_containment_classification",
)


@dataclass(frozen=True)
class Outcome:
    """What one check found. ``measurements`` is a read-only copy of finite numbers by name."""

    ok: bool
    detail: str
    measurements: Mapping[str, float] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if type(self.ok) is not bool:
            raise ValueError(f"ok must be a bool, got {self.ok!r}")
        if not isinstance(self.detail, str):
            raise ValueError(f"detail must be text, got {self.detail!r}")
        checked: dict[str, float] = {}
        for name, value in dict(self.measurements).items():
            if (
                not isinstance(name, str)
                or isinstance(value, bool)
                or not isinstance(value, int | float)
                or not math.isfinite(value)
            ):
                raise ValueError(f"measurement {name!r} is not a finite number: {value!r}")
            checked[name] = float(value)
        object.__setattr__(self, "measurements", MappingProxyType(checked))


@dataclass(frozen=True)
class Capability:
    name: str
    check: Callable[[], Outcome]


@dataclass(frozen=True)
class CapabilityResult:
    name: str
    status: Literal["ok", "missing"]
    detail: str

    def __post_init__(self) -> None:
        if self.status not in ("ok", "missing"):
            raise ValueError(f"status must be 'ok' or 'missing', got {self.status!r}")


@dataclass(frozen=True)
class DoctorReport:
    environment: Mapping[str, str]
    capabilities: tuple[CapabilityResult, ...]
    measurements: Mapping[str, float]

    def __post_init__(self) -> None:
        object.__setattr__(self, "environment", MappingProxyType(dict(self.environment)))
        object.__setattr__(self, "measurements", MappingProxyType(dict(self.measurements)))

    @property
    def ok(self) -> bool:
        """True only when something was checked and everything checked is ok."""
        return bool(self.capabilities) and all(c.status == "ok" for c in self.capabilities)


def environment() -> dict[str, str]:
    """OS, interpreter and the versions a result depends on."""
    try:
        import OCP

        ocp = str(getattr(OCP, "__version__", "unknown"))
    except ImportError:
        ocp = "not installed"
    versions = v.environment()
    return {
        "os": platform.platform(),
        "python": versions["python"],
        "build123d": versions["build123d"],
        "cadquery-ocp-novtk": versions["cadquery-ocp-novtk"],
        "ocp": ocp,
        "occt": "not exposed by OCP",
        "tolerance-arena": versions["tolerance-arena"],
    }


def build_report(capabilities: Sequence[Capability]) -> DoctorReport:
    """Run every check once. A repeated capability name or measurement key raises ValueError."""
    names = [capability.name for capability in capabilities]
    duplicates = sorted({name for name in names if names.count(name) > 1})
    if duplicates:
        raise ValueError(f"capability names must be unique, repeated: {duplicates}")
    results: list[CapabilityResult] = []
    measurements: dict[str, float] = {}
    for capability in capabilities:
        try:
            outcome = capability.check()
        except Exception as exc:  # noqa: BLE001 - a check that fails to run is a missing capability
            results.append(
                CapabilityResult(capability.name, "missing", f"{type(exc).__name__}: {exc}")
            )
            continue
        if not isinstance(outcome, Outcome):
            detail = f"the check returned {type(outcome).__name__}, not an Outcome"
            results.append(CapabilityResult(capability.name, "missing", detail))
            continue
        repeated = sorted(set(measurements) & set(outcome.measurements))
        if repeated:
            raise ValueError(f"measurement keys must be unique, repeated: {repeated}")
        status: Literal["ok", "missing"] = "ok" if outcome.ok else "missing"
        results.append(CapabilityResult(capability.name, status, outcome.detail))
        measurements.update(outcome.measurements)
    return DoctorReport(environment(), tuple(results), measurements)


class _WorkerDescription(Protocol):
    """What the report prints about the worker it checked."""

    @property
    def limits(self) -> WorkerLimits: ...

    @property
    def start_method(self) -> str: ...


def render_text(report: DoctorReport, worker: _WorkerDescription | None = None) -> str:
    """The report as text. ``worker`` supplies the start method and limits it actually uses.

    Without a worker (injected capabilities) the defaults of a new ``CadWorker`` are shown.
    """
    limits = worker.limits if worker is not None else WorkerLimits()
    start_method = worker.start_method if worker is not None else "spawn"
    lines = ["ToleranceArena doctor"]
    lines += [f"{key}: {value}" for key, value in report.environment.items()]
    lines.append(f"worker_start_method: {start_method}")
    lines.append(
        f"worker_limits: deadline_s={limits.deadline_s}"
        f" terminate_grace_s={limits.terminate_grace_s} kill_wait_s={limits.kill_wait_s}"
    )
    if not report.capabilities:
        lines.append("capability: none (no capability was checked)")
    for result in report.capabilities:
        shown = "ok" if result.status == "ok" else "MISSING"
        lines.append(f"capability.{result.name}: {shown} ({result.detail})")
    lines += [f"measurement.{key}: {value:.6g}" for key, value in report.measurements.items()]
    lines.append(f"relation_policy: {RELATION_POLICY}")
    lines.append("not_advertised: " + ", ".join(NOT_ADVERTISED))
    lines.append("doctor: ok" if report.ok else "doctor: capability missing")
    return "\n".join(lines)


def report_document(
    report: DoctorReport, worker: _WorkerDescription | None = None
) -> dict[str, Any]:
    document: dict[str, Any] = {
        "ok": report.ok,
        "environment": dict(report.environment),
        "capabilities": [
            {"name": c.name, "status": c.status, "detail": c.detail} for c in report.capabilities
        ],
        "measurements": dict(report.measurements),
        "relation_policy": RELATION_POLICY,
        "not_advertised": list(NOT_ADVERTISED),
    }
    if worker is not None:
        document["worker"] = {
            "start_method": worker.start_method,
            "deadline_s": worker.limits.deadline_s,
            "terminate_grace_s": worker.limits.terminate_grace_s,
            "kill_wait_s": worker.limits.kill_wait_s,
        }
    return document


# --- the real checks --------------------------------------------------------------------------


class _WorkerLike(Protocol):
    """The part of ``CadWorker`` the checks use. Read-only, so a real worker satisfies it."""

    @property
    def pid(self) -> int | None: ...

    @property
    def generation(self) -> int: ...

    @property
    def stats(self) -> WorkerStats: ...

    def measure(self, scenario: v.Scenario) -> NativeMeasurement: ...


def _wait_for_exit(pid: int, timeout_s: float = 5.0) -> None:
    """Wait until every thread of child ``pid`` has exited, without reaping it."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if os.waitid(os.P_PID, pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is not None:
            return
        time.sleep(0.01)
    raise TimeoutError(f"process {pid} did not exit within {timeout_s} s after SIGKILL")


def _kernel_distance_query() -> Outcome:
    measurement = v.measure_scenario(v.validate_scenario(45.0, 0.0))
    reference = reference_clearance_mm(45.0, 0.0)
    difference = abs(measurement.distance_mm - reference)
    ok = difference <= v.ORACLE_TOLERANCE_MM  # a NaN difference compares false
    detail = (
        f"gap {measurement.distance_mm:.12g} mm at 45 deg and 0 mm, oracle {reference:.12g} mm, "
        f"difference {difference:.3g} mm"
    )
    return Outcome(ok, detail)


def _failed_query_reporting() -> Outcome:
    from build123d import Plane, Shape, Solid

    other = fixture.build_obstacle(0.0)
    probes = {
        "empty_shape": Shape(),
        "invalid_shape": Solid.make_cylinder(0.0, 8.0, Plane.XY),
    }
    problems: list[str] = []
    for expected, shape in probes.items():
        try:
            native.measure_distance(shape, other)
        except NativeQueryError as exc:
            if exc.reason_code != expected:
                problems.append(f"{expected}: raised {exc.reason_code}")
        else:
            problems.append(f"{expected}: answered with a distance")
    if problems:
        return Outcome(False, "; ".join(problems))
    return Outcome(True, "an empty shape and an invalid shape raise NativeQueryError")


def _worker_round_trip(worker: _WorkerLike) -> Outcome:
    reference = reference_clearance_mm(45.0, -1.2)
    measurement = worker.measure(v.validate_scenario(45.0, -1.2))
    difference = abs(measurement.distance_mm - reference)
    stats = worker.stats
    measured: dict[str, float] = {}
    if stats.startup_s is not None:
        measured["worker_startup_s"] = float(stats.startup_s)
    if stats.last_query_s is not None:
        measured["worker_query_ms"] = float(stats.last_query_s) * 1000.0
    if stats.peak_rss_kib is not None:
        measured["worker_peak_rss_mib"] = float(stats.peak_rss_kib) / 1024.0
    detail = (
        f"gap {measurement.distance_mm:.12g} mm from process {worker.pid}, oracle {reference:.12g} "
        f"mm, difference {difference:.3g} mm"
    )
    return Outcome(difference <= v.ORACLE_TOLERANCE_MM, detail, measured)


def _worker_recovery(worker: _WorkerLike) -> Outcome:
    scenario = v.validate_scenario(45.0, -1.2)
    reference = reference_clearance_mm(45.0, -1.2)
    worker.measure(scenario)  # make sure a worker process is running
    before, generation = worker.pid, worker.generation
    if before is None:
        return Outcome(False, "no worker process to stop")
    os.kill(before, signal.SIGKILL)
    _wait_for_exit(before)
    measurement = worker.measure(scenario)
    restarted = worker.pid not in (None, before) and worker.generation > generation
    agrees = abs(measurement.distance_mm - reference) <= v.ORACLE_TOLERANCE_MM
    if not restarted:
        return Outcome(False, f"the worker did not start a fresh process after SIGKILL of {before}")
    if not math.isfinite(measurement.distance_mm) or not agrees:
        return Outcome(False, f"fresh process {worker.pid} answered {measurement.distance_mm} mm")
    return Outcome(True, f"fresh process {worker.pid} answered correctly after SIGKILL of {before}")


def default_capabilities(worker: _WorkerLike) -> list[Capability]:
    """The four capabilities this build advertises.

    ``kernel_distance_query`` and ``failed_query_reporting`` run in the doctor's own process, with
    no deadline. ``worker_round_trip`` and ``worker_recovery`` run in ``worker``'s process.
    """
    return [
        Capability("kernel_distance_query", _kernel_distance_query),
        Capability("failed_query_reporting", _failed_query_reporting),
        Capability("worker_round_trip", lambda: _worker_round_trip(worker)),
        Capability("worker_recovery", lambda: _worker_recovery(worker)),
    ]
