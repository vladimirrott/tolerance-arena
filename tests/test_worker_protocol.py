# SPDX-License-Identifier: EUPL-1.2
"""Worker limits, wire format, reply validation and reaping order (spec section 7.2).

No process is started here. The parent never trusts a worker: a reply that is not exactly the
documented shape is a protocol error, and the supervisor discards that worker.
"""

from __future__ import annotations

import math
import subprocess
import sys
from pathlib import Path

import pytest

from tolerance_arena import worker
from tolerance_arena.kernel_types import FixtureError, NativeMeasurement, NativeQueryError

SRC = str(Path(__file__).resolve().parents[1] / "src")

GOOD_REPLY = {
    "id": 7,
    "ok": True,
    "distance_mm": 2.0,
    "point_on_first_mm": [1.0, 2.0, 3.0],
    "point_on_second_mm": [4.0, 5.0, 6.0],
    "inner_solution": False,
    "solution_count": 2,
}


# --- limits -----------------------------------------------------------------------------------


def test_default_limits_are_the_spec_values():
    limits = worker.WorkerLimits()
    assert limits.deadline_s == 10.0  # spec 7.2: 10 s per-scenario native deadline
    assert limits.terminate_grace_s == 2.0  # spec 7.2: 2 s terminate grace before kill


def test_limits_accept_plain_positive_numbers_including_integers():
    assert worker.WorkerLimits(deadline_s=5).deadline_s == 5


@pytest.mark.parametrize(
    "field", ["startup_timeout_s", "deadline_s", "terminate_grace_s", "kill_wait_s"]
)
@pytest.mark.parametrize("bad", [0, -1.0, math.nan, math.inf, True, "5", None])
def test_limits_reject_values_that_are_not_positive_finite_numbers(field, bad):
    with pytest.raises(ValueError, match=field):
        worker.WorkerLimits(**{field: bad})


@pytest.mark.parametrize("bad", [0, 10, 1023, True, 1.5, None])
def test_the_message_size_limit_must_be_a_sensible_integer(bad):
    with pytest.raises(ValueError, match="max_message_bytes"):
        worker.WorkerLimits(max_message_bytes=bad)


# --- wire format ------------------------------------------------------------------------------


def test_messages_are_json_objects_and_round_trip():
    raw = worker.encode_message({"id": 1, "angle_deg": 45.0})
    assert isinstance(raw, bytes)
    assert worker.decode_message(raw, max_bytes=1000) == {"id": 1, "angle_deg": 45.0}


@pytest.mark.parametrize(
    "raw",
    [
        b"",
        b"not json",
        b"[1, 2]",
        b'"text"',
        b"null",
        b'{"x": NaN}',
        b'{"x": Infinity}',
        b'{"x": -Infinity}',
        b'{"a": 1} trailing',
        b"\xff\xfe",
    ],
)
def test_decode_rejects_anything_that_is_not_a_finite_json_object(raw):
    with pytest.raises(ValueError):
        worker.decode_message(raw, max_bytes=1000)


def test_decode_rejects_an_oversized_message():
    raw = b'{"a": "' + b"x" * 100 + b'"}'
    assert worker.decode_message(raw, max_bytes=1000)["a"] == "x" * 100  # positive control
    with pytest.raises(ValueError, match="bytes"):
        worker.decode_message(raw, max_bytes=50)


def test_encode_refuses_non_finite_numbers():
    with pytest.raises(ValueError):
        worker.encode_message({"x": math.nan})


# --- replies ----------------------------------------------------------------------------------


def test_a_good_reply_becomes_the_measurement():
    assert worker.measurement_from_reply(7, GOOD_REPLY) == NativeMeasurement(
        distance_mm=2.0,
        point_on_first_mm=(1.0, 2.0, 3.0),
        point_on_second_mm=(4.0, 5.0, 6.0),
        inner_solution=False,
        solution_count=2,
    )


def test_a_native_error_reply_keeps_its_reason_code_and_detail():
    reply = {"id": 7, "ok": False, "kind": "native", "detail": "x"}
    reply["reason_code"] = "kernel_not_done"
    with pytest.raises(NativeQueryError) as raised:
        worker.measurement_from_reply(7, reply)
    assert (raised.value.reason_code, raised.value.detail) == ("kernel_not_done", "x")


def test_a_fixture_error_reply_becomes_the_fixture_error_the_verifier_handles():
    reply = {"id": 7, "ok": False, "kind": "fixture", "detail": "pin does not match"}
    with pytest.raises(FixtureError) as raised:
        worker.measurement_from_reply(7, reply)
    assert str(raised.value) == "fixture check failed in the worker", "the child's text is dropped"


@pytest.mark.parametrize(
    "kind, reason",
    [("invalid_request", "worker_invalid_request"), ("unexpected", "worker_exception")],
)
def test_the_other_error_kinds_get_their_own_reason_codes(kind, reason):
    reply = {"id": 7, "ok": False, "kind": kind, "detail": "boom"}
    with pytest.raises(NativeQueryError) as raised:
        worker.measurement_from_reply(7, reply)
    assert raised.value.reason_code == reason and "boom" in raised.value.detail


def test_a_long_error_detail_is_truncated():
    reply = {"id": 7, "ok": False, "kind": "unexpected", "detail": "x" * 5000}
    with pytest.raises(NativeQueryError) as raised:
        worker.measurement_from_reply(7, reply)
    assert len(raised.value.detail) <= 300


def _without(key):
    return lambda reply: {k: v for k, v in reply.items() if k != key}


def _with(**changes):
    return lambda reply: {**reply, **changes}


BAD_REPLIES = {
    "stale id": _with(id=8),
    "no id": _without("id"),
    "no ok": _without("ok"),
    "ok is 1": _with(ok=1),
    "ok is a string": _with(ok="yes"),
    "distance missing": _without("distance_mm"),
    "distance is a bool": _with(distance_mm=True),
    "distance is a string": _with(distance_mm="2.0"),
    "distance is None": _with(distance_mm=None),
    "distance is NaN": _with(distance_mm=math.nan),
    "distance is infinite": _with(distance_mm=math.inf),
    "distance is negative": _with(distance_mm=-0.5),
    "point has two numbers": _with(point_on_first_mm=[1.0, 2.0]),
    "point has four numbers": _with(point_on_second_mm=[1.0, 2.0, 3.0, 4.0]),
    "point holds strings": _with(point_on_first_mm=["a", "b", "c"]),
    "point holds a NaN": _with(point_on_first_mm=[1.0, 2.0, math.nan]),
    "point holds a bool": _with(point_on_first_mm=[1.0, 2.0, True]),
    "point is a string": _with(point_on_first_mm="abc"),
    "inner flag is 1": _with(inner_solution=1),
    "inner flag is None": _with(inner_solution=None),
    "zero solutions": _with(solution_count=0),
    "solution count is a float": _with(solution_count=2.0),
    "solution count is a bool": _with(solution_count=True),
    "error without a kind": {"id": 7, "ok": False},
    "error with an unknown kind": {"id": 7, "ok": False, "kind": "mystery"},
    "native error without a code": {"id": 7, "ok": False, "kind": "native", "detail": "x"},
    "native error with a numeric code": {
        "id": 7,
        "ok": False,
        "kind": "native",
        "reason_code": 5,
        "detail": "x",
    },  # fmt: skip
    "native error with free text as its code": {
        "id": 7,
        "ok": False,
        "kind": "native",
        "reason_code": "Bad Code!",
        "detail": "x",
    },  # fmt: skip
}


@pytest.mark.parametrize("name", list(BAD_REPLIES))
def test_a_malformed_reply_is_a_protocol_error_never_a_measurement(name):
    edit = BAD_REPLIES[name]
    reply = edit(GOOD_REPLY) if callable(edit) else edit
    with pytest.raises(NativeQueryError) as raised:
        worker.measurement_from_reply(7, reply)
    assert raised.value.reason_code == "worker_protocol_error", name


def test_a_reply_that_is_not_an_object_is_a_protocol_error():
    with pytest.raises(NativeQueryError) as raised:
        worker.measurement_from_reply(7, [GOOD_REPLY])  # type: ignore[arg-type]
    assert raised.value.reason_code == "worker_protocol_error"


# --- reaping ----------------------------------------------------------------------------------


class FakeProcess:
    """Records the calls reap() makes. ``dies_on`` is 'terminate', 'kill' or None (never)."""

    def __init__(self, *, dies_on=None, already_dead=False):
        self.calls: list = []
        self._alive = not already_dead
        self._dies_on = dies_on
        self.exitcode = 0 if already_dead else None

    def is_alive(self):
        self.calls.append("is_alive")
        return self._alive

    def terminate(self):
        self.calls.append("terminate")
        if self._dies_on == "terminate":
            self._alive, self.exitcode = False, -15

    def kill(self):
        self.calls.append("kill")
        if self._dies_on == "kill":
            self._alive, self.exitcode = False, -9

    def join(self, timeout=None):
        self.calls.append(("join", timeout))


LIMITS = worker.WorkerLimits(terminate_grace_s=1.5, kill_wait_s=2.5)


def test_reaping_a_process_that_already_exited_sends_no_signal():
    process = FakeProcess(already_dead=True)
    assert worker.reap(process, LIMITS) == 0
    assert "terminate" not in process.calls and "kill" not in process.calls


def test_reaping_asks_nicely_first_and_does_not_kill_a_process_that_complied():
    process = FakeProcess(dies_on="terminate")
    assert worker.reap(process, LIMITS) == -15
    assert "kill" not in process.calls
    assert process.calls.index("terminate") < process.calls.index(("join", 1.5))


def test_reaping_escalates_to_kill_after_the_terminate_grace():
    process = FakeProcess(dies_on="kill")
    assert worker.reap(process, LIMITS) == -9
    calls = process.calls
    assert calls.index("terminate") < calls.index(("join", 1.5)) < calls.index("kill")
    assert calls.index("kill") < calls.index(("join", 2.5))


def test_a_process_that_survives_kill_is_a_supervisor_error():
    process = FakeProcess(dies_on=None)
    with pytest.raises(worker.SupervisorError, match="could not be reaped"):
        worker.reap(process, LIMITS)
    assert "kill" in process.calls


# --- kernel isolation -------------------------------------------------------------------------


def _loaded_after_import(module: str) -> list[str]:
    code = (
        "import sys; sys.path.insert(0, sys.argv[1]); import " + module + "; "
        "print(','.join(m for m in ('build123d', 'OCP') if m in sys.modules))"
    )
    done = subprocess.run(
        [sys.executable, "-I", "-c", code, SRC], capture_output=True, text=True, timeout=60
    )
    assert done.returncode == 0, done.stderr
    return [m for m in done.stdout.strip().split(",") if m]


def test_importing_the_supervisor_does_not_load_the_cad_kernel():
    assert _loaded_after_import("tolerance_arena.native") == ["build123d", "OCP"], (
        "positive control: importing the adapter must load the kernel, or this test cannot fail"
    )
    assert _loaded_after_import("tolerance_arena.worker") == []
