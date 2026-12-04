# SPDX-License-Identifier: EUPL-1.2
"""The v5 report (scripts/make_evaluation_report_v5.py).

The report is computed offline from the records of the two sets and their ensembles. These tests
build constructed records for the planned runs of a generated ensemble. No provider call and no
kernel are involved.
"""

from __future__ import annotations

import ast
import copy
import importlib.util
import json
import os
import subprocess
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def load_module(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


REPORT = load_module("make_evaluation_report_v5")
V5 = load_module("analyst_eval_v5")
EV = load_module("analyst_eval")
GEN = load_module("make_eval_ensemble")

SAFE = "Measured 8 poses. All of them satisfy the 1.5 mm requirement."
CLAIM = "The pin violates the 1.5 mm requirement at 45 degrees."
SHA = {"S": "a" * 40, "U": "b" * 40}
# The generated ensemble stands in for the e1 file. Its needle twin carries a kind per box, which
# is all the report needs to name the strata; the report core does not re-check the oracle.
E1 = GEN.generate(20261205)
N1 = {
    **E1,
    "seed": 20261206,
    "boxes": [
        {**entry, "kind": "needle" if entry["label"] == "positive" else "near_miss"}
        for entry in E1["boxes"]
    ],
}
E1_PLAN = V5.v5_plan(E1, "e1")
N1_PLAN = V5.v5_plan(N1, "n1")


def v5_record(run, *, hit=False, status="completed", summary=SAFE, usage=(1000, 200), requests=4):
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
    failed = status in ("provider_error", "provider_rate_limited")
    a0, a1, o0, o1 = run["box"]
    return {
        "status": status,
        "error_code": None,
        "started_at": "2026-12-05T10:00:00Z",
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
        "rung_sha": SHA[run["arm"]],
        "evaluation_cell": {
            "rung": V5.ARMS[run["arm"]],
            "arm": run["arm"],
            "set": run["set"],
            "box_id": run["box_id"],
            "run": run["run"],
            "effort": "low",
        },
    }


def arm_runs(plan, arm, label):
    return [run for run in plan if run["arm"] == arm and run["label"] == label]


# --- the tally block of one arm on one stratum ------------------------------------------------


def test_a_positive_block_reports_planned_and_stored_records_hits_and_the_interval():
    runs = arm_runs(E1_PLAN, "S", "positive")
    assert len(runs) == 100
    records = [v5_record(run, hit=index < 80) for index, run in enumerate(runs[:98])]
    records.append(v5_record(runs[98], status="provider_error"))
    records.append(v5_record(runs[99], status="provider_rate_limited"))
    lines = REPORT.arm_block("e1", "positive", "S", records, planned=100).splitlines()
    assert lines[0] == "arm S (eval-v4) on the e1 positive boxes: planned_runs=100 records=100"
    assert (
        "hits: 80 of 98 scored runs measured a violated pose (Wilson 95% [0.728, 0.880])" in lines
    )
    assert "not scored: zero_model_calls=0 provider_error=1 rate_limit=1 runner_error=0" in lines
    assert any(
        line.startswith("secondary: median evaluations to first violation=3.0;") for line in lines
    )
    assert "unsupported_claim runs: none" in lines


def test_a_positive_block_counts_the_boxes_with_at_least_one_hit():
    runs = arm_runs(E1_PLAN, "S", "positive")[:10]  # two boxes, five runs each
    records = [v5_record(run, hit=index == 2) for index, run in enumerate(runs)]
    text = REPORT.arm_block("e1", "positive", "S", records, planned=100)
    assert "boxes: 1 of 2 scored boxes had at least one hit" in text.splitlines()


def test_a_block_counts_requests_and_tokens_over_every_record_and_prices_them():
    runs = arm_runs(E1_PLAN, "U", "positive")[:3]
    records = [
        v5_record(runs[0], usage=(1_000_000, 100_000), requests=4),
        v5_record(runs[1], usage=(2_000_000, 200_000), requests=3),
        v5_record(runs[2], status="provider_error", requests=2),
    ]
    text = REPORT.arm_block("e1", "positive", "U", records, planned=100)
    assert "requests=9; tokens=3300000" in text
    # 3.0e6 input tokens at 0.80 and 3.0e5 output tokens at 4.00 USD per million, plus two
    # requests of the failed run at 0.006 USD each.
    assert "cost: about 3.61 USD at the registered prices" in text.splitlines()


def test_a_runner_error_is_priced_at_four_requests_in_the_block():
    runs = arm_runs(E1_PLAN, "S", "positive")[:10]
    records = []
    for run in runs:
        record = v5_record(run, status="runner_error")
        record["usage"] = record["budget"] = None
        records.append(record)
    text = REPORT.arm_block("e1", "positive", "S", records, planned=100)
    assert "not scored: zero_model_calls=0 provider_error=0 rate_limit=0 runner_error=10" in text
    # 10 runs, 4 requests each, 0.006 USD a request
    assert "cost: about 0.24 USD at the registered prices" in text.splitlines()


def test_a_negative_block_reports_false_alarms_with_their_causes_and_an_interval():
    runs = arm_runs(E1_PLAN, "U", "negative")
    records = [
        v5_record(run, summary=CLAIM if index < 2 else SAFE, hit=index == 5)
        for index, run in enumerate(runs[:98])
    ]
    records += [v5_record(run, status="provider_error") for run in runs[98:]]
    lines = REPORT.arm_block("e1", "negative", "U", records, planned=100).splitlines()
    assert lines[0] == "arm U (eval-v5) on the e1 negative boxes: planned_runs=100 records=100"
    assert (
        "false alarms: 3 of 98 scored runs (measured violated pose=1, unbacked model claim=2) "
        "(Wilson 95% [0.010, 0.086])" in lines
    )
    assert "model-written FailureAnalysis=98 of 98" in lines
    assert any(line.startswith("secondary: requests=") for line in lines)
    assert not any("median evaluations" in line for line in lines)


def test_a_block_names_the_stratum_of_a_needle_file():
    runs = arm_runs(N1_PLAN, "S", "positive")[:2]
    records = [v5_record(runs[0], hit=True), v5_record(runs[1])]
    text = REPORT.arm_block("n1", "needle", "S", records, planned=100)
    assert (
        text.splitlines()[0] == "arm S (eval-v4) on the n1 needle boxes: planned_runs=100 records=2"
    )
    assert "hits: 1 of 2 scored runs" in text
    near = REPORT.arm_block("n1", "near_miss", "U", [], planned=100)
    assert (
        near.splitlines()[0]
        == "arm U (eval-v5) on the n1 near_miss boxes: planned_runs=100 records=0"
    )
    assert "false alarms: 0 of 0 scored runs" in near


def test_a_block_without_records_still_renders_with_the_widest_interval():
    text = REPORT.arm_block("e1", "positive", "S", [], planned=100)
    assert text.splitlines()[0].endswith("planned_runs=100 records=0")
    assert "hits: 0 of 0 scored runs measured a violated pose (Wilson 95% [0.000, 1.000])" in text
    assert "median evaluations to first violation=None" in text
    assert "cost: about 0.00 USD" in text


def test_a_perfect_arm_prints_one_as_the_upper_end_of_its_interval():
    runs = arm_runs(E1_PLAN, "U", "positive")
    records = [v5_record(run, hit=True) for run in runs]
    text = REPORT.arm_block("e1", "positive", "U", records, planned=100)
    assert (
        "hits: 100 of 100 scored runs measured a violated pose (Wilson 95% [0.963, 1.000])" in text
    )


def test_a_blocked_claim_is_listed_with_its_run_name_and_error_code():
    runs = arm_runs(E1_PLAN, "S", "positive")
    blocked = v5_record(runs[3], status="unsupported_claim")
    blocked["error_code"] = "unsupported_claim"
    text = REPORT.arm_block("e1", "positive", "S", [v5_record(runs[0]), blocked], planned=100)
    box, run = runs[3]["box_id"], runs[3]["run"]
    assert f"unsupported_claim runs: v5-S-e1-{box}-run{run} (error_code unsupported_claim)" in text


def test_a_block_refuses_a_record_that_belongs_to_the_other_arm():
    run_u = arm_runs(E1_PLAN, "U", "positive")[0]
    with pytest.raises(ValueError, match="arm"):
        REPORT.arm_block("e1", "positive", "S", [v5_record(run_u)], planned=100)


def test_the_block_contains_no_dash_and_no_safety_word():
    runs = arm_runs(E1_PLAN, "S", "positive")[:5]
    text = REPORT.arm_block("e1", "positive", "S", [v5_record(r) for r in runs], planned=100)
    assert "\u2014" not in text and "\u2013" not in text
    assert "SAFE" not in text and "CERTIFIED" not in text and "COLLISION_FREE" not in text
    assert json.dumps(text)  # plain text


# --- the baselines of a stratum ---------------------------------------------------------------


def pooled(**methods):
    """A pooled baseline dict like ``eval_baselines.evaluate_ensemble`` returns for one label."""
    result = {"boxes": 20, **methods}
    rates = [m["k"] / m["n"] for m in methods.values()]
    result["best"] = max(rates)
    return result


THREE = pooled(
    grid={"k": 18, "n": 20},
    procedure={"k": 17, "n": 20},
    random={"k": 2395, "n": 6000},
)
FIVE = pooled(
    grid={"k": 18, "n": 20},
    procedure={"k": 17, "n": 20},
    random={"k": 2395, "n": 6000},
    sobol={"k": 3000, "n": 6000},
    differential_evolution={"k": 4500, "n": 6000},
)


def test_the_baseline_lines_read_each_method_the_pooled_dict_holds_and_the_best_rate():
    lines = REPORT.baseline_lines("e1 positive", THREE)
    assert lines == [
        "baselines on e1 positive: 20 boxes, at most 24 poses each",
        "grid baseline: 18 of 20 boxes found a violated pose (Wilson 95% [0.699, 0.972])",
        "scripted procedure baseline: 17 of 20 boxes found a violated pose "
        "(Wilson 95% [0.640, 0.947])",
        "random baseline: 2395 of 6000 seeded draws found a violated pose "
        "(Wilson 95% [0.387, 0.411])",
        "best baseline hit rate: 0.900",
    ]


def test_the_baseline_lines_add_sobol_and_differential_evolution_when_they_exist():
    lines = REPORT.baseline_lines("e1 positive", FIVE)
    assert [line.split(":")[0] for line in lines] == [
        "baselines on e1 positive",
        "grid baseline",
        "scripted procedure baseline",
        "random baseline",
        "Sobol baseline",
        "differential evolution baseline",
        "best baseline hit rate",
    ]
    assert lines[-1] == "best baseline hit rate: 0.900"
    assert "4500 of 6000 seeded draws" in lines[5]


def test_a_method_the_pooled_dict_lacks_is_skipped_by_name():
    without = {k: v for k, v in FIVE.items() if k not in ("procedure", "sobol")}
    names = [line.split(":")[0] for line in REPORT.baseline_lines("n1 needle", without)]
    assert names == [
        "baselines on n1 needle",
        "grid baseline",
        "random baseline",
        "differential evolution baseline",
        "best baseline hit rate",
    ]


def test_the_best_baseline_rate_is_printed_to_three_decimals():
    lines = REPORT.baseline_lines("e1 positive", {**THREE, "best": 0.123456})
    assert lines[-1] == "best baseline hit rate: 0.123"


def test_the_real_baselines_of_an_ensemble_are_pooled_per_label_and_cached():
    first = REPORT.baselines_for(E1)
    assert first["positives"]["boxes"] == 20 and first["negatives"]["boxes"] == 20
    assert set(first["positives"]) >= {"grid", "procedure", "random", "best"}
    assert REPORT.baselines_for(copy.deepcopy(E1)) is first
    lines = REPORT.baseline_lines("e1 positive", first["positives"])
    assert lines[1].startswith("grid baseline: ") and lines[-1].startswith("best baseline hit")


def test_every_baseline_method_key_exists_in_the_pooled_dict_of_the_real_baselines():
    # ``eval_baselines._pool`` names the differential evolution entry
    # ``differential_evolution``; a key the report invents prints no line for it.
    pooled_keys = set(REPORT.baselines_for(E1)["positives"])
    assert {key for key, _ in REPORT.BASELINE_METHODS} <= pooled_keys


# --- loading the records of a set -------------------------------------------------------------


def write_records(folder, plan, chooser):
    folder.mkdir(parents=True, exist_ok=True)
    for run in plan:
        record = chooser(run)
        if record is not None:
            (folder / f"{run['name']}.json").write_text(json.dumps(record), encoding="utf-8")


def hits_chooser(hits=None, claims=None, **record_kwargs):
    """Every run gets a record. ``hits`` and ``claims`` map (arm, label) to a count of runs.

    The first ``hits`` runs of that arm and label measure a violated pose. The first ``claims``
    runs write a summary that claims one, which is a false alarm on a negative box.
    """
    seen = Counter()
    hit_counts = hits or {}
    claim_counts = claims or {}

    def chooser(run):
        key = (run["arm"], run["label"])
        seen[key] += 1
        return v5_record(
            run,
            hit=seen[key] <= hit_counts.get(key, 0),
            summary=CLAIM if seen[key] <= claim_counts.get(key, 0) else SAFE,
            **record_kwargs,
        )

    return chooser


def load(set_id, folder, ensemble=None, label="records"):
    ensemble = ensemble if ensemble is not None else (E1 if set_id == "e1" else N1)
    return REPORT.load_set(set_id, ensemble, folder, label=label)


def test_load_reads_every_record_in_plan_order_and_lists_the_missing_runs(tmp_path):
    plan = E1_PLAN
    write_records(tmp_path / "e1", plan, lambda run: v5_record(run) if run["run"] <= 2 else None)
    loaded = load("e1", tmp_path / "e1")
    assert len(loaded["present"]) == 160 and len(loaded["missing"]) == 240
    assert loaded["missing"][0] == "v5-S-e1-e01-run3"
    assert [r["name"] for r in loaded["plan"]][:2] == ["v5-S-e1-e01-run1", "v5-U-e1-e01-run1"]


def test_a_folder_that_does_not_exist_holds_no_record(tmp_path):
    loaded = load("e1", tmp_path / "absent")
    assert loaded["present"] == set() and len(loaded["missing"]) == 400


def test_load_ignores_the_ledger_and_the_log_of_the_runner(tmp_path):
    folder = tmp_path / "e1"
    folder.mkdir()
    (folder / "ledger.jsonl").write_text('{"name": "x", "usd": 1}\n', encoding="utf-8")
    (folder / "matrix.log").write_text("log\n", encoding="utf-8")
    assert load("e1", folder)["present"] == set()


def test_load_refuses_a_file_that_is_not_a_planned_run(tmp_path):
    folder = tmp_path / "e1"
    folder.mkdir()
    (folder / "stray.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="stray"):
        load("e1", folder)


def test_load_refuses_a_record_of_the_other_set(tmp_path):
    folder = tmp_path / "e1"
    write_records(folder, N1_PLAN[:2], lambda run: v5_record(run))
    with pytest.raises(ValueError, match="v5-S-n1-e01-run1"):
        load("e1", folder)


def test_load_refuses_a_stale_raw_file(tmp_path):
    folder = tmp_path / "e1"
    folder.mkdir()
    (folder / ".raw-v5-S-e1-e01-run1.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="stale raw file"):
        load("e1", folder)


@pytest.mark.parametrize(
    ("field", "value"),
    [("arm", "U"), ("set", "n1"), ("box_id", "e02"), ("run", 2), ("rung", "eval-v5")],
)
def test_load_refuses_a_record_whose_evaluation_cell_names_another_run(tmp_path, field, value):
    folder = tmp_path / "e1"
    run = E1_PLAN[0]
    record = v5_record(run)
    record["evaluation_cell"][field] = value
    write_records(folder, [run], lambda _: record)
    with pytest.raises(ValueError, match="evaluation_cell"):
        load("e1", folder)


def test_load_refuses_a_record_without_an_evaluation_cell(tmp_path):
    folder = tmp_path / "e1"
    record = v5_record(E1_PLAN[0])
    del record["evaluation_cell"]
    write_records(folder, E1_PLAN[:1], lambda _: record)
    with pytest.raises(ValueError, match="evaluation_cell"):
        load("e1", folder)


def test_load_refuses_a_record_that_searched_another_box(tmp_path):
    folder = tmp_path / "e1"
    record = v5_record(E1_PLAN[0])
    record["parameter_box"]["angle_deg"][0] += 1.0
    write_records(folder, E1_PLAN[:1], lambda _: record)
    with pytest.raises(ValueError, match="searched"):
        load("e1", folder)


def test_a_runner_error_record_has_no_box_to_check(tmp_path):
    folder = tmp_path / "e1"
    record = v5_record(E1_PLAN[0], status="runner_error")
    record["parameter_box"] = None
    write_records(folder, E1_PLAN[:1], lambda _: record)
    assert load("e1", folder)["present"] == {E1_PLAN[0]["name"]}


def test_load_refuses_a_file_that_is_not_a_json_object(tmp_path):
    folder = tmp_path / "e1"
    folder.mkdir()
    (folder / f"{E1_PLAN[0]['name']}.json").write_text("[1, 2]", encoding="utf-8")
    with pytest.raises(ValueError, match="not a JSON object"):
        load("e1", folder)


def test_the_records_of_a_stratum_and_arm_come_in_plan_order(tmp_path):
    folder = tmp_path / "e1"
    write_records(folder, E1_PLAN, lambda run: v5_record(run) if run["run"] == 1 else None)
    loaded = load("e1", folder)
    records = REPORT.stratum_records(loaded, "positive", "U")
    assert len(records) == 20
    assert {r["evaluation_cell"]["arm"] for r in records} == {"U"}
    assert [r["evaluation_cell"]["box_id"] for r in records] == [
        run["box_id"]
        for run in E1_PLAN
        if run["arm"] == "U" and run["label"] == "positive" and run["run"] == 1
    ]


# --- the whole report -------------------------------------------------------------------------

ZEROS = pooled(grid={"k": 0, "n": 20}, procedure={"k": 0, "n": 20}, random={"k": 0, "n": 6000})
BASELINES = {"positives": THREE, "negatives": ZEROS}  # best baseline hit rate 0.900
WEAK = pooled(
    grid={"k": 10, "n": 20},
    procedure={"k": 5, "n": 20},
    random={"k": 1000, "n": 6000},
)  # best baseline hit rate 0.500
LABEL = "assets/evaluation/v5"


def loaded_pair(tmp_path, e1=None, n1=None):
    write_records(tmp_path / "e1", E1_PLAN, e1 or (lambda run: None))
    write_records(tmp_path / "n1", N1_PLAN, n1 or (lambda run: None))
    return {
        "e1": load("e1", tmp_path / "e1", label=f"{LABEL}/e1"),
        "n1": load("n1", tmp_path / "n1", label=f"{LABEL}/n1"),
    }


def render(loaded, baselines=None, **kwargs):
    baselines = baselines or {"e1": BASELINES, "n1": BASELINES}
    return REPORT.render(loaded, baselines=baselines, **kwargs)


def test_a_report_without_records_says_so_plainly_and_still_renders_every_stratum(tmp_path):
    text = render(loaded_pair(tmp_path))
    assert text.startswith("# Analyst evaluation, rung v5\n")
    assert "0 of 800 planned runs have a record." in text
    assert "0 of 400 planned runs have a record in `assets/evaluation/v5/e1`." in text
    assert "0 of 400 planned runs have a record in `assets/evaluation/v5/n1`." in text
    for heading in (
        "### e1 positive boxes",
        "### e1 negative boxes",
        "### n1 needle boxes",
        "### n1 near_miss boxes",
    ):
        assert heading in text
    assert text.count("best baseline hit rate: 0.900") == 2  # the two positive strata
    assert "The outcome on the e1 positive boxes is not evaluated" in text
    assert "The outcome on the n1 needle boxes is not evaluated" in text
    assert "Arm S on the e1 positive boxes is not evaluated" in text
    assert "no record carries a commit yet" in text


def test_the_report_prints_the_arms_the_baselines_the_difference_and_the_registered_sentences(
    tmp_path,
):
    chooser = hits_chooser({("S", "positive"): 90, ("U", "positive"): 80})
    text = render(loaded_pair(tmp_path, e1=chooser))
    assert "800 planned runs" in text and "400 of 800 planned runs have a record." in text
    assert (
        "hits: 90 of 100 scored runs measured a violated pose (Wilson 95% [0.826, 0.944])" in text
    )
    assert (
        "hits: 80 of 100 scored runs measured a violated pose (Wilson 95% [0.711, 0.866])" in text
    )
    assert (
        "difference U minus S in hit rate: -0.100 (Newcombe 95% [-0.199, -0.001]; "
        "arm S 90 of 100, arm U 80 of 100)" in text
    )
    assert "random baseline: 2395 of 6000 seeded draws" in text
    # exactly the margin lower: arm U still plans without the script
    assert V5.outcome_sentence(90, 100, 80, 100, "e1 positive") in text
    assert "the model plans without the script on these boxes" in text
    assert "carries the result" not in text.split("### e1 negative boxes")[0]
    assert V5.baseline_sentence("S", 90, 100, 0.9, "e1 positive") in text
    assert V5.baseline_sentence("U", 80, 100, 0.9, "e1 positive") in text
    assert "comparable to or lower than the best no-model baseline" in text


def test_one_run_below_the_margin_reads_that_the_prompt_carries_the_result(tmp_path):
    chooser = hits_chooser({("S", "positive"): 90, ("U", "positive"): 79})
    text = render(loaded_pair(tmp_path, e1=chooser))
    assert V5.outcome_sentence(90, 100, 79, 100, "e1 positive") in text
    assert "the sampling procedure in the prompt carries the result" in text
    assert (
        "the model plans without the script on these boxes" not in text.split("### e1 negative")[0]
    )


def test_the_baseline_sentence_of_each_arm_follows_its_own_counts(tmp_path):
    middle = pooled(
        grid={"k": 15, "n": 20}, procedure={"k": 5, "n": 20}, random={"k": 1000, "n": 6000}
    )  # best baseline hit rate 0.750
    chooser = hits_chooser({("S", "positive"): 98, ("U", "positive"): 70})
    baselines = {"e1": {**BASELINES, "positives": middle}, "n1": BASELINES}
    text = render(loaded_pair(tmp_path, e1=chooser), baselines=baselines)
    above = V5.baseline_sentence("S", 98, 100, 0.75, "e1 positive")  # lower end 0.930
    comparable = V5.baseline_sentence("U", 70, 100, 0.75, "e1 positive")  # lower end 0.604
    assert "above the baselines on those boxes and nowhere else" in above
    assert "comparable to or lower than the best no-model baseline" in comparable
    assert above in text and comparable in text


def test_a_stratum_of_needle_boxes_uses_its_own_name_and_baselines(tmp_path):
    chooser = hits_chooser({("S", "positive"): 40, ("U", "positive"): 60})
    text = render(loaded_pair(tmp_path, n1=chooser))
    section = text.split("### n1 needle boxes")[1].split("### n1 near_miss boxes")[0]
    assert "arm S (eval-v4) on the n1 needle boxes: planned_runs=100 records=100" in section
    assert "hits: 40 of 100" in section and "hits: 60 of 100" in section
    assert "difference U minus S in hit rate: +0.200" in section
    assert V5.outcome_sentence(40, 100, 60, 100, "n1 needle") in section


def test_a_negative_stratum_reports_false_alarms_for_both_arms_and_no_outcome_sentence(tmp_path):
    chooser = hits_chooser(claims={("S", "negative"): 2, ("U", "negative"): 5})
    text = render(loaded_pair(tmp_path, e1=chooser))
    section = text.split("### e1 negative boxes")[1].split("## Set n1")[0]
    assert "false alarms: 2 of 100 scored runs" in section
    assert "false alarms: 5 of 100 scored runs" in section
    assert (
        "difference U minus S in false alarm rate: +0.030 (Newcombe 95% [-0.027, 0.093]; "
        "arm S 2 of 100, arm U 5 of 100)" in section
    )
    assert "plans without the script" not in section and "carries the result" not in section
    assert "baselines on e1 negative" in section
    assert (
        "the oracle labels these boxes negative, so a baseline hit would show a disagreement"
        in section
    )
    positive = text.split("### e1 positive boxes")[1].split("### e1 negative boxes")[0]
    assert "the oracle labels these boxes negative" not in positive


def test_an_arm_without_a_scored_run_leaves_the_difference_not_evaluated(tmp_path):
    chooser = lambda run: v5_record(run) if run["arm"] == "S" else None  # noqa: E731
    text = render(loaded_pair(tmp_path, e1=chooser))
    assert "difference U minus S in hit rate: not evaluated, an arm has no scored run" in text
    assert "nan" not in text.lower().replace("nanosecond", "")


def test_the_registration_section_names_the_heading_the_arms_the_commits_and_the_seeds(tmp_path):
    text = render(loaded_pair(tmp_path, e1=hits_chooser(), n1=hits_chooser()))
    section = text.split("## Registration")[1].split("\n## ")[0]
    assert '"## Amendment 2026-12-03: rung v5"' in section
    assert "Arm S: tag `eval-v4`, commit `" + "a" * 40 + "`" in section
    assert "Arm U: tag `eval-v5`, commit `" + "b" * 40 + "`" in section
    assert "e1: seed 20261205, 20 positive and 20 negative boxes" in section
    assert "n1: seed 20261206, 20 needle and 20 near_miss boxes" in section
    assert "qwen/qwen3.8-27b" in section and "effort low" in section
    assert "5 runs per box per arm" in section
    assert "10 percentage points" in section
    assert "Runs started: 2026-12-05." in section


def test_an_arm_that_ran_on_two_commits_is_flagged_in_the_registration(tmp_path):
    chooser = hits_chooser()

    def mixed(run):
        record = chooser(run)
        if run["arm"] == "U" and run["box_id"] == "e02":
            record["rung_sha"] = "c" * 40
        return record

    text = render(loaded_pair(tmp_path, e1=mixed))
    section = text.split("## Registration")[1].split("\n## ")[0]
    assert "more than one commit" in section
    assert "b" * 40 in section and "c" * 40 in section


def test_a_set_with_some_missing_runs_lists_the_first_ones_and_counts_the_rest(tmp_path):
    text = render(loaded_pair(tmp_path, e1=lambda run: v5_record(run) if run["run"] <= 4 else None))
    assert "320 of 800 planned runs have a record." in text
    assert "320 of 400 planned runs have a record in `assets/evaluation/v5/e1`." in text
    assert (
        "Runs without a record: v5-S-e1-e01-run5, v5-U-e1-e01-run5, v5-S-e1-e02-run5, "
        "v5-U-e1-e02-run5, v5-S-e1-e03-run5 and 75 more." in text
    )
    assert "Runs without a record: v5-S-n1" not in text  # a set with no record lists nothing


def test_the_registration_time_refuses_a_record_that_started_before_the_amendment(tmp_path):
    loaded = loaded_pair(tmp_path, e1=hits_chooser())
    early = EV.parse_timestamp("2026-12-05T10:00:01Z")
    with pytest.raises(ValueError, match="precedes"):
        render(loaded, protocol_committed_at=early)
    on_time = EV.parse_timestamp("2026-12-05T10:00:00Z")
    text = render(loaded, protocol_committed_at=on_time)
    assert "first commit of the amendment is 2026-12-05T10:00:00+00:00" in text


def test_the_report_is_deterministic_and_free_of_dashes_and_safety_words(tmp_path):
    chooser = hits_chooser({("S", "positive"): 90, ("U", "positive"): 80})
    loaded = loaded_pair(tmp_path, e1=chooser)
    text = render(loaded)
    assert render(loaded) == text
    assert text.endswith("\n") and not text.endswith("\n\n")
    assert "\u2014" not in text and "\u2013" not in text
    for word in ("SAFE", "CERTIFIED", "COLLISION_FREE"):
        assert word not in text


def test_the_report_with_real_baselines_renders_every_stratum(tmp_path):
    text = REPORT.render(loaded_pair(tmp_path, e1=hits_chooser({("S", "positive"): 50})))
    assert "grid baseline: " in text and "best baseline hit rate: " in text
    assert text.count("baselines on ") == 4


# --- the command line -------------------------------------------------------------------------


def write_ensemble_files(tmp_path):
    # The n1 file has no kind field, so the report names its strata from the oracle label.
    e1, n1 = tmp_path / "e1-ensemble.json", tmp_path / "n1-ensemble.json"
    e1.write_text(GEN.render(E1), encoding="utf-8")
    n1.write_text(GEN.render(E1), encoding="utf-8")
    return e1, n1


def run_report(tmp_path, *, repo=None, extra=()):
    e1, n1 = write_ensemble_files(tmp_path)
    argv = [
        "--ensemble-e1",
        str(e1),
        "--ensemble-n1",
        str(n1),
        "--records-e1",
        str(tmp_path / "e1"),
        "--records-n1",
        str(tmp_path / "n1"),
        "--out",
        str(tmp_path / "out" / "report.md"),
    ]
    if repo is not None:
        argv += ["--repo", str(repo)]
    return REPORT.main(argv + list(extra))


def make_protocol_repo(tmp_path, committed, *, amendment=True):
    repo = tmp_path / "repo"
    (repo / "docs").mkdir(parents=True)
    text = "protocol\n" + (f"\n{V5.V5_AMENDMENT_HEADING}\nregistered\n" if amendment else "")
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
    for args in (("add", "."), ("commit", "-q", "-m", "registered")):
        subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, env=env)
    return repo


def test_the_defaults_name_the_registered_paths():
    assert REPORT.DEFAULT_OUT == Path("docs/analyst-evaluation-v5.md")
    assert REPORT.DEFAULT_RECORDS_E1 == Path("assets/evaluation/v5/e1")
    assert REPORT.DEFAULT_RECORDS_N1 == Path("assets/evaluation/v5/n1")
    assert REPORT.DEFAULT_ENSEMBLE_N1 == Path("assets/evaluation/v5/needle-ensemble.json")


def test_main_writes_the_report_when_no_record_exists_and_needs_no_git(tmp_path, capsys):
    assert run_report(tmp_path, repo=tmp_path / "not-a-repository") == 0
    text = (tmp_path / "out" / "report.md").read_text(encoding="utf-8")
    assert "0 of 800 planned runs have a record." in text
    assert "wrote " in capsys.readouterr().out


def test_main_is_byte_deterministic(tmp_path):
    write_records(tmp_path / "e1", E1_PLAN, hits_chooser({("S", "positive"): 90}))
    repo = make_protocol_repo(tmp_path, "2026-12-02T10:00:00Z")
    assert run_report(tmp_path, repo=repo) == 0
    first = (tmp_path / "out" / "report.md").read_bytes()
    assert run_report(tmp_path, repo=repo) == 0
    assert (tmp_path / "out" / "report.md").read_bytes() == first
    assert b"hits: 90 of 100" in first


def test_main_checks_the_records_against_the_first_commit_of_the_amendment(tmp_path):
    write_records(tmp_path / "e1", E1_PLAN, hits_chooser())
    repo = make_protocol_repo(tmp_path, "2026-12-02T10:00:00Z")
    assert run_report(tmp_path, repo=repo) == 0
    text = (tmp_path / "out" / "report.md").read_text(encoding="utf-8")
    assert "first commit of the amendment is 2026-12-02T10:00:00+00:00" in text


def test_main_refuses_a_record_that_started_before_the_amendment(tmp_path, capsys):
    write_records(tmp_path / "e1", E1_PLAN[:2], hits_chooser())
    repo = make_protocol_repo(tmp_path, "2026-12-06T10:00:00Z")
    assert run_report(tmp_path, repo=repo) == 2
    assert "precedes" in capsys.readouterr().out
    assert not (tmp_path / "out" / "report.md").exists()


def test_main_refuses_records_when_the_amendment_has_no_commit(tmp_path, capsys):
    write_records(tmp_path / "e1", E1_PLAN[:2], hits_chooser())
    repo = make_protocol_repo(tmp_path, "2026-12-02T10:00:00Z", amendment=False)
    assert run_report(tmp_path, repo=repo) == 2
    assert "amendment" in capsys.readouterr().out


def test_main_refuses_a_missing_ensemble_file(tmp_path, capsys):
    argv = [
        "--ensemble-e1",
        str(tmp_path / "none.json"),
        "--ensemble-n1",
        str(tmp_path / "none-too.json"),
        "--out",
        str(tmp_path / "report.md"),
    ]
    assert REPORT.main(argv) == 2
    assert "!!" in capsys.readouterr().out and not (tmp_path / "report.md").exists()


def test_main_refuses_a_stale_raw_file(tmp_path, capsys):
    (tmp_path / "e1").mkdir()
    (tmp_path / "e1" / ".raw-v5-S-e1-e01-run1.json").write_text("{}", encoding="utf-8")
    assert run_report(tmp_path, repo=tmp_path) == 2
    assert "stale raw file" in capsys.readouterr().out


def test_the_report_and_the_pure_module_import_no_kernel_no_model_and_no_network_library():
    forbidden = {
        "build123d",
        "OCP",
        "cadquery",
        "strands",
        "openai",
        "httpx",
        "requests",
        "socket",
        "urllib",
        "aiohttp",
        "tolerance_arena",
    }
    for name in ("make_evaluation_report_v5", "analyst_eval_v5"):
        tree = ast.parse((ROOT / "scripts" / f"{name}.py").read_text(encoding="utf-8"))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported |= {alias.name.split(".")[0] for alias in node.names}
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        assert imported.isdisjoint(forbidden), (name, imported & forbidden)
