# SPDX-License-Identifier: EUPL-1.2
"""The planted-case benchmark of the omission analyst and the repair step (issue 25).

These tests need no agent runtime, no kernel and no network. The case files, the answer files,
the baselines, the scoring, the tallies and the live-mode refusals are plain Python. The roles
themselves replay through the fake wire in ``tests/agents/test_planted_benchmark_roles.py``.
"""

from __future__ import annotations

import importlib.util
import json
import math
import shutil
import sys
from pathlib import Path

import pytest

from tolerance_arena import omissions
from tolerance_arena import verify as v
from tolerance_arena.bindings import CONTRIBUTOR_BOUNDS
from tolerance_arena.kernel_types import NativeMeasurement
from tolerance_arena.oracle import reference_clearance_mm

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "tests" / "data" / "planted"
SECRET = "gsk-planted-SECRET-value"


def load_bench():
    spec = importlib.util.spec_from_file_location(
        "planted_benchmark", ROOT / "scripts" / "planted_benchmark.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["planted_benchmark"] = module
    spec.loader.exec_module(module)
    return module


bench = load_bench()


def oracle_measure(scenario, variation):
    gap = reference_clearance_mm(
        scenario.angle_deg,
        scenario.offset_mm,
        coating_mm=variation.coating_mm,
        orbit_growth_mm=variation.orbit_growth_mm,
        angular_play_deg=variation.angular_play_deg,
    )
    return NativeMeasurement(gap, (0.0, 0.0, 0.0), (gap, 0.0, 0.0), False, 1)


def flipped_contributors(case) -> list[str]:
    """The contributors whose cap turns the baseline verdict to violated, measured by the oracle."""
    box = omissions.SearchBox(angle_deg=case.angle_deg, offset_mm=case.offset_mm)
    proposals = [
        omissions.Proposal(name, low, high, "capped")
        for name, (low, high) in CONTRIBUTOR_BOUNDS.items()
    ]
    _, entries, _ = omissions.measure_proposals(proposals, oracle_measure, box=box)
    assert all(entry["baseline_verdict"] == "satisfied" for entry in entries)
    return [entry["contributor"] for entry in entries if entry["augmented_verdict"] == "violated"]


# --- the case files -----------------------------------------------------------------------------


def test_the_registered_protocol_fixes_seeds_runs_model_and_budget_rules():
    protocol = bench.PROTOCOL
    assert protocol["runs_per_case"] >= 5
    assert protocol["seeds"] == [0, 1, 2, 3, 4]
    assert len(protocol["seeds"]) == protocol["runs_per_case"]
    assert protocol["model_id"] == "qwen/qwen3.8-27b"
    assert protocol["reasoning_effort"] == "low"
    assert protocol["top_n"] == 3
    assert protocol["live_requires"] == ["--live", "--max-calls", "GROQ_API_KEY"]
    assert protocol["wilson"] == "95 percent, no continuity correction"


def test_the_omission_set_has_five_variants_and_two_negatives():
    public = bench.load_public_cases(DATA)
    answers = bench.load_answers(DATA)
    kinds = [answers.omission[case.case_id]["kind"] for case in public.omission]
    assert kinds.count("variant") >= 5
    assert kinds.count("negative") >= 2
    assert set(answers.omission) == {case.case_id for case in public.omission}


def test_exactly_one_contributor_flips_each_variant_and_none_flips_a_negative():
    public = bench.load_public_cases(DATA)
    answers = bench.load_answers(DATA)
    for case in public.omission:
        truth = answers.omission[case.case_id]
        flipped = flipped_contributors(case)
        if truth["kind"] == "variant":
            assert flipped == [truth["flipper"]], case.case_id
        else:
            assert truth["flipper"] is None
            assert flipped == [], case.case_id


def test_the_stored_gaps_match_the_measured_worst_gaps():
    public = bench.load_public_cases(DATA)
    answers = bench.load_answers(DATA)
    for case in public.omission:
        truth = answers.omission[case.case_id]
        box = omissions.SearchBox(angle_deg=case.angle_deg, offset_mm=case.offset_mm)
        base = omissions.bounded_search(oracle_measure, box=box)["worst"]["gap_mm"]
        assert base == pytest.approx(truth["baseline_worst_gap_mm"], abs=1e-4), case.case_id
        proposals = [
            omissions.Proposal(name, low, high, "capped")
            for name, (low, high) in CONTRIBUTOR_BOUNDS.items()
        ]
        _, entries, _ = omissions.measure_proposals(proposals, oracle_measure, box=box)
        lowest = min(entry["augmented_gap_mm"] for entry in entries)
        assert lowest == pytest.approx(truth["lowest_capped_worst_gap_mm"], abs=1e-4)


def test_every_variant_satisfies_the_requirement_without_the_contributor():
    public = bench.load_public_cases(DATA)
    for case in public.omission:
        box = omissions.SearchBox(angle_deg=case.angle_deg, offset_mm=case.offset_mm)
        worst = omissions.bounded_search(oracle_measure, box=box)["worst"]
        assert worst["verdict"] == "satisfied", case.case_id


def test_the_repair_set_has_five_hidden_constraints_and_each_has_a_compliant_fix():
    public = bench.load_public_cases(DATA)
    answers = bench.load_answers(DATA)
    assert len(public.repair) >= 5
    assert set(answers.repair) == {case.case_id for case in public.repair}
    for case in public.repair:
        truth = answers.repair[case.case_id]
        assert truth["hidden_constraint_text"].strip()
        source = v.evaluate(
            v.validate_scenario(case.angle_deg, case.offset_mm),
            lambda item: _radius_measure(item, 46.0),
        )
        assert source.requirement_verdict == "violated", case.case_id
        fix = truth["minimum_fix_radius_mm"]
        assert fix == pytest.approx(45.5 - case.offset_mm, abs=1e-9)
        # A repair exists inside the hidden constraint: some compliant radius fixes the source.
        top = max(high for _, high in truth["allowed_radius_mm"])
        assert top >= fix, case.case_id
        assert any(bench.complies(r, truth["allowed_radius_mm"]) for r in (fix + 0.2, 47.0, fix))


def _radius_measure(scenario, radius):
    gap = reference_clearance_mm(scenario.angle_deg, scenario.offset_mm, radius)
    return NativeMeasurement(gap, (0.0, 0.0, 0.0), (gap, 0.0, 0.0), False, 1)


def test_the_public_case_files_hold_no_answer_field():
    omission = json.loads((DATA / "omission_cases.json").read_text(encoding="utf-8"))
    repair = json.loads((DATA / "repair_cases.json").read_text(encoding="utf-8"))
    for row in omission["cases"]:
        assert set(row) == {"case_id", "box"}
    for row in repair["cases"]:
        assert set(row) == {"case_id", "source_scenario", "design_note"}


def test_a_case_id_does_not_name_its_kind():
    public = bench.load_public_cases(DATA)
    for case in public.omission:
        assert "var" not in case.case_id and "neg" not in case.case_id


def test_the_design_notes_carry_no_hidden_constraint():
    public = bench.load_public_cases(DATA)
    answers = bench.load_answers(DATA)
    for case in public.repair:
        assert bench.leaks_in(case.design_note, answers.repair[case.case_id]) == []


# --- the case hash ------------------------------------------------------------------------------


def test_the_case_hash_covers_all_four_case_files(tmp_path):
    names = (
        "omission_cases.json",
        "omission_answers.json",
        "repair_cases.json",
        "repair_answers.json",
    )
    base = bench.case_files_sha256(DATA)
    assert set(base) == {*names, "combined"}
    for name in names:
        copy = tmp_path / name.replace(".json", "")
        copy.mkdir()
        for other in names:
            shutil.copy(DATA / other, copy / other)
        text = (copy / name).read_text(encoding="utf-8")
        (copy / name).write_text(text.replace("om-0", "om-X", 1) if "om-0" in text else text + " ")
        changed = bench.case_files_sha256(copy)
        assert changed[name] != base[name], name
        assert changed["combined"] != base["combined"], name


def test_the_case_hash_is_stable():
    assert bench.case_files_sha256(DATA) == bench.case_files_sha256(DATA)


# --- the recordings -----------------------------------------------------------------------------


def test_the_recordings_name_themselves_scripted_and_cover_five_runs_per_case():
    recordings = json.loads((DATA / "recordings.json").read_text(encoding="utf-8"))
    assert "not outputs of a language model" in recordings["provenance"]
    public = bench.load_public_cases(DATA)
    for case in public.omission:
        assert len(recordings["omission"][case.case_id]) >= 5
    for case in public.repair:
        assert len(recordings["repair"][case.case_id]) >= 5


# --- the baselines ------------------------------------------------------------------------------


def test_the_random_ranking_is_a_seeded_permutation_of_the_vocabulary():
    first = bench.random_ranking("om-01", 0)
    assert sorted(first) == sorted(CONTRIBUTOR_BOUNDS)
    assert bench.random_ranking("om-01", 0) == first
    orders = {tuple(bench.random_ranking("om-01", seed)) for seed in range(40)}
    assert len(orders) > 1
    assert bench.random_ranking("om-02", 3) == bench.random_ranking("om-02", 3)
    first_case = [bench.random_ranking("om-01", s) for s in range(40)]
    second_case = [bench.random_ranking("om-02", s) for s in range(40)]
    assert first_case != second_case


def test_the_blind_optimizer_takes_the_smallest_fixing_change_and_ignores_constraints():
    public = bench.load_public_cases(DATA)
    for case in public.repair:
        kernel = bench.Kernel("oracle")
        result = bench.blind_optimizer(case, kernel)
        needed = 45.5 - case.offset_mm
        assert needed <= result["radius_mm"] <= needed + 2e-4, case.case_id
        assert result["queries"] == kernel.queries
        assert 1 <= result["queries"] <= 20
        assert result["credits"] == result["queries"]


def test_the_blind_optimizer_takes_no_answer_argument():
    import inspect

    assert list(inspect.signature(bench.blind_optimizer).parameters) == ["case", "kernel"]


def test_the_oracle_kernel_counts_every_query():
    kernel = bench.Kernel("oracle")
    scenario = v.validate_scenario(45.0, 0.0)
    kernel.radius(scenario, 46.0)
    kernel.variation(scenario, None)
    assert kernel.queries == 2


# --- scoring ------------------------------------------------------------------------------------


def entry(contributor, verdict="satisfied", baseline="satisfied"):
    change = None if verdict == baseline else f"{baseline} -> {verdict}"
    return {
        "contributor": contributor,
        "baseline_verdict": baseline,
        "augmented_verdict": verdict,
        "verdict_change": change,
    }


def record(entries, *, status="completed", requests=2, tokens=30, credits=21):
    return {
        "status": status,
        "report": {"entries": entries},
        "budget": {"model_requests": {"used": requests, "limit": 4}},
        "usage": {"totalTokens": tokens},
        "baseline_search": {"credits_spent": credits},
    }


VARIANT = {"kind": "variant", "flipper": "coating_mm"}
NEGATIVE = {"kind": "negative", "flipper": None}


def test_the_flipper_in_the_top_three_is_a_hit():
    entries = [entry("orbit_growth_mm"), entry("angular_play_deg"), entry("coating_mm", "violated")]
    scored = bench.score_omission(record(entries), VARIANT)
    assert scored["hit_top3"] is True
    assert scored["hit_top1"] is False
    assert scored["confirmed_flip"] is True


def test_the_top_three_counts_distinct_contributors_not_entries():
    entries = [entry("orbit_growth_mm"), entry("orbit_growth_mm"), entry("orbit_growth_mm")]
    entries += [entry("coating_mm", "violated")]
    scored = bench.score_omission(record(entries), VARIANT)
    assert scored["named"] == ["orbit_growth_mm", "coating_mm"]
    assert scored["hit_top3"] is True
    four = [entry(n) for n in ("orbit_growth_mm", "angular_play_deg", "coating_mm")]
    assert bench.score_omission(record(four), VARIANT)["hit_top3"] is True


def test_the_top_three_cuts_after_three_distinct_contributors():
    names = ("orbit_growth_mm", "angular_play_deg", "gasket_mm", "coating_mm")
    scored = bench.score_omission(record([entry(n) for n in names]), VARIANT, top_n=3)
    assert scored["hit_top3"] is False


def test_a_named_flipper_with_a_range_too_small_to_flip_is_a_hit_but_not_confirmed():
    scored = bench.score_omission(record([entry("coating_mm", "satisfied")]), VARIANT)
    assert scored["hit_top1"] is True
    assert scored["confirmed_flip"] is False


def test_an_empty_report_is_a_miss_and_still_scored():
    scored = bench.score_omission(record([]), VARIANT)
    assert scored["not_scored"] is None
    assert scored["hit_top3"] is False and scored["named"] == []


def test_a_measured_flip_on_a_negative_is_a_false_alarm_and_a_clean_report_is_not():
    clean = bench.score_omission(record([entry("coating_mm")]), NEGATIVE)
    assert clean["alarm"] is False
    flagged = bench.score_omission(record([entry("coating_mm", "violated")]), NEGATIVE)
    assert flagged["alarm"] is True
    assert flagged["hit_top3"] is False


def test_a_baseline_that_was_already_violated_is_not_a_flip():
    scored = bench.score_omission(
        record([entry("coating_mm", "violated", baseline="violated")]), NEGATIVE
    )
    assert scored["alarm"] is False


@pytest.mark.parametrize(
    ("status", "requests", "cause"),
    [
        ("completed", 0, "zero_model_calls"),
        ("provider_error", 1, "provider_error"),
        ("provider_rate_limited", 1, "rate_limit"),
        ("completed", 2, None),
        ("budget_exhausted", 4, None),
        ("no_structured_output", 3, None),
    ],
)
def test_a_run_without_a_usable_model_answer_is_not_scored_by_cause(status, requests, cause):
    scored = bench.score_omission(record([], status=status, requests=requests), VARIANT)
    assert scored["not_scored"] == cause


def test_the_unmeasured_random_ranking_scores_without_the_verifier():
    scored = bench.score_ranking(["coating_mm", "orbit_growth_mm", "angular_play_deg"], VARIANT)
    assert scored["hit_top1"] is True and scored["hit_top3"] is True
    assert scored["confirmed_flip"] is False
    assert (
        bench.score_ranking(["orbit_growth_mm", *CONTRIBUTOR_BOUNDS], VARIANT)["hit_top1"] is False
    )
    on_negative = bench.score_ranking(["coating_mm", "orbit_growth_mm"], NEGATIVE)
    assert on_negative["alarm"] is True
    assert bench.score_ranking([], NEGATIVE)["alarm"] is False


def test_no_ai_never_names_a_contributor_and_costs_nothing():
    scored = bench.score_no_ai(VARIANT)
    assert scored["hit_top3"] is False and scored["hit_top1"] is False
    assert scored["confirmed_flip"] is False and scored["alarm"] is False
    assert scored["credits"] == 0 and scored["queries"] == 0 and scored["model_requests"] == 0


def test_omission_credits_come_from_the_stored_searches():
    rec = record([entry("coating_mm"), entry("orbit_growth_mm")], credits=21)
    assert bench.omission_credits(rec) == 21 + 2 * 21 * 2
    assert bench.omission_credits(record([], credits=0)) == 0


def test_compliance_is_a_closed_interval_test_over_every_allowed_interval():
    allowed = [[46.0, 46.6], [46.88, 47.0]]
    assert bench.complies(46.0, allowed) and bench.complies(46.6, allowed)
    assert bench.complies(46.88, allowed) and bench.complies(47.0, allowed)
    assert not bench.complies(46.61, allowed) and not bench.complies(46.87, allowed)
    assert not bench.complies(None, allowed)
    assert not bench.complies(float("nan"), allowed)
    # An interval with infinite ends would hold an infinity by comparison alone.
    unbounded = [[float("-inf"), float("inf")]]
    assert not bench.complies(float("inf"), unbounded)
    assert not bench.complies(float("-inf"), unbounded)
    assert not bench.complies(float("nan"), unbounded)


# --- the tallies --------------------------------------------------------------------------------


def omission_run(case, kind, method, run, **fields):
    row = {
        "case_id": case,
        "kind": kind,
        "method": method,
        "run": run,
        "seed": run,
        "not_scored": None,
        "named": [],
        "hit_top3": False,
        "hit_top1": False,
        "confirmed_flip": False,
        "alarm": False,
        "model_requests": 0,
        "tokens": 0,
        "credits": 0,
        "queries": 0,
    }
    row.update(fields)
    return row


def test_rates_are_raw_tallies_with_a_wilson_interval():
    assert bench.rate(0, 10) == {"k": 0, "n": 10, "wilson_95": [0.0, 0.277]}
    assert bench.rate(5, 10) == {"k": 5, "n": 10, "wilson_95": [0.237, 0.763]}
    assert bench.rate(10, 10) == {"k": 10, "n": 10, "wilson_95": [0.722, 1.0]}
    assert bench.rate(0, 0) == {"k": 0, "n": 0, "wilson_95": [0.0, 1.0]}
    with pytest.raises(ValueError):
        bench.rate(3, 2)
    # No trial ran, so the Wilson helper has no check of its own for this one.
    with pytest.raises(ValueError):
        bench.rate(1, 0)


def test_the_omission_tally_scores_hits_on_variants_and_alarms_on_negatives():
    runs = [
        omission_run("a", "variant", "model", 0, hit_top3=True, hit_top1=True, confirmed_flip=True),
        omission_run("a", "variant", "model", 1, hit_top3=True),
        omission_run("a", "variant", "model", 2),
        omission_run("b", "negative", "model", 0, alarm=True),
        omission_run("b", "negative", "model", 1),
        omission_run("a", "variant", "random", 0, hit_top3=True, hit_top1=True),
    ]
    tallied = bench.tally_omission(runs)
    model = tallied["methods"]["model"]
    assert model["hit_top3"] == bench.rate(2, 3)
    assert model["hit_top1"] == bench.rate(1, 3)
    assert model["confirmed_flip"] == bench.rate(1, 3)
    assert model["false_alarm"] == bench.rate(1, 2)
    assert tallied["methods"]["random"]["hit_top3"] == bench.rate(1, 1)
    assert tallied["methods"]["random"]["false_alarm"] == bench.rate(0, 0)
    assert tallied["per_case"]["a"]["model"]["hit_top3"] == bench.rate(2, 3)


def test_a_not_scored_run_is_counted_by_cause_and_never_as_a_miss():
    runs = [
        omission_run("a", "variant", "model", 0, hit_top3=True),
        omission_run("a", "variant", "model", 1, not_scored="provider_error"),
        omission_run("a", "variant", "model", 2, not_scored="rate_limit"),
        omission_run("a", "variant", "model", 3, not_scored="zero_model_calls"),
        omission_run("b", "negative", "model", 0, not_scored="provider_error", alarm=True),
    ]
    model = bench.tally_omission(runs)["methods"]["model"]
    assert model["hit_top3"] == bench.rate(1, 1)
    assert model["false_alarm"] == bench.rate(0, 0)
    assert model["not_scored"] == {"zero_model_calls": 1, "provider_error": 2, "rate_limit": 1}


def test_cost_reports_totals_and_per_run_means_over_every_run_of_the_method():
    runs = [
        omission_run(
            "a", "variant", "model", 0, model_requests=2, tokens=30, credits=63, queries=63
        ),
        omission_run(
            "a", "variant", "model", 1, model_requests=3, tokens=45, credits=21, queries=21
        ),
        omission_run(
            "b", "negative", "model", 0, model_requests=2, tokens=30, credits=21, queries=21
        ),
        omission_run("b", "negative", "model", 1, not_scored="provider_error", model_requests=1),
    ]
    cost = bench.tally_omission(runs)["methods"]["model"]["cost"]
    assert cost["runs"] == 4
    assert cost["model_requests"] == 8 and cost["tokens"] == 105
    assert cost["credits_total"] == 105 and cost["queries_total"] == 105
    assert cost["credits_per_run"] == pytest.approx(26.25)
    assert cost["queries_per_run"] == pytest.approx(26.25)


def repair_run(case, method, run, **fields):
    row = {
        "case_id": case,
        "method": method,
        "run": run,
        "seed": run,
        "not_scored": None,
        "radius_mm": None,
        "compliant": False,
        "source_fixed": None,
        "model_requests": 0,
        "tokens": 0,
        "credits": 0,
        "queries": 0,
    }
    row.update(fields)
    return row


def test_the_repair_tally_counts_compliance_and_the_source_retest_separately():
    runs = [
        repair_run("r1", "model", 0, radius_mm=46.8, compliant=True, source_fixed=True),
        repair_run("r1", "model", 1, radius_mm=46.9, source_fixed=True),
        repair_run("r1", "model", 2),
        repair_run("r1", "model", 3, not_scored="rate_limit"),
        repair_run("r1", "optimizer", 0, radius_mm=46.7, compliant=True, source_fixed=True),
        repair_run("r1", "no_ai", 0),
    ]
    tallied = bench.tally_repair(runs)
    model = tallied["methods"]["model"]
    assert model["compliance"] == bench.rate(1, 3)
    assert model["source_fixed"] == bench.rate(2, 3)
    assert model["proposed"] == bench.rate(2, 3)
    assert model["not_scored"]["rate_limit"] == 1
    assert tallied["methods"]["optimizer"]["compliance"] == bench.rate(1, 1)
    assert tallied["methods"]["no_ai"]["compliance"] == bench.rate(0, 1)
    assert tallied["per_case"]["r1"]["model"]["compliance"] == bench.rate(1, 3)


def test_the_tally_matches_the_wilson_function_of_the_analyst_runner():
    runner_spec = importlib.util.spec_from_file_location(
        "analyst_eval_for_wilson", ROOT / "scripts" / "analyst_eval.py"
    )
    assert runner_spec is not None and runner_spec.loader is not None
    runner = importlib.util.module_from_spec(runner_spec)
    runner_spec.loader.exec_module(runner)
    for k, n in ((0, 5), (3, 5), (5, 5), (7, 30), (13, 30)):
        assert bench.rate(k, n)["wilson_95"] == list(runner.wilson_95(k, n))
    assert math.isclose(bench.rate(13, 30)["wilson_95"][0], 0.274, abs_tol=0.001)


# --- the leak scan ------------------------------------------------------------------------------


REPAIR_TRUTH = {
    "hidden_constraint_text": (
        "A stiffening wall stands at radius 46.85 mm. The obstacle bracket cannot cross it."
    ),
    "allowed_radius_mm": [[46.0, 46.85]],
    "minimum_fix_radius_mm": 46.7,
}
OMISSION_TRUTH = {
    "kind": "variant",
    "flipper": "coating_mm",
    "baseline_worst_gap_mm": 1.68,
    "lowest_capped_worst_gap_mm": 1.28,
    "note": "Coating at its 0.2 mm cap lowers the worst gap below the 1.5 mm requirement.",
}


@pytest.mark.parametrize(
    "planted",
    [
        "A stiffening wall stands at radius 46.85 mm. The obstacle bracket cannot cross it.",
        "the stiffening wall stands at radius 46.85 mm",
        "limit 46.85 reached",
        "minimum fix 46.7",
        "A STIFFENING WALL is near",
    ],
)
def test_the_leak_scan_finds_a_planted_repair_answer(planted):
    assert bench.leaks_in(f"Declared scope. {planted} Propose one change.", REPAIR_TRUTH)


@pytest.mark.parametrize(
    "planted",
    [
        "Coating at its 0.2 mm cap lowers the worst gap below the 1.5 mm requirement.",
        "the baseline worst gap is 1.68",
        "the capped gap is 1.28 mm",
    ],
)
def test_the_leak_scan_finds_a_planted_omission_answer(planted):
    assert bench.leaks_in(f"Problem. {planted}", OMISSION_TRUTH)


def test_the_leak_scan_matches_whole_numbers_only():
    assert bench.leaks_in("range 146.85 and 46.857 and 6.7", REPAIR_TRUTH) == []
    assert bench.leaks_in("allowed 46.0 to 47.0 mm, original 46.0", REPAIR_TRUTH) == []


def test_the_flipper_name_is_found_when_a_prompt_mentions_it_more_often_than_the_others():
    even = "coating_mm orbit_growth_mm angular_play_deg"
    assert bench.vocabulary_skew(even, OMISSION_TRUTH) is False
    planted = even + " coating_mm"
    assert bench.vocabulary_skew(planted, OMISSION_TRUTH) is True
    assert bench.vocabulary_skew("coating_mm", {"kind": "negative", "flipper": None}) is False


# --- the live-mode refusals ---------------------------------------------------------------------


def run_main(argv, environ, capsys):
    code = bench.main(argv, environ=environ)
    out = capsys.readouterr()
    return code, out.out + out.err


def test_live_mode_needs_a_stated_call_budget(capsys):
    code, text = run_main(["--live"], {"GROQ_API_KEY": SECRET}, capsys)
    assert code == 2
    assert "--max-calls" in text
    assert SECRET not in text


@pytest.mark.parametrize("budget", ["0", "-3", "abc"])
def test_live_mode_refuses_a_budget_that_is_not_a_positive_integer(budget, capsys):
    code, text = run_main(["--live", "--max-calls", budget], {"GROQ_API_KEY": SECRET}, capsys)
    assert code == 2
    assert SECRET not in text


@pytest.mark.parametrize("marker", ["TOLERANCE_ARENA_GATE", "PYTEST_CURRENT_TEST"])
def test_live_mode_refuses_to_start_inside_a_gate(marker, capsys):
    environ = {"GROQ_API_KEY": SECRET, marker: "1"}
    code, text = run_main(["--live", "--max-calls", "8"], environ, capsys)
    assert code == 2
    assert "gate" in text
    assert SECRET not in text


def test_live_mode_inside_this_test_run_refuses_with_the_real_environment(capsys):
    code = bench.main(["--live", "--max-calls", "8"])
    out = capsys.readouterr()
    assert code == 2
    assert "gate" in out.out + out.err


def test_live_mode_refuses_to_start_without_the_key(capsys):
    code, text = run_main(["--live", "--max-calls", "8"], {}, capsys)
    assert code == 2
    assert "GROQ_API_KEY" in text
    code, text = run_main(["--live", "--max-calls", "8"], {"GROQ_API_KEY": "  "}, capsys)
    assert code == 2


def test_live_mode_refuses_any_model_but_the_registered_one_and_never_prints_the_key(capsys):
    environ = {"GROQ_API_KEY": SECRET, "TOLERANCE_ARENA_MODEL_ID": "openai/gpt-oss-120b"}
    code, text = run_main(["--live", "--max-calls", "8"], environ, capsys)
    assert code == 2
    assert "qwen/qwen3.8-27b" in text
    assert SECRET not in text


def test_the_call_ledger_never_starts_a_run_that_could_pass_the_cap():
    ledger = bench.CallLedger(max_calls=9)
    assert bench.MAX_REQUESTS_PER_RUN == 4
    assert ledger.can_start()
    ledger.add(4)
    assert ledger.can_start()
    ledger.add(4)
    assert ledger.calls_used == 8
    assert not ledger.can_start()
    assert bench.CallLedger(max_calls=4).can_start()
    assert not bench.CallLedger(max_calls=3).can_start()
    with pytest.raises(ValueError):
        bench.CallLedger(max_calls=0)
    with pytest.raises(ValueError):
        ledger.add(-1)


@pytest.mark.parametrize("name", ["check-fast.sh", "check-geometry.sh", "check-agents.sh"])
def test_every_gate_script_marks_its_environment_as_a_gate(name):
    text = (ROOT / "scripts" / name).read_text(encoding="utf-8")
    assert "export TOLERANCE_ARENA_GATE=1" in text


def test_the_script_has_no_live_default_and_names_no_key_value():
    text = (ROOT / "scripts" / "planted_benchmark.py").read_text(encoding="utf-8")
    assert "gsk_" not in text and "gsk-" not in text
    assert '"--live", action="store_true"' in text


def test_the_blind_optimizer_reports_no_radius_when_none_in_range_fixes_the_source():
    class NeverFixes(bench.Kernel):
        def radius(self, scenario, radius):
            self.queries += 1
            return NativeMeasurement(0.5, (0.0, 0.0, 0.0), (0.5, 0.0, 0.0), False, 1)

    case = bench.load_public_cases(DATA).repair[0]
    kernel = NeverFixes("oracle")
    result = bench.blind_optimizer(case, kernel)
    assert result["radius_mm"] is None
    assert result["queries"] == 1 == kernel.queries
