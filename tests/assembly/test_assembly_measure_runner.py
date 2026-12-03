"""The supervised child process behind ``assembly.measure``, with stand-in workers and no kernel.

A query runs in a spawned child under a hard deadline. These tests use the stand-ins in
``pose_measure_targets.py`` and ``worker_targets.py``: no CAD library is loaded, so they belong to
the fast gate. The real kernel behind the same runner is tested in
``test_assembly_measure_kernel.py``.
"""

from __future__ import annotations

import multiprocessing
import os
import signal
import time

import pose_measure_targets as stand_ins
import pytest
import worker_targets as targets

from tolerance_arena import motion, worker
from tolerance_arena.assembly import measure
from tolerance_arena.kernel_types import NativeQueryError

FAST = {"startup_timeout_s": 20.0, "deadline_s": 5.0, "terminate_grace_s": 1.0, "kill_wait_s": 2.0}
FIRST = motion.translation(3.0, 4.0, 5.0)
SECOND = motion.rotation_about_axis((0.0, 0.0, 1.0), 90.0)


@pytest.fixture(autouse=True)
def _per_test_alarm():
    """A missing deadline must fail a test, not hang the run until an outer cap."""

    def fire(_signum, _frame):
        raise TimeoutError("test exceeded 25 s: a supervisor deadline is missing")

    previous = signal.signal(signal.SIGALRM, fire)
    signal.alarm(25)
    yield
    signal.alarm(0)
    signal.signal(signal.SIGALRM, previous)


@pytest.fixture
def make_worker():
    made: list[measure._PoseWorker] = []
    before = {child.pid for child in multiprocessing.active_children()}

    def make(target, **limits):
        instance = measure._PoseWorker(
            limits=worker.WorkerLimits(**{**FAST, **limits}), target=target
        )
        made.append(instance)
        return instance

    yield make
    for instance in made:
        instance.close()
    left = {child.pid for child in multiprocessing.active_children()} - before
    assert not left, f"a test left worker processes running: {sorted(left)}"


def gone(pid: int) -> bool:
    return not os.path.exists(f"/proc/{pid}")


def test_the_default_deadline_is_ten_seconds():
    assert measure.DEFAULT_LIMITS.deadline_s == 10.0


def test_both_placements_reach_the_child_in_the_order_first_then_second(make_worker):
    instance = make_worker(stand_ins.echo)
    answer = instance.query(FIRST, SECOND)
    # distance is the x translation of the first placement, so 3.0 proves that the first placement
    # travelled first; the witnesses carry the first rotation vector and the second translation.
    assert answer.distance_mm == 3.0
    assert answer.point_on_first_mm == pytest.approx(FIRST.rotation_xyzw[:3])
    assert answer.point_on_second_mm == pytest.approx(SECOND.translation_mm)
    swapped = instance.query(SECOND, FIRST)
    assert swapped.distance_mm == 0.0
    assert swapped.point_on_second_mm == pytest.approx((3.0, 4.0, 5.0))


def test_the_full_rotation_travels_in_xyzw_order(make_worker):
    instance = make_worker(stand_ins.echo)
    answer = instance.query(SECOND, FIRST)
    assert answer.point_on_first_mm == pytest.approx(SECOND.rotation_xyzw[:3])
    assert SECOND.rotation_xyzw[2] != 0.0, "a quarter turn about z has a z component"


def test_a_hanging_query_is_killed_at_the_deadline_and_reported_as_a_timeout(make_worker):
    instance = make_worker(targets.hang_on_second, deadline_s=0.5)
    instance.query(FIRST, SECOND)
    pid = instance.pid
    assert pid is not None and not gone(pid), "positive control: the child is running"
    started = time.monotonic()
    with pytest.raises(NativeQueryError) as info:
        instance.query(FIRST, SECOND)
    elapsed = time.monotonic() - started
    assert info.value.reason_code == "worker_timeout"
    assert elapsed < 10.0, f"the deadline of 0.5 s took {elapsed:.1f} s"
    assert instance.pid is None, "the hanging worker was not discarded"
    assert gone(pid), "the hanging child is still in the process table"
    assert instance.last_exit_code is not None and instance.last_exit_code < 0, (
        "stopped by a signal"
    )


def test_a_child_that_ignores_sigterm_is_still_killed(make_worker):
    instance = make_worker(targets.hang_ignoring_sigterm, deadline_s=0.5, terminate_grace_s=0.3)
    with pytest.raises(NativeQueryError) as info:
        instance.query(FIRST, SECOND)
    assert info.value.reason_code == "worker_timeout"
    assert instance.last_exit_code == -signal.SIGKILL


def test_after_a_timeout_the_next_query_starts_a_fresh_process(make_worker):
    instance = make_worker(targets.hang_on_second, deadline_s=0.5)
    instance.query(FIRST, SECOND)
    first_pid = instance.pid
    with pytest.raises(NativeQueryError):
        instance.query(FIRST, SECOND)
    assert first_pid is not None and gone(first_pid)
    assert instance.generation == 1
    instance.query(FIRST, SECOND)
    assert instance.generation == 2
    assert instance.pid != first_pid


def test_a_crash_is_an_error_not_a_measurement(make_worker):
    instance = make_worker(stand_ins.crash_in_query)
    with pytest.raises(NativeQueryError) as info:
        instance.query(FIRST, SECOND)
    assert info.value.reason_code == "worker_crashed"
    assert instance.pid is None


def test_a_kernel_error_keeps_its_reason_code(make_worker):
    instance = make_worker(stand_ins.kernel_error)
    with pytest.raises(NativeQueryError) as info:
        instance.query(FIRST, SECOND)
    assert info.value.reason_code == "kernel_not_done"
    assert instance.pid is not None, "an honest error reply keeps the worker"


def test_a_garbled_reply_is_a_protocol_error_and_the_worker_is_replaced(make_worker):
    instance = make_worker(targets.garbage_reply)
    with pytest.raises(NativeQueryError) as info:
        instance.query(FIRST, SECOND)
    assert info.value.reason_code == "worker_protocol_error"
    assert instance.pid is None


def test_a_closed_worker_refuses_queries(make_worker):
    instance = make_worker(stand_ins.echo)
    instance.query(FIRST, SECOND)
    instance.close()
    with pytest.raises(NativeQueryError) as info:
        instance.query(FIRST, SECOND)
    assert info.value.reason_code == "worker_closed"


def test_a_query_that_is_not_a_pair_of_transforms_is_refused_before_a_process_starts(
    make_worker,
):
    instance = make_worker(stand_ins.echo)
    with pytest.raises(NativeQueryError, match="worker_invalid_request"):
        instance.query(FIRST, (0.0, 0.0, 0.0))  # type: ignore[arg-type]
    assert instance.generation == 0


def test_a_child_that_died_while_idle_is_replaced_by_a_fresh_one(make_worker):
    instance = make_worker(stand_ins.echo)
    instance.query(FIRST, SECOND)
    pid = instance.pid
    assert pid is not None
    os.kill(pid, signal.SIGKILL)
    deadline = time.monotonic() + 5.0
    while os.waitid(os.P_PID, pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is None:
        assert time.monotonic() < deadline, "the killed child did not exit"
        time.sleep(0.01)
    answer = instance.query(FIRST, SECOND)
    assert answer.distance_mm == 3.0
    assert instance.generation == 2
    assert instance.pid not in (None, pid)


def test_a_quarantined_slot_refuses_queries(make_worker):
    instance = make_worker(stand_ins.echo)
    instance._quarantined = True  # what a failed reap leaves behind
    with pytest.raises(NativeQueryError) as info:
        instance.query(FIRST, SECOND)
    assert info.value.reason_code == "worker_unreapable"
    assert instance.generation == 0
    instance._quarantined = False


def test_an_oversized_reply_is_a_protocol_error_and_the_worker_is_replaced(make_worker):
    instance = make_worker(targets.oversized, max_message_bytes=1024)
    with pytest.raises(NativeQueryError) as info:
        instance.query(FIRST, SECOND)
    assert info.value.reason_code == "worker_protocol_error"
    assert "longer than 1024 bytes" in info.value.detail
    assert instance.pid is None


def test_a_reply_that_breaks_the_reader_is_a_protocol_error_and_the_worker_is_replaced(
    make_worker,
):
    # 60000 opening brackets raise RecursionError inside the JSON reader, not ValueError.
    instance = make_worker(targets.deeply_nested_reply)
    with pytest.raises(NativeQueryError) as info:
        instance.query(FIRST, SECOND)
    assert info.value.reason_code == "worker_protocol_error"
    assert "RecursionError" in info.value.detail
    assert instance.pid is None
