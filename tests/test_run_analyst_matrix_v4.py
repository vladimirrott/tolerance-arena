# SPDX-License-Identifier: EUPL-1.2
"""The v4 matrix runner (scripts/run_analyst_matrix_v4.py), tested without a provider.

Two kinds of child stand in for ``scripts/analyst_live_run.py``. A stub interpreter, a real
subprocess that records its argv and environment, covers the process boundary: the key in the
child's environment only, one process at a time, the box and effort the runner passes. A fake
``run_once`` function covers the whole 160-run matrix quickly. Neither reaches a provider, a
socket or the kernel, and no test needs a real key.
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
KEY = "gsk-v4-SECRET-value-0123456789"
ENSEMBLE = ROOT / "assets" / "evaluation" / "v4" / "ensemble.json"


def load_module(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


RUNNER = load_module("run_analyst_matrix_v4")
EV = load_module("analyst_eval")
REPORT = load_module("make_evaluation_report")
GEN = load_module("make_eval_ensemble")
PLAN = EV.v4_plan(GEN.load(ENSEMBLE))
HEADING = EV.V4_AMENDMENT_HEADING


def _git(repo, *args, env):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, env=env)


def make_repo(tmp_path, *, committed="2026-12-02T10:00:00Z", amendment=True, tag=True):
    """A scratch repository: the protocol with the amendment heading, a dummy script, a tag."""
    repo = tmp_path / "repo"
    (repo / "docs").mkdir(parents=True)
    (repo / "scripts").mkdir()
    (repo / "scripts" / "analyst_live_run.py").write_text("# stands in for the live script\n")
    text = "protocol\n" + (f"\n{HEADING}\nregistered\n" if amendment else "")
    (repo / "docs" / "analyst-evaluation-protocol.md").write_text(text, encoding="utf-8")
    env = {
        **{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
        "GIT_AUTHOR_NAME": "T",
        "GIT_AUTHOR_EMAIL": "t@example.com",
        "GIT_COMMITTER_NAME": "T",
        "GIT_COMMITTER_EMAIL": "t@example.com",
        "GIT_AUTHOR_DATE": committed,
        "GIT_COMMITTER_DATE": committed,
    }
    subprocess.run(["git", "init", "-q", str(repo)], check=True, env=env)
    _git(repo, "add", ".", env=env)
    _git(repo, "commit", "-q", "-m", "registered", env=env)
    if tag:
        _git(repo, "tag", "-a", "eval-v4", "-m", "rung v4", env=env)
    return repo


STUB = """#!{python}
import json, os, sys, time
from datetime import datetime, UTC
state = os.environ["STUB_DIR"]
log = os.path.join(state, "calls.jsonl")
calls = sum(1 for _ in open(log)) if os.path.exists(log) else 0
plan = json.load(open(os.path.join(state, "plan.json"))) if os.path.exists(
    os.path.join(state, "plan.json")) else {{}}
behaviour = plan.get(str(calls), "ok")
args = sys.argv[1:]
out = args[args.index("--out") + 1]
angle = [float(v) for v in args[args.index("--angle-range") + 1:args.index("--angle-range") + 3]]
offset = [float(v) for v in args[args.index("--offset-range") + 1:args.index("--offset-range") + 3]]
lock = os.path.join(state, "busy")
try:
    os.close(os.open(lock, os.O_CREAT | os.O_EXCL))
except FileExistsError:
    behaviour = "overlap"
with open(log, "a") as handle:
    handle.write(json.dumps({{
        "argv": sys.argv[1:], "cwd": os.getcwd(),
        "key_in_env": bool(os.environ.get("GROQ_API_KEY")),
        "pythonpath": os.environ.get("PYTHONPATH"),
        "effort": os.environ.get("TOLERANCE_ARENA_REASONING_EFFORT"), "behaviour": behaviour,
    }}) + "\\n")
print("child saw", os.environ.get("GROQ_API_KEY"))
time.sleep(0.01)
try:
    if behaviour in ("exit3", "overlap"):
        sys.exit(3)
    if behaviour == "exit2":
        sys.exit(2)
    failed = behaviour == "provider_error"
    verdicts = ["satisfied", "violated"] if behaviour == "hit" else ["satisfied"]
    record = {{
        "status": "provider_error" if failed else "completed",
        "error_code": None,
        "started_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "outcome": "failure_found" if "violated" in verdicts else "no_failure_found",
        "budget": {{"model_requests": {{"used": 4, "limit": 4}}}},
        "measured": [{{"result_id": "res-%016x" % i, "angle_deg": 1.0, "offset_mm": 0.0,
                      "verdict": v, "gap_mm": 1.0}} for i, v in enumerate(verdicts)],
        "usage": None if failed else {{"inputTokens": 100000, "outputTokens": 5000,
                                       "totalTokens": 105000}},
        "analysis": None if failed else {{"summary": "Measured poses.", "evidence_ids": [],
                                          "suggested_next_action": "stop"}},
        "analysis_source": "harness" if failed else "model",
        "parameter_box": {{"angle_deg": angle, "offset_mm": offset}},
    }}
    with open(out, "w") as handle:
        json.dump(record, handle)
    sys.exit(0)
finally:
    if os.path.exists(lock):
        os.unlink(lock)
"""


def make_stub(tmp_path, plan=None):
    state = tmp_path / "stub"
    state.mkdir()
    if plan:
        (state / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
    stub = tmp_path / "stub-python"
    stub.write_text(STUB.format(python=sys.executable), encoding="utf-8")
    stub.chmod(0o755)
    return stub, state


def calls_of(state):
    path = state / "calls.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.is_file() else []


def env_with(key=KEY, **extra):
    env = {k: v for k, v in os.environ.items() if k not in ("GROQ_API_KEY", EV.SPEND_LIMIT_ENV)}
    if key is not None:
        env["GROQ_API_KEY"] = key
    env.update(extra)
    return env


def run_main(tmp_path, repo, *, environ, extra=(), python=None, run_once=None, state=None):
    argv = [
        "--repo",
        str(repo),
        "--out-root",
        str(tmp_path / "out"),
        "--ensemble",
        str(ENSEMBLE),
    ]
    if python is not None:
        argv += ["--python", str(python)]
    argv += list(extra)
    if state is not None:
        environ = {**environ, "STUB_DIR": str(state)}
    return RUNNER.main(argv, environ=environ, run_once=run_once)


def fake_record(run, *, behaviour="ok"):
    verdicts = ["satisfied", "violated"] if behaviour == "hit" else ["satisfied"]
    failed = behaviour == "provider_error"
    a0, a1, o0, o1 = run["box"]
    return {
        "status": "provider_error" if failed else "completed",
        "error_code": None,
        "started_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "outcome": "failure_found" if "violated" in verdicts else "no_failure_found",
        "budget": {"model_requests": {"used": 4, "limit": 4}},
        "measured": [
            {
                "result_id": f"res-{i:016x}",
                "angle_deg": 1.0,
                "offset_mm": 0.0,
                "verdict": v,
                "gap_mm": 1.0,
            }
            for i, v in enumerate(verdicts)
        ],
        "usage": None
        if failed
        else {"inputTokens": 1000, "outputTokens": 100, "totalTokens": 1100},
        "analysis": None
        if failed
        else {"summary": "Measured poses.", "evidence_ids": [], "suggested_next_action": "stop"},
        "analysis_source": "harness" if failed else "model",
        "parameter_box": {"angle_deg": [a0, a1], "offset_mm": [o0, o1]},
    }


class FakeChild:
    """A ``run_once`` that writes a record for the run it is given, like the live script does."""

    def __init__(self, behaviours=None, echo="", leak=None):
        self.behaviours = behaviours or {}
        self.echo = echo
        self.leak = leak
        self.runs = []

    def __call__(self, *, run, out, tree, python, env, secrets):
        index = len(self.runs)
        self.runs.append(run["name"])
        behaviour = self.behaviours.get(index, "ok")
        assert env["GROQ_API_KEY"] == KEY and secrets == [KEY]
        assert (tree / "scripts" / "analyst_live_run.py").is_file()
        if behaviour in ("exit3", "exit2"):
            return int(behaviour[-1]), self.echo or "the child failed"
        record = fake_record(run, behaviour=behaviour)
        if self.leak and record["analysis"]:
            record["analysis"]["summary"] = f"Measured poses with {self.leak} in the text."
        out.write_text(json.dumps(record), encoding="utf-8")
        return 0, self.echo or f"status=completed wrote={out}"


def stored(tmp_path):
    root = tmp_path / "out"
    return sorted(path for path in root.glob("cell-*/*.json"))


# --- the key ----------------------------------------------------------------------------------


@pytest.mark.parametrize("key", [None, ""])
def test_a_missing_or_empty_key_refuses_before_any_call(tmp_path, capsys, key):
    repo = make_repo(tmp_path)
    stub, state = make_stub(tmp_path)
    code = run_main(tmp_path, repo, environ=env_with(key=key), python=stub, state=state)
    assert code == 2
    err = capsys.readouterr().err
    assert "GROQ_API_KEY" in err and "no live call" in err
    assert calls_of(state) == []
    assert not (tmp_path / "out").exists()


def test_the_key_reaches_only_the_childs_environment_and_never_the_output(tmp_path, capsys):
    repo = make_repo(tmp_path)
    stub, state = make_stub(tmp_path)
    code = run_main(
        tmp_path,
        repo,
        environ=env_with(**{EV.SPEND_LIMIT_ENV: "0.45"}),  # 0.1 USD a run: stops after 5
        python=stub,
        state=state,
    )
    assert code == 3
    calls = calls_of(state)
    assert len(calls) == 5
    assert all(call["key_in_env"] for call in calls)
    assert all(KEY not in argument for call in calls for argument in call["argv"])
    captured = capsys.readouterr()
    assert KEY not in captured.out + captured.err
    texts = [
        path.read_text(encoding="utf-8") for path in (tmp_path / "out").rglob("*") if path.is_file()
    ]
    assert texts and all(KEY not in text for text in texts)
    assert "[redacted]" in (tmp_path / "out" / "matrix.log").read_text(encoding="utf-8")


def test_a_key_that_reaches_a_record_is_redacted_before_the_record_is_stored(tmp_path, capsys):
    repo = make_repo(tmp_path)
    child = FakeChild(leak=KEY)
    environ = env_with(**{EV.SPEND_LIMIT_ENV: "0.0035"})  # 0.0012 USD a run: stops after 3
    code = run_main(tmp_path, repo, environ=environ, run_once=child)
    assert code == 3 and len(stored(tmp_path)) == 3
    for path in stored(tmp_path):
        text = path.read_text(encoding="utf-8")
        assert KEY not in text and "[redacted]" in text
    captured = capsys.readouterr()
    assert KEY not in captured.out + captured.err


def test_the_child_gets_the_registered_box_the_effort_and_the_exported_tree(tmp_path):
    repo = make_repo(tmp_path)
    stub, state = make_stub(tmp_path)
    run_main(
        tmp_path, repo, environ=env_with(**{EV.SPEND_LIMIT_ENV: "0.15"}), python=stub, state=state
    )
    first, second = calls_of(state)[:2]
    assert first["argv"][0] == "scripts/analyst_live_run.py"
    assert first["argv"][
        first["argv"].index("--angle-range") + 1 : first["argv"].index("--angle-range") + 3
    ] == ["0.0", "90.0"]
    assert first["argv"][first["argv"].index("--offset-range") + 1 :][:2] == ["-1.2", "1.2"]
    assert first["effort"] == "low"
    assert first["pythonpath"] == str(Path(first["cwd"]) / "src")
    assert first["argv"].count("--out") == 1 and second["argv"].count("--out") == 1


def test_one_child_runs_at_a_time(tmp_path):
    repo = make_repo(tmp_path)
    stub, state = make_stub(tmp_path)
    run_main(
        tmp_path, repo, environ=env_with(**{EV.SPEND_LIMIT_ENV: "0.45"}), python=stub, state=state
    )
    assert {call["behaviour"] for call in calls_of(state)} == {"ok"}  # an overlap would say so


# --- order, names, records --------------------------------------------------------------------


def test_the_whole_matrix_runs_in_the_registered_order_and_stores_one_record_per_run(tmp_path):
    repo = make_repo(tmp_path)
    child = FakeChild()
    code = run_main(tmp_path, repo, environ=env_with(**{EV.SPEND_LIMIT_ENV: "100"}), run_once=child)
    assert code == 0
    assert child.runs == [run["name"] for run in PLAN]
    files = stored(tmp_path)
    assert len(files) == 160
    assert {f"{path.parent.name}/{path.stem}" for path in files} == {
        f"{run['folder']}/{run['name']}" for run in PLAN
    }
    record = json.loads((tmp_path / "out" / "cell-C-ensemble" / "v4-C-e07-run2.json").read_text())
    assert record["evaluation_cell"] == {
        "rung": "eval-v4",
        "cell": "C",
        "box_id": "e07",
        "run": 2,
        "effort": "low",
    }
    assert len(record["rung_sha"]) == 40
    ledger = (tmp_path / "out" / "ledger.jsonl").read_text().splitlines()
    assert len(ledger) == 160


def test_each_cell_gets_one_tally_block_in_the_matrix_log_and_it_equals_the_reports(tmp_path):
    repo = make_repo(tmp_path)
    run_main(tmp_path, repo, environ=env_with(**{EV.SPEND_LIMIT_ENV: "100"}), run_once=FakeChild())
    log = (tmp_path / "out" / "matrix.log").read_text(encoding="utf-8")
    shutil.copy(
        ENSEMBLE, tmp_path / "out" / "ensemble.json"
    )  # the report reads it beside the records
    loaded = REPORT.v4_load(tmp_path / "out")
    baselines = REPORT.ensemble_baselines(loaded["ensemble"])
    for cell, runs in zip("ABC", (20, 20, 120), strict=True):
        assert log.count(f"== v4 cell {cell}/3:") == 1
        assert log.count(f"== v4 cell {cell}/3 summary ==") == 1
        expected = REPORT.v4_cell_block(
            cell, loaded["by_cell"][cell], ensemble=loaded["ensemble"], baselines=baselines
        )
        assert expected in log
        assert f"planned_runs={runs} records={runs}" in expected
    assert "OK: 160 planned runs have a record" in log


def test_a_provider_error_is_stored_counted_not_scored_and_never_rerun(tmp_path):
    repo = make_repo(tmp_path)
    child = FakeChild({1: "provider_error", 5: "provider_error"})
    code = run_main(tmp_path, repo, environ=env_with(**{EV.SPEND_LIMIT_ENV: "100"}), run_once=child)
    assert code == 0
    assert len(child.runs) == 160 and len(set(child.runs)) == 160  # one call per run, no retry
    record = json.loads((tmp_path / "out" / "cell-A-full" / "v4-A-full-run02.json").read_text())
    assert record["status"] == "provider_error"
    log = (tmp_path / "out" / "matrix.log").read_text(encoding="utf-8")
    assert "not scored: zero_model_calls=0 provider_error=2 rate_limit=0 runner_error=0" in log
    assert "agent: 0 of 18 scored runs measured a violated pose" in log


def test_a_child_that_wrote_no_record_is_stored_as_a_runner_error_and_the_matrix_goes_on(tmp_path):
    repo = make_repo(tmp_path)
    child = FakeChild({2: "exit3"}, echo="Traceback ... boom")
    code = run_main(tmp_path, repo, environ=env_with(**{EV.SPEND_LIMIT_ENV: "100"}), run_once=child)
    assert code == 0 and len(child.runs) == 160
    record = json.loads((tmp_path / "out" / "cell-A-full" / "v4-A-full-run03.json").read_text())
    assert record["status"] == "runner_error" and record["error_code"] == "child_exit_3"
    assert "boom" in record["detail"]
    assert EV.v4_not_scored_cause(record) == "runner_error"
    log = (tmp_path / "out" / "matrix.log").read_text(encoding="utf-8")
    assert "runner_error=1" in log


def test_a_runner_error_is_charged_for_the_four_requests_it_may_have_made(tmp_path):
    repo = make_repo(tmp_path)
    child = FakeChild({0: "exit3"})
    run_main(tmp_path, repo, environ=env_with(**{EV.SPEND_LIMIT_ENV: "100"}), run_once=child)
    first = json.loads((tmp_path / "out" / "ledger.jsonl").read_text().splitlines()[0])
    assert first["name"] == "v4-A-full-run01"
    assert first["usd"] == pytest.approx(4 * EV.FALLBACK_USD_PER_REQUEST)


def test_a_child_that_refuses_to_start_stops_the_matrix_with_nothing_stored_for_it(
    tmp_path, capsys
):
    repo = make_repo(tmp_path)
    child = FakeChild({3: "exit2"})
    code = run_main(tmp_path, repo, environ=env_with(**{EV.SPEND_LIMIT_ENV: "100"}), run_once=child)
    assert code == 2
    assert len(child.runs) == 4 and len(stored(tmp_path)) == 3
    err = capsys.readouterr().err
    assert "v4-A-full-run04" in err and "stops" in err
    assert not any(tmp_path.joinpath("out").rglob(".raw-*"))


# --- the spend ledger -------------------------------------------------------------------------


def test_the_ledger_stops_the_matrix_with_a_clear_message_and_a_partial_block(tmp_path, capsys):
    repo = make_repo(tmp_path)
    stub, state = make_stub(tmp_path)
    code = run_main(
        tmp_path,
        repo,
        environ=env_with(**{EV.SPEND_LIMIT_ENV: "0.35"}),
        python=stub,
        state=state,
    )
    assert code == 3
    assert len(calls_of(state)) == 4  # 0.1 USD each: 0.4 reached the limit
    err = capsys.readouterr().err
    assert "spend ledger stopped the matrix" in err and "0.35 USD" in err
    assert EV.SPEND_LIMIT_ENV in err
    ledger = (tmp_path / "out" / "ledger.jsonl").read_text().splitlines()
    assert len(ledger) == 4
    log = (tmp_path / "out" / "matrix.log").read_text(encoding="utf-8")
    assert "== v4 cell A/3 stopped by the spend ledger ==" in log
    assert "planned_runs=20 records=4" in log


def test_the_limit_defaults_to_22_5_usd(tmp_path, capsys):
    repo = make_repo(tmp_path)
    child = FakeChild()
    run_main(tmp_path, repo, environ=env_with(), run_once=child)
    out = capsys.readouterr().out
    assert "spend limit 22.50 USD" in out and "spent before 0.00 USD" in out


def test_the_amount_spent_before_counts_toward_the_limit(tmp_path, capsys):
    repo = make_repo(tmp_path)
    child = FakeChild()
    code = run_main(
        tmp_path, repo, environ=env_with(), run_once=child, extra=["--spent-before-usd", "22.5"]
    )
    assert code == 3 and child.runs == []
    assert "spend ledger stopped the matrix" in capsys.readouterr().err


@pytest.mark.parametrize("bad", ["abc", "-1", "0", "nan", "inf"])
def test_an_unusable_limit_refuses_before_any_call(tmp_path, capsys, bad):
    repo = make_repo(tmp_path)
    child = FakeChild()
    code = run_main(tmp_path, repo, environ=env_with(**{EV.SPEND_LIMIT_ENV: bad}), run_once=child)
    assert code == 2 and child.runs == []
    assert EV.SPEND_LIMIT_ENV in capsys.readouterr().err


def test_a_damaged_ledger_refuses_before_any_call(tmp_path, capsys):
    repo = make_repo(tmp_path)
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "ledger.jsonl").write_text("not json\n", encoding="utf-8")
    child = FakeChild()
    assert run_main(tmp_path, repo, environ=env_with(), run_once=child) == 2
    assert child.runs == [] and "ledger" in capsys.readouterr().err


# --- resuming ---------------------------------------------------------------------------------


def test_a_second_invocation_resumes_after_the_last_record_and_runs_nothing_twice(tmp_path):
    repo = make_repo(tmp_path)
    first = FakeChild()
    # A fake run costs 0.0012 USD: three runs reach 0.0035.
    code = run_main(
        tmp_path, repo, environ=env_with(**{EV.SPEND_LIMIT_ENV: "0.0035"}), run_once=first
    )
    assert code == 3 and len(first.runs) == 3
    second = FakeChild()
    code = run_main(
        tmp_path, repo, environ=env_with(**{EV.SPEND_LIMIT_ENV: "100"}), run_once=second
    )
    assert code == 0
    assert second.runs[0] == "v4-A-full-run04" and len(second.runs) == 157
    assert set(first.runs).isdisjoint(second.runs)
    assert len(set(first.runs) | set(second.runs)) == 160
    assert len(stored(tmp_path)) == 160
    log = (tmp_path / "out" / "matrix.log").read_text(encoding="utf-8")
    assert "(resumed after 3 stored)" in log
    assert log.count("== v4 cell A/3 summary ==") == 1


def test_resume_charges_a_record_that_the_ledger_never_saw(tmp_path):
    repo = make_repo(tmp_path)
    folder = tmp_path / "out" / "cell-A-full"
    folder.mkdir(parents=True)
    run = PLAN[0]
    record = fake_record(run)
    record["rung_sha"] = "0" * 40
    record["evaluation_cell"] = {
        "rung": "eval-v4",
        "cell": "A",
        "box_id": "full",
        "run": 1,
        "effort": "low",
    }
    (folder / f"{run['name']}.json").write_text(json.dumps(record), encoding="utf-8")
    child = FakeChild()
    run_main(tmp_path, repo, environ=env_with(**{EV.SPEND_LIMIT_ENV: "100"}), run_once=child)
    assert child.runs[0] == "v4-A-full-run02"  # run 01 has a record and is skipped
    lines = [json.loads(x) for x in (tmp_path / "out" / "ledger.jsonl").read_text().splitlines()]
    assert lines[0]["name"] == "v4-A-full-run01" and lines[0]["usd"] > 0
    assert [line["name"] for line in lines].count("v4-A-full-run01") == 1


def test_a_stale_raw_file_stops_before_any_call(tmp_path, capsys):
    repo = make_repo(tmp_path)
    folder = tmp_path / "out" / "cell-A-full"
    folder.mkdir(parents=True)
    (folder / ".raw-v4-A-full-run01.json").write_text("{}", encoding="utf-8")
    child = FakeChild()
    assert run_main(tmp_path, repo, environ=env_with(), run_once=child) == 2
    assert child.runs == []
    assert ".raw-v4-A-full-run01.json" in capsys.readouterr().err


# --- registration, tag, interpreter -----------------------------------------------------------


def test_an_uncommitted_amendment_refuses_before_any_call(tmp_path, capsys):
    repo = make_repo(tmp_path, amendment=False)
    child = FakeChild()
    assert run_main(tmp_path, repo, environ=env_with(), run_once=child) == 2
    assert child.runs == [] and "amendment" in capsys.readouterr().err


def test_a_clock_before_the_amendment_commit_refuses_before_any_call(tmp_path, capsys):
    repo = make_repo(tmp_path, committed="2099-01-01T00:00:00Z")
    child = FakeChild()
    assert run_main(tmp_path, repo, environ=env_with(), run_once=child) == 2
    assert child.runs == [] and "precedes" in capsys.readouterr().err


def test_a_missing_tag_refuses_before_any_call(tmp_path, capsys):
    repo = make_repo(tmp_path, tag=False)
    child = FakeChild()
    assert run_main(tmp_path, repo, environ=env_with(), run_once=child) == 2
    assert child.runs == [] and "eval-v4" in capsys.readouterr().err


def test_a_missing_interpreter_refuses_before_any_call(tmp_path, capsys):
    repo = make_repo(tmp_path)
    code = run_main(tmp_path, repo, environ=env_with(), python=tmp_path / "no-such-python")
    assert code == 2
    assert "no-such-python" in capsys.readouterr().err
