# SPDX-License-Identifier: EUPL-1.2
"""The dry run of the v7 replicate end to end, on two boxes of each stratum, with no model.

``--campaign replicate --dry-run`` runs the same child as the dry run of rung v7: the live script
called in the same process with ``--hybrid --stub-model``, the stub model of 8 fixed poses, a search
of 16 more poses through the gateway and an oracle-backed stand-in for the kernel. The tests follow
the records through the checker, the log blocks and the refusals of the replicate report. Needs the
optional agent runtime.
"""

from __future__ import annotations

import json

import pytest
import test_run_analyst_matrix_v7_dry_run as base

pytestmark = pytest.mark.agents

RUNNER = base.RUNNER
V7 = base.V7
ROOT = base.ROOT
KEY = base.KEY
REPLICATE = RUNNER.REP.campaign("replicate")


@pytest.fixture(autouse=True)
def fast_ensemble_loader(monkeypatch):
    def read(path):
        return json.loads(base.Path(path).read_text(encoding="utf-8"))

    monkeypatch.setattr(RUNNER.GEN, "load", read)


def dry_main(out_root, *extra, environ=None):
    argv = [
        "--campaign",
        "replicate",
        "--dry-run",
        "--smoke-boxes",
        "2",
        "--repo",
        str(ROOT),
        "--out-root",
        str(out_root),
        "--n1",
        str(base.N1_PATH),
        "--e1",
        str(base.E1_PATH),
        *extra,
    ]
    child = base.InProcessChild()
    code = RUNNER.main(argv, environ=environ if environ is not None else {}, run_once=child)
    return code, child


def test_a_dry_replicate_run_on_two_boxes_of_each_stratum_runs_the_whole_pipeline_offline(
    tmp_path, capsys
):
    out_root = tmp_path / "v7" / "h-rep-dry"
    code, child = dry_main(out_root, environ={"GROQ_API_KEY": KEY})
    assert code == 0
    printed = capsys.readouterr()
    assert KEY not in printed.out + printed.err
    assert len(child.runs) == 6
    for name in child.runs:
        record = json.loads((out_root / f"{name}.json").read_text(encoding="utf-8"))
        assert record["dry_run"] is True and record["status"] == "hybrid_completed", name
        assert record["evaluation_cell"]["campaign"] == "replicate", name
        assert record["evaluation_cell"]["rung"] == "eval-v7", name
        assert V7.view_problems(record) == [], name
        assert KEY not in json.dumps(record)
    log = (out_root / "matrix-0.log").read_text(encoding="utf-8")
    for stratum in V7.STRATA:
        assert f"== v7 replicate H {stratum} summary (worker 0 of 1) ==" in log
    assert "OK: 6 runs of worker 0 have a record" in log


def test_the_report_refuses_the_records_of_a_dry_replicate_run(tmp_path):
    report = base.REPORT
    out_root = tmp_path / "v7" / "h-rep-dry"
    assert dry_main(out_root)[0] == 0
    with pytest.raises(ValueError, match="dry run"):
        report.load_h(base.ENSEMBLES, out_root, label="dry", campaign=REPLICATE)


def test_a_dry_replicate_run_resumes_and_runs_nothing_twice(tmp_path):
    out_root = tmp_path / "v7" / "h-rep-dry"
    assert dry_main(out_root, "--max-runs", "2")[0] == 0
    code, child = dry_main(out_root)
    assert code == 0 and len(child.runs) == 4
    assert len(list(out_root.glob("v7-*.json"))) == 6


def test_the_dry_run_of_the_v7_campaign_refuses_the_dry_folder_of_the_replicate(tmp_path, capsys):
    out_root = tmp_path / "v7" / "h-rep-dry"
    assert dry_main(out_root)[0] == 0
    v7_dry = tmp_path / "v7" / "h-dry"
    v7_dry.mkdir(parents=True)
    first = sorted(out_root.glob("v7-*.json"))[0]
    (v7_dry / first.name).write_bytes(first.read_bytes())
    child = base.InProcessChild()
    code = RUNNER.main(
        [
            "--dry-run",
            "--repo",
            str(ROOT),
            "--out-root",
            str(v7_dry),
            "--n1",
            str(base.N1_PATH),
            "--e1",
            str(base.E1_PATH),
        ],
        environ={},
        run_once=child,
    )
    assert code == 2 and child.runs == []
    assert "campaign entry 'replicate'" in capsys.readouterr().err
