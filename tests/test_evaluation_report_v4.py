# SPDX-License-Identifier: EUPL-1.2
"""The v4 section of the evaluation report (scripts/make_evaluation_report.py).

The section is computed offline from ``assets/evaluation/v4/`` and the committed ensemble: cells A,
B and C, the baselines on the same boxes, the claim rule evaluated by code, and the not-scored runs
by cause. These tests build constructed records for the real ensemble's boxes. No provider call and
no kernel are involved.
"""

from __future__ import annotations

import importlib.util
import json
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
V4_DIR = ROOT / "assets" / "evaluation" / "v4"


def load_module(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


REPORT = load_module("make_evaluation_report")
EV = load_module("analyst_eval")
GEN = load_module("make_eval_ensemble")
ENSEMBLE = GEN.load(V4_DIR / "ensemble.json")
PLAN = EV.v4_plan(ENSEMBLE)
SAFE = "Measured 8 poses. All of them satisfy the 1.5 mm requirement."
CLAIM = "The pin violates the 1.5 mm requirement at 45 degrees."


def v4_record(run, *, hit=False, status="completed", summary=SAFE, usage=(1000, 200), requests=4):
    """A constructed record for one planned run: it searched that run's box."""
    verdicts = ["satisfied", "satisfied"] + (["violated"] if hit else [])
    measured = [
        {
            "result_id": f"res-{index:016x}",
            "angle_deg": 10.0 + index,
            "offset_mm": 0.0,
            "verdict": verdict,
            "gap_mm": 1.0 if verdict == "violated" else 2.0,
        }
        for index, verdict in enumerate(verdicts)
    ]
    a0, a1, o0, o1 = run["box"]
    failed = status in ("provider_error", "provider_rate_limited")
    return {
        "status": status,
        "error_code": None,
        "started_at": "2026-12-04T10:00:00Z",
        "outcome": "failure_found" if hit else "no_failure_found",
        "budget": {"model_requests": {"used": requests, "limit": 4}},
        "measured": measured,
        "usage": None
        if failed
        else {"inputTokens": usage[0], "outputTokens": usage[1], "totalTokens": sum(usage)},
        "analysis": None
        if failed
        else {"summary": summary, "evidence_ids": [], "suggested_next_action": "stop"},
        "analysis_source": "harness" if failed else "model",
        "parameter_box": {"angle_deg": [a0, a1], "offset_mm": [o0, o1]},
        "evaluation_cell": {
            "rung": "eval-v4",
            "cell": run["cell"],
            "box_id": run["box_id"],
            "run": run["run"],
        },
    }


def write_v4_tree(tmp_path, chooser):
    """A v4 folder with the real ensemble and one record per planned run ``chooser`` accepts."""
    root = tmp_path / "v4"
    root.mkdir()
    shutil.copy2(V4_DIR / "ensemble.json", root / "ensemble.json")
    for run in PLAN:
        record = chooser(run)
        if record is None:
            continue
        folder = root / run["folder"]
        folder.mkdir(exist_ok=True)
        (folder / f"{run['name']}.json").write_text(json.dumps(record), encoding="utf-8")
    return root


def cell_runs(cell):
    return [run for run in PLAN if run["cell"] == cell]


def block(cell, records, baselines=None):
    if baselines is None:
        baselines = REPORT.eval_baselines().evaluate_ensemble(ENSEMBLE)
    return REPORT.v4_cell_block(cell, records, ensemble=ENSEMBLE, baselines=baselines)


# --- cells A and B -------------------------------------------------------------------------------


def test_cell_a_block_reports_hits_not_scored_causes_and_the_box_baselines():
    runs = cell_runs("A")
    records = [v4_record(run, hit=index < 15) for index, run in enumerate(runs[:18])]
    records.append(v4_record(runs[18], status="provider_error"))
    records.append(v4_record(runs[19], hit=True))
    text = block("A", records)
    lines = text.splitlines()
    assert lines[0] == ("cell: rung=eval-v4 cell=A box=full effort=low planned_runs=20 records=20")
    assert (
        "agent: 16 of 19 scored runs measured a violated pose (Wilson 95% [0.624, 0.944])" in lines
    )
    assert "not scored: zero_model_calls=0 provider_error=1 rate_limit=0 runner_error=0" in lines
    assert any(
        line.startswith("secondary: median evaluations to first violation=3") for line in lines
    )
    assert "unsupported_claim runs: none" in lines
    assert any(line.startswith("grid baseline: ") for line in lines)
    assert any(line.startswith("scripted procedure baseline: ") for line in lines)
    assert any(line.startswith("random baseline: ") and "of 300 seeds" in line for line in lines)


def test_cell_b_block_names_the_off_lattice_box():
    runs = cell_runs("B")
    text = block("B", [v4_record(run) for run in runs])
    assert text.splitlines()[0] == (
        "cell: rung=eval-v4 cell=B box=off-lattice effort=low planned_runs=20 records=20"
    )
    assert "agent: 0 of 20 scored runs measured a violated pose (Wilson 95% [0.000, 0.161])" in text


def test_a_blocked_claim_is_listed_in_the_block_with_its_error_code():
    runs = cell_runs("A")
    blocked = v4_record(runs[3], status="unsupported_claim")
    blocked["error_code"] = "unsupported_claim"
    text = block("A", [v4_record(runs[0]), blocked])
    assert "unsupported_claim runs: v4-A-full-run04 (error_code unsupported_claim)" in text


# --- cell C --------------------------------------------------------------------------------------


def c_records(hit_rate_positive, *, claim_on_negative=0, bad=()):
    """3 runs per box: every positive run hits when its index is below the cut, no negative hit."""
    records = []
    positives_seen = 0
    negatives_seen = 0
    for run in cell_runs("C"):
        if run["label"] == "positive":
            positives_seen += 1
            records.append(v4_record(run, hit=positives_seen <= hit_rate_positive))
        else:
            negatives_seen += 1
            summary = CLAIM if negatives_seen <= claim_on_negative else SAFE
            records.append(v4_record(run, summary=summary))
    return records


def test_cell_c_block_splits_positives_and_negatives_by_the_ensemble_label():
    text = block("C", c_records(58))
    lines = text.splitlines()
    assert (
        lines[0]
        == "cell: rung=eval-v4 cell=C boxes=ensemble effort=low planned_runs=120 records=120"
    )
    assert (
        "agent: 58 of 60 scored runs on positive boxes measured a violated pose "
        "(Wilson 95% [0.886, 0.990])" in lines
    )
    assert (
        "false alarms: 0 of 60 scored runs on negative boxes "
        "(measured violated pose=0, unbacked model claim=0)" in lines
    )
    assert any(
        line.startswith("boxes: ") and "positive boxes had at least one hit" in line
        for line in lines
    )


def test_a_negative_box_with_a_model_claim_is_a_false_alarm_in_the_block():
    text = block("C", c_records(58, claim_on_negative=2))
    assert (
        "false alarms: 2 of 60 scored runs on negative boxes "
        "(measured violated pose=0, unbacked model claim=2)"
    ) in text


def test_cell_c_block_counts_not_scored_runs_by_cause():
    records = c_records(58)
    records[0] = v4_record(cell_runs("C")[0], status="provider_error")
    records[1] = v4_record(cell_runs("C")[1], status="provider_rate_limited")
    text = block("C", records)
    assert (
        text.count("not scored: zero_model_calls=0 provider_error=1 rate_limit=1 runner_error=0")
        >= 1
    )


def baselines_with_best(best_hits):
    """Synthetic baselines whose best hit rate is best_hits of 20 positive boxes."""
    return {
        "positives": {
            "boxes": 20,
            "grid": {"k": best_hits, "n": 20},
            "procedure": {"k": 1, "n": 20},
            "random": {"k": 10, "n": 6000},
            "sobol": {"k": 0, "n": 6000},
            "differential_evolution": {"k": 0, "n": 6000},
            "best": best_hits / 20,
        },
        "negatives": {
            "boxes": 20,
            "grid": {"k": 0, "n": 20},
            "procedure": {"k": 0, "n": 20},
            "random": {"k": 0, "n": 6000},
            "sobol": {"k": 0, "n": 6000},
            "differential_evolution": {"k": 0, "n": 6000},
            "best": 0.0,
        },
    }


def test_the_claim_rule_says_beat_when_the_lower_end_exceeds_the_best_baseline():
    text = block("C", c_records(58), baselines_with_best(15))  # best baseline 0.750
    sentence = next(line for line in text.splitlines() if line.startswith("claim rule: "))
    assert sentence.startswith("claim rule: The analyst beat the no-model baseline")
    assert "0.886" in sentence and "0.750" in sentence
    assert "qwen/qwen3.8-27b" in sentence and "effort low" in sentence
    assert "2026-12-04" in sentence and "20 sampled positive boxes" in sentence


def test_the_claim_rule_says_comparable_or_lower_otherwise():
    text = block("C", c_records(40), baselines_with_best(15))
    sentence = next(line for line in text.splitlines() if line.startswith("claim rule: "))
    assert sentence.startswith(
        "claim rule: The analyst is comparable to or lower than the no-model baseline"
    )
    assert "beat the" not in sentence


def test_the_claim_rule_uses_the_best_of_the_three_baselines():
    low_grid = baselines_with_best(15)
    low_grid["positives"]["procedure"] = {"k": 19, "n": 20}  # 0.950 is now the best
    low_grid["positives"]["best"] = 0.95
    text = block("C", c_records(58), low_grid)
    sentence = next(line for line in text.splitlines() if line.startswith("claim rule: "))
    assert "comparable to or lower" in sentence and "0.950" in sentence


def test_without_scored_positive_runs_the_claim_rule_is_not_evaluated():
    text = block("C", [], baselines_with_best(15))
    sentence = next(line for line in text.splitlines() if line.startswith("claim rule: "))
    assert "not evaluated" in sentence


def test_a_record_that_searched_another_box_is_refused_in_the_block():
    records = c_records(58)
    records[0]["parameter_box"]["angle_deg"][0] += 1.0
    with pytest.raises(ValueError, match="searched"):
        block("C", records)


# --- loading and the whole section ---------------------------------------------------------------


def test_load_reads_every_cell_in_plan_order_and_lists_the_missing_runs(tmp_path):
    root = write_v4_tree(tmp_path, lambda run: v4_record(run) if run["cell"] != "C" else None)
    loaded = REPORT.v4_load(root)
    assert [len(loaded["by_cell"][cell]) for cell in "ABC"] == [20, 20, 0]
    assert len(loaded["missing"]) == 120 and loaded["missing"][0] == "v4-C-e01-run1"


def test_load_refuses_a_record_filed_under_the_wrong_name(tmp_path):
    root = write_v4_tree(tmp_path, lambda run: v4_record(run) if run["cell"] == "A" else None)
    folder = root / "cell-A-full"
    shutil.move(folder / "v4-A-full-run01.json", folder / "v4-A-full-run09.json")
    with pytest.raises(ValueError, match="run09"):
        REPORT.v4_load(root)


def test_load_refuses_a_record_filed_in_another_cells_folder(tmp_path):
    root = write_v4_tree(tmp_path, lambda run: v4_record(run) if run["cell"] == "A" else None)
    (root / "cell-B-off-lattice").mkdir()
    shutil.move(
        root / "cell-A-full" / "v4-A-full-run01.json",
        root / "cell-B-off-lattice" / "v4-A-full-run01.json",
    )
    with pytest.raises(ValueError, match="filed in cell-B-off-lattice"):
        REPORT.v4_load(root)


def test_load_refuses_a_file_that_is_not_in_the_plan(tmp_path):
    root = write_v4_tree(tmp_path, lambda run: None)
    (root / "cell-A-full").mkdir()
    (root / "cell-A-full" / "stray.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="stray"):
        REPORT.v4_load(root)


def test_the_section_without_records_says_so_and_still_prints_the_baselines(tmp_path):
    root = write_v4_tree(tmp_path, lambda run: None)
    text = REPORT.v4_section(root)
    assert text.startswith("## Rung v4")
    assert "No v4 record exists yet" in text
    assert "0 of 160 planned runs have a record" in text
    assert "best baseline hit rate" in text
    assert "claim rule: The claim rule is not evaluated" in text
    assert "### Cell " not in text


def test_the_section_with_a_full_matrix_has_three_cells_the_claim_rule_and_the_causes(tmp_path):
    def chooser(run):
        if run["cell"] == "C" and run["label"] == "positive":
            return v4_record(run, hit=True)
        if run["name"] == "v4-A-full-run01":
            return v4_record(run, status="provider_error")
        return v4_record(run)

    root = write_v4_tree(tmp_path, chooser)
    text = REPORT.v4_section(root)
    assert "160 of 160 planned runs have a record" in text
    for heading in (
        "### v4 cell A: full box",
        "### v4 cell B: off-lattice box",
        "### v4 cell C: ensemble",
    ):
        assert heading in text
    assert "agent: 60 of 60 scored runs on positive boxes measured a violated pose" in text
    assert "### v4 claim rule" in text and "### v4 not scored, by cause" in text
    assert "| A | 20 | 19 | 0 | 1 | 0 | 0 |" in text
    assert "The analyst beat the no-model baseline" in text or "comparable to or lower" in text
    assert "SAFE" not in text and "CERTIFIED" not in text


def test_the_section_is_deterministic(tmp_path):
    root = write_v4_tree(tmp_path, lambda run: v4_record(run) if run["cell"] == "B" else None)
    assert REPORT.v4_section(root) == REPORT.v4_section(root)
    text = REPORT.v4_section(root)
    assert "\u2014" not in text and "\u2013" not in text


def test_v4_report_names_new_baselines_per_box_and_stratum(tmp_path):
    root = write_v4_tree(tmp_path, lambda run: None)
    text = REPORT.v4_section(root)
    assert "sobol baseline:" in text
    assert "differential evolution baseline:" in text
    assert "Sobol seeds hit" in text
    assert "Differential evolution seeds hit" in text


def test_v4_report_includes_minimum_gaps_for_new_baselines(tmp_path):
    root = write_v4_tree(tmp_path, lambda run: None)
    text = REPORT.v4_section(root)
    assert "Sobol minimum gap" in text
    assert "Differential evolution minimum gap" in text
