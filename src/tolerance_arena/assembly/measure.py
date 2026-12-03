# SPDX-License-Identifier: EUPL-1.2
"""The minimum B-rep distance between the two requirement parts of an assembly at one pose.

``measure`` places the two parts of ``assembly.requirement`` with ``pose.place``, asks the kernel
for the minimum distance between the placed solids and returns it with the two witness points and
an overlap flag. The query runs in a spawned child process under a hard deadline, as the fixture
worker does (``worker.py``): the child is stopped with SIGTERM and then SIGKILL when the deadline
passes, and a timeout, a crash, a protocol error or a kernel error is a ``NativeQueryError`` with a
reason code, never a distance. ``verify.evaluate`` and the search read that error as
``indeterminate``.

The parent holds no CAD object. It computes the two placements as ``motion.Transform`` values,
sends them as seven JSON numbers each, and receives plain numbers back. The solids reach the child
once, as BREP bytes, when the child starts. The child loads the kernel, places the solids and calls
``native.measure_distance``, which refuses an empty or invalid shape. This module imports no CAD
library at import time; ``PoseMeter`` imports one only to turn a caller's solid into bytes.

``fixture.py`` and ``worker.py`` hard-code the rotating pin, so the supervisor here is a small
subclass of ``worker.CadWorker`` that reuses its process handling and replaces only the request.
"""

from __future__ import annotations

import io
import math
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from functools import partial
from multiprocessing.connection import Connection
from types import TracebackType
from typing import Any

from tolerance_arena import motion, worker
from tolerance_arena.assembly import pose
from tolerance_arena.assembly.types import Assembly
from tolerance_arena.kernel_types import NativeMeasurement, NativeQueryError, Point

DEFAULT_LIMITS = worker.WorkerLimits(deadline_s=10.0)


@dataclass(frozen=True)
class PoseMeasurement:
    """The minimum distance between the two requirement parts at one pose.

    ``point_on_first_mm`` lies on ``parts[0]`` and ``point_on_second_mm`` on ``parts[1]``, both in
    the world frame of the placed assembly. ``overlap`` is true exactly when ``distance_mm`` is 0.
    """

    parts: tuple[str, str]
    q: float
    delta_mm: float
    distance_mm: float
    point_on_first_mm: Point
    point_on_second_mm: Point
    overlap: bool

    def __post_init__(self) -> None:
        for name in ("q", "delta_mm", "distance_mm"):
            value = getattr(self, name)
            if type(value) is not float or not math.isfinite(value):
                raise ValueError(f"{name} must be a finite float, got {value!r}")
        for name in ("point_on_first_mm", "point_on_second_mm"):
            point = getattr(self, name)
            if (
                not isinstance(point, tuple)
                or len(point) != 3
                or not all(type(c) is float and math.isfinite(c) for c in point)
            ):
                raise ValueError(f"{name} must be a tuple of three finite floats, got {point!r}")
        if self.distance_mm < 0.0:
            raise ValueError(f"distance_mm must not be negative, got {self.distance_mm}")
        if type(self.overlap) is not bool or self.overlap != (self.distance_mm == 0.0):
            raise ValueError("overlap must be true exactly when distance_mm is 0")


def result_from_native(
    assembly: Assembly, q: float, delta_mm: float, native: NativeMeasurement
) -> PoseMeasurement:
    """The pose measurement for a completed kernel query.

    Two solids overlap when the kernel reports a distance of exactly 0 or sets its inclusion flag
    (one solid lies inside the other, and OCCT then reports the distance between the shells). Both
    cases have no gap, so the distance is 0.
    """
    overlap = native.inner_solution or native.distance_mm == 0.0
    return PoseMeasurement(
        parts=assembly.requirement.parts,
        q=float(q),
        delta_mm=float(delta_mm),
        distance_mm=0.0 if overlap else native.distance_mm,
        point_on_first_mm=native.point_on_first_mm,
        point_on_second_mm=native.point_on_second_mm,
        overlap=overlap,
    )


# --- the child process -------------------------------------------------------------------------


def _encode(transform: motion.Transform) -> list[float]:
    return [*transform.translation_mm, *transform.rotation_xyzw]


def _decode(label: str, value: object) -> motion.Transform:
    if not isinstance(value, list) or len(value) != 7:
        raise motion.MotionError(f"{label} placement must be seven numbers, got {value!r}")
    return motion.Transform(
        translation_mm=(value[0], value[1], value[2]),
        rotation_xyzw=(value[3], value[4], value[5], value[6]),
    )


def _load_shape(label: str, data: bytes) -> Any:
    """The solid in ``data`` (BREP text), or ``NativeQueryError`` when nothing can be read."""
    from build123d import Shape
    from OCP.BRep import BRep_Builder
    from OCP.BRepTools import BRepTools
    from OCP.TopoDS import TopoDS_Shape

    topo = TopoDS_Shape()
    try:
        BRepTools.Read_s(topo, io.BytesIO(data), BRep_Builder())
    except Exception as exc:  # the binding raises assorted native exception types
        raise NativeQueryError("kernel_exception", f"{label}: {type(exc).__name__}: {exc}") from exc
    if topo.IsNull():
        raise NativeQueryError("empty_shape", f"{label} shape could not be read")
    return Shape.cast(topo)


def _serve(
    first_brep: bytes,
    second_brep: bytes,
    before_query: Callable[[], None] | None,
    conn: Connection,
) -> None:
    """Entry point of the real child: load the kernel and both solids, then answer queries.

    ``before_query`` runs before every kernel query. Tests inject a slow or failing step there.
    """
    from tolerance_arena import native
    from tolerance_arena.fixture import location_of

    loaded: tuple[Any, Any] | None = None
    failure: NativeQueryError | None = None
    try:
        loaded = (_load_shape("first", first_brep), _load_shape("second", second_brep))
    except NativeQueryError as exc:
        failure = exc

    def handler(request: dict[str, Any]) -> dict[str, Any]:
        try:
            if loaded is None:
                assert failure is not None
                raise failure
            first = _decode("first", request.get("first"))
            second = _decode("second", request.get("second"))
            if before_query is not None:
                before_query()
            placed_first = loaded[0].moved(location_of(first))
            placed_second = loaded[1].moved(location_of(second))
            measurement = native.measure_distance(placed_first, placed_second)
        except NativeQueryError as exc:
            return {
                "ok": False,
                "kind": "native",
                "reason_code": exc.reason_code,
                "detail": exc.detail,
            }
        except motion.MotionError as exc:
            return {"ok": False, "kind": "invalid_request", "detail": str(exc)}
        return {
            "ok": True,
            "distance_mm": measurement.distance_mm,
            "point_on_first_mm": list(measurement.point_on_first_mm),
            "point_on_second_mm": list(measurement.point_on_second_mm),
            "inner_solution": measurement.inner_solution,
            "solution_count": measurement.solution_count,
        }

    worker.serve_loop(conn, handler)


# --- the supervisor (parent side) --------------------------------------------------------------


class _PoseWorker(worker.CadWorker):
    """A ``CadWorker`` whose request is a pair of placements instead of a fixture scenario.

    Process start, the deadline, the kill, the reap and the restart after a failure are the
    inherited ones. ``query`` mirrors ``CadWorker.measure`` apart from the request it sends.
    """

    def query(self, first: motion.Transform, second: motion.Transform) -> NativeMeasurement:
        for label, placement in (("first", first), ("second", second)):
            if not isinstance(placement, motion.Transform):
                raise NativeQueryError(
                    "worker_invalid_request", f"{label} placement must be a Transform"
                )
        with self._lock:
            if self._closed:
                raise NativeQueryError("worker_closed", "the worker was closed")
            if self._quarantined:
                raise worker.SupervisorError("the worker slot is quarantined after a failed reap")
            self._ensure_running()
            conn = self._conn
            assert conn is not None
            self._next_id += 1
            request_id = self._next_id
            request = {"id": request_id, "first": _encode(first), "second": _encode(second)}
            started = time.monotonic()
            try:
                conn.send_bytes(worker.encode_message(request))
            except OSError as exc:
                code = self._discard()
                detail = f"worker exited with code {code} before the request was sent"
                raise NativeQueryError("worker_crashed", detail) from exc
            kind, raw = self._receive(self.limits.deadline_s)
            if kind == "timeout":
                code = self._discard()
                detail = f"no reply within {self.limits.deadline_s} s; worker stopped ({code})"
                raise NativeQueryError("worker_timeout", detail)
            if kind == "closed":
                code = self._discard()
                raise NativeQueryError("worker_crashed", f"worker exited with code {code}")
            try:
                if kind == "oversized":
                    limit = self.limits.max_message_bytes
                    raise NativeQueryError(
                        "worker_protocol_error", f"reply longer than {limit} bytes"
                    )
                try:
                    reply = worker.decode_message(raw, max_bytes=self.limits.max_message_bytes)
                except ValueError as exc:
                    raise NativeQueryError("worker_protocol_error", str(exc)) from exc
                self._stats = replace(
                    self._stats,
                    queries=self._stats.queries + 1,
                    last_query_s=time.monotonic() - started,
                )
                self._note_memory(reply)
                return worker.measurement_from_reply(request_id, reply)
            except NativeQueryError as exc:
                if exc.reason_code == "worker_protocol_error":
                    self._discard()  # a worker that lied is replaced, never reused
                raise
            except Exception as exc:
                # The reply was not understood, so the process that sent it is not reused.
                self._discard()
                detail = f"{type(exc).__name__} while reading the reply"
                raise NativeQueryError("worker_protocol_error", detail) from exc


def _brep_bytes(part_id: str, part: object) -> bytes:
    """``part`` as BREP text, without triangulation, or ``NativeQueryError`` for a non-solid."""
    from build123d import Shape
    from OCP.BRepTools import BRepTools
    from OCP.TopTools import TopTools_FormatVersion

    if not isinstance(part, Shape):
        raise NativeQueryError("invalid_shape", f"part {part_id!r} is not a CAD shape")
    if not part:
        raise NativeQueryError("empty_shape", f"part {part_id!r} is empty")
    buffer = io.BytesIO()
    try:
        version = TopTools_FormatVersion.TopTools_FormatVersion_VERSION_1
        BRepTools.Write_s(part.wrapped, buffer, False, False, version)
    except Exception as exc:  # the binding raises assorted native exception types
        detail = f"part {part_id!r}: {type(exc).__name__}: {exc}"
        raise NativeQueryError("kernel_exception", detail) from exc
    data = buffer.getvalue()
    if not data:
        raise NativeQueryError("empty_shape", f"part {part_id!r} wrote no data")
    return data


class PoseMeter:
    """Measures one assembly at many poses in one supervised child process.

    The child starts on the first query and loads the two requirement solids once. A pose that is
    refused (``pose.PoseError``) never reaches the child. After a failure the next query starts a
    fresh child. ``close`` (or leaving a ``with`` block) stops the child.

    ``before_query`` is a module-level function that the child calls before every kernel query. It
    exists so a test can inject a slow or failing step into the real worker.
    """

    def __init__(
        self,
        assembly: Assembly,
        *,
        limits: worker.WorkerLimits | None = None,
        before_query: Callable[[], None] | None = None,
    ) -> None:
        if not isinstance(assembly, Assembly):
            raise pose.PoseError(f"assembly must be an Assembly, got {type(assembly).__name__}")
        self._assembly = assembly
        first, second = assembly.requirement.parts
        target = partial(
            _serve,
            _brep_bytes(first, assembly.parts[first]),
            _brep_bytes(second, assembly.parts[second]),
            before_query,
        )
        self._worker = _PoseWorker(limits=limits or DEFAULT_LIMITS, target=target)

    def __enter__(self) -> PoseMeter:
        return self

    def __exit__(
        self,
        _type: type[BaseException] | None,
        _value: BaseException | None,
        _traceback: TracebackType | None,
    ) -> None:
        self.close()

    @property
    def supervisor(self) -> worker.CadWorker:
        """The supervised child: its ``pid``, ``generation`` and ``last_exit_code``."""
        return self._worker

    def measure(self, q: float, delta: float) -> PoseMeasurement:
        """Measure the requirement parts at joint coordinate ``q`` and deviation ``delta``.

        A refused pose raises ``pose.PoseError`` before any process starts. A timeout, a crash, a
        protocol error or a kernel error raises ``NativeQueryError`` and never returns a distance.
        """
        first, second = self._assembly.requirement.parts
        first_placement = pose.place(self._assembly, first, q, delta)
        second_placement = pose.place(self._assembly, second, q, delta)
        native = self._worker.query(first_placement, second_placement)
        return result_from_native(self._assembly, q, delta, native)

    def close(self) -> None:
        self._worker.close()


def measure(
    assembly: Assembly,
    q: float,
    delta: float,
    *,
    limits: worker.WorkerLimits | None = None,
    before_query: Callable[[], None] | None = None,
) -> PoseMeasurement:
    """One query in its own child process. Use ``PoseMeter`` for many poses of one assembly."""
    with PoseMeter(assembly, limits=limits, before_query=before_query) as meter:
        return meter.measure(q, delta)
