# SPDX-License-Identifier: EUPL-1.2
"""The CLI runs queries in the supervised worker by default (issue 3).

A kernel that crashes or hangs must end as ``indeterminate`` and exit status 2, never as 0 and never
as an unhandled error. ``--in-process`` is the opt-out for debugging.
"""

from __future__ import annotations

import json

import pytest
import worker_targets as targets

from tolerance_arena import cli, worker
from tolerance_arena import verify as v
from tolerance_arena.kernel_types import NativeMeasurement

GAP = NativeMeasurement(2.0, (0.0, 0.0, 0.0), (2.0, 0.0, 0.0), False, 1)
VERIFY = ["verify", "--angle-deg", "45", "--offset-mm", "0"]
SWEEP = ["sweep", "--angles-deg", "45,45", "--offsets-mm", "0"]


class FakeWorker:
    instances: list[FakeWorker] = []

    def __init__(self) -> None:
        self.calls = 0
        self.closed = False
        self.fail = False
        FakeWorker.instances.append(self)

    def __enter__(self) -> FakeWorker:
        return self

    def __exit__(self, *_exc) -> None:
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
