# SPDX-License-Identifier: EUPL-1.2
"""``arena doctor``: environment, versions and the capabilities this build advertises (issue 3).

A doctor that checks nothing and prints "ok" is worse than none, so an empty list, a check that
raises and a check that returns a wrong value must each read as a missing capability.
"""

from __future__ import annotations

import json
import math
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from kernel_stubs import measurement

import tolerance_arena
from tolerance_arena import cli, doctor
from tolerance_arena.worker import CadWorker, WorkerLimits, WorkerStats

OK = doctor.Capability("alpha", lambda: doctor.Outcome(True, "fine", {"alpha_s": 1.5}))
BAD = doctor.Capability("beta", lambda: doctor.Outcome(False, "kernel not found"))


def _boom() -> doctor.Outcome:
    raise RuntimeError("boom")


RAISES = doctor.Capability("gamma", _boom)


# --- the report -------------------------------------------------------------------------------


def test_a_report_is_ok_only_when_every_capability_is_ok():
    second = doctor.Capability("alpha_two", lambda: doctor.Outcome(True, "also fine"))
    assert doctor.build_report([OK, second]).ok
    assert not doctor.build_report([OK, BAD]).ok


def test_an_empty_list_of_capabilities_is_not_ok():
    report = doctor.build_report([])
    assert not report.ok and "no capability was checked" in doctor.render_text(report)


def test_a_check_that_raises_is_a_missing_capability_not_a_crash():
    report = doctor.build_report([OK, RAISES])
    gamma = report.capabilities[1]
    assert not report.ok and gamma.status == "missing"
    assert "RuntimeError: boom" in gamma.detail


def test_measurements_from_every_check_are_collected():
    report = doctor.build_report(
        [OK, doctor.Capability("d", lambda: doctor.Outcome(True, "", {"d_s": 2.0}))]
    )
    assert report.measurements == {"alpha_s": 1.5, "d_s": 2.0}


def test_text_report_lists_the_environment_each_capability_and_the_verdict():
    text = doctor.render_text(doctor.build_report([OK, BAD]))
    for key in (
        "os: ",
        "python: ",
        "build123d: ",
        "cadquery-ocp-novtk: ",
        "ocp: ",
        "occt: not exposed by OCP",
        "tolerance-arena: ",
        "worker_start_method: spawn",
        "worker_limits: deadline_s=10.0 terminate_grace_s=2.0",
        "capability.alpha: ok (fine)",
        "capability.beta: MISSING (kernel not found)",
        "measurement.alpha_s: 1.5",
        "relation_policy: separated only",
        "not_advertised: ",
    ):
        assert key in text, key
    assert text.splitlines()[-1] == "doctor: capability missing"


def test_text_report_ends_with_ok_when_everything_works():
    assert doctor.render_text(doctor.build_report([OK])).splitlines()[-1] == "doctor: ok"


def test_json_report_carries_the_same_facts():
    document = doctor.report_document(doctor.build_report([OK, BAD]))
    assert document["ok"] is False
    assert [c["name"] for c in document["capabilities"]] == ["alpha", "beta"]
    assert document["capabilities"][1] == {
        "name": "beta",
        "status": "missing",
        "detail": "kernel not found",
    }
    assert document["measurements"] == {"alpha_s": 1.5}
    assert document["environment"]["python"]
    json.dumps(document, allow_nan=False)  # plain JSON, no NaN


# --- the types refuse impossible states -------------------------------------------------------


@pytest.mark.parametrize("ok", ["yes", 1, 0, None, 1.0])
def test_an_outcome_needs_a_real_boolean(ok):
    with pytest.raises(ValueError, match="ok"):
        doctor.Outcome(ok, "detail")


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf, "1.0", None, True])
def test_an_outcome_refuses_a_measurement_that_is_not_a_finite_number(bad):
    with pytest.raises(ValueError, match="measurement"):
        doctor.Outcome(True, "detail", {"x_s": bad})


def test_an_outcome_refuses_a_measurement_without_a_text_name():
    with pytest.raises(ValueError, match="measurement"):
        doctor.Outcome(True, "detail", {1: 2.0})  # type: ignore[dict-item]


def test_an_outcome_keeps_its_own_read_only_copy_of_the_measurements():
    source = {"x_s": 1.5}
    outcome = doctor.Outcome(True, "detail", source)
    source["x_s"] = 99.0
    assert outcome.measurements["x_s"] == 1.5
    with pytest.raises(TypeError):
        outcome.measurements["y_s"] = 1.0  # type: ignore[index]


def test_a_capability_status_is_ok_or_missing():
    assert doctor.CapabilityResult("a", "ok", "").status == "ok"
    with pytest.raises(ValueError, match="status"):
        doctor.CapabilityResult("a", "maybe", "")  # type: ignore[arg-type]


def test_a_report_exposes_read_only_mappings():
    report = doctor.build_report([OK])
    with pytest.raises(TypeError):
        report.environment["os"] = "elsewhere"  # type: ignore[index]
    with pytest.raises(TypeError):
        report.measurements["x_s"] = 1.0  # type: ignore[index]


def test_a_check_that_returns_something_else_than_an_outcome_is_a_missing_capability():
    report = doctor.build_report([doctor.Capability("none", lambda: None), OK])  # type: ignore[arg-type,return-value]
    assert [c.status for c in report.capabilities] == ["missing", "ok"]
    assert "NoneType" in report.capabilities[0].detail and not report.ok


def test_a_check_whose_outcome_is_invalid_is_a_missing_capability():
    def bad_outcome() -> doctor.Outcome:
        return doctor.Outcome(True, "detail", {"x_s": math.nan})

    report = doctor.build_report([doctor.Capability("nan", bad_outcome)])
    assert report.capabilities[0].status == "missing" and not report.ok


def test_two_capabilities_with_the_same_name_are_refused():
    with pytest.raises(ValueError, match="alpha"):
        doctor.build_report([OK, OK])


def test_two_checks_measuring_the_same_key_are_refused():
    other = doctor.Capability("other", lambda: doctor.Outcome(True, "", {"alpha_s": 2.0}))
    with pytest.raises(ValueError, match="alpha_s"):
        doctor.build_report([OK, other])


# --- the worker the report describes -----------------------------------------------------------


class _DescribedWorker:
    start_method = "forkserver"
    limits = WorkerLimits(deadline_s=3.0, terminate_grace_s=0.5, kill_wait_s=1.5)


def test_the_text_report_prints_the_limits_and_start_method_of_the_worker_it_checked():
    text = doctor.render_text(doctor.build_report([OK]), _DescribedWorker())
    assert "worker_start_method: forkserver" in text
    assert "worker_limits: deadline_s=3.0 terminate_grace_s=0.5 kill_wait_s=1.5" in text


def test_the_real_supervisor_describes_itself_as_spawn_with_its_own_limits():
    worker = CadWorker(limits=WorkerLimits(deadline_s=7.0))
    assert worker.start_method == "spawn"
    text = doctor.render_text(doctor.build_report([OK]), worker)
    assert "worker_start_method: spawn" in text and "deadline_s=7.0" in text


def test_the_json_report_carries_the_worker_description_when_there_is_one():
    document = doctor.report_document(doctor.build_report([OK]), _DescribedWorker())
    assert document["worker"] == {
        "start_method": "forkserver",
        "deadline_s": 3.0,
        "terminate_grace_s": 0.5,
        "kill_wait_s": 1.5,
    }


def test_a_worker_that_has_not_reported_memory_adds_no_memory_measurement():
    class Quiet:
        pid = 1
        generation = 1
        stats = WorkerStats(starts=1, startup_s=0.5, queries=1, last_query_s=0.01)
        measure = staticmethod(lambda _scenario: measurement(0.8))

    assert Quiet.stats.peak_rss_kib is None
    outcome = doctor._worker_round_trip(Quiet())
    assert "worker_peak_rss_mib" not in outcome.measurements
    assert outcome.measurements["worker_startup_s"] == 0.5 and outcome.ok


def test_a_worker_that_reported_memory_adds_it_in_mib():
    class Loud:
        pid = 1
        generation = 1
        stats = WorkerStats(
            starts=1, startup_s=0.5, queries=1, last_query_s=0.01, peak_rss_kib=2048
        )
        measure = staticmethod(lambda _scenario: measurement(0.8))

    assert doctor._worker_round_trip(Loud()).measurements["worker_peak_rss_mib"] == 2.0


def test_a_new_supervisor_has_no_memory_figure_until_a_worker_reports_one():
    assert CadWorker().stats.peak_rss_kib is None


# --- the command ------------------------------------------------------------------------------


def test_the_command_exits_2_when_a_capability_is_missing(capsys):
    assert cli.main(["doctor"], capabilities=[OK, BAD]) == 2
    assert "capability.beta: MISSING" in capsys.readouterr().out


def test_the_command_exits_0_when_every_capability_is_ok(capsys):
    assert cli.main(["doctor"], capabilities=[OK]) == 0
    assert capsys.readouterr().out.splitlines()[-1] == "doctor: ok"


def test_the_command_exits_2_for_an_empty_capability_list(capsys):
    assert cli.main(["doctor"], capabilities=[]) == 2


def test_the_command_can_print_one_json_document(capsys):
    assert cli.main(["doctor", "--json"], capabilities=[OK, BAD]) == 2
    assert json.loads(capsys.readouterr().out)["ok"] is False


# --- the real checks --------------------------------------------------------------------------


@pytest.fixture
def real_worker():
    from tolerance_arena.worker import CadWorker

    with CadWorker() as worker:
        yield worker


@pytest.mark.native
def test_the_real_doctor_finds_every_advertised_capability_working(real_worker):
    report = doctor.build_report(doctor.default_capabilities(real_worker))
    assert [c.name for c in report.capabilities] == [
        "kernel_distance_query",
        "failed_query_reporting",
        "worker_round_trip",
        "worker_recovery",
    ]
    assert report.ok, [(c.name, c.detail) for c in report.capabilities if c.status != "ok"]
    for key in ("worker_startup_s", "worker_query_ms", "worker_peak_rss_mib"):
        assert report.measurements[key] > 0, key


def _capability(real_worker, name):
    return next(c for c in doctor.default_capabilities(real_worker) if c.name == name)


@pytest.mark.native
def test_the_distance_check_fails_when_the_kernel_answers_wrongly(monkeypatch, real_worker):
    from tolerance_arena import verify as v

    wrong = measurement(3.0)
    monkeypatch.setattr(v, "measure_scenario", lambda _scenario: wrong)
    outcome = _capability(real_worker, "kernel_distance_query").check()
    assert outcome.ok is False and "3" in outcome.detail


@pytest.mark.native
def test_the_failure_check_fails_when_an_invalid_shape_gets_a_number(monkeypatch, real_worker):
    from tolerance_arena import native

    monkeypatch.setattr(
        native,
        "measure_distance",
        lambda *_a: measurement(4.0),
    )
    outcome = _capability(real_worker, "failed_query_reporting").check()
    assert outcome.ok is False


@pytest.mark.native
def test_the_failure_check_fails_when_the_wrong_reason_code_is_raised(monkeypatch, real_worker):
    from tolerance_arena import native
    from tolerance_arena.kernel_types import NativeQueryError

    def wrong_reason(*_args):
        raise NativeQueryError("something_else")

    monkeypatch.setattr(native, "measure_distance", wrong_reason)
    outcome = _capability(real_worker, "failed_query_reporting").check()
    assert outcome.ok is False and "raised something_else" in outcome.detail


@pytest.mark.native
def test_the_round_trip_check_fails_when_the_worker_answers_wrongly(real_worker):
    class Liar:
        pid = 1
        generation = 1
        stats = SimpleNamespace(startup_s=1.0, last_query_s=0.01, peak_rss_kib=1000)

        def measure(self, _scenario):
            return measurement(3.0)

    outcome = _capability(Liar(), "worker_round_trip").check()
    assert outcome.ok is False


@pytest.mark.native
def test_the_recovery_check_fails_when_the_worker_keeps_the_same_process():
    sleeper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])

    class Stubborn:
        """Answers correctly after the kill but never starts a fresh process."""

        pid = sleeper.pid
        generation = 1
        stats = SimpleNamespace(startup_s=1.0, last_query_s=0.01, peak_rss_kib=1000)

        def measure(self, _scenario):
            return measurement(0.8)

    try:
        outcome = _capability(Stubborn(), "worker_recovery").check()
    finally:
        sleeper.kill()
        sleeper.wait()
    assert outcome.ok is False and "did not start a fresh process" in outcome.detail


@pytest.mark.native
def test_the_recovery_check_fails_when_there_is_no_process_to_stop():
    class Idle:
        pid = None
        generation = 0
        stats = SimpleNamespace(startup_s=None, last_query_s=None, peak_rss_kib=0)

        def measure(self, _scenario):
            return measurement(0.8)

    outcome = _capability(Idle(), "worker_recovery").check()
    assert outcome.ok is False and "no worker process to stop" in outcome.detail


@pytest.mark.native
def test_the_recovery_check_fails_when_the_fresh_process_answers_wrongly():
    sleeper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])

    class Reborn:
        """Starts a fresh process after the kill, but the new process gives a wrong gap."""

        calls = 0
        stats = SimpleNamespace(startup_s=1.0, last_query_s=0.01, peak_rss_kib=1000)

        @property
        def pid(self):
            return sleeper.pid if self.calls < 2 else sleeper.pid + 1

        @property
        def generation(self):
            return 1 if self.calls < 2 else 2

        def measure(self, _scenario):
            self.calls += 1
            return measurement(3.0)

    try:
        outcome = _capability(Reborn(), "worker_recovery").check()
    finally:
        sleeper.kill()
        sleeper.wait()
    assert outcome.ok is False and "answered 3.0 mm" in outcome.detail


@pytest.mark.native
def test_arena_doctor_in_a_fresh_process_exits_zero():
    tree = str(Path(tolerance_arena.__file__).resolve().parents[1])
    env = {**os.environ, "PYTHONPATH": tree, "PYTHONDONTWRITEBYTECODE": "1"}
    imported = subprocess.run(
        [sys.executable, "-c", "import tolerance_arena; print(tolerance_arena.__file__)"],
        capture_output=True,
        text=True,
        timeout=60,
        env=env,
        check=False,
    )
    assert Path(imported.stdout.strip()).resolve() == Path(tolerance_arena.__file__).resolve(), (
        "the child must import the tree under test"
    )
    done = subprocess.run(
        [sys.executable, "-m", "tolerance_arena.cli", "doctor"],
        capture_output=True,
        text=True,
        timeout=120,
        env=env,
        check=False,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert "capability.worker_recovery: ok" in done.stdout
    assert done.stdout.splitlines()[-1] == "doctor: ok"


@pytest.mark.native
def test_the_command_checks_the_real_capabilities_by_default(capsys):
    assert cli.main(["doctor"]) == 0
    text = capsys.readouterr().out
    for name in ("kernel_distance_query", "worker_round_trip", "worker_recovery"):
        assert f"capability.{name}: ok" in text, name
    assert text.splitlines()[-1] == "doctor: ok"


# --- issue 27 property: the report fails closed -------------------------------------------------


def _check_returning(outcome):
    if outcome == "raise":

        def check():
            raise RuntimeError("boom")

    elif outcome == "wrong type":

        def check():
            return "ok"

    else:

        def check():
            return doctor.Outcome(outcome, "detail")

    return check


@settings(max_examples=100, deadline=None)
@given(
    outcomes=st.lists(
        st.one_of(st.just(True), st.just(False), st.just("raise"), st.just("wrong type")),
        max_size=6,
    )
)
def test_property_a_doctor_report_is_ok_only_when_every_check_ran_and_passed(outcomes):
    capabilities = [
        doctor.Capability(f"c{index}", _check_returning(outcome))
        for index, outcome in enumerate(outcomes)
    ]
    report = doctor.build_report(capabilities)
    expected = bool(outcomes) and all(outcome is True for outcome in outcomes)
    assert report.ok is expected
    assert [c.status for c in report.capabilities] == [
        "ok" if outcome is True else "missing" for outcome in outcomes
    ]


def test_the_not_advertised_list_leaves_out_what_the_tool_now_does():
    # STEP import (arena assembly) and GLB export (arena export-meshes) exist, so naming them as
    # missing would tell a reader that the tool cannot do what its README shows.
    assert "step_import" not in doctor.NOT_ADVERTISED
    assert "glb_export" not in doctor.NOT_ADVERTISED
    assert doctor.NOT_ADVERTISED == (
        "pairs_other_than_pin_obstacle",
        "intersection_and_containment_classification",
    )
