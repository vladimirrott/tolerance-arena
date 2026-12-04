# SPDX-License-Identifier: EUPL-1.2
"""The two read-only documents of the adversary page, derived from the repository.

``determinism_document`` and ``adversary_document`` read code, docs and the committed records of
the analyst evaluation and return plain data. These tests build both from the real clone and check
that every claim traces to a file: each source snippet occurs in its file, each interval recomputes
from its counts, and the counts equal those of the report scripts. One test edits a copy of a record
and shows that the document moves with it, so no number is a constant. No kernel, no model and no
network are involved.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import os
import re
import shutil
from collections import defaultdict
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from tolerance_arena import api_adversary as adv

ROOT = Path(__file__).resolve().parents[1]
STATEMENT_KEYS = {"id", "subject", "class", "reason", "sources"}
CLASSES = {"deterministic", "depends_on_model", "depends_on_environment"}
REQUIRED_IDS = (
    "pose-measurement",
    "verdict",
    "result-id",
    "replay",
    "sweep",
    "search-seeded",
    "search-baselines",
    "reports",
    "analyst-proposals",
    "analyst-summary",
    "timing",
    "provider",
)
EXPECTED_CLASS = {
    "pose-measurement": "deterministic",
    "verdict": "deterministic",
    "result-id": "deterministic",
    "replay": "deterministic",
    "sweep": "deterministic",
    "search-seeded": "deterministic",
    "search-baselines": "deterministic",
    "reports": "deterministic",
    "analyst-proposals": "depends_on_model",
    "analyst-summary": "depends_on_model",
    "timing": "depends_on_environment",
    "provider": "depends_on_environment",
}
DASHES = ("—", "–")
KEBAB = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
SECRET_SHAPES = re.compile(
    r"gsk_[A-Za-z0-9]|sk-[A-Za-z0-9]{16,}|Bearer\s|api[_-]?key|Authorization|/home/|/Users/|"
    r"\.env\b",
    re.IGNORECASE,
)
UI_HEADLINE = "One model, one fixture, one oracle, one effort and 20 needle boxes."


def load_script(name: str) -> Any:
    spec = importlib.util.spec_from_file_location(
        f"adv_test_{name}", ROOT / "scripts" / f"{name}.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def walk(value: Any, path: tuple[str, ...] = ()) -> Iterator[tuple[tuple[str, ...], Any]]:
    """Every node of a JSON value with its key path."""
    yield path, value
    if isinstance(value, dict):
        for key, child in value.items():
            yield from walk(child, (*path, str(key)))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from walk(child, (*path, str(index)))


def strings(value: Any) -> Iterator[tuple[tuple[str, ...], str]]:
    for path, node in walk(value):
        if isinstance(node, str):
            yield path, node


def independent_wilson(k: int, n: int) -> tuple[float, float]:
    """The Wilson score interval at z = 1.96, written out again without rounding."""
    z = 1.96
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return max(0.0, centre - half), min(1.0, centre + half)


@pytest.fixture(scope="module")
def determinism() -> dict[str, Any]:
    return adv.determinism_document(ROOT)


@pytest.fixture(scope="module")
def adversary() -> dict[str, Any]:
    return adv.adversary_document(ROOT)


# --- the Wilson interval ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("k", "n", "expected"),
    [
        (0, 10, (0.0, 0.277)),
        (5, 10, (0.237, 0.763)),
        (10, 10, (0.722, 1.0)),
        (186, 199, (0.891, 0.961)),
        (87, 100, (0.79, 0.922)),
        (0, 100, (0.0, 0.036)),
    ],
)
def test_wilson_interval_gives_the_registered_values(k: int, n: int, expected) -> None:
    assert adv.wilson_interval(k, n) == expected


def test_wilson_interval_matches_an_independent_formula_to_a_thousandth() -> None:
    for n in (1, 2, 7, 20, 97, 199, 6000):
        for k in sorted({0, 1, n // 3, n // 2, n - 1, n}):
            low, high = adv.wilson_interval(k, n)
            ref_low, ref_high = independent_wilson(k, n)
            assert abs(low - ref_low) <= 0.0011, (k, n)
            assert abs(high - ref_high) <= 0.0011, (k, n)
            # The registered upper end is cut to three decimals, so it can sit a thousandth
            # below a rate near zero (1 of 6000 gives [0.0, 0.0] in the report scripts too).
            assert 0.0 <= low <= k / n + 0.001, (k, n)
            assert k / n - 0.001 <= high <= 1.0, (k, n)


def test_wilson_interval_equals_the_report_scripts_for_many_counts() -> None:
    v5 = load_script("analyst_eval_v5")
    for n in (1, 5, 20, 96, 97, 100, 199, 300, 6000):
        for k in range(0, min(n, 60) + 1):
            assert adv.wilson_interval(k, n) == v5.wilson_interval(k, n), (k, n)
        assert adv.wilson_interval(n, n) == v5.wilson_interval(n, n)


def test_wilson_interval_refuses_an_impossible_count() -> None:
    for k, n in ((-1, 5), (6, 5), (1, -2)):
        with pytest.raises(ValueError):
            adv.wilson_interval(k, n)
    assert adv.wilson_interval(0, 0) == (0.0, 1.0)


# --- determinism_document -----------------------------------------------------------------------


def test_statements_have_the_contract_shape(determinism) -> None:
    assert set(determinism) >= {"statements"}
    seen: set[str] = set()
    for statement in determinism["statements"]:
        assert set(statement) == STATEMENT_KEYS, statement.get("id")
        assert KEBAB.match(statement["id"]), statement["id"]
        assert statement["id"] not in seen
        seen.add(statement["id"])
        assert statement["class"] in CLASSES
        assert isinstance(statement["subject"], str) and statement["subject"].strip()
        reason = statement["reason"]
        assert isinstance(reason, str) and reason.endswith(".") and "\n" not in reason
        assert statement["sources"], statement["id"]
        for source in statement["sources"]:
            assert set(source) == {"file", "snippet"}


def test_the_ids_the_page_uses_as_section_keys_exist(determinism) -> None:
    ids = {statement["id"] for statement in determinism["statements"]}
    assert set(REQUIRED_IDS) <= ids
    assert "model-writes-no-verdict" in ids


def test_every_source_file_exists_and_holds_its_snippet(determinism) -> None:
    for statement in determinism["statements"]:
        for source in statement["sources"]:
            path = ROOT / source["file"]
            assert not Path(source["file"]).is_absolute()
            assert path.is_file(), source["file"]
            assert source["snippet"] in path.read_text(encoding="utf-8"), (
                statement["id"],
                source,
            )


def test_the_classes_follow_the_registered_split(determinism) -> None:
    by_id = {statement["id"]: statement for statement in determinism["statements"]}
    for key, expected in EXPECTED_CLASS.items():
        assert by_id[key]["class"] == expected, key
    assert {statement["class"] for statement in determinism["statements"]} == CLASSES


def test_no_dash_punctuation_in_the_determinism_document(determinism) -> None:
    for path, text in strings(determinism):
        assert not any(dash in text for dash in DASHES), (path, text)


def test_the_kernel_is_not_claimed_bit_identical(determinism) -> None:
    """The records hold repeats of one pose that differ in the last bits. The document says so."""
    by_id = {statement["id"]: statement for statement in determinism["statements"]}
    assert by_id["kernel-last-bits"]["class"] == "depends_on_environment"
    repeated = determinism["observations"]["repeated_pose_gaps"]
    assert repeated["poses_measured_more_than_once"] > 1000
    assert repeated["poses_with_different_gaps"] > 0
    assert repeated["largest_difference_mm"] < 1e-12
    assert repeated["oracle_tolerance_mm"] == 1e-5


def statement_text(determinism, key: str) -> str:
    (found,) = [item for item in determinism["statements"] if item["id"] == key]
    return found["reason"]


def test_the_pose_measurement_statement_names_the_reference_of_each_mechanism(determinism) -> None:
    text = statement_text(determinism, "pose-measurement")
    assert text.startswith("On the rotating_pin_v1 fixture, every repeat of a pose")
    assert "a closed-form formula for the pin and the three families" in text
    assert "a second measurement by the same kernel for the two STEP samples" in text
    assert "analytic reference" not in text


def test_the_verdict_statement_does_not_call_every_reference_analytic(determinism) -> None:
    text = statement_text(determinism, "verdict")
    assert "analytic" not in text
    assert "whether it agrees with the reference" in text


def test_the_result_id_statement_counts_the_repeats_whose_last_bits_differ(determinism) -> None:
    repeated = determinism["observations"]["repeated_pose_gaps"]
    text = statement_text(determinism, "result-id")
    assert "The same stored content gives the same id" in text
    assert (
        f"{repeated['poses_with_different_gaps']} of {repeated['poses_measured_more_than_once']} "
        "repeated poses"
    ) in text
    assert "gives a different id" in text


def test_the_replay_statement_says_which_design_a_sweep_or_pose_replay_measures(
    determinism,
) -> None:
    text = statement_text(determinism, "replay")
    assert "measures the mechanism the catalog holds now" in text
    assert "does not check that this is the design the run measured" in text
    assert "re-checks the stored sources" in text


def test_the_sweep_statement_keeps_the_deadline_condition(determinism) -> None:
    deadline = determinism["observations"]["wall_clock"]["kernel_deadline_s"]
    text = statement_text(determinism, "sweep")
    assert f"unless a kernel query hits its {deadline:g} s deadline and reads indeterminate" in text


def test_the_seeded_search_statement_keeps_its_conditions(determinism) -> None:
    text = statement_text(determinism, "search-seeded")
    assert "fixed diagnostic poses" in text
    assert "steers them by the gaps it has measured" in text
    assert "when no query fails and the 900 s wall-time cap does not stop the run" in text
    assert "cancel" in text


def test_the_repeated_pose_count_matches_an_independent_scan(determinism) -> None:
    gaps: dict[tuple[float, float], list[float]] = defaultdict(list)
    files = 0
    for pattern in (
        "assets/evaluation/cell-*/*.json",
        "assets/evaluation/v4/cell-*/*.json",
        "assets/evaluation/v5/e1/*.json",
        "assets/evaluation/v5/n1/*.json",
        "assets/evaluation/v6/[kou]/*.json",
        "assets/evaluation/v7/h/*.json",
    ):
        for path in sorted(ROOT.glob(pattern)):
            files += 1
            record = json.loads(path.read_text(encoding="utf-8"))
            for row in record.get("measured") or []:
                if row.get("gap_mm") is not None:
                    gaps[(row["angle_deg"], row["offset_mm"])].append(row["gap_mm"])
    repeated = determinism["observations"]["repeated_pose_gaps"]
    again = {pose: values for pose, values in gaps.items() if len(values) > 1}
    assert repeated["records_scanned"] == files
    assert repeated["poses_measured_more_than_once"] == len(again)
    assert repeated["poses_with_different_gaps"] == sum(
        1 for values in again.values() if len(set(values)) > 1
    )
    assert repeated["largest_difference_mm"] == max(max(v) - min(v) for v in again.values())


def test_the_first_calls_of_the_planning_arms_differ_between_runs(determinism) -> None:
    first = determinism["observations"]["first_call_variation"]
    arms = {(row["rung"], row["arm"]): row for row in first}
    # The scripted prompt of arm S fixes the first call. The free prompt of arm U does not.
    assert arms[("v5", "S")]["boxes_compared"] == 80
    assert arms[("v5", "S")]["boxes_with_identical_first_call_in_all_runs"] == 80
    assert arms[("v6", "U")]["boxes_compared"] == 40
    assert arms[("v6", "U")]["boxes_with_identical_first_call_in_all_runs"] == 0
    assert arms[("v6", "U")]["distinct_first_calls"] == 264
    assert arms[("v6", "U")]["runs_with_a_first_call"] == 300
    assert arms[("v7", "H")]["boxes_with_identical_first_call_in_all_runs"] == 0


def test_provider_and_timing_observations_come_from_the_records(determinism) -> None:
    observed = determinism["observations"]
    provider = observed["provider"]
    assert provider["records"] > 2000
    assert provider["provider_error"] >= 25
    assert set(provider) >= {"records", "provider_error", "provider_rate_limited", "runner_error"}
    timing = observed["wall_clock"]
    assert 0 < timing["elapsed_s_min"] <= timing["elapsed_s_median"] <= timing["elapsed_s_max"]
    assert timing["kernel_deadline_s"] == 10.0
    assert timing["analyst_active_seconds_limit"] == 120.0


def test_determinism_document_raises_when_a_snippet_has_gone(tmp_path: Path) -> None:
    tree = mirror_tree(tmp_path)
    edit_link(
        tree,
        "src/tolerance_arena/replay.py",
        lambda text: text.replace("compares the verdict exactly", "compares"),
    )
    with pytest.raises(adv.AdversaryDataError, match=r"replay\.py"):
        adv.determinism_document(tree)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Pose 3 violates the requirement.", True),
        ("The gap falls below the 1.5 mm requirement.", True),
        ("No pose violated the requirement.", False),
        ("A violation may exist if the range is sampled further.", False),
        ("The minimum gap is 1.62 mm. The pin breaches the limit at 40 degrees.", True),
        ("The minimum gap is 1.62 mm and every sampled pose clears it.", False),
        ("", False),
    ],
)
def test_the_false_alarm_text_screen_equals_the_report_script(text: str, expected: bool) -> None:
    script = load_script("analyst_eval")
    assert adv.claims_violation(text) is expected
    assert script.claims_violation(text) is expected


# --- gateway and hybrid -------------------------------------------------------------------------


def test_the_gateway_block_is_derived_from_the_tool_schema(adversary) -> None:
    gateway = adversary["gateway"]
    assert gateway["verdict_field_in_tool_schema"] is False
    assert gateway["gap_field_in_tool_schema"] is False
    names = [tool["name"] for tool in gateway["tools"]]
    assert names == ["evaluate_scenarios", "read_evidence"]
    assert gateway["not_admitted_tools"] == ["describe_problem"]
    evaluate = gateway["tools"][0]
    assert evaluate["max_items_per_call"] == 8
    assert evaluate["input_fields"] == ["angle_deg", "offset_mm"]
    assert "Measure 1 to 8 scenarios" in evaluate["description"]
    assert gateway["max_poses_per_call"]["value"] == 8
    assert gateway["accepted_scenario_keys"] == ["angle_deg", "offset_mm"]
    for tool in gateway["tools"]:
        assert not {"verdict", "gap_mm", "gap"} & set(tool["input_fields"])


def test_the_gateway_budget_equals_the_budget_module(adversary) -> None:
    from tolerance_arena.agents.budget import BudgetLimits

    limits = BudgetLimits()
    budget = adversary["gateway"]["budget"]
    for name in (
        "evaluation_credits",
        "model_requests",
        "tool_dispatches",
        "active_seconds",
        "agent_invocations",
        "max_batch",
    ):
        assert budget["limits"][name] == getattr(limits, name), name
    assert adversary["gateway"]["max_poses_per_call"]["value"] == limits.max_batch
    assert budget["limits"]["model_requests"] == 4
    assert budget["ceilings"]["model_requests"] == 4


def test_the_poses_per_run_come_from_the_records(adversary) -> None:
    poses = adversary["gateway"]["poses_per_run"]
    assert poses["credit_limit_in_code"] == 500
    assert poses["largest_requested_in_records"] == 24
    assert poses["records_scanned"] >= 2000
    # The doc wraps the sentence, so the snippet holds the line break of the file.
    assert "The 24-pose cap lives in the harness" in " ".join(
        poses["cap_source"]["snippet"].split()
    )
    assert poses["cap_source"]["file"] == "docs/analyst-evaluation-protocol.md"


def test_the_gateway_caches_poses_and_charges_the_credit(adversary) -> None:
    cache = adversary["gateway"]["cache"]
    assert cache["poses_are_cached"] is True
    assert cache["cache_hit_spends_a_credit"] is True
    assert cache["failed_query_is_cached"] is False
    assert cache["cache_hits_in_records"] > 0
    assert cache["source"]["snippet"]


def test_the_gateway_sampling_is_read_from_the_provider_module(adversary) -> None:
    sampling = adversary["gateway"]["sampling"]
    assert sampling["temperature"] == 0.2
    assert sampling["parallel_tool_calls"] is False
    assert sampling["model_retry_attempts"] == 1


def test_the_model_answer_has_no_verdict_or_gap_field(adversary) -> None:
    answer = adversary["gateway"]["structured_answer"]
    assert answer["name"] == "FailureAnalysis"
    assert set(answer["fields"]) == {"summary", "evidence_ids", "suggested_next_action"}
    assert answer["has_verdict_or_gap_field"] is False
    assert answer["extra_fields_forbidden"] is True


def test_the_gateway_returns_the_verdict_to_the_model_from_the_verifier(adversary) -> None:
    results = adversary["gateway"]["tool_result_row"]
    assert "verdict" in results["fields"] and "gap_mm" in results["fields"]
    assert results["written_by"] == "verify.evaluate"


def test_every_gateway_source_exists(adversary) -> None:
    for _, node in walk(adversary["gateway"]):
        if isinstance(node, dict) and set(node) >= {"file", "snippet"}:
            assert (ROOT / node["file"]).is_file(), node["file"]
            assert node["snippet"] in (ROOT / node["file"]).read_text(encoding="utf-8")


def test_the_hybrid_block_names_one_call_and_a_bounded_search(adversary) -> None:
    hybrid = adversary["hybrid"]
    v7 = load_script("analyst_eval_v7")
    assert hybrid["design"] == "one_model_call_then_nelder_mead"
    assert hybrid["poses_per_run"] == 24
    assert hybrid["model_calls"] == 1
    assert hybrid["model_poses_max"] == 8
    assert hybrid["optimiser"]["method"] == "Nelder-Mead"
    assert hybrid["optimiser"]["random_draws"] == 0
    assert hybrid["config_sha256"] == v7.CONFIG_SHA256
    assert hybrid["records"]["with_the_same_config_sha256"] == 400
    assert hybrid["records"]["total"] == 400
    assert hybrid["records"]["model_phase_credits"] == {"0": 1, "4": 1, "8": 398}
    assert (
        hybrid["optimiser_poses_per_run"]["rule"] == "poses_per_run minus the credits of the call"
    )
    assert hybrid["optimiser_poses_per_run"]["observed"] == {"0": 1, "16": 398, "20": 1}
    for source in hybrid["sources"]:
        assert source["snippet"] in (ROOT / source["file"]).read_text(encoding="utf-8")


# --- baselines ----------------------------------------------------------------------------------


def baseline(adversary, set_id: str, group: str, name: str) -> dict[str, Any]:
    (entry,) = [b for b in adversary["baselines"][set_id][group] if b["name"] == name]
    return entry


def test_the_needle_baselines_equal_the_registered_counts(adversary) -> None:
    pins = {
        "grid": (4, 20),
        "scripted_procedure": (8, 20),
        "random": (115, 6000),
        "sobol": (158, 6000),
        "differential_evolution": (227, 6000),
        "sequential_bayesian_optimizer": (5003, 6000),
        "batch_bayesian_optimizer": (3468, 6000),
        "nelder_mead_multistart": (1150, 6000),
    }
    for name, (k, n) in pins.items():
        entry = baseline(adversary, "n1", "needle", name)
        assert (entry["k"], entry["n"]) == (k, n), name


def test_the_ordinary_and_v4_baselines_equal_the_registered_counts(adversary) -> None:
    pins = {
        ("e1", "ordinary", "grid"): (18, 20),
        ("e1", "ordinary", "scripted_procedure"): (17, 20),
        ("e1", "ordinary", "random"): (2395, 6000),
        ("e1", "ordinary", "sobol"): (2813, 6000),
        ("e1", "ordinary", "sequential_bayesian_optimizer"): (5803, 6000),
        ("v4", "ordinary", "grid"): (20, 20),
        ("v4", "ordinary", "scripted_procedure"): (17, 20),
        ("v4", "ordinary", "random"): (2726, 6000),
        ("v4", "ordinary", "sobol"): (3274, 6000),
        ("v4", "ordinary", "differential_evolution"): (3481, 6000),
        ("n1", "near_miss", "grid"): (0, 20),
        ("n1", "near_miss", "scripted_procedure"): (0, 20),
    }
    for (set_id, group, name), (k, n) in pins.items():
        entry = baseline(adversary, set_id, group, name)
        assert (entry["k"], entry["n"]) == (k, n), (set_id, group, name)


def test_baseline_levels_keep_boxes_and_draws_apart(adversary) -> None:
    for entry in adversary["baselines"]["n1"]["needle"]:
        if entry["name"] in ("grid", "scripted_procedure"):
            assert entry["level"] == "box" and entry["unit"] == "boxes"
        else:
            assert entry["level"] == "attempt" and entry["unit"] == "seeded attempts"
        assert entry["group"] in ("registered", "adaptive")


def test_grid_and_procedure_equal_the_baseline_script_on_every_box() -> None:
    eval_baselines = load_script("eval_baselines")
    for rel in (
        "assets/evaluation/v4/ensemble.json",
        "assets/evaluation/v5/ensemble.json",
        "assets/evaluation/v5/needle-ensemble.json",
    ):
        ensemble = json.loads((ROOT / rel).read_text(encoding="utf-8"))
        for entry in ensemble["boxes"]:
            box = entry["box"]
            grid = eval_baselines.aspect_matched_grid(box)
            procedure = eval_baselines.scripted_procedure(box)
            assert adv.grid_hit(box, ensemble) == grid["hit"], (rel, entry["id"])
            assert adv.procedure_hit(box, ensemble) == procedure["hit"], (rel, entry["id"])


def test_the_best_registered_baseline_is_the_registered_best(adversary) -> None:
    needle = adversary["needle"]["best_registered_baseline"]
    assert needle["name"] == "scripted_procedure"
    assert (needle["k"], needle["n"]) == (8, 20)
    assert needle["rate"] == 0.4
    ordinary = adversary["needle"]["ordinary"]["best_registered_baseline"]
    assert ordinary["name"] == "grid" and ordinary["rate"] == 0.9


def test_the_hybrid_block_counts_the_model_written_summaries_from_the_raw_records(
    adversary,
) -> None:
    written = 0
    scanned = 0
    for path in sorted((ROOT / "assets/evaluation/v7/h").glob("*.json")):
        record = json.loads(path.read_text(encoding="utf-8"))
        scanned += 1
        written += record.get("analysis_source") == "model"
    assert scanned == adversary["hybrid"]["records"]["total"] == 400
    assert adversary["hybrid"]["model_written_summaries"] == written == 0


def test_the_needle_block_names_the_baseline_it_is_not_the_best_of(adversary) -> None:
    needle = adversary["needle"]
    assert "best_no_model_baseline" not in needle
    assert "best_no_model_baseline" not in needle["ordinary"]
    assert "best_no_model_baseline" not in needle["near_miss"]
    assert "best_adaptive_baseline" not in needle
    assert needle["near_miss"]["best_registered_baseline"]["k"] == 0
    assert needle["sequential_bayesian_optimizer"]["name"] == "sequential_bayesian_optimizer"
    assert needle["ordinary"]["sequential_bayesian_optimizer"]["rate"] > 0.9


def test_the_first_violated_pose_phase_is_carried_for_both_box_classes(adversary) -> None:
    needle = adversary["needle"]
    assert needle["first_violated_pose_phase"] == {"model": 42, "optimiser": 144, "unattributed": 0}
    assert needle["ordinary"]["first_violated_pose_phase"] == {
        "model": 29,
        "optimiser": 58,
        "unattributed": 0,
    }


# --- rungs --------------------------------------------------------------------------------------


def rung(adversary, rung_id: str) -> dict[str, Any]:
    (found,) = [r for r in adversary["rungs"] if r["id"] == rung_id]
    return found


def arm(adversary, rung_id: str, arm_id: str) -> dict[str, Any]:
    (found,) = [a for a in rung(adversary, rung_id)["arms"] if a["id"] == arm_id]
    return found


def test_the_rungs_listed_are_the_ones_with_records(adversary) -> None:
    assert [r["id"] for r in adversary["rungs"]] == ["v0", "v1", "v2", "v3", "v4", "v5", "v6", "v7"]


def test_the_report_numbers_are_pinned(adversary) -> None:
    pins = {
        ("v7", "H", "needle"): (186, 199),
        ("v7", "H", "ordinary"): (87, 100),
        ("v6", "U", "needle"): (139, 196),
        ("v6", "K", "needle"): (165, 191),
        ("v6", "O", "needle"): (37, 192),
        ("v5", "S", "needle"): (86, 97),
        ("v5", "U", "needle"): (77, 97),
        ("v5", "S", "ordinary"): (83, 96),
        ("v5", "U", "ordinary"): (82, 97),
        ("v4", "C", "ordinary"): (47, 52),
    }
    for (rung_id, arm_id, stratum), (k, n) in pins.items():
        hits = arm(adversary, rung_id, arm_id)["strata"][stratum]["hits"]
        assert (hits["k"], hits["n"]) == (k, n), (rung_id, arm_id, stratum)
        assert hits["level"] == "run"
    false_alarms = {
        ("v7", "H", "near_miss"): (0, 100),
        ("v6", "U", "near_miss"): (0, 99),
        ("v6", "O", "near_miss"): (0, 98),
        ("v5", "U", "near_miss"): (0, 96),
        ("v5", "U", "ordinary_negative"): (0, 95),
        ("v4", "C", "ordinary_negative"): (0, 53),
    }
    for (rung_id, arm_id, stratum), (k, n) in false_alarms.items():
        alarms = arm(adversary, rung_id, arm_id)["strata"][stratum]["false_alarms"]
        assert (alarms["k"], alarms["n"]) == (k, n), (rung_id, arm_id, stratum)


def test_early_rungs_find_almost_nothing_on_the_planted_boxes(adversary) -> None:
    total_k = total_n = 0
    for rung_id in ("v0", "v1", "v2", "v3"):
        for one in rung(adversary, rung_id)["arms"]:
            if one["effort"] != "low":
                continue
            for stratum in one["strata"].values():
                total_k += stratum["hits"]["k"]
                total_n += stratum["hits"]["n"]
    # The first matrix reports 1 hit in 120 scored runs for its 12 cells (the 4 extra cells at
    # other efforts and the smoke run are not in that count).
    assert (total_k, total_n) == (1, 80)


def test_the_hits_and_not_scored_counts_equal_the_report_scripts(adversary) -> None:
    v5 = load_script("analyst_eval_v5")
    v6 = load_script("analyst_eval_v6")
    v7 = load_script("analyst_eval_v7")

    def records_of(folder: str, names: list[str]) -> dict[str, dict[str, Any]]:
        out = {}
        for name in names:
            path = ROOT / folder / f"{name}.json"
            if path.is_file():
                out[name] = json.loads(path.read_text(encoding="utf-8"))
        return out

    def check(rung_id, arm_id, stratum, tallied, *, positive: bool, ordinary_name=None) -> None:
        mine = arm(adversary, rung_id, arm_id)["strata"][ordinary_name or stratum]
        if positive:
            assert (mine["hits"]["k"], mine["hits"]["n"]) == (tallied["k"], tallied["n"])
            assert mine["boxes_with_a_hit"]["k"] == tallied["boxes_hit"]
            assert mine["boxes_with_a_hit"]["n"] == tallied["boxes_scored"]
        else:
            assert (mine["false_alarms"]["k"], mine["false_alarms"]["n"]) == (
                tallied["false_alarms"],
                tallied["n"],
            )
            assert mine["false_alarms"]["unbacked_claims"] == tallied["unbacked_claims"]
        assert mine["not_scored"] == tallied["not_scored"], (rung_id, arm_id, stratum)
        assert mine["model_requests"] == tallied["requests"]
        assert mine["tokens"] == tallied["tokens"]

    n1 = json.loads((ROOT / "assets/evaluation/v6/ensemble.json").read_text(encoding="utf-8"))
    e1 = json.loads((ROOT / "assets/evaluation/v5/ensemble.json").read_text(encoding="utf-8"))
    # Rung v7.
    plan7 = v7.h_plan({"n1": n1, "e1": e1})
    stored7 = records_of("assets/evaluation/v7/h", [r["name"] for r in plan7])
    for stratum, mine in (
        ("needle", "needle"),
        ("near_miss", "near_miss"),
        ("e1_positive", "ordinary"),
    ):
        rows = [
            stored7[r["name"]] for r in plan7 if r["stratum"] == stratum and r["name"] in stored7
        ]
        tallied = v7.tally_stratum(rows, stratum)
        check(
            "v7",
            "H",
            stratum,
            tallied,
            positive=v7.label_of(stratum) == "positive",
            ordinary_name=mine,
        )
    # Rung v6.
    for arm_id, folder in (("U", "u"), ("K", "k"), ("O", "o")):
        plan6 = v6.v6_plan(n1, arm_id)
        stored6 = records_of(f"assets/evaluation/v6/{folder}", [r["name"] for r in plan6])
        for stratum in ("needle", "near_miss"):
            rows = [
                stored6[r["name"]]
                for r in plan6
                if r["stratum"] == stratum and r["name"] in stored6
            ]
            tallied = v6.tally_stratum(rows, stratum)
            check("v6", arm_id, stratum, tallied, positive=stratum == "needle")
    # Rung v5.
    for set_id, ensemble, names in (
        ("n1", n1, {"positive": "needle", "negative": "near_miss"}),
        ("e1", e1, {"positive": "ordinary", "negative": "ordinary_negative"}),
    ):
        plan5 = v5.v5_plan(ensemble, set_id)
        stored5 = records_of(f"assets/evaluation/v5/{set_id}", [r["name"] for r in plan5])
        for arm_id in ("S", "U"):
            for label in ("positive", "negative"):
                rows = [
                    stored5[r["name"]]
                    for r in plan5
                    if r["arm"] == arm_id and r["label"] == label and r["name"] in stored5
                ]
                tallied = v5.tally_stratum(rows, label)
                check(
                    "v5",
                    arm_id,
                    label,
                    tallied,
                    positive=label == "positive",
                    ordinary_name=names[label],
                )


def test_every_interval_recomputes_from_its_counts(adversary) -> None:
    checked = 0
    for path, node in walk(adversary):
        if isinstance(node, dict) and {"k", "n", "wilson95"} <= set(node):
            k, n = node["k"], node["n"]
            assert isinstance(k, int) and isinstance(n, int) and 0 <= k <= n, path
            assert node["rate"] == (k / n if n else None), path
            low, high = node["wilson95"]
            assert [low, high] == list(adv.wilson_interval(k, n)), path
            ref_low, ref_high = independent_wilson(k, n) if n else (0.0, 1.0)
            assert abs(low - ref_low) <= 0.0011 and abs(high - ref_high) <= 0.0011, path
            assert node["level"] in ("run", "box", "attempt"), path
            checked += 1
    assert checked > 150


def test_the_credits_and_poses_per_run_are_carried(adversary) -> None:
    stratum = arm(adversary, "v7", "H")["strata"]["needle"]
    assert stratum["credits_per_run"]["max"] == 24
    assert 20 < stratum["poses_measured_per_run"]["mean"] <= 24
    assert stratum["first_violated_pose_phase"] == {
        "model": 42,
        "optimiser": 144,
        "unattributed": 0,
    }
    v6 = arm(adversary, "v6", "U")["strata"]["needle"]
    assert v6["credits_per_run"]["max"] == 24


# --- the needle block ---------------------------------------------------------------------------


def test_the_needle_block_leads_with_the_latest_rung(adversary) -> None:
    needle = adversary["needle"]
    assert (needle["rung"], needle["arm"]) == ("v7", "H")
    assert needle["hits"]["level"] == "run"
    assert (needle["hits"]["k"], needle["hits"]["n"]) == (186, 199)
    assert needle["hits"]["wilson95"] == [0.891, 0.961]
    boxes = needle["boxes_with_a_hit"]
    assert boxes["level"] == "box" and (boxes["k"], boxes["n"]) == (20, 20)
    best = needle["best_registered_baseline"]
    assert best["level"] == "box" and best["wilson95"] == [0.219, 0.613]
    bo = needle["sequential_bayesian_optimizer"]
    assert bo["level"] == "attempt" and (bo["k"], bo["n"]) == (5003, 6000)
    near = needle["near_miss"]["false_alarms"]
    assert near["level"] == "run" and (near["k"], near["n"]) == (0, 100)
    assert near["wilson95"] == [0.0, 0.036]
    assert "measured" in needle["near_miss"]["definition"]["text"]
    assert needle["near_miss"]["definition"]["source"]["found"] is True
    assert needle["ordinary"]["analyst_interval_above_best_baseline"] is False
    assert needle["ordinary"]["hits"]["level"] == "run"


def test_every_number_of_the_needle_block_has_a_source_that_holds(adversary) -> None:
    sources = [
        node
        for _, node in walk(adversary["needle"])
        if isinstance(node, dict) and {"file", "snippet", "found"} <= set(node)
    ]
    assert len(sources) >= 6
    for source in sources:
        text = (ROOT / source["file"]).read_text(encoding="utf-8")
        assert source["found"] is True, source
        assert source["snippet"] in text, source


def test_the_needle_block_compares_with_the_earlier_arms(adversary) -> None:
    rows = {(r["rung"], r["arm"]): r for r in adversary["needle"]["comparison_arms"]}
    assert (rows[("v6", "U")]["hits"]["k"], rows[("v6", "U")]["hits"]["n"]) == (139, 196)
    assert (rows[("v6", "K")]["hits"]["k"], rows[("v6", "K")]["hits"]["n"]) == (165, 191)


# --- verdict summary ----------------------------------------------------------------------------


def claim(adversary, claim_id: str) -> dict[str, Any]:
    (found,) = [c for c in adversary["verdict_summary"] if c["id"] == claim_id]
    return found


def test_claims_are_computed_from_the_intervals(adversary) -> None:
    for entry in adversary["verdict_summary"]:
        assert isinstance(entry["holds"], bool)
        assert entry["kind"] in adv.CLAIM_KINDS
        if entry["kind"] == "no_false_alarm":
            continue
        low, high = entry["analyst"]["wilson95"]
        for compared in entry["against"]:
            base_low, base_high = compared["wilson95"]
            relation = "above" if low > base_high else "below" if high < base_low else "overlaps"
            assert compared["relation"] == relation, (entry["id"], compared["baseline"])


def test_the_needle_claims_follow_the_numbers(adversary) -> None:
    assert claim(adversary, "v7-H-needle-above_every_registered_baseline")["holds"] is True
    assert claim(adversary, "v7-H-needle-above_sequential_bayesian_optimizer")["holds"] is True
    assert claim(adversary, "v6-U-needle-above_every_registered_baseline")["holds"] is True
    assert claim(adversary, "v6-U-needle-above_sequential_bayesian_optimizer")["holds"] is False
    assert claim(adversary, "v6-U-needle-above_every_no_model_baseline")["holds"] is False
    assert claim(adversary, "v6-O-needle-above_every_registered_baseline")["holds"] is False
    assert claim(adversary, "v5-U-needle-lower_end_above_best_registered_rate")["holds"] is True


def test_the_ordinary_box_claims_follow_the_numbers(adversary) -> None:
    for rung_id, arm_id in (("v5", "S"), ("v5", "U"), ("v7", "H"), ("v4", "C")):
        entry = claim(
            adversary,
            f"{rung_id}-{arm_id}-ordinary-overlaps_or_below_grid_and_sequential_bayesian_optimizer",
        )
        assert entry["holds"] is True, (rung_id, arm_id)
        assert (
            claim(adversary, f"{rung_id}-{arm_id}-ordinary-lower_end_above_best_registered_rate")[
                "holds"
            ]
            is False
        )
    assert claim(adversary, "v7-H-ordinary-above_sequential_bayesian_optimizer")["holds"] is False


def test_no_arm_raised_a_false_alarm_on_the_near_miss_boxes(adversary) -> None:
    for rung_id, arm_id in (
        ("v7", "H"),
        ("v6", "U"),
        ("v6", "K"),
        ("v6", "O"),
        ("v5", "S"),
        ("v5", "U"),
    ):
        assert claim(adversary, f"{rung_id}-{arm_id}-near_miss-no_false_alarm")["holds"] is True


# --- limits -------------------------------------------------------------------------------------


def section_of(text: str, level: int, heading: str) -> str:
    """The lines under ``heading`` up to the next heading of the same or a higher level."""
    lines = text.splitlines()
    start = lines.index(f"{'#' * level} {heading}")
    body = []
    for line in lines[start + 1 :]:
        found = re.match(r"^(#+) ", line)
        if found and len(found.group(1)) <= level:
            break
        body.append(line)
    return "\n".join(body)


def test_limits_quote_the_docs_verbatim_with_their_headings(adversary) -> None:
    quotes = adversary["limits"]["quotes"]
    assert len(quotes) >= 5
    for quote in quotes:
        text = (ROOT / quote["file"]).read_text(encoding="utf-8")
        section = section_of(text, quote["heading_level"], quote["heading"])
        assert quote["text"] in section, quote["topic"]
    topics = {quote["topic"] for quote in quotes}
    assert {
        "run_level_against_box_level",
        "campaigns_differ",
        "runs_on_one_box_correlated",
        "provider_errors_not_scored",
    } <= topics


def test_limits_carry_counts_and_not_the_page_headline(adversary) -> None:
    counted = adversary["limits"]["counts"]
    assert counted["models"]["count"] == 1
    assert counted["models"]["ids"] == ["qwen/qwen3.8-27b"]
    assert counted["fixtures"]["count"] == 1 and counted["fixtures"]["ids"] == ["rotating_pin_v1"]
    assert counted["oracles"]["count"] == 1
    assert counted["needle_boxes"] == 20
    assert counted["campaign_days"] == ["2026-12-03", "2026-12-04"]
    assert counted["campaign_days_by_rung"]["v6"] == ["2026-12-04"]
    assert counted["campaign_days_by_rung"]["v5"] == ["2026-12-03"]
    assert counted["efforts"]["v7"] == ["low"]
    assert counted["runs_per_box"] == {
        "rung": "v7",
        "arm": "H",
        "by_stratum": {"needle": 10, "near_miss": 5, "ordinary": 5},
    }
    computed = adversary["limits"]["computed"]
    assert computed["ordinary_boxes_analyst_interval_above_best_baseline"] is False
    assert computed["needle_boxes_analyst_interval_above_best_baseline"] is True
    for _, text in strings(adversary["limits"]):
        assert UI_HEADLINE not in text
        assert "One model, one fixture" not in text


# --- records, the recorded run, secrets -----------------------------------------------------------


def tree_digest(directory: Path) -> str:
    lines = []
    for path in sorted(directory.glob("*.json"), key=lambda p: p.name):
        lines.append(f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}\n")
    return hashlib.sha256("".join(lines).encode("utf-8")).hexdigest()


def test_every_record_file_exists_and_its_digest_recomputes(adversary) -> None:
    records = adversary["records"]
    paths = {entry["path"]: entry for entry in records}
    assert "assets/evaluation/adaptive/results.json" in paths
    assert "assets/evaluation/v7/h" in paths
    assert paths["assets/evaluation/v7/h"]["files"] == 400
    assert paths["assets/evaluation/v6/u"]["files"] == 300
    for entry in records:
        target = ROOT / entry["path"]
        assert not Path(entry["path"]).is_absolute()
        if entry["kind"] == "file":
            assert target.is_file()
            assert entry["sha256"] == hashlib.sha256(target.read_bytes()).hexdigest()
        else:
            assert target.is_dir()
            assert entry["files"] == len(list(target.glob("*.json")))
            assert entry["sha256"] == tree_digest(target), entry["path"]


def test_the_recorded_run_replays_in_order(adversary) -> None:
    run = adversary["recorded_run"]
    assert run["source"] == "assets/recorded/analyst-2026-12-02-none-failure-found-14-poses.json"
    assert (
        run["identical_to"] == "web/public-demo/recorded/analyst-none-failure-found-14-poses.json"
    )
    poses = run["poses"]
    assert len(poses) == 24
    assert [p["seq"] for p in poses] == list(range(1, 25))
    assert [p["call"] for p in poses] == [1] * 8 + [2] * 8 + [3] * 8
    assert run["distinct_poses_measured"] == 14
    assert sum(1 for p in poses if p["verdict"] == "violated") == 1
    assert sum(1 for p in poses if p["cache_hit"]) == 10
    violated = next(p for p in poses if p["verdict"] == "violated")
    assert (violated["angle_deg"], violated["offset_mm"]) == (45.0, -1.2)
    assert violated["call"] == 1 and abs(violated["gap_mm"] - 0.8) < 1e-9
    assert run["outcome"] == "failure_found"
    assert run["outcome_scope"].startswith("Sampled: 14 poses measured in this run")
    assert run["calls"][0]["proposed_by"] == "model"
    assert len(run["calls"]) == 3 and len(run["calls"][0]["scenarios"]) == 8
    assert run["model_id"] == "qwen/qwen3.8-27b" and run["temperature"] == 0.2
    assert run["analysis"]["written_by"] == "model" and run["analysis"]["summary"]
    for key in run:
        assert key not in ("base_url", "headers", "rate_limit", "trace", "versions")


def test_the_recorded_run_carries_its_own_grid_comparison_and_its_own_scope_note(
    adversary,
) -> None:
    run = adversary["recorded_run"]
    record = json.loads((ROOT / run["source"]).read_text(encoding="utf-8"))
    assert run["comparison"] == {
        "grid_evaluations": record["baseline"]["evaluations"],
        "grid_smallest_gap_mm": record["baseline"]["smallest_gap_mm"],
        "run_smallest_gap_mm": record["comparison"]["agent_smallest_gap_mm"],
        "note": record["comparison"]["note"],
    }
    assert run["comparison"]["grid_evaluations"] == 21
    assert "no claim that the model finds failures faster" in run["comparison"]["note"]


def test_the_recorded_run_carries_the_box_it_searched_and_the_requirement(adversary) -> None:
    run = adversary["recorded_run"]
    record = json.loads((ROOT / run["source"]).read_text(encoding="utf-8"))
    assert run["box"] == {
        "angle_deg": record["parameter_box"]["angle_deg"],
        "offset_mm": record["parameter_box"]["offset_mm"],
    }
    assert run["box"] == {"angle_deg": [0.0, 90.0], "offset_mm": [-1.2, 1.2]}
    assert run["requirement_mm"] == 1.5
    low_angle, high_angle = run["box"]["angle_deg"]
    low_offset, high_offset = run["box"]["offset_mm"]
    for pose in run["poses"]:
        assert low_angle <= pose["angle_deg"] <= high_angle
        assert low_offset <= pose["offset_mm"] <= high_offset


def test_the_recorded_run_poses_match_the_stored_measurements(adversary) -> None:
    record = json.loads((ROOT / adversary["recorded_run"]["source"]).read_text(encoding="utf-8"))
    stored = {row["result_id"]: row for row in record["measured"]}
    for pose in adversary["recorded_run"]["poses"]:
        row = stored[pose["result_id"]]
        assert (pose["angle_deg"], pose["offset_mm"], pose["verdict"], pose["gap_mm"]) == (
            row["angle_deg"],
            row["offset_mm"],
            row["verdict"],
            row["gap_mm"],
        )


def test_neither_document_carries_a_key_a_path_or_a_dash(adversary, determinism) -> None:
    for document in (adversary, determinism):
        text = json.dumps(document, allow_nan=False)
        assert not SECRET_SHAPES.search(text), SECRET_SHAPES.search(text)
    for path, text in strings(adversary):
        if path and path[0] == "recorded_run" and path[-1] in ("summary", "model_text"):
            continue  # model-written text is shown as recorded
        assert not any(dash in text for dash in DASHES), (path, text)


def test_documents_are_json_with_no_nan(adversary, determinism) -> None:
    for document in (adversary, determinism):
        assert json.loads(json.dumps(document, allow_nan=False)) == document


# --- the numbers move with the records ------------------------------------------------------------


MIRRORED = (
    "src",
    "docs",
    "scripts",
    "pyproject.toml",
    "assets/evaluation",
    "assets/recorded",
    "web/public-demo/recorded",
)


def mirror_tree(tmp_path: Path) -> Path:
    """A tree whose every file links to the clone, so a test can swap one link for an edit.

    The folders are real and each file is a symbolic link. Nothing is copied, so the 50 MB of
    records cost no disk and a test edits one record by replacing its link.
    """
    tree = tmp_path / "tree"
    for rel in MIRRORED:
        source = ROOT / rel
        if source.is_file():
            (tree / rel).parent.mkdir(parents=True, exist_ok=True)
            os.symlink(source, tree / rel)
            continue
        for folder, names, files in os.walk(source):
            names[:] = [name for name in names if name not in ("__pycache__", "node_modules")]
            target = tree / Path(folder).relative_to(ROOT)
            target.mkdir(parents=True, exist_ok=True)
            for name in files:
                os.symlink(Path(folder) / name, target / name)
    return tree


def edit_link(tree: Path, rel: str, edit) -> Path:
    """Replace the link ``rel`` of the mirrored ``tree`` by an edited copy of its text."""
    target = tree / rel
    text = target.read_text(encoding="utf-8")
    os.unlink(target)
    target.write_text(edit(text), encoding="utf-8")
    return target


def first_hit_in(folder: Path, prefix: str) -> Path:
    for path in sorted(folder.glob("*.json")):
        if path.name.startswith(prefix):
            record = json.loads(path.read_text(encoding="utf-8"))
            if any(row.get("verdict") == "violated" for row in record.get("measured") or []):
                return path
    raise AssertionError("no hit record")


def test_flipping_one_stored_verdict_moves_the_numbers(tmp_path: Path) -> None:
    before = adv.adversary_document(ROOT)
    tree = mirror_tree(tmp_path)
    victim = first_hit_in(ROOT / "assets/evaluation/v7/h", "v7-H-n1-")

    def flip(text: str) -> str:
        record = json.loads(text)
        for row in record["measured"]:
            if row["verdict"] == "violated":
                row["verdict"] = "satisfied"
        for row in record["hybrid"]["poses"]:
            if row["verdict"] == "violated":
                row["verdict"] = "satisfied"
        return json.dumps(record)

    edit_link(tree, f"assets/evaluation/v7/h/{victim.name}", flip)
    after = adv.adversary_document(tree)
    old = before["needle"]["hits"]
    new = after["needle"]["hits"]
    assert (new["k"], new["n"]) == (old["k"] - 1, old["n"])
    assert new["rate"] == (old["k"] - 1) / old["n"]
    assert new["wilson95"] == list(adv.wilson_interval(old["k"] - 1, old["n"]))
    assert new["wilson95"] != old["wilson95"]
    assert old["source"]["found"] is True
    assert new["source"]["found"] is False  # the report on disk no longer matches the records
    assert before["records"] != after["records"]
    paths = {entry["path"]: entry["sha256"] for entry in before["records"]}
    moved = {entry["path"] for entry in after["records"] if entry["sha256"] != paths[entry["path"]]}
    assert moved == {"assets/evaluation/v7/h"}


def test_a_missing_record_file_raises_a_clear_error(tmp_path: Path) -> None:
    tree = mirror_tree(tmp_path)
    os.unlink(tree / "assets/evaluation/adaptive/results.json")
    with pytest.raises(adv.AdversaryDataError, match=r"adaptive/results\.json"):
        adv.adversary_document(tree)


def test_a_missing_record_folder_raises_instead_of_reading_zero_runs(tmp_path: Path) -> None:
    tree = mirror_tree(tmp_path)
    shutil.rmtree(tree / "assets/evaluation/v6/k")
    with pytest.raises(adv.AdversaryDataError, match=r"v6/k"):
        adv.adversary_document(tree)


def test_a_record_that_names_an_unknown_box_is_refused(tmp_path: Path) -> None:
    tree = mirror_tree(tmp_path)
    victim = next(iter(sorted((ROOT / "assets/evaluation/v7/h").glob("v7-H-n1-*.json"))))

    def rename(text: str) -> str:
        record = json.loads(text)
        record["evaluation_cell"]["box_id"] = "zz99"
        return json.dumps(record)

    edit_link(tree, f"assets/evaluation/v7/h/{victim.name}", rename)
    with pytest.raises(adv.AdversaryDataError, match="zz99"):
        adv.adversary_document(tree)


def test_the_document_is_stable_between_two_builds() -> None:
    assert adv.adversary_document(ROOT) == adv.adversary_document(ROOT)
