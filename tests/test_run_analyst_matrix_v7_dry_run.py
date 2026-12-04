# SPDX-License-Identifier: EUPL-1.2
"""The dry run of rung v7 end to end, on two boxes of each stratum, with no model and no kernel.

The runner (scripts/run_analyst_matrix_v7.py) starts the child that a live run starts. Here the
child is ``scripts/analyst_live_run.py`` called in the same process with ``--hybrid --stub-model``.
The stub model answers one call of 8 fixed poses, the search spends 16 more through the gateway,
and an oracle-backed stand-in measures every pose. The tests follow the records through the tally,
the log blocks and the refusals that keep a dry run apart from a live one. Needs the optional agent
runtime.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
from pathlib import Path

import pytest
from agent_helpers import OracleMeasure

ROOT = Path(__file__).resolve().parents[1]
KEY = "gsk-dry-run-must-never-reach-a-record"

pytestmark = pytest.mark.agents


def load_module(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


RUNNER = load_module("run_analyst_matrix_v7")
SCRIPT = load_module("analyst_live_run")
V7 = load_module("analyst_eval_v7")
REPORT = load_module("make_evaluation_report_v7")
N1_PATH = ROOT / V7.SET_FILES["n1"]
E1_PATH = ROOT / V7.SET_FILES["e1"]
ENSEMBLES = {
    "n1": json.loads(N1_PATH.read_text(encoding="utf-8")),
    "e1": json.loads(E1_PATH.read_text(encoding="utf-8")),
}


class OracleWorker:
    """Stands in for ``CadWorker``: an oracle measure."""

    def __init__(self) -> None:
        self.measure = OracleMeasure()

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return None


@pytest.fixture(autouse=True)
def fast_ensemble_loader(monkeypatch):
    def read(path):
        return json.loads(Path(path).read_text(encoding="utf-8"))

    monkeypatch.setattr(RUNNER.GEN, "load", read)


class InProcessChild:
    """A ``run_once`` that runs the live script's ``main`` with the dry-run child's arguments."""

    def __init__(self):
        self.runs = []

    def __call__(self, *, run, out, tree, python, env, secrets):
        self.runs.append(run["name"])
        a0, a1, o0, o1 = run["box"]
        argv = [
            "--out",
            str(out),
            "--angle-range",
            str(a0),
            str(a1),
            "--offset-range",
            str(o0),
            str(o1),
            "--hybrid",
            "--stub-model",
        ]
        assert "GROQ_API_KEY" not in env and secrets == []
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = SCRIPT.main(argv, environ=dict(env), worker_factory=OracleWorker)
        return code, buffer.getvalue()


def dry_main(out_root, *extra, environ=None):
    argv = [
        "--dry-run",
        "--smoke-boxes",
        "2",
        "--repo",
        str(ROOT),
        "--out-root",
        str(out_root),
        "--n1",
        str(N1_PATH),
        "--e1",
        str(E1_PATH),
        *extra,
    ]
    child = InProcessChild()
    code = RUNNER.main(argv, environ=environ if environ is not None else {}, run_once=child)
    return code, child


def test_a_dry_run_on_two_boxes_of_each_stratum_runs_the_whole_pipeline_offline(tmp_path, capsys):
    out_root = tmp_path / "v7" / "h-dry"
    code, child = dry_main(out_root, environ={"GROQ_API_KEY": KEY})
    assert code == 0
    printed = capsys.readouterr()
    assert KEY not in printed.out + printed.err
    expected = [
        "v7-H-n1-e01-run1",
        "v7-H-n1-e02-run1",
        "v7-H-n1-e21-run1",
        "v7-H-n1-e22-run1",
        "v7-H-e1-e01-run1",
        "v7-H-e1-e02-run1",
    ]
    assert child.runs == expected
    records = {name: json.loads((out_root / f"{name}.json").read_text()) for name in expected}
    for name, record in records.items():
        assert record["dry_run"] is True and record["status"] == "hybrid_completed", name
        hybrid = record["hybrid"]
        assert hybrid["arm"] == "H" and hybrid["config_sha256"] == V7.CONFIG_SHA256
        assert hybrid["model_phase"]["credits"] == 8 and len(hybrid["poses"]) == 24
        assert [pose["phase"] for pose in hybrid["poses"]] == ["model"] * 8 + ["optimiser"] * 16
        assert record["budget"]["model_requests"]["used"] == 1
        assert record["budget"]["evaluation_credits"]["used"] == 24
        assert record["evaluation_cell"]["rung"] == "eval-v7" and record["rung_sha"]
        assert V7.view_problems(record) == [], name
        assert KEY not in json.dumps(record)
    log = (out_root / "matrix-0.log").read_text(encoding="utf-8")
    for stratum in V7.STRATA:
        assert f"== v7 H {stratum} summary (worker 0 of 1) ==" in log
    assert "OK: 6 runs of worker 0 have a record" in log
    assert "no registration check" in log and "status=hybrid_completed" in log
    needle = [records[n] for n in expected[:2]]
    assert "planned_runs=2 records=2" in REPORT.arm_block("needle", needle, planned=2)
    assert (out_root / "ledger-0.jsonl").is_file()


def test_the_records_of_the_dry_run_score_like_live_records_and_the_report_refuses_them(tmp_path):
    out_root = tmp_path / "v7" / "h-dry"
    assert dry_main(out_root)[0] == 0
    records = [json.loads(p.read_text()) for p in sorted(out_root.glob("v7-*.json"))]
    tallied = V7.tally_stratum(records[:2], "needle")
    assert tallied["n"] == 2 and tallied["not_scored_total"] == 0
    with pytest.raises(ValueError, match="dry run"):
        REPORT.load_h(ENSEMBLES, out_root, label="dry")


def test_the_live_runner_refuses_the_folder_of_a_dry_run(tmp_path):
    out_root = tmp_path / "v7" / "h-dry"
    assert dry_main(out_root)[0] == 0
    live = tmp_path / "v7" / "h"
    live.mkdir()
    first = sorted(out_root.glob("v7-*.json"))[0]
    (live / first.name).write_bytes(first.read_bytes())
    problem = RUNNER.folder_kind_problem(live, dry_run=False)
    assert problem is not None and "dry-run record" in problem
    assert RUNNER.folder_kind_problem(out_root, dry_run=True) is None


def test_a_second_dry_run_resumes_and_runs_nothing_twice(tmp_path):
    out_root = tmp_path / "v7" / "h-dry"
    assert dry_main(out_root, "--max-runs", "2")[0] == 0
    code, child = dry_main(out_root)
    assert code == 0 and len(child.runs) == 4 and len(list(out_root.glob("v7-*.json"))) == 6


def test_a_dry_run_stopped_by_max_runs_does_not_claim_that_every_run_has_a_record(tmp_path):
    out_root = tmp_path / "v7" / "h-dry"
    assert dry_main(out_root, "--max-runs", "2")[0] == 0
    log = (out_root / "matrix-0.log").read_text(encoding="utf-8")
    assert "stopped after 2 new runs" in log and "OK:" not in log
