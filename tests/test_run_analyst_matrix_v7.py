# SPDX-License-Identifier: EUPL-1.2
"""The v7 matrix runner (scripts/run_analyst_matrix_v7.py), tested without a provider.

One invocation runs one worker, so three workers run as three processes that share one folder.
Two kinds of child stand in for ``scripts/analyst_live_run.py``. A stub interpreter, a real
subprocess that records its argv, its environment and the marker file of the tree it runs in,
covers the process boundary: the key in the child's environment only, the box, the effort and the
switches that the runner passes, and the tree of the tag. A fake ``run_once`` function covers whole
workers quickly. Neither reaches a provider, a socket or the kernel, and no test needs a real key.
The scratch repository holds both tags: ``eval-v7`` is a child of ``eval-v6``.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest
from hybrid_records import h_record

ROOT = Path(__file__).resolve().parents[1]
KEY = "gsk-v7-SECRET-value-0123456789"


def load_module(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


RUNNER = load_module("run_analyst_matrix_v7")
V7 = load_module("analyst_eval_v7")
EV = load_module("analyst_eval")
REPORT = load_module("make_evaluation_report_v7")
N1_PATH = ROOT / V7.SET_FILES["n1"]
E1_PATH = ROOT / V7.SET_FILES["e1"]
ENSEMBLES = {
    "n1": json.loads(N1_PATH.read_text(encoding="utf-8")),
    "e1": json.loads(E1_PATH.read_text(encoding="utf-8")),
}
HEADING = V7.V7_AMENDMENT_HEADING
PLAN = V7.h_plan(ENSEMBLES)
PROMPT_TEXT = "You are the failure analyst.\n"


@pytest.fixture(autouse=True)
def fast_ensemble_loader(monkeypatch):
    """Reading an ensemble file checks every box against the oracle, which takes seconds a call."""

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


BASE_SCRIPT = "# the live script of rung v6\nparser.add_argument('--ablation')\n"
HYBRID_SCRIPT = (
    BASE_SCRIPT + "parser.add_argument('--hybrid')\nparser.add_argument('--stub-model')\n"
)


def make_repo(
    tmp_path,
    monkeypatch,
    *,
    committed="2026-12-04T00:00:00Z",
    amendment=True,
    tags=("eval-v6", "eval-v7"),
    child_of_base=True,
    changed=("scripts/analyst_live_run.py", "tests/test_hybrid.py"),
    live_script=HYBRID_SCRIPT,
    prompt_after=PROMPT_TEXT,
    register=True,
):
    """A scratch repository with the protocol, a live script, a prompt and two tagged commits.

    The commit of ``eval-v6`` holds the marker ``v6``. The commit of ``eval-v7`` holds the marker
    ``v7`` and is its child; it rewrites the files in ``changed`` and the prompt. With
    ``child_of_base`` false it is a root commit of its own. With ``register`` the registered base
    commit and prompt hash are patched to the scratch ones.
    """
    repo = tmp_path / "repo"
    (repo / "docs").mkdir(parents=True)
    (repo / "scripts").mkdir()
    (repo / "tests").mkdir()
    prompt = repo / V7.PROMPT_PATH
    prompt.parent.mkdir(parents=True)
    prompt.write_text(PROMPT_TEXT)
    (repo / "scripts" / "analyst_live_run.py").write_text(BASE_SCRIPT)
    text = "protocol\n" + (f"\n{HEADING}\nregistered\n" if amendment else "")
    (repo / "docs" / "analyst-evaluation-protocol.md").write_text(text, encoding="utf-8")
    (repo / "tests" / "marker.txt").write_text("v6\n", encoding="utf-8")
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
    if "eval-v6" in tags:
        _git(repo, "tag", "-a", "eval-v6", "-m", "base", env=env)
    base = git_out(repo, "rev-parse", "HEAD")
    if not child_of_base:
        _git(repo, "checkout", "-q", "--orphan", "other", env=env)
    for name in changed:
        target = repo / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            live_script if name == "scripts/analyst_live_run.py" else f"# {name}\n",
            encoding="utf-8",
        )
    prompt.write_text(prompt_after)
    (repo / "tests" / "marker.txt").write_text("v7\n", encoding="utf-8")
    _git(repo, "add", ".", env=env)
    _git(repo, "commit", "-q", "-m", "the hybrid", env=env)
    if "eval-v7" in tags:
        _git(repo, "tag", "-a", "eval-v7", "-m", "candidate", env=env)
    if register:
        monkeypatch.setattr(RUNNER.V7, "BASE_COMMIT", base)
        monkeypatch.setattr(
            RUNNER.V7, "PROMPT_SHA256", hashlib.sha256(PROMPT_TEXT.encode()).hexdigest()
        )
    return repo


STUB = """#!{python}
import json, os, sys, time
state = os.environ["STUB_DIR"]
log = os.path.join(state, "calls.jsonl")
calls = sum(1 for _ in open(log)) if os.path.exists(log) else 0
lock = os.path.join(state, "busy")
overlap = False
try:
    os.close(os.open(lock, os.O_CREAT | os.O_EXCL))
except FileExistsError:
    overlap = True
marker = open(os.path.join(os.getcwd(), "tests", "marker.txt")).read().strip()
with open(log, "a") as handle:
    handle.write(json.dumps({{
        "argv": sys.argv[1:], "cwd": os.getcwd(), "marker": marker, "overlap": overlap,
        "key_in_env": bool(os.environ.get("GROQ_API_KEY")),
        "pythonpath": os.environ.get("PYTHONPATH"),
        "effort": os.environ.get("TOLERANCE_ARENA_REASONING_EFFORT"),
    }}) + "\\n")
print("child saw", os.environ.get("GROQ_API_KEY"))
time.sleep(0.01)
if os.path.exists(lock) and not overlap:
    os.unlink(lock)
sys.exit(0)  # no record: the runner stores a runner error
"""


def make_stub(tmp_path):
    state = tmp_path / "stub"
    state.mkdir()
    stub = tmp_path / "stub-python"
    stub.write_text(STUB.format(python=sys.executable), encoding="utf-8")
    stub.chmod(0o755)
    return stub, state


def calls_of(state):
    path = state / "calls.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.is_file() else []


def env_with(key=KEY, limit="3", **extra):
    env = {k: v for k, v in os.environ.items() if k not in ("GROQ_API_KEY", EV.SPEND_LIMIT_ENV)}
    if key is not None:
        env["GROQ_API_KEY"] = key
    if limit is not None:
        env[EV.SPEND_LIMIT_ENV] = limit
    env.update(extra)
    return env


def out_of(tmp_path, folder="h"):
    return tmp_path / "v7" / folder


def run_main(
    tmp_path,
    repo,
    *,
    environ,
    extra=(),
    python=None,
    run_once=None,
    state=None,
    n1=None,
    e1=None,
    out_root=None,
    dry_run=False,
):
    argv = [
        "--repo",
        str(repo),
        "--out-root",
        str(out_root if out_root is not None else out_of(tmp_path, "h-dry" if dry_run else "h")),
        "--n1",
        str(n1 if n1 is not None else N1_PATH),
        "--e1",
        str(e1 if e1 is not None else E1_PATH),
    ]
    if dry_run:
        argv.append("--dry-run")
    if python is not None:
        argv += ["--python", str(python)]
    argv += list(extra)
    if state is not None:
        environ = {**environ, "STUB_DIR": str(state)}
    return RUNNER.main(argv, environ=environ, run_once=run_once)


class FakeChild:
    """A ``run_once`` that writes a record for the run it is given, like the live script does."""

    def __init__(self, behaviours=None, echo="", usage=(1000, 100), dry=False, mutate=None):
        self.behaviours = behaviours or {}
        self.echo = echo
        self.usage = usage
        self.dry = dry
        self.mutate = mutate
        self.runs = []
        self.envs = []

    def __call__(self, *, run, out, tree, python, env, secrets):
        index = len(self.runs)
        self.runs.append(run["name"])
        self.envs.append(dict(env))
        behaviour = self.behaviours.get(index, "ok")
        assert out.is_absolute() and out.name == f".raw-{run['name']}.json"
        if behaviour in ("exit3", "exit2"):
            return int(behaviour[-1]), self.echo or "the child failed"
        if behaviour == "nothing":
            return 1, "the child wrote nothing"
        if behaviour == "provider_error":
            record = h_record(model=(), optimiser=(), status="provider_error", usage=None)
            record["hybrid"]["model_phase"].update(status="provider_error", error_code="x")
        else:
            hit = behaviour == "hit"
            record = h_record(
                optimiser=["satisfied"] * 15 + ["violated"] if hit else ("satisfied",) * 16,
                usage=self.usage,
                dry_run=self.dry,
                box=run["box"],
            )
        if self.mutate:
            self.mutate(record)
        out.write_text(json.dumps(record), encoding="utf-8")
        return 0, self.echo or f"status={record['status']} wrote={out}"


def stored(tmp_path, folder="h"):
    return sorted(out_of(tmp_path, folder).glob("v7-*.json"))


def stored_record(tmp_path, name, folder="h"):
    return json.loads((out_of(tmp_path, folder) / f"{name}.json").read_text(encoding="utf-8"))


# --- the key ------------------------------------------------------------------------------------


@pytest.mark.parametrize("key", [None, ""])
def test_a_missing_or_empty_key_refuses_before_any_call(tmp_path, monkeypatch, capsys, key):
    repo = make_repo(tmp_path, monkeypatch)
    stub, state = make_stub(tmp_path)
    code = run_main(tmp_path, repo, environ=env_with(key=key), python=stub, state=state)
    assert code == 2
    err = capsys.readouterr().err
    assert "GROQ_API_KEY" in err and "no live call" in err
    assert calls_of(state) == [] and not out_of(tmp_path).exists()


def test_the_key_reaches_only_the_childs_environment_and_never_the_output(
    tmp_path, monkeypatch, capsys
):
    repo = make_repo(tmp_path, monkeypatch)
    stub, state = make_stub(tmp_path)
    code = run_main(
        tmp_path, repo, environ=env_with(), python=stub, state=state, extra=["--max-runs", "3"]
    )
    assert code == 0
    calls = calls_of(state)
    assert len(calls) == 3 and all(call["key_in_env"] for call in calls)
    assert all(KEY not in argument for call in calls for argument in call["argv"])
    captured = capsys.readouterr()
    assert KEY not in captured.out + captured.err
    texts = [p.read_text(encoding="utf-8") for p in out_of(tmp_path).rglob("*") if p.is_file()]
    assert texts and all(KEY not in text for text in texts)
    assert "[redacted]" in (out_of(tmp_path) / "matrix-0.log").read_text(encoding="utf-8")


def test_a_key_that_reaches_a_record_is_redacted_before_the_record_is_stored(
    tmp_path, monkeypatch, capsys
):
    repo = make_repo(tmp_path, monkeypatch)

    def leak(record):
        record["analysis"]["summary"] = f"Measured poses with {KEY} in the text."

    code = run_main(
        tmp_path,
        repo,
        environ=env_with(),
        run_once=FakeChild(mutate=leak),
        extra=["--max-runs", "2"],
    )
    assert code == 0 and len(stored(tmp_path)) == 2
    for path in stored(tmp_path):
        text = path.read_text(encoding="utf-8")
        assert KEY not in text and "[redacted]" in text
    captured = capsys.readouterr()
    assert KEY not in captured.out + captured.err


# --- the spend limit ----------------------------------------------------------------------------


def test_a_missing_limit_refuses_before_any_call(tmp_path, monkeypatch, capsys):
    repo = make_repo(tmp_path, monkeypatch)
    child = FakeChild()
    assert run_main(tmp_path, repo, environ=env_with(limit=None), run_once=child) == 2
    assert EV.SPEND_LIMIT_ENV in capsys.readouterr().err and child.runs == []


@pytest.mark.parametrize("limit", ["3.01", "7", "22.5", "nan", "-1", "0", "abc"])
def test_a_limit_above_three_usd_or_unreadable_refuses(tmp_path, monkeypatch, capsys, limit):
    repo = make_repo(tmp_path, monkeypatch)
    child = FakeChild()
    assert run_main(tmp_path, repo, environ=env_with(limit=limit), run_once=child) == 2
    assert capsys.readouterr().err.startswith("!! ") and child.runs == []


def test_a_limit_of_exactly_three_usd_is_accepted(tmp_path, monkeypatch):
    repo = make_repo(tmp_path, monkeypatch)
    child = FakeChild()
    code = run_main(
        tmp_path, repo, environ=env_with(limit="3"), run_once=child, extra=["--max-runs", "1"]
    )
    assert code == 0 and len(child.runs) == 1


def test_the_ledger_of_the_worker_stops_it_before_the_next_run(tmp_path, monkeypatch, capsys):
    repo = make_repo(tmp_path, monkeypatch)
    child = FakeChild(usage=(100_000, 5_000))  # 0.1 USD a run
    code = run_main(tmp_path, repo, environ=env_with(limit="0.25"), run_once=child)
    assert code == 3 and len(child.runs) == 3
    assert "reached the limit" in capsys.readouterr().err
    assert len(stored(tmp_path)) == 3


def test_the_ledgers_of_all_workers_together_stop_a_worker_that_spent_little(
    tmp_path, monkeypatch, capsys
):
    repo = make_repo(tmp_path, monkeypatch)
    other = EV.SpendLedger(out_of(tmp_path) / V7.ledger_name(1), limit_usd=3.0)
    other.add("earlier", 2.995)
    child = FakeChild(usage=(100_000, 5_000))
    code = run_main(
        tmp_path,
        repo,
        environ=env_with(limit="3"),
        run_once=child,
        extra=["--worker", "0", "--workers", "3"],
    )
    assert code == 3 and len(child.runs) == 1  # the first run took the total to 3.095
    err = capsys.readouterr().err
    assert "campaign total" in err and "worker ledgers" in err
    again = FakeChild()
    code = run_main(
        tmp_path,
        repo,
        environ=env_with(limit="3"),
        run_once=again,
        extra=["--worker", "2", "--workers", "3"],
    )
    assert code == 3 and again.runs == []


def test_a_damaged_ledger_refuses_to_start(tmp_path, monkeypatch, capsys):
    repo = make_repo(tmp_path, monkeypatch)
    out_of(tmp_path).mkdir(parents=True)
    (out_of(tmp_path) / V7.ledger_name(1)).write_text("not json\n")
    child = FakeChild()
    assert run_main(tmp_path, repo, environ=env_with(), run_once=child) == 2
    assert "damaged" in capsys.readouterr().err and child.runs == []


def test_a_run_that_wrote_no_record_is_charged_one_request(tmp_path, monkeypatch):
    repo = make_repo(tmp_path, monkeypatch)
    child = FakeChild({0: "nothing"})
    run_main(tmp_path, repo, environ=env_with(), run_once=child, extra=["--max-runs", "1"])
    ledger = (out_of(tmp_path) / "ledger-0.jsonl").read_text().splitlines()
    assert json.loads(ledger[0])["usd"] == pytest.approx(EV.FALLBACK_USD_PER_REQUEST)


# --- the folder, the worker and the options -----------------------------------------------------


def test_a_relative_out_root_refuses(tmp_path, monkeypatch, capsys):
    repo = make_repo(tmp_path, monkeypatch)
    assert run_main(tmp_path, repo, environ=env_with(), out_root=Path("v7/h")) == 2
    assert "absolute" in capsys.readouterr().err


@pytest.mark.parametrize("name", ["u", "h-dry", "hh", "H"])
def test_a_live_run_refuses_a_folder_that_is_not_named_h(tmp_path, monkeypatch, capsys, name):
    repo = make_repo(tmp_path, monkeypatch)
    child = FakeChild()
    code = run_main(
        tmp_path, repo, environ=env_with(), run_once=child, out_root=tmp_path / "v7" / name
    )
    assert code == 2 and "'h'" in capsys.readouterr().err and child.runs == []


@pytest.mark.parametrize("name", ["h", "dry", "v7"])
def test_a_dry_run_refuses_a_folder_that_does_not_end_in_h_dry(tmp_path, monkeypatch, capsys, name):
    repo = make_repo(tmp_path, monkeypatch)
    child = FakeChild(dry=True)
    code = run_main(
        tmp_path,
        repo,
        environ=env_with(key=None, limit=None),
        run_once=child,
        out_root=tmp_path / "v7" / name,
        dry_run=True,
    )
    assert code == 2 and "'h-dry'" in capsys.readouterr().err and child.runs == []


@pytest.mark.parametrize(
    "extra",
    [
        ["--worker", "3", "--workers", "3"],
        ["--worker", "-1"],
        ["--workers", "0"],
        ["--workers", "9"],
    ],
)
def test_a_worker_outside_its_range_refuses(tmp_path, monkeypatch, capsys, extra):
    repo = make_repo(tmp_path, monkeypatch)
    child = FakeChild()
    assert run_main(tmp_path, repo, environ=env_with(), run_once=child, extra=extra) == 2
    assert child.runs == [] and "worker" in capsys.readouterr().err


def test_max_runs_must_be_at_least_one_and_smoke_boxes_need_a_dry_run(tmp_path, monkeypatch):
    repo = make_repo(tmp_path, monkeypatch)
    child = FakeChild()
    assert (
        run_main(tmp_path, repo, environ=env_with(), run_once=child, extra=["--max-runs", "0"]) == 2
    )
    assert (
        run_main(tmp_path, repo, environ=env_with(), run_once=child, extra=["--smoke-boxes", "2"])
        == 2
    )
    assert child.runs == []


# --- the registration, the boxes and the tags ---------------------------------------------------


def test_boxes_that_are_not_the_registered_ones_refuse(tmp_path, monkeypatch, capsys):
    repo = make_repo(tmp_path, monkeypatch)
    moved = {**ENSEMBLES["n1"], "seed": 1}
    path = tmp_path / "moved.json"
    path.write_text(json.dumps(moved), encoding="utf-8")
    child = FakeChild()
    assert run_main(tmp_path, repo, environ=env_with(), run_once=child, n1=path) == 2
    assert "not the registered ones" in capsys.readouterr().err and child.runs == []


def test_a_missing_amendment_commit_refuses(tmp_path, monkeypatch, capsys):
    repo = make_repo(tmp_path, monkeypatch, amendment=False)
    child = FakeChild()
    assert run_main(tmp_path, repo, environ=env_with(), run_once=child) == 2
    assert "v7 amendment" in capsys.readouterr().err and child.runs == []


def test_a_clock_before_the_amendment_commit_refuses(tmp_path, monkeypatch, capsys):
    future = (datetime.now(UTC).replace(year=datetime.now(UTC).year + 1)).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )
    repo = make_repo(tmp_path, monkeypatch, committed=future)
    child = FakeChild()
    assert run_main(tmp_path, repo, environ=env_with(), run_once=child) == 2
    assert "precedes" in capsys.readouterr().err and child.runs == []


@pytest.mark.parametrize(
    "kwargs, message",
    [
        ({"tags": ("eval-v6",)}, "cannot find the tag eval-v7"),
        ({"tags": ("eval-v7",)}, "cannot find the tag eval-v6"),
        ({"child_of_base": False}, "child of the tag eval-v6"),
        ({"changed": ("scripts/analyst_live_run.py", "docs/x.md")}, "docs/x.md"),
        (
            {"changed": ("scripts/analyst_live_run.py", "src/tolerance_arena/agents/gateway.py")},
            "gateway.py",
        ),
        ({"prompt_after": "A different prompt.\n"}, "prompt"),
        ({"live_script": BASE_SCRIPT}, "--hybrid"),
    ],
)
def test_a_tag_that_does_not_fit_the_registration_refuses(
    tmp_path, monkeypatch, capsys, kwargs, message
):
    repo = make_repo(tmp_path, monkeypatch, **kwargs)
    child = FakeChild()
    assert run_main(tmp_path, repo, environ=env_with(), run_once=child) == 2
    assert message in capsys.readouterr().err and child.runs == []


def test_a_base_tag_that_is_not_the_registered_commit_refuses(tmp_path, monkeypatch, capsys):
    repo = make_repo(tmp_path, monkeypatch, register=False)
    monkeypatch.setattr(
        RUNNER.V7, "PROMPT_SHA256", hashlib.sha256(PROMPT_TEXT.encode()).hexdigest()
    )
    child = FakeChild()
    assert run_main(tmp_path, repo, environ=env_with(), run_once=child) == 2
    assert "registration fixes the commit" in capsys.readouterr().err and child.runs == []


def test_the_tests_of_the_tag_and_its_three_code_files_may_change(tmp_path, monkeypatch):
    changed = (
        "scripts/analyst_live_run.py",
        "src/tolerance_arena/agents/analyst.py",
        "src/tolerance_arena/agents/hybrid.py",
        "tests/agents/test_hybrid.py",
        "tests/test_analyst_live_run.py",
    )
    repo = make_repo(tmp_path, monkeypatch, changed=changed)
    assert RUNNER.tag_problem(repo) is None


# --- the child, its tree and its arguments ------------------------------------------------------


def test_the_child_gets_the_box_the_effort_the_hybrid_switch_and_the_exported_tree(
    tmp_path, monkeypatch
):
    repo = make_repo(tmp_path, monkeypatch)
    stub, state = make_stub(tmp_path)
    run_main(
        tmp_path, repo, environ=env_with(), python=stub, state=state, extra=["--max-runs", "2"]
    )
    first, second = calls_of(state)
    a0, a1, o0, o1 = PLAN[0]["box"]
    assert first["argv"][0] == "scripts/analyst_live_run.py"
    angles = first["argv"][first["argv"].index("--angle-range") + 1 :][:2]
    offsets = first["argv"][first["argv"].index("--offset-range") + 1 :][:2]
    assert angles == [str(a0), str(a1)] and offsets == [str(o0), str(o1)]
    assert first["argv"][-1] == "--hybrid" and "--stub-model" not in first["argv"]
    assert second["argv"][-1] == "--hybrid" and "--ablation" not in first["argv"]
    assert first["effort"] == "low" and first["marker"] == "v7"
    assert first["pythonpath"] == str(Path(first["cwd"]) / "src")
    assert first["argv"].count("--out") == 1
    out = first["argv"][first["argv"].index("--out") + 1]
    assert out == str(out_of(tmp_path) / f".raw-{PLAN[0]['name']}.json")
    assert len({call["cwd"] for call in calls_of(state)}) == 1


def test_the_dry_run_child_gets_both_switches_and_no_key(tmp_path, monkeypatch):
    repo = make_repo(tmp_path, monkeypatch)
    stub, state = make_stub(tmp_path)
    code = run_main(
        tmp_path,
        repo,
        environ=env_with(),
        python=stub,
        state=state,
        dry_run=True,
        extra=["--smoke-boxes", "1", "--max-runs", "2"],
    )
    first, second = calls_of(state)
    assert code == 0 and first["argv"][-2:] == ["--hybrid", "--stub-model"]
    assert second["argv"][-2:] == ["--hybrid", "--stub-model"]
    assert not first["key_in_env"] and first["effort"] == "low" and first["marker"] == "v7"
    assert first["cwd"] == str(repo.absolute())  # a dry run uses the working tree


def test_one_child_runs_at_a_time(tmp_path, monkeypatch):
    repo = make_repo(tmp_path, monkeypatch)
    stub, state = make_stub(tmp_path)
    run_main(
        tmp_path, repo, environ=env_with(), python=stub, state=state, extra=["--max-runs", "4"]
    )
    assert {call["overlap"] for call in calls_of(state)} == {False}


def test_a_child_that_wrote_no_record_leaves_a_runner_error_that_is_not_scored(
    tmp_path, monkeypatch
):
    repo = make_repo(tmp_path, monkeypatch)
    stub, state = make_stub(tmp_path)
    code = run_main(
        tmp_path, repo, environ=env_with(), python=stub, state=state, extra=["--max-runs", "1"]
    )
    record = stored_record(tmp_path, PLAN[0]["name"])
    assert code == 0 and record["status"] == "runner_error"
    assert record["rung_sha"] == git_out(repo, "rev-parse", "eval-v7^{commit}")
    assert V7.tally_stratum([record], "needle")["not_scored"]["runner_error"] == 1


def test_a_record_carries_the_commit_of_the_tag_and_its_evaluation_cell(tmp_path, monkeypatch):
    repo = make_repo(tmp_path, monkeypatch)
    run_main(tmp_path, repo, environ=env_with(), run_once=FakeChild(), extra=["--max-runs", "1"])
    sha = git_out(repo, "rev-parse", "eval-v7^{commit}")
    assert len(sha) == 40 and sha != git_out(repo, "rev-parse", "eval-v6^{commit}")
    assert git_out(repo, "rev-parse", "eval-v7") != sha  # annotated: the record holds the commit
    first = stored_record(tmp_path, "v7-H-n1-e01-run1")
    assert first["rung_sha"] == sha
    assert first["evaluation_cell"] == {
        "rung": "eval-v7",
        "arm": "H",
        "set": "n1",
        "box_id": "e01",
        "run": 1,
        "effort": "low",
        "ablation": "none",
    }
    assert first["dry_run"] is False


# --- order, names, records ----------------------------------------------------------------------


def test_one_worker_runs_all_400_runs_in_the_registered_order_and_stores_one_record_each(
    tmp_path, monkeypatch
):
    repo = make_repo(tmp_path, monkeypatch)
    child = FakeChild()
    code = run_main(tmp_path, repo, environ=env_with(), run_once=child)
    assert code == 0
    assert child.runs == [run["name"] for run in PLAN]
    assert len(stored(tmp_path)) == 400
    assert {path.stem for path in stored(tmp_path)} == {run["name"] for run in PLAN}
    assert len((out_of(tmp_path) / "ledger-0.jsonl").read_text().splitlines()) == 400
    assert not list(out_of(tmp_path).glob(".raw-*"))
    log = (out_of(tmp_path) / "matrix-0.log").read_text(encoding="utf-8")
    assert "OK: 400 runs of worker 0 have a record" in log
    loaded = REPORT.load_h(ENSEMBLES, out_of(tmp_path), label="the folder")
    assert len(loaded["present"]) == 400 and loaded["missing"] == []


def test_each_stratum_gets_one_tally_block_and_it_equals_the_reports(tmp_path, monkeypatch):
    repo = make_repo(tmp_path, monkeypatch)
    child = FakeChild({1: "provider_error", 6: "hit"})
    run_main(tmp_path, repo, environ=env_with(), run_once=child)
    log = (out_of(tmp_path) / "matrix-0.log").read_text(encoding="utf-8")
    for stratum, expected in (("needle", 200), ("near_miss", 100), ("e1_positive", 100)):
        title = f"== v7 H {stratum} summary (worker 0 of 1) =="
        assert log.count(title) == 1
        names = [r["name"] for r in PLAN if r["stratum"] == stratum]
        records = [stored_record(tmp_path, name) for name in names]
        block = REPORT.arm_block(stratum, records, planned=len(names))
        assert block in log and len(names) == expected
        assert f"planned_runs={len(names)} records={len(names)}" in block
    assert "not scored: zero_model_calls=0 provider_error=1" in log


def test_three_workers_share_the_plan_by_position_with_their_own_ledgers_and_logs(
    tmp_path, monkeypatch
):
    repo = make_repo(tmp_path, monkeypatch)
    children = []
    for worker in range(3):
        child = FakeChild()
        children.append(child)
        code = run_main(
            tmp_path,
            repo,
            environ=env_with(),
            run_once=child,
            extra=["--worker", str(worker), "--workers", "3", "--max-runs", "4"],
        )
        assert code == 0
    for worker, child in enumerate(children):
        expected = [run["name"] for run in PLAN if run["index"] % 3 == worker][:4]
        assert child.runs == expected
    names = {path.name for path in out_of(tmp_path).iterdir()}
    for worker in range(3):
        assert V7.ledger_name(worker) in names and V7.log_name(worker) in names
    assert len(stored(tmp_path)) == 12
    first = (out_of(tmp_path) / "matrix-1.log").read_text(encoding="utf-8")
    assert "worker=1 of 3" in first and "v7-H-n1-e01-run2" in first


def test_a_second_invocation_resumes_after_the_last_stored_record_and_never_overwrites(
    tmp_path, monkeypatch
):
    repo = make_repo(tmp_path, monkeypatch)
    first = FakeChild()
    run_main(tmp_path, repo, environ=env_with(), run_once=first, extra=["--max-runs", "3"])
    before = {p.name: p.read_bytes() for p in stored(tmp_path)}
    second = FakeChild()
    run_main(tmp_path, repo, environ=env_with(), run_once=second, extra=["--max-runs", "2"])
    assert second.runs == [PLAN[3]["name"], PLAN[4]["name"]]
    assert all(p.read_bytes() == before[p.name] for p in stored(tmp_path) if p.name in before)
    assert len(stored(tmp_path)) == 5
    assert len((out_of(tmp_path) / "ledger-0.jsonl").read_text().splitlines()) == 5


def test_a_stored_record_that_the_ledger_never_saw_is_charged_on_resume(tmp_path, monkeypatch):
    repo = make_repo(tmp_path, monkeypatch)
    run_main(tmp_path, repo, environ=env_with(), run_once=FakeChild(), extra=["--max-runs", "2"])
    (out_of(tmp_path) / "ledger-0.jsonl").unlink()
    run_main(tmp_path, repo, environ=env_with(), run_once=FakeChild(), extra=["--max-runs", "1"])
    names = [
        json.loads(line)["name"]
        for line in (out_of(tmp_path) / "ledger-0.jsonl").read_text().splitlines()
    ]
    assert sorted(names) == sorted(run["name"] for run in PLAN[:3])


def test_a_provider_error_is_stored_as_not_scored_and_the_worker_goes_on(tmp_path, monkeypatch):
    repo = make_repo(tmp_path, monkeypatch)
    child = FakeChild({0: "provider_error", 1: "nothing"})
    code = run_main(tmp_path, repo, environ=env_with(), run_once=child, extra=["--max-runs", "3"])
    assert code == 0 and len(child.runs) == 3
    records = [stored_record(tmp_path, run["name"]) for run in PLAN[:3]]
    assert [r["status"] for r in records] == ["provider_error", "runner_error", "hybrid_completed"]
    tallied = V7.tally_stratum(records, "needle")
    assert tallied["n"] == 1 and tallied["k"] == 0 and tallied["not_scored_total"] == 2


def test_a_child_that_refuses_to_start_stops_the_worker_without_a_record(
    tmp_path, monkeypatch, capsys
):
    repo = make_repo(tmp_path, monkeypatch)
    child = FakeChild({2: "exit2"}, echo="the child refused")
    code = run_main(tmp_path, repo, environ=env_with(), run_once=child)
    assert code == 2 and len(child.runs) == 3 and len(stored(tmp_path)) == 2
    assert "refused to start" in capsys.readouterr().err
    assert not list(out_of(tmp_path).glob(".raw-*"))


# --- stale raw files ----------------------------------------------------------------------------


def test_a_stale_raw_file_of_this_worker_refuses(tmp_path, monkeypatch, capsys):
    repo = make_repo(tmp_path, monkeypatch)
    out_of(tmp_path).mkdir(parents=True)
    (out_of(tmp_path) / f".raw-{PLAN[0]['name']}.json").write_text("{}")
    child = FakeChild()
    assert run_main(tmp_path, repo, environ=env_with(), run_once=child) == 2
    assert "stale raw file" in capsys.readouterr().err and child.runs == []


def test_a_raw_file_of_another_worker_is_a_run_in_progress_and_does_not_stop_this_one(
    tmp_path, monkeypatch
):
    repo = make_repo(tmp_path, monkeypatch)
    out_of(tmp_path).mkdir(parents=True)
    other = out_of(tmp_path) / f".raw-{PLAN[1]['name']}.json"  # position 1 belongs to worker 1
    other.write_text("{}")
    child = FakeChild()
    code = run_main(
        tmp_path,
        repo,
        environ=env_with(),
        run_once=child,
        extra=["--worker", "0", "--workers", "2", "--max-runs", "1"],
    )
    assert code == 0 and child.runs == [PLAN[0]["name"]] and other.is_file()


def test_a_raw_file_that_names_no_planned_run_refuses_every_worker(tmp_path, monkeypatch, capsys):
    repo = make_repo(tmp_path, monkeypatch)
    out_of(tmp_path).mkdir(parents=True)
    (out_of(tmp_path) / ".raw-v7-H-n1-e99-run1.json").write_text("{}")
    child = FakeChild()
    code = run_main(
        tmp_path,
        repo,
        environ=env_with(),
        run_once=child,
        extra=["--worker", "1", "--workers", "2"],
    )
    assert code == 2 and "stale raw file" in capsys.readouterr().err and child.runs == []


# --- what a record must show --------------------------------------------------------------------


def test_a_record_that_contradicts_the_design_is_stored_and_stops_the_worker(
    tmp_path, monkeypatch, capsys
):
    repo = make_repo(tmp_path, monkeypatch)

    def two_requests(record):
        record["budget"]["model_requests"]["used"] = 2

    child = FakeChild(mutate=two_requests)
    code = run_main(tmp_path, repo, environ=env_with(), run_once=child)
    assert code == 2 and len(child.runs) == 1 and len(stored(tmp_path)) == 1
    err = capsys.readouterr().err
    assert "contradicts arm H" in err and "model requests" in err
    again = FakeChild()
    assert run_main(tmp_path, repo, environ=env_with(), run_once=again) == 2
    assert again.runs == []


def test_a_live_run_refuses_a_folder_that_holds_a_dry_run_record(tmp_path, monkeypatch, capsys):
    repo = make_repo(tmp_path, monkeypatch)
    run_main(
        tmp_path,
        repo,
        environ=env_with(key=None, limit=None),
        run_once=FakeChild(dry=True),
        dry_run=True,
        extra=["--smoke-boxes", "1"],
    )
    dry = next(out_of(tmp_path, "h-dry").glob("v7-*.json"))
    live = out_of(tmp_path)
    live.mkdir(parents=True)
    (live / dry.name).write_bytes(dry.read_bytes())
    child = FakeChild()
    assert run_main(tmp_path, repo, environ=env_with(), run_once=child) == 2
    assert "dry-run record" in capsys.readouterr().err and child.runs == []


def test_a_dry_run_refuses_a_folder_that_holds_a_live_record(tmp_path, monkeypatch, capsys):
    repo = make_repo(tmp_path, monkeypatch)
    run_main(tmp_path, repo, environ=env_with(), run_once=FakeChild(), extra=["--max-runs", "1"])
    live = next(out_of(tmp_path).glob("v7-*.json"))
    dry_folder = out_of(tmp_path, "h-dry")
    dry_folder.mkdir(parents=True)
    (dry_folder / live.name).write_bytes(live.read_bytes())
    child = FakeChild(dry=True)
    code = run_main(
        tmp_path, repo, environ=env_with(key=None, limit=None), run_once=child, dry_run=True
    )
    assert code == 2 and "not a dry-run record" in capsys.readouterr().err and child.runs == []


def test_a_record_that_cannot_be_read_stops_the_folder_check(tmp_path, monkeypatch, capsys):
    repo = make_repo(tmp_path, monkeypatch)
    out_of(tmp_path).mkdir(parents=True)
    (out_of(tmp_path) / "v7-H-n1-e05-run1.json").write_text("{not json")
    child = FakeChild()
    assert run_main(tmp_path, repo, environ=env_with(), run_once=child) == 2
    assert "cannot read" in capsys.readouterr().err and child.runs == []


def test_a_live_child_that_reports_a_dry_run_stops_the_worker(tmp_path, monkeypatch, capsys):
    repo = make_repo(tmp_path, monkeypatch)
    child = FakeChild(dry=True)
    code = run_main(tmp_path, repo, environ=env_with(), run_once=child)
    assert code == 2 and len(child.runs) == 1
    assert "dry-run record" in capsys.readouterr().err


# --- the dry run --------------------------------------------------------------------------------


def dry_repo(tmp_path):
    """A plain folder with a live script that has the stub switch: a dry run needs no tag."""
    repo = tmp_path / "plain"
    (repo / "scripts").mkdir(parents=True)
    (repo / "scripts" / "analyst_live_run.py").write_text(HYBRID_SCRIPT)
    return repo


def test_a_dry_run_needs_no_key_no_limit_no_tag_and_no_amendment(tmp_path, capsys):
    repo = dry_repo(tmp_path)
    child = FakeChild(dry=True)
    code = run_main(
        tmp_path,
        repo,
        environ=env_with(key=None, limit=None),
        run_once=child,
        dry_run=True,
        extra=["--smoke-boxes", "2"],
    )
    assert code == 0 and len(child.runs) == 6
    assert "no registration check" in capsys.readouterr().out
    assert len(stored(tmp_path, "h-dry")) == 6
    for path in stored(tmp_path, "h-dry"):
        record = json.loads(path.read_text(encoding="utf-8"))
        assert record["dry_run"] is True and record["evaluation_cell"]["rung"] == "eval-v7"


def test_a_dry_run_keeps_the_real_key_away_from_the_child(tmp_path):
    repo = dry_repo(tmp_path)
    child = FakeChild(dry=True)
    run_main(
        tmp_path,
        repo,
        environ=env_with(),
        run_once=child,
        dry_run=True,
        extra=["--smoke-boxes", "1"],
    )
    assert child.envs and all("GROQ_API_KEY" not in env for env in child.envs)


def test_a_dry_run_marks_a_runner_error_record_too(tmp_path):
    repo = dry_repo(tmp_path)
    child = FakeChild({0: "nothing"}, dry=True)
    run_main(
        tmp_path,
        repo,
        environ=env_with(key=None, limit=None),
        run_once=child,
        dry_run=True,
        extra=["--smoke-boxes", "1", "--max-runs", "1"],
    )
    record = json.loads(stored(tmp_path, "h-dry")[0].read_text(encoding="utf-8"))
    assert record["status"] == "runner_error" and record["dry_run"] is True


def test_a_dry_run_refuses_a_tree_without_the_stub_switch(tmp_path, capsys):
    repo = tmp_path / "plain"
    (repo / "scripts").mkdir(parents=True)
    (repo / "scripts" / "analyst_live_run.py").write_text(BASE_SCRIPT)
    child = FakeChild(dry=True)
    code = run_main(
        tmp_path, repo, environ=env_with(key=None, limit=None), run_once=child, dry_run=True
    )
    assert code == 2 and "--stub-model" in capsys.readouterr().err and child.runs == []


def test_the_smoke_plan_takes_the_first_boxes_of_each_stratum_with_one_run_each():
    chosen = RUNNER.smoke_plan(PLAN, 2)
    assert [run["name"] for run in chosen] == [
        "v7-H-n1-e01-run1",
        "v7-H-n1-e02-run1",
        "v7-H-n1-e21-run1",
        "v7-H-n1-e22-run1",
        "v7-H-e1-e01-run1",
        "v7-H-e1-e02-run1",
    ]
    assert len(RUNNER.smoke_plan(PLAN, 20)) == 60 and len(RUNNER.smoke_plan(PLAN, 1)) == 3
    assert [run["index"] for run in chosen] == [run["index"] for run in PLAN if run in chosen]


def test_the_runner_reads_the_committed_ensembles_with_the_real_loader(monkeypatch):
    monkeypatch.undo()  # the autouse fixture swaps the oracle check for a plain read
    loaded = RUNNER.GEN.load(N1_PATH)
    assert len(loaded["boxes"]) == 40 and loaded["seed"] == ENSEMBLES["n1"]["seed"]


# --- the prompt of the tree ---------------------------------------------------------------------


def test_the_prompt_of_the_tree_must_hash_to_the_registered_value(tmp_path, monkeypatch):
    tree = tmp_path / "tree"
    (tree / V7.PROMPT_PATH).parent.mkdir(parents=True)
    (tree / V7.PROMPT_PATH).write_text(PROMPT_TEXT)
    digest = hashlib.sha256(PROMPT_TEXT.encode()).hexdigest()
    monkeypatch.setattr(RUNNER.V7, "PROMPT_SHA256", digest)
    assert RUNNER.prompt_problem(tree) is None
    (tree / V7.PROMPT_PATH).write_text(PROMPT_TEXT + "x")
    message = RUNNER.prompt_problem(tree)
    assert message is not None and digest in message and "hashes to" in message
    (tree / V7.PROMPT_PATH).unlink()
    assert "holds no" in (RUNNER.prompt_problem(tree) or "")


def test_a_base_tag_whose_prompt_is_not_the_registered_one_refuses_before_any_call(
    tmp_path, monkeypatch, capsys
):
    repo = make_repo(tmp_path, monkeypatch)
    monkeypatch.setattr(RUNNER.V7, "PROMPT_SHA256", "0" * 64)
    child = FakeChild()
    assert run_main(tmp_path, repo, environ=env_with(), run_once=child) == 2
    assert "hashes to" in capsys.readouterr().err and child.runs == []


# --- guards pinned after the first mutation run ------------------------------------------------


def make_matrix(tmp_path, *, dry_run=False):
    ensembles = {"n1": json.loads(N1_PATH.read_text()), "e1": json.loads(E1_PATH.read_text())}
    plan = V7.h_plan(ensembles)
    out = tmp_path / "v7" / ("h-dry" if dry_run else "h")
    out.mkdir(parents=True)
    ledger = EV.SpendLedger(out / V7.ledger_name(0), limit_usd=3.0)
    log = RUNNER.MatrixLog(out / V7.log_name(0), [])
    return RUNNER.Matrix(
        plan=plan[:2],
        known=plan,
        out_root=out,
        ledger=ledger,
        log=log,
        worker=0,
        workers=1,
        limit_usd=3.0,
        dry_run=dry_run,
    ), plan


def test_a_runner_error_record_keeps_the_exit_code_and_the_end_of_the_output():
    output = "x" * 400 + "END"
    record = RUNNER._runner_error_record(7, output, "no usable record")
    assert record["error_code"] == "child_exit_7"
    assert record["detail"] == "no usable record: " + output[-300:]


def test_a_raw_file_counts_as_a_record_only_when_it_is_an_object_with_a_status(tmp_path):
    raw = tmp_path / "raw.json"
    for text, usable in (
        ('{"status": "x"}', True),
        ('{"a": 1}', False),
        ('{"status": 3}', False),
        ("[1]", False),
        ("nope", False),
    ):
        raw.write_text(text)
        assert (RUNNER._read_raw(raw) is not None) is usable, text
    assert RUNNER._read_raw(tmp_path / "missing.json") is None


def test_a_stored_record_is_never_replaced(tmp_path):
    matrix, plan = make_matrix(tmp_path)
    matrix.store(plan[0], h_record(), rung_sha="a" * 40, secrets=[])
    with pytest.raises(FileExistsError):
        matrix.store(plan[0], h_record(), rung_sha="b" * 40, secrets=[])


def test_a_dry_run_folder_refuses_a_record_that_is_not_marked_dry_run():
    assert RUNNER.record_problems(h_record(dry_run=False), dry_run=True)
    assert RUNNER.record_problems(h_record(dry_run=True), dry_run=True) == []
    assert RUNNER.record_problems(h_record(dry_run=True), dry_run=False)
    assert RUNNER.record_problems(h_record(dry_run=False), dry_run=False) == []


def test_the_spend_stop_fires_at_exactly_the_limit_and_on_a_damaged_ledger(tmp_path):
    matrix, _ = make_matrix(tmp_path)
    assert RUNNER._stop_for_spend(matrix) is False
    other = EV.SpendLedger(matrix.out_root / V7.ledger_name(1), limit_usd=3.0)
    other.add("earlier", 3.0)
    assert RUNNER._stop_for_spend(matrix) is True
    (matrix.out_root / V7.ledger_name(1)).write_text("not json\n")
    assert RUNNER._stop_for_spend(matrix) is True
    assert "spend ledger stopped" in matrix.log.text()


def test_a_diff_of_the_tag_that_fails_is_named(tmp_path, monkeypatch):
    repo = make_repo(tmp_path, monkeypatch)
    real = RUNNER._git

    def failing(where, *args):
        if args[:1] == ("diff",):
            return subprocess.CompletedProcess(args, 1, "", "boom")
        return real(where, *args)

    monkeypatch.setattr(RUNNER, "_git", failing)
    assert "cannot list the files" in RUNNER.tag_problem(repo)


def test_zero_smoke_boxes_and_a_missing_interpreter_refuse(tmp_path, monkeypatch, capsys):
    repo = make_repo(tmp_path, monkeypatch)
    child = FakeChild()
    code = run_main(
        tmp_path, repo, environ={}, run_once=child, dry_run=True, extra=["--smoke-boxes", "0"]
    )
    assert code == 2 and child.runs == []
    code = run_main(tmp_path, repo, environ={}, dry_run=True, python=tmp_path / "no-python")
    assert code == 2 and "does not exist" in capsys.readouterr().err
