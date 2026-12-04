# SPDX-License-Identifier: EUPL-1.2
"""The v6 matrix runner (scripts/run_analyst_matrix_v6.py), tested without a provider.

One invocation runs one arm, so the three arms run as three processes. Two kinds of child stand in
for ``scripts/analyst_live_run.py``. A stub interpreter, a real subprocess that records its argv,
its environment and the marker file of the tree it runs in, covers the process boundary: the key
in the child's environment only, one process at a time, the box, the effort and the ablation
argument that the runner passes, and the tree of the tag. A fake ``run_once`` function covers the
whole 300-run arm quickly. Neither reaches a provider, a socket or the kernel, and no test needs a
real key. The scratch repository holds both tags: ``eval-v6`` is a child of ``eval-v5``.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import threading
from datetime import UTC, datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
KEY = "gsk-v6-SECRET-value-0123456789"


def load_module(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


RUNNER = load_module("run_analyst_matrix_v6")
V6 = load_module("analyst_eval_v6")
EV = load_module("analyst_eval")
REPORT = load_module("make_evaluation_report_v6")
ENSEMBLE = json.loads(
    (ROOT / "assets" / "evaluation" / "v6" / "ensemble.json").read_text(encoding="utf-8")
)
HEADING = V6.V6_AMENDMENT_HEADING
PLANS = {arm: V6.v6_plan(ENSEMBLE, arm) for arm in V6.ARMS}


@pytest.fixture(autouse=True)
def fast_ensemble_loader(monkeypatch):
    """Reading a needle file checks every box against the oracle, which takes seconds a call.

    The tests read the file as JSON. ``test_the_runner_reads_the_committed_ensemble_with_the_real_
    loader`` runs the real check once.
    """

    def read(path):
        return json.loads(Path(path).read_text(encoding="utf-8"))

    monkeypatch.setattr(RUNNER.GEN, "load", read)


def _git(repo, *args, env):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, env=env)


def git_out(repo, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=True, text=True, capture_output=True, env=env
    ).stdout.strip()


LIVE_SCRIPT = "# stands in for the live script\nparser.add_argument('--ablation')\n"


def make_repo(
    tmp_path,
    *,
    committed="2026-12-02T10:00:00Z",
    amendment=True,
    tags=("eval-v5", "eval-v6"),
    child_of_base=True,
    live_script=LIVE_SCRIPT,
):
    """A scratch repository with the protocol, a dummy live script and two tagged commits.

    The commit of ``eval-v5`` holds the marker ``v5``. The commit of ``eval-v6`` holds the marker
    ``v6`` and is its child. With ``child_of_base`` false it is a root commit of its own.
    """
    repo = tmp_path / "repo"
    (repo / "docs").mkdir(parents=True)
    (repo / "scripts").mkdir()
    (repo / "scripts" / "analyst_live_run.py").write_text(live_script)
    text = "protocol\n" + (f"\n{HEADING}\nregistered\n" if amendment else "")
    (repo / "docs" / "analyst-evaluation-protocol.md").write_text(text, encoding="utf-8")
    (repo / "marker.txt").write_text("v5\n", encoding="utf-8")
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
    if "eval-v5" in tags:
        _git(repo, "tag", "-a", "eval-v5", "-m", "base", env=env)
    if not child_of_base:
        _git(repo, "checkout", "-q", "--orphan", "other", env=env)
    (repo / "marker.txt").write_text("v6\n", encoding="utf-8")
    _git(repo, "add", ".", env=env)
    _git(repo, "commit", "-q", "-m", "the switches", env=env)
    if "eval-v6" in tags:
        _git(repo, "tag", "-a", "eval-v6", "-m", "candidate", env=env)
    return repo


def write_ensemble(tmp_path, ensemble=None, name="ensemble.json"):
    path = tmp_path / name
    data = ensemble if ensemble is not None else ENSEMBLE
    path.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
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
ablation = args[args.index("--ablation") + 1] if "--ablation" in args else None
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
        "ablation": ablation,
        "trace": [],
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


def env_with(key=KEY, limit="7", **extra):
    env = {k: v for k, v in os.environ.items() if k not in ("GROQ_API_KEY", EV.SPEND_LIMIT_ENV)}
    if key is not None:
        env["GROQ_API_KEY"] = key
    if limit is not None:
        env[EV.SPEND_LIMIT_ENV] = limit
    env.update(extra)
    return env


def out_of(tmp_path, arm):
    return tmp_path / "v6" / V6.FOLDER_OF_ARM[arm]


def run_main(
    tmp_path,
    repo,
    *,
    environ,
    arm="k",
    extra=(),
    python=None,
    run_once=None,
    state=None,
    ensemble=None,
    out_root=None,
):
    argv = [
        "--arm",
        arm,
        "--repo",
        str(repo),
        "--out-root",
        str(out_root if out_root is not None else out_of(tmp_path, arm.upper())),
        "--ensemble",
        str(ensemble if ensemble is not None else write_ensemble(tmp_path)),
    ]
    if python is not None:
        argv += ["--python", str(python)]
    argv += list(extra)
    if state is not None:
        environ = {**environ, "STUB_DIR": str(state)}
    return RUNNER.main(argv, environ=environ, run_once=run_once)


EVALUATION = (
    '{"results":[{"index":0,"status":"evaluated","result_id":"res-0000000000000001",'
    '"angle_deg":1.0,"offset_mm":0.0,"verdict":"satisfied","reason_codes":[],"gap_mm":2.0,'
    '"minimum_clearance_mm":1.5,"native_error":null,"cache_hit":false}]%s,"budget":{}}'
)


def view_trace(arm, *, leak=False):
    """A trace that shows what the arm showed the model, or a gap that arm O must never show."""
    if arm == "U":
        text = EVALUATION % ',"coverage":{"distinct_poses":1}'
    elif arm == "K":
        text = EVALUATION % ""
    else:
        notice = V6.WITHHELD_MARKER + ": every pose was measured and stored."
        text = (
            '{"results":[{"index":0,"status":"evaluated","result_id":"res-0000000000000001"}],'
            f'"withheld":"{notice}","budget":{{}}}}'
        )
        if leak:
            text = EVALUATION % ""
    return [
        {"role": "user", "content": [{"kind": "text", "text": "first message"}]},
        {"role": "user", "content": [{"kind": "tool_result", "status": "success", "text": text}]},
    ]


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
        "ablation": V6.ABLATION_OF_ARM[run["arm"]],
        "trace": view_trace(run["arm"], leak=behaviour == "leak"),
    }


class FakeChild:
    """A ``run_once`` that writes a record for the run it is given, like the live script does."""

    def __init__(self, behaviours=None, echo="", leak=None):
        self.behaviours = behaviours or {}
        self.echo = echo
        self.leak = leak
        self.runs = []
        self.trees = []

    def __call__(self, *, run, out, tree, python, env, secrets):
        index = len(self.runs)
        self.runs.append(run["name"])
        marker = (tree / "marker.txt").read_text().strip()
        self.trees.append(marker)
        assert marker == "v6", f"{run['name']} ran on the tree of {marker}"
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


def stored(tmp_path, arm="K"):
    return sorted(out_of(tmp_path, arm).glob("v6-*.json"))


def stored_record(tmp_path, name, arm="K"):
    return json.loads((out_of(tmp_path, arm) / f"{name}.json").read_text(encoding="utf-8"))


# --- the key ------------------------------------------------------------------------------------


@pytest.mark.parametrize("key", [None, ""])
def test_a_missing_or_empty_key_refuses_before_any_call(tmp_path, capsys, key):
    repo = make_repo(tmp_path)
    stub, state = make_stub(tmp_path)
    code = run_main(tmp_path, repo, environ=env_with(key=key), python=stub, state=state)
    assert code == 2
    err = capsys.readouterr().err
    assert "GROQ_API_KEY" in err and "no live call" in err
    assert calls_of(state) == []
    assert not out_of(tmp_path, "K").exists()


def test_the_key_reaches_only_the_childs_environment_and_never_the_output(tmp_path, capsys):
    repo = make_repo(tmp_path)
    stub, state = make_stub(tmp_path)
    code = run_main(
        tmp_path,
        repo,
        environ=env_with(limit="0.45"),  # 0.1 USD a run: stops after 5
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
        path.read_text(encoding="utf-8")
        for path in out_of(tmp_path, "K").rglob("*")
        if path.is_file()
    ]
    assert texts and all(KEY not in text for text in texts)
    assert "[redacted]" in (out_of(tmp_path, "K") / "matrix.log").read_text(encoding="utf-8")


def test_a_key_that_reaches_a_record_is_redacted_before_the_record_is_stored(tmp_path, capsys):
    repo = make_repo(tmp_path)
    child = FakeChild(leak=KEY)
    code = run_main(tmp_path, repo, environ=env_with(limit="0.0035"), run_once=child)
    assert code == 3 and len(stored(tmp_path)) == 3
    for path in stored(tmp_path):
        text = path.read_text(encoding="utf-8")
        assert KEY not in text and "[redacted]" in text
    captured = capsys.readouterr()
    assert KEY not in captured.out + captured.err
    assert all(
        KEY not in path.read_text(encoding="utf-8")
        for path in out_of(tmp_path, "K").rglob("*")
        if path.is_file()
    )


# --- the child, its tree and its arguments ------------------------------------------------------


@pytest.mark.parametrize("arm", ["u", "k", "o"])
def test_the_child_gets_the_box_the_effort_the_ablation_and_the_exported_tree(tmp_path, arm):
    repo = make_repo(tmp_path)
    stub, state = make_stub(tmp_path)
    run_main(
        tmp_path,
        repo,
        arm=arm,
        environ=env_with(limit="0.15"),
        python=stub,
        state=state,
    )
    first, second = calls_of(state)[:2]
    plan = PLANS[arm.upper()]
    a0, a1, o0, o1 = plan[0]["box"]
    assert first["argv"][0] == "scripts/analyst_live_run.py"
    angles = first["argv"][first["argv"].index("--angle-range") + 1 :][:2]
    offsets = first["argv"][first["argv"].index("--offset-range") + 1 :][:2]
    assert angles == [str(a0), str(a1)] and offsets == [str(o0), str(o1)]
    expected = {"u": "none", "k": "omit_coverage", "o": "withhold_results"}[arm]
    assert first["argv"][-2:] == ["--ablation", expected]
    assert second["argv"][-2:] == ["--ablation", expected]
    assert first["argv"].count("--ablation") == 1
    assert first["effort"] == "low"
    assert first["pythonpath"] == str(Path(first["cwd"]) / "src")
    assert first["argv"].count("--out") == 1 and second["argv"].count("--out") == 1
    out = first["argv"][first["argv"].index("--out") + 1]
    assert out == str(out_of(tmp_path, arm.upper()) / f".raw-{plan[0]['name']}.json")


def test_one_child_runs_at_a_time(tmp_path):
    repo = make_repo(tmp_path)
    stub, state = make_stub(tmp_path)
    run_main(tmp_path, repo, environ=env_with(limit="0.45"), python=stub, state=state)
    assert {call["behaviour"] for call in calls_of(state)} == {"ok"}  # an overlap would say so


@pytest.mark.parametrize("arm", ["u", "k", "o"])
def test_every_arm_runs_on_the_exported_tree_of_the_tag_eval_v6(tmp_path, arm):
    repo = make_repo(tmp_path)
    stub, state = make_stub(tmp_path)
    run_main(tmp_path, repo, arm=arm, environ=env_with(limit="0.35"), python=stub, state=state)
    calls = calls_of(state)
    assert len(calls) == 4
    assert {call["marker"] for call in calls} == {"v6"}
    assert len({call["cwd"] for call in calls}) == 1


def test_a_record_carries_the_commit_of_the_tag_and_its_evaluation_cell(tmp_path):
    repo = make_repo(tmp_path)
    run_main(tmp_path, repo, environ=env_with(limit="0.0035"), run_once=FakeChild())
    sha = git_out(repo, "rev-parse", "eval-v6^{commit}")
    assert len(sha) == 40 and sha != git_out(repo, "rev-parse", "eval-v5^{commit}")
    assert git_out(repo, "rev-parse", "eval-v6") != sha  # annotated: the record holds the commit
    first = stored_record(tmp_path, "v6-K-e01-run1")
    assert first["rung_sha"] == sha
    assert first["evaluation_cell"] == {
        "rung": "eval-v6",
        "arm": "K",
        "box_id": "e01",
        "run": 1,
        "effort": "low",
        "ablation": "omit_coverage",
    }


# --- order, names, records ----------------------------------------------------------------------


@pytest.mark.parametrize("arm", ["U", "K", "O"])
def test_the_whole_arm_runs_in_the_registered_order_and_stores_one_record_per_run(tmp_path, arm):
    repo = make_repo(tmp_path)
    child = FakeChild()
    code = run_main(tmp_path, repo, arm=arm.lower(), environ=env_with(limit="7"), run_once=child)
    assert code == 0
    assert child.runs == [run["name"] for run in PLANS[arm]]
    files = stored(tmp_path, arm)
    assert len(files) == 300
    assert {path.stem for path in files} == {run["name"] for run in PLANS[arm]}
    assert len((out_of(tmp_path, arm) / "ledger.jsonl").read_text().splitlines()) == 300
    assert not list(out_of(tmp_path, arm).glob(".raw-*"))


def test_records_ledger_and_log_share_one_folder(tmp_path):
    repo = make_repo(tmp_path)
    run_main(tmp_path, repo, environ=env_with(limit="0.0035"), run_once=FakeChild())
    names = {path.name for path in out_of(tmp_path, "K").iterdir()}
    assert names == {
        "v6-K-e01-run1.json",
        "v6-K-e01-run2.json",
        "v6-K-e01-run3.json",
        "ledger.jsonl",
        "matrix.log",
    }


def test_each_stratum_gets_one_tally_block_and_it_equals_the_reports(tmp_path):
    repo = make_repo(tmp_path)
    child = FakeChild({1: "provider_error", 6: "hit"})
    run_main(tmp_path, repo, environ=env_with(limit="7"), run_once=child)
    log = (out_of(tmp_path, "K") / "matrix.log").read_text(encoding="utf-8")
    for stratum, label in (("needle", "positive"), ("near_miss", "negative")):
        title = f"== v6 K {stratum} summary =="
        assert log.count(title) == 1
        names = [r["name"] for r in PLANS["K"] if r["label"] == label]
        records = [stored_record(tmp_path, name) for name in names]
        expected = REPORT.arm_block("K", stratum, records, planned=len(names))
        assert expected in log
        assert f"planned_runs={len(names)} records={len(names)}" in expected
        assert len(names) == {"needle": 200, "near_miss": 100}[stratum]
    assert "OK: 300 planned runs have a record" in log


def test_the_log_has_one_line_per_run_and_a_header_with_the_commit_and_the_ablation(tmp_path):
    repo = make_repo(tmp_path)
    run_main(tmp_path, repo, environ=env_with(limit="0.0035"), run_once=FakeChild())
    log = (out_of(tmp_path, "K") / "matrix.log").read_text(encoding="utf-8")
    assert log.count("run v6-") == 3
    assert "run v6-K-e01-run1: status=completed" in log
    sha = git_out(repo, "rev-parse", "eval-v6^{commit}")
    header = next(line for line in log.splitlines() if line.startswith("v6 matrix: arm=K"))
    assert sha[:12] in header and "ablation=omit_coverage" in header and "eval-v6" in header
    assert "300 planned runs, 0 already stored" in header


def test_a_provider_error_is_stored_counted_not_scored_and_never_rerun(tmp_path):
    repo = make_repo(tmp_path)
    child = FakeChild({1: "provider_error", 204: "provider_error"})  # one needle, one near-miss
    code = run_main(tmp_path, repo, environ=env_with(limit="7"), run_once=child)
    assert code == 0
    assert len(child.runs) == 300 and len(set(child.runs)) == 300  # one call per run, no retry
    assert stored_record(tmp_path, "v6-K-e01-run2")["status"] == "provider_error"
    log = (out_of(tmp_path, "K") / "matrix.log").read_text(encoding="utf-8")
    line = "not scored: zero_model_calls=0 provider_error=1 rate_limit=0 runner_error=0"
    assert log.count(line) == 2  # the needle block and the near-miss block


def test_a_child_that_wrote_no_record_is_stored_as_a_runner_error_and_the_arm_goes_on(tmp_path):
    repo = make_repo(tmp_path)
    child = FakeChild({2: "exit3"}, echo="Traceback ... boom")
    code = run_main(tmp_path, repo, environ=env_with(limit="7"), run_once=child)
    assert code == 0 and len(child.runs) == 300
    record = stored_record(tmp_path, "v6-K-e01-run3")
    assert record["status"] == "runner_error" and record["error_code"] == "child_exit_3"
    assert "boom" in record["detail"]
    assert record["evaluation_cell"]["arm"] == "K" and len(record["rung_sha"]) == 40
    assert EV.v4_not_scored_cause(record) == "runner_error"
    log = (out_of(tmp_path, "K") / "matrix.log").read_text(encoding="utf-8")
    assert "runner_error=1" in log


def test_a_runner_error_is_charged_for_the_four_requests_it_may_have_made(tmp_path):
    repo = make_repo(tmp_path)
    run_main(tmp_path, repo, environ=env_with(limit="7"), run_once=FakeChild({0: "exit3"}))
    first = json.loads((out_of(tmp_path, "K") / "ledger.jsonl").read_text().splitlines()[0])
    assert first["name"] == "v6-K-e01-run1"
    assert first["usd"] == pytest.approx(4 * EV.FALLBACK_USD_PER_REQUEST)


def test_a_child_that_refuses_to_start_stops_the_arm_with_nothing_stored_for_it(tmp_path, capsys):
    repo = make_repo(tmp_path)
    child = FakeChild({3: "exit2"})
    code = run_main(tmp_path, repo, environ=env_with(limit="7"), run_once=child)
    assert code == 2
    assert len(child.runs) == 4 and len(stored(tmp_path)) == 3
    err = capsys.readouterr().err
    assert "v6-K-e01-run4" in err and "stops" in err
    assert not list(out_of(tmp_path, "K").glob(".raw-*"))


def test_a_record_that_shows_what_its_arm_withholds_is_stored_and_stops_the_arm(tmp_path, capsys):
    repo = make_repo(tmp_path)
    child = FakeChild({2: "leak"})
    code = run_main(tmp_path, repo, arm="o", environ=env_with(limit="7"), run_once=child)
    assert code == 2
    assert len(child.runs) == 3 and len(stored(tmp_path, "O")) == 3  # the run was paid: it stays
    err = capsys.readouterr().err
    assert "v6-O-e01-run3" in err and "arm O" in err and "stops" in err
    assert not list(out_of(tmp_path, "O").glob(".raw-*"))


def test_a_stored_record_is_never_overwritten(tmp_path):
    out = out_of(tmp_path, "K")
    ledger = EV.SpendLedger(out / "ledger.jsonl", limit_usd=100.0)
    log = RUNNER.MatrixLog(out / "matrix.log", [])
    matrix = RUNNER.Matrix(plan=PLANS["K"], out_root=out, ledger=ledger, log=log)
    run = PLANS["K"][0]
    matrix.store(run, fake_record(run), rung_sha="1" * 40, secrets=[])
    path = out / f"{run['name']}.json"
    before = path.read_bytes()
    with pytest.raises(FileExistsError):
        matrix.store(run, fake_record(run, behaviour="hit"), rung_sha="2" * 40, secrets=[])
    assert path.read_bytes() == before
    assert ledger.names() == {run["name"]}


# --- the spend ledger and the registered limits -------------------------------------------------


def test_the_ledger_stops_the_arm_with_a_clear_message_and_partial_blocks(tmp_path, capsys):
    repo = make_repo(tmp_path)
    stub, state = make_stub(tmp_path)
    code = run_main(tmp_path, repo, environ=env_with(limit="0.35"), python=stub, state=state)
    assert code == 3
    assert len(calls_of(state)) == 4  # 0.1 USD each: 0.4 reached the limit
    err = capsys.readouterr().err
    assert "spend ledger stopped the matrix" in err and "0.35 USD" in err
    assert EV.SPEND_LIMIT_ENV in err
    assert len((out_of(tmp_path, "K") / "ledger.jsonl").read_text().splitlines()) == 4
    log = (out_of(tmp_path, "K") / "matrix.log").read_text(encoding="utf-8")
    assert "== v6 K needle stopped by the spend ledger ==" in log
    assert "planned_runs=200 records=" in log
    assert "summary ==" not in log


def test_without_a_limit_the_runner_refuses_before_any_call(tmp_path, capsys):
    repo = make_repo(tmp_path)
    child = FakeChild()
    code = run_main(tmp_path, repo, environ=env_with(limit=None), run_once=child)
    assert code == 2 and child.runs == []
    err = capsys.readouterr().err
    assert EV.SPEND_LIMIT_ENV in err and "not set" in err
    assert not out_of(tmp_path, "K").exists()


@pytest.mark.parametrize("bad", ["abc", "-1", "0", "nan", "inf", ""])
def test_an_unusable_limit_refuses_before_any_call(tmp_path, capsys, bad):
    repo = make_repo(tmp_path)
    child = FakeChild()
    code = run_main(tmp_path, repo, environ=env_with(limit=bad), run_once=child)
    assert code == 2 and child.runs == []
    assert EV.SPEND_LIMIT_ENV in capsys.readouterr().err


@pytest.mark.parametrize("limit", ["7.01", "10", "22.5"])
def test_a_limit_above_the_registered_per_arm_limit_refuses_before_any_call(
    tmp_path, capsys, limit
):
    repo = make_repo(tmp_path)
    child = FakeChild()
    code = run_main(tmp_path, repo, environ=env_with(limit=limit), run_once=child)
    assert code == 2 and child.runs == []
    err = capsys.readouterr().err
    assert "7.00 USD" in err and "per-arm" in err


def test_a_limit_equal_to_the_registered_per_arm_limit_is_accepted(tmp_path):
    repo = make_repo(tmp_path)
    child = FakeChild()
    code = run_main(
        tmp_path, repo, environ=env_with(limit="7"), run_once=child, extra=["--max-runs", "2"]
    )
    assert code == 0 and len(child.runs) == 2


def test_the_amount_spent_before_counts_toward_the_arm_limit(tmp_path, capsys):
    repo = make_repo(tmp_path)
    child = FakeChild()
    code = run_main(
        tmp_path,
        repo,
        environ=env_with(limit="7"),
        run_once=child,
        extra=["--spent-before-usd", "7"],
    )
    assert code == 3 and child.runs == []
    assert "spend ledger stopped the matrix" in capsys.readouterr().err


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
    out_of(tmp_path, "K").mkdir(parents=True)
    (out_of(tmp_path, "K") / "ledger.jsonl").write_text("not json\n", encoding="utf-8")
    child = FakeChild()
    assert run_main(tmp_path, repo, environ=env_with(), run_once=child) == 2
    assert child.runs == [] and "ledger" in capsys.readouterr().err


def test_the_total_of_the_three_arms_stops_an_arm_before_the_next_run(tmp_path, capsys):
    repo = make_repo(tmp_path)
    for arm, usd in (("U", 7.0), ("O", 7.9995)):
        folder = out_of(tmp_path, arm)
        folder.mkdir(parents=True)
        (folder / "ledger.jsonl").write_text(
            json.dumps({"name": "earlier", "usd": usd}) + "\n", encoding="utf-8"
        )
    child = FakeChild()  # 0.0012 USD a run: 14.9995 + 0.0012 reaches 15
    code = run_main(tmp_path, repo, environ=env_with(limit="7"), run_once=child)
    assert code == 3 and len(child.runs) == 1
    err = capsys.readouterr().err
    assert "campaign" in err and "15.00 USD" in err
    log = (out_of(tmp_path, "K") / "matrix.log").read_text(encoding="utf-8")
    assert "campaign" in log


def test_the_campaign_total_is_checked_before_the_first_run(tmp_path, capsys):
    repo = make_repo(tmp_path)
    folder = out_of(tmp_path, "U")
    folder.mkdir(parents=True)
    (folder / "ledger.jsonl").write_text(
        json.dumps({"name": "earlier", "usd": 15.0}) + "\n", encoding="utf-8"
    )
    child = FakeChild()
    assert run_main(tmp_path, repo, environ=env_with(), run_once=child) == 3
    assert child.runs == [] and "campaign" in capsys.readouterr().err


def test_a_damaged_ledger_of_another_arm_refuses_before_any_call(tmp_path, capsys):
    repo = make_repo(tmp_path)
    folder = out_of(tmp_path, "O")
    folder.mkdir(parents=True)
    (folder / "ledger.jsonl").write_text("not json\n", encoding="utf-8")
    child = FakeChild()
    assert run_main(tmp_path, repo, environ=env_with(), run_once=child) == 2
    assert child.runs == [] and "ledger" in capsys.readouterr().err


# --- resuming and stopping early ----------------------------------------------------------------


def test_a_second_invocation_resumes_after_the_last_record_and_runs_nothing_twice(tmp_path):
    repo = make_repo(tmp_path)
    first = FakeChild()
    # A fake run costs 0.0012 USD: three runs reach 0.0035.
    code = run_main(tmp_path, repo, environ=env_with(limit="0.0035"), run_once=first)
    assert code == 3 and len(first.runs) == 3
    second = FakeChild()
    code = run_main(tmp_path, repo, environ=env_with(limit="7"), run_once=second)
    assert code == 0
    assert second.runs[0] == "v6-K-e01-run4" and len(second.runs) == 297
    assert set(first.runs).isdisjoint(second.runs)
    assert len(set(first.runs) | set(second.runs)) == 300
    assert len(stored(tmp_path)) == 300
    log = (out_of(tmp_path, "K") / "matrix.log").read_text(encoding="utf-8")
    assert "3 already stored" in log
    assert log.count("== v6 K needle summary ==") == 1


def test_resume_charges_a_record_that_the_ledger_never_saw(tmp_path):
    repo = make_repo(tmp_path)
    out_of(tmp_path, "K").mkdir(parents=True)
    run = PLANS["K"][0]
    record = fake_record(run)
    record["rung_sha"] = "0" * 40
    record["evaluation_cell"] = {
        "rung": "eval-v6",
        "arm": "K",
        "box_id": run["box_id"],
        "run": 1,
        "effort": "low",
        "ablation": "omit_coverage",
    }
    (out_of(tmp_path, "K") / f"{run['name']}.json").write_text(json.dumps(record), encoding="utf-8")
    child = FakeChild()
    run_main(tmp_path, repo, environ=env_with(), run_once=child)
    assert child.runs[0] == "v6-K-e01-run2"  # the first run has a record and is skipped
    lines = [
        json.loads(x) for x in (out_of(tmp_path, "K") / "ledger.jsonl").read_text().splitlines()
    ]
    assert lines[0]["name"] == "v6-K-e01-run1" and lines[0]["usd"] > 0
    assert [line["name"] for line in lines].count("v6-K-e01-run1") == 1


def test_a_stale_raw_file_stops_before_any_call(tmp_path, capsys):
    repo = make_repo(tmp_path)
    out_of(tmp_path, "K").mkdir(parents=True)
    (out_of(tmp_path, "K") / ".raw-v6-K-e01-run1.json").write_text("{}", encoding="utf-8")
    child = FakeChild()
    assert run_main(tmp_path, repo, environ=env_with(), run_once=child) == 2
    assert child.runs == []
    assert ".raw-v6-K-e01-run1.json" in capsys.readouterr().err


def test_max_runs_stops_cleanly_after_that_many_new_runs_and_the_next_call_resumes(
    tmp_path, capsys
):
    repo = make_repo(tmp_path)
    first = FakeChild()
    code = run_main(tmp_path, repo, environ=env_with(), run_once=first, extra=["--max-runs", "3"])
    assert code == 0
    assert first.runs == [run["name"] for run in PLANS["K"][:3]] and len(stored(tmp_path)) == 3
    out = capsys.readouterr().out
    assert "stopped after 3 new runs (--max-runs); 3 of 300 planned runs have a record" in out
    assert "OK: 300 planned runs" not in out
    second = FakeChild()
    code = run_main(tmp_path, repo, environ=env_with(), run_once=second, extra=["--max-runs", "2"])
    assert code == 0 and second.runs == [run["name"] for run in PLANS["K"][3:5]]
    assert len(stored(tmp_path)) == 5


def test_max_runs_does_not_count_runs_that_already_have_a_record(tmp_path):
    repo = make_repo(tmp_path)
    run_main(tmp_path, repo, environ=env_with(), run_once=FakeChild(), extra=["--max-runs", "4"])
    again = FakeChild()
    run_main(tmp_path, repo, environ=env_with(), run_once=again, extra=["--max-runs", "1"])
    assert again.runs == [PLANS["K"][4]["name"]]


def test_a_max_runs_above_the_plan_runs_the_whole_arm(tmp_path, capsys):
    repo = make_repo(tmp_path)
    child = FakeChild()
    code = run_main(
        tmp_path, repo, environ=env_with(), run_once=child, extra=["--max-runs", "1000"]
    )
    assert code == 0 and len(child.runs) == 300
    assert "OK: 300 planned runs have a record" in capsys.readouterr().out


@pytest.mark.parametrize("bad", ["0", "-2"])
def test_a_max_runs_below_one_refuses_before_any_call(tmp_path, capsys, bad):
    repo = make_repo(tmp_path)
    child = FakeChild()
    code = run_main(tmp_path, repo, environ=env_with(), run_once=child, extra=["--max-runs", bad])
    assert code == 2 and child.runs == []
    assert "--max-runs" in capsys.readouterr().err


# --- the arms side by side ----------------------------------------------------------------------


def test_three_arms_run_side_by_side_without_sharing_a_record_a_ledger_or_a_log(tmp_path):
    repo = make_repo(tmp_path)
    ensemble = write_ensemble(tmp_path)
    children = {arm: FakeChild() for arm in "uko"}
    codes: dict[str, int] = {}

    def run_arm(arm):
        codes[arm] = run_main(
            tmp_path,
            repo,
            arm=arm,
            environ=env_with(limit="7"),
            run_once=children[arm],
            ensemble=ensemble,
            extra=["--max-runs", "12"],
        )

    threads = [threading.Thread(target=run_arm, args=(arm,)) for arm in "uko"]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=120)
    assert codes == {"u": 0, "k": 0, "o": 0}
    for arm in "UKO":
        folder = out_of(tmp_path, arm)
        names = {path.stem for path in folder.glob("v6-*.json")}
        assert names == {run["name"] for run in PLANS[arm][:12]}
        assert len((folder / "ledger.jsonl").read_text().splitlines()) == 12
        assert f"arm={arm}" in (folder / "matrix.log").read_text(encoding="utf-8")
    assert V6.campaign_spent_usd(tmp_path / "v6") == pytest.approx(36 * 0.0012, abs=1e-6)


# --- arguments ----------------------------------------------------------------------------------


def test_a_relative_out_root_refuses_with_a_clear_message_before_any_call(
    tmp_path, capsys, monkeypatch
):
    repo = make_repo(tmp_path)
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)  # a runner that accepted the path would write here, not in the repo
    child = FakeChild()
    code = run_main(tmp_path, repo, environ=env_with(), run_once=child, out_root=Path("relative/k"))
    assert code == 2 and child.runs == []
    err = capsys.readouterr().err
    assert "--out-root" in err and "absolute" in err
    assert list(work.iterdir()) == []


@pytest.mark.parametrize("arm", ["u", "k", "o"])
def test_an_out_root_must_be_the_folder_of_its_arm(tmp_path, capsys, arm):
    repo = make_repo(tmp_path)
    wrong = {"u": "k", "k": "o", "o": "u"}[arm]
    child = FakeChild()
    code = run_main(
        tmp_path,
        repo,
        arm=arm,
        environ=env_with(),
        run_once=child,
        out_root=tmp_path / "v6" / wrong,
    )
    assert code == 2 and child.runs == []
    err = capsys.readouterr().err
    assert f"'{arm}'" in err and "folder" in err


def test_the_arm_and_the_ensemble_and_the_out_root_are_required():
    for argv in (
        ["--ensemble", "x", "--out-root", "/x/k"],
        ["--arm", "k", "--out-root", "/x/k"],
        ["--arm", "k", "--ensemble", "x"],
    ):
        with pytest.raises(SystemExit) as exc:
            RUNNER.main(argv, environ=env_with(), run_once=FakeChild())
        assert exc.value.code == 2


@pytest.mark.parametrize("arm", ["s", "e1", "U", "K", "ko", ""])
def test_an_unknown_arm_is_refused_by_the_parser(tmp_path, arm):
    with pytest.raises(SystemExit) as exc:
        run_main(
            tmp_path, make_repo(tmp_path), arm=arm, environ=env_with(), out_root=tmp_path / "k"
        )
    assert exc.value.code == 2


@pytest.mark.parametrize("count", [39, 41])
def test_an_ensemble_without_forty_boxes_refuses_before_any_call(tmp_path, capsys, count):
    repo = make_repo(tmp_path)
    odd = {**ENSEMBLE, "boxes": (list(ENSEMBLE["boxes"]) * 2)[:count]}
    child = FakeChild()
    code = run_main(
        tmp_path, repo, environ=env_with(), run_once=child, ensemble=write_ensemble(tmp_path, odd)
    )
    assert code == 2 and child.runs == []
    assert "40" in capsys.readouterr().err


def test_an_ensemble_whose_kinds_do_not_fit_the_strata_refuses_before_any_call(tmp_path, capsys):
    repo = make_repo(tmp_path)
    plain = {**ENSEMBLE, "boxes": [{**box, "kind": box["label"]} for box in ENSEMBLE["boxes"]]}
    child = FakeChild()
    code = run_main(
        tmp_path, repo, environ=env_with(), run_once=child, ensemble=write_ensemble(tmp_path, plain)
    )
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


def test_the_runner_reads_the_committed_ensemble_with_the_real_loader(tmp_path, monkeypatch):
    real = load_module("make_eval_ensemble")
    monkeypatch.setattr(RUNNER.GEN, "load", real.load)
    repo = make_repo(tmp_path)
    child = FakeChild()
    path = ROOT / "assets" / "evaluation" / "v6" / "ensemble.json"
    code = run_main(
        tmp_path,
        repo,
        environ=env_with(),
        run_once=child,
        ensemble=path,
        extra=["--max-runs", "1"],
    )
    assert code == 0 and len(child.runs) == 1


# --- registration, tags, interpreter ------------------------------------------------------------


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
    assert not out_of(tmp_path, "K").exists()


@pytest.mark.parametrize("missing", ["eval-v5", "eval-v6"])
def test_a_missing_tag_refuses_before_any_call(tmp_path, capsys, missing):
    tags = tuple(tag for tag in ("eval-v5", "eval-v6") if tag != missing)
    repo = make_repo(tmp_path, tags=tags)
    child = FakeChild()
    assert run_main(tmp_path, repo, environ=env_with(), run_once=child) == 2
    assert child.runs == [] and missing in capsys.readouterr().err


def test_a_tag_that_is_not_a_child_of_the_base_tag_refuses_before_any_call(tmp_path, capsys):
    repo = make_repo(tmp_path, child_of_base=False)
    child = FakeChild()
    assert run_main(tmp_path, repo, environ=env_with(), run_once=child) == 2
    assert child.runs == []
    err = capsys.readouterr().err
    assert "eval-v6" in err and "eval-v5" in err and "child" in err


def test_a_tag_two_commits_above_the_base_tag_refuses_before_any_call(tmp_path, capsys):
    repo = make_repo(tmp_path)
    env = {
        **{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
        "GIT_AUTHOR_NAME": "T",
        "GIT_AUTHOR_EMAIL": "t@example.com",
        "GIT_COMMITTER_NAME": "T",
        "GIT_COMMITTER_EMAIL": "t@example.com",
    }
    (repo / "marker.txt").write_text("v6 again\n", encoding="utf-8")
    _git(repo, "commit", "-q", "-a", "-m", "one more", env=env)
    _git(repo, "tag", "-f", "-a", "eval-v6", "-m", "moved", env=env)
    child = FakeChild()
    assert run_main(tmp_path, repo, environ=env_with(), run_once=child) == 2
    assert child.runs == [] and "only parent" in capsys.readouterr().err


def test_a_stored_record_that_contradicts_its_arm_stops_a_resume_before_any_call(tmp_path, capsys):
    repo = make_repo(tmp_path)
    out_of(tmp_path, "O").mkdir(parents=True)
    run = PLANS["O"][0]
    (out_of(tmp_path, "O") / f"{run['name']}.json").write_text(
        json.dumps(fake_record(run, behaviour="leak")), encoding="utf-8"
    )
    child = FakeChild()
    assert run_main(tmp_path, repo, arm="o", environ=env_with(), run_once=child) == 2
    assert child.runs == []
    err = capsys.readouterr().err
    assert "contradicts arm O" in err and run["name"] in err


def test_an_ensemble_that_is_not_the_registered_one_refuses_before_any_call(tmp_path, capsys):
    repo = make_repo(tmp_path)
    moved = json.loads(json.dumps(ENSEMBLE))
    moved["boxes"][3]["box"][0] += 0.001
    child = FakeChild()
    code = run_main(
        tmp_path, repo, environ=env_with(), run_once=child, ensemble=write_ensemble(tmp_path, moved)
    )
    assert code == 2 and child.runs == []
    assert "registered" in capsys.readouterr().err


def test_a_tree_without_the_ablation_switch_refuses_before_any_call(tmp_path, capsys):
    repo = make_repo(tmp_path, live_script="# a live script that knows no switch\n")
    child = FakeChild()
    assert run_main(tmp_path, repo, environ=env_with(), run_once=child) == 2
    assert child.runs == [] and "--ablation" in capsys.readouterr().err


def test_a_missing_interpreter_refuses_before_any_call(tmp_path, capsys):
    repo = make_repo(tmp_path)
    code = run_main(tmp_path, repo, environ=env_with(), python=tmp_path / "no-such-python")
    assert code == 2
    assert "no-such-python" in capsys.readouterr().err
