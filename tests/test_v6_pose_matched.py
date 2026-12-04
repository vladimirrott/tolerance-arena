# SPDX-License-Identifier: EUPL-1.2
"""The pose-matched page of rung v6 (scripts/make_v6_pose_matched_report.py).

The page re-reads the stored records of the three arms at equal pose counts. These tests pin its
prefix logic with hand-made records, pin its counts to a recomputation that takes the order of the
poses from the tool calls the model wrote (the generator takes it from the tool results), pin the
baseline counts at 24 poses to the committed reports, and pin the committed page to a regeneration
from the stored records. No provider call, no socket and no kernel are involved.
"""

from __future__ import annotations

import ast
import functools
import importlib.util
import json
import os
import re
import socket
import statistics
import subprocess
import sys
from pathlib import Path

import pytest
from scipy.stats import qmc

from tolerance_arena.agents.gateway import parse_offset_text, result_id
from tolerance_arena.verify import validate_scenario

ROOT = Path(__file__).resolve().parents[1]


def load_module(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MOD = load_module("make_v6_pose_matched_report")
V6 = load_module("analyst_eval_v6")
V5 = load_module("analyst_eval_v5")
EV = V6.EV
BASE = load_module("eval_baselines")
AD = load_module("eval_baselines_adaptive")

V6_DIR = ROOT / "assets" / "evaluation" / "v6"
V5_DIR = ROOT / "assets" / "evaluation" / "v5"
PAGE_PATH = ROOT / "docs" / "analyst-v6-pose-matched.md"
REPORT_PATH = ROOT / "docs" / "analyst-evaluation-v6.md"
ENSEMBLE = json.loads((V6_DIR / "ensemble.json").read_text(encoding="utf-8"))
NEEDLE_IDS = [box["id"] for box in ENSEMBLE["boxes"] if box["label"] == "positive"]
POSES = (8, 16, 24)
FORBIDDEN_WORDS = ("Claude", "Kiro", "Codex", "Anthropic")
FILLER_WORDS = (
    "just",
    "really",
    "basically",
    "actually",
    "simply",
    "very",
    "truly",
    "clearly",
    "obviously",
)
NOT_ADVERBS = frozenset({"family", "assembly", "apply", "reply", "supply"})


@pytest.fixture(autouse=True)
def fast_ensemble_loader(monkeypatch):
    """The oracle check of the ensemble loader takes seconds: one test below runs it."""

    def read(path):
        return json.loads(Path(path).read_text(encoding="utf-8"))

    monkeypatch.setattr(MOD.V6REPORT.GEN, "load", read)


# --- hand-made records ---------------------------------------------------------------------------


def rid(number: int) -> str:
    return f"res-{number:016x}"


def ordered_ids(count: int, start: int = 0) -> list[str]:
    """Ids whose sort order is the reverse of their request order, as the page must not trust."""
    return [rid(0xFFFF - start - index) for index in range(count)]


def calls_for(count: int, size: int = 8) -> list[list[str]]:
    ids = ordered_ids(count)
    return [ids[index : index + size] for index in range(0, count, size)]


def evaluation_text(ids, *, invalid: int = 0) -> str:
    rows = [{"index": i, "status": "evaluated", "result_id": value} for i, value in enumerate(ids)]
    rows += [
        {"index": len(ids) + j, "status": "invalid", "problem": "outside the declared box"}
        for j in range(invalid)
    ]
    return json.dumps({"results": rows, "budget": {}}, separators=(",", ":"))


def tool_result(text: str, status: str = "success") -> dict:
    return {"role": "user", "content": [{"kind": "tool_result", "status": status, "text": text}]}


def trace_of(calls) -> list[dict]:
    messages = [{"role": "user", "content": [{"kind": "text", "text": "Declared problem"}]}]
    for ids in calls:
        messages.append(
            {
                "role": "assistant",
                "content": [{"kind": "tool_use", "name": "evaluate_scenarios", "input": "{}"}],
            }
        )
        messages.append(tool_result(evaluation_text(ids)))
    return messages


def make_record(
    calls, violated=(), *, box="e01", arm="U", run=1, status="completed", requests=3
) -> dict:
    """A record whose trace lists ``calls`` and whose ``measured`` list is sorted by id.

    ``violated`` holds 1-based positions in the order requested.
    """
    flat: list[str] = []
    for ids in calls:
        for value in ids:
            if value not in flat:
                flat.append(value)
    hits = {flat[position - 1] for position in violated}
    measured = [
        {
            "result_id": value,
            "angle_deg": 1.0,
            "offset_mm": 0.0,
            "verdict": "violated" if value in hits else "satisfied",
            "gap_mm": 1.0 if value in hits else 2.0,
        }
        for value in sorted(flat)
    ]
    return {
        "status": status,
        "budget": {"model_requests": {"used": requests, "limit": 4}},
        "measured": measured,
        "trace": trace_of(calls),
        "evaluation_cell": {"arm": arm, "box_id": box, "run": run},
    }


# --- the order of the poses ----------------------------------------------------------------------


def test_the_order_follows_the_calls_and_not_the_sorted_measured_list():
    calls = [ordered_ids(3), ordered_ids(2, start=10)]
    record = make_record(calls)
    flat = calls[0] + calls[1]
    assert [row["result_id"] for row in record["measured"]] == sorted(flat)
    assert sorted(flat) == flat[::-1]
    assert MOD.pose_order(record) == flat


def test_a_repeated_pose_counts_once_at_its_first_place():
    first, second = ordered_ids(2), ordered_ids(2, start=1)
    assert MOD.pose_order(make_record([first, second])) == ordered_ids(3)


def test_an_invalid_row_an_evidence_result_and_a_failed_result_add_no_pose():
    ids = ordered_ids(3)
    record = make_record([ids])
    record["trace"][2] = tool_result(evaluation_text(ids, invalid=2))
    record["trace"].append(
        tool_result(json.dumps({"evidence": [{"id": ids[0], "status": "found"}]}))
    )
    record["trace"].append(tool_result(evaluation_text(ordered_ids(2, start=20)), status="error"))
    assert MOD.pose_order(record) == ids


def test_a_record_without_a_trace_is_refused():
    record = make_record([ordered_ids(3)])
    del record["trace"]
    with pytest.raises(ValueError, match="trace"):
        MOD.pose_order(record)
    record["trace"] = "none"
    with pytest.raises(ValueError, match="trace"):
        MOD.pose_order(record)


def test_a_trace_id_without_a_measured_row_is_refused():
    record = make_record([ordered_ids(3)])
    record["measured"].pop()
    with pytest.raises(ValueError, match="measured"):
        MOD.pose_order(record)


def test_a_measured_row_without_a_trace_id_is_refused():
    record = make_record([ordered_ids(3)])
    record["trace"] = record["trace"][:1]
    with pytest.raises(ValueError, match="measured"):
        MOD.pose_order(record)


def test_the_violated_flags_follow_the_request_order():
    record = make_record([ordered_ids(5)], violated=(2, 5))
    assert MOD.violated_in_order(record) == [False, True, False, False, True]


# --- the prefix logic ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "position,expected",
    [
        (1, (1, 1, 1)),
        (8, (1, 1, 1)),
        (9, (0, 1, 1)),
        (16, (0, 1, 1)),
        (17, (0, 0, 1)),
        (24, (0, 0, 1)),
        (None, (0, 0, 0)),
    ],
)
def test_a_run_counts_in_each_prefix_that_holds_its_first_violated_pose(position, expected):
    record = make_record(calls_for(24), (position,) if position else ())
    rows = MOD.arm_rows([record])
    assert tuple(rows[m]["k"] for m in POSES) == expected
    assert all(rows[m]["n"] == 1 for m in POSES)


def test_a_later_violated_pose_does_not_move_a_run_out_of_an_early_prefix():
    rows = MOD.arm_rows([make_record(calls_for(24), (3, 20))])
    assert tuple(rows[m]["k"] for m in POSES) == (1, 1, 1)


def test_the_violated_pose_is_found_by_request_order_and_not_by_sorted_order():
    record = make_record(calls_for(24), (20,))
    # sorted by id the pose asked for 20th sits 5th, inside the first 8 rows of ``measured``
    assert record["measured"][4]["verdict"] == "violated"
    assert tuple(MOD.arm_rows([record])[m]["k"] for m in POSES) == (0, 0, 1)


def test_a_short_run_counts_with_its_poses_and_is_listed_as_short():
    five = make_record([ordered_ids(5)], (5,), box="e01")
    eight = make_record(calls_for(8), (), box="e02", run=1)
    rows = MOD.arm_rows([five, eight])
    assert [rows[m]["short"] for m in POSES] == [1, 2, 2]
    assert [rows[m]["k"] for m in POSES] == [1, 1, 1]
    assert [rows[m]["n"] for m in POSES] == [2, 2, 2]


def test_a_run_of_exactly_the_prefix_length_is_not_short():
    rows = MOD.arm_rows([make_record(calls_for(16))])
    assert [rows[m]["short"] for m in POSES] == [0, 0, 1]


def test_boxes_with_a_hit_count_each_box_once():
    records = [
        make_record(calls_for(24), (2,), box="e01", run=1),
        make_record(calls_for(24), (2,), box="e01", run=2),
        make_record(calls_for(24), (), box="e01", run=3),
        make_record(calls_for(24), (12,), box="e02"),
        make_record(calls_for(24), (), box="e03"),
    ]
    rows = MOD.arm_rows(records)
    assert (rows[8]["boxes_hit"], rows[8]["boxes"]) == (1, 3)
    assert (rows[16]["boxes_hit"], rows[16]["boxes"]) == (2, 3)


def test_a_run_that_is_not_scored_enters_no_count_and_needs_no_trace():
    scored = make_record(calls_for(8), (1,))
    errored = {"status": "provider_error", "budget": {"model_requests": {"used": 1}}}
    silent = make_record(calls_for(8), (1,), requests=0)
    silent["status"] = "completed"
    rows = MOD.arm_rows([scored, errored, silent])
    assert rows[8]["n"] == 1 and rows[8]["k"] == 1


def test_an_empty_arm_has_zero_counts():
    rows = MOD.arm_rows([])
    assert rows[8] == {"k": 0, "n": 0, "short": 0, "boxes_hit": 0, "boxes": 0}


def test_the_first_call_supplies_the_first_batch_when_it_holds_that_many_poses():
    full = make_record(calls_for(24))
    small = make_record([ordered_ids(5), ordered_ids(5, start=5)])
    none = make_record([])
    assert MOD.first_call_poses(full) == 8
    assert MOD.first_call_poses(small) == 5
    assert MOD.first_call_poses(none) == 0
    assert MOD.first_call_count([full, small, none]) == 1


def test_a_first_call_with_a_repeat_inside_it_counts_its_distinct_poses():
    ids = ordered_ids(8)
    record = make_record([ids[:7] + ids[:1]])
    assert MOD.first_call_poses(record) == 7
    assert MOD.first_call_count([record]) == 0


def test_the_runs_beyond_the_first_batch_are_the_runs_with_more_than_eight_poses():
    records = [
        make_record(calls_for(8)),
        make_record(calls_for(9)),
        make_record(calls_for(24)),
        make_record([ordered_ids(3)]),
    ]
    assert MOD.beyond_first_batch(records) == 2


def test_the_most_poses_of_one_run_is_found_in_the_scored_runs():
    records = [make_record(calls_for(8)), make_record(calls_for(20)), make_record(calls_for(5))]
    assert MOD.most_poses(records) == 20
    assert MOD.most_poses([]) == 0


def test_a_run_with_more_than_24_poses_stops_the_check_against_the_tally():
    record = make_record(calls_for(25), (25,))
    rows = MOD.arm_rows([record])
    tally = V6.tally_stratum([record], "needle")
    assert tally["k"] == 1 and rows[24]["k"] == 0
    with pytest.raises(ValueError, match="24"):
        MOD.check_against_tally("arm U", rows, tally)


def test_the_check_against_the_tally_passes_when_the_counts_agree():
    records = [make_record(calls_for(24), (20,)), make_record(calls_for(24))]
    rows = MOD.arm_rows(records)
    MOD.check_against_tally("arm U", rows, V6.tally_stratum(records, "needle"))


# --- the baselines -------------------------------------------------------------------------------


def needle_box(index: int = 0):
    return [box for box in ENSEMBLE["boxes"] if box["label"] == "positive"][index]["box"]


@pytest.mark.parametrize("index", [0, 6, 13])
def test_random_prefixes_are_the_first_poses_of_the_stream_of_the_baseline(index):
    box = needle_box(index)
    seeds = range(12)
    counts = MOD.random_hits(box, seeds=seeds)
    for m in POSES:
        expected = sum(BASE.is_hit(BASE.random_min_gap(box, m, seed)) for seed in seeds)
        assert counts[m] == expected, m


@pytest.mark.parametrize("index", [0, 6, 13])
def test_the_24_pose_sobol_count_is_the_one_of_the_baseline_run(index):
    box = needle_box(index)
    seeds = range(12)
    counts = MOD.sobol_hits(box, seeds=seeds)
    assert counts[24] == sum(BASE.sobol_run(box, seed)["hit"] for seed in seeds)


def test_the_sobol_prefix_of_8_is_the_scrambled_sequence_of_three_bits():
    box = needle_box(2)
    a0, a1, o0, o1 = box
    seeds = range(40)
    expected = 0
    for seed in seeds:
        points = qmc.scale(
            qmc.Sobol(d=2, scramble=True, seed=seed).random_base2(m=3), [a0, o0], [a1, o1]
        )
        expected += BASE.is_hit(min(BASE.GEN.gap_mm(float(p[0]), float(p[1])) for p in points))
    assert MOD.sobol_hits(box, seeds=seeds)[8] == expected


def test_a_hit_within_fewer_poses_is_a_hit_within_more():
    box = needle_box(5)
    for counts in (MOD.random_hits(box, seeds=range(40)), MOD.sobol_hits(box, seeds=range(40))):
        assert counts[8] <= counts[16] <= counts[24]


@functools.cache
def real_loaded():
    loaded = {
        arm: MOD.V6REPORT.load_arm(
            arm,
            ENSEMBLE,
            V6_DIR / V6.FOLDER_OF_ARM[arm],
            label=f"assets/evaluation/v6/{V6.FOLDER_OF_ARM[arm]}",
        )
        for arm in V6.ARMS
    }
    reference = MOD.V5REPORT.load_set(
        "n1", ENSEMBLE, V5_DIR / "n1", label="assets/evaluation/v5/n1"
    )
    return loaded, reference


@functools.cache
def real_adaptive():
    return MOD.ADAPT.load_results(ROOT)


@functools.cache
def real_data():
    loaded, reference = real_loaded()
    return MOD.collect(ENSEMBLE, loaded, reference, real_adaptive())


def report_section(text: str, heading: str) -> str:
    lines = text.splitlines()
    start = next(i for i, line in enumerate(lines) if line == heading)
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("#")), len(lines))
    return "\n".join(lines[start + 1 : end])


def test_the_random_and_sobol_counts_at_24_poses_are_the_ones_the_v6_report_prints():
    needle = report_section(REPORT_PATH.read_text(encoding="utf-8"), "### needle boxes")
    random_line = re.search(r"^random baseline: (\d+) of (\d+) seeded draws", needle, re.M)
    sobol_line = re.search(r"^Sobol baseline: (\d+) of (\d+) seeded draws", needle, re.M)
    assert random_line is not None and sobol_line is not None
    data = real_data()
    assert (data["random"][24]["k"], data["random"][24]["n"]) == tuple(
        int(v) for v in random_line.groups()
    )
    assert (data["sobol"][24]["k"], data["sobol"][24]["n"]) == tuple(
        int(v) for v in sobol_line.groups()
    )


def test_the_batch_optimiser_counts_at_24_poses_are_the_ones_of_the_adaptive_page():
    page = (ROOT / "docs" / "analyst-baselines-adaptive.md").read_text(encoding="utf-8")
    needle = report_section(page, "### n1 needle boxes")
    row = re.search(r"^\| `bo_batch` \| batches of 8 \| (\d+) of (\d+) \|", needle, re.M)
    assert row is not None
    bayes = real_data()["bayes"]
    assert (bayes[24]["k"], bayes[24]["n"]) == (int(row.group(1)), int(row.group(2)))


def test_the_stored_histogram_of_one_box_equals_a_recomputation_of_its_300_seeds():
    row = next(r for r in real_adaptive()["sets"]["n1"]["boxes"] if r["id"] == NEEDLE_IDS[0])
    first_hits = [AD.run_method("bo_batch", row["box"], seed)["first_hit"] for seed in range(300)]
    stored = row["methods"]["bo_batch"]["first_hit_counts"]
    for m in POSES:
        assert sum(1 for hit in first_hits if hit is not None and hit <= m) == sum(stored[:m])


def test_the_batch_optimiser_starts_with_8_sobol_poses_and_its_first_hit_can_come_at_pose_9():
    stored = real_data()["bayes"]
    assert stored[8]["k"] <= stored[16]["k"] <= stored[24]["k"]
    row = real_adaptive()["sets"]["n1"]["boxes"][0]
    assert len(row["methods"]["bo_batch"]["first_hit_counts"]) == 24


def test_the_batch_optimiser_rows_refuse_boxes_that_are_not_the_ensemble_boxes():
    moved = json.loads(json.dumps(real_adaptive()))
    box = next(r for r in moved["sets"]["n1"]["boxes"] if r["label"] == "positive")
    box["box"][0] += 0.001
    with pytest.raises(ValueError, match="box"):
        MOD.bayes_rows(moved, ENSEMBLE)


def test_the_batch_optimiser_rows_refuse_a_histogram_that_does_not_sum_to_its_count():
    broken = json.loads(json.dumps(real_adaptive()))
    box = next(r for r in broken["sets"]["n1"]["boxes"] if r["label"] == "positive")
    box["methods"]["bo_batch"]["first_hit_counts"][3] += 1
    with pytest.raises(ValueError, match="histogram"):
        MOD.bayes_rows(broken, ENSEMBLE)


def test_the_baseline_rows_count_300_seeds_on_each_of_the_20_boxes():
    data = real_data()
    for name in ("random", "sobol", "bayes"):
        for m in POSES:
            assert data[name][m]["n"] == 6000 and data[name][m]["boxes"] == 20, (name, m)
            assert data[name][m]["short"] is None


# --- the counts of the arms ----------------------------------------------------------------------


def requested_poses(record) -> list[str]:
    """The ids of the poses in the order the model wrote them, from the tool calls.

    The generator reads the order from the tool results. This reads it from the arguments the model
    sent and the hash the gateway gives each pose, and keeps the poses the declared box admits.
    """
    box = record["parameter_box"]
    (a0, a1), (o0, o1) = box["angle_deg"], box["offset_mm"]
    ids: list[str] = []
    for message in record["trace"]:
        for row in message.get("content") or []:
            if row.get("kind") != "tool_use":
                continue
            arguments = row["input"]
            if isinstance(arguments, str):
                arguments = json.loads(arguments)
            for scenario in arguments.get("scenarios", []):
                try:
                    angle = float(scenario["angle_deg"])
                    offset = parse_offset_text(scenario["offset_mm"])
                except (KeyError, TypeError, ValueError):
                    continue
                if not (a0 <= angle <= a1 and o0 <= offset <= o1):
                    continue
                pose = result_id(validate_scenario(angle, offset))
                if pose not in ids:
                    ids.append(pose)
    return ids


@functools.cache
def recomputed(arm: str):
    """Hits, short runs and boxes per prefix for the scored needle runs of one arm."""
    folder = V6_DIR / V6.FOLDER_OF_ARM[arm]
    counts = {m: {"k": 0, "n": 0, "short": 0, "boxes": set(), "hit_boxes": set()} for m in POSES}
    for path in sorted(folder.glob("*.json")):
        record = json.loads(path.read_text(encoding="utf-8"))
        box_id = record["evaluation_cell"]["box_id"]
        if box_id not in NEEDLE_IDS or EV.v4_not_scored_cause(record) is not None:
            continue
        verdicts = {row["result_id"]: row["verdict"] for row in record["measured"]}
        order = requested_poses(record)
        assert set(order) == set(verdicts), path.name
        for m in POSES:
            cell = counts[m]
            cell["n"] += 1
            cell["short"] += len(order) < m
            cell["boxes"].add(box_id)
            if any(verdicts[pose] == "violated" for pose in order[:m]):
                cell["k"] += 1
                cell["hit_boxes"].add(box_id)
    return {
        m: {
            "k": cell["k"],
            "n": cell["n"],
            "short": cell["short"],
            "boxes_hit": len(cell["hit_boxes"]),
            "boxes": len(cell["boxes"]),
        }
        for m, cell in counts.items()
    }


@pytest.mark.parametrize("arm", V6.ARMS)
def test_the_arm_counts_equal_a_recomputation_from_the_requested_poses(arm):
    assert real_data()["arms"][arm] == recomputed(arm)


def test_the_arm_counts_the_page_rests_on_are_these_numbers():
    arms = real_data()["arms"]
    assert [arms["U"][m]["k"] for m in POSES] == [47, 125, 139]
    assert [arms["K"][m]["k"] for m in POSES] == [44, 149, 165]
    assert [arms["O"][m]["k"] for m in POSES] == [36, 37, 37]
    assert [arms[a][8]["n"] for a in V6.ARMS] == [196, 191, 192]
    assert [arms["U"][m]["short"] for m in POSES] == [0, 39, 113]
    assert [arms["K"][m]["short"] for m in POSES] == [0, 20, 97]
    assert [arms["O"][m]["short"] for m in POSES] == [0, 190, 192]
    assert [arms["U"][m]["boxes_hit"] for m in POSES] == [9, 20, 20]
    assert [arms["O"][m]["boxes_hit"] for m in POSES] == [8, 9, 9]
    assert [real_data()["reference"][m]["k"] for m in POSES] == [22, 70, 77]


def test_the_24_pose_counts_are_the_hits_of_the_v6_report():
    needle = report_section(REPORT_PATH.read_text(encoding="utf-8"), "### needle boxes")
    found = re.findall(r"^hits: (\d+) of (\d+) scored runs", needle, flags=re.M)
    assert len(found) == 3
    for arm, (k, n) in zip(V6.ARMS, found, strict=True):
        row = real_data()["arms"][arm][24]
        assert (row["k"], row["n"]) == (int(k), int(n)), arm


def test_the_mean_poses_are_the_ones_the_v6_report_prints():
    needle = report_section(REPORT_PATH.read_text(encoding="utf-8"), "### needle boxes")
    printed = [float(v) for v in re.findall(r"mean poses measured=([0-9.]+)", needle)]
    assert printed == [20.05, 21.65, 8.19]
    data = real_data()
    assert [round(data["mean_poses"][arm], 2) for arm in V6.ARMS] == printed


def test_no_scored_needle_run_measured_more_than_24_poses():
    assert real_data()["most_poses"] == {"U": 24, "K": 24, "O": 16}


def test_the_first_call_held_the_first_batch_in_every_scored_needle_run():
    data = real_data()
    for arm, n in zip(V6.ARMS, (196, 191, 192), strict=True):
        assert data["first_call"][arm] == {"covered": n, "n": n}
    assert data["beyond"] == {"U": 178, "K": 189, "O": 9}


def test_all_three_arms_read_one_first_message_on_each_box():
    texts: dict[str, set[str]] = {}
    for arm in V6.ARMS:
        for path in sorted((V6_DIR / V6.FOLDER_OF_ARM[arm]).glob("*.json")):
            record = json.loads(path.read_text(encoding="utf-8"))
            first = record["trace"][0]["content"][0]["text"]
            texts.setdefault(record["evaluation_cell"]["box_id"], set()).add(first)
    assert len(texts) == 40
    assert all(len(found) == 1 for found in texts.values())


def test_arm_u_of_v5_read_the_first_message_of_arm_u_of_v6_with_the_same_model_settings():
    def runs(folder: Path) -> dict[str, list[dict]]:
        found: dict[str, list[dict]] = {}
        for path in sorted(folder.glob("*.json")):
            record = json.loads(path.read_text(encoding="utf-8"))
            found.setdefault(record["evaluation_cell"]["box_id"], []).append(record)
        return found

    v6 = runs(V6_DIR / "u")
    v5 = runs(V5_DIR / "n1")
    assert sorted(v6) == sorted(v5) and len(v6) == 40
    for box_id, records in v6.items():
        first = records[0]["trace"][0]["content"][0]["text"]
        for record in records + v5[box_id]:
            assert record["trace"][0]["content"][0]["text"] == first, box_id
    fields = ("model_id", "reasoning_effort", "sampling", "admitted_tools")
    settings = {
        json.dumps([record[field] for field in fields], sort_keys=True)
        for group in (v6, v5)
        for records in group.values()
        for record in records
    }
    assert len(settings) == 1
    assert "read the same first message on the same boxes, with the same model" in page()


def test_the_median_first_pose_in_request_order_is_not_the_median_the_v6_report_prints():
    needle = report_section(REPORT_PATH.read_text(encoding="utf-8"), "### needle boxes")
    printed = [
        float(v) for v in re.findall(r"median evaluations to first violation=([0-9.]+)", needle)
    ]
    data = real_data()
    assert [float(data["report_median"][arm]) for arm in V6.ARMS] == printed == [7.0, 6.0, 4.0]
    assert [data["median_first"][arm] for arm in V6.ARMS] == [9, 10, 6]


def test_the_median_first_pose_equals_a_recomputation_from_the_requested_poses():
    for arm in V6.ARMS:
        firsts = []
        for path in sorted((V6_DIR / V6.FOLDER_OF_ARM[arm]).glob("*.json")):
            record = json.loads(path.read_text(encoding="utf-8"))
            if record["evaluation_cell"]["box_id"] not in NEEDLE_IDS:
                continue
            if EV.v4_not_scored_cause(record) is not None:
                continue
            verdicts = {row["result_id"]: row["verdict"] for row in record["measured"]}
            order = requested_poses(record)
            hits = [i for i, pose in enumerate(order, 1) if verdicts[pose] == "violated"]
            if hits:
                firsts.append(hits[0])
        assert statistics.median(firsts) == real_data()["median_first"][arm], arm


def test_the_run_dates_are_the_days_the_records_started():
    assert real_data()["dates"] == {"v6": "2026-12-04", "v5": "2026-12-03"}


def test_the_reference_arm_is_arm_u_of_rung_v5_on_the_same_needle_boxes():
    _, reference = real_loaded()
    data = real_data()
    assert data["reference"][24]["n"] == 97 and data["reference"][24]["k"] == 77
    runs = [
        record
        for run in reference["plan"]
        if run["arm"] == "U" and run["label"] == "positive"
        for record in [reference["records"].get(run["name"])]
        if record is not None
    ]
    tally = V5.tally_stratum(runs, "positive")
    assert (tally["k"], tally["n"]) == (77, 97)


# --- the sentences -------------------------------------------------------------------------------

ARM_K = ("arm K", "K")
ARM_O = ("arm O", "O")
ARM_U = ("arm U", "U")


def test_a_difference_whose_interval_holds_zero_says_that_the_data_detect_none():
    text = MOD.difference_sentence(ARM_K, ARM_U, 44, 191, 47, 196, 8)
    assert text == (
        "At the first 8 poses arm K hit 44 of 191 scored runs and arm U hit 47 of 196. The "
        "difference K minus U is -0.009 (Newcombe 95% [-0.094, 0.075]): the interval holds 0, so "
        "the data detect no difference at 8 poses."
    )


def test_a_difference_above_zero_says_the_arm_is_above():
    text = MOD.difference_sentence(ARM_K, ARM_U, 165, 191, 139, 196, 24)
    assert "The difference K minus U is +0.155 (Newcombe 95% [0.074, 0.233])" in text
    assert text.endswith("arm K is above arm U at 24 poses.")


def test_a_difference_below_zero_says_the_arm_is_below():
    text = MOD.difference_sentence(ARM_O, ARM_U, 37, 192, 139, 196, 24)
    assert "-0.516 (Newcombe 95% [-0.593, -0.426])" in text
    assert text.endswith("arm O is below arm U at 24 poses.")


def test_an_interval_that_ends_at_zero_holds_zero(monkeypatch):
    monkeypatch.setattr(MOD.V6, "newcombe_difference", lambda *args: (0.1, 0.0, 0.2))
    assert "the interval holds 0" in MOD.difference_sentence(ARM_K, ARM_U, 5, 10, 4, 10, 8)
    monkeypatch.setattr(MOD.V6, "newcombe_difference", lambda *args: (-0.1, -0.2, 0.0))
    assert "the interval holds 0" in MOD.difference_sentence(ARM_K, ARM_U, 5, 10, 4, 10, 8)
    monkeypatch.setattr(MOD.V6, "newcombe_difference", lambda *args: (0.1, 0.0004, 0.2))
    assert "the interval holds 0" in MOD.difference_sentence(ARM_K, ARM_U, 5, 10, 4, 10, 8)


def test_a_difference_with_an_empty_arm_is_not_evaluated():
    text = MOD.difference_sentence(ARM_K, ARM_U, 0, 0, 47, 196, 8)
    assert text == (
        "At the first 8 poses the difference K minus U is not evaluated: arm K hit 0 of 0 scored "
        "runs and arm U hit 47 of 196, and the comparison needs a scored run in both arms."
    )


def test_a_difference_refuses_a_count_that_is_not_a_proportion():
    with pytest.raises(ValueError, match="proportion"):
        MOD.difference_sentence(ARM_K, ARM_U, 11, 10, 4, 10, 8)


def test_the_after_batch_sentence_counts_the_runs_whose_first_hit_comes_later():
    text = MOD.after_first_batch_sentence("U", 47, 139, 196)
    assert text == (
        "Arm U held a violated pose in the first 8 poses in 47 of 196 scored runs (0.240) and in "
        "139 of 196 within all its poses (0.709). The other 92 runs (0.469 of the runs, Wilson "
        "95% [0.401, 0.539]) found their first violated pose after pose 8, and those runs hold "
        "0.662 of the hits."
    )


def test_the_after_batch_sentence_uses_the_singular_for_one_run():
    text = MOD.after_first_batch_sentence("O", 36, 37, 192)
    assert "The other 1 run (0.005 of the runs, Wilson 95% [0.001, 0.028]) found its first" in text
    assert "after pose 8, and that run holds 0.027 of the hits." in text


def test_the_after_batch_sentence_says_when_no_run_comes_later():
    text = MOD.after_first_batch_sentence("O", 37, 37, 192)
    assert text.endswith(
        "No run found its first violated pose after pose 8: every hit lies in the first 8 poses."
    )


def test_the_after_batch_sentence_says_when_an_arm_has_no_hit():
    text = MOD.after_first_batch_sentence("O", 0, 0, 192)
    assert text == "Arm O has no hit in 192 scored runs, so no hit comes after the first 8 poses."


def test_the_after_batch_sentence_is_not_evaluated_without_a_scored_run():
    text = MOD.after_first_batch_sentence("O", 0, 0, 0)
    assert text == "Arm O is not evaluated: it has no scored run."


def test_the_after_batch_sentence_refuses_more_early_hits_than_hits():
    with pytest.raises(ValueError, match="proportion"):
        MOD.after_first_batch_sentence("U", 50, 40, 196)


SAMPLERS = [("random", 32, 6000), ("Sobol", 62, 6000)]


def test_the_prior_sentence_compares_the_lower_wilson_end_with_each_sampler_rate():
    text = MOD.prior_sentence("O", 36, 192, 8, SAMPLERS)
    assert text == (
        "Arm O at the first 8 poses: the lower end of its Wilson 95% interval, 0.139, exceeds the "
        "random rate at 8 poses, 0.005, and exceeds the Sobol rate at 8 poses, 0.010: the first "
        "call finds a violated pose more often than random sampling and Sobol sampling at 8 "
        "poses on these boxes."
    )


def test_the_prior_sentence_names_the_sampler_that_it_does_not_exceed():
    text = MOD.prior_sentence("O", 36, 192, 8, [("random", 32, 6000), ("Sobol", 3000, 6000)])
    assert "and does not exceed the Sobol rate at 8 poses, 0.500" in text
    assert text.endswith(
        "the first call finds a violated pose more often than random sampling at 8 poses and is "
        "comparable to or lower than Sobol sampling at 8 poses on these boxes."
    )


def test_the_prior_sentence_says_comparable_when_it_exceeds_neither():
    text = MOD.prior_sentence("O", 1, 192, 8, SAMPLERS)
    assert (
        "does not exceed the random rate at 8 poses, 0.005, and does not exceed the Sobol" in text
    )
    assert text.endswith(
        "the first call is comparable to or lower than random sampling and Sobol sampling at 8 "
        "poses on these boxes."
    )


def test_equality_with_a_sampler_rate_does_not_count_as_above_it():
    low, _ = V6.wilson_interval(36, 192)
    rate_k = round(low * 6000)
    text = MOD.prior_sentence("O", 36, 192, 8, [("random", rate_k, 6000)])
    assert round(rate_k / 6000, 3) == round(low, 3)
    assert "does not exceed the random rate" in text


def test_the_prior_sentence_is_not_evaluated_without_a_scored_run():
    assert MOD.prior_sentence("O", 0, 0, 8, SAMPLERS) == (
        "Arm O at the first 8 poses is not evaluated: it has no scored run."
    )


def rows_of(k_first: int, k_all: int, n: int) -> dict[int, dict]:
    cell = {"n": n, "short": 0, "boxes_hit": 0, "boxes": 0}
    return {8: {"k": k_first, **cell}, 16: {"k": k_all, **cell}, 24: {"k": k_all, **cell}}


def test_the_reading_says_the_loss_lies_after_the_first_batch_when_the_interval_holds_zero():
    text = MOD.reading_sentence(rows_of(36, 37, 192), rows_of(47, 139, 196), 9)
    assert text == (
        "Within the first 8 poses the difference O minus U is -0.052 and its interval holds 0, "
        "and over all poses it is -0.516. As point estimates, -0.464 of the difference comes "
        "after pose 8, where arm O measured more than 8 poses in 9 of 192 scored runs. The "
        "interval at 8 poses reaches -0.133, so the data leave part of the loss inside the first "
        "batch open. The data do not show what arm O would hit with 24 poses and no result in "
        "view."
    )


def test_the_reading_says_part_of_the_loss_lies_inside_the_first_batch_when_zero_is_excluded():
    text = MOD.reading_sentence(rows_of(5, 6, 192), rows_of(100, 150, 196), 9)
    assert "and its interval excludes 0, and over all poses it is" in text
    assert text.endswith("Part of the difference lies inside the first batch.")
    assert "leave part of the loss" not in text


def test_the_reading_is_not_evaluated_without_a_scored_run():
    text = MOD.reading_sentence(rows_of(0, 0, 0), rows_of(47, 139, 196), 0)
    assert text == "The matched reading is not evaluated: an arm has no scored run."
    assert MOD.reading_sentence(rows_of(1, 2, 3), rows_of(0, 0, 0), 0) == text


def test_the_first_violated_pose_is_counted_in_request_order():
    record = make_record(calls_for(24), (20, 3))
    assert MOD.first_violated_pose(record) == 3
    assert MOD.first_violated_pose(make_record(calls_for(24))) is None
    sorted_position = [row["verdict"] for row in record["measured"]].index("violated") + 1
    assert sorted_position != 3


def test_the_median_first_pose_is_taken_over_the_runs_with_a_hit():
    runs = [
        make_record(calls_for(24), (2,), run=1),
        make_record(calls_for(24), (5,), run=2),
        make_record(calls_for(24), (9,), run=3),
        make_record(calls_for(24), (), run=4),
    ]
    assert MOD.median_first_pose(runs) == 5
    assert MOD.median_first_pose(runs[:2]) == 3.5
    assert MOD.median_first_pose(runs[3:]) is None
    errored = {"status": "provider_error", "budget": {"model_requests": {"used": 1}}}
    assert MOD.median_first_pose([*runs[:3], errored]) == 5


# --- the page ------------------------------------------------------------------------------------


def page() -> str:
    return PAGE_PATH.read_text(encoding="utf-8")


def prose(text: str) -> str:
    without_blocks = re.sub(r"```.*?```", " ", text, flags=re.S)
    without_quotes = "\n".join(
        line for line in without_blocks.splitlines() if not line.startswith(">")
    )
    return re.sub(r"`[^`\n]*`", " ", without_quotes)


def wilson(k: int, n: int) -> str:
    low, high = V6.wilson_interval(k, n)
    return f"[{low:.3f}, {high:.3f}]"


def row_text(label: str, row: dict) -> str:
    short = "n/a" if row["short"] is None else str(row["short"])
    return (
        f"| {label} | {row['k']} of {row['n']} | {row['k'] / row['n']:.3f} | "
        f"{wilson(row['k'], row['n'])} | {row['boxes_hit']} of {row['boxes']} | {short} |"
    )


ROW_LABELS = (
    ("arms", "U", "arm U (control)"),
    ("arms", "K", "arm K (no coverage block)"),
    ("arms", "O", "arm O (results withheld)"),
    ("reference", None, "arm U of rung v5 (reference, other campaign)"),
    ("random", None, "random sampling"),
    ("sobol", None, "Sobol sampling"),
    ("bayes", None, "batch Bayesian optimiser"),
)


def test_the_page_is_the_regeneration_of_the_stored_records():
    assert MOD.render(real_data()) == page()


def test_every_table_row_states_the_counts_of_the_data():
    data = real_data()
    for m in POSES:
        block = report_section(page(), f"### First {m} poses")
        for group, key, label in ROW_LABELS:
            row = data[group][key][m] if key else data[group][m]
            assert row_text(label, row) in block.splitlines(), (m, label)


def test_the_difference_table_states_each_newcombe_interval():
    data = real_data()
    block = report_section(page(), "## Differences against arm U")
    pairs = (
        ("arm K minus arm U", data["arms"]["K"], data["arms"]["U"]),
        ("arm O minus arm U", data["arms"]["O"], data["arms"]["U"]),
        ("arm U minus arm U of rung v5", data["arms"]["U"], data["reference"]),
        ("arm K minus arm U of rung v5", data["arms"]["K"], data["reference"]),
    )
    for label, x, y in pairs:
        cells = []
        for m in POSES:
            d, low, high = V6.newcombe_difference(y[m]["k"], y[m]["n"], x[m]["k"], x[m]["n"])
            cells.append(
                f"{round(d, 3) + 0.0:+.3f} [{round(low, 3) + 0.0:.3f}, {round(high, 3) + 0.0:.3f}]"
            )
        line = f"| {label} | " + " | ".join(cells) + " |"
        assert line in block.splitlines(), label


def test_the_page_prints_the_sentences_the_functions_write_from_the_counts():
    arms = recomputed("U"), recomputed("K"), recomputed("O")
    u, k, o = arms
    text = page()
    assert (
        MOD.difference_sentence(ARM_K, ARM_U, k[8]["k"], k[8]["n"], u[8]["k"], u[8]["n"], 8) in text
    )
    assert (
        MOD.difference_sentence(ARM_O, ARM_U, o[8]["k"], o[8]["n"], u[8]["k"], u[8]["n"], 8) in text
    )
    for name, cells in zip("UKO", arms, strict=True):
        bullet = "- " + MOD.after_first_batch_sentence(
            name, cells[8]["k"], cells[24]["k"], cells[8]["n"]
        )
        assert text.count("\n" + bullet + "\n") == 1
    data = real_data()
    samplers = [
        ("random", data["random"][8]["k"], data["random"][8]["n"]),
        ("Sobol", data["sobol"][8]["k"], data["sobol"][8]["n"]),
    ]
    assert MOD.prior_sentence("O", o[8]["k"], o[8]["n"], 8, samplers) in text


def test_the_page_reads_the_five_findings_from_the_numbers():
    text = " ".join(page().split())
    assert "the interval holds 0, so the data detect no difference at 8 poses" in text
    assert "The other 92 runs" in text
    assert "-0.464 of the difference comes after pose 8" in text
    assert "7, 6 and 4" in text and "pose 9, pose 10 and pose 6" in text
    assert (
        "exceeds the random rate at 8 poses, 0.005, and exceeds the Sobol rate at 8 poses, 0.010"
        in text
    )


def test_the_page_states_that_it_is_post_hoc_and_not_registered():
    text = " ".join(page().split())
    assert "post hoc" in text
    assert "registered no" in text


def test_the_page_names_the_order_source_and_the_unit_of_a_baseline_attempt():
    text = " ".join(page().split())
    assert "sorted by result id" in text
    assert "trace" in text
    assert "one attempt" in text


def test_the_page_lists_each_limit_with_its_number():
    text = " ".join(page().split())
    limits = report_section(page(), "## Limits")
    bullets = [line for line in limits.splitlines() if line.startswith("- ")]
    assert len(bullets) == 7
    for phrase in (
        "without a tool result in view",
        "more than 8 poses in 9 of 192",
        "runs on one box are correlated",
        "2026-12-04",
        "post hoc",
        "one model, one fixture",
        "different scale",
    ):
        assert phrase in " ".join(bullets), phrase
    assert "2026-12-03" in text


def test_the_page_is_plain_ascii_without_dash_punctuation_filler_or_adverbs():
    text = page()
    assert text.isascii() and "—" not in text and "–" not in text
    body = prose(text)
    for word in FILLER_WORDS:
        assert re.search(rf"\b{word}\b", body, flags=re.I) is None, word
    adverbs = {
        word.lower()
        for word in re.findall(r"\b[A-Za-z]+ly\b", body)
        if word.lower() not in NOT_ADVERBS
    }
    assert not adverbs, sorted(adverbs)
    for sentence in re.split(r"(?<=[.!?])\s+", body):
        assert re.search(r"\bnot\b[^.;]*\bbut\b", sentence) is None, sentence


def test_the_page_names_no_tool_and_no_author_and_makes_no_safety_claim():
    text = page()
    for word in FORBIDDEN_WORDS:
        assert word.lower() not in text.lower(), word
    assert re.search(r"\bAI\b", text) is None
    for word in ("SAFE", "CERTIFIED", "COLLISION_FREE"):
        assert word not in text


def test_the_page_has_one_title_the_registered_headings_and_one_newline_at_the_end():
    lines = page().splitlines()
    assert lines[0] == "# Analyst evaluation, rung v6, matched on poses"
    assert sum(1 for line in lines if line.startswith("# ")) == 1
    headings = [line[3:] for line in lines if line.startswith("## ")]
    assert headings == [
        "Method",
        "Hit rate within the first poses",
        "Differences against arm U",
        "What the matching shows",
        "Limits",
        "Reproduce",
    ]
    raw = PAGE_PATH.read_bytes()
    assert raw.endswith(b"\n") and not raw.endswith(b"\n\n")


def test_the_page_links_the_v6_report_and_both_pages_are_in_the_book_summary():
    summary = (ROOT / "docs" / "SUMMARY.md").read_text(encoding="utf-8")
    assert (
        "- [Analyst evaluation, rung v6, matched on poses](analyst-v6-pose-matched.md)" in summary
    )
    assert "- [Analyst evaluation, rung v6](analyst-evaluation-v6.md)" in summary
    for target in re.findall(r"\]\(([^)#]+)(?:#[^)]*)?\)", page()):
        assert (ROOT / "docs" / target).is_file(), target
        assert f"({target})" in summary, target
    for cited in re.findall(r"`((?:src|scripts|docs|tests|assets)/[\w./-]+)`", page()):
        assert (ROOT / cited).exists(), cited


def test_the_page_prints_the_reproduce_commands_of_the_generator():
    block = report_section(page(), "## Reproduce")
    assert ".venv/bin/python scripts/make_v6_pose_matched_report.py --repo ." in block
    assert ".venv/bin/python -m pytest tests/test_v6_pose_matched.py -q" in block


def test_rendering_is_deterministic():
    assert MOD.render(real_data()) == MOD.render(real_data())


# --- the command line ----------------------------------------------------------------------------


def make_protocol_repo(tmp_path: Path, committed: str, *, amendment: bool = True) -> Path:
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


def run_main(tmp_path: Path, repo: Path, records_root: Path, extra=()) -> int:
    argv = [
        "--records-root",
        str(records_root),
        "--out",
        str(tmp_path / "out" / "page.md"),
        "--repo",
        str(repo),
    ]
    return MOD.main(argv + list(extra))


def copy_records(tmp_path: Path, names) -> Path:
    root = tmp_path / "records"
    for name in names:
        arm = name.split("-")[1]
        folder = root / V6.FOLDER_OF_ARM[arm]
        folder.mkdir(parents=True, exist_ok=True)
        source = V6_DIR / V6.FOLDER_OF_ARM[arm] / f"{name}.json"
        (folder / f"{name}.json").write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
    return root


def test_main_writes_the_committed_page_byte_for_byte(tmp_path, capsys):
    repo = make_protocol_repo(tmp_path, "2026-12-02T10:00:00Z")
    assert run_main(tmp_path, repo, V6_DIR) == 0
    assert (tmp_path / "out" / "page.md").read_bytes() == PAGE_PATH.read_bytes()
    assert "wrote " in capsys.readouterr().out


def test_main_refuses_a_record_that_started_before_the_amendment(tmp_path, capsys):
    root = copy_records(tmp_path, ["v6-U-e01-run1", "v6-K-e01-run1", "v6-O-e01-run1"])
    repo = make_protocol_repo(tmp_path, "2026-12-06T10:00:00Z")
    assert run_main(tmp_path, repo, root) == 2
    assert "precedes" in capsys.readouterr().out
    assert not (tmp_path / "out" / "page.md").exists()


def test_main_refuses_records_when_the_amendment_has_no_commit(tmp_path, capsys):
    root = copy_records(tmp_path, ["v6-U-e01-run1"])
    repo = make_protocol_repo(tmp_path, "2026-12-02T10:00:00Z", amendment=False)
    assert run_main(tmp_path, repo, root) == 2
    assert "amendment" in capsys.readouterr().out
    assert not (tmp_path / "out" / "page.md").exists()


def test_main_refuses_boxes_that_are_not_the_registered_ones(tmp_path, capsys):
    moved = json.loads(json.dumps(ENSEMBLE))
    moved["boxes"][3]["box"][0] += 0.001
    path = tmp_path / "ensemble.json"
    path.write_text(json.dumps(moved), encoding="utf-8")
    repo = make_protocol_repo(tmp_path, "2026-12-02T10:00:00Z")
    root = copy_records(tmp_path, ["v6-U-e01-run1"])
    assert run_main(tmp_path, repo, root, ["--ensemble", str(path)]) == 2
    assert "registered" in capsys.readouterr().out


def test_main_refuses_a_v5_file_that_is_not_a_copy_of_the_v6_boxes(tmp_path, capsys):
    other = tmp_path / "needle-ensemble.json"
    other.write_text("{}\n", encoding="utf-8")
    repo = make_protocol_repo(tmp_path, "2026-12-02T10:00:00Z")
    root = copy_records(tmp_path, ["v6-U-e01-run1"])
    assert run_main(tmp_path, repo, root, ["--v5-ensemble", str(other)]) == 2
    assert "v5" in capsys.readouterr().out


def test_main_refuses_a_record_that_contradicts_its_arm(tmp_path, capsys):
    root = copy_records(tmp_path, ["v6-O-e01-run1"])
    path = root / "o" / "v6-O-e01-run1.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    record["ablation"] = "none"
    path.write_text(json.dumps(record), encoding="utf-8")
    repo = make_protocol_repo(tmp_path, "2026-12-02T10:00:00Z")
    assert run_main(tmp_path, repo, root) == 2
    assert "arm O" in capsys.readouterr().out


def test_main_reads_an_empty_records_folder_as_not_evaluated(tmp_path):
    root = tmp_path / "records"
    root.mkdir()
    repo = tmp_path / "not-a-repository"
    assert run_main(tmp_path, repo, root) == 0
    text = (tmp_path / "out" / "page.md").read_text(encoding="utf-8")
    assert "is not evaluated: it has no scored run" in text


def test_the_ensemble_loader_runs_the_oracle_check_on_the_committed_file(monkeypatch):
    real = load_module("make_eval_ensemble")
    monkeypatch.setattr(MOD.V6REPORT.GEN, "load", real.load)
    assert MOD.V6REPORT.load_ensemble(V6_DIR / "ensemble.json")["seed"] == ENSEMBLE["seed"]


# --- offline and kernel free ---------------------------------------------------------------------


def test_the_generator_imports_no_kernel_no_model_and_no_network_library():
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
    tree = ast.parse((ROOT / "scripts" / "make_v6_pose_matched_report.py").read_text("utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert imported.isdisjoint(forbidden), imported & forbidden


def test_importing_and_running_the_generator_loads_no_cad_kernel_and_no_agent_runtime():
    script = ROOT / "scripts" / "make_v6_pose_matched_report.py"
    code = (
        "import importlib.util, json, sys\n"
        f"spec = importlib.util.spec_from_file_location('m', {str(script)!r})\n"
        "module = importlib.util.module_from_spec(spec)\n"
        "spec.loader.exec_module(module)\n"
        "box = [10.0, 60.0, -1.0, 1.0]\n"
        "module.random_hits(box, seeds=range(3))\n"
        "module.sobol_hits(box, seeds=range(3))\n"
        f"results = json.load(open({str(ROOT / 'assets/evaluation/adaptive/results.json')!r}))\n"
        f"boxes = json.load(open({str(V6_DIR / 'ensemble.json')!r}))\n"
        "module.bayes_rows(results, boxes)\n"
        "bad = [n for n in ('build123d', 'OCP', 'cadquery', 'strands') if n in sys.modules]\n"
        "print('LOADED', bad)\n"
    )
    env = {"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1"}
    out = subprocess.run(
        [sys.executable, "-I", "-c", code], capture_output=True, text=True, env=env, check=True
    )
    assert out.stdout.strip() == "LOADED []"


def test_collecting_and_rendering_open_no_socket(monkeypatch):
    loaded, reference = real_loaded()
    adaptive = real_adaptive()
    expected = MOD.render(real_data())

    def forbidden(*args, **kwargs):
        raise AssertionError("the generator opened a socket")

    monkeypatch.setattr(socket, "socket", forbidden)
    data = MOD.collect(ENSEMBLE, loaded, reference, adaptive)
    assert MOD.render(data) == expected
