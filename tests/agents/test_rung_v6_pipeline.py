# SPDX-License-Identifier: EUPL-1.2
"""Rung v6 end to end with a scripted model: runner, child process, live script, gateway, report.

The runner exports the tag ``eval-v6`` of a scratch repository that holds the package source, and
runs the real ``scripts/analyst_live_run.py`` of that tree in a child process for each planned run.
The interpreter is a shim that hands the live script a fake CAD worker (the analytic oracle) and a
scripted Groq on the wire, so no provider, no socket and no kernel is involved. The test then loads
the stored records with the report, which refuses a record whose trace contradicts its arm. Needs
the optional agent runtime.
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
KEY = "gsk-v6-pipeline-not-a-key"
HEADING = "## Amendment 2026-12-03: rung v6"


def load_module(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


RUNNER = load_module("run_analyst_matrix_v6")
REPORT = load_module("make_evaluation_report_v6")
V6 = load_module("analyst_eval_v6")
ENSEMBLE_PATH = ROOT / "assets" / "evaluation" / "v6" / "ensemble.json"

SHIM = """#!{python}
import importlib.util
import os
import sys

tree = os.getcwd()
sys.path[:0] = [
    os.path.join(tree, "src"),
    os.path.join(tree, "tests"),
    os.path.join(tree, "tests", "agents"),
]
os.environ.setdefault("TOLERANCE_ARENA_MODEL_ID", "qwen/qwen3.8-27b")
from agent_helpers import OracleMeasure
from wire import Wire, tool_call_response

from tolerance_arena.agents.gateway import result_id
from tolerance_arena.verify import Scenario

spec = importlib.util.spec_from_file_location(
    "live", os.path.join(tree, "scripts", "analyst_live_run.py")
)
live = importlib.util.module_from_spec(spec)
spec.loader.exec_module(live)
argv = sys.argv[2:]
a0, a1 = (float(v) for v in argv[argv.index("--angle-range") + 1 :][:2])
o0, o1 = (float(v) for v in argv[argv.index("--offset-range") + 1 :][:2])
poses = [(a, o) for a in (a0, a1) for o in (o0, o1)] + [((a0 + a1) / 2, (o0 + o1) / 2)]
scenarios = [{{"angle_deg": a, "offset_mm": str(o)}} for a, o in poses]
first = result_id(Scenario(angle_deg=poses[0][0], offset_mm=poses[0][1]))
wire = Wire(
    [
        tool_call_response("evaluate_scenarios", {{"scenarios": scenarios}}, "call_1"),
        tool_call_response(
            "FailureAnalysis",
            {{
                "summary": "Measured 5 poses: the four corners and the center of the declared box.",
                "evidence_ids": [first],
                "suggested_next_action": "inspect_finding",
            }},
            "call_2",
        ),
    ]
)


class Worker:
    def __enter__(self):
        self.measure = OracleMeasure()
        return self

    def __exit__(self, *exc):
        return False


sys.exit(live.main(argv, worker_factory=Worker, transport=wire.transport()))
"""


def git(repo, *args, env):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, env=env)


def make_scratch_repo(tmp_path):
    """A repository with the package source at two commits: tag ``eval-v5``, then ``eval-v6``."""
    repo = tmp_path / "repo"
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
    shutil.copytree(ROOT / "src", repo / "src", ignore=ignore)
    (repo / "tests" / "agents").mkdir(parents=True)
    shutil.copy(ROOT / "tests" / "agent_helpers.py", repo / "tests" / "agent_helpers.py")
    shutil.copy(ROOT / "tests" / "agents" / "wire.py", repo / "tests" / "agents" / "wire.py")
    (repo / "scripts").mkdir()
    shutil.copy(ROOT / "scripts" / "analyst_live_run.py", repo / "scripts" / "analyst_live_run.py")
    (repo / "docs").mkdir()
    (repo / "docs" / "analyst-evaluation-protocol.md").write_text(
        f"protocol\n\n{HEADING}\nregistered\n", encoding="utf-8"
    )
    (repo / "marker.txt").write_text("v5\n", encoding="utf-8")
    date = "2026-12-02T10:00:00Z"
    env = {
        **{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
        "GIT_AUTHOR_NAME": "T",
        "GIT_AUTHOR_EMAIL": "t@example.com",
        "GIT_COMMITTER_NAME": "T",
        "GIT_COMMITTER_EMAIL": "t@example.com",
        "GIT_AUTHOR_DATE": date,
        "GIT_COMMITTER_DATE": date,
    }
    subprocess.run(["git", "init", "-q", str(repo)], check=True, env=env)
    git(repo, "add", ".", env=env)
    git(repo, "commit", "-q", "-m", "base", env=env)
    git(repo, "tag", "-a", "eval-v5", "-m", "base", env=env)
    (repo / "marker.txt").write_text("v6\n", encoding="utf-8")
    git(repo, "add", ".", env=env)
    git(repo, "commit", "-q", "-m", "switches", env=env)
    git(repo, "tag", "-a", "eval-v6", "-m", "candidate", env=env)
    return repo


def make_shim(tmp_path):
    shim = tmp_path / "shim-python"
    shim.write_text(SHIM.format(python=sys.executable), encoding="utf-8")
    shim.chmod(0o755)
    return shim


def tool_results(record):
    """The text of every tool result of an evaluation or an evidence read that the model got."""
    return [
        row["text"]
        for message in record["trace"]
        for row in message["content"]
        if row["kind"] == "tool_result" and row["text"].startswith(('{"results":', '{"evidence":'))
    ]


@pytest.fixture(scope="module")
def pipeline(tmp_path_factory):
    """Run two planned runs of each arm through the runner. The result is shared by the tests."""

    def read(path):
        return json.loads(Path(path).read_text(encoding="utf-8"))

    tmp_path = tmp_path_factory.mktemp("rung-v6-pipeline")
    repo = make_scratch_repo(tmp_path)
    shim = make_shim(tmp_path)
    environ = {
        **{k: v for k, v in os.environ.items() if k != "GROQ_API_KEY"},
        "GROQ_API_KEY": KEY,
        "TOLERANCE_ARENA_SPEND_LIMIT_USD": "5",
    }
    codes = {}
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(RUNNER.GEN, "load", read)
        patch.setattr(REPORT.GEN, "load", read)
        for arm in ("u", "k", "o"):
            codes[arm] = RUNNER.main(
                [
                    "--arm",
                    arm,
                    "--repo",
                    str(repo),
                    "--ensemble",
                    str(ENSEMBLE_PATH),
                    "--out-root",
                    str(tmp_path / "v6" / arm),
                    "--python",
                    str(shim),
                    "--max-runs",
                    "2",
                ],
                environ=environ,
            )
        yield tmp_path, repo, codes


def stored(tmp_path, arm):
    folder = tmp_path / "v6" / arm
    return [json.loads(path.read_text("utf-8")) for path in sorted(folder.glob("v6-*.json"))]


def test_every_arm_stores_two_completed_records_through_the_real_live_script(pipeline):
    tmp_path, _, codes = pipeline
    assert codes == {"u": 0, "k": 0, "o": 0}
    for arm, ablation in (("u", "none"), ("k", "omit_coverage"), ("o", "withhold_results")):
        records = stored(tmp_path, arm)
        assert len(records) == 2
        for record in records:
            assert record["status"] == "completed" and record["ablation"] == ablation
            assert record["evaluation_cell"]["ablation"] == ablation
            assert record["rung_sha"] and len(record["measured"]) == 5


def test_each_arm_shows_the_model_what_it_should_show_and_the_kernel_still_measures_everything(
    pipeline,
):
    tmp_path, _, _ = pipeline
    first = {arm: stored(tmp_path, arm)[0] for arm in "uko"}
    shown = {arm: tool_results(record) for arm, record in first.items()}
    assert '"coverage":' in shown["u"][0] and '"gap_mm":' in shown["u"][0]
    assert '"coverage"' not in shown["k"][0] and '"gap_mm":' in shown["k"][0]
    for leak in ('"gap_mm":', '"verdict":', '"coverage"', '"reason_codes":'):
        assert leak not in shown["o"][0]
    assert V6.WITHHELD_MARKER in shown["o"][0]
    for arm, record in first.items():
        assert all(row["gap_mm"] is not None for row in record["measured"]), arm
        assert V6.view_problems(arm.upper(), record) == []
    # the same poses were measured in every arm, so the stored gaps match
    gaps = {arm: [row["gap_mm"] for row in record["measured"]] for arm, record in first.items()}
    assert gaps["u"] == gaps["k"] == gaps["o"]


def test_a_record_of_one_arm_fails_the_view_check_of_another(pipeline):
    tmp_path, _, _ = pipeline
    record = stored(tmp_path, "k")[0]
    assert V6.view_problems("U", record) and V6.view_problems("O", record)


def test_the_stored_files_and_the_logs_never_hold_the_key(pipeline):
    tmp_path, _, _ = pipeline
    texts = [
        path.read_text("utf-8")
        for path in (tmp_path / "v6").rglob("*")
        if path.is_file() and path.suffix in (".json", ".jsonl", ".log")
    ]
    assert texts and all(KEY not in text for text in texts)


def test_the_report_loads_the_records_of_the_three_arms_and_prints_them(pipeline):
    tmp_path, repo, _ = pipeline
    out = tmp_path / "report.md"
    code = REPORT.main(
        [
            "--ensemble",
            str(ENSEMBLE_PATH),
            "--records-root",
            str(tmp_path / "v6"),
            "--out",
            str(out),
            "--repo",
            str(repo),
        ]
    )
    assert code == 0
    text = out.read_text(encoding="utf-8")
    assert "6 of 600 planned runs have a record." in text
    assert text.count("planned_runs=100 records=2") == 3
    assert "mean poses measured=5.00" in text
