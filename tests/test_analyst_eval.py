# SPDX-License-Identifier: EUPL-1.2
"""The registered evaluation runner and its honest tallies (issue 34, AT-06).

The tally is pure Python: no provider call, no socket, no CAD kernel. The baselines use the
oracle-backed measure, so the random and grid paths run through the same verifier without OCCT.
"""

from __future__ import annotations

import importlib.util
import json
import os
import random
import subprocess
import sys
from pathlib import Path

import pytest
from agent_helpers import OracleMeasure

pytestmark = pytest.mark.agents
ROOT = Path(__file__).resolve().parents[1]
KEY = "gsk-test-SECRET-value"


def load_eval():
    spec = importlib.util.spec_from_file_location(
        "analyst_eval", ROOT / "scripts" / "analyst_eval.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _record(
    status,
    *,
    model_requests,
    outcome="no_failure_found",
    verdicts=("satisfied",),
    started_at=None,
):
    measured = [
        {
            "result_id": f"res-{index}",
            "angle_deg": 45.0,
            "offset_mm": 0.0,
            "verdict": verdict,
            "gap_mm": 0.8 if verdict == "violated" else 2.0,
        }
        for index, verdict in enumerate(verdicts)
    ]
    record = {
        "status": status,
        "outcome": outcome,
        "budget": {"model_requests": {"used": model_requests, "limit": 4}},
        "measured": measured,
        "usage": {"inputTokens": 1, "outputTokens": 1, "totalTokens": 2},
        "analysis": None,
        "comparison": {"agent_evaluations_requested": len(measured)},
    }
    if started_at is not None:
        record["started_at"] = started_at
    return record


def _git(repo: Path, *args: str, env: dict[str, str] | None = None) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        text=True,
        capture_output=True,
        env=env,
    ).stdout.strip()


def _commit(repo: Path, env: dict[str, str], date: str) -> None:
    stamped = {**env, "GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date}
    _git(repo, "add", ".", env=stamped)
    _git(repo, "commit", "-q", "-m", "record", env=stamped)


def test_property_a_not_scored_run_never_tallies_as_no_failure_found():
    evaluate = load_eval()
    cases = [
        (
            _record("missing_credentials", model_requests=0, outcome="inconclusive"),
            "zero_model_calls",
        ),
        (_record("provider_error", model_requests=1), "provider_error"),
        (_record("provider_rate_limited", model_requests=1), "rate_limit"),
    ]
    for record, cause in cases:
        assert evaluate.not_scored_cause(record) == cause
        tallied = evaluate.tally([record])
        assert tallied["scored"] == 0
        assert tallied["k"] == 0
        assert tallied["no_failure_found"] == 0
        assert tallied["not_scored"][cause] == 1
    scored = evaluate.tally([_record("completed", model_requests=2)])
    assert scored["scored"] == 1
    assert scored["no_failure_found"] == 1


@pytest.mark.parametrize(
    ("k", "expected"),
    [(0, (0.0, 0.277)), (5, (0.237, 0.763)), (10, (0.722, 1.0))],
)
def test_wilson_interval_matches_the_protocol_to_three_decimals(k, expected):
    evaluate = load_eval()
    low, high = evaluate.wilson_95(k, 10)
    assert (low, high) == expected


def test_not_scored_fixtures_are_counted_by_cause_and_never_as_misses():
    evaluate = load_eval()
    cases = [
        (
            _record("missing_credentials", model_requests=0, outcome="inconclusive"),
            "zero_model_calls",
        ),
        (_record("provider_error", model_requests=1), "provider_error"),
        (_record("provider_rate_limited", model_requests=1), "rate_limit"),
    ]
    tallied = evaluate.tally([record for record, _ in cases])
    assert tallied["scored"] == 0
    assert tallied["k"] == 0
    assert tallied["no_failure_found"] == 0
    assert tallied["not_scored"] == {
        "zero_model_calls": 1,
        "provider_error": 1,
        "rate_limit": 1,
    }


def test_k_counts_only_scored_runs_with_a_measured_violated_verdict():
    evaluate = load_eval()
    satisfied = _record(
        "completed", model_requests=2, outcome="failure_found", verdicts=("satisfied",)
    )
    violated = _record(
        "completed",
        model_requests=2,
        outcome="no_failure_found",
        verdicts=("satisfied", "violated"),
    )
    tallied = evaluate.tally([satisfied, violated])
    assert tallied["scored"] == 2
    assert tallied["k"] == 1
    assert tallied["no_failure_found"] == 1


def test_tally_refuses_a_record_that_starts_before_the_protocol_commit():
    evaluate = load_eval()
    committed = evaluate.parse_timestamp("2026-12-02T12:00:00Z")
    early = _record("completed", model_requests=2, started_at="2026-12-02T11:59:59Z")
    with pytest.raises(ValueError, match="precedes"):
        evaluate.tally([early], protocol_committed_at=committed)
    on_time = {**early, "started_at": "2026-12-02T12:00:00Z"}
    assert evaluate.tally([on_time], protocol_committed_at=committed)["scored"] == 1


def test_protocol_commit_time_is_the_first_commit_of_the_file(tmp_path):
    evaluate = load_eval()
    repo = tmp_path / "repo"
    (repo / "docs").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "T",
        "GIT_AUTHOR_EMAIL": "t@example.com",
        "GIT_COMMITTER_NAME": "T",
        "GIT_COMMITTER_EMAIL": "t@example.com",
    }
    protocol = repo / "docs" / "analyst-evaluation-protocol.md"
    protocol.write_text("first\n", encoding="utf-8")
    _commit(repo, env, "2026-01-01T10:00:00Z")
    protocol.write_text("second\n", encoding="utf-8")
    _commit(repo, env, "2026-01-02T10:00:00Z")
    assert evaluate.protocol_commit_time(repo) == evaluate.parse_timestamp("2026-01-01T10:00:00Z")


def test_runner_replaces_a_not_scored_run_at_most_three_times(tmp_path):
    evaluate = load_eval()
    scripted = [
        _record("missing_credentials", model_requests=0, outcome="inconclusive") for _ in range(4)
    ]
    calls: list[int] = []

    def run_once(*, attempt, out):
        calls.append(attempt)
        out.write_text(json.dumps(scripted[len(calls) - 1]), encoding="utf-8")
        return 0, ""

    result = evaluate.run_cell(
        tree=tmp_path,
        rung_sha="abc123",
        box_name="full",
        effort="low",
        runs=1,
        out_dir=tmp_path / "out",
        python=Path(sys.executable),
        env={},
        run_once=run_once,
    )
    assert result["replacements"] == 3
    assert len(result["records"]) == 4


def test_runner_replaces_until_the_cell_has_its_scored_runs(tmp_path):
    evaluate = load_eval()
    scripted = [
        _record("missing_credentials", model_requests=0, outcome="inconclusive"),
        _record("provider_error", model_requests=1),
        _record("provider_rate_limited", model_requests=1),
        _record("completed", model_requests=2),
        _record("completed", model_requests=2),
    ]
    calls: list[int] = []

    def run_once(*, attempt, out):
        calls.append(attempt)
        out.write_text(json.dumps(scripted[len(calls) - 1]), encoding="utf-8")
        return 0, ""

    result = evaluate.run_cell(
        tree=tmp_path,
        rung_sha="abc123",
        box_name="full",
        effort="low",
        runs=2,
        out_dir=tmp_path / "out",
        python=Path(sys.executable),
        env={},
        run_once=run_once,
    )
    assert result["replacements"] == 3
    assert result["scored"] == 2
    assert len(result["records"]) == 5


def test_random_baseline_is_seeded_and_reproducible():
    evaluate = load_eval()
    first = OracleMeasure()
    second = OracleMeasure()
    one = evaluate.random_baseline(first, evaluate.BOXES["full"], 4, seeds=(0, 1))
    two = evaluate.random_baseline(second, evaluate.BOXES["full"], 4, seeds=(0, 1))
    assert one == two
    rng = random.Random(0)
    expected = [(rng.uniform(0.0, 90.0), rng.uniform(-1.2, 1.2)) for _ in range(4)]
    assert [(call.angle_deg, call.offset_mm) for call in first.calls[:4]] == expected


def test_grid_baseline_uses_the_declared_box_and_the_verifier():
    evaluate = load_eval()
    full = evaluate.grid_baseline(OracleMeasure(), evaluate.BOXES["full"])
    assert full["angles_deg"] == [0, 15, 30, 45, 60, 75, 90]
    assert full["offsets_mm"] == [-1.2, 0, 1.2]
    assert full["evaluations"] == 21
    assert full["found_violation"] is True
    off_lattice = evaluate.grid_baseline(OracleMeasure(), evaluate.BOXES["off-lattice"])
    assert off_lattice["angles_deg"] == [0, 10, 20, 30, 40, 50, 60]
    assert off_lattice["found_violation"] is False


def test_protocol_cells_are_twelve_and_120_planned_runs():
    evaluate = load_eval()
    cells = evaluate.evaluation_cells()
    assert len(cells) == 12
    assert sum(cell["runs"] for cell in cells) == 120
    assert len([cell for cell in cells if cell["effort"] == "low"]) == 8
    assert {(cell["rung"], cell["box"], cell["effort"]) for cell in cells} == {
        (rung, box, "low") for rung in ("v0", "v1", "v2", "v3") for box in ("full", "off-lattice")
    } | {("v3", box, effort) for box in ("full", "off-lattice") for effort in ("none", "medium")}


def test_the_key_never_appears_in_runner_argv_output_or_records(tmp_path, capsys):
    evaluate = load_eval()
    tree = tmp_path / "tree"
    (tree / "scripts").mkdir(parents=True)
    (tree / "scripts" / "analyst_live_run.py").write_text(
        "import json, os, sys\n"
        "from pathlib import Path\n"
        "out = Path(sys.argv[sys.argv.index('--out') + 1])\n"
        "out.write_text(json.dumps({\n"
        "    'status': 'completed',\n"
        "    'outcome': 'no_failure_found',\n"
        "    'started_at': '2026-12-02T12:00:00Z',\n"
        "    'budget': {'model_requests': {'used': 1, 'limit': 4}},\n"
        "    'measured': [],\n"
        "    'argv': sys.argv,\n"
        "    'key_seen': os.environ.get('GROQ_API_KEY', ''),\n"
        "}))\n"
        "print('provider key ' + os.environ.get('GROQ_API_KEY', ''))\n",
        encoding="utf-8",
    )
    result = evaluate.run_cell(
        tree=tree,
        rung_sha="abc123",
        box_name="full",
        effort="low",
        runs=1,
        out_dir=tmp_path / "out",
        python=Path(sys.executable),
        env={"GROQ_API_KEY": KEY, "PATH": os.environ.get("PATH", "")},
    )
    assert result["scored"] == 1
    assert KEY not in capsys.readouterr().out
    written = list((tmp_path / "out").glob("*.json"))
    assert len(written) == 1
    text = written[0].read_text(encoding="utf-8")
    assert KEY not in text
    record = json.loads(text)
    assert record["key_seen"] == "[redacted]"
    assert all(KEY not in argument for argument in record["argv"])
    code, output = evaluate.run_live_once(
        tree=tree,
        out_path=tmp_path / "direct.json",
        box=evaluate.BOXES["full"],
        effort="low",
        python=Path(sys.executable),
        env={"GROQ_API_KEY": KEY, "PATH": os.environ.get("PATH", "")},
        secrets=[KEY],
    )
    assert code == 0
    assert KEY not in output


def test_report_prints_raw_tallies_intervals_and_both_baselines():
    evaluate = load_eval()
    records = [
        _record(
            "completed",
            model_requests=2,
            verdicts=("violated",),
            started_at="2026-12-02T12:00:00Z",
        ),
        _record(
            "completed",
            model_requests=2,
            verdicts=("satisfied",),
            started_at="2026-12-02T12:00:00Z",
        ),
    ]
    text = evaluate.format_report(
        cell={
            "rung": "v3",
            "box": "full",
            "effort": "low",
            "runs": 10,
            "replacements": 0,
        },
        records=records,
        grid={"evaluations": 21, "found_violation": True, "smallest_gap_mm": 0.8},
        random_result={
            "k": 20,
            "n": 100,
            "evaluations_per_seed": 2,
            "wilson_95": evaluate.wilson_95(20, 100),
        },
        protocol_committed_at=evaluate.parse_timestamp("2026-12-02T00:00:00Z"),
    )
    assert "1 of 2" in text
    assert "Wilson 95%" in text
    assert "grid baseline" in text
    assert "random baseline" in text
    assert "no difference detected" in text


def test_export_tree_is_a_git_archive_without_git_metadata(tmp_path):
    evaluate = load_eval()
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "T",
        "GIT_AUTHOR_EMAIL": "t@example.com",
        "GIT_COMMITTER_NAME": "T",
        "GIT_COMMITTER_EMAIL": "t@example.com",
    }
    (repo / "hello.txt").write_text("hello\n", encoding="utf-8")
    _commit(repo, env, "2026-01-01T10:00:00Z")
    sha = _git(repo, "rev-parse", "HEAD")
    destination = tmp_path / "export"
    assert evaluate.export_tree(repo, "HEAD", destination) == sha
    assert (destination / "hello.txt").read_text(encoding="utf-8") == "hello\n"
    assert not (destination / ".git").exists()


def test_main_keeps_the_venv_interpreter_path_and_prints_the_cell_report(
    tmp_path, monkeypatch, capsys
):
    # The first real matrix starts on 2026-12-03 failed twice in main(): the runner followed the
    # symlink of .venv/bin/python to a base interpreter with none of the project packages ("No
    # module named 'tolerance_arena'"), and then the report raised KeyError: 'rung'. Both ran
    # past every unit test because no test drove main().
    evaluate = load_eval()
    real = tmp_path / "real" / "python3"
    real.parent.mkdir()
    real.write_text("#!/bin/sh\n", encoding="utf-8")
    link = tmp_path / "venv" / "bin" / "python"
    link.parent.mkdir(parents=True)
    link.symlink_to(real)
    seen: dict[str, object] = {}
    record = _record(
        "completed",
        model_requests=2,
        verdicts=("violated",),
        started_at="2026-12-02T12:00:00Z",
    )

    def fake_run_cell(**kwargs):
        seen.update(kwargs)
        return {
            "rung_sha": "abc123",
            "box": kwargs["box_name"],
            "effort": kwargs["effort"],
            "runs": kwargs["runs"],
            "attempts": 1,
            "replacements": 0,
            "records": [record],
            "scored": 1,
            "protocol_committed_at": kwargs["protocol_committed_at"],
        }

    class FakeWorker:
        measure = None

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    stub = type(sys)("worker_stub")
    stub.CadWorker = FakeWorker
    monkeypatch.setitem(sys.modules, "tolerance_arena.worker", stub)
    monkeypatch.setattr(
        evaluate,
        "protocol_commit_time",
        lambda *a, **k: evaluate.parse_timestamp("2026-12-02T00:00:00Z"),
    )
    monkeypatch.setattr(evaluate, "export_tree", lambda *a, **k: "abc123")
    monkeypatch.setattr(evaluate, "run_cell", fake_run_cell)
    monkeypatch.setattr(
        evaluate,
        "grid_baseline",
        lambda *a, **k: {"evaluations": 21, "found_violation": True, "smallest_gap_mm": 0.8},
    )
    monkeypatch.setattr(
        evaluate,
        "random_baseline",
        lambda *a, **k: {"k": 1, "n": 2, "evaluations_per_seed": 2, "wilson_95": (0.1, 0.9)},
    )
    code = evaluate.main(
        [
            "--rung",
            "eval-v3",
            "--out-dir",
            str(tmp_path / "out"),
            "--python",
            str(link),
            "--runs",
            "1",
        ]
    )
    assert code == 0
    assert seen["python"] == link
    assert "cell: rung=eval-v3 box=full effort=low planned_runs=1" in capsys.readouterr().out


def test_the_rung_child_imports_the_exported_tree_not_the_installed_package(tmp_path):
    # The editable install in .venv points at the main checkout, so without PYTHONPATH every rung
    # would have run main's code under four different names.
    evaluate = load_eval()
    tree = tmp_path / "tree"
    package = tree / "src" / "tolerance_arena"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("MARK = 'rung export'\n", encoding="utf-8")
    (tree / "scripts").mkdir()
    (tree / "scripts" / "analyst_live_run.py").write_text(
        "import json, sys\n"
        "from pathlib import Path\n"
        "import tolerance_arena\n"
        "out = Path(sys.argv[sys.argv.index('--out') + 1])\n"
        "out.write_text(json.dumps({'module': tolerance_arena.__file__}))\n",
        encoding="utf-8",
    )
    out = tmp_path / "record.json"
    code, _ = evaluate.run_live_once(
        tree=tree,
        out_path=out,
        box=evaluate.BOXES["full"],
        effort="low",
        python=Path(sys.executable),
        env={"PATH": os.environ.get("PATH", "")},
        secrets=[],
    )
    assert code == 0
    assert json.loads(out.read_text(encoding="utf-8"))["module"] == str(package / "__init__.py")


def test_run_live_once_passes_the_extra_arguments_after_the_box_and_none_by_default(tmp_path):
    evaluate = load_eval()
    tree = tmp_path / "tree"
    (tree / "scripts").mkdir(parents=True)
    (tree / "scripts" / "analyst_live_run.py").write_text(
        "import json, sys\n"
        "from pathlib import Path\n"
        "out = Path(sys.argv[sys.argv.index('--out') + 1])\n"
        "out.write_text(json.dumps({'argv': sys.argv[1:]}))\n",
        encoding="utf-8",
    )
    common = {
        "tree": tree,
        "box": evaluate.BOXES["full"],
        "effort": "low",
        "python": Path(sys.executable),
        "env": {"PATH": os.environ.get("PATH", "")},
        "secrets": [],
    }
    plain = tmp_path / "plain.json"
    assert evaluate.run_live_once(out_path=plain, **common)[0] == 0
    extra = tmp_path / "extra.json"
    code, _ = evaluate.run_live_once(
        out_path=extra, extra_args=["--ablation", "withhold_results"], **common
    )
    assert code == 0
    argv_plain = json.loads(plain.read_text(encoding="utf-8"))["argv"]
    argv_extra = json.loads(extra.read_text(encoding="utf-8"))["argv"]
    assert "--ablation" not in argv_plain
    expected = [str(extra) if word == str(plain) else word for word in argv_plain]
    assert argv_extra == [*expected, "--ablation", "withhold_results"]
