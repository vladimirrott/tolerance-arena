# SPDX-License-Identifier: EUPL-1.2
"""The supervised CAD worker with real spawned processes (spec section 7.2, issue 3).

The fault tests use the stand-in targets in ``worker_targets.py``: no kernel is loaded, so they run
in the fast gate. The last group runs the real kernel in a real worker and is marked ``native``.
Every test leaves no child process behind; the fixture checks that.
"""

from __future__ import annotations

import multiprocessing
import os
import signal
import threading
import time
from types import SimpleNamespace

import pytest
import worker_targets as targets

from tolerance_arena import worker
from tolerance_arena.kernel_types import FixtureError, NativeQueryError

SCN = SimpleNamespace(angle_deg=45.0, offset_mm=0.0)
FAST = {"startup_timeout_s": 20.0, "deadline_s": 5.0, "terminate_grace_s": 1.0, "kill_wait_s": 2.0}


@pytest.fixture(autouse=True)
def _per_test_alarm():
    """A missing deadline or timeout must fail a test, not hang the run until an outer cap."""

    def fire(_signum, _frame):
        raise TimeoutError("test exceeded 25 s: a supervisor deadline is missing")

    previous = signal.signal(signal.SIGALRM, fire)
    signal.alarm(25)
    yield
    signal.alarm(0)
    signal.signal(signal.SIGALRM, previous)


@pytest.fixture
def make_worker():
    made: list[worker.CadWorker] = []

    def make(target=None, **limits):
        instance = worker.CadWorker(target=target, limits=worker.WorkerLimits(**{**FAST, **limits}))
        made.append(instance)
        return instance

    yield make
    for instance in made:
        instance.close()
    assert multiprocessing.active_children() == [], "a test left a worker process running"


def gone(pid: int) -> bool:
    """True when no process table entry (not even a zombie) remains for ``pid``."""
    return not os.path.exists(f"/proc/{pid}")


def wait_until_dead(pid: int, timeout: float = 5.0) -> None:
    """Wait until every thread of ``pid`` has exited, without reaping it.

    /proc state 'Z' is not enough: OCCT runs threads, and the leader shows 'Z' while the others
    are still exiting. Only waitid(WNOWAIT) reports the whole thread group as finished.
    """
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if os.waitid(os.P_PID, pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is not None:
            return
        time.sleep(0.01)
    raise AssertionError(f"process {pid} did not exit")


# --- a normal query ---------------------------------------------------------------------------


def test_a_worker_answers_from_a_separate_process(make_worker):
    instance = make_worker(targets.good)
    measurement = instance.measure(SCN)
    assert measurement.distance_mm == 2.0 and measurement.solution_count == 1
    assert instance.pid is not None and instance.pid != os.getpid()
    assert instance.generation == 1


def test_the_worker_is_spawned_not_forked(make_worker):
    """A forked child would inherit the parent's module state; a spawned one imports it afresh."""
    targets.MARKER = "parent"
    try:
        instance = make_worker(targets.reports_marker)
        with pytest.raises(NativeQueryError) as raised:
            instance.measure(SCN)
    finally:
        targets.MARKER = "fresh"
    assert raised.value.reason_code == "marker_fresh"


def test_stats_record_startup_latency_and_peak_memory(make_worker):
    instance = make_worker(targets.good)
    assert instance.stats.queries == 0 and instance.stats.startup_s is None
    instance.measure(SCN)
    stats = instance.stats
    assert (stats.starts, stats.queries) == (1, 1)
    assert stats.startup_s > 0 and stats.last_query_s > 0 and stats.peak_rss_kib > 0


class _FakeConnection:
    def __init__(self, error: BaseException) -> None:
        self._error = error

    def poll(self, _timeout=None) -> bool:
        return True

    def recv_bytes(self, _maxlength=None) -> bytes:
        raise self._error


@pytest.mark.parametrize(
    "error, kind",
    [
        (EOFError(), "closed"),
        (ConnectionResetError(), "closed"),
        (BrokenPipeError(), "closed"),
        (OSError("bad message length"), "oversized"),
    ],
    ids=["eof", "reset", "broken_pipe", "oversized"],
)
def test_receive_classifies_by_what_recv_raised_not_by_a_snapshot_of_the_process(
    make_worker, error, kind
):
    instance = make_worker(targets.good)
    instance._conn = _FakeConnection(error)
    assert instance._receive(1.0) == (kind, b"")
    instance._conn = None


# --- errors the worker reports itself ---------------------------------------------------------


def test_a_query_error_keeps_its_reason_code_and_the_worker_survives(make_worker):
    instance = make_worker(targets.native_error)
    with pytest.raises(NativeQueryError) as first:
        instance.measure(SCN)
    pid = instance.pid
    assert (first.value.reason_code, first.value.detail) == ("kernel_not_done", "IsDone() is false")
    with pytest.raises(NativeQueryError):
        instance.measure(SCN)
    assert instance.pid == pid and instance.generation == 1, "an honest error needs no restart"


def test_a_fixture_error_reaches_the_caller_as_a_fixture_error(make_worker):
    instance = make_worker(targets.fixture_error)
    with pytest.raises(FixtureError, match="pin does not match"):
        instance.measure(SCN)
    assert instance.generation == 1


def test_a_reported_query_error_becomes_an_indeterminate_verdict(make_worker):
    from tolerance_arena import verify as v

    instance = make_worker(targets.native_error)
    result = v.evaluate(v.validate_scenario(45.0, 0.0), instance.measure)
    assert result.requirement_verdict == "indeterminate"
    assert result.reason_codes == ("kernel_query_failed",)
    assert result.native_error == "kernel_not_done" and result.minimum_distance_mm is None


# --- crash, hang, lies ------------------------------------------------------------------------


def test_a_crash_is_reported_and_the_next_query_runs_on_a_fresh_process_and_channel(make_worker):
    instance = make_worker(targets.crash_on_second)
    instance.measure(SCN)
    crashed_pid = instance.pid
    with pytest.raises(NativeQueryError) as raised:
        instance.measure(SCN)
    assert raised.value.reason_code == "worker_crashed" and "7" in raised.value.detail
    assert instance.last_exit_code == 7
    assert instance.pid is None, "nothing runs until the next query"
    assert gone(crashed_pid), "the crashed process must be reaped, not left as a zombie"
    assert instance.measure(SCN).distance_mm == 2.0  # the new process counts its queries from 0
    assert instance.pid not in (None, crashed_pid) and instance.generation == 2


def test_a_hang_hits_the_hard_deadline_and_the_process_is_terminated_and_reaped(make_worker):
    instance = make_worker(targets.hang_on_second, deadline_s=0.5, terminate_grace_s=1.0)
    instance.measure(SCN)
    hung_pid = instance.pid
    started = time.monotonic()
    with pytest.raises(NativeQueryError) as raised:
        instance.measure(SCN)
    elapsed = time.monotonic() - started
    assert raised.value.reason_code == "worker_timeout"
    assert 0.5 <= elapsed < 3.0, f"deadline 0.5 s plus grace 1.0 s, took {elapsed:.2f} s"
    assert instance.last_exit_code == -signal.SIGTERM
    assert gone(hung_pid)
    assert instance.measure(SCN).distance_mm == 2.0 and instance.generation == 2


def test_a_worker_that_ignores_terminate_is_killed(make_worker):
    instance = make_worker(targets.hang_ignoring_sigterm, deadline_s=0.5, terminate_grace_s=0.5)
    with pytest.raises(NativeQueryError) as raised:
        instance.measure(SCN)
    assert raised.value.reason_code == "worker_timeout"
    assert instance.last_exit_code == -signal.SIGKILL


def test_a_worker_that_died_while_idle_is_replaced_without_losing_the_query(make_worker):
    instance = make_worker(targets.good)
    instance.measure(SCN)
    pid = instance.pid
    os.kill(pid, signal.SIGKILL)
    wait_until_dead(pid)
    assert instance.measure(SCN).distance_mm == 2.0
    assert instance.pid != pid and instance.generation == 2


@pytest.mark.parametrize(
    "target, limits",
    [
        (targets.garbage_reply, {}),
        (targets.wrong_id, {}),
        (targets.oversized, {"max_message_bytes": 1024}),
    ],
    ids=["not_json", "wrong_id", "oversized"],
)
def test_a_dishonest_worker_is_a_protocol_error_and_is_replaced(make_worker, target, limits):
    instance = make_worker(target, **limits)
    for expected_generation in (1, 2):
        with pytest.raises(NativeQueryError) as raised:
            instance.measure(SCN)
        assert raised.value.reason_code == "worker_protocol_error"
        assert instance.generation == expected_generation
        assert instance.pid is None, "an untrusted worker is discarded, never reused"


def test_an_exception_in_the_handler_is_reported_and_the_worker_survives(make_worker):
    instance = make_worker(targets.raises_in_handler)
    with pytest.raises(NativeQueryError) as raised:
        instance.measure(SCN)
    assert raised.value.reason_code == "worker_exception"
    assert "RuntimeError: handler blew up" in raised.value.detail
    assert instance.generation == 1


def test_a_reply_the_child_cannot_encode_is_an_error_not_a_hang(make_worker):
    instance = make_worker(targets.nan_reply)
    with pytest.raises(NativeQueryError) as raised:
        instance.measure(SCN)
    assert raised.value.reason_code == "worker_exception"
    assert "could not be encoded" in raised.value.detail


def test_a_send_to_a_worker_that_just_died_is_a_crash_not_an_exception(make_worker):
    instance = make_worker(targets.good)
    instance.measure(SCN)
    process = instance._process
    os.kill(process.pid, signal.SIGKILL)
    wait_until_dead(process.pid)
    real_is_alive, answers = process.is_alive, iter([True])
    # Hide the death from the idle check once: the race that the send guard exists for.
    process.is_alive = lambda: next(answers, None) or real_is_alive()
    with pytest.raises(NativeQueryError) as raised:
        instance.measure(SCN)
    assert raised.value.reason_code == "worker_crashed"
    assert "before the request was sent" in raised.value.detail
    assert instance.last_exit_code == -signal.SIGKILL and instance.pid is None


# --- start-up failures ------------------------------------------------------------------------


def test_a_worker_that_never_reports_ready_is_a_start_failure(make_worker):
    instance = make_worker(targets.never_ready, startup_timeout_s=0.5)
    with pytest.raises(NativeQueryError) as raised:
        instance.measure(SCN)
    assert raised.value.reason_code == "worker_start_failed"
    assert instance.pid is None


def test_a_first_message_that_is_not_ready_is_a_start_failure(make_worker):
    instance = make_worker(targets.not_ready_first)
    with pytest.raises(NativeQueryError) as raised:
        instance.measure(SCN)
    assert raised.value.reason_code == "worker_start_failed" and "ready" in raised.value.detail
    assert instance.pid is None


def test_a_worker_that_exits_before_ready_reports_its_exit_code(make_worker):
    instance = make_worker(targets.exit_before_ready)
    with pytest.raises(NativeQueryError) as raised:
        instance.measure(SCN)
    assert raised.value.reason_code == "worker_start_failed" and "3" in raised.value.detail


# --- closing, quarantine, threads -------------------------------------------------------------


def test_close_ends_the_process_cleanly_and_later_queries_are_refused(make_worker):
    instance = make_worker(targets.good)
    instance.measure(SCN)
    pid = instance.pid
    instance.close()
    assert gone(pid) and instance.pid is None
    assert instance.last_exit_code == 0, "a shutdown message is a clean exit, not a signal"
    with pytest.raises(NativeQueryError) as raised:
        instance.measure(SCN)
    assert raised.value.reason_code == "worker_closed"
    instance.close()  # idempotent


def test_a_worker_used_as_a_context_manager_is_closed_on_exit():
    with worker.CadWorker(target=targets.good, limits=worker.WorkerLimits(**FAST)) as instance:
        instance.measure(SCN)
        pid = instance.pid
    assert gone(pid)


def test_closing_a_worker_that_never_started_is_harmless(make_worker):
    instance = make_worker(targets.good)
    instance.close()
    assert instance.generation == 0 and instance.pid is None


def test_a_failed_reap_quarantines_the_slot_and_refuses_further_work(make_worker, monkeypatch):
    real_reap = worker.reap

    def failing_reap(process, limits):
        real_reap(process, limits)  # really stop it, so this test leaks nothing
        raise worker.SupervisorError("simulated: the process could not be reaped")

    monkeypatch.setattr(worker, "reap", failing_reap)
    instance = make_worker(targets.hang_on_second, deadline_s=0.5, terminate_grace_s=0.5)
    instance.measure(SCN)
    with pytest.raises(worker.SupervisorError):
        instance.measure(SCN)
    started = instance.generation
    with pytest.raises(worker.SupervisorError, match="quarantined"):
        instance.measure(SCN)
    assert instance.generation == started, "nothing may be spawned on a quarantined slot"


def test_concurrent_callers_each_get_their_own_answer(make_worker):
    instance = make_worker(targets.echo_slow)
    outcomes: dict[tuple[int, int], bool] = {}
    errors: list[Exception] = []

    def run(caller: int) -> None:
        try:
            for step in range(2):
                angle = 10.0 * caller + step
                got = instance.measure(SimpleNamespace(angle_deg=angle, offset_mm=0.0))
                outcomes[(caller, step)] = got.distance_mm == angle
        except Exception as exc:  # noqa: BLE001 - collected and asserted below
            errors.append(exc)

    threads = [threading.Thread(target=run, args=(caller,)) for caller in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert errors == []
    assert len(outcomes) == 12 and all(outcomes.values())
    assert instance.generation == 1


# --- the real kernel in a real worker ---------------------------------------------------------


@pytest.fixture(scope="module")
def real_worker():
    with worker.CadWorker() as instance:
        yield instance


@pytest.mark.native
@pytest.mark.parametrize("angle, offset", [(45.0, 0.0), (45.0, -1.2), (0.0, 1.2), (20.0, 0.6)])
def test_the_real_worker_gives_exactly_the_in_process_result(real_worker, angle, offset):
    from tolerance_arena import verify as v

    scenario = v.validate_scenario(angle, offset)
    assert v.evaluate(scenario, real_worker.measure) == v.evaluate(scenario)


@pytest.mark.native
def test_the_real_worker_survives_a_kill_between_queries(real_worker):
    from tolerance_arena import verify as v

    scenario = v.validate_scenario(45.0, -1.2)
    before = v.evaluate(scenario, real_worker.measure)
    pid = real_worker.pid
    os.kill(pid, signal.SIGKILL)
    wait_until_dead(pid)
    after = v.evaluate(scenario, real_worker.measure)
    assert after == before and after.requirement_verdict == "violated"
    assert real_worker.pid != pid


@pytest.mark.native
def test_the_real_worker_refuses_an_out_of_range_scenario_and_stays_up(real_worker):
    real_worker.measure(SimpleNamespace(angle_deg=45.0, offset_mm=0.0))  # make sure it is running
    pid = real_worker.pid
    with pytest.raises(NativeQueryError) as raised:
        real_worker.measure(SimpleNamespace(angle_deg=500.0, offset_mm=0.0))
    assert raised.value.reason_code == "worker_invalid_request"
    assert "angle_deg" in raised.value.detail
    assert real_worker.pid == pid


@pytest.mark.native
@pytest.mark.parametrize(
    "raised, expected",
    [
        (FixtureError("pin does not match"), {"kind": "fixture", "detail": "pin does not match"}),
        (
            NativeQueryError("kernel_not_done", "IsDone() is false"),
            {"kind": "native", "reason_code": "kernel_not_done", "detail": "IsDone() is false"},
        ),
    ],
    ids=["fixture", "native"],
)
def test_the_child_handler_turns_kernel_side_errors_into_error_replies(
    monkeypatch, raised, expected
):
    from tolerance_arena import verify as v

    def failing(_scenario):
        raise raised

    monkeypatch.setattr(v, "measure_scenario", failing)
    assert worker._measure_handler({"id": 1, "angle_deg": 45.0, "offset_mm": 0.0}) == {
        "ok": False,
        **expected,
    }


@pytest.mark.native
def test_the_child_handler_answers_a_valid_request_with_the_kernel_measurement():
    reply = worker._measure_handler({"id": 1, "angle_deg": 45.0, "offset_mm": -1.2})
    assert reply["ok"] is True and reply["distance_mm"] == pytest.approx(0.8, abs=1e-9)
    assert reply["inner_solution"] is False and len(reply["point_on_first_mm"]) == 3
