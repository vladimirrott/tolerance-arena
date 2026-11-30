# SPDX-License-Identifier: EUPL-1.2
"""The CLI runs queries in the supervised worker by default (issue 3).

A kernel that crashes or hangs must end as ``indeterminate`` and exit status 2, never as 0 and never
as an unhandled error. ``--in-process`` is the opt-out for debugging.
"""

from __future__ import annotations

import json

import pytest
import worker_targets as targets
from kernel_stubs import measurement

from tolerance_arena import cli, worker
from tolerance_arena import verify as v
from tolerance_arena.kernel_types import NativeMeasurement

GAP = measurement(2.0)
VERIFY = ["verify", "--angle-deg", "45", "--offset-mm", "0"]
SWEEP = ["sweep", "--angles-deg", "45,45", "--offsets-mm", "0"]


class FakeWorker:
    instances: list[FakeWorker] = []
    limits = worker.WorkerLimits()
    start_method = "spawn"

    def __init__(self) -> None:
        self.calls = 0
        self.closed = False
        self.fail = False
        FakeWorker.instances.append(self)

    def __enter__(self) -> FakeWorker:
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    def close(self) -> None:
        self.closed = True

    def measure(self, _scenario) -> NativeMeasurement:
        self.calls += 1
        if self.fail:
            raise RuntimeError("worker exploded")
        return GAP


@pytest.fixture
def fake_worker(monkeypatch):
    FakeWorker.instances = []
    monkeypatch.setattr(cli, "CadWorker", FakeWorker)
    return FakeWorker


def test_verify_runs_in_one_supervised_worker_by_default(fake_worker):
    assert cli.main(VERIFY) == 0
    (instance,) = fake_worker.instances
    assert instance.calls == 1 and instance.closed


def test_a_sweep_uses_one_worker_for_the_whole_grid(fake_worker):
    assert cli.main(SWEEP) == 0
    (instance,) = fake_worker.instances
    assert instance.calls == 2 and instance.closed


def test_the_worker_is_closed_even_when_the_run_fails(fake_worker, monkeypatch, capsys):
    monkeypatch.setattr(
        FakeWorker, "measure", lambda self, s: (_ for _ in ()).throw(RuntimeError("x"))
    )
    assert cli.main(VERIFY) == 2
    assert fake_worker.instances[0].closed
    assert "RuntimeError" in capsys.readouterr().err


@pytest.mark.parametrize("command", [VERIFY, SWEEP], ids=["verify", "sweep"])
def test_in_process_skips_the_worker(fake_worker, monkeypatch, command):
    monkeypatch.setattr(v, "measure_scenario", lambda _scenario: GAP)
    assert cli.main([*command, "--in-process"]) == 0
    assert fake_worker.instances == []


def test_an_injected_measure_is_used_and_no_worker_starts(fake_worker):
    assert cli.main(VERIFY, measure=lambda _scenario: GAP) == 0
    assert fake_worker.instances == []


def test_a_crashing_worker_ends_as_indeterminate_with_exit_2_never_0(monkeypatch, capsys):
    limits = worker.WorkerLimits(startup_timeout_s=20.0, deadline_s=5.0, terminate_grace_s=1.0)
    monkeypatch.setattr(
        cli, "CadWorker", lambda: worker.CadWorker(target=targets.crash_on_second, limits=limits)
    )
    assert cli.main([*SWEEP, "--json"]) == 2
    document = json.loads(capsys.readouterr().out)
    first, second = document["results"]
    assert first["requirement_verdict"] == "satisfied"
    assert second["requirement_verdict"] == "indeterminate"
    assert second["native_error"] == "worker_crashed"
    assert document["campaign_conclusion"] == "inconclusive"


def test_a_hanging_worker_ends_as_indeterminate_with_exit_2(monkeypatch, capsys):
    limits = worker.WorkerLimits(
        startup_timeout_s=20.0, deadline_s=0.5, terminate_grace_s=1.0, kill_wait_s=2.0
    )
    monkeypatch.setattr(
        cli, "CadWorker", lambda: worker.CadWorker(target=targets.hang_on_second, limits=limits)
    )
    assert cli.main([*SWEEP, "--json"]) == 2
    results = json.loads(capsys.readouterr().out)["results"]
    assert results[1]["native_error"] == "worker_timeout"


# --- a failed close never discards a verdict --------------------------------------------------


class UnclosableWorker(FakeWorker):
    """A worker whose process cannot be reaped when the CLI closes it."""

    def close(self) -> None:
        self.closed = True
        raise worker.SupervisorError("process 99 could not be reaped after terminate and kill")


def test_a_failed_close_keeps_the_printed_verdict_and_its_exit_code(monkeypatch, capsys):
    monkeypatch.setattr(cli, "CadWorker", UnclosableWorker)
    assert cli.main(VERIFY) == 0
    captured = capsys.readouterr()
    assert "verdict: satisfied" in captured.out
    assert "warning:" in captured.err and "the result above stands" in captured.err
    assert "could not be reaped" in captured.err


def test_a_failed_close_after_a_violation_still_exits_one(monkeypatch, capsys):
    monkeypatch.setattr(cli, "CadWorker", UnclosableWorker)
    monkeypatch.setattr(UnclosableWorker, "measure", lambda self, _s: measurement(0.8))
    assert cli.main(["verify", "--angle-deg", "45", "--offset-mm=-1.2"]) == 1
    assert "verdict: violated" in capsys.readouterr().out


def test_a_failed_close_does_not_replace_an_error_already_in_flight(monkeypatch, capsys):
    monkeypatch.setattr(cli, "CadWorker", UnclosableWorker)
    monkeypatch.setattr(
        UnclosableWorker, "measure", lambda self, _s: (_ for _ in ()).throw(RuntimeError("first"))
    )
    assert cli.main(VERIFY) == 2
    err = capsys.readouterr().err
    assert "RuntimeError" in err and "first" in err
    assert "warning:" in err, "the close failure is still reported"


def test_a_failed_close_in_the_real_supervisor_keeps_the_verdict(monkeypatch, capsys):
    real_reap = worker.reap

    def failing_reap(process, limits):
        real_reap(process, limits)  # really stop it, so this test leaks nothing
        raise worker.SupervisorError("simulated: the process could not be reaped")

    monkeypatch.setattr(worker, "reap", failing_reap)
    limits = worker.WorkerLimits(startup_timeout_s=20.0, deadline_s=5.0, terminate_grace_s=1.0)
    monkeypatch.setattr(
        cli, "CadWorker", lambda: worker.CadWorker(target=targets.good, limits=limits)
    )
    assert cli.main(VERIFY) == 0
    captured = capsys.readouterr()
    assert "verdict: satisfied" in captured.out and "the result above stands" in captured.err


def test_a_failed_close_after_doctor_keeps_its_report(monkeypatch, capsys):
    from tolerance_arena import doctor

    monkeypatch.setattr(cli, "CadWorker", UnclosableWorker)
    monkeypatch.setattr(
        doctor,
        "default_capabilities",
        lambda _w: [doctor.Capability("alpha", lambda: doctor.Outcome(True, "fine"))],
    )
    assert cli.main(["doctor"], capabilities=None) == 0
    captured = capsys.readouterr()
    assert "doctor: ok" in captured.out and "the result above stands" in captured.err


def test_doctor_with_no_injected_capabilities_checks_the_default_ones_on_its_own_worker(
    fake_worker, monkeypatch, capsys
):
    seen = []

    def default_capabilities(given):
        seen.append(given)
        return [doctor_module.Capability("alpha", lambda: doctor_module.Outcome(True, "fine"))]

    from tolerance_arena import doctor as doctor_module

    monkeypatch.setattr(doctor_module, "default_capabilities", default_capabilities)
    assert cli.main(["doctor"], capabilities=None) == 0
    (instance,) = fake_worker.instances
    assert seen == [instance] and instance.closed
    assert "worker_start_method: spawn" in capsys.readouterr().out
