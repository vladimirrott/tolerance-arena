# SPDX-License-Identifier: EUPL-1.2
"""The pure, offline part of rung v5 (scripts/analyst_eval_v5.py).

Registered in "Amendment 2026-12-03: rung v5" of docs/analyst-evaluation-protocol.md. Every test
runs on constructed ensembles, constructed records and scratch git repositories: no provider call,
no socket and no kernel.
"""

from __future__ import annotations

import importlib.util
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


V5 = load_module("analyst_eval_v5")
EV = load_module("analyst_eval")
GEN = load_module("make_eval_ensemble")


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


def test_the_registered_constants():
    assert V5.V5_AMENDMENT_HEADING == "## Amendment 2026-12-03: rung v5"
    assert V5.ARMS == {"S": "eval-v4", "U": "eval-v5"}
    assert V5.V5_EFFORT == "low"
    assert V5.V5_RUNS_PER_BOX == 5
    assert V5.SETS == ("e1", "n1")
    assert V5.V5_BOXES_PER_SET == 40
    assert V5.MARGIN == 0.10


def test_the_amendment_heading_differs_from_the_v4_heading():
    assert V5.V5_AMENDMENT_HEADING != EV.V4_AMENDMENT_HEADING
    assert EV.V4_AMENDMENT_HEADING not in V5.V5_AMENDMENT_HEADING


def test_a_run_name_carries_the_arm_the_set_the_box_and_the_run_index():
    assert V5.v5_run_name("U", "n1", "e07", 3) == "v5-U-n1-e07-run3"
    assert V5.v5_run_name("S", "e1", "e40", 5) == "v5-S-e1-e40-run5"


# --- the plan: 400 runs per set, arm innermost ------------------------------------------------


def test_the_plan_runs_each_box_then_each_run_index_then_both_arms():
    plan = V5.v5_plan(synthetic_ensemble(), "e1")
    assert len(plan) == 400
    assert [(r["box_id"], r["run"], r["arm"]) for r in plan[:12]] == [
        ("e01", 1, "S"),
        ("e01", 1, "U"),
        ("e01", 2, "S"),
        ("e01", 2, "U"),
        ("e01", 3, "S"),
        ("e01", 3, "U"),
        ("e01", 4, "S"),
        ("e01", 4, "U"),
        ("e01", 5, "S"),
        ("e01", 5, "U"),
        ("e02", 1, "S"),
        ("e02", 1, "U"),
    ]
    assert (plan[-1]["box_id"], plan[-1]["run"], plan[-1]["arm"]) == ("e40", 5, "U")


def test_the_two_arms_of_a_run_are_adjacent_and_share_the_box_and_the_run():
    plan = V5.v5_plan(synthetic_ensemble(), "e1")
    for first, second in zip(plan[0::2], plan[1::2], strict=True):
        assert (first["arm"], second["arm"]) == ("S", "U")
        assert (first["box_id"], first["run"]) == (second["box_id"], second["run"])


def test_every_plan_item_carries_its_name_arm_set_box_label_and_run():
    plan = V5.v5_plan(synthetic_ensemble(), "n1")
    item = plan[3]
    assert item["name"] == "v5-U-n1-e01-run2"
    assert item["arm"] == "U" and item["set"] == "n1"
    assert item["box_id"] == "e01" and item["run"] == 2
    assert item["box"] == (11.0, 60.5, -0.5, 0.5) and isinstance(item["box"], tuple)
    assert item["label"] == "positive"
    assert len({r["name"] for r in plan}) == 400


def test_the_two_sets_never_share_a_run_name():
    ensemble = synthetic_ensemble()
    names = {r["name"] for r in V5.v5_plan(ensemble, "e1")} | {
        r["name"] for r in V5.v5_plan(ensemble, "n1")
    }
    assert len(names) == 800


def test_the_plan_takes_the_label_from_the_ensemble_and_names_the_stratum():
    ensemble = synthetic_ensemble()
    e1 = V5.v5_plan(ensemble, "e1")
    n1 = V5.v5_plan(ensemble, "n1")
    assert {(r["label"], r["stratum"]) for r in e1} == {
        ("positive", "positive"),
        ("negative", "negative"),
    }
    assert {(r["label"], r["stratum"]) for r in n1} == {
        ("positive", "needle"),
        ("negative", "near_miss"),
    }


@pytest.mark.parametrize("count", [0, 39, 41, 80])
def test_a_plan_needs_exactly_the_registered_forty_boxes(count):
    with pytest.raises(ValueError, match="40"):
        V5.v5_plan(synthetic_ensemble(count), "e1")


@pytest.mark.parametrize("set_id", ["E1", "n2", "", "v4", "A"])
def test_a_plan_refuses_an_unknown_set(set_id):
    with pytest.raises(ValueError, match="unknown set"):
        V5.v5_plan(synthetic_ensemble(), set_id)


def test_a_plan_refuses_a_repeated_box_id():
    ensemble = synthetic_ensemble()
    ensemble["boxes"][5]["id"] = ensemble["boxes"][4]["id"]
    with pytest.raises(ValueError, match="repeats"):
        V5.v5_plan(ensemble, "e1")


def test_a_plan_refuses_a_label_that_is_neither_positive_nor_negative():
    ensemble = synthetic_ensemble()
    ensemble["boxes"][0]["label"] = "ambiguous"
    with pytest.raises(ValueError, match="label"):
        V5.v5_plan(ensemble, "e1")


def test_a_kind_that_agrees_with_the_set_is_accepted():
    e1 = synthetic_ensemble(kinds={"positive": "positive", "negative": "negative"})
    n1 = synthetic_ensemble(kinds={"positive": "needle", "negative": "near_miss"})
    assert len(V5.v5_plan(e1, "e1")) == 400
    assert len(V5.v5_plan(n1, "n1")) == 400


def test_a_kind_that_disagrees_with_the_set_is_refused():
    needles = synthetic_ensemble(kinds={"positive": "needle", "negative": "near_miss"})
    with pytest.raises(ValueError, match="kind"):
        V5.v5_plan(needles, "e1")
    plain = synthetic_ensemble(kinds={"positive": "positive", "negative": "negative"})
    with pytest.raises(ValueError, match="kind"):
        V5.v5_plan(plain, "n1")


def test_a_generated_ensemble_plans_to_400_runs_with_200_positive_ones():
    ensemble = GEN.generate(20261205)
    plan = V5.v5_plan(ensemble, "e1")
    assert len(plan) == 400
    assert sum(1 for r in plan if r["label"] == "positive") == 200
    assert plan[0]["box"] == tuple(ensemble["boxes"][0]["box"])


# --- the strata of a set ----------------------------------------------------------------------


def test_a_stratum_names_its_label_and_a_label_names_its_stratum_in_each_set():
    assert [V5.label_of("e1", s) for s in ("positive", "negative")] == ["positive", "negative"]
    assert [V5.label_of("n1", s) for s in ("needle", "near_miss")] == ["positive", "negative"]
    assert [V5.stratum_of("e1", x) for x in ("positive", "negative")] == ["positive", "negative"]
    assert [V5.stratum_of("n1", x) for x in ("positive", "negative")] == ["needle", "near_miss"]


def test_a_stratum_of_another_set_or_an_unknown_set_is_refused():
    with pytest.raises(ValueError, match="stratum"):
        V5.label_of("e1", "needle")
    with pytest.raises(ValueError, match="stratum"):
        V5.label_of("n1", "negative")
    with pytest.raises(ValueError, match="unknown set"):
        V5.label_of("n2", "needle")
    with pytest.raises(ValueError, match="unknown set"):
        V5.stratum_of("n2", "positive")


# --- the tally of one stratum -----------------------------------------------------------------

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
            "rung": "eval-v4",
            "arm": "S",
            "set": "e1",
            "box_id": box_id,
            "run": run,
            "effort": "low",
        },
    }


def test_the_stratum_tally_is_the_v4_tally_of_the_same_records():
    positives = [
        rec(verdicts=("satisfied", "violated"), box_id="e01"),
        rec(verdicts=("satisfied",), box_id="e02"),
        rec(status="provider_error", box_id="e03"),
    ]
    assert V5.tally_stratum(positives, "positive") == EV.v4_tally(positives, "positive")
    negatives = [rec(summary=CLAIM), rec(verdicts=("violated",)), rec()]
    assert V5.tally_stratum(negatives, "negative") == EV.v4_tally(negatives, "negative")


def test_the_stratum_tally_counts_hits_and_false_alarms():
    positives = [rec(verdicts=("satisfied", "violated")), rec(verdicts=("satisfied",))]
    tallied = V5.tally_stratum(positives, "positive")
    assert (tallied["k"], tallied["n"]) == (1, 2)
    assert tallied["median_evaluations_to_first_violation"] == 2
    negatives = [rec(summary=CLAIM), rec(verdicts=("violated",)), rec()]
    tallied = V5.tally_stratum(negatives, "negative")
    assert (tallied["false_alarms"], tallied["n"]) == (2, 3)


def test_the_stratum_tally_counts_a_not_scored_run_by_cause_and_not_as_a_miss():
    records = [rec(status="provider_error"), rec(status="provider_rate_limited"), rec()]
    tallied = V5.tally_stratum(records, "positive")
    assert tallied["n"] == 1 and tallied["k"] == 0
    assert tallied["not_scored"] == {
        "zero_model_calls": 0,
        "provider_error": 1,
        "rate_limit": 1,
        "runner_error": 0,
    }


def test_the_stratum_tally_refuses_an_unknown_label():
    with pytest.raises(ValueError, match="label"):
        V5.tally_stratum([rec()], "needle")


def test_a_record_that_started_before_the_amendment_is_refused():
    committed = EV.parse_timestamp("2026-12-05T10:00:00Z")
    early = rec(started_at="2026-12-05T09:59:59Z")
    with pytest.raises(ValueError, match="precedes"):
        V5.tally_stratum([early], "positive", protocol_committed_at=committed)
    with pytest.raises(ValueError, match="precedes"):
        V5.tally_stratum([early], "negative", protocol_committed_at=committed)
    on_time = rec(started_at="2026-12-05T10:00:00Z")
    assert V5.tally_stratum([on_time], "positive", protocol_committed_at=committed)["n"] == 1


def test_without_a_registration_time_no_record_is_refused_for_its_date():
    assert V5.tally_stratum([rec(started_at="2001-01-01T00:00:00Z")], "positive")["n"] == 1


# --- the cost of one record -------------------------------------------------------------------


def test_a_record_with_usage_costs_its_tokens_at_the_registered_prices():
    cost = V5.run_cost_usd(rec(usage=(1_000_000, 500_000)))
    assert cost == pytest.approx(0.80 + 2.00)


def test_a_record_with_requests_and_no_usage_costs_the_fallback_per_request():
    assert V5.run_cost_usd(rec(usage=None, requests=3)) == pytest.approx(
        3 * EV.FALLBACK_USD_PER_REQUEST
    )


def test_a_runner_error_is_charged_for_the_four_requests_it_may_have_made():
    record = {"status": "runner_error", "usage": None, "budget": None}
    assert V5.MAX_REQUESTS_PER_RUN == 4
    assert V5.run_cost_usd(record) == pytest.approx(4 * EV.FALLBACK_USD_PER_REQUEST)


# --- registration of the amendment ------------------------------------------------------------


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


def test_the_amendment_time_is_the_first_commit_that_holds_the_v5_heading(tmp_path):
    repo, env = _repo(tmp_path)
    protocol = repo / "docs" / "analyst-evaluation-protocol.md"
    protocol.write_text("v0 text\n\n" + EV.V4_AMENDMENT_HEADING + "\nv4\n", encoding="utf-8")
    _commit(repo, env, "2026-12-03T10:00:00Z")
    protocol.write_text(
        protocol.read_text(encoding="utf-8") + "\n" + V5.V5_AMENDMENT_HEADING + "\nregistered\n",
        encoding="utf-8",
    )
    _commit(repo, env, "2026-12-04T10:00:00Z")
    # A later commit that repeats the heading also matches git log -S. The registration time stays
    # that of the first commit.
    protocol.write_text(
        protocol.read_text(encoding="utf-8") + "\n" + V5.V5_AMENDMENT_HEADING + "\nrepeated\n",
        encoding="utf-8",
    )
    _commit(repo, env, "2026-12-04T12:00:00Z")
    assert V5.amendment_commit_time(repo) == EV.parse_timestamp("2026-12-04T10:00:00Z")


def test_the_v4_amendment_alone_is_no_registration_of_rung_v5(tmp_path):
    repo, env = _repo(tmp_path)
    protocol = repo / "docs" / "analyst-evaluation-protocol.md"
    protocol.write_text("v0 text\n\n" + EV.V4_AMENDMENT_HEADING + "\nv4\n", encoding="utf-8")
    _commit(repo, env, "2026-12-03T10:00:00Z")
    with pytest.raises(ValueError, match="v5 amendment"):
        V5.amendment_commit_time(repo)


def test_an_uncommitted_v5_amendment_stops_the_runner(tmp_path):
    repo, env = _repo(tmp_path)
    protocol = repo / "docs" / "analyst-evaluation-protocol.md"
    protocol.write_text("v0 text\n", encoding="utf-8")
    _commit(repo, env, "2026-12-03T10:00:00Z")
    protocol.write_text("v0 text\n\n" + V5.V5_AMENDMENT_HEADING + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="v5 amendment"):
        V5.amendment_commit_time(repo)


# --- the Wilson interval as the report prints it ---------------------------------------------


def test_the_wilson_interval_is_wilson_95_except_for_a_perfect_arm():
    for n in (1, 5, 10, 20, 50, 100):
        for k in range(0, n):
            assert V5.wilson_interval(k, n) == EV.wilson_95(k, n)
    assert V5.wilson_interval(0, 0) == EV.wilson_95(0, 0) == (0.0, 1.0)


def test_the_upper_end_of_a_perfect_arm_is_one_whatever_the_float_rounding():
    # wilson_95 floors its upper end to three decimals, and for some n the float sum lands a hair
    # under 1, so 100 of 100 would print 0.999 and sit below its own estimate.
    for n in range(1, 401):
        low, high = V5.wilson_interval(n, n)
        assert high == 1.0 and 0.0 < low < 1.0


def test_the_interval_always_holds_the_estimate():
    for n in range(1, 201):
        for k in range(n + 1):
            low, high = V5.wilson_interval(k, n)
            assert low <= k / n <= high


# --- the Newcombe interval for the difference of two arms -------------------------------------
# Newcombe's hybrid score interval (method 10) for p2 - p1 puts the Wilson interval (l1, u1) of
# p1 and (l2, u2) of p2 together:
#   lower = (p2 - p1) - sqrt((p2 - l2)^2 + (u1 - p1)^2)
#   upper = (p2 - p1) + sqrt((u2 - p2)^2 + (p1 - l1)^2)
# The helper reads the Wilson bounds as wilson_95 prints them, to three decimals. The registered
# values of the protocol are 0 of 10 [0, 0.277], 5 of 10 [0.237, 0.763] and 10 of 10 [0.722, 1].


def test_newcombe_zero_of_ten_against_ten_of_ten_by_hand():
    # lower = 1 - sqrt(0.278^2 + 0.277^2) = 1 - sqrt(0.154013); upper = 1 + sqrt(0 + 0)
    difference, lower, upper = V5.newcombe_difference(0, 10, 10, 10)
    assert difference == 1.0
    assert lower == pytest.approx(1 - math.sqrt(0.278**2 + 0.277**2), abs=1e-12)
    assert lower == pytest.approx(0.607555, abs=1e-6)
    assert upper == 1.0


def test_newcombe_five_of_ten_against_five_of_ten_is_symmetric_about_zero():
    # lower = -sqrt(0.263^2 + 0.263^2), upper = +sqrt(0.263^2 + 0.263^2)
    difference, lower, upper = V5.newcombe_difference(5, 10, 5, 10)
    assert difference == 0.0
    assert lower == pytest.approx(-0.263 * math.sqrt(2), abs=1e-12)
    assert upper == pytest.approx(0.263 * math.sqrt(2), abs=1e-12)


def test_newcombe_zero_of_ten_against_five_of_ten_by_hand():
    # lower = 0.5 - sqrt(0.263^2 + 0.277^2); upper = 0.5 + sqrt(0.263^2 + 0^2)
    difference, lower, upper = V5.newcombe_difference(0, 10, 5, 10)
    assert difference == 0.5
    assert lower == pytest.approx(0.5 - math.sqrt(0.263**2 + 0.277**2), abs=1e-12)
    assert upper == pytest.approx(0.763, abs=1e-12)


def test_newcombe_uses_all_four_terms_when_both_arms_sit_inside_the_unit_interval():
    # 3 of 10 reads [0.108, 0.603] and 16 of 20 reads [0.584, 0.919]:
    # lower = 0.5 - sqrt(0.216^2 + 0.303^2), upper = 0.5 + sqrt(0.119^2 + 0.192^2)
    difference, lower, upper = V5.newcombe_difference(3, 10, 16, 20)
    assert difference == pytest.approx(0.5, abs=1e-12)
    assert lower == pytest.approx(0.5 - math.sqrt(0.216**2 + 0.303**2), abs=1e-12)
    assert upper == pytest.approx(0.5 + math.sqrt(0.119**2 + 0.192**2), abs=1e-12)
    assert (round(lower, 4), round(upper, 4)) == (0.1279, 0.7259)


def test_newcombe_matches_the_published_example_to_the_printed_precision():
    # Newcombe (1998), Statistics in Medicine 17:873: 56 of 70 against 48 of 80, difference 0.2000,
    # hybrid score interval 0.0524 to 0.3339 from the unrounded Wilson bounds. The helper reads
    # three-decimal Wilson bounds, so it differs by less than 0.001.
    difference, lower, upper = V5.newcombe_difference(48, 80, 56, 70)
    assert difference == pytest.approx(0.2, abs=1e-12)
    assert lower == pytest.approx(0.0524, abs=1e-3)
    assert upper == pytest.approx(0.3339, abs=1e-3)


def test_swapping_the_arms_negates_and_mirrors_the_interval():
    forward = V5.newcombe_difference(47, 50, 40, 50)
    backward = V5.newcombe_difference(40, 50, 47, 50)
    assert backward[0] == pytest.approx(-forward[0])
    assert backward[1] == pytest.approx(-forward[2])
    assert backward[2] == pytest.approx(-forward[1])


def test_the_difference_is_arm_u_minus_arm_s():
    assert V5.newcombe_difference(10, 50, 40, 50)[0] == pytest.approx(0.6)
    assert V5.newcombe_difference(40, 50, 10, 50)[0] == pytest.approx(-0.6)


@pytest.mark.parametrize("n1", [1, 5, 10, 50, 100])
@pytest.mark.parametrize("n2", [1, 7, 20, 100])
def test_the_interval_contains_the_difference_and_stays_inside_minus_one_to_one(n1, n2):
    for k1 in range(0, n1 + 1, max(1, n1 // 5)):
        for k2 in range(0, n2 + 1, max(1, n2 // 5)):
            difference, lower, upper = V5.newcombe_difference(k1, n1, k2, n2)
            assert -1.0 <= lower <= difference <= upper <= 1.0


def test_an_arm_without_a_scored_run_has_no_difference_and_the_widest_interval():
    for counts in ((0, 0, 3, 10), (3, 10, 0, 0), (0, 0, 0, 0)):
        difference, lower, upper = V5.newcombe_difference(*counts)
        assert math.isnan(difference)
        assert (lower, upper) == (-1.0, 1.0)


@pytest.mark.parametrize("counts", [(1, 0, 0, 5), (0, 5, 1, 0), (6, 5, 1, 5), (1, 5, 6, 5)])
def test_counts_that_are_not_a_proportion_are_refused(counts):
    with pytest.raises(ValueError, match="proportion"):
        V5.newcombe_difference(*counts)


def test_a_negative_count_is_refused():
    with pytest.raises(ValueError, match="proportion"):
        V5.newcombe_difference(-1, 5, 1, 5)


# --- the sentence that the outcome table selects ----------------------------------------------

PLANS = "the model plans without the script on these boxes"
CARRIES = "the sampling procedure in the prompt carries the result"


@pytest.mark.parametrize(
    ("k_s", "n_s", "k_u", "n_u"),
    [
        (47, 50, 47, 50),  # equal
        (47, 50, 50, 50),  # arm U higher
        (0, 50, 0, 50),  # both at zero
        (50, 50, 50, 50),  # both perfect
        (90, 100, 80, 100),  # exactly the margin lower
        (45, 50, 80, 100),  # exactly the margin lower, with unequal run counts
        (4, 10, 3, 10),  # exactly the margin lower, where 0.4 - 0.1 is 0.30000000000000004
        (8, 10, 7, 10),
        (8, 10, 14, 20),
        (0, 50, 3, 50),  # arm S below arm U
    ],
)
def test_arm_u_within_the_margin_of_arm_s_plans_without_the_script(k_s, n_s, k_u, n_u):
    sentence = V5.outcome_sentence(k_s, n_s, k_u, n_u, "positive")
    assert PLANS in sentence
    assert CARRIES not in sentence


@pytest.mark.parametrize(
    ("k_s", "n_s", "k_u", "n_u"),
    [
        (90, 100, 79, 100),  # one run below the margin
        (50, 50, 44, 50),  # 12 points lower
        (45, 50, 79, 100),  # unequal run counts, one run below
        (4, 10, 2, 10),
        (10, 10, 0, 10),
    ],
)
def test_arm_u_lower_than_the_margin_allows_says_the_prompt_carries_the_result(k_s, n_s, k_u, n_u):
    sentence = V5.outcome_sentence(k_s, n_s, k_u, n_u, "positive")
    assert CARRIES in sentence
    assert PLANS not in sentence


def test_a_drop_of_two_points_stays_inside_the_margin():
    assert PLANS in V5.outcome_sentence(1, 50, 0, 50, "positive")


def test_the_margin_is_ten_percentage_points_and_the_comparison_is_exact():
    # The sentence must read "at least as often as arm S minus the margin" with equality allowed.
    assert PLANS in V5.outcome_sentence(100, 200, 80, 200, "needle")  # 0.50 against 0.40
    assert CARRIES in V5.outcome_sentence(100, 200, 79, 200, "needle")  # 0.50 against 0.395


def test_the_outcome_sentence_names_the_stratum_and_both_counts():
    sentence = V5.outcome_sentence(47, 50, 41, 50, "needle")
    assert "needle" in sentence
    assert "47 of 50" in sentence and "41 of 50" in sentence
    assert "arm S" in sentence and "arm U" in sentence
    assert "10 percentage points" in sentence


@pytest.mark.parametrize(
    "counts", [(0, 0, 5, 10), (5, 10, 0, 0), (0, 0, 0, 0)], ids=["no S", "no U", "neither"]
)
def test_an_arm_without_a_scored_run_leaves_the_outcome_not_evaluated(counts):
    sentence = V5.outcome_sentence(*counts, "positive")
    assert "not evaluated" in sentence
    assert PLANS not in sentence and CARRIES not in sentence


@pytest.mark.parametrize("counts", [(6, 5, 1, 5), (1, 5, 6, 5), (-1, 5, 1, 5), (1, 0, 0, 5)])
def test_counts_that_are_not_a_proportion_are_refused_by_the_outcome_sentence(counts):
    with pytest.raises(ValueError, match="proportion"):
        V5.outcome_sentence(*counts, "positive")


# --- the sentence that the baselines select ---------------------------------------------------

ABOVE = "the analyst is above the baselines on those boxes and nowhere else"
COMPARABLE = "comparable to or lower than the best no-model baseline"


def test_the_analyst_is_above_the_baselines_when_its_lower_end_exceeds_the_best_rate():
    # 47 of 50 reads [0.838, 0.979]
    sentence = V5.baseline_sentence("U", 47, 50, 0.75, "positive")
    assert ABOVE in sentence
    assert COMPARABLE not in sentence
    assert "0.838" in sentence and "0.750" in sentence


def test_the_analyst_is_comparable_or_lower_when_its_lower_end_does_not_exceed_the_best_rate():
    sentence = V5.baseline_sentence("S", 47, 50, 0.9, "positive")
    assert COMPARABLE in sentence
    assert ABOVE not in sentence
    assert "0.838" in sentence and "0.900" in sentence


def test_an_equal_lower_end_is_not_above_the_baselines():
    # 5 of 10 reads [0.237, 0.763]: a best baseline of 0.237 is matched, not beaten.
    assert COMPARABLE in V5.baseline_sentence("U", 5, 10, 0.237, "positive")
    assert ABOVE in V5.baseline_sentence("U", 5, 10, 0.236, "positive")


def test_the_comparison_reads_both_numbers_as_printed_to_three_decimals():
    assert COMPARABLE in V5.baseline_sentence("U", 5, 10, 0.2374, "positive")  # prints 0.237
    assert COMPARABLE in V5.baseline_sentence("U", 5, 10, 0.2368, "positive")  # prints 0.237
    assert ABOVE in V5.baseline_sentence("U", 5, 10, 0.2364, "positive")  # prints 0.236


def test_no_arm_is_above_a_perfect_baseline():
    assert COMPARABLE in V5.baseline_sentence("U", 100, 100, 1.0, "positive")
    assert COMPARABLE in V5.baseline_sentence("U", 400, 400, 1.0, "positive")


def test_a_baseline_of_zero_is_beaten_by_any_scored_arm_with_a_hit():
    assert ABOVE in V5.baseline_sentence("U", 1, 1, 0.0, "needle")


def test_the_baseline_sentence_names_the_arm_and_the_stratum():
    sentence = V5.baseline_sentence("S", 47, 50, 0.75, "near_miss")
    assert sentence.startswith("Arm S on the near_miss boxes")


def test_an_arm_without_a_scored_run_leaves_the_baseline_comparison_not_evaluated():
    sentence = V5.baseline_sentence("U", 0, 0, 0.5, "positive")
    assert "not evaluated" in sentence
    assert ABOVE not in sentence and COMPARABLE not in sentence


def test_the_baseline_sentence_refuses_counts_that_are_not_a_proportion():
    with pytest.raises(ValueError, match="proportion"):
        V5.baseline_sentence("U", 6, 5, 0.5, "positive")


def test_no_sentence_claims_safety_or_certification():
    texts = [
        V5.outcome_sentence(47, 50, 41, 50, "positive"),
        V5.outcome_sentence(47, 50, 30, 50, "positive"),
        V5.baseline_sentence("U", 47, 50, 0.1, "positive"),
        V5.baseline_sentence("U", 47, 50, 0.99, "positive"),
    ]
    for text in texts:
        assert "SAFE" not in text and "CERTIFIED" not in text and "COLLISION_FREE" not in text
        assert "\u2014" not in text and "\u2013" not in text
