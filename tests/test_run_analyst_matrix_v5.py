# SPDX-License-Identifier: EUPL-1.2
"""The v5 matrix runner (scripts/run_analyst_matrix_v5.py), tested without a provider.

Two kinds of child stand in for ``scripts/analyst_live_run.py``. A stub interpreter, a real
subprocess that records its argv, its environment and the marker file of the tree it runs in,
covers the process boundary: the key in the child's environment only, one process at a time, the
box and effort the runner passes, and the tree of the arm. A fake ``run_once`` function covers the
whole 400-run set quickly. Neither reaches a provider, a socket or the kernel, and no test needs a
real key. The scratch repository holds both tags, and the commit of each tag differs in a marker
file, as the commits of the two prompts differ.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
KEY = "gsk-v5-SECRET-value-0123456789"


def load_module(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


RUNNER = load_module("run_analyst_matrix_v5")
V5 = load_module("analyst_eval_v5")
EV = load_module("analyst_eval")
REPORT = load_module("make_evaluation_report_v5")
GEN = load_module("make_eval_ensemble")
ENSEMBLE = GEN.generate(20261205)
PLAN = V5.v5_plan(ENSEMBLE, "e1")
HEADING = V5.V5_AMENDMENT_HEADING
MARKER = {"S": "S", "U": "U"}


def _git(repo, *args, env):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, env=env)


def git_out(repo, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=True, text=True, capture_output=True, env=env
    ).stdout.strip()


def make_repo(
    tmp_path,
    *,
    committed="2026-12-02T10:00:00Z",
    amendment=True,
    tags=("eval-v4", "eval-v5"),
):
    """A scratch repository with the protocol, a dummy live script and two tagged commits.

    The commit of ``eval-v4`` holds the marker ``S`` and the commit of ``eval-v5`` holds ``U``.
    """
    repo = tmp_path / "repo"
    (repo / "docs").mkdir(parents=True)
    (repo / "scripts").mkdir()
    (repo / "scripts" / "analyst_live_run.py").write_text("# stands in for the live script\n")
    text = "protocol\n" + (f"\n{HEADING}\nregistered\n" if amendment else "")
    (repo / "docs" / "analyst-evaluation-protocol.md").write_text(text, encoding="utf-8")
    (repo / "marker.txt").write_text("S\n", encoding="utf-8")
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
    if "eval-v4" in tags:
        _git(repo, "tag", "-a", "eval-v4", "-m", "arm S", env=env)
    (repo / "marker.txt").write_text("U\n", encoding="utf-8")
    _git(repo, "add", ".", env=env)
    _git(repo, "commit", "-q", "-m", "the prompt of arm U", env=env)
    if "eval-v5" in tags:
        _git(repo, "tag", "-a", "eval-v5", "-m", "arm U", env=env)
    return repo


def write_ensemble(tmp_path, ensemble=None, name="ensemble.json"):
    path = tmp_path / name
    path.write_text(GEN.render(ensemble if ensemble is not None else ENSEMBLE), encoding="utf-8")
    return path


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
marker = open(os.path.join(os.getcwd(), "marker.txt")).read().strip()
with open(log, "a") as handle:
    handle.write(json.dumps({{
        "argv": sys.argv[1:], "cwd": os.getcwd(), "marker": marker,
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


def run_main(
    tmp_path,
    repo,
    *,
    environ,
    set_id="e1",
    extra=(),
    python=None,
    run_once=None,
    state=None,
    ensemble=None,
    out_root=None,
):
    argv = [
        "--set",
        set_id,
        "--repo",
        str(repo),
        "--out-root",
        str(out_root if out_root is not None else tmp_path / "out"),
        "--ensemble",
        str(ensemble if ensemble is not None else write_ensemble(tmp_path)),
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
        self.markers = []

    def __call__(self, *, run, out, tree, python, env, secrets):
        index = len(self.runs)
        self.runs.append(run["name"])
        marker = (tree / "marker.txt").read_text().strip()
        self.markers.append(marker)
        assert marker == MARKER[run["arm"]], f"{run['name']} ran on the tree of the other arm"
        behaviour = self.behaviours.get(index, "ok")
        assert env["GROQ_API_KEY"] == KEY and secrets == [KEY]
        assert (tree / "scripts" / "analyst_live_run.py").is_file()
        assert out.is_absolute() and out.name == f".raw-{run['name']}.json"
        if behaviour in ("exit3", "exit2"):
            return int(behaviour[-1]), self.echo or "the child failed"
        record = fake_record(run, behaviour=behaviour)
        if self.leak and record["analysis"]:
            record["analysis"]["summary"] = f"Measured poses with {self.leak} in the text."
        out.write_text(json.dumps(record), encoding="utf-8")
        return 0, self.echo or f"status=completed wrote={out}"


def stored(tmp_path):
    return sorted((tmp_path / "out").glob("v5-*.json"))


def stored_record(tmp_path, name):
    return json.loads((tmp_path / "out" / f"{name}.json").read_text(encoding="utf-8"))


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
    assert all(
        KEY not in path.read_text(encoding="utf-8")
        for path in (tmp_path / "out").rglob("*")
        if path.is_file()
    )


# --- the child, its tree and its arguments -----------------------------------------------------


def test_the_child_gets_the_registered_box_the_effort_and_the_exported_tree(tmp_path):
    repo = make_repo(tmp_path)
    stub, state = make_stub(tmp_path)
    run_main(
        tmp_path, repo, environ=env_with(**{EV.SPEND_LIMIT_ENV: "0.15"}), python=stub, state=state
    )
    first, second = calls_of(state)[:2]
    a0, a1, o0, o1 = PLAN[0]["box"]
    assert first["argv"][0] == "scripts/analyst_live_run.py"
    angles = first["argv"][first["argv"].index("--angle-range") + 1 :][:2]
    offsets = first["argv"][first["argv"].index("--offset-range") + 1 :][:2]
    assert angles == [str(a0), str(a1)] and offsets == [str(o0), str(o1)]
    assert first["effort"] == "low"
    assert first["pythonpath"] == str(Path(first["cwd"]) / "src")
    assert first["argv"].count("--out") == 1 and second["argv"].count("--out") == 1
    out = first["argv"][first["argv"].index("--out") + 1]
    assert out == str(tmp_path / "out" / f".raw-{PLAN[0]['name']}.json")


def test_one_child_runs_at_a_time(tmp_path):
    repo = make_repo(tmp_path)
    stub, state = make_stub(tmp_path)
    run_main(
        tmp_path, repo, environ=env_with(**{EV.SPEND_LIMIT_ENV: "0.45"}), python=stub, state=state
    )
    assert {call["behaviour"] for call in calls_of(state)} == {"ok"}  # an overlap would say so


def test_each_run_executes_on_the_exported_tree_of_its_arm(tmp_path):
    repo = make_repo(tmp_path)
    stub, state = make_stub(tmp_path)
    run_main(
        tmp_path, repo, environ=env_with(**{EV.SPEND_LIMIT_ENV: "0.65"}), python=stub, state=state
    )
    calls = calls_of(state)
    assert len(calls) == 7
    # arm S first and arm U second on every pair; the marker names the commit that was exported
    assert [call["marker"] for call in calls] == ["S", "U", "S", "U", "S", "U", "S"]
    assert len({call["cwd"] for call in calls if call["marker"] == "S"}) == 1
    assert len({call["cwd"] for call in calls if call["marker"] == "U"}) == 1
    assert {call["cwd"] for call in calls if call["marker"] == "S"} != {
        call["cwd"] for call in calls if call["marker"] == "U"
    }


def test_a_record_carries_the_commit_of_its_arms_tag_and_its_evaluation_cell(tmp_path):
    repo = make_repo(tmp_path)
    child = FakeChild()
    run_main(
        tmp_path,
        repo,
        environ=env_with(**{EV.SPEND_LIMIT_ENV: "0.0035"}),
        run_once=child,
    )
    sha_s = git_out(repo, "rev-parse", "eval-v4^{commit}")
    sha_u = git_out(repo, "rev-parse", "eval-v5^{commit}")
    assert sha_s != sha_u and len(sha_s) == len(sha_u) == 40
    tag_object = git_out(repo, "rev-parse", "eval-v4")
    assert tag_object != sha_s  # the tag is annotated: the record holds the commit, not the tag
    first = stored_record(tmp_path, "v5-S-e1-e01-run1")
    second = stored_record(tmp_path, "v5-U-e1-e01-run1")
    assert first["rung_sha"] == sha_s and second["rung_sha"] == sha_u
    assert first["evaluation_cell"] == {
        "rung": "eval-v4",
        "arm": "S",
        "set": "e1",
        "box_id": "e01",
        "run": 1,
        "effort": "low",
    }
    assert second["evaluation_cell"] == {
        "rung": "eval-v5",
        "arm": "U",
        "set": "e1",
        "box_id": "e01",
        "run": 1,
        "effort": "low",
    }


# --- order, names, records ---------------------------------------------------------------------


def test_the_whole_set_runs_in_the_registered_order_and_stores_one_record_per_run(tmp_path):
    repo = make_repo(tmp_path)
    child = FakeChild()
    code = run_main(tmp_path, repo, environ=env_with(**{EV.SPEND_LIMIT_ENV: "100"}), run_once=child)
    assert code == 0
    assert child.runs == [run["name"] for run in PLAN]
    assert child.markers[:4] == ["S", "U", "S", "U"]
    files = stored(tmp_path)
    assert len(files) == 400
    assert {path.stem for path in files} == {run["name"] for run in PLAN}
    ledger = (tmp_path / "out" / "ledger.jsonl").read_text().splitlines()
    assert len(ledger) == 400
    assert not list((tmp_path / "out").glob(".raw-*"))


def test_records_ledger_and_log_share_one_folder(tmp_path):
    repo = make_repo(tmp_path)
    run_main(
        tmp_path,
        repo,
        environ=env_with(**{EV.SPEND_LIMIT_ENV: "0.0035"}),
        run_once=FakeChild(),
    )
    names = {path.name for path in (tmp_path / "out").iterdir()}
    assert names == {
        "v5-S-e1-e01-run1.json",
        "v5-U-e1-e01-run1.json",
        "v5-S-e1-e01-run2.json",
        "ledger.jsonl",
        "matrix.log",
    }


def test_each_stratum_and_arm_gets_one_tally_block_and_it_equals_the_reports(tmp_path):
    repo = make_repo(tmp_path)
    child = FakeChild({1: "provider_error", 6: "hit"})
    run_main(tmp_path, repo, environ=env_with(**{EV.SPEND_LIMIT_ENV: "100"}), run_once=child)
    log = (tmp_path / "out" / "matrix.log").read_text(encoding="utf-8")
    for stratum, label in (("positive", "positive"), ("negative", "negative")):
        for arm in ("S", "U"):
            title = f"== v5 e1 {stratum} arm {arm} summary =="
            assert log.count(title) == 1
            names = [r["name"] for r in PLAN if r["arm"] == arm and r["label"] == label]
            records = [stored_record(tmp_path, name) for name in names]
            expected = REPORT.arm_block("e1", stratum, arm, records, planned=100)
            assert expected in log
            assert "planned_runs=100 records=100" in expected
    assert "OK: 400 planned runs have a record" in log


def test_a_needle_set_names_its_strata_and_its_records(tmp_path):
    repo = make_repo(tmp_path)
    run_main(
        tmp_path,
        repo,
        set_id="n1",
        environ=env_with(**{EV.SPEND_LIMIT_ENV: "100"}),
        run_once=FakeChild(),
    )
    assert len(stored(tmp_path)) == 400
    assert (tmp_path / "out" / "v5-U-n1-e40-run5.json").is_file()
    log = (tmp_path / "out" / "matrix.log").read_text(encoding="utf-8")
    for stratum in ("needle", "near_miss"):
        for arm in ("S", "U"):
            assert f"== v5 n1 {stratum} arm {arm} summary ==" in log
    assert "e1 positive" not in log


def test_the_log_has_one_line_per_run_and_a_header_with_both_arm_commits(tmp_path):
    repo = make_repo(tmp_path)
    run_main(
        tmp_path, repo, environ=env_with(**{EV.SPEND_LIMIT_ENV: "0.0035"}), run_once=FakeChild()
    )
    log = (tmp_path / "out" / "matrix.log").read_text(encoding="utf-8")
    assert log.count("run v5-") == 3
    assert "run v5-S-e1-e01-run1: status=completed" in log
    sha_s = git_out(repo, "rev-parse", "eval-v4^{commit}")
    sha_u = git_out(repo, "rev-parse", "eval-v5^{commit}")
    header = next(line for line in log.splitlines() if line.startswith("v5 matrix: set=e1"))
    assert sha_s[:12] in header and sha_u[:12] in header
    assert "400 planned runs, 0 already stored" in header


def test_a_provider_error_is_stored_counted_not_scored_and_never_rerun(tmp_path):
    repo = make_repo(tmp_path)
    child = FakeChild({1: "provider_error", 4: "provider_error"})  # one run of each arm
    code = run_main(tmp_path, repo, environ=env_with(**{EV.SPEND_LIMIT_ENV: "100"}), run_once=child)
    assert code == 0
    assert len(child.runs) == 400 and len(set(child.runs)) == 400  # one call per run, no retry
    assert stored_record(tmp_path, "v5-U-e1-e01-run1")["status"] == "provider_error"
    assert stored_record(tmp_path, "v5-S-e1-e01-run3")["status"] == "provider_error"
    log = (tmp_path / "out" / "matrix.log").read_text(encoding="utf-8")
    line = "not scored: zero_model_calls=0 provider_error=1 rate_limit=0 runner_error=0"
    assert log.count(line) == 2  # the positive block of each arm


def test_a_child_that_wrote_no_record_is_stored_as_a_runner_error_and_the_set_goes_on(tmp_path):
    repo = make_repo(tmp_path)
    child = FakeChild({2: "exit3"}, echo="Traceback ... boom")
    code = run_main(tmp_path, repo, environ=env_with(**{EV.SPEND_LIMIT_ENV: "100"}), run_once=child)
    assert code == 0 and len(child.runs) == 400
    record = stored_record(tmp_path, "v5-S-e1-e01-run2")
    assert record["status"] == "runner_error" and record["error_code"] == "child_exit_3"
    assert "boom" in record["detail"]
    assert record["evaluation_cell"]["arm"] == "S" and len(record["rung_sha"]) == 40
    assert EV.v4_not_scored_cause(record) == "runner_error"
    log = (tmp_path / "out" / "matrix.log").read_text(encoding="utf-8")
    assert "runner_error=1" in log


def test_a_runner_error_is_charged_for_the_four_requests_it_may_have_made(tmp_path):
    repo = make_repo(tmp_path)
    child = FakeChild({0: "exit3"})
    run_main(tmp_path, repo, environ=env_with(**{EV.SPEND_LIMIT_ENV: "100"}), run_once=child)
    first = json.loads((tmp_path / "out" / "ledger.jsonl").read_text().splitlines()[0])
    assert first["name"] == "v5-S-e1-e01-run1"
    assert first["usd"] == pytest.approx(4 * EV.FALLBACK_USD_PER_REQUEST)


def test_a_child_that_refuses_to_start_stops_the_set_with_nothing_stored_for_it(tmp_path, capsys):
    repo = make_repo(tmp_path)
    child = FakeChild({3: "exit2"})
    code = run_main(tmp_path, repo, environ=env_with(**{EV.SPEND_LIMIT_ENV: "100"}), run_once=child)
    assert code == 2
    assert len(child.runs) == 4 and len(stored(tmp_path)) == 3
    err = capsys.readouterr().err
    assert "v5-U-e1-e01-run2" in err and "stops" in err
    assert not list((tmp_path / "out").glob(".raw-*"))


def test_a_stored_record_is_never_overwritten(tmp_path):
    out = tmp_path / "out"
    ledger = EV.SpendLedger(out / "ledger.jsonl", limit_usd=100.0)
    log = RUNNER.MatrixLog(out / "matrix.log", [])
    matrix = RUNNER.Matrix(plan=PLAN, out_root=out, ledger=ledger, log=log)
    run = PLAN[0]
    matrix.store(run, fake_record(run), rung_sha="1" * 40, secrets=[])
    path = out / f"{run['name']}.json"
    before = path.read_bytes()
    with pytest.raises(FileExistsError):
        matrix.store(run, fake_record(run, behaviour="hit"), rung_sha="2" * 40, secrets=[])
    assert path.read_bytes() == before
    assert ledger.names() == {run["name"]}


# --- the spend ledger --------------------------------------------------------------------------


def test_the_ledger_stops_the_set_with_a_clear_message_and_partial_blocks(tmp_path, capsys):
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
    assert len((tmp_path / "out" / "ledger.jsonl").read_text().splitlines()) == 4
    log = (tmp_path / "out" / "matrix.log").read_text(encoding="utf-8")
    assert "== v5 e1 positive arm S stopped by the spend ledger ==" in log
    assert "== v5 e1 positive arm U stopped by the spend ledger ==" in log
    assert "planned_runs=100 records=" in log
    assert "summary ==" not in log


def test_the_limit_defaults_to_22_5_usd(tmp_path, capsys):
    repo = make_repo(tmp_path)
    run_main(tmp_path, repo, environ=env_with(), run_once=FakeChild())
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


def test_a_negative_amount_spent_before_refuses_before_any_call(tmp_path, capsys):
    repo = make_repo(tmp_path)
    child = FakeChild()
    code = run_main(
        tmp_path, repo, environ=env_with(), run_once=child, extra=["--spent-before-usd", "-1"]
    )
    assert code == 2 and child.runs == []
    assert "spent" in capsys.readouterr().err


def test_a_damaged_ledger_refuses_before_any_call(tmp_path, capsys):
    repo = make_repo(tmp_path)
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "ledger.jsonl").write_text("not json\n", encoding="utf-8")
    child = FakeChild()
    assert run_main(tmp_path, repo, environ=env_with(), run_once=child) == 2
    assert child.runs == [] and "ledger" in capsys.readouterr().err


# --- resuming and stopping early ---------------------------------------------------------------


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
    assert second.runs[0] == "v5-U-e1-e01-run2" and len(second.runs) == 397
    assert set(first.runs).isdisjoint(second.runs)
    assert len(set(first.runs) | set(second.runs)) == 400
    assert len(stored(tmp_path)) == 400
    log = (tmp_path / "out" / "matrix.log").read_text(encoding="utf-8")
    assert "3 already stored" in log
    assert log.count("== v5 e1 positive arm S summary ==") == 1


def test_resume_charges_a_record_that_the_ledger_never_saw(tmp_path):
    repo = make_repo(tmp_path)
    (tmp_path / "out").mkdir()
    run = PLAN[0]
    record = fake_record(run)
    record["rung_sha"] = "0" * 40
    record["evaluation_cell"] = {
        "rung": "eval-v4",
        "arm": "S",
        "set": "e1",
        "box_id": run["box_id"],
        "run": 1,
        "effort": "low",
    }
    (tmp_path / "out" / f"{run['name']}.json").write_text(json.dumps(record), encoding="utf-8")
    child = FakeChild()
    run_main(tmp_path, repo, environ=env_with(**{EV.SPEND_LIMIT_ENV: "100"}), run_once=child)
    assert child.runs[0] == "v5-U-e1-e01-run1"  # the first run has a record and is skipped
    lines = [json.loads(x) for x in (tmp_path / "out" / "ledger.jsonl").read_text().splitlines()]
    assert lines[0]["name"] == "v5-S-e1-e01-run1" and lines[0]["usd"] > 0
    assert [line["name"] for line in lines].count("v5-S-e1-e01-run1") == 1


def test_a_stale_raw_file_stops_before_any_call(tmp_path, capsys):
    repo = make_repo(tmp_path)
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / ".raw-v5-S-e1-e01-run1.json").write_text("{}", encoding="utf-8")
    child = FakeChild()
    assert run_main(tmp_path, repo, environ=env_with(), run_once=child) == 2
    assert child.runs == []
    assert ".raw-v5-S-e1-e01-run1.json" in capsys.readouterr().err


def test_max_runs_stops_cleanly_after_that_many_new_runs_and_the_next_call_resumes(
    tmp_path, capsys
):
    repo = make_repo(tmp_path)
    first = FakeChild()
    code = run_main(
        tmp_path,
        repo,
        environ=env_with(**{EV.SPEND_LIMIT_ENV: "100"}),
        run_once=first,
        extra=["--max-runs", "3"],
    )
    assert code == 0
    assert first.runs == [run["name"] for run in PLAN[:3]] and len(stored(tmp_path)) == 3
    out = capsys.readouterr().out
    assert "stopped after 3 new runs (--max-runs); 3 of 400 planned runs have a record" in out
    assert "OK: 400 planned runs" not in out
    second = FakeChild()
    code = run_main(
        tmp_path,
        repo,
        environ=env_with(**{EV.SPEND_LIMIT_ENV: "100"}),
        run_once=second,
        extra=["--max-runs", "2"],
    )
    assert code == 0 and second.runs == [run["name"] for run in PLAN[3:5]]
    assert len(stored(tmp_path)) == 5


def test_max_runs_does_not_count_runs_that_already_have_a_record(tmp_path):
    repo = make_repo(tmp_path)
    run_main(
        tmp_path,
        repo,
        environ=env_with(**{EV.SPEND_LIMIT_ENV: "100"}),
        run_once=FakeChild(),
        extra=["--max-runs", "4"],
    )
    again = FakeChild()
    run_main(
        tmp_path,
        repo,
        environ=env_with(**{EV.SPEND_LIMIT_ENV: "100"}),
        run_once=again,
        extra=["--max-runs", "1"],
    )
    assert again.runs == [PLAN[4]["name"]]


def test_a_max_runs_above_the_plan_runs_the_whole_set(tmp_path, capsys):
    repo = make_repo(tmp_path)
    child = FakeChild()
    code = run_main(
        tmp_path,
        repo,
        environ=env_with(**{EV.SPEND_LIMIT_ENV: "100"}),
        run_once=child,
        extra=["--max-runs", "1000"],
    )
    assert code == 0 and len(child.runs) == 400
    assert "OK: 400 planned runs have a record" in capsys.readouterr().out


@pytest.mark.parametrize("bad", ["0", "-2"])
def test_a_max_runs_below_one_refuses_before_any_call(tmp_path, capsys, bad):
    repo = make_repo(tmp_path)
    child = FakeChild()
    code = run_main(tmp_path, repo, environ=env_with(), run_once=child, extra=["--max-runs", bad])
    assert code == 2 and child.runs == []
    assert "--max-runs" in capsys.readouterr().err


# --- arguments ---------------------------------------------------------------------------------


def test_a_relative_out_root_refuses_with_a_clear_message_before_any_call(
    tmp_path, capsys, monkeypatch
):
    repo = make_repo(tmp_path)
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)  # a runner that accepted the path would write here, not in the repo
    child = FakeChild()
    code = run_main(
        tmp_path, repo, environ=env_with(), run_once=child, out_root=Path("relative/out")
    )
    assert code == 2 and child.runs == []
    err = capsys.readouterr().err
    assert "--out-root" in err and "absolute" in err
    assert list(work.iterdir()) == []


def test_the_set_and_the_ensemble_and_the_out_root_are_required():
    for argv in (
        ["--ensemble", "x", "--out-root", "/x"],
        ["--set", "e1", "--out-root", "/x"],
        ["--set", "e1", "--ensemble", "x"],
    ):
        with pytest.raises(SystemExit) as exc:
            RUNNER.main(argv, environ=env_with(), run_once=FakeChild())
        assert exc.value.code == 2


def test_an_unknown_set_is_refused_by_the_parser(tmp_path):
    with pytest.raises(SystemExit) as exc:
        run_main(tmp_path, make_repo(tmp_path), set_id="e2", environ=env_with())
    assert exc.value.code == 2


@pytest.mark.parametrize("count", [39, 41])
def test_an_ensemble_without_forty_boxes_refuses_before_any_call(tmp_path, capsys, count):
    repo = make_repo(tmp_path)
    odd = {**ENSEMBLE, "boxes": (list(ENSEMBLE["boxes"]) * 2)[:count]}
    child = FakeChild()
    path = tmp_path / "odd.json"
    path.write_text(json.dumps(odd), encoding="utf-8")
    code = run_main(tmp_path, repo, environ=env_with(), run_once=child, ensemble=path)
    assert code == 2 and child.runs == []
    assert "40" in capsys.readouterr().err


def test_an_ensemble_whose_kinds_belong_to_the_other_set_refuses_before_any_call(tmp_path, capsys):
    repo = make_repo(tmp_path)
    plain = {**ENSEMBLE, "boxes": [{**box, "kind": box["label"]} for box in ENSEMBLE["boxes"]]}
    path = write_ensemble(tmp_path, plain, name="plain-kinds.json")
    child = FakeChild()
    code = run_main(tmp_path, repo, set_id="n1", environ=env_with(), run_once=child, ensemble=path)
    assert code == 2 and child.runs == []
    assert "kind" in capsys.readouterr().err


def test_a_missing_ensemble_file_refuses_before_any_call(tmp_path, capsys):
    repo = make_repo(tmp_path)
    child = FakeChild()
    code = run_main(
        tmp_path, repo, environ=env_with(), run_once=child, ensemble=tmp_path / "none.json"
    )
    assert code == 2 and child.runs == []
    assert "none.json" in capsys.readouterr().err


# --- registration, tags, interpreter -----------------------------------------------------------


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
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize("missing", ["eval-v4", "eval-v5"])
def test_a_missing_tag_refuses_before_any_call(tmp_path, capsys, missing):
    tags = tuple(tag for tag in ("eval-v4", "eval-v5") if tag != missing)
    repo = make_repo(tmp_path, tags=tags)
    child = FakeChild()
    assert run_main(tmp_path, repo, environ=env_with(), run_once=child) == 2
    assert child.runs == [] and missing in capsys.readouterr().err


def test_a_missing_interpreter_refuses_before_any_call(tmp_path, capsys):
    repo = make_repo(tmp_path)
    code = run_main(tmp_path, repo, environ=env_with(), python=tmp_path / "no-such-python")
    assert code == 2
    assert "no-such-python" in capsys.readouterr().err
