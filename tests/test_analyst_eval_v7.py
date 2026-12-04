# SPDX-License-Identifier: EUPL-1.2
"""The pure part of rung v7, arm H (scripts/analyst_eval_v7.py), tested offline.

The registration is "Amendment 2026-12-04: rung v7" in docs/analyst-evaluation-protocol.md. These
tests pin the run plan, the shards of the workers, the registered files and rates (each one
recomputed from the stored files), the tally, the check of what a record shows, the spend of the
campaign and the sentences. They import no kernel and no model.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import subprocess
from datetime import UTC, datetime
from fractions import Fraction
from pathlib import Path

import pytest
from hybrid_records import failed_record, h_record, runner_error_record

ROOT = Path(__file__).resolve().parents[1]


def load_module(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


V7 = load_module("analyst_eval_v7")
EV = V7.EV
PROTOCOL = (ROOT / "docs" / "analyst-evaluation-protocol.md").read_text(encoding="utf-8")
AMENDMENT = PROTOCOL[PROTOCOL.index(V7.V7_AMENDMENT_HEADING) :]


def read_ensemble(relative: str) -> dict:
    return json.loads((ROOT / relative).read_text(encoding="utf-8"))


N1 = read_ensemble("assets/evaluation/v6/ensemble.json")
E1 = read_ensemble("assets/evaluation/v5/ensemble.json")
ENSEMBLES = {"n1": N1, "e1": E1}
PLAN = V7.h_plan(ENSEMBLES)


# --- the plan -----------------------------------------------------------------------------------


def test_the_plan_holds_400_runs_in_three_strata_of_the_registered_sizes():
    assert len(PLAN) == V7.V7_RUNS_IN_ALL == 400
    counts = {s: sum(1 for run in PLAN if run["stratum"] == s) for s in V7.STRATA}
    assert counts == {"needle": 200, "near_miss": 100, "e1_positive": 100}
    assert [run["index"] for run in PLAN] == list(range(400))
    assert {run["arm"] for run in PLAN} == {"H"}


def test_the_plan_runs_the_n1_boxes_in_file_order_then_the_e1_positives_run_index_by_run_index():
    needle = [run for run in PLAN if run["stratum"] == "needle"]
    assert needle[0]["name"] == "v7-H-n1-e01-run1" and needle[9]["name"] == "v7-H-n1-e01-run10"
    assert needle[10]["name"] == "v7-H-n1-e02-run1"
    assert [run["run"] for run in needle[:10]] == list(range(1, 11))
    near = [run for run in PLAN if run["stratum"] == "near_miss"]
    assert near[0]["name"] == "v7-H-n1-e21-run1" and [r["run"] for r in near[:5]] == [1, 2, 3, 4, 5]
    assert PLAN[299]["stratum"] == "near_miss" and PLAN[300]["stratum"] == "e1_positive"
    e1 = [run for run in PLAN if run["stratum"] == "e1_positive"]
    assert e1[0]["name"] == "v7-H-e1-e01-run1"
    assert [run["box_id"] for run in e1[::5]] == [
        entry["id"] for entry in E1["boxes"] if entry["label"] == "positive"
    ]
    assert all(run["set"] == "e1" and run["label"] == "positive" for run in e1)


def test_the_names_are_unique_although_the_two_sets_share_box_ids():
    assert len({run["name"] for run in PLAN}) == 400
    ids_n1 = {run["box_id"] for run in PLAN if run["set"] == "n1"}
    ids_e1 = {run["box_id"] for run in PLAN if run["set"] == "e1"}
    assert ids_n1 & ids_e1  # the same ids, so the set belongs in the name


def test_the_e1_negative_boxes_do_not_run():
    negative = {entry["id"] for entry in E1["boxes"] if entry["label"] == "negative"}
    assert negative
    assert not [run for run in PLAN if run["set"] == "e1" and run["box_id"] in negative]


def test_a_box_of_the_plan_carries_its_label_its_stratum_and_its_parameter_box():
    first = PLAN[0]
    entry = N1["boxes"][0]
    assert first["box"] == tuple(entry["box"]) and first["label"] == "positive"
    assert first["stratum"] == "needle" and V7.label_of("needle") == "positive"
    assert V7.label_of("near_miss") == "negative" and V7.label_of("e1_positive") == "positive"
    with pytest.raises(ValueError, match="unknown stratum"):
        V7.label_of("other")


def test_the_plan_refuses_a_set_that_is_missing_or_of_the_wrong_size():
    with pytest.raises(ValueError, match="missing"):
        V7.h_plan({"n1": N1})
    short = {**N1, "boxes": N1["boxes"][:-1]}
    with pytest.raises(ValueError, match="40 boxes"):
        V7.h_plan({"n1": short, "e1": E1})
    fewer = {**E1, "boxes": [b for b in E1["boxes"] if b["id"] != "e01"] + [E1["boxes"][2]]}
    with pytest.raises(ValueError):
        V7.h_plan({"n1": N1, "e1": fewer})


def test_the_plan_refuses_a_repeated_box_id_and_a_kind_that_contradicts_the_label():
    repeated = {**N1, "boxes": [*N1["boxes"][:-1], {**N1["boxes"][-1], "id": "e01"}]}
    with pytest.raises(ValueError, match="repeats"):
        V7.h_plan({"n1": repeated, "e1": E1})
    mislabelled = {
        **N1,
        "boxes": [{**N1["boxes"][0], "kind": "near_miss"}, *N1["boxes"][1:]],
    }
    with pytest.raises(ValueError, match="kind"):
        V7.h_plan({"n1": mislabelled, "e1": E1})


def test_the_name_of_a_run_is_arm_set_box_and_run_index():
    assert V7.h_run_name("n1", "e07", 3) == "v7-H-n1-e07-run3"
    assert V7.h_run_name("e1", "e40", 5) == "v7-H-e1-e40-run5"


# --- the shards ---------------------------------------------------------------------------------


@pytest.mark.parametrize("workers", [1, 2, 3, 4, 7])
def test_the_shards_of_the_workers_partition_the_plan_by_position_modulo_the_worker_count(workers):
    shards = [V7.shard(PLAN, worker, workers) for worker in range(workers)]
    names = [run["name"] for shard in shards for run in shard]
    assert sorted(names) == sorted(run["name"] for run in PLAN) and len(names) == 400
    for worker, shard in enumerate(shards):
        assert all(run["index"] % workers == worker for run in shard)
        assert [run["index"] for run in shard] == sorted(run["index"] for run in shard)


def test_a_shard_keeps_plan_order_and_the_first_worker_of_three_holds_every_third_run():
    shard = V7.shard(PLAN, 0, 3)
    assert [run["index"] for run in shard[:4]] == [0, 3, 6, 9]
    assert len(shard) == 134 and len(V7.shard(PLAN, 1, 3)) == 133


@pytest.mark.parametrize("worker, workers", [(-1, 3), (3, 3), (0, 0), (0, 9), (5, 4)])
def test_a_shard_refuses_a_worker_outside_the_registered_range(worker, workers):
    with pytest.raises(ValueError):
        V7.shard(PLAN, worker, workers)


def test_each_worker_has_its_own_ledger_and_log_name():
    assert V7.ledger_name(2) == "ledger-2.jsonl" and V7.log_name(2) == "matrix-2.log"
    assert V7.ledger_name(0) != V7.ledger_name(1) and V7.log_name(0) != V7.log_name(1)


# --- the registered files and rates, recomputed from the stored files ---------------------------


def test_the_registered_ensemble_files_have_the_registered_digests():
    for set_id, relative in V7.SET_FILES.items():
        raw = (ROOT / relative).read_bytes()
        assert hashlib.sha256(raw).hexdigest() == V7.SET_FILE_SHA256[set_id]
        assert V7.ensemble_digest(json.loads(raw)) == V7.SET_CONTENT_SHA256[set_id]
        assert V7.SET_FILE_SHA256[set_id] in AMENDMENT
    assert V7.SET_CONTENT_SHA256["n1"] in AMENDMENT


def test_an_ensemble_whose_boxes_changed_is_refused():
    V7.check_ensembles(ENSEMBLES)
    moved = {**N1, "boxes": [{**N1["boxes"][0], "box": [1.0, 2.0, 0.0, 0.5]}, *N1["boxes"][1:]]}
    with pytest.raises(ValueError, match="not the registered ones"):
        V7.check_ensembles({"n1": moved, "e1": E1})
    with pytest.raises(ValueError, match="not the registered ones"):
        V7.check_ensembles({"n1": N1, "e1": {**E1, "seed": 1}})


def stored_arm(folder: str, prefix: str, ensemble, label_set):
    """The scored hits and runs on the positive boxes of one stored arm folder."""
    positive = {b["id"] for b in ensemble["boxes"] if b["label"] == "positive"}
    records = []
    for path in sorted((ROOT / folder).glob(f"{prefix}*.json")):
        record = json.loads(path.read_text(encoding="utf-8"))
        if record["evaluation_cell"]["box_id"] in positive:
            records.append(record)
    tallied = EV.v4_tally(records, "positive")
    return tallied["k"], tallied["n"]


def test_the_registered_references_are_the_counts_of_the_stored_records():
    assert stored_arm("assets/evaluation/v6/u", "v6-U-", N1, "n1") == (139, 196)
    assert stored_arm("assets/evaluation/v6/k", "v6-K-", N1, "n1") == (165, 191)
    assert stored_arm("assets/evaluation/v5/e1", "v5-U-e1-", E1, "e1") == (82, 97)
    assert V7.REFERENCES["needle"] == (
        ("arm U of rung v6", 139, 196),
        ("arm K of rung v6", 165, 191),
    )
    assert V7.REFERENCES["e1_positive"] == (("arm U of rung v5", 82, 97),)
    for _, k, n in (*V7.REFERENCES["needle"], *V7.REFERENCES["e1_positive"]):
        assert f"{k} of {n}" in AMENDMENT


def test_the_sequential_optimiser_rates_are_the_counts_of_the_stored_baseline_results():
    results = json.loads(
        (ROOT / "assets" / "evaluation" / "adaptive" / "results.json").read_text(encoding="utf-8")
    )
    for set_id, stratum in (("n1", "needle"), ("e1", "e1_positive")):
        rows = [r for r in results["sets"][set_id]["boxes"] if r["label"] == "positive"]
        k = sum(r["methods"]["bo_seq"]["k"] for r in rows)
        n = sum(r["methods"]["bo_seq"]["n"] for r in rows)
        assert (k, n) == V7.SEQUENTIAL[stratum]
        assert f"{k / n:.3f} ({k} of {n})" in AMENDMENT


def test_the_prompt_hash_the_base_commit_and_the_allowed_files_are_the_registered_ones():
    assert V7.PROMPT_SHA256 in AMENDMENT and V7.BASE_COMMIT in AMENDMENT
    assert V7.ARM_TAG == "eval-v7" and V7.BASE_TAG == "eval-v6"
    assert V7.PROMPT_PATH == "src/tolerance_arena/agents/prompts/failure_analyst.md"
    for name in V7.CODE_FILES:
        assert Path(name).name in AMENDMENT
    assert V7.changed_files_problem(["scripts/analyst_live_run.py", "tests/test_x.py"]) is None
    assert "docs/x.md" in (V7.changed_files_problem(["docs/x.md"]) or "")
    assert V7.changed_files_problem(["src/tolerance_arena/agents/prompts/failure_analyst.md"])
    assert V7.changed_files_problem(["srcx/tests/../gateway.py"])
    assert V7.changed_files_problem(["tests/../src/tolerance_arena/agents/gateway.py"])


def test_the_baseline_table_of_the_amendment_carries_each_registered_count_in_its_row():
    k, n = V7.REFERENCES["needle"][0][1:]
    assert f"| Arm U of rung v6, same prompt and boxes | {k} of {n} | not run |" in AMENDMENT
    k, n = V7.REFERENCES["needle"][1][1:]
    assert f"| Arm K of rung v6 | {k} of {n} | not run |" in AMENDMENT
    k, n = V7.REFERENCES["e1_positive"][0][1:]
    assert (
        f"| Arm U of rung v5, same prompt | 77 of 97 (a different day) | {k} of {n} |" in AMENDMENT
    )
    needle, e1 = (
        f"{k / n:.3f} ({k} of {n})"
        for k, n in (V7.SEQUENTIAL["needle"], V7.SEQUENTIAL["e1_positive"])
    )
    assert f"(`docs/analyst-baselines-adaptive.md`) | {needle} | {e1} |" in AMENDMENT


def test_the_limits_the_margin_and_the_counts_match_the_amendment():
    assert V7.TOTAL_LIMIT_USD == 3.0 and "3 USD" in AMENDMENT
    assert V7.MARGIN == 0.10 and "-0.10" in AMENDMENT
    assert V7.MAX_REQUESTS_PER_RUN == 1 and V7.POSES_PER_RUN == 24
    assert V7.V7_EFFORT == "low" and V7.EV.MODEL_ID == "qwen/qwen3.8-27b"
    assert "200 + 100 + 100 = 400" in AMENDMENT
    assert (V7.RUNS_PER_BOX["needle"], V7.RUNS_PER_BOX["near_miss"]) == (10, 5)
    assert V7.RUNS_PER_BOX["e1_positive"] == 5


def test_every_registered_sentence_text_is_in_the_amendment_word_for_word():
    for phrase in (V7.LATER_CALLS_ADD_HITS, V7.HITS_MORE, V7.REACHES_RATE, V7.INTERVAL_CAVEAT):
        assert phrase in AMENDMENT
    for phrase in (V7.ABOVE_SEQUENTIAL, V7.BELOW_SEQUENTIAL, V7.NO_DIFFERENCE_SEQUENTIAL):
        assert phrase in AMENDMENT


# --- the tally ----------------------------------------------------------------------------------


def cell(record, stratum="needle", box="e01", run=1):
    record["evaluation_cell"] = {
        "rung": "eval-v7",
        "arm": "H",
        "set": V7.STRATUM_SET[stratum],
        "box_id": box,
        "run": run,
        "effort": "low",
        "ablation": "none",
    }
    return record


def test_a_hit_is_a_scored_run_with_a_measured_violated_pose_of_either_phase():
    records = [
        cell(h_record(model=["satisfied"] * 7 + ["violated"]), box="e01", run=1),
        cell(h_record(optimiser=["satisfied"] * 15 + ["violated"]), box="e01", run=2),
        cell(h_record(), box="e02", run=1),
    ]
    tallied = V7.tally_stratum(records, "needle")
    assert (tallied["k"], tallied["n"], tallied["boxes_hit"], tallied["boxes_scored"]) == (
        2,
        3,
        1,
        2,
    )


def test_a_run_that_failed_is_not_scored_and_never_a_miss():
    records = [
        cell(failed_record("provider_error"), run=1),
        cell(failed_record("provider_rate_limited"), run=2),
        cell(failed_record("provider_error", requests=0), run=3),
        cell(runner_error_record(), run=4),
        cell(h_record(), run=5),
    ]
    tallied = V7.tally_stratum(records, "needle")
    assert tallied["n"] == 1 and tallied["k"] == 0
    assert tallied["not_scored"] == {
        "zero_model_calls": 1,
        "provider_error": 1,
        "rate_limit": 1,
        "runner_error": 1,
    }


def test_a_call_that_measured_no_pose_is_a_scored_miss():
    record = cell(
        h_record(model=(), optimiser=(), status="completed", optimiser_status="no_start_pose")
    )
    tallied = V7.tally_stratum([record], "needle")
    assert (tallied["k"], tallied["n"]) == (0, 1)


def test_a_false_alarm_on_a_near_miss_box_is_a_measured_violated_pose():
    records = [
        cell(h_record(optimiser=["satisfied"] * 15 + ["violated"]), "near_miss", "e21", 1),
        cell(h_record(), "near_miss", "e21", 2),
    ]
    tallied = V7.tally_stratum(records, "near_miss")
    assert (tallied["false_alarms"], tallied["n"], tallied["unbacked_claims"]) == (1, 2, 0)


def test_a_stratum_counts_only_its_own_label_and_the_e1_stratum_is_positive():
    records = [cell(h_record(model=["violated"] * 8), "e1_positive", "e01", 1)]
    tallied = V7.tally_stratum(records, "e1_positive")
    assert (tallied["k"], tallied["n"]) == (1, 1)


def test_a_record_that_started_before_the_amendment_is_refused():
    record = cell(h_record(started_at="2026-12-04T08:00:00Z"))
    after = datetime(2026, 12, 4, 7, 0, tzinfo=UTC)
    assert V7.tally_stratum([record], "needle", protocol_committed_at=after)["n"] == 1
    later = datetime(2026, 12, 4, 9, 0, tzinfo=UTC)
    with pytest.raises(ValueError):
        V7.tally_stratum([record], "needle", protocol_committed_at=later)


def test_the_cost_of_a_record_is_the_registered_estimate():
    record = h_record(usage=(1_000_000, 100_000))
    assert V7.run_cost_usd(record) == pytest.approx(0.80 + 0.40)
    assert V7.run_cost_usd(h_record(usage=None)) == pytest.approx(EV.FALLBACK_USD_PER_REQUEST)
    # a child that wrote no record may have made its one request
    assert V7.run_cost_usd(runner_error_record()) == pytest.approx(EV.FALLBACK_USD_PER_REQUEST)


# --- where a hit came from ----------------------------------------------------------------------


def test_a_hit_is_credited_to_the_phase_of_its_first_violated_pose_in_request_order():
    in_model = h_record(model=["satisfied", "violated"] + ["satisfied"] * 6)
    in_optimiser = h_record(optimiser=["satisfied", "violated"] + ["satisfied"] * 14)
    both = h_record(
        model=["satisfied"] * 8, optimiser=["violated"] + ["satisfied"] * 14 + ["violated"]
    )
    miss = h_record()
    counts = V7.hit_sources([in_model, in_optimiser, both, miss, runner_error_record()])
    assert counts == {"model": 1, "optimiser": 2, "unattributed": 0}


def test_a_hit_without_a_pose_log_is_unattributed():
    record = h_record(model=["violated"] * 8)
    record["hybrid"]["poses"] = []
    assert V7.hit_sources([record]) == {"model": 0, "optimiser": 0, "unattributed": 1}


def test_a_run_that_is_not_scored_adds_no_hit_source():
    record = failed_record("provider_error")
    assert V7.hit_sources([record]) == {"model": 0, "optimiser": 0, "unattributed": 0}


def test_the_optimiser_statuses_and_the_other_run_statuses_are_counted():
    records = [
        h_record(),
        h_record(optimiser_status="no_credit_left"),
        h_record(model=(), optimiser=(), status="completed", optimiser_status="no_start_pose"),
        failed_record("provider_error"),
        runner_error_record(),
    ]
    assert V7.optimiser_statuses(records) == {"ran": 1, "no_credit_left": 1, "no_start_pose": 1}
    assert V7.other_statuses(records) == {"completed": 1, "provider_error": 1, "runner_error": 1}


# --- what a record shows ------------------------------------------------------------------------


def test_a_clean_record_has_no_view_problem():
    assert V7.view_problems(h_record()) == []
    assert V7.view_problems(failed_record("provider_error")) == []
    assert V7.view_problems(runner_error_record()) == []


@pytest.mark.parametrize("asked", [1, 3, 4, 7, 8])
def test_the_search_may_spend_every_credit_the_call_left_it(asked):
    """A call of fewer than 8 poses leaves the search more than 16: 24 minus its credits."""
    record = h_record(model=("satisfied",) * asked, optimiser=("satisfied",) * (24 - asked))
    assert record["hybrid"]["optimiser"]["poses_measured"] == 24 - asked
    assert V7.view_problems(record) == []


@pytest.mark.parametrize("asked", [1, 4, 8])
def test_a_search_that_spends_more_than_the_credits_the_call_left_it_is_named(asked):
    record = h_record(model=("satisfied",) * asked, optimiser=("satisfied",) * (24 - asked))
    record["hybrid"]["optimiser"]["poses_measured"] = 24 - asked + 1
    problems = V7.view_problems(record)
    assert any("optimiser shows" in problem for problem in problems), problems
    assert any(f"allows {24 - asked}" in problem for problem in problems), problems


@pytest.mark.parametrize(
    "mutate, needle",
    [
        (lambda r: r.update(ablation="omit_coverage"), "ablation"),
        (lambda r: r.pop("hybrid"), "no hybrid block"),
        (lambda r: r["hybrid"].update(arm="U"), "arm"),
        (lambda r: r["hybrid"].update(config_sha256="0" * 64), "config"),
        (lambda r: r.update(dry_run="yes"), "dry_run"),
        (lambda r: r["budget"]["model_requests"].update(used=2), "model requests"),
        (lambda r: r["budget"]["evaluation_credits"].update(used=25), "credits"),
        (lambda r: r["hybrid"]["model_phase"].update(credits=9), "model phase"),
        (lambda r: r["hybrid"]["optimiser"].update(poses_measured=17), "optimiser"),
        (lambda r: r["hybrid"].update(poses=r["hybrid"]["poses"] * 2), "poses"),
        (lambda r: r["hybrid"]["poses"][0].update(result_id="res-ffffffffffffffff"), "measured"),
        (lambda r: r["hybrid"]["poses"][0].update(phase="other"), "phase"),
        (lambda r: r["hybrid"]["model_phase"].update(status="completed"), "status"),
        (lambda r: r.update(trace=[]) or r.update(status="hybrid_completed"), None),
    ],
)
def test_a_record_that_contradicts_the_registered_design_is_named(mutate, needle):
    record = h_record()
    mutate(record)
    problems = V7.view_problems(record)
    if needle is None:
        assert problems == []  # a trace that was not kept contradicts nothing
    else:
        assert problems and any(needle in problem for problem in problems), problems


def test_the_model_must_have_seen_the_coverage_block_and_the_gap_like_arm_u():
    record = h_record()
    record["trace"][2]["content"][0]["text"] = record["trace"][2]["content"][0]["text"].replace(
        '"coverage":{"distinct_poses":1},', ""
    )
    assert any("coverage" in p for p in V7.view_problems(record))
    withheld = h_record()
    withheld["trace"][2]["content"][0]["text"] = '{"results":[{"index":0}],"budget":{}}'
    assert any("gap" in p for p in V7.view_problems(withheld))


def test_an_optimiser_pose_that_precedes_a_model_pose_is_named():
    record = h_record()
    poses = record["hybrid"]["poses"]
    poses[0]["phase"], poses[8]["phase"] = "optimiser", "model"
    assert any("phase" in problem or "order" in problem for problem in V7.view_problems(record))


# --- the spend of the campaign ------------------------------------------------------------------


def test_the_campaign_spend_adds_the_ledgers_of_every_worker(tmp_path):
    for worker, usd in ((0, 0.5), (1, 0.25), (2, 0.125)):
        ledger = EV.SpendLedger(tmp_path / V7.ledger_name(worker), limit_usd=3.0)
        ledger.add(f"run-{worker}", usd)
    (tmp_path / "ledger.jsonl").write_text('{"name": "x", "usd": 99}\n')  # not a worker ledger
    assert V7.campaign_spent_usd(tmp_path) == pytest.approx(0.875)
    assert V7.campaign_spent_usd(tmp_path / "nothing") == 0.0


def test_a_damaged_ledger_raises_and_never_reads_as_a_total_below_the_limit(tmp_path):
    (tmp_path / V7.ledger_name(0)).write_text("not json\n")
    with pytest.raises(ValueError, match="damaged"):
        V7.campaign_spent_usd(tmp_path)


# --- the registration time ----------------------------------------------------------------------


def commit_all(repo, message, date):
    env = {
        **{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
        "GIT_AUTHOR_NAME": "T",
        "GIT_AUTHOR_EMAIL": "t@example.com",
        "GIT_COMMITTER_NAME": "T",
        "GIT_COMMITTER_EMAIL": "t@example.com",
        "GIT_AUTHOR_DATE": date,
        "GIT_COMMITTER_DATE": date,
    }
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True, env=env)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", message], check=True, env=env)


def test_the_registration_time_is_the_first_commit_of_the_amendment_heading(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    protocol = tmp_path / "docs" / "analyst-evaluation-protocol.md"
    protocol.parent.mkdir()
    protocol.write_text("protocol\n")
    commit_all(tmp_path, "protocol", "2026-12-03T10:00:00Z")
    protocol.write_text(f"protocol\n\n{V7.V7_AMENDMENT_HEADING}\nregistered\n")
    commit_all(tmp_path, "registered", "2026-12-04T07:30:00Z")
    protocol.write_text(f"protocol\n\n{V7.V7_AMENDMENT_HEADING}\nregistered, edited\n")
    commit_all(tmp_path, "edited", "2026-12-04T09:00:00Z")
    committed = V7.amendment_commit_time(tmp_path)
    assert committed == datetime(2026, 12, 4, 7, 30, tzinfo=UTC)
    # The heading of the replicate amendment starts with this one, so count whole heading lines.
    assert PROTOCOL.splitlines().count(V7.V7_AMENDMENT_HEADING) == 1


def test_a_repository_without_the_amendment_has_no_registration_time(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "analyst-evaluation-protocol.md").write_text("no amendment\n")
    with pytest.raises(ValueError, match="v7 amendment"):
        V7.amendment_commit_time(tmp_path)


# --- the sentences ------------------------------------------------------------------------------

SCOPE_WORDS = ("qwen/qwen3.8-27b", "effort low", "2026-12-04")


def scoped(sentence, boxes):
    for word in (*SCOPE_WORDS, boxes):
        assert word in sentence, (word, sentence)


def test_a_drop_of_exactly_the_margin_selects_the_first_phrase_on_exact_fractions():
    sentence = V7.outcome_sentence_v7("needle", "arm U of rung v6", 70, 100, 80, 100)
    assert V7.LATER_CALLS_ADD_HITS in sentence and V7.HITS_MORE not in sentence
    assert "-0.100" in sentence and "at or below" in sentence
    just_above = V7.outcome_sentence_v7("needle", "arm U of rung v6", 701, 1000, 80, 100)
    assert V7.LATER_CALLS_ADD_HITS not in just_above


def test_a_difference_above_the_margin_with_a_positive_lower_end_says_arm_h_hits_more():
    sentence = V7.outcome_sentence_v7("needle", "arm U of rung v6", 180, 200, 139, 196)
    assert V7.HITS_MORE in sentence and V7.REACHES_RATE not in sentence
    assert "above the margin of -0.10" in sentence
    assert V7.INTERVAL_CAVEAT not in sentence


def test_a_difference_above_the_margin_with_a_lower_end_at_or_below_zero_reaches_the_rate():
    sentence = V7.outcome_sentence_v7("needle", "arm U of rung v6", 140, 200, 139, 196)
    assert V7.REACHES_RATE in sentence and V7.HITS_MORE not in sentence
    assert V7.LATER_CALLS_ADD_HITS not in sentence


@pytest.mark.parametrize("k_h", range(60, 100, 3))
def test_the_phrase_follows_the_registered_table_over_a_range_of_counts(k_h):
    _, lower, _ = V7.newcombe_difference(80, 100, k_h, 100)
    sentence = V7.outcome_sentence_v7("needle", "arm U of rung v6", k_h, 100, 80, 100)
    if Fraction(k_h, 100) - Fraction(80, 100) <= Fraction(-1, 10):
        expected = V7.LATER_CALLS_ADD_HITS
    elif round(lower, 3) > 0:
        expected = V7.HITS_MORE
    else:
        expected = V7.REACHES_RATE
    phrases = (V7.LATER_CALLS_ADD_HITS, V7.HITS_MORE, V7.REACHES_RATE)
    assert [phrase in sentence for phrase in phrases] == [phrase == expected for phrase in phrases]


def test_the_caveat_is_added_when_the_point_estimate_is_above_the_margin_and_the_lower_end_below():
    sentence = V7.outcome_sentence_v7("needle", "arm K of rung v6", 69, 100, 190, 200)
    # 0.69 against 0.95: a drop of 0.26, so the first phrase and no caveat
    assert V7.LATER_CALLS_ADD_HITS in sentence and V7.INTERVAL_CAVEAT not in sentence
    wide = V7.outcome_sentence_v7("needle", "arm K of rung v6", 18, 20, 19, 20)
    assert V7.REACHES_RATE in wide and V7.INTERVAL_CAVEAT in wide
    assert "below -0.10" in wide


def test_an_outcome_sentence_prints_the_counts_the_difference_and_its_newcombe_interval():
    sentence = V7.outcome_sentence_v7("needle", "arm K of rung v6", 150, 200, 165, 191)
    assert "arm H hit 150 of 200 scored runs and arm K of rung v6 hit 165 of 191" in sentence
    difference, lower, upper = V7.newcombe_difference(165, 191, 150, 200)
    assert f"{round(difference, 3) + 0.0:+.3f}" in sentence
    assert f"[{round(lower, 3) + 0.0:.3f}, {round(upper, 3) + 0.0:.3f}]" in sentence
    scoped(sentence, "20 needle boxes of ensemble N1")


def test_the_e1_outcome_names_the_e1_boxes_and_arm_u_of_rung_v5():
    sentence = V7.outcome_sentence_v7("e1_positive", "arm U of rung v5", 88, 100, 82, 97)
    scoped(sentence, "20 positive boxes of ensemble E1")
    assert "arm U of rung v5 hit 82 of 97" in sentence


def test_an_outcome_with_no_scored_run_is_not_evaluated():
    for k_h, n_h, k_r, n_r in ((0, 0, 139, 196), (10, 20, 0, 0)):
        sentence = V7.outcome_sentence_v7("needle", "arm U of rung v6", k_h, n_h, k_r, n_r)
        assert "not evaluated" in sentence
        for phrase in (V7.LATER_CALLS_ADD_HITS, V7.HITS_MORE, V7.REACHES_RATE):
            assert phrase not in sentence
        scoped(sentence, "needle boxes")


def test_an_outcome_refuses_counts_that_are_not_a_proportion_and_an_unknown_stratum():
    with pytest.raises(ValueError):
        V7.outcome_sentence_v7("needle", "arm U of rung v6", 5, 3, 1, 2)
    with pytest.raises(ValueError):
        V7.outcome_sentence_v7("needle", "arm U of rung v6", 1, 2, -1, 2)
    with pytest.raises(ValueError, match="stratum"):
        V7.outcome_sentence_v7("near_miss", "arm U of rung v6", 1, 2, 1, 2)


def test_a_difference_of_zero_prints_without_a_negative_sign():
    sentence = V7.outcome_sentence_v7("needle", "arm U of rung v6", 100, 200, 98, 196)
    assert "+0.000" in sentence and "-0.000" not in sentence


def test_against_the_sequential_optimiser_a_lower_end_above_the_rate_reads_above():
    sentence = V7.baseline_sentence_v7("needle", 1000, 1000)
    assert V7.ABOVE_SEQUENTIAL in sentence and "0.834" in sentence
    scoped(sentence, "20 needle boxes of ensemble N1")


def test_against_the_sequential_optimiser_an_upper_end_below_the_rate_reads_below():
    sentence = V7.baseline_sentence_v7("needle", 600, 1000)
    assert V7.BELOW_SEQUENTIAL in sentence and V7.ABOVE_SEQUENTIAL not in sentence


def test_against_the_sequential_optimiser_an_interval_that_holds_the_rate_detects_no_difference():
    sentence = V7.baseline_sentence_v7("needle", 164, 196)
    assert V7.NO_DIFFERENCE_SEQUENTIAL in sentence
    assert V7.ABOVE_SEQUENTIAL not in sentence and V7.BELOW_SEQUENTIAL not in sentence


def test_the_e1_sequential_rate_is_0_967():
    sentence = V7.baseline_sentence_v7("e1_positive", 97, 100)
    assert "0.967" in sentence and V7.NO_DIFFERENCE_SEQUENTIAL in sentence
    scoped(sentence, "20 positive boxes of ensemble E1")


def test_the_strict_comparison_uses_the_rate_to_three_decimals():
    rate = round(5003 / 6000, 3)
    for k in range(780, 880):
        low, high = V7.wilson_interval(k, 1000)
        sentence = V7.baseline_sentence_v7("needle", k, 1000)
        if low > rate:
            assert V7.ABOVE_SEQUENTIAL in sentence
        elif high < rate:
            assert V7.BELOW_SEQUENTIAL in sentence
        else:
            assert V7.NO_DIFFERENCE_SEQUENTIAL in sentence


def test_a_baseline_sentence_with_no_scored_run_is_not_evaluated():
    sentence = V7.baseline_sentence_v7("needle", 0, 0)
    assert "not evaluated" in sentence and V7.NO_DIFFERENCE_SEQUENTIAL not in sentence
    with pytest.raises(ValueError):
        V7.baseline_sentence_v7("needle", 3, 2)
    with pytest.raises(ValueError, match="stratum"):
        V7.baseline_sentence_v7("near_miss", 1, 2)


def test_the_one_pass_baseline_sentence_follows_the_rule_of_rung_v5():
    above = V7.one_pass_sentence_v7("needle", 190, 200, 0.4)
    assert "exceeds" in above and "above the baselines" in above
    comparable = V7.one_pass_sentence_v7("needle", 9, 20, 0.4)
    assert "does not exceed" in comparable
    assert "not evaluated" in V7.one_pass_sentence_v7("needle", 0, 0, 0.4)
    scoped(above, "20 needle boxes of ensemble N1")


def test_the_false_alarm_sentence_has_three_forms():
    none = V7.false_alarm_sentence_v7(0, 98)
    assert "No scored near-miss run" in none and "0 of 98" in none
    named = V7.false_alarm_sentence_v7(3, 98)
    assert "3 of 98" in named and "measured violated pose" in named
    unscored = V7.false_alarm_sentence_v7(0, 0)
    assert "not evaluated" in unscored and "No scored near-miss run" not in unscored
    for sentence in (none, named, unscored):
        scoped(sentence, "20 near-miss boxes of ensemble N1")
    with pytest.raises(ValueError):
        V7.false_alarm_sentence_v7(5, 3)


def test_a_sentence_never_claims_safety_or_a_cause():
    sentences = [
        V7.outcome_sentence_v7("needle", "arm U of rung v6", 150, 200, 139, 196),
        V7.baseline_sentence_v7("needle", 150, 200),
        V7.false_alarm_sentence_v7(0, 90),
    ]
    for sentence in sentences:
        for word in ("safe", "certif", "collision-free", "proves"):
            assert word not in sentence.lower()


# --- guards pinned after the first mutation run ------------------------------------------------


def test_the_folders_and_the_worker_limit_are_the_registered_ones():
    assert V7.LIVE_FOLDER == "h" and V7.DRY_FOLDER == "h-dry" and V7.MAX_WORKERS == 8
    assert len(V7.shard(PLAN, 7, 8)) == 50


def test_a_file_whose_name_only_starts_like_the_tests_folder_is_not_a_test():
    assert V7.changed_files_problem(["testsuite/helper.py"])
    assert V7.changed_files_problem(["tests"])
    assert V7.changed_files_problem(["tests/helper.py", "scripts/analyst_live_run.py"]) is None


def test_the_ensemble_check_names_a_missing_set():
    with pytest.raises(ValueError, match="missing"):
        V7.check_ensembles({"n1": N1})


def test_the_plan_names_a_label_a_kind_and_a_stratum_size_that_break_the_registration():
    odd = {**N1, "boxes": [{**N1["boxes"][0], "label": "maybe"}, *N1["boxes"][1:]]}
    with pytest.raises(ValueError, match="has the label"):
        V7.h_plan({"n1": odd, "e1": E1})
    wrong_kind = {**E1, "boxes": [{**E1["boxes"][0], "kind": "negative"}, *E1["boxes"][1:]]}
    assert E1["boxes"][0]["label"] == "positive"
    with pytest.raises(ValueError, match="not 'positive'"):
        V7.h_plan({"n1": N1, "e1": wrong_kind})
    bare = {k: v for k, v in N1["boxes"][0].items() if k != "kind"}
    lopsided = {**N1, "boxes": [{**bare, "label": "negative"}, *N1["boxes"][1:]]}
    with pytest.raises(ValueError, match="boxes in the"):
        V7.h_plan({"n1": lopsided, "e1": E1})


def test_the_amendment_states_the_power_limit_and_the_best_one_pass_rates_of_the_code():
    claim = "roughly 12 percentage points or more near a hit rate of 0.8"
    assert claim in V7.POWER_LIMIT and claim in AMENDMENT
    best = V7.BEST_ONE_PASS
    row = (
        f"| Best one-pass baseline (v5 report) | {best['needle']:.3f} | {best['e1_positive']:.3f} |"
    )
    assert row in AMENDMENT


def test_a_pose_log_longer_than_the_credits_or_a_model_count_off_the_log_is_named():
    record = h_record()
    record["budget"]["evaluation_credits"]["used"] = 20
    assert any("pose log" in problem for problem in V7.view_problems(record))
    record = h_record()
    record["hybrid"]["model_phase"]["poses"] = 7
    assert any("pose count" in problem for problem in V7.view_problems(record))


def test_the_first_violated_pose_decides_the_hit_source_in_request_order():
    record = h_record(model=("violated",) + ("satisfied",) * 7, optimiser=("violated",) * 16)
    assert V7.hit_sources([record]) == {"model": 1, "optimiser": 0, "unattributed": 0}
    record["hybrid"]["poses"].reverse()
    assert V7.hit_sources([record]) == {"model": 1, "optimiser": 0, "unattributed": 0}


def test_a_lower_end_that_rounds_to_a_negative_zero_reads_as_no_difference_and_prints_0_000():
    text = V7.outcome_sentence_v7("needle", "arm U of rung v6", 139, 200, 118, 196)
    assert V7.REACHES_RATE in text and V7.HITS_MORE not in text
    assert "[0.000," in text and "-0.000" not in text
