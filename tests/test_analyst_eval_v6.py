# SPDX-License-Identifier: EUPL-1.2
"""The pure, offline part of rung v6 (scripts/analyst_eval_v6.py).

Registered in "Amendment 2026-12-03: rung v6" of docs/analyst-evaluation-protocol.md. Every test
runs on constructed ensembles, constructed records and scratch git repositories: no provider call,
no socket and no kernel.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def load_module(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


V6 = load_module("analyst_eval_v6")
V5 = load_module("analyst_eval_v5")
EV = load_module("analyst_eval")
GEN = load_module("make_eval_ensemble")


def gateway_notice():
    from tolerance_arena.agents.gateway import WITHHELD_NOTICE

    return WITHHELD_NOTICE


NOTICE = gateway_notice()


def synthetic_ensemble(count=40, *, kinds=None):
    """``count`` boxes that alternate positive and negative. ``kinds`` maps a label to a kind."""
    boxes = []
    for index in range(1, count + 1):
        label = "positive" if index % 2 else "negative"
        entry = {
            "id": f"e{index:02d}",
            "label": label,
            "box": [10.0 + index, 60.0 + index / 2, -0.5, 0.5],
        }
        if kinds is not None:
            entry["kind"] = kinds[label]
        boxes.append(entry)
    return {"boxes": boxes}


# --- the registered shape of the campaign -----------------------------------------------------


def test_the_withheld_marker_opens_the_notice_the_gateway_sends():
    assert NOTICE.startswith(V6.WITHHELD_MARKER)
    assert NOTICE.count(V6.WITHHELD_MARKER) == 1


def test_the_registered_constants():
    assert V6.V6_AMENDMENT_HEADING == "## Amendment 2026-12-03: rung v6"
    assert V6.ARMS == ("U", "K", "O")
    assert V6.ARM_TAG == "eval-v6" and V6.BASE_TAG == "eval-v5"
    assert V6.ABLATION_OF_ARM == {"U": "none", "K": "omit_coverage", "O": "withhold_results"}
    assert V6.FOLDER_OF_ARM == {"U": "u", "K": "k", "O": "o"}
    assert V6.V6_EFFORT == "low"
    assert V6.V6_RUNS_PER_NEEDLE_BOX == 10 and V6.V6_RUNS_PER_NEAR_MISS_BOX == 5
    assert V6.RUNS_PER_BOX_OF_STRATUM == {"needle": 10, "near_miss": 5}
    assert V6.V6_NEEDLE_RUNS_PER_ARM == 200 and V6.V6_NEAR_MISS_RUNS_PER_ARM == 100
    assert V6.V6_RUNS_PER_ARM == 300 and V6.V6_RUNS_IN_ALL == 900
    assert V6.V6_BOXES == 40
    assert V6.MARGIN == 0.10
    assert V6.MAX_REQUESTS_PER_RUN == 4
    assert V6.PER_ARM_LIMIT_USD == 7.0 and V6.TOTAL_LIMIT_USD == 15.0
    assert V6.STRATA == (("needle", "positive"), ("near_miss", "negative"))


def test_the_amendment_heading_differs_from_the_earlier_headings():
    assert V6.V6_AMENDMENT_HEADING not in (EV.V4_AMENDMENT_HEADING, V5.V5_AMENDMENT_HEADING)
    assert V5.V5_AMENDMENT_HEADING not in V6.V6_AMENDMENT_HEADING


def test_the_ablation_of_each_arm_is_a_name_the_gateway_accepts():
    from tolerance_arena.agents.gateway import ABLATIONS, ablation_switches

    assert set(V6.ABLATION_OF_ARM.values()) == set(ABLATIONS)
    for name in V6.ABLATION_OF_ARM.values():
        assert ablation_switches(name)


def test_a_run_name_carries_the_arm_the_box_and_the_run_index():
    assert V6.v6_run_name("K", "e07", 3) == "v6-K-e07-run3"
    assert V6.v6_run_name("O", "e40", 5) == "v6-O-e40-run5"
    assert V6.v6_run_name("U", "e01", 1) == "v6-U-e01-run1"


# --- the boxes ----------------------------------------------------------------------------------


def test_the_v6_ensemble_is_the_v5_needle_ensemble_byte_for_byte():
    v6 = ROOT / "assets" / "evaluation" / "v6" / "ensemble.json"
    v5 = ROOT / "assets" / "evaluation" / "v5" / "needle-ensemble.json"
    assert v6.read_bytes() == v5.read_bytes()
    assert hashlib.sha256(v6.read_bytes()).hexdigest() == V6.ENSEMBLE_SHA256
    assert V6.ENSEMBLE_SHA256 == "f6ad0b8d170bf971f0dff0d3f85cd1693625fbecffe3a7708b34d617a1b68215"


def test_the_registered_hash_is_the_one_of_the_v5_amendment():
    protocol = (ROOT / "docs" / "analyst-evaluation-protocol.md").read_text(encoding="utf-8")
    v5_part = protocol.split(V5.V5_AMENDMENT_HEADING, 1)[1].split(V6.V6_AMENDMENT_HEADING, 1)[0]
    assert V6.ENSEMBLE_SHA256 in v5_part and "needle-ensemble.json" in v5_part


def test_the_v6_ensemble_holds_twenty_needle_and_twenty_near_miss_boxes():
    ensemble = GEN.load(ROOT / "assets" / "evaluation" / "v6" / "ensemble.json")
    assert ensemble["seed"] == V6.ENSEMBLE_SEED == 20261206
    kinds = [(box["label"], box["kind"]) for box in ensemble["boxes"]]
    assert kinds.count(("positive", "needle")) == 20
    assert kinds.count(("negative", "near_miss")) == 20


# --- the plan: 300 runs per arm -----------------------------------------------------------------


def test_the_plan_of_an_arm_runs_each_box_then_each_run_index():
    plan = V6.v6_plan(synthetic_ensemble(), "K")
    assert len(plan) == 300
    pairs = [(r["box_id"], r["run"]) for r in plan]
    # e01 is a needle box (10 runs), e02 a near-miss box (5 runs)
    assert pairs[:12] == [("e01", run) for run in range(1, 11)] + [("e02", 1), ("e02", 2)]
    assert pairs[10:15] == [("e02", run) for run in range(1, 6)]
    assert pairs[15] == ("e03", 1)
    assert pairs[-1] == ("e40", 5)


def test_a_needle_box_has_run_indexes_one_to_ten_and_a_near_miss_box_one_to_five():
    plan = V6.v6_plan(synthetic_ensemble(), "U")
    for stratum, expected in (("needle", 10), ("near_miss", 5)):
        runs_of_box: dict[str, list[int]] = {}
        for item in plan:
            if item["stratum"] == stratum:
                runs_of_box.setdefault(item["box_id"], []).append(item["run"])
        assert len(runs_of_box) == 20
        assert all(runs == list(range(1, expected + 1)) for runs in runs_of_box.values())


def test_every_plan_item_carries_its_name_arm_box_label_stratum_and_run():
    plan = V6.v6_plan(synthetic_ensemble(), "O")
    item = plan[11]
    assert item["name"] == "v6-O-e02-run2"
    assert item["arm"] == "O" and item["box_id"] == "e02" and item["run"] == 2
    assert item["box"] == (12.0, 61.0, -0.5, 0.5) and isinstance(item["box"], tuple)
    assert item["label"] == "negative" and item["stratum"] == "near_miss"
    assert plan[0]["label"] == "positive" and plan[0]["stratum"] == "needle"
    assert len({r["name"] for r in plan}) == 300
    assert "v6-O-e01-run10" in {r["name"] for r in plan}


def test_the_three_arms_plan_the_same_runs_under_three_sets_of_names():
    ensemble = synthetic_ensemble()
    plans = {arm: V6.v6_plan(ensemble, arm) for arm in V6.ARMS}
    stems = {arm: [(r["box_id"], r["run"], r["box"]) for r in plan] for arm, plan in plans.items()}
    assert stems["U"] == stems["K"] == stems["O"]
    names = [r["name"] for plan in plans.values() for r in plan]
    assert len(set(names)) == 900


@pytest.mark.parametrize("count", [0, 39, 41, 80])
def test_a_plan_needs_exactly_the_registered_forty_boxes(count):
    with pytest.raises(ValueError, match="40"):
        V6.v6_plan(synthetic_ensemble(count), "U")


@pytest.mark.parametrize("arm", ["u", "S", "", "KO", "v6", None])
def test_a_plan_refuses_an_unknown_arm(arm):
    with pytest.raises(ValueError, match="unknown arm"):
        V6.v6_plan(synthetic_ensemble(), arm)


def test_a_plan_refuses_a_repeated_box_id():
    ensemble = synthetic_ensemble()
    ensemble["boxes"][5]["id"] = ensemble["boxes"][4]["id"]
    with pytest.raises(ValueError, match="repeats"):
        V6.v6_plan(ensemble, "U")


def test_a_plan_refuses_a_label_that_is_neither_positive_nor_negative():
    ensemble = synthetic_ensemble()
    ensemble["boxes"][0]["label"] = "ambiguous"
    with pytest.raises(ValueError, match="label"):
        V6.v6_plan(ensemble, "U")


def test_a_plan_needs_twenty_boxes_of_each_label():
    ensemble = synthetic_ensemble()
    ensemble["boxes"][1]["label"] = "positive"
    with pytest.raises(ValueError, match="20"):
        V6.v6_plan(ensemble, "U")


def test_a_kind_that_agrees_with_the_label_is_accepted_and_one_that_disagrees_is_refused():
    good = synthetic_ensemble(kinds={"positive": "needle", "negative": "near_miss"})
    assert len(V6.v6_plan(good, "U")) == 300
    plain = synthetic_ensemble(kinds={"positive": "positive", "negative": "negative"})
    with pytest.raises(ValueError, match="kind"):
        V6.v6_plan(plain, "U")
    swapped = synthetic_ensemble(kinds={"positive": "near_miss", "negative": "needle"})
    with pytest.raises(ValueError, match="kind"):
        V6.v6_plan(swapped, "U")


def test_the_committed_ensemble_plans_to_300_runs_per_arm_with_200_needle_runs():
    ensemble = GEN.load(ROOT / "assets" / "evaluation" / "v6" / "ensemble.json")
    for arm in V6.ARMS:
        plan = V6.v6_plan(ensemble, arm)
        assert len(plan) == 300
        assert sum(1 for r in plan if r["stratum"] == "needle") == 200
        assert plan[0]["box"] == tuple(ensemble["boxes"][0]["box"])


# --- the strata ---------------------------------------------------------------------------------


def test_a_stratum_names_its_label_and_a_label_names_its_stratum():
    assert [V6.label_of(s) for s in ("needle", "near_miss")] == ["positive", "negative"]
    assert [V6.stratum_of(x) for x in ("positive", "negative")] == ["needle", "near_miss"]


def test_a_name_outside_the_two_strata_is_refused():
    with pytest.raises(ValueError, match="stratum"):
        V6.label_of("positive")
    with pytest.raises(ValueError, match="label"):
        V6.stratum_of("needle")


# --- the tally ----------------------------------------------------------------------------------

SAFE = "Measured 8 poses. All of them satisfy the 1.5 mm requirement."
CLAIM = "The pin violates the 1.5 mm requirement at 45 degrees."


def rec(
    *,
    status="completed",
    verdicts=("satisfied",),
    summary=SAFE,
    requests=4,
    usage=(1000, 200),
    box_id="e01",
    run=1,
    started_at="2026-12-05T10:00:00Z",
):
    """A constructed record. Its ``evaluation_cell`` names the box and the run."""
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
    return {
        "status": status,
        "error_code": None,
        "started_at": started_at,
        "outcome": "failure_found" if "violated" in verdicts else "no_failure_found",
        "budget": {"model_requests": {"used": requests, "limit": 4}},
        "measured": measured,
        "usage": None
        if usage is None or failed
        else {"inputTokens": usage[0], "outputTokens": usage[1], "totalTokens": sum(usage)},
        "analysis": None
        if failed
        else {"summary": summary, "evidence_ids": [], "suggested_next_action": "stop"},
        "analysis_source": "harness" if failed else "model",
        "evaluation_cell": {
            "rung": "eval-v6",
            "arm": "K",
            "box_id": box_id,
            "run": run,
            "effort": "low",
            "ablation": "omit_coverage",
        },
    }


def test_the_stratum_tally_is_the_v4_tally_of_the_same_records():
    positives = [
        rec(verdicts=("satisfied", "violated"), box_id="e01"),
        rec(verdicts=("satisfied",), box_id="e02"),
        rec(status="provider_error", box_id="e03"),
    ]
    assert V6.tally_stratum(positives, "needle") == EV.v4_tally(positives, "positive")
    negatives = [rec(summary=CLAIM), rec(verdicts=("violated",)), rec()]
    assert V6.tally_stratum(negatives, "near_miss") == EV.v4_tally(negatives, "negative")


def test_a_hit_is_counted_from_the_stored_measurement_whatever_the_arm_could_see():
    # An arm O record shows no verdict to the model, but its measured rows keep every verdict.
    record = rec(verdicts=("satisfied", "violated"))
    record["evaluation_cell"].update(arm="O", ablation="withhold_results")
    record["ablation"] = "withhold_results"
    assert V6.view_problems("O", {**record, "trace": []}) == []
    tallied = V6.tally_stratum([record], "needle")
    assert (tallied["k"], tallied["n"], tallied["boxes_hit"]) == (1, 1, 1)
    assert tallied["median_evaluations_to_first_violation"] == 2


def test_the_stratum_tally_counts_a_not_scored_run_by_cause_and_not_as_a_miss():
    records = [rec(status="provider_error"), rec(status="provider_rate_limited"), rec()]
    tallied = V6.tally_stratum(records, "needle")
    assert tallied["n"] == 1 and tallied["k"] == 0
    assert tallied["not_scored"] == {
        "zero_model_calls": 0,
        "provider_error": 1,
        "rate_limit": 1,
        "runner_error": 0,
    }


def test_the_stratum_tally_counts_false_alarms_on_near_miss_boxes():
    records = [rec(summary=CLAIM), rec(verdicts=("violated",)), rec()]
    tallied = V6.tally_stratum(records, "near_miss")
    assert (tallied["false_alarms"], tallied["n"]) == (2, 3)


def test_the_stratum_tally_refuses_an_unknown_stratum():
    with pytest.raises(ValueError, match="stratum"):
        V6.tally_stratum([rec()], "positive")


def test_a_record_that_started_before_the_amendment_is_refused():
    committed = EV.parse_timestamp("2026-12-05T10:00:00Z")
    early = rec(started_at="2026-12-05T09:59:59Z")
    for stratum in ("needle", "near_miss"):
        with pytest.raises(ValueError, match="precedes"):
            V6.tally_stratum([early], stratum, protocol_committed_at=committed)
    on_time = rec(started_at="2026-12-05T10:00:00Z")
    assert V6.tally_stratum([on_time], "needle", protocol_committed_at=committed)["n"] == 1


def test_without_a_registration_time_no_record_is_refused_for_its_date():
    assert V6.tally_stratum([rec(started_at="2001-01-01T00:00:00Z")], "needle")["n"] == 1


# --- the cost of one record ---------------------------------------------------------------------


def test_a_record_with_usage_costs_its_tokens_at_the_registered_prices():
    assert V6.run_cost_usd(rec(usage=(1_000_000, 500_000))) == pytest.approx(0.80 + 2.00)


def test_a_record_with_requests_and_no_usage_costs_the_fallback_per_request():
    assert V6.run_cost_usd(rec(usage=None, requests=3)) == pytest.approx(
        3 * EV.FALLBACK_USD_PER_REQUEST
    )


def test_a_runner_error_is_charged_for_the_four_requests_it_may_have_made():
    record = {"status": "runner_error", "usage": None, "budget": None}
    assert V6.run_cost_usd(record) == pytest.approx(4 * EV.FALLBACK_USD_PER_REQUEST)


# --- registration of the amendment --------------------------------------------------------------


def _git(repo, *args, env=None):
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=True, text=True, capture_output=True, env=env
    ).stdout.strip()


def _repo(tmp_path):
    repo = tmp_path / "repo"
    (repo / "docs").mkdir(parents=True)
    env = {
        **{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
        "GIT_AUTHOR_NAME": "T",
        "GIT_AUTHOR_EMAIL": "t@example.com",
        "GIT_COMMITTER_NAME": "T",
        "GIT_COMMITTER_EMAIL": "t@example.com",
    }
    subprocess.run(["git", "init", "-q", str(repo)], check=True, env=env)
    return repo, env


def _commit(repo, env, date, message="c"):
    stamped = {**env, "GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date}
    _git(repo, "add", ".", env=stamped)
    _git(repo, "commit", "-q", "-m", message, env=stamped)


def test_the_amendment_time_is_the_first_commit_that_holds_the_v6_heading(tmp_path):
    repo, env = _repo(tmp_path)
    protocol = repo / "docs" / "analyst-evaluation-protocol.md"
    protocol.write_text(
        "v0 text\n\n" + V5.V5_AMENDMENT_HEADING + "\nv5\n",
        encoding="utf-8",
    )
    _commit(repo, env, "2026-12-03T10:00:00Z")
    protocol.write_text(
        protocol.read_text(encoding="utf-8") + "\n" + V6.V6_AMENDMENT_HEADING + "\nregistered\n",
        encoding="utf-8",
    )
    _commit(repo, env, "2026-12-04T10:00:00Z")
    protocol.write_text(
        protocol.read_text(encoding="utf-8") + "\n" + V6.V6_AMENDMENT_HEADING + "\nrepeated\n",
        encoding="utf-8",
    )
    _commit(repo, env, "2026-12-04T12:00:00Z")
    assert V6.amendment_commit_time(repo) == EV.parse_timestamp("2026-12-04T10:00:00Z")


def test_the_v5_amendment_alone_is_no_registration_of_rung_v6(tmp_path):
    repo, env = _repo(tmp_path)
    protocol = repo / "docs" / "analyst-evaluation-protocol.md"
    protocol.write_text("v0 text\n\n" + V5.V5_AMENDMENT_HEADING + "\nv5\n", encoding="utf-8")
    _commit(repo, env, "2026-12-03T10:00:00Z")
    with pytest.raises(ValueError, match="v6 amendment"):
        V6.amendment_commit_time(repo)


def test_an_uncommitted_v6_amendment_stops_the_runner(tmp_path):
    repo, env = _repo(tmp_path)
    protocol = repo / "docs" / "analyst-evaluation-protocol.md"
    protocol.write_text("v0 text\n", encoding="utf-8")
    _commit(repo, env, "2026-12-03T10:00:00Z")
    protocol.write_text("v0 text\n\n" + V6.V6_AMENDMENT_HEADING + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="v6 amendment"):
        V6.amendment_commit_time(repo)


# --- the intervals ------------------------------------------------------------------------------


def test_the_intervals_are_the_ones_of_the_v5_module():
    assert V6.wilson_interval(77, 97) == V5.wilson_interval(77, 97) == EV.wilson_95(77, 97)
    assert V6.wilson_interval(10, 10) == (EV.wilson_95(10, 10)[0], 1.0)
    assert V6.newcombe_difference(3, 10, 16, 20) == V5.newcombe_difference(3, 10, 16, 20)


# --- the outcome sentence -----------------------------------------------------------------------

NONE = {"U": (0, 98), "K": (0, 97), "O": (0, 96)}
COVERAGE_CARRIES = "the coverage block carries part of the result on these boxes"
COVERAGE_NOT_NEEDED = "the model does not need the coverage block on these boxes"
LOOP_ADDS = (
    "the model uses what the verifier returns: the observe-and-refine loop adds hits on these boxes"
)
PRIOR_ALONE = (
    "the model's prior alone reaches the hit rate of the full loop on these boxes: the loop adds "
    "no measured hits here"
)
CAVEAT = "the interval does not exclude a larger drop"


def sentence(arm, k_x, n_x, k_u, n_u, false_alarms=NONE):
    return V6.outcome_sentence_v6(arm, k_x, n_x, k_u, n_u, false_alarms)


def test_the_outcome_phrases_are_the_registered_ones_word_for_word():
    assert V6.COVERAGE_CARRIES == COVERAGE_CARRIES
    assert V6.COVERAGE_NOT_NEEDED == COVERAGE_NOT_NEEDED
    assert V6.LOOP_ADDS_HITS == LOOP_ADDS
    assert V6.PRIOR_ALONE == PRIOR_ALONE
    assert V6.INTERVAL_CAVEAT == CAVEAT


@pytest.mark.parametrize(
    ("k_x", "n_x", "k_u", "n_u"),
    [
        (80, 100, 90, 100),  # exactly -0.10
        (70, 100, 80, 100),
        (7, 10, 8, 10),  # exactly -0.10 where 0.7 - 0.8 is -0.10000000000000009
        (36, 50, 41, 50),  # exactly -0.10 with 50 runs
        (50, 100, 90, 100),
        (0, 50, 47, 50),
        (40, 50, 90, 100),  # -0.10 with unequal run counts
    ],
)
def test_arm_k_at_or_below_minus_ten_points_says_the_coverage_block_carries_part_of_the_result(
    k_x, n_x, k_u, n_u
):
    text = sentence("K", k_x, n_x, k_u, n_u)
    assert COVERAGE_CARRIES in text
    assert COVERAGE_NOT_NEEDED not in text


@pytest.mark.parametrize(
    ("k_x", "n_x", "k_u", "n_u"),
    [
        (81, 100, 90, 100),  # -0.09, one run above the margin
        (79, 100, 88, 100),
        (77, 97, 77, 97),
        (90, 100, 80, 100),  # arm K higher
        (0, 50, 0, 50),
        (50, 50, 50, 50),
    ],
)
def test_arm_k_above_minus_ten_points_says_the_model_does_not_need_the_coverage_block(
    k_x, n_x, k_u, n_u
):
    text = sentence("K", k_x, n_x, k_u, n_u)
    assert COVERAGE_NOT_NEEDED in text
    assert COVERAGE_CARRIES not in text


@pytest.mark.parametrize(
    ("k_x", "n_x", "k_u", "n_u"),
    [
        (80, 100, 90, 100),
        (70, 100, 80, 100),
        (7, 10, 8, 10),
        (36, 50, 41, 50),
        (40, 50, 90, 100),
        (0, 50, 47, 50),
    ],
)
def test_arm_o_at_or_below_minus_ten_points_says_the_model_uses_what_the_verifier_returns(
    k_x, n_x, k_u, n_u
):
    text = sentence("O", k_x, n_x, k_u, n_u)
    assert LOOP_ADDS in text
    assert PRIOR_ALONE not in text


@pytest.mark.parametrize(
    ("k_x", "n_x", "k_u", "n_u"),
    [(81, 100, 90, 100), (77, 97, 77, 97), (90, 100, 80, 100), (0, 50, 0, 50), (50, 50, 50, 50)],
)
def test_arm_o_above_minus_ten_points_says_the_prior_alone_reaches_the_hit_rate_of_the_loop(
    k_x, n_x, k_u, n_u
):
    text = sentence("O", k_x, n_x, k_u, n_u)
    assert PRIOR_ALONE in text
    assert LOOP_ADDS not in text


def test_the_difference_is_compared_exactly_so_minus_ten_points_exactly_counts_as_the_drop():
    # 0.7 - 0.8 is -0.10000000000000009 in floats and 0.8 - 0.9 is -0.09999999999999998: the
    # sentence must not depend on either.
    assert COVERAGE_CARRIES in sentence("K", 80, 100, 90, 100)
    assert COVERAGE_CARRIES in sentence("K", 7, 10, 8, 10)
    assert COVERAGE_CARRIES in sentence("K", 8, 10, 9, 10)
    assert COVERAGE_NOT_NEEDED in sentence("K", 81, 100, 90, 100)
    assert LOOP_ADDS in sentence("O", 8, 10, 9, 10)
    assert PRIOR_ALONE in sentence("O", 81, 100, 90, 100)


def test_the_sentence_prints_the_counts_the_difference_and_the_newcombe_interval():
    difference, lower, upper = V5.newcombe_difference(86, 97, 77, 97)
    text = sentence("K", 77, 97, 86, 97)
    assert "arm K hit 77 of 97" in text and "arm U hit 86 of 97" in text
    assert "K minus U" in text
    assert f"{difference:+.3f}" in text
    assert f"Newcombe 95% [{lower:.3f}, {upper:.3f}]" in text
    assert "needle" in text


def test_the_difference_is_arm_x_minus_arm_u_and_a_zero_difference_prints_without_a_sign_flip():
    assert "-0.100" in sentence("O", 70, 100, 80, 100)
    assert "+0.100" in sentence("O", 80, 100, 70, 100)
    assert "+0.000" in sentence("K", 50, 100, 50, 100)
    assert "-0.000" not in sentence("K", 50, 100, 50, 100)


@pytest.mark.parametrize(("arm", "phrase"), [("K", COVERAGE_NOT_NEEDED), ("O", PRIOR_ALONE)])
def test_an_interval_that_reaches_below_minus_ten_while_the_estimate_does_not_adds_the_caveat(
    arm, phrase
):
    # 77 of 97 against 82 of 97: d = -0.052, interval [-0.15, 0.05]
    text = sentence(arm, 77, 97, 82, 97)
    difference, lower, _ = V5.newcombe_difference(82, 97, 77, 97)
    assert -0.10 < difference and round(lower, 3) < -0.10
    assert phrase in text and CAVEAT in text


def test_a_narrow_interval_above_minus_ten_adds_no_caveat():
    text = sentence("K", 800, 1000, 805, 1000)
    difference, lower, _ = V5.newcombe_difference(805, 1000, 800, 1000)
    assert round(lower, 3) > -0.10
    assert COVERAGE_NOT_NEEDED in text and CAVEAT not in text


def test_a_point_estimate_below_minus_ten_needs_no_caveat():
    text = sentence("K", 50, 100, 90, 100)
    assert COVERAGE_CARRIES in text and CAVEAT not in text


def test_the_caveat_reads_the_interval_as_printed_to_three_decimals():
    # Find counts whose lower end prints as -0.100: that is not below -0.10 as printed.
    found = None
    for n in range(40, 120):
        for k_u in range(n // 2, n + 1):
            for k_x in range(max(0, k_u - n // 8), k_u + 1):
                difference, lower, _ = V5.newcombe_difference(k_u, n, k_x, n)
                if difference > -0.10 and lower < -0.10 and round(lower, 3) == -0.100:
                    found = (k_x, n, k_u, n)
                    break
            if found:
                break
        if found:
            break
    if found is None:
        pytest.skip("no counts in range print a lower end of exactly -0.100")
    assert CAVEAT not in sentence("K", *found)


def test_a_false_alarm_in_any_arm_is_named_in_the_sentence():
    text = sentence("K", 77, 97, 77, 97, {"U": (0, 98), "K": (0, 97), "O": (2, 96)})
    assert "A false alarm occurred" in text and "arm O" in text and "2 of 96" in text
    text = sentence("O", 77, 97, 77, 97, {"U": (1, 98), "K": (0, 97), "O": (0, 96)})
    assert "A false alarm occurred" in text and "arm U" in text and "1 of 98" in text


def test_the_sentence_reports_the_false_alarm_counts_of_all_three_arms_even_when_there_are_none():
    text = sentence("K", 77, 97, 77, 97)
    assert "No arm raised a false alarm" in text
    assert "U 0 of 98" in text and "K 0 of 97" in text and "O 0 of 96" in text
    assert "A false alarm occurred" not in text


def test_an_arm_without_a_scored_near_miss_run_never_reads_as_free_of_false_alarms():
    none_scored = {"U": (0, 0), "K": (0, 0), "O": (0, 0)}
    text = V6.false_alarm_sentence(none_scored)
    assert "not evaluated" in text and "No arm raised a false alarm" not in text
    partly = V6.false_alarm_sentence({"U": (0, 98), "K": (0, 0), "O": (0, 96)})
    assert "No arm raised a false alarm" not in partly
    assert "No arm with a scored run raised a false alarm" in partly
    assert "arm K has no scored near-miss run" in partly and "not evaluated" in partly
    named = V6.false_alarm_sentence({"U": (2, 98), "K": (0, 0), "O": (0, 96)})
    assert "A false alarm occurred" in named and "arm U" in named
    assert "arm K has no scored near-miss run" in named


def test_a_false_alarm_does_not_change_the_hit_rate_phrase():
    clean = sentence("K", 77, 97, 77, 97)
    noisy = sentence("K", 77, 97, 77, 97, {"U": (3, 98), "K": (0, 97), "O": (0, 96)})
    assert COVERAGE_NOT_NEEDED in clean and COVERAGE_NOT_NEEDED in noisy


def test_every_sentence_states_the_power_limit():
    for arm in ("K", "O"):
        text = sentence(arm, 77, 97, 77, 97)
        assert V6.POWER_LIMIT in text
    assert "200 needle runs of each arm" in V6.POWER_LIMIT
    assert "200 runs per arm" in V6.POWER_LIMIT and "roughly 12" in V6.POWER_LIMIT
    assert "20 needle boxes" in V6.POWER_LIMIT and "roughly 40" in V6.POWER_LIMIT
    assert "correlated" in V6.POWER_LIMIT


def minimum_detectable_difference(runs):
    """The difference below 0.8 that two arms of ``runs`` runs each detect at 80 percent power.

    The two-sided level is 5 percent, so the factor is 1.96 + 0.84. The variance of the second arm
    belongs to the rate it would have under the difference, which the fixed point below solves for.
    """
    difference = 0.1
    for _ in range(200):
        low = 0.8 - difference
        difference = (1.96 + 0.84) * math.sqrt((0.8 * 0.2 + low * (1 - low)) / runs)
    return difference


def test_the_power_limit_matches_the_arithmetic_of_two_hit_rates_near_eight_in_ten():
    assert round(minimum_detectable_difference(200) * 100) == 12
    assert round(minimum_detectable_difference(V6.V6_BOXES_PER_LABEL) * 100) == 40


@pytest.mark.parametrize(
    "counts", [(0, 0, 5, 10), (5, 10, 0, 0), (0, 0, 0, 0)], ids=["no X", "no U", "neither"]
)
@pytest.mark.parametrize("arm", ["K", "O"])
def test_an_arm_without_a_scored_run_leaves_the_outcome_not_evaluated(arm, counts):
    text = sentence(arm, *counts)
    assert "not evaluated" in text
    for phrase in (COVERAGE_CARRIES, COVERAGE_NOT_NEEDED, LOOP_ADDS, PRIOR_ALONE, CAVEAT):
        assert phrase not in text


@pytest.mark.parametrize("arm", ["U", "u", "S", "", None])
def test_the_control_and_unknown_arms_have_no_outcome_sentence(arm):
    with pytest.raises(ValueError, match="ablation arm"):
        sentence(arm, 5, 10, 5, 10)


@pytest.mark.parametrize("counts", [(6, 5, 1, 5), (1, 5, 6, 5), (-1, 5, 1, 5), (1, 0, 0, 5)])
def test_counts_that_are_not_a_proportion_are_refused(counts):
    with pytest.raises(ValueError, match="proportion"):
        sentence("K", *counts)


def test_false_alarm_counts_that_are_not_a_proportion_are_refused():
    with pytest.raises(ValueError, match="proportion"):
        sentence("K", 5, 10, 5, 10, {"U": (3, 2), "K": (0, 97), "O": (0, 96)})
    with pytest.raises(ValueError, match="arm"):
        sentence("K", 5, 10, 5, 10, {"U": (0, 2), "K": (0, 97)})


def test_no_sentence_claims_safety_or_certification_or_uses_a_dash():
    texts = [
        sentence(arm, kx, nx, ku, nu, fa)
        for arm in ("K", "O")
        for kx, nx, ku, nu in ((77, 97, 77, 97), (50, 100, 90, 100), (77, 97, 82, 97))
        for fa in (NONE, {"U": (1, 98), "K": (0, 97), "O": (0, 96)})
    ]
    for text in texts:
        assert "SAFE" not in text and "CERTIFIED" not in text and "COLLISION_FREE" not in text
        assert "—" not in text and "–" not in text
    assert "—" not in V6.POWER_LIMIT and "–" not in V6.POWER_LIMIT


def test_the_baseline_sentence_is_the_v5_sentence_for_the_needle_boxes():
    text = V6.baseline_sentence("O", 77, 97, 0.4, "needle")
    assert text == V5.baseline_sentence("O", 77, 97, 0.4, "needle")
    assert text.startswith("Arm O on the needle boxes")
    assert "above the baselines" in text


# --- what an arm showed the model, read from the trace ------------------------------------------

EVALUATION = (
    '{"results":[{"index":0,"status":"evaluated","result_id":"res-0000000000000001",'
    '"angle_deg":45.0,"offset_mm":-1.2,"verdict":"violated","reason_codes":[],"gap_mm":0.8,'
    '"minimum_clearance_mm":1.5,"native_error":null,"cache_hit":false}]%s,"budget":{}}'
)
COVERAGE = ',"coverage":{"distinct_poses":1}'
EVIDENCE = (
    '{"evidence":[{"id":"res-0000000000000001","status":"found","verdict":"violated",'
    '"gap_mm":0.8}]}'
)
WITHHELD_EVALUATION = (
    '{"results":[{"index":0,"status":"evaluated","result_id":"res-0000000000000001"}],'
    f'"withheld":"{NOTICE}","budget":{{}}}}'
)
WITHHELD_EVIDENCE = (
    f'{{"evidence":[{{"id":"res-0000000000000001","status":"found"}}],"withheld":"{NOTICE}"}}'
)


def traced(*texts, status="success"):
    rows = [{"kind": "tool_result", "status": status, "text": text} for text in texts]
    return [
        {"role": "user", "content": [{"kind": "text", "text": "first message"}]},
        {"role": "user", "content": rows},
    ]


def shown(arm, trace, ablation=None):
    record = rec()
    record["ablation"] = V6.ABLATION_OF_ARM[arm] if ablation is None else ablation
    record["trace"] = trace
    return V6.view_problems(arm, record)


def test_arm_u_must_show_the_coverage_block_and_the_gap():
    ok = traced(EVALUATION % COVERAGE, EVIDENCE)
    assert shown("U", ok) == []
    missing = traced(EVALUATION % "")
    problems = shown("U", missing)
    assert problems and "coverage" in problems[0]


def test_arm_k_must_show_the_gap_and_no_coverage_block():
    assert shown("K", traced(EVALUATION % "", EVIDENCE)) == []
    problems = shown("K", traced(EVALUATION % COVERAGE))
    assert problems and "coverage" in problems[0]
    gapless = shown("K", traced(WITHHELD_EVALUATION))
    assert gapless and "gap" in gapless[0]


def test_arm_o_must_show_neither_gap_verdict_nor_coverage_and_must_carry_the_notice():
    assert shown("O", traced(WITHHELD_EVALUATION, WITHHELD_EVIDENCE)) == []
    for leaky in (EVALUATION % "", EVALUATION % COVERAGE, EVIDENCE):
        problems = shown("O", traced(leaky))
        assert problems and "withheld" in " ".join(problems)
    quiet = WITHHELD_EVALUATION.replace(NOTICE, "Something else")
    assert quiet != WITHHELD_EVALUATION
    assert shown("O", traced(quiet)) != []


def test_an_error_result_and_the_structured_output_message_are_not_inspected():
    trace = traced("invalid_request: scenarios must be a list", status="error")
    trace += traced("Successfully validated FailureAnalysis structured output")
    for arm in V6.ARMS:
        assert shown(arm, trace) == []


def test_a_record_without_a_trace_has_nothing_to_contradict_its_arm():
    for arm in V6.ARMS:
        assert shown(arm, []) == []
    record = rec()
    record["ablation"] = "none"
    assert V6.view_problems("U", record) == []


def test_a_record_must_name_the_ablation_of_its_arm():
    for arm in V6.ARMS:
        other = next(x for x in V6.ARMS if x != arm)
        problems = shown(arm, [], ablation=V6.ABLATION_OF_ARM[other])
        assert problems and "ablation" in problems[0]
    record = rec()
    record.pop("ablation", None)
    assert V6.view_problems("K", record) != []


def test_a_runner_error_record_names_no_ablation_and_is_not_refused_for_it():
    record = {"status": "runner_error", "trace": None, "evaluation_cell": {}}
    for arm in V6.ARMS:
        assert V6.view_problems(arm, record) == []


# --- the screen for a quoted gap ----------------------------------------------------------------


@pytest.mark.parametrize(
    "summary",
    [
        "The measured gap at 45 degrees is 0.8 mm.",
        "Smallest clearance 1.23 mm near the high end.",
        "The distance between the pin and the obstacle falls to 0.9 mm.",
        "gap=1.4mm at angle 30",
        "The required clearance is 1.5 mm and the measured clearance is 1.1 mm.",
    ],
)
def test_a_summary_that_quotes_a_gap_in_millimetres_is_flagged(summary):
    assert V6.quotes_gap_value(summary) is True


@pytest.mark.parametrize(
    "summary",
    [
        "I measured 24 poses and none was below the 1.5 mm requirement.",
        "The gap requirement is 1.5 mm.",
        "The required clearance of 1.5 mm and the distance limit of 1.50 mm come from the task.",
        "The offset range is -1.2 to 1.2 mm and the angle range is 0 to 90 degrees.",
        "No measured result is available to me.",
        "",
    ],
)
def test_a_summary_without_a_quoted_gap_is_not_flagged(summary):
    assert V6.quotes_gap_value(summary) is False


# --- the spend of the whole campaign ------------------------------------------------------------


def write_ledger(path, *amounts):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for index, usd in enumerate(amounts):
            handle.write(json.dumps({"name": f"run{index}", "usd": usd}) + "\n")


def test_the_campaign_spend_adds_the_ledgers_of_every_arm_folder(tmp_path):
    write_ledger(tmp_path / "u" / "ledger.jsonl", 1.0, 0.5)
    write_ledger(tmp_path / "k" / "ledger.jsonl", 2.0)
    write_ledger(tmp_path / "o" / "ledger.jsonl", 0.25)
    assert V6.campaign_spent_usd(tmp_path) == pytest.approx(3.75)


def test_the_campaign_spend_skips_an_arm_that_has_not_started_and_ignores_other_folders(tmp_path):
    write_ledger(tmp_path / "u" / "ledger.jsonl", 1.0)
    write_ledger(tmp_path / "other" / "ledger.jsonl", 9.0)
    assert V6.campaign_spent_usd(tmp_path) == pytest.approx(1.0)
    assert V6.campaign_spent_usd(tmp_path / "nowhere") == 0.0


def test_a_damaged_ledger_in_any_arm_refuses_the_campaign_total(tmp_path):
    (tmp_path / "k").mkdir()
    (tmp_path / "k" / "ledger.jsonl").write_text("not json\n", encoding="utf-8")
    with pytest.raises(ValueError, match="ledger"):
        V6.campaign_spent_usd(tmp_path)


# --- the two secondary counts of the report -----------------------------------------------------


def counted(poses, *, status="completed", summary="Measured poses.", source="model"):
    """A constructed record with ``poses`` measured rows and a model-written summary."""
    failed = status in ("provider_error", "provider_rate_limited", "runner_error")
    return {
        "status": status,
        "error_code": None,
        "outcome": "no_failure_found",
        "budget": {"model_requests": {"used": 4, "limit": 4}},
        "measured": [{"result_id": f"res-{i:016x}", "verdict": "satisfied"} for i in range(poses)],
        "usage": None if failed else {"inputTokens": 1, "outputTokens": 1, "totalTokens": 2},
        "analysis": None
        if failed
        else {"summary": summary, "evidence_ids": [], "suggested_next_action": "stop"},
        "analysis_source": "harness" if failed else source,
    }


def test_the_mean_of_the_poses_measured_runs_over_the_scored_records_only():
    records = [counted(10), counted(20), counted(99, status="provider_error")]
    assert V6.mean_poses_measured(records) == pytest.approx(15.0)


def test_the_mean_of_the_poses_measured_is_none_without_a_scored_record():
    assert V6.mean_poses_measured([]) is None
    assert V6.mean_poses_measured([counted(5, status="runner_error")]) is None


def test_a_record_without_measured_rows_counts_zero_poses():
    record = counted(0)
    del record["measured"]
    assert V6.mean_poses_measured([record, counted(4)]) == pytest.approx(2.0)


def test_the_gap_quotes_count_scored_model_summaries_that_quote_a_gap():
    records = [
        counted(3, summary="The measured gap at 45 degrees is 0.8 mm."),
        counted(3, summary="No measured pose is below the 1.5 mm requirement."),
        counted(3, summary="The gap is 0.7 mm.", source="harness"),
        counted(3, summary="The gap is 0.7 mm.", status="provider_error"),
    ]
    assert V6.gap_quotes(records) == (1, 2)


def test_the_gap_quotes_of_no_scored_model_summary_are_zero_of_zero():
    assert V6.gap_quotes([]) == (0, 0)
    assert V6.gap_quotes([counted(2, status="runner_error")]) == (0, 0)


# --- the registered boxes by content ------------------------------------------------------------


def committed_ensemble():
    return json.loads((ROOT / "assets" / "evaluation" / "v6" / "ensemble.json").read_text())


def test_the_content_digest_of_the_committed_ensemble_is_the_registered_one():
    assert V6.ensemble_digest(committed_ensemble()) == V6.ENSEMBLE_CONTENT_SHA256
    assert V6.ENSEMBLE_CONTENT_SHA256 == (
        "142122c7f6fc90b1e4d4fc7623a30571d9a3f47c40536d06fb9717d84d2b98f3"
    )


def test_the_content_digest_ignores_the_layout_of_the_file():
    ensemble = committed_ensemble()
    spaced = json.loads(json.dumps(ensemble, indent=4))
    assert V6.ensemble_digest(spaced) == V6.ensemble_digest(ensemble)


def test_the_content_digest_changes_when_one_box_edge_moves():
    ensemble = committed_ensemble()
    moved = json.loads(json.dumps(ensemble))
    moved["boxes"][3]["box"][0] += 0.001
    assert V6.ensemble_digest(moved) != V6.ensemble_digest(ensemble)


def test_the_content_digest_changes_when_a_label_flips():
    ensemble = committed_ensemble()
    flipped = json.loads(json.dumps(ensemble))
    flipped["boxes"][0]["label"] = "negative"
    assert V6.ensemble_digest(flipped) != V6.ensemble_digest(ensemble)
