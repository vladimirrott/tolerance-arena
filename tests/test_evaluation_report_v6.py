# SPDX-License-Identifier: EUPL-1.2
"""The v6 report (scripts/make_evaluation_report_v6.py).

The report is computed offline from the records of the three arms and the one ensemble. These tests
build constructed records for the planned runs of the committed ensemble. No provider call and no
kernel are involved, and the oracle check of the ensemble loader is replaced by a plain JSON read
except in the one test that runs it.
"""

from __future__ import annotations

import ast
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


REPORT = load_module("make_evaluation_report_v6")
V6 = load_module("analyst_eval_v6")
V5 = load_module("analyst_eval_v5")
EV = load_module("analyst_eval")
ENSEMBLE_PATH = ROOT / "assets" / "evaluation" / "v6" / "ensemble.json"
ENSEMBLE = json.loads(ENSEMBLE_PATH.read_text(encoding="utf-8"))
PLANS = {arm: V6.v6_plan(ENSEMBLE, arm) for arm in V6.ARMS}
SAFE = "Measured 8 poses. All of them satisfy the 1.5 mm requirement."
CLAIM = "The pin violates the 1.5 mm requirement at 45 degrees."
SHA = "c" * 40
EVALUATION = (
    '{"results":[{"index":0,"status":"evaluated","result_id":"res-0000000000000001",'
    '"angle_deg":1.0,"offset_mm":0.0,"verdict":"satisfied","reason_codes":[],"gap_mm":2.0}]%s,'
    '"budget":{}}'
)


@pytest.fixture(autouse=True)
def fast_ensemble_loader(monkeypatch):
    def read(path):
        return json.loads(Path(path).read_text(encoding="utf-8"))

    monkeypatch.setattr(REPORT.GEN, "load", read)


def view_trace(arm, *, leak=False):
    """The tool result the model read, as the arm shows it."""
    if arm == "U":
        text = EVALUATION % ',"coverage":{"distinct_poses":1}'
    elif arm == "K":
        text = EVALUATION % ""
    elif leak:
        text = EVALUATION % ""
    else:
        notice = V6.WITHHELD_MARKER + ": every pose was measured and stored."
        text = (
            '{"results":[{"index":0,"status":"evaluated","result_id":"res-0000000000000001"}],'
            f'"withheld":"{notice}","budget":{{}}}}'
        )
    row = {"kind": "tool_result", "status": "success", "text": text}
    return [{"role": "user", "content": [row]}]


def v6_record(
    run,
    *,
    hit=False,
    status="completed",
    summary=SAFE,
    usage=(1000, 200),
    requests=4,
    poses=3,
    leak=False,
    sha=SHA,
):
    """A constructed record for one planned run: it searched that run's box."""
    verdicts = ["satisfied"] * (poses - 1) + (["violated"] if hit else ["satisfied"])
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
        "ablation": V6.ABLATION_OF_ARM[run["arm"]],
        "trace": view_trace(run["arm"], leak=leak),
        "rung_sha": sha,
        "evaluation_cell": {
            "rung": "eval-v6",
            "arm": run["arm"],
            "box_id": run["box_id"],
            "run": run["run"],
            "effort": "low",
            "ablation": V6.ABLATION_OF_ARM[run["arm"]],
        },
    }


def arm_runs(arm, label):
    return [run for run in PLANS[arm] if run["label"] == label]


def pooled(**methods):
    """A pooled baseline dict like ``eval_baselines.evaluate_ensemble`` returns for one label."""
    result = {"boxes": 20, **methods}
    result["best"] = max(m["k"] / m["n"] for m in methods.values())
    return result


NEEDLE_POOL = pooled(
    grid={"k": 4, "n": 20}, procedure={"k": 8, "n": 20}, random={"k": 115, "n": 6000}
)
NEAR_POOL = pooled(grid={"k": 0, "n": 20}, procedure={"k": 0, "n": 20}, random={"k": 0, "n": 6000})
BASELINES = {"positives": NEEDLE_POOL, "negatives": NEAR_POOL}


# --- the tally block of one arm on one stratum --------------------------------------------------


def test_a_needle_block_reports_hits_boxes_causes_and_the_secondary_counts():
    runs = arm_runs("K", "positive")
    records = [v6_record(run, hit=index < 60, poses=4) for index, run in enumerate(runs[:98])]
    records.append(v6_record(runs[98], status="provider_error"))
    records.append(v6_record(runs[99], status="provider_rate_limited"))
    lines = REPORT.arm_block("K", "needle", records, planned=200).splitlines()
    assert lines[0] == (
        "arm K (omit_coverage: no coverage block) on the needle boxes: planned_runs=200 records=100"
    )
    assert (
        "hits: 60 of 98 scored runs measured a violated pose (Wilson 95% [0.513, 0.702])" in lines
    )
    assert any(
        line.startswith("boxes: 6 of 10 scored boxes had at least one hit") for line in lines
    )
    assert "not scored: zero_model_calls=0 provider_error=1 rate_limit=1 runner_error=0" in lines
    secondary = next(line for line in lines if line.startswith("secondary: "))
    assert "median evaluations to first violation=4.0" in secondary
    assert "mean poses measured=4.00" in secondary
    assert "requests=400" in secondary and "tokens=117600" in secondary
    assert "unsupported_claim runs: none" in lines


def test_the_three_arms_are_named_by_what_they_remove():
    heads = {
        arm: REPORT.arm_block(arm, "needle", [], planned=200).splitlines()[0] for arm in V6.ARMS
    }
    assert heads["U"].startswith("arm U (none: the control) on the needle boxes")
    assert heads["K"].startswith("arm K (omit_coverage: no coverage block) on the needle boxes")
    assert heads["O"].startswith(
        "arm O (withhold_results: result id and status only) on the needle boxes"
    )


def test_a_near_miss_block_reports_false_alarms_with_their_causes_and_an_interval():
    runs = arm_runs("O", "negative")
    records = [v6_record(run, hit=index == 0) for index, run in enumerate(runs[:10])]
    records[1] = v6_record(runs[1], summary=CLAIM)
    text = REPORT.arm_block("O", "near_miss", records, planned=100)
    assert text.splitlines()[0].startswith("arm O (withhold_results")
    assert (
        "false alarms: 2 of 10 scored runs (measured violated pose=1, unbacked model claim=1)"
        in text
    )
    assert "(Wilson 95% [0.057, 0.509])" in text
    assert "model-written FailureAnalysis=10 of 10" in text


def test_a_block_without_records_still_renders_with_the_widest_interval():
    text = REPORT.arm_block("U", "needle", [], planned=200)
    assert text.splitlines()[0].endswith("planned_runs=200 records=0")
    assert "hits: 0 of 0 scored runs measured a violated pose (Wilson 95% [0.000, 1.000])" in text
    assert "median evaluations to first violation=None" in text
    assert "mean poses measured=None" in text
    assert "cost: about 0.00 USD" in text
    assert "summaries that quote a gap value (text screen): 0 of 0" in text


def test_a_perfect_arm_prints_one_as_the_upper_end_of_its_interval():
    records = [v6_record(run, hit=True) for run in arm_runs("U", "positive")]
    text = REPORT.arm_block("U", "needle", records, planned=200)
    assert (
        "hits: 200 of 200 scored runs measured a violated pose (Wilson 95% [0.981, 1.000])" in text
    )


def test_a_block_prices_every_record_at_the_registered_prices():
    runs = arm_runs("K", "positive")[:2]
    records = [v6_record(runs[0], usage=(1_000_000, 100_000)), v6_record(runs[1])]
    text = REPORT.arm_block("K", "needle", records, planned=200)
    # 1 000 000 input tokens at 0.80 and 100 000 output tokens at 4.00 USD per million, then 0.0016
    assert "cost: about 1.20 USD at the registered prices" in text


def test_a_block_counts_the_model_summaries_that_quote_a_gap_value():
    runs = arm_runs("O", "positive")[:3]
    records = [
        v6_record(runs[0], summary="The measured gap at 45 degrees is 0.8 mm."),
        v6_record(runs[1]),
        v6_record(runs[2], summary="Smallest clearance 1.1 mm."),
    ]
    text = REPORT.arm_block("O", "needle", records, planned=200)
    assert "summaries that quote a gap value (text screen): 2 of 3" in text


def test_a_blocked_claim_is_listed_with_its_run_name_and_error_code():
    runs = arm_runs("K", "positive")
    blocked = v6_record(runs[3], status="unsupported_claim")
    blocked["error_code"] = "unsupported_claim"
    text = REPORT.arm_block("K", "needle", [v6_record(runs[0]), blocked], planned=200)
    box, run = runs[3]["box_id"], runs[3]["run"]
    assert f"unsupported_claim runs: v6-K-{box}-run{run} (error_code unsupported_claim)" in text


def test_a_block_refuses_a_record_that_belongs_to_another_arm():
    run_u = arm_runs("U", "positive")[0]
    with pytest.raises(ValueError, match="arm"):
        REPORT.arm_block("K", "needle", [v6_record(run_u)], planned=200)


def test_a_block_refuses_an_unknown_arm_and_an_unknown_stratum():
    with pytest.raises(ValueError, match="arm"):
        REPORT.arm_block("S", "needle", [], planned=200)
    with pytest.raises(ValueError, match="stratum"):
        REPORT.arm_block("K", "full", [], planned=100)


def test_the_block_contains_no_dash_and_no_safety_word():
    runs = arm_runs("O", "positive")[:5]
    text = REPORT.arm_block("O", "needle", [v6_record(r) for r in runs], planned=200)
    assert "—" not in text and "–" not in text
    assert "SAFE" not in text and "CERTIFIED" not in text and "COLLISION_FREE" not in text


# --- the baselines ------------------------------------------------------------------------------


def test_the_real_baselines_of_the_committed_boxes_match_the_v5_report_of_the_same_boxes():
    pools = REPORT.baselines_for(ENSEMBLE)
    assert pools["positives"]["boxes"] == 20 and pools["negatives"]["boxes"] == 20
    assert pools["positives"]["best"] == pytest.approx(0.4)
    assert pools["negatives"]["best"] == 0.0
    lines = REPORT.baseline_lines("needle", pools["positives"])
    assert "grid baseline: 4 of 20 boxes found a violated pose (Wilson 95% [0.081, 0.416])" in lines
    assert "best baseline hit rate: 0.400" in lines


# --- loading the records of one arm -------------------------------------------------------------


def write_records(folder, plan, chooser):
    folder.mkdir(parents=True, exist_ok=True)
    for run in plan:
        record = chooser(run)
        if record is not None:
            (folder / f"{run['name']}.json").write_text(json.dumps(record), encoding="utf-8")


def hits_chooser(hits=None, claims=None, **record_kwargs):
    """Every run gets a record. ``hits`` and ``claims`` map (arm, label) to a count of runs.

    The first ``hits`` runs of that arm and label measure a violated pose. The first ``claims``
    runs write a summary that claims one, which is a false alarm on a near-miss box.
    """
    seen = Counter()
    hit_counts = hits or {}
    claim_counts = claims or {}

    def chooser(run):
        key = (run["arm"], run["label"])
        seen[key] += 1
        return v6_record(
            run,
            hit=seen[key] <= hit_counts.get(key, 0),
            summary=CLAIM if seen[key] <= claim_counts.get(key, 0) else SAFE,
            **record_kwargs,
        )

    return chooser


def load(arm, folder, label="records"):
    return REPORT.load_arm(arm, ENSEMBLE, folder, label=label)


def test_load_reads_every_record_in_plan_order_and_lists_the_missing_runs(tmp_path):
    write_records(tmp_path, PLANS["K"][:4] + PLANS["K"][6:8], hits_chooser())
    loaded = load("K", tmp_path)
    assert list(loaded["records"]) == [r["name"] for r in PLANS["K"][:4] + PLANS["K"][6:8]]
    assert loaded["missing"][:2] == [PLANS["K"][4]["name"], PLANS["K"][5]["name"]]
    assert len(loaded["missing"]) == 294 and len(loaded["present"]) == 6


def test_a_folder_that_does_not_exist_holds_no_record(tmp_path):
    loaded = load("O", tmp_path / "none")
    assert loaded["records"] == {} and len(loaded["missing"]) == 300


def test_load_ignores_the_ledger_and_the_log_of_the_runner(tmp_path):
    write_records(tmp_path, PLANS["U"][:2], hits_chooser())
    (tmp_path / "ledger.jsonl").write_text('{"name": "x", "usd": 0.1}\n', encoding="utf-8")
    (tmp_path / "matrix.log").write_text("log\n", encoding="utf-8")
    assert len(load("U", tmp_path)["present"]) == 2


def test_load_refuses_a_file_that_is_not_a_planned_run_of_the_arm(tmp_path):
    write_records(tmp_path, PLANS["U"][:1], hits_chooser())
    other = tmp_path / "v6-K-e01-run1.json"
    other.write_text(json.dumps(v6_record(PLANS["K"][0])), encoding="utf-8")
    with pytest.raises(ValueError, match="not a planned v6 run of arm U"):
        load("U", tmp_path)


def test_load_refuses_a_stale_raw_file(tmp_path):
    tmp_path.mkdir(exist_ok=True)
    (tmp_path / ".raw-v6-K-e01-run1.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="stale raw file"):
        load("K", tmp_path)


@pytest.mark.parametrize(
    "path,value",
    [
        (("rung",), "eval-v5"),
        (("arm",), "U"),
        (("box_id",), "e02"),
        (("run",), 4),
        (("ablation",), "none"),
        (("effort",), "high"),
    ],
)
def test_load_refuses_a_record_whose_evaluation_cell_names_another_run(tmp_path, path, value):
    record = v6_record(PLANS["K"][0])
    record["evaluation_cell"][path[0]] = value
    write_records(tmp_path, PLANS["K"][:1], lambda run: record)
    with pytest.raises(ValueError, match="evaluation_cell"):
        load("K", tmp_path)


def test_load_refuses_a_record_without_an_evaluation_cell(tmp_path):
    record = v6_record(PLANS["K"][0])
    del record["evaluation_cell"]
    write_records(tmp_path, PLANS["K"][:1], lambda run: record)
    with pytest.raises(ValueError, match="evaluation_cell"):
        load("K", tmp_path)


def test_load_refuses_a_record_that_searched_another_box(tmp_path):
    record = v6_record(PLANS["K"][0])
    record["parameter_box"] = {"angle_deg": [0.0, 1.0], "offset_mm": [0.0, 1.0]}
    write_records(tmp_path, PLANS["K"][:1], lambda run: record)
    with pytest.raises(ValueError, match="searched"):
        load("K", tmp_path)


def test_a_runner_error_record_has_no_box_and_no_trace_to_check(tmp_path):
    record = v6_record(PLANS["O"][0])
    record.update(status="runner_error", parameter_box=None, trace=[], ablation=None)
    write_records(tmp_path, PLANS["O"][:1], lambda run: record)
    assert len(load("O", tmp_path)["present"]) == 1


def test_load_refuses_a_record_that_shows_what_its_arm_withholds(tmp_path):
    write_records(tmp_path, PLANS["O"][:1], lambda run: v6_record(run, leak=True))
    with pytest.raises(ValueError, match="arm O"):
        load("O", tmp_path)


def test_load_refuses_a_record_whose_ablation_is_not_the_one_of_its_arm(tmp_path):
    record = v6_record(PLANS["K"][0])
    record["ablation"] = "none"
    write_records(tmp_path, PLANS["K"][:1], lambda run: record)
    with pytest.raises(ValueError, match="ablation"):
        load("K", tmp_path)


def test_load_refuses_a_file_that_is_not_a_json_object(tmp_path):
    tmp_path.mkdir(exist_ok=True)
    (tmp_path / f"{PLANS['U'][0]['name']}.json").write_text("[1]", encoding="utf-8")
    with pytest.raises(ValueError, match="JSON object"):
        load("U", tmp_path)


def test_the_records_of_a_stratum_come_in_plan_order(tmp_path):
    write_records(tmp_path, PLANS["K"], hits_chooser())
    loaded = load("K", tmp_path)
    needle = REPORT.stratum_records(loaded, "needle")
    near = REPORT.stratum_records(loaded, "near_miss")
    assert len(needle) == 200 and len(near) == 100
    assert [r["evaluation_cell"]["box_id"] for r in needle[:5]] == ["e01"] * 5
    assert [r["evaluation_cell"]["box_id"] for r in near[:5]] == ["e21"] * 5


# --- the report ---------------------------------------------------------------------------------


def loaded_arms(tmp_path, choosers=None):
    choosers = choosers or {}
    result = {}
    for arm in V6.ARMS:
        folder = tmp_path / V6.FOLDER_OF_ARM[arm]
        write_records(folder, PLANS[arm], choosers.get(arm) or (lambda run: None))
        result[arm] = load(arm, folder, label=f"assets/evaluation/v6/{V6.FOLDER_OF_ARM[arm]}")
    return result


def render(loaded, baselines=None, **kwargs):
    return REPORT.render(loaded, baselines=baselines or BASELINES, **kwargs)


def hits_for(u, k, o, claims=None):
    """A chooser per arm with the given needle hits out of 200 and optional near-miss claims."""
    claims = claims or {}
    return {
        arm: hits_chooser({(arm, "positive"): hits}, {(arm, "negative"): claims.get(arm, 0)})
        for arm, hits in (("U", u), ("K", k), ("O", o))
    }


def test_a_report_without_records_says_so_plainly_and_still_renders_every_stratum(tmp_path):
    text = render(loaded_arms(tmp_path))
    assert text.startswith("# Analyst evaluation, rung v6\n")
    assert "0 of 900 planned runs have a record." in text
    for arm, folder in (("U", "u"), ("K", "k"), ("O", "o")):
        assert (
            f"- Arm {arm}: 0 of 300 planned runs have a record in `assets/evaluation/v6/{folder}`."
            in text
        )
    assert "### needle boxes" in text and "### near_miss boxes" in text
    assert text.count("best baseline hit rate: 0.400") == 1
    assert "The outcome on the needle boxes is not evaluated" in text
    assert "Arm U on the needle boxes is not evaluated" in text
    assert "no record carries a commit yet" in text


def test_the_report_prints_the_arms_the_differences_the_baselines_and_the_registered_sentences(
    tmp_path,
):
    text = render(loaded_arms(tmp_path, hits_for(u=180, k=170, o=120)))
    assert (
        "hits: 180 of 200 scored runs measured a violated pose (Wilson 95% [0.851, 0.934])" in text
    )
    assert "hits: 170 of 200 scored runs measured a violated pose" in text
    assert "hits: 120 of 200 scored runs measured a violated pose" in text
    assert "difference K minus U in hit rate: -0.050 (Newcombe 95% [" in text
    assert "arm K 170 of 200, arm U 180 of 200)" in text
    assert "difference O minus U in hit rate: -0.300 (Newcombe 95% [" in text
    assert "random baseline: 115 of 6000 seeded draws" in text
    no_drop = V6.outcome_sentence_v6("K", 170, 200, 180, 200, {a: (0, 100) for a in V6.ARMS})
    assert no_drop in text
    drop = V6.outcome_sentence_v6("O", 120, 200, 180, 200, {a: (0, 100) for a in V6.ARMS})
    assert drop in text
    assert V6.COVERAGE_NOT_NEEDED in text and V6.LOOP_ADDS_HITS in text
    assert V6.COVERAGE_CARRIES not in text and V6.PRIOR_ALONE not in text


def test_a_drop_of_exactly_ten_points_in_arm_k_reads_that_the_block_carries_part_of_the_result(
    tmp_path,
):
    text = render(loaded_arms(tmp_path, hits_for(u=180, k=160, o=180)))
    assert V6.COVERAGE_CARRIES in text and V6.PRIOR_ALONE in text


def test_the_baseline_sentence_of_each_arm_follows_its_own_counts(tmp_path):
    text = render(loaded_arms(tmp_path, hits_for(u=180, k=170, o=76)))
    for arm, hits in (("U", 180), ("K", 170), ("O", 76)):
        assert V6.baseline_sentence(arm, hits, 200, 0.4, "needle") in text
    assert "Arm O on the needle boxes: the lower end of its Wilson 95% interval" in text
    assert "does not exceed the best no-model baseline rate, 0.400" in text


def test_the_model_only_arm_is_compared_with_the_best_baseline_in_its_own_line(tmp_path):
    text = render(loaded_arms(tmp_path, hits_for(u=180, k=170, o=140)))
    assert "Arm O (the model's prior alone) against the no-model baselines:" in text


def test_a_near_miss_false_alarm_is_named_in_the_report(tmp_path):
    text = render(loaded_arms(tmp_path, hits_for(u=180, k=170, o=160, claims={"O": 3})))
    assert (
        "A false alarm occurred on the near-miss boxes in arm O (U 0 of 100, K 0 of 100, O 3 of 100"
        in text
    )
    assert "false alarms: 3 of 100 scored runs" in text


def test_a_report_with_no_false_alarm_says_none_occurred(tmp_path):
    text = render(loaded_arms(tmp_path, hits_for(u=180, k=170, o=160)))
    assert "No arm raised a false alarm on the near-miss boxes" in text
    assert (
        "(the oracle labels these boxes negative, so a baseline hit would show a disagreement)"
        in text
    )


def test_an_arm_without_a_scored_run_leaves_the_difference_not_evaluated(tmp_path):
    chooser = hits_chooser({("U", "positive"): 180})
    loaded = loaded_arms(tmp_path, {"U": chooser})
    text = render(loaded)
    assert "difference K minus U in hit rate: not evaluated, an arm has no scored run" in text
    assert "difference O minus U in hit rate: not evaluated, an arm has no scored run" in text


def test_the_registration_section_names_the_heading_the_tag_the_arms_and_the_boxes(tmp_path):
    text = render(loaded_arms(tmp_path, hits_for(u=180, k=170, o=160)))
    assert V6.V6_AMENDMENT_HEADING in text
    assert f"tag `{V6.ARM_TAG}`, child of `{V6.BASE_TAG}`, commit `{SHA}`" in text
    assert "- Arm U: ablation `none`" in text
    assert (
        "- Arm K: ablation `omit_coverage`" in text
        and "- Arm O: ablation `withhold_results`" in text
    )
    assert V6.ENSEMBLE_SHA256 in text and f"seed {ENSEMBLE['seed']}" in text
    assert "20 needle and 20 near_miss boxes" in text
    assert "10 runs per needle box and 5 runs per near_miss box per arm" in text
    assert "900 planned runs in all" in text
    assert f"effort {V6.V6_EFFORT}" in text
    assert (
        "Outcome margin: arm K or arm O may hit 10 percentage points less often than arm U" in text
    )


def test_an_arm_that_ran_on_two_commits_is_flagged_in_the_registration(tmp_path):
    chooser = hits_chooser()
    flip = {"n": 0}

    def alternating(run):
        flip["n"] += 1
        return v6_record(run, sha=("a" if flip["n"] % 2 else "b") * 40)

    text = render(loaded_arms(tmp_path, {"U": chooser, "K": alternating}))
    assert "more than one commit: the arm changed during the campaign" in text
    assert f"`{'a' * 40}`, `{'b' * 40}`" in text


def test_arms_that_ran_on_different_commits_are_flagged_in_the_registration(tmp_path):
    chooser = {
        "U": lambda run: v6_record(run, sha="a" * 40),
        "K": lambda run: v6_record(run, sha="b" * 40),
    }
    text = render(loaded_arms(tmp_path, chooser))
    assert "the three arms did not all run the same code" in text
    same = render(loaded_arms(tmp_path / "same", {"U": hits_chooser(), "K": hits_chooser()}))
    assert "the three arms did not all run the same code" not in same


def test_the_registration_time_refuses_a_record_that_started_before_the_amendment(tmp_path):
    loaded = loaded_arms(tmp_path, hits_for(u=180, k=170, o=160))
    late = EV.parse_timestamp("2026-12-06T00:00:00Z")
    with pytest.raises(ValueError, match="precedes"):
        render(loaded, protocol_committed_at=late)
    early = EV.parse_timestamp("2026-12-02T10:00:00Z")
    text = render(loaded, protocol_committed_at=early)
    assert "first commit of the amendment is 2026-12-02T10:00:00+00:00" in text


def test_the_report_states_the_limits_in_plain_words(tmp_path):
    text = render(loaded_arms(tmp_path))
    assert "## Limits" in text
    assert V6.POWER_LIMIT in text
    assert "still describes the coverage block" in text
    assert "does not check a value that the model quotes" in text
    assert "removes one part of the interaction and does not show how the model uses it" in text


def test_the_report_names_a_missing_arm_and_refuses_to_render_without_all_three(tmp_path):
    loaded = loaded_arms(tmp_path)
    del loaded["O"]
    with pytest.raises(ValueError, match="O is missing"):
        render(loaded)


def test_a_report_with_missing_runs_lists_the_first_ones_and_counts_the_rest(tmp_path):
    loaded = loaded_arms(tmp_path, {"U": hits_chooser()})
    folder = tmp_path / "k"
    write_records(folder, PLANS["K"][:3], hits_chooser())
    loaded["K"] = load("K", folder, label="assets/evaluation/v6/k")
    text = render(loaded)
    assert "- Arm K: 3 of 300 planned runs have a record in `assets/evaluation/v6/k`." in text
    assert f"Runs without a record: {PLANS['K'][3]['name']}" in text
    assert "and 292 more." in text


def test_the_report_is_deterministic_and_free_of_dashes_and_safety_words(tmp_path):
    loaded = loaded_arms(tmp_path, hits_for(u=90, k=70, o=50, claims={"K": 1}))
    text = render(loaded)
    assert render(loaded) == text
    assert text.endswith("\n") and not text.endswith("\n\n")
    assert "—" not in text and "–" not in text
    for word in ("SAFE", "CERTIFIED", "COLLISION_FREE"):
        assert word not in text


def test_the_report_with_the_real_baselines_renders_both_strata(tmp_path):
    text = REPORT.render(loaded_arms(tmp_path, hits_for(u=180, k=170, o=160)))
    assert "grid baseline: 4 of 20 boxes" in text and "best baseline hit rate: 0.400" in text
    assert "baselines on needle: 20 boxes" in text
    assert "baselines on near_miss: 20 boxes" in text


# --- the command line ---------------------------------------------------------------------------


def run_report(tmp_path, *, repo=None, extra=(), ensemble=None):
    ensemble_path = tmp_path / "ensemble.json"
    ensemble_path.write_text(
        json.dumps(ensemble if ensemble is not None else ENSEMBLE, indent=1) + "\n",
        encoding="utf-8",
    )
    argv = [
        "--ensemble",
        str(ensemble_path),
        "--records-root",
        str(tmp_path),
        "--out",
        str(tmp_path / "out" / "report.md"),
    ]
    if repo is not None:
        argv += ["--repo", str(repo)]
    return REPORT.main(argv + list(extra))


def make_protocol_repo(tmp_path, committed, *, amendment=True):
    repo = tmp_path / "repo"
    (repo / "docs").mkdir(parents=True)
    text = "protocol\n" + (f"\n{V6.V6_AMENDMENT_HEADING}\nregistered\n" if amendment else "")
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
    assert REPORT.DEFAULT_OUT == Path("docs/analyst-evaluation-v6.md")
    assert REPORT.DEFAULT_RECORDS_ROOT == Path("assets/evaluation/v6")
    assert REPORT.DEFAULT_ENSEMBLE == Path("assets/evaluation/v6/ensemble.json")


def test_main_writes_the_report_when_no_record_exists_and_needs_no_git(tmp_path, capsys):
    assert run_report(tmp_path, repo=tmp_path / "not-a-repository") == 0
    text = (tmp_path / "out" / "report.md").read_text(encoding="utf-8")
    assert "0 of 900 planned runs have a record." in text
    assert "wrote " in capsys.readouterr().out


def test_main_is_byte_deterministic(tmp_path):
    write_records(tmp_path / "u", PLANS["U"], hits_chooser({("U", "positive"): 180}))
    repo = make_protocol_repo(tmp_path, "2026-12-02T10:00:00Z")
    assert run_report(tmp_path, repo=repo) == 0
    first = (tmp_path / "out" / "report.md").read_bytes()
    assert run_report(tmp_path, repo=repo) == 0
    assert (tmp_path / "out" / "report.md").read_bytes() == first
    assert b"hits: 180 of 200" in first


def test_main_checks_the_records_against_the_first_commit_of_the_amendment(tmp_path):
    write_records(tmp_path / "k", PLANS["K"][:5], hits_chooser())
    repo = make_protocol_repo(tmp_path, "2026-12-02T10:00:00Z")
    assert run_report(tmp_path, repo=repo) == 0
    text = (tmp_path / "out" / "report.md").read_text(encoding="utf-8")
    assert "first commit of the amendment is 2026-12-02T10:00:00+00:00" in text


def test_main_refuses_a_record_that_started_before_the_amendment(tmp_path, capsys):
    write_records(tmp_path / "k", PLANS["K"][:2], hits_chooser())
    repo = make_protocol_repo(tmp_path, "2026-12-06T10:00:00Z")
    assert run_report(tmp_path, repo=repo) == 2
    assert "precedes" in capsys.readouterr().out
    assert not (tmp_path / "out" / "report.md").exists()


def test_main_refuses_records_when_the_amendment_has_no_commit(tmp_path, capsys):
    write_records(tmp_path / "k", PLANS["K"][:2], hits_chooser())
    repo = make_protocol_repo(tmp_path, "2026-12-02T10:00:00Z", amendment=False)
    assert run_report(tmp_path, repo=repo) == 2
    assert "amendment" in capsys.readouterr().out


def test_main_refuses_a_missing_ensemble_file(tmp_path, capsys):
    argv = ["--ensemble", str(tmp_path / "none.json"), "--out", str(tmp_path / "report.md")]
    assert REPORT.main(argv) == 2
    assert "!!" in capsys.readouterr().out and not (tmp_path / "report.md").exists()


def test_main_refuses_boxes_that_are_not_the_registered_ones(tmp_path, capsys):
    moved = json.loads(json.dumps(ENSEMBLE))
    moved["boxes"][3]["box"][0] += 0.001
    assert run_report(tmp_path, repo=tmp_path, ensemble=moved) == 2
    assert "registered" in capsys.readouterr().out
    assert not (tmp_path / "out" / "report.md").exists()


def test_main_refuses_a_stale_raw_file(tmp_path, capsys):
    (tmp_path / "k").mkdir()
    (tmp_path / "k" / ".raw-v6-K-e01-run1.json").write_text("{}", encoding="utf-8")
    assert run_report(tmp_path, repo=tmp_path) == 2
    assert "stale raw file" in capsys.readouterr().out


def test_main_refuses_a_record_that_contradicts_its_arm(tmp_path, capsys):
    write_records(tmp_path / "o", PLANS["O"][:2], lambda run: v6_record(run, leak=True))
    assert run_report(tmp_path, repo=tmp_path) == 2
    assert "arm O" in capsys.readouterr().out


def test_the_ensemble_loader_runs_the_oracle_check_on_the_committed_file(monkeypatch):
    real = load_module("make_eval_ensemble")
    monkeypatch.setattr(REPORT.GEN, "load", real.load)
    assert REPORT.load_ensemble(ENSEMBLE_PATH)["seed"] == ENSEMBLE["seed"]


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
    for name in ("make_evaluation_report_v6", "analyst_eval_v6"):
        tree = ast.parse((ROOT / "scripts" / f"{name}.py").read_text(encoding="utf-8"))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported |= {alias.name.split(".")[0] for alias in node.names}
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        assert imported.isdisjoint(forbidden), (name, imported & forbidden)
