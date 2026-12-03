# SPDX-License-Identifier: EUPL-1.2
"""Supervised CAD worker: explicit ``spawn``, JSON over a pipe, a hard deadline, terminate, kill,
reap, and a fresh process after any failure (spec section 7.2).

The parent never trusts a worker. Requests and replies are JSON objects with a size limit, never
pickles, so a compromised worker cannot run code in the parent. A reply with a missing field or a
wrongly typed value is a protocol error and the supervisor discards that worker. Unknown extra
fields are ignored. After a crash, a hang, a start failure or a protocol error the old process is
reaped, its channel dropped, and the next query starts a fresh process. An honest error reply keeps
the worker.

Every failure the supervisor detects surfaces as ``NativeQueryError`` with a ``worker_*`` reason
code (a failed reap is ``SupervisorError``, a ``NativeQueryError`` too). An honest error reply keeps
its kernel reason code or arrives as ``FixtureError``. ``evaluate`` reads all of them as
``indeterminate``. A well-formed reply that agrees with the oracle within 1e-5 mm is accepted: the
supervisor cannot detect a worker that echoes the formula.

This module imports no CAD library. The arena command still loads OCP in its parent process,
because ``verify`` and ``doctor`` import ``fixture`` and ``native``.
"""

from __future__ import annotations

import json
import math
import multiprocessing
import os
import re
import resource
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from multiprocessing.connection import Connection
from typing import Any, Protocol

from tolerance_arena.bindings import Variation
from tolerance_arena.kernel_types import FixtureError, NativeMeasurement, NativeQueryError, Point
from tolerance_arena.oracle import ANGLE_RANGE_DEG, OFFSET_RANGE_MM, RADIUS_RANGE_MM

MAX_DETAIL_CHARS = 300
_MAX_REQUEST_BYTES = 4096
_REASON_CODE = re.compile(r"[a-z][a-z0-9_]{0,63}")
_MAX_EXACT_INT = 2**53  # larger integers do not survive a round trip through a double
# Credentials a native CAD worker never needs (spec 8.7). The child inherits the parent's
# environment at spawn, so these are removed for the duration of the start call.
_PROVIDER_ENV = (
    "GROQ_API_KEY",
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "OPENAI_ORG_ID",
    "OPENAI_PROJECT_ID",
    "OPENAI_BASE_URL",
    "ANTHROPIC_BASE_URL",
)
_ENV_LOCK = threading.Lock()


class SupervisorError(NativeQueryError):
    """A worker process could not be reaped. Its slot is quarantined and never reused."""

    def __init__(self, detail: str) -> None:
        super().__init__("worker_unreapable", detail)


def _positive_number(name: str, value: object) -> None:
    if (
        isinstance(value, bool)
        or not isinstance(value, int | float)
        or not math.isfinite(value)
        or value <= 0
    ):
        raise ValueError(f"{name} must be a positive finite number, got {value!r}")


@dataclass(frozen=True)
class WorkerLimits:
    """Configured limits to validate on the reference machine, not observed guarantees."""

    startup_timeout_s: float = 30.0
    deadline_s: float = 10.0  # spec 7.2: per-scenario native deadline
    terminate_grace_s: float = 2.0  # spec 7.2: grace after SIGTERM before SIGKILL
    kill_wait_s: float = 2.0  # how long to wait for the process to vanish after SIGKILL
    max_message_bytes: int = 65536

    def __post_init__(self) -> None:
        for name in ("startup_timeout_s", "deadline_s", "terminate_grace_s", "kill_wait_s"):
            _positive_number(name, getattr(self, name))
        size = self.max_message_bytes
        if isinstance(size, bool) or not isinstance(size, int) or size < 1024:
            raise ValueError(f"max_message_bytes must be an integer of at least 1024, got {size!r}")


# --- wire format ------------------------------------------------------------------------------


def encode_message(message: dict[str, Any]) -> bytes:
    """JSON bytes. A NaN or an infinity raises ``ValueError`` instead of being sent."""
    return json.dumps(message, allow_nan=False, separators=(",", ":")).encode("utf-8")


def _reject_constant(name: str) -> Any:
    raise ValueError(f"non-finite JSON constant {name}")


def decode_message(raw: bytes, *, max_bytes: int) -> dict[str, Any]:
    """Parse one message, or raise ``ValueError``. Only a finite JSON object is accepted."""
    if len(raw) > max_bytes:
        raise ValueError(f"message is {len(raw)} bytes, the limit is {max_bytes}")
    try:
        message = json.loads(raw.decode("utf-8"), parse_constant=_reject_constant)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"not valid JSON: {exc}") from exc
    if not isinstance(message, dict):
        raise ValueError("a message must be a JSON object")
    return message


# --- replies ----------------------------------------------------------------------------------


def _protocol_error(detail: str) -> NativeQueryError:
    return NativeQueryError("worker_protocol_error", detail)


def _is_finite_number(value: object) -> bool:
    """A finite float, or an int small enough to be exact. ``bool`` is not a number here."""
    if isinstance(value, float):
        return math.isfinite(value)
    return type(value) is int and abs(value) < _MAX_EXACT_INT


def _request_number(name: str, value: object, bounds: tuple[float, float]) -> float:
    """``value`` as a float inside ``bounds``, or ``worker_invalid_request``."""
    low, high = bounds
    if not _is_finite_number(value) or not low <= value <= high:  # type: ignore[operator]
        raise NativeQueryError(
            "worker_invalid_request", f"{name} must be a finite number from {low} to {high}"
        )
    return float(value)  # type: ignore[arg-type]


def _point(name: str, value: object) -> Point:
    if not isinstance(value, list) or len(value) != 3 or not all(map(_is_finite_number, value)):
        raise _protocol_error(f"{name} is not three finite numbers")
    return (float(value[0]), float(value[1]), float(value[2]))


def _error_from_reply(reply: dict[str, Any]) -> Exception:
    detail = reply.get("detail", "")
    if not isinstance(detail, str):
        return _protocol_error("detail is not text")
    detail = detail[:MAX_DETAIL_CHARS]
    kind = reply.get("kind")
    if kind == "native":
        code = reply.get("reason_code")
        if not isinstance(code, str) or not _REASON_CODE.fullmatch(code):
            return _protocol_error("reason_code is not a lowercase code")
        return NativeQueryError(code, detail)
    if kind == "fixture":
        # The child's text could carry prompt-injection or terminal escapes, so none of it travels.
        return FixtureError("fixture check failed in the worker")
    if kind == "invalid_request":
        return NativeQueryError("worker_invalid_request", detail)
    if kind == "unexpected":
        return NativeQueryError("worker_exception", detail)
    return _protocol_error(f"unknown error kind {kind!r}")


def measurement_from_reply(request_id: int, reply: object) -> NativeMeasurement:
    """The measurement in ``reply``, or the exception the verifier already knows how to read."""
    if not isinstance(reply, dict):
        raise _protocol_error("reply is not an object")
    reply_id = reply.get("id")
    if isinstance(reply_id, bool) or reply_id != request_id:
        raise _protocol_error(f"reply id {reply_id!r} does not match request id {request_id}")
    ok = reply.get("ok")
    if ok is False:
        raise _error_from_reply(reply)
    if ok is not True:
        raise _protocol_error("ok is not a boolean")
    distance = reply.get("distance_mm")
    if not _is_finite_number(distance) or distance < 0:  # type: ignore[operator]
        raise _protocol_error(f"distance_mm {distance!r} is not a finite non-negative number")
    inner = reply.get("inner_solution")
    if not isinstance(inner, bool):
        raise _protocol_error("inner_solution is not a boolean")
    count = reply.get("solution_count")
    if isinstance(count, bool) or not isinstance(count, int) or count < 1:
        raise _protocol_error(f"solution_count {count!r} is not a positive integer")
    return NativeMeasurement(
        distance_mm=float(distance),  # type: ignore[arg-type]
        point_on_first_mm=_point("point_on_first_mm", reply.get("point_on_first_mm")),
        point_on_second_mm=_point("point_on_second_mm", reply.get("point_on_second_mm")),
        inner_solution=inner,
        solution_count=count,
    )


# --- reaping ----------------------------------------------------------------------------------


class _ProcessLike(Protocol):
    """The part of ``multiprocessing.Process`` that ``reap`` uses."""

    @property
    def pid(self) -> int | None: ...

    @property
    def exitcode(self) -> int | None: ...

    def is_alive(self) -> bool: ...

    def terminate(self) -> None: ...

    def kill(self) -> None: ...

    def join(self, timeout: float | None = None) -> None: ...


def reap(process: _ProcessLike, limits: WorkerLimits) -> int | None:
    """Terminate, then kill, then join ``process``. Returns its exit code.

    Raises ``SupervisorError`` if the process is still alive after SIGKILL. Cancellation is not
    complete, and the capacity is not reusable, until this returns (spec 7.2).
    """
    if process.is_alive():
        process.terminate()
        process.join(limits.terminate_grace_s)
    if process.is_alive():
        process.kill()
        process.join(limits.kill_wait_s)
    if process.is_alive():
        pid = getattr(process, "pid", None)
        raise SupervisorError(f"worker process {pid} could not be reaped after terminate and kill")
    process.join()
    return process.exitcode


# --- the worker process (child side) ----------------------------------------------------------


def _peak_rss_kib() -> int:
    return int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)  # KiB on Linux


def ready_message() -> bytes:
    """The first message a worker sends, after it has loaded everything it needs."""
    return encode_message({"type": "ready", "pid": os.getpid(), "peak_rss_kib": _peak_rss_kib()})


def _encoded_reply(request_id: object, body: dict[str, Any]) -> bytes:
    envelope = {**body, "id": request_id, "peak_rss_kib": _peak_rss_kib()}
    try:
        return encode_message(envelope)
    except (TypeError, ValueError) as exc:
        detail = f"reply could not be encoded: {exc}"
        failure = {"ok": False, "kind": "unexpected", "detail": detail}
        return encode_message({**failure, "id": request_id, "peak_rss_kib": _peak_rss_kib()})


def serve_loop(conn: Connection, handler: Callable[[dict[str, Any]], dict[str, Any]]) -> None:
    """Send ``ready``, then answer each request with ``handler`` until told to stop.

    ``handler`` returns the body of a reply. An exception it raises becomes an ``unexpected`` error
    reply. A native crash inside it kills this process, which the supervisor reports as a crash.
    """
    conn.send_bytes(ready_message())
    while True:
        try:
            raw = conn.recv_bytes(_MAX_REQUEST_BYTES)
        except (EOFError, OSError):
            # the parent is gone, or sent a request over _MAX_REQUEST_BYTES (recv_bytes raises
            # OSError for both)
            return
        request_id: object = None
        try:
            request = decode_message(raw, max_bytes=_MAX_REQUEST_BYTES)
        except ValueError as exc:
            body: dict[str, Any] = {"ok": False, "kind": "invalid_request", "detail": str(exc)}
        else:
            if request.get("type") == "shutdown":
                return
            request_id = request.get("id")
            try:
                body = handler(request)
            except Exception as exc:  # noqa: BLE001 - reported to the parent, never swallowed
                body = {"ok": False, "kind": "unexpected", "detail": f"{type(exc).__name__}: {exc}"}
        try:
            conn.send_bytes(_encoded_reply(request_id, body))
        except OSError:
            return


def _measure_handler(request: dict[str, Any]) -> dict[str, Any]:
    """Build the two solids for one request and measure them with the real kernel.

    ``variation`` is optional. It carries the closed contributor values of an omission search;
    a request without it is the nominal fixture, exactly as before.
    """
    from tolerance_arena import verify

    try:
        scenario = verify.validate_scenario(request.get("angle_deg"), request.get("offset_mm"))
        variation = Variation.from_mapping(request.get("variation", {}))
        nominal_radius = verify.validate_nominal_radius(request.get("nominal_radius_mm", 46.0))
        if variation == Variation() and nominal_radius == 46.0:
            measurement = verify.measure_scenario(scenario)
        elif nominal_radius == 46.0:
            measurement = verify.measure_scenario(scenario, variation)
        else:
            measurement = verify.measure_scenario(scenario, variation, nominal_radius)
    except verify.InvalidScenario as exc:
        return {"ok": False, "kind": "invalid_request", "detail": str(exc)}
    except FixtureError as exc:
        return {"ok": False, "kind": "fixture", "detail": str(exc)}
    except NativeQueryError as exc:
        return {"ok": False, "kind": "native", "reason_code": exc.reason_code, "detail": exc.detail}
    except ValueError as exc:
        return {"ok": False, "kind": "invalid_request", "detail": str(exc)}
    return {
        "ok": True,
        "distance_mm": measurement.distance_mm,
        "point_on_first_mm": list(measurement.point_on_first_mm),
        "point_on_second_mm": list(measurement.point_on_second_mm),
        "inner_solution": measurement.inner_solution,
        "solution_count": measurement.solution_count,
    }


def serve(conn: Connection) -> None:
    """Entry point of the real worker: load the kernel first, then measure scenarios."""
    from tolerance_arena import verify  # noqa: F401  (imports build123d and OCP before 'ready')

    serve_loop(conn, _measure_handler)


# --- the supervisor (parent side) -------------------------------------------------------------


class ScenarioLike(Protocol):
    @property
    def angle_deg(self) -> float: ...

    @property
    def offset_mm(self) -> float: ...


@dataclass(frozen=True)
class WorkerStats:
    """Measured, not promised.

    ``peak_rss_kib`` is the largest value any worker reported, or ``None`` before one has reported.
    """

    starts: int = 0
    startup_s: float | None = None  # last successful start: spawn until the ready message
    queries: int = 0
    last_query_s: float | None = None  # last query as the caller saw it: send until reply
    peak_rss_kib: int | None = None


class CadWorker:
    """One supervised CAD worker. ``measure`` has the signature the verifier already injects.

    Safe to call from several threads: queries run one at a time. After a crash, a hang, a start
    failure or a protocol error the old process is reaped, its channel dropped, and the next query
    starts a fresh process. An honest error reply keeps the worker.
    """

    def __init__(
        self,
        *,
        limits: WorkerLimits | None = None,
        target: Callable[[Connection], None] | None = None,
    ) -> None:
        self.limits = limits or WorkerLimits()
        self._target = target or serve
        self._context = multiprocessing.get_context("spawn")
        self._lock = threading.Lock()
        self._process: Any = None
        self._conn: Connection | None = None
        self._generation = 0
        self._next_id = 0
        self._closed = False
        self._quarantined = False
        self._last_exit_code: int | None = None
        self._stats = WorkerStats()

    def __enter__(self) -> CadWorker:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    @property
    def pid(self) -> int | None:
        process = self._process
        return None if process is None else process.pid

    @property
    def generation(self) -> int:
        """How many worker processes have been started."""
        return self._generation

    @property
    def start_method(self) -> str:
        """The multiprocessing start method of the worker processes: always ``spawn``."""
        return self._context.get_start_method()

    @property
    def last_exit_code(self) -> int | None:
        """Exit code of the last reaped worker. A negative value is a signal number."""
        return self._last_exit_code

    @property
    def stats(self) -> WorkerStats:
        return self._stats

    # -- internals; the caller holds the lock --

    def _discard(self) -> int | None:
        """Reap the current process and drop its channel. Raises ``SupervisorError`` on failure."""
        process, conn = self._process, self._conn
        self._process = self._conn = None
        try:
            code = reap(process, self.limits)
        except SupervisorError:
            self._quarantined = True
            raise
        finally:
            if conn is not None:
                conn.close()
        process.close()
        self._last_exit_code = code
        return code

    def _kill_current(self) -> None:
        """Watchdog action: SIGKILL the current process so a blocked read sees end of file."""
        process = self._process
        if process is not None:
            try:
                process.kill()
            except (OSError, ValueError, AttributeError):
                pass  # already gone or closed: the read ends either way

    def _receive(self, timeout: float) -> tuple[str, bytes]:
        """('message', bytes), ('timeout', b''), ('closed', b'') or ('oversized', b'').

        ``timeout`` bounds the whole read. ``poll`` returns on the first byte, so a worker that
        sends half a message would block ``recv_bytes`` for good: a timer kills it instead.
        """
        conn = self._conn
        assert conn is not None
        started = time.monotonic()
        if not conn.poll(timeout):
            return "timeout", b""
        fired: list[bool] = []

        def expire() -> None:
            fired.append(True)
            self._kill_current()

        timer = threading.Timer(max(timeout - (time.monotonic() - started), 0.0), expire)
        timer.daemon = True
        timer.start()
        try:
            raw = conn.recv_bytes(self.limits.max_message_bytes)
        except EOFError:
            # The peer is gone. OCCT runs threads, so right after a kill the process can still
            # look alive for a few milliseconds: classify by what recv says, never by is_alive().
            return ("timeout" if fired else "closed"), b""
        except OSError as exc:
            if fired:
                return "timeout", b""
            # recv_bytes raises a plain OSError for a message over the limit, and for end of file
            # in the middle of a message (a crash after a partial write).
            if "bad message length" in str(exc):
                return "oversized", b""
            return "closed", b""
        finally:
            timer.cancel()
            timer.join()  # a callback already running must finish before ``fired`` is read
        return ("timeout", b"") if fired else ("message", raw)

    def _note_memory(self, message: dict[str, Any]) -> None:
        rss = message.get("peak_rss_kib")
        known = self._stats.peak_rss_kib
        if isinstance(rss, int) and not isinstance(rss, bool) and (known is None or rss > known):
            self._stats = replace(self._stats, peak_rss_kib=rss)

    @staticmethod
    def _start_without_provider_keys(process: Any) -> None:
        """``process.start()`` with the provider credentials removed from the environment.

        A spawned child inherits ``os.environ``, and a native CAD worker needs no credential. The
        keys are absent only for the duration of the start call and are restored exactly, also
        when the start raises. Another thread that reads one of them during that window sees it
        missing.
        """
        with _ENV_LOCK:
            saved = {name: os.environ.pop(name) for name in _PROVIDER_ENV if name in os.environ}
            try:
                process.start()
            finally:
                os.environ.update(saved)

    def _start(self) -> None:
        parent_end, child_end = self._context.Pipe(duplex=True)
        process = self._context.Process(
            target=self._target, args=(child_end,), name="tolerance-arena-cad-worker", daemon=True
        )
        started = time.monotonic()
        try:
            self._start_without_provider_keys(process)
        except OSError as exc:
            parent_end.close()
            child_end.close()
            raise NativeQueryError("worker_start_failed", f"{type(exc).__name__}: {exc}") from exc
        child_end.close()  # the parent must not hold the child's end, or a dead child is never EOF
        self._process, self._conn = process, parent_end
        self._generation += 1
        kind, raw = self._receive(self.limits.startup_timeout_s)
        if kind != "message":
            code = self._discard()
            detail = {
                "timeout": f"no ready message within {self.limits.startup_timeout_s} s",
                "closed": f"worker exited with code {code} before it was ready",
                "oversized": f"ready message longer than {self.limits.max_message_bytes} bytes",
            }[kind]
            raise NativeQueryError("worker_start_failed", detail)
        try:
            ready = decode_message(raw, max_bytes=self.limits.max_message_bytes)
        except ValueError as exc:
            self._discard()
            raise NativeQueryError("worker_start_failed", f"ready message: {exc}") from exc
        if ready.get("type") != "ready":
            self._discard()
            raise NativeQueryError("worker_start_failed", "the first message was not 'ready'")
        self._stats = replace(
            self._stats, starts=self._stats.starts + 1, startup_s=time.monotonic() - started
        )
        self._note_memory(ready)

    def _ensure_running(self) -> None:
        if self._process is not None and not self._process.is_alive():
            self._discard()  # it died while idle: reap it, then start a fresh one
        if self._process is None:
            self._start()

    # -- public --

    def measure(
        self,
        scenario: ScenarioLike,
        variation: Variation | None = None,
        nominal_radius_mm: float = 46.0,
    ) -> NativeMeasurement:
        """Measure ``scenario`` in the worker, optionally with declared contributors.

        ``nominal_radius_mm`` selects the design revision and defaults to the original 46.0 mm.
        Raises ``NativeQueryError`` (also ``SupervisorError``) or ``FixtureError``: what the
        verifier already handles. A scenario outside the fixture domain, an invalid variation or
        an invalid nominal radius is refused with ``worker_invalid_request`` before any process
        starts.
        """
        angle = _request_number("angle_deg", scenario.angle_deg, ANGLE_RANGE_DEG)
        offset = _request_number("offset_mm", scenario.offset_mm, OFFSET_RANGE_MM)
        radius = _request_number("nominal_radius_mm", nominal_radius_mm, RADIUS_RANGE_MM)
        if variation is not None and not isinstance(variation, Variation):
            raise NativeQueryError(
                "worker_invalid_request",
                f"variation must be a Variation, got {type(variation).__name__}",
            )
        with self._lock:
            if self._closed:
                raise NativeQueryError("worker_closed", "the worker was closed")
            if self._quarantined:
                raise SupervisorError("the worker slot is quarantined after a failed reap")
            self._ensure_running()
            conn = self._conn
            assert conn is not None
            self._next_id += 1
            request_id = self._next_id
            request: dict[str, object] = {
                "id": request_id,
                "angle_deg": angle,
                "offset_mm": offset,
                "nominal_radius_mm": radius,
            }
            if variation is not None:
                request["variation"] = {
                    "coating_mm": variation.coating_mm,
                    "orbit_growth_mm": variation.orbit_growth_mm,
                    "angular_play_deg": variation.angular_play_deg,
                }
            started = time.monotonic()
            try:
                conn.send_bytes(encode_message(request))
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
                    raise _protocol_error(f"reply longer than {limit} bytes")
                try:
                    reply = decode_message(raw, max_bytes=self.limits.max_message_bytes)
                except ValueError as exc:
                    raise _protocol_error(str(exc)) from exc
                self._stats = replace(
                    self._stats,
                    queries=self._stats.queries + 1,
                    last_query_s=time.monotonic() - started,
                )
                self._note_memory(reply)
                return measurement_from_reply(request_id, reply)
            except NativeQueryError as exc:
                if exc.reason_code == "worker_protocol_error":
                    self._discard()  # a worker that lied is replaced, never reused
                raise
            except FixtureError:
                raise  # an honest error reply: the worker stays
            except Exception as exc:
                # OverflowError, RecursionError or anything else raised while reading a reply:
                # the reply was not understood, so the process that sent it is not reused.
                self._discard()
                raise _protocol_error(f"{type(exc).__name__} while reading the reply") from exc

    def close(self) -> None:
        """Stop the worker and reap it. Idempotent. Later queries raise ``worker_closed``."""
        with self._lock:
            if self._closed:
                return
            self._closed = True
            if self._process is None or self._conn is None:
                return
            try:
                self._conn.send_bytes(encode_message({"type": "shutdown"}))
            except OSError:
                pass  # already gone; reap() below still collects it
            self._process.join(self.limits.terminate_grace_s)
            self._discard()
