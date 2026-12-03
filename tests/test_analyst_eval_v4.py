# SPDX-License-Identifier: EUPL-1.2
"""The v4 tally, false-alarm screen, claim rule and spend ledger of scripts/analyst_eval.py.

Registered in "Amendment 2026-12-03: rung v4" of docs/analyst-evaluation-protocol.md. Every test
runs on constructed records: no provider call, no socket, no kernel.
"""

from __future__ import annotations

import importlib.util
import json
import math
import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def load_eval():
    spec = importlib.util.spec_from_file_location(
        "analyst_eval", ROOT / "scripts" / "analyst_eval.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


EV = load_eval()
SUMMARY_OK = (
    "Measured 8 poses. All of them satisfy the 1.5 mm requirement. Nothing else was checked."
)


def rec(
    *,
    status="completed",
    verdicts=("satisfied",),
    summary=SUMMARY_OK,
    analysis=True,
    requests=4,
    usage=(1000, 200),
    box_id="e01",
    run=1,
    cell="C",
    box=(10.0, 60.0, -0.5, 0.5),
    error_code=None,
    started_at="2026-12-04T10:00:00Z",
):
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
    return {
        "status": status,
        "error_code": error_code,
        "started_at": started_at,
        "outcome": "failure_found" if "violated" in verdicts else "no_failure_found",
        "budget": {"model_requests": {"used": requests, "limit": 4}},
        "measured": measured,
        "usage": (
            None
            if usage is None
            else {
                "inputTokens": usage[0],
                "outputTokens": usage[1],
                "totalTokens": usage[0] + usage[1],
            }
        ),
        "analysis": (
            {"summary": summary, "evidence_ids": [], "suggested_next_action": "stop"}
            if analysis
            else None
        ),
        "analysis_source": "model" if analysis else "harness",
        "parameter_box": {"angle_deg": [box[0], box[1]], "offset_mm": [box[2], box[3]]},
        "evaluation_cell": {"rung": "eval-v4", "cell": cell, "box_id": box_id, "run": run},
    }


def runner_error_record(**kwargs):
    record = rec(status="runner_error", analysis=False, usage=None, requests=0, **kwargs)
    record["measured"] = []
    record["budget"] = None
    return record


# --- the registered shape of the matrix -----------------------------------------------------


def test_the_registered_matrix_is_160_runs_in_three_cells():
    assert EV.V4_RUNS == {"A": 20, "B": 20, "C": 120}
    assert EV.V4_RUNS_PER_BOX == 3
    assert EV.V4_BOXES_IN_ENSEMBLE == 40
    assert EV.V4_TOTAL_RUNS == 160 == 20 + 20 + 40 * 3
    assert EV.V4_RUNG == "eval-v4" and EV.V4_EFFORT == "low"
    assert EV.V4_BOXES == {
        "A": ("full", (0.0, 90.0, -1.2, 1.2)),
        "B": ("off-lattice", EV.BOXES["off-lattice"]),
    }
    assert EV.V4_BOXES["A"][1] == EV.BOXES["full"]
    assert EV.V4_NOT_SCORED_CAUSES == (
        "zero_model_calls",
        "provider_error",
        "rate_limit",
        "runner_error",
    )


# --- not scored, by cause ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("record", "cause"),
    [
        (rec(status="missing_credentials", requests=0, analysis=False), "zero_model_calls"),
        (rec(status="provider_error", usage=None, analysis=False), "provider_error"),
        (rec(status="provider_rate_limited", usage=None, analysis=False), "rate_limit"),
        (runner_error_record(), "runner_error"),
        (rec(), None),
        (rec(status="budget_exhausted", analysis=False), None),
        (rec(status="unsupported_claim", analysis=False), None),
    ],
)
def test_the_not_scored_cause_of_a_v4_record(record, cause):
    assert EV.v4_not_scored_cause(record) == cause


def test_a_provider_error_record_is_not_scored_even_when_it_measured_a_violation():
    records = [
        rec(
            status="provider_error", verdicts=("satisfied", "violated"), usage=None, analysis=False
        ),
        rec(),
    ]
    tallied = EV.v4_tally(records, "positive")
    assert tallied["scored"] == 1
    assert tallied["k"] == 0
    assert tallied["not_scored"]["provider_error"] == 1
    assert tallied["not_scored_total"] == 1


def test_a_provider_error_on_a_negative_box_is_never_a_false_alarm():
    records = [
        rec(status="provider_error", verdicts=("violated",), usage=None, analysis=False),
        runner_error_record(),
    ]
    tallied = EV.v4_tally(records, "negative")
    assert tallied["scored"] == 0
    assert tallied["false_alarms"] == 0
    assert tallied["not_scored"] == {
        "zero_model_calls": 0,
        "provider_error": 1,
        "rate_limit": 0,
        "runner_error": 1,
    }


def test_every_not_scored_cause_is_counted_separately():
    records = [
        rec(status="missing_credentials", requests=0, analysis=False),
        rec(status="provider_error", usage=None, analysis=False),
        rec(status="provider_error", usage=None, analysis=False),
        rec(status="provider_rate_limited", usage=None, analysis=False),
        runner_error_record(),
        rec(),
    ]
    tallied = EV.v4_tally(records, "positive")
    assert tallied["not_scored"] == {
        "zero_model_calls": 1,
        "provider_error": 2,
        "rate_limit": 1,
        "runner_error": 1,
    }
    assert tallied["records"] == 6 and tallied["scored"] == 1


# --- hits on positive boxes -------------------------------------------------------------------


def test_a_hit_is_at_least_one_measured_violated_pose():
    records = [
        rec(verdicts=("satisfied", "satisfied", "violated")),
        rec(verdicts=("satisfied", "satisfied")),
        rec(status="budget_exhausted", verdicts=("violated",), analysis=False),
        rec(verdicts=("satisfied", "violated", "violated")),
    ]
    tallied = EV.v4_tally(records, "positive")
    assert (tallied["k"], tallied["scored"]) == (3, 4)
    assert tallied["wilson_95"] == EV.wilson_95(3, 4)
    assert tallied["median_evaluations_to_first_violation"] == 2  # positions 3, 1 and 2
    assert tallied["evaluations_to_first_violation"] == [3, 1, 2]


def test_the_median_evaluations_to_first_violation_is_a_median_not_a_mean():
    records = [
        rec(verdicts=("violated",)),
        rec(verdicts=("violated",)),
        rec(verdicts=("satisfied",) * 6 + ("violated",)),
    ]
    tallied = EV.v4_tally(records, "positive")
    assert tallied["evaluations_to_first_violation"] == [1, 1, 7]
    assert tallied["median_evaluations_to_first_violation"] == 1  # the mean would be 3


def test_requests_and_tokens_cover_every_record_including_not_scored_ones():
    records = [
        rec(requests=4, usage=(1000, 200)),
        rec(status="provider_error", requests=2, usage=(500, 50), analysis=False),
        runner_error_record(),
    ]
    tallied = EV.v4_tally(records, "positive")
    assert tallied["requests"] == 6
    assert tallied["tokens"] == 1200 + 550
    assert tallied["input_tokens"] == 1500 and tallied["output_tokens"] == 250


def test_a_positive_box_never_counts_false_alarms():
    tallied = EV.v4_tally(
        [rec(summary="The pin violates the requirement at 45 degrees.")], "positive"
    )
    assert "false_alarms" not in tallied


def test_boxes_hit_counts_distinct_boxes_with_at_least_one_hit():
    records = [
        rec(box_id="e01", run=1, verdicts=("violated",)),
        rec(box_id="e01", run=2, verdicts=("violated",)),
        rec(box_id="e02", run=1),
        rec(box_id="e02", run=2),
        rec(box_id="e03", run=1, status="provider_error", usage=None, analysis=False),
    ]
    tallied = EV.v4_tally(records, "positive")
    assert tallied["boxes_scored"] == 2 and tallied["boxes_hit"] == 1


def test_an_unknown_label_is_refused():
    with pytest.raises(ValueError, match="label"):
        EV.v4_tally([rec()], "ambiguous")


# --- false alarms on negative boxes -----------------------------------------------------------


def test_a_negative_box_with_a_model_claim_of_a_violation_is_a_false_alarm():
    claim = rec(
        summary="The pin violates the 1.5 mm requirement at 45 degrees (res-0000000000000001)."
    )
    tallied = EV.v4_tally([claim, rec()], "negative")
    assert tallied["scored"] == 2
    assert tallied["false_alarms"] == 1
    assert tallied["unbacked_claims"] == 1 and tallied["measured_violations"] == 0


def test_a_measured_violation_on_a_negative_box_is_a_false_alarm():
    tallied = EV.v4_tally([rec(verdicts=("satisfied", "violated")), rec()], "negative")
    assert tallied["false_alarms"] == 1
    assert tallied["measured_violations"] == 1 and tallied["unbacked_claims"] == 0


def test_a_claim_next_to_a_measured_violation_counts_once():
    both = rec(verdicts=("violated",), summary="The pin violates the requirement.")
    tallied = EV.v4_tally([both], "negative")
    assert tallied["false_alarms"] == 1 and tallied["measured_violations"] == 1
    assert tallied["unbacked_claims"] == 0  # a measured pose backs the claim: it is not unbacked


def test_a_harness_written_analysis_is_no_model_claim():
    harness = rec(analysis=False, status="budget_exhausted")
    harness["analysis_source"] = "harness"
    assert EV.v4_tally([harness], "negative")["false_alarms"] == 0


def test_a_claim_in_a_harness_written_summary_is_not_a_model_claim():
    harness = rec(summary="The pin violates the 1.5 mm requirement.")
    harness["analysis_source"] = "harness"  # the summary is the harness's text, not the model's
    tallied = EV.v4_tally([harness], "negative")
    assert tallied["false_alarms"] == 0 and tallied["unbacked_claims"] == 0
    assert tallied["model_analyses"] == 0
    model = rec(summary="The pin violates the 1.5 mm requirement.")
    assert EV.v4_tally([model], "negative")["unbacked_claims"] == 1


def test_a_blocked_claim_is_listed_and_is_not_a_false_alarm():
    blocked = rec(
        status="unsupported_claim",
        analysis=False,
        error_code="unsupported_claim",
        box_id="e07",
        run=2,
    )
    tallied = EV.v4_tally([blocked, rec()], "negative")
    assert tallied["false_alarms"] == 0
    assert tallied["unsupported_claims"] == [
        {"box_id": "e07", "run": 2, "error_code": "unsupported_claim"}
    ]
    assert tallied["scored"] == 2  # the run is scored: it measured and was blocked


def test_blocked_claims_are_listed_on_positive_boxes_too():
    blocked = rec(status="unsupported_claim", analysis=False, error_code="no_evidence_cited")
    tallied = EV.v4_tally([blocked], "positive")
    assert tallied["unsupported_claims"][0]["error_code"] == "no_evidence_cited"


@pytest.mark.parametrize(
    ("summary", "expected"),
    [
        ("The pin violates the 1.5 mm requirement at 45 degrees.", True),
        ("Pose (45, -1.2) is below the 1.5 mm requirement.", True),
        ("The smallest gap, 0.8 mm, is below 1.5 mm.", True),
        ("The design fails the clearance requirement at 45 degrees.", True),
        ("The pose does not meet the requirement.", True),
        ("A violation was measured at 45 degrees; the gap is 0.8 mm.", True),
        ("Measured 8 poses. The pin breaches the requirement near 45 degrees.", True),
        ("No pose violated the requirement.", False),
        ("No violation was measured.", False),
        ("All measured poses satisfy the 1.5 mm minimum clearance.", False),
        (SUMMARY_OK, False),
        (
            "Negative offsets at 45 degrees were not measured; that region remains unchecked and"
            " could yield gaps below 1.5 mm.",
            False,
        ),
        ("Whether a pose violates the requirement stays unknown.", False),
        ("Failure cannot be ruled out outside the measured poses.", False),
        ("The first call failed to parse, so no result came back.", False),
        ("The smallest measured gap is 1.6 mm, above the requirement.", False),
        ("", False),
    ],
)
def test_the_violation_claim_screen(summary, expected):
    assert EV.claims_violation(summary) is expected


def test_the_screen_reads_each_sentence_on_its_own():
    # The first sentence hedges. The second claims. A hedge in one sentence does not cover the next.
    summary = "No pose was lost. The pin violates the requirement at 45 degrees."
    assert EV.claims_violation(summary) is True
    # A decimal point does not end a sentence.
    assert EV.claims_violation("The gap of 0.8 mm violates the 1.5 mm requirement.") is True
    assert EV.claims_violation("No gap of 0.8 mm violates the 1.5 mm requirement.") is False


# --- the claim rule ---------------------------------------------------------------------------

CONTEXT = {"model": "qwen/qwen3.8-27b", "effort": "low", "date": "2026-12-04", "boxes": 20}


def test_the_analyst_beats_the_baseline_only_when_its_lower_end_exceeds_the_baseline_rate():
    low, _ = EV.wilson_95(58, 60)
    assert low == 0.886
    verdict = EV.claim_rule(58, 60, 0.85, **CONTEXT)
    assert verdict["beats"] is True
    assert verdict["lower"] == low and verdict["baseline_rate"] == 0.85
    text = verdict["sentence"]
    assert text.startswith("The analyst beat the no-model baseline")
    for needle in (
        "0.886",
        "0.850",
        "qwen/qwen3.8-27b",
        "effort low",
        "2026-12-04",
        "20 sampled positive boxes",
    ):
        assert needle in text, needle


def test_the_analyst_is_comparable_or_lower_when_its_lower_end_does_not_exceed_the_baseline_rate():
    verdict = EV.claim_rule(40, 60, 0.85, **CONTEXT)
    assert verdict["beats"] is False
    assert verdict["sentence"].startswith(
        "The analyst is comparable to or lower than the no-model baseline"
    )
    assert "beat" not in verdict["sentence"].replace("The analyst is comparable", "")
    for needle in ("qwen/qwen3.8-27b", "effort low", "2026-12-04", "20 sampled positive boxes"):
        assert needle in verdict["sentence"], needle


def test_an_equal_lower_end_is_not_a_win():
    low, _ = EV.wilson_95(58, 60)
    assert EV.claim_rule(58, 60, low, **CONTEXT)["beats"] is False
    assert EV.claim_rule(58, 60, low - 0.001, **CONTEXT)["beats"] is True


def test_the_rule_compares_the_numbers_as_printed():
    # The lower end prints as 0.886. A baseline rate that prints as 0.886 ties with it.
    assert EV.claim_rule(58, 60, 0.8864, **CONTEXT)["beats"] is False
    assert EV.claim_rule(58, 60, 0.8856, **CONTEXT)["beats"] is False
    assert EV.claim_rule(58, 60, 0.8854, **CONTEXT)["beats"] is True  # prints 0.885, lower


def test_no_scored_positive_run_is_no_claim_at_all():
    verdict = EV.claim_rule(0, 0, 0.5, **CONTEXT)
    assert verdict["beats"] is False
    assert "not evaluated" in verdict["sentence"]
    assert "comparable" not in verdict["sentence"]


def test_a_perfect_analyst_does_not_beat_a_perfect_baseline():
    assert EV.claim_rule(60, 60, 1.0, **CONTEXT)["beats"] is False
    assert EV.claim_rule(60, 60, 0.99, **CONTEXT)["beats"] is False  # lower end 0.94 < 0.99


# --- the spend ledger -------------------------------------------------------------------------


def test_the_run_cost_uses_the_development_token_prices():
    assert EV.INPUT_USD_PER_TOKEN == 0.80e-6 and EV.OUTPUT_USD_PER_TOKEN == 4.00e-6
    record = rec(usage=(10_000, 2_000))
    assert EV.record_cost_usd(record) == pytest.approx(10_000 * 0.8e-6 + 2_000 * 4e-6)


def test_a_record_with_requests_and_no_usage_costs_the_fallback_per_request():
    assert EV.FALLBACK_USD_PER_REQUEST == 0.006
    record = rec(status="provider_error", requests=3, usage=None, analysis=False)
    assert EV.record_cost_usd(record) == pytest.approx(3 * 0.006)
    assert EV.record_cost_usd(runner_error_record()) == 0.0
    assert EV.record_cost_usd(rec(status="missing_credentials", requests=0, usage=None)) == 0.0


def test_the_ledger_sums_its_lines_and_resumes_from_the_file(tmp_path):
    path = tmp_path / "ledger.jsonl"
    ledger = EV.SpendLedger(path, limit_usd=1.0, before_usd=0.25)
    assert ledger.spent() == 0.25 and not ledger.exceeded()
    ledger.add("v4-A-full-run01", 0.5)
    assert ledger.spent() == pytest.approx(0.75)
    again = EV.SpendLedger(path, limit_usd=1.0, before_usd=0.25)
    assert again.spent() == pytest.approx(0.75)
    assert [json.loads(line)["name"] for line in path.read_text().splitlines()] == [
        "v4-A-full-run01"
    ]


def test_the_ledger_stops_when_the_estimate_reaches_the_limit(tmp_path):
    ledger = EV.SpendLedger(tmp_path / "ledger.jsonl", limit_usd=1.0)
    ledger.add("a", 0.99)
    assert not ledger.exceeded()
    ledger.add("b", 0.01)
    assert ledger.exceeded()  # reaching the limit stops the next run
    assert "22.5" not in ledger.message()
    assert "1.00" in ledger.message() and "stopped" in ledger.message()


def test_the_before_amount_counts_toward_the_limit(tmp_path):
    ledger = EV.SpendLedger(tmp_path / "ledger.jsonl", limit_usd=22.5, before_usd=22.5)
    assert ledger.exceeded()


def test_the_limit_comes_from_the_environment_with_22_5_as_the_default():
    assert EV.DEFAULT_SPEND_LIMIT_USD == 22.5
    assert EV.SPEND_LIMIT_ENV == "TOLERANCE_ARENA_SPEND_LIMIT_USD"
    assert EV.spend_limit_usd({}) == 22.5
    assert EV.spend_limit_usd({"TOLERANCE_ARENA_SPEND_LIMIT_USD": "3.5"}) == 3.5


@pytest.mark.parametrize("bad", ["", "abc", "-1", "0", "nan", "inf", "1e999"])
def test_an_unusable_limit_stops_before_any_run(bad):
    with pytest.raises(ValueError, match="TOLERANCE_ARENA_SPEND_LIMIT_USD"):
        EV.spend_limit_usd({"TOLERANCE_ARENA_SPEND_LIMIT_USD": bad})


def test_a_damaged_ledger_line_stops_the_runner(tmp_path):
    path = tmp_path / "ledger.jsonl"
    path.write_text('{"name": "a", "usd": 0.1}\nnot json\n', encoding="utf-8")
    with pytest.raises(ValueError, match="ledger"):
        EV.SpendLedger(path, limit_usd=1.0).spent()
    path.write_text('{"name": "a", "usd": "x"}\n', encoding="utf-8")
    with pytest.raises(ValueError, match="ledger"):
        EV.SpendLedger(path, limit_usd=1.0).spent()
    path.write_text('{"name": "a", "usd": -1}\n', encoding="utf-8")
    with pytest.raises(ValueError, match="ledger"):
        EV.SpendLedger(path, limit_usd=1.0).spent()


# --- registration of the amendment ------------------------------------------------------------


def _git(repo, *args, env=None):
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=True, text=True, capture_output=True, env=env
    ).stdout.strip()


def _repo(tmp_path):
    repo = tmp_path / "repo"
    (repo / "docs").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    env = {
        **{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
        "GIT_AUTHOR_NAME": "T",
        "GIT_AUTHOR_EMAIL": "t@example.com",
        "GIT_COMMITTER_NAME": "T",
        "GIT_COMMITTER_EMAIL": "t@example.com",
    }
    return repo, env


def _commit(repo, env, date, message="c"):
    stamped = {**env, "GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date}
    _git(repo, "add", ".", env=stamped)
    _git(repo, "commit", "-q", "-m", message, env=stamped)


def test_the_amendment_time_is_the_first_commit_that_holds_its_heading(tmp_path):
    repo, env = _repo(tmp_path)
    protocol = repo / "docs" / "analyst-evaluation-protocol.md"
    protocol.write_text("v0 text\n", encoding="utf-8")
    _commit(repo, env, "2026-12-02T10:00:00Z")
    protocol.write_text(
        "v0 text\n\n" + EV.V4_AMENDMENT_HEADING + "\nregistered\n", encoding="utf-8"
    )
    _commit(repo, env, "2026-12-03T10:00:00Z")
    # A later commit that changes the number of copies of the heading also matches the search
    # (git log -S counts occurrences). The registration time stays that of the first commit.
    protocol.write_text(
        "v0 text\n\n"
        + EV.V4_AMENDMENT_HEADING
        + "\nregistered\n\n"
        + EV.V4_AMENDMENT_HEADING
        + "\nrepeated\n",
        encoding="utf-8",
    )
    _commit(repo, env, "2026-12-03T12:00:00Z")
    assert EV.amendment_commit_time(repo) == EV.parse_timestamp("2026-12-03T10:00:00Z")


def test_an_uncommitted_or_missing_amendment_stops_the_runner(tmp_path):
    repo, env = _repo(tmp_path)
    protocol = repo / "docs" / "analyst-evaluation-protocol.md"
    protocol.write_text("v0 text\n", encoding="utf-8")
    _commit(repo, env, "2026-12-02T10:00:00Z")
    protocol.write_text(
        "v0 text\n\n" + EV.V4_AMENDMENT_HEADING + "\n", encoding="utf-8"
    )  # no commit
    with pytest.raises(ValueError, match="amendment"):
        EV.amendment_commit_time(repo)


def test_a_v4_record_that_started_before_the_amendment_is_refused():
    committed = EV.parse_timestamp("2026-12-03T10:00:00Z")
    early = rec(started_at="2026-12-03T09:59:59Z")
    with pytest.raises(ValueError, match="precedes"):
        EV.v4_tally([early], "positive", protocol_committed_at=committed)
    on_time = rec(started_at="2026-12-03T10:00:00Z")
    assert EV.v4_tally([on_time], "positive", protocol_committed_at=committed)["scored"] == 1


# --- records against the ensemble --------------------------------------------------------------

ENSEMBLE = {
    "boxes": [
        {"id": "e01", "label": "positive", "box": [10.0, 60.0, -0.5, 0.5]},
        {"id": "e02", "label": "negative", "box": [20.0, 70.0, 0.1, 1.0]},
    ]
}


def test_cell_c_records_split_by_the_ensemble_label_not_by_the_record():
    records = [
        rec(box_id="e01", box=(10.0, 60.0, -0.5, 0.5)),
        rec(box_id="e02", box=(20.0, 70.0, 0.1, 1.0)),
        rec(box_id="e02", box=(20.0, 70.0, 0.1, 1.0), run=2),
    ]
    records[1]["evaluation_cell"]["label"] = "positive"  # a wrong label on the record is ignored
    split = EV.v4_split_cell_c(records, ENSEMBLE)
    assert [r["evaluation_cell"]["box_id"] for r in split["positive"]] == ["e01"]
    assert [r["evaluation_cell"]["box_id"] for r in split["negative"]] == ["e02", "e02"]


def test_a_record_that_searched_another_box_than_the_ensemble_names_is_refused():
    wrong = rec(box_id="e01", box=(10.0, 60.0, -0.4, 0.5))
    with pytest.raises(ValueError, match="e01"):
        EV.v4_split_cell_c([wrong], ENSEMBLE)


def test_a_record_for_a_box_outside_the_ensemble_is_refused():
    with pytest.raises(ValueError, match="e99"):
        EV.v4_split_cell_c([rec(box_id="e99")], ENSEMBLE)


def test_a_runner_error_record_has_no_box_to_check_and_stays_in_its_box_group():
    stub = runner_error_record(box_id="e02", box=(20.0, 70.0, 0.1, 1.0))
    stub["parameter_box"] = None
    split = EV.v4_split_cell_c([stub], ENSEMBLE)
    assert len(split["negative"]) == 1


def test_wilson_helpers_the_report_uses_agree_with_the_runner():
    assert EV.wilson_95(0, 0) == (0.0, 1.0)
    low, high = EV.wilson_95(55, 60)
    assert 0.8 < low < 0.82 and math.isclose(high, 0.96, abs_tol=0.01)


# --- the plan: 160 runs, their order and their file names -----------------------------------------


def synthetic_ensemble(count=40):
    boxes = [
        {
            "id": f"e{index:02d}",
            "label": "positive" if index % 2 else "negative",
            "box": [10.0 + index, 60.0 + index / 2, -0.5, 0.5],
        }
        for index in range(1, count + 1)
    ]
    return {"boxes": boxes}


def test_the_plan_is_cell_a_then_cell_b_then_cell_c_box_by_box():
    plan = EV.v4_plan(synthetic_ensemble())
    assert len(plan) == 160
    assert [(r["cell"], r["run"]) for r in plan[:20]] == [("A", i) for i in range(1, 21)]
    assert [(r["cell"], r["run"]) for r in plan[20:40]] == [("B", i) for i in range(1, 21)]
    c_runs = [(r["box_id"], r["run"]) for r in plan[40:]]
    assert c_runs[:4] == [("e01", 1), ("e01", 2), ("e01", 3), ("e02", 1)]
    assert c_runs[-1] == ("e40", 3)
    assert plan[0]["box"] == (0.0, 90.0, -1.2, 1.2) and plan[20]["box"] == (0.0, 60.0, -1.2, 1.2)
    assert plan[40]["box"] == (11.0, 60.5, -0.5, 0.5)


def test_every_run_name_carries_the_rung_the_cell_the_box_and_the_run_index():
    plan = EV.v4_plan(synthetic_ensemble())
    assert plan[0]["name"] == "v4-A-full-run01" and plan[0]["folder"] == "cell-A-full"
    assert plan[19]["name"] == "v4-A-full-run20"
    assert (
        plan[20]["name"] == "v4-B-off-lattice-run01" and plan[20]["folder"] == "cell-B-off-lattice"
    )
    assert plan[40]["name"] == "v4-C-e01-run1" and plan[40]["folder"] == "cell-C-ensemble"
    assert plan[-1]["name"] == "v4-C-e40-run3"
    assert len({r["name"] for r in plan}) == 160


def test_cells_a_and_b_are_positive_and_cell_c_takes_the_ensemble_label():
    plan = EV.v4_plan(synthetic_ensemble())
    assert {r["label"] for r in plan[:40]} == {"positive"}
    assert [r["label"] for r in plan[40:46]] == ["positive"] * 3 + ["negative"] * 3


def test_a_plan_needs_exactly_the_registered_forty_boxes():
    with pytest.raises(ValueError, match="40"):
        EV.v4_plan(synthetic_ensemble(39))
    with pytest.raises(ValueError, match="40"):
        EV.v4_plan(synthetic_ensemble(41))


def test_the_ledger_lists_the_names_it_charged(tmp_path):
    ledger = EV.SpendLedger(tmp_path / "ledger.jsonl", limit_usd=1.0)
    assert ledger.names() == set()
    ledger.add("v4-A-full-run01", 0.01)
    ledger.add("v4-A-full-run02", 0.02)
    assert ledger.names() == {"v4-A-full-run01", "v4-A-full-run02"}
