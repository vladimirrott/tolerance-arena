# SPDX-License-Identifier: EUPL-1.2
"""The report of the v7 replicate campaign (scripts/make_evaluation_report_v7_replicate.py).

The report is computed offline from the records of both campaigns and the two ensembles. These
tests build constructed records for the planned runs of the committed ensembles with the builders of
tests/test_evaluation_report_v7.py, and give the replicate records the campaign entry that the
runner writes. No provider call and no kernel are involved, and the oracle check of the ensemble
loader is replaced by a plain JSON read except in the one test that runs it.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import pytest
import test_evaluation_report_v7 as base
from hybrid_records import h_record

ROOT = Path(__file__).resolve().parents[1]


def load_module(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


RR = load_module("make_evaluation_report_v7_replicate")
V7 = RR.V7
REP = RR.REP
REPORT = RR.REPORT
PLAN = base.PLAN
ENSEMBLES = base.ENSEMBLES
SHA = base.SHA


@pytest.fixture(autouse=True)
def fast_ensemble_loader(monkeypatch):
    def read(path):
        return json.loads(Path(path).read_text(encoding="utf-8"))

    monkeypatch.setattr(RR.REPORT.GEN, "load", read)
    monkeypatch.setattr(REPORT.GEN, "load", read)


def write_rep(folder, plan, chooser, *, mark="replicate"):
    """Write the records that ``chooser`` gives, each with the campaign entry of the replicate."""
    folder.mkdir(parents=True, exist_ok=True)
    for run in plan:
        record = chooser(run)
        if record is None:
            continue
        data = base.stored(run, record)
        if mark is not None:
            data["evaluation_cell"]["campaign"] = mark
        (folder / f"{run['name']}.json").write_text(json.dumps(data), encoding="utf-8")


def hits(counts, **kwargs):
    return base.hits_chooser(counts, **kwargs)


def load_both(root, v7_hits=None, rep_hits=None, *, rep_plan=None, v7_plan=None):
    """Write the two folders under ``root`` and load them the way the report does."""
    if v7_hits is not None:
        base.write_records(root / "h", PLAN if v7_plan is None else v7_plan, hits(v7_hits))
    if rep_hits is not None:
        write_rep(root / "h-rep", PLAN if rep_plan is None else rep_plan, hits(rep_hits))
    return RR.load_both(ENSEMBLES, root)


def render(loaded, **kwargs):
    return RR.render(*loaded, **kwargs)


V7_HITS = {"needle": 160, "e1_positive": 90, "near_miss": 0}
REP_HITS = {"needle": 170, "e1_positive": 85, "near_miss": 1}


def both_report(tmp_path, v7_hits=None, rep_hits=None, **kwargs):
    loaded = load_both(
        tmp_path,
        V7_HITS if v7_hits is None else v7_hits,
        REP_HITS if rep_hits is None else rep_hits,
    )
    return render(loaded, **kwargs)


# --- loading: the campaigns never share a folder ------------------------------------------------


def test_the_v7_loader_still_reads_v7_records_without_a_campaign_entry(tmp_path):
    base.write_records(tmp_path, PLAN[:3], hits(None))
    assert len(REPORT.load_h(ENSEMBLES, tmp_path, label="h")["present"]) == 3


def test_the_v7_loader_refuses_a_record_that_carries_a_campaign_entry(tmp_path):
    write_rep(tmp_path, PLAN[:1], hits(None))
    with pytest.raises(ValueError, match="campaign entry 'replicate'"):
        REPORT.load_h(ENSEMBLES, tmp_path, label="assets/evaluation/v7/h")


def test_the_replicate_loader_reads_replicate_records_and_lists_the_missing_runs(tmp_path):
    write_rep(tmp_path, PLAN[:4], hits(None))
    loaded = REPORT.load_h(ENSEMBLES, tmp_path, label="h-rep", campaign=REP.campaign("replicate"))
    assert len(loaded["present"]) == 4 and len(loaded["missing"]) == 396


def test_the_replicate_loader_refuses_a_record_without_the_campaign_entry(tmp_path):
    base.write_records(tmp_path, PLAN[:1], hits(None))
    with pytest.raises(ValueError, match="not a replicate record"):
        REPORT.load_h(ENSEMBLES, tmp_path, label="h-rep", campaign=REP.campaign("replicate"))


def test_the_replicate_loader_refuses_another_campaign_entry(tmp_path):
    write_rep(tmp_path, PLAN[:1], hits(None), mark="v7")
    with pytest.raises(ValueError, match="not a replicate record"):
        REPORT.load_h(ENSEMBLES, tmp_path, label="h-rep", campaign=REP.campaign("replicate"))


def test_load_both_reads_the_two_folders_and_names_them(tmp_path):
    v7, rep = load_both(tmp_path, V7_HITS, {"needle": 1}, rep_plan=PLAN[:5])
    assert len(v7["present"]) == 400 and len(rep["present"]) == 5
    assert v7["label"].endswith("/h") and rep["label"].endswith("/h-rep")
    assert RR.DEFAULT_RECORDS_ROOT == Path("assets/evaluation/v7")


def test_load_both_refuses_a_replicate_record_in_the_v7_folder(tmp_path):
    write_rep(tmp_path / "h", PLAN[:1], hits(None))
    with pytest.raises(ValueError, match="campaign entry"):
        RR.load_both(ENSEMBLES, tmp_path)


def test_load_both_refuses_a_v7_record_in_the_replicate_folder(tmp_path):
    base.write_records(tmp_path / "h-rep", PLAN[:1], hits(None))
    with pytest.raises(ValueError, match="not a replicate record"):
        RR.load_both(ENSEMBLES, tmp_path)


def test_load_both_refuses_a_dry_run_record_and_a_stale_raw_file_in_either_folder(tmp_path):
    write_rep(tmp_path / "h-rep", PLAN[:1], hits(None, dry_run=True))
    with pytest.raises(ValueError, match="dry run"):
        RR.load_both(ENSEMBLES, tmp_path)
    (tmp_path / "h-rep" / f"{PLAN[0]['name']}.json").unlink()
    (tmp_path / "h").mkdir()
    (tmp_path / "h" / f".raw-{PLAN[1]['name']}.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="stale raw file"):
        RR.load_both(ENSEMBLES, tmp_path)


def test_a_missing_folder_holds_no_record(tmp_path):
    v7, rep = RR.load_both(ENSEMBLES, tmp_path)
    assert v7["records"] == {} and rep["records"] == {} and len(rep["missing"]) == 400


# --- the report without a replicate record ------------------------------------------------------


def test_a_report_without_replicate_records_says_so_and_reads_every_reading_as_not_evaluated(
    tmp_path,
):
    text = render(load_both(tmp_path, V7_HITS, None))
    assert text.startswith("# Analyst evaluation, rung v7, replicate campaign\n")
    assert "400 of 400 planned runs have a record in" in text and "(v7 campaign)" in text
    assert "0 of 400 planned runs have a record in" in text and "(replicate campaign)" in text
    assert "No replicate record exists yet" in text
    for stratum, boxes in (
        ("needle", "the 20 needle boxes of ensemble N1"),
        ("near_miss", "the 20 near-miss boxes of ensemble N1"),
        ("e1_positive", "the 20 positive boxes of ensemble E1"),
    ):
        assert f"{REP.READING_NAME[stratum]} on {boxes} is not evaluated" in text
    assert "difference replicate minus v7: not evaluated, a side has no scored run" in text
    for phrase in (REP.replicates_phrase("needle"), REP.does_not_replicate_phrase("needle")):
        assert phrase not in text


def test_a_report_with_no_record_at_all_still_renders_every_section(tmp_path):
    text = render(load_both(tmp_path))
    assert "0 of 400 planned runs have a record" in text
    for title in ("## Registration", "## Records", "## Results", "## Limits", "## Reproduce"):
        assert title in text
    assert "no run yet" in text


# --- the side-by-side blocks and the sentences --------------------------------------------------


def test_the_headline_block_puts_the_two_campaigns_side_by_side_with_the_difference(tmp_path):
    text = both_report(tmp_path)
    low1, high1 = V7.wilson_interval(160, 200)
    low2, high2 = V7.wilson_interval(170, 200)
    difference, lower, upper = V7.newcombe_difference(160, 200, 170, 200)
    assert "needle hit rate, hits over scored runs" in text
    assert (
        f"v7 campaign: 160 of 200 scored runs, rate 0.800 (Wilson 95% [{low1:.3f}, {high1:.3f}])"
    ) in text
    assert (
        "replicate campaign: 170 of 200 scored runs, rate 0.850 "
        f"(Wilson 95% [{low2:.3f}, {high2:.3f}])"
    ) in text
    assert (
        f"difference replicate minus v7: {difference:+.3f} "
        f"(Newcombe 95% [{lower:.3f}, {upper:.3f}])"
    ) in text


def test_the_headline_reading_is_the_sentence_of_the_code_with_its_label(tmp_path):
    text = both_report(tmp_path)
    sentence = REP.replication_sentence("needle", 170, 200, 160, 200)
    assert f"Headline reading. {sentence}" in text
    assert REP.replicates_phrase("needle") in text


def test_the_other_readings_are_labelled_secondary_and_use_the_same_rule(tmp_path):
    text = both_report(tmp_path)
    for stratum, counts in (
        ("e1_positive", (85, 100, 90, 100)),
        ("near_miss", (1, 100, 0, 100)),
    ):
        assert f"Secondary reading. {REP.replication_sentence(stratum, *counts)}" in text
    assert text.count("Headline reading.") == 1 and text.count("Secondary reading.") == 2


def test_the_near_miss_block_counts_false_alarms(tmp_path):
    text = both_report(tmp_path)
    assert "near-miss false alarm rate, false alarms over scored runs" in text
    assert "v7 campaign: 0 of 100 scored runs, rate 0.000" in text
    assert "replicate campaign: 1 of 100 scored runs, rate 0.010" in text


def test_a_failed_run_is_not_scored_and_leaves_the_counts_of_scored_runs(tmp_path):
    def with_failure(run):
        if run["name"] == PLAN[0]["name"]:
            return base.failed_record("provider_error")
        return h_record(box=run["box"], optimiser=["satisfied"] * 15 + ["violated"])

    base.write_records(tmp_path / "h", PLAN, hits(V7_HITS))
    write_rep(tmp_path / "h-rep", PLAN, with_failure)
    text = render(RR.load_both(ENSEMBLES, tmp_path))
    assert "replicate campaign: 199 of 199 scored runs, rate 1.000" in text
    assert "not scored: zero_model_calls=0 provider_error=1" in text


def test_both_tally_blocks_of_the_runner_log_appear_under_their_campaign(tmp_path):
    loaded = load_both(tmp_path, V7_HITS, REP_HITS)
    text = render(loaded)
    for stratum in V7.STRATA:
        planned = sum(1 for run in PLAN if run["stratum"] == stratum)
        for side in (0, 1):
            block = REPORT.arm_block(
                stratum, REPORT.stratum_records(loaded[side], stratum), planned=planned
            )
            assert block in text
    assert text.count("\nv7 campaign\narm H (one model call") == 3
    assert text.count("\nreplicate campaign\narm H (one model call") == 3


def test_the_replicate_comparison_sentences_are_those_of_the_v7_report_for_the_replicate_counts(
    tmp_path,
):
    text = both_report(tmp_path)
    prefix = "Replicate campaign: "
    for name, k_ref, n_ref in V7.REFERENCES["needle"]:
        assert prefix + V7.outcome_sentence_v7("needle", name, 170, 200, k_ref, n_ref) in text
    assert prefix + V7.baseline_sentence_v7("needle", 170, 200) in text
    assert prefix + V7.one_pass_sentence_v7("needle", 170, 200, V7.BEST_ONE_PASS["needle"]) in text
    name, k_ref, n_ref = V7.REFERENCES["e1_positive"][0]
    assert prefix + V7.outcome_sentence_v7("e1_positive", name, 85, 100, k_ref, n_ref) in text
    assert prefix + V7.baseline_sentence_v7("e1_positive", 85, 100) in text
    assert (
        prefix + V7.one_pass_sentence_v7("e1_positive", 85, 100, V7.BEST_ONE_PASS["e1_positive"])
        in text
    )
    assert prefix + V7.false_alarm_sentence_v7(1, 100) in text


def test_the_v7_comparison_sentences_stay_on_the_v7_page(tmp_path):
    text = both_report(tmp_path)
    name, k_ref, n_ref = V7.REFERENCES["needle"][0]
    assert V7.outcome_sentence_v7("needle", name, 160, 200, k_ref, n_ref) not in text
    assert V7.baseline_sentence_v7("needle", 160, 200) not in text
    assert V7.false_alarm_sentence_v7(0, 100) not in text


def test_no_count_rate_or_interval_pools_the_two_campaigns(tmp_path):
    text = both_report(tmp_path)
    for k1, n1, k2, n2 in ((160, 200, 170, 200), (90, 100, 85, 100)):
        assert f"{k1 + k2} of {n1 + n2}" not in text
        pooled_low, pooled_high = V7.wilson_interval(k1 + k2, n1 + n2)
        assert f"[{pooled_low:.3f}, {pooled_high:.3f}]" not in text
    assert "The two campaigns are not pooled." in text


def test_each_campaign_cost_and_request_count_is_stated_apart(tmp_path):
    text = both_report(tmp_path)
    assert "The v7 records hold 400 model requests and" in text
    assert "The replicate records hold 400 model requests and" in text


# --- the registration section -------------------------------------------------------------------


def test_the_registration_names_both_headings_the_tag_the_boxes_the_margin_and_the_limit(tmp_path):
    text = both_report(tmp_path)
    assert f'"{REP.REPLICATE_AMENDMENT_HEADING}"' in text
    assert f'"{V7.V7_AMENDMENT_HEADING}"' in text
    assert "Both campaigns run the code of the tag `eval-v7`, child of `eval-v6`" in text
    assert f"commit `{SHA}`" in text
    assert V7.SET_FILE_SHA256["n1"] in text and V7.SET_FILE_SHA256["e1"] in text
    assert V7.CONFIG_SHA256 in text
    assert "differ by less than 0.10 (10 percentage points), on either side" in text
    assert "3.00 USD for the replicate alone" in text
    assert "`replication_sentence` in `scripts/analyst_eval_v7_replicate.py`" in text


def test_campaigns_that_ran_other_code_than_each_other_are_flagged(tmp_path):
    base.write_records(tmp_path / "h", PLAN[:2], hits(None))
    write_rep(tmp_path / "h-rep", PLAN[:2], hits(None))
    path = tmp_path / "h-rep" / f"{PLAN[1]['name']}.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    record["rung_sha"] = "e" * 40
    path.write_text(json.dumps(record), encoding="utf-8")
    text = render(RR.load_both(ENSEMBLES, tmp_path))
    assert "did not all run the same code" in text and "e" * 40 in text


def test_one_commit_for_both_campaigns_is_not_flagged(tmp_path):
    text = both_report(tmp_path)
    assert "did not all run the same code" not in text


def test_the_run_dates_of_each_campaign_are_listed(tmp_path):
    text = both_report(tmp_path)
    assert "Runs started: v7 2026-12-04, replicate 2026-12-04." in text


def test_a_report_with_missing_replicate_runs_lists_the_first_ones(tmp_path):
    text = render(load_both(tmp_path, V7_HITS, {"needle": 2}, rep_plan=PLAN[:3]))
    assert f"Replicate runs without a record: {PLAN[3]['name']}" in text and "and 392 more." in text
    assert "- needle boxes (N1): v7 200 of 200, replicate 3 of 200 planned runs." in text


def test_the_registration_time_refuses_a_replicate_record_that_started_before_the_amendment(
    tmp_path,
):
    base.write_records(tmp_path / "h", PLAN[:1], hits(None, started_at="2026-12-04T09:00:00Z"))
    write_rep(tmp_path / "h-rep", PLAN[:1], hits(None, started_at="2026-12-04T11:00:00Z"))
    loaded = RR.load_both(ENSEMBLES, tmp_path)
    v7_at = datetime(2026, 12, 4, 8, 0, tzinfo=UTC)
    ok = render(
        loaded, v7_committed_at=v7_at, rep_committed_at=datetime(2026, 12, 4, 10, tzinfo=UTC)
    )
    assert "every replicate record started after it" in ok
    assert "every record started after it" in ok
    with pytest.raises(ValueError, match="precedes"):
        render(
            loaded, v7_committed_at=v7_at, rep_committed_at=datetime(2026, 12, 4, 12, tzinfo=UTC)
        )


def test_the_v7_registration_time_still_refuses_a_v7_record_that_started_before_it(tmp_path):
    base.write_records(tmp_path / "h", PLAN[:1], hits(None, started_at="2026-12-04T09:00:00Z"))
    loaded = RR.load_both(ENSEMBLES, tmp_path)
    with pytest.raises(ValueError, match="precedes"):
        render(loaded, v7_committed_at=datetime(2026, 12, 4, 10, tzinfo=UTC))


# --- the limits ---------------------------------------------------------------------------------


def test_the_limits_state_the_late_registration_the_one_draw_and_the_edge_of_the_margin(tmp_path):
    text = both_report(tmp_path)
    limits = text.split("## Limits", 1)[1].split("## Reproduce", 1)[0]
    assert "registered after the v7 results are known" in limits
    assert "one more draw" in limits
    assert "treat the runs on one box as independent" in limits
    assert V7.POWER_LIMIT in limits
    assert "no safety, certification or collision-free statement" in limits


def test_the_edge_of_the_margin_is_computed_from_the_v7_count_and_compared_with_arm_k(tmp_path):
    text = both_report(tmp_path, v7_hits={"needle": 190, "e1_positive": 90, "near_miss": 0})
    edge = 190 / 200 - 0.10
    assert f"admits a replicate rate down to {edge:.3f}" in text
    assert "below arm K of rung v6 (165 of 191, 0.864)" in text


def test_the_edge_sentence_is_left_out_when_the_edge_is_not_below_arm_k(tmp_path):
    text = both_report(tmp_path, v7_hits={"needle": 200, "e1_positive": 90, "near_miss": 0})
    edge = 200 / 200 - 0.10
    assert f"admits a replicate rate down to {edge:.3f}" in text
    assert "below arm K of rung v6" not in text


def test_the_edge_sentence_is_left_out_when_the_v7_campaign_has_no_scored_run(tmp_path):
    text = render(load_both(tmp_path, None, REP_HITS))
    assert "admits a replicate rate down to" not in text


# --- the whole page -----------------------------------------------------------------------------


def test_the_report_is_deterministic_and_free_of_dashes_and_safety_words(tmp_path):
    loaded = load_both(tmp_path, V7_HITS, REP_HITS)
    text = render(loaded)
    assert render(loaded) == text
    assert text.endswith("\n") and not text.endswith("\n\n")
    assert "—" not in text and "–" not in text
    for word in ("SAFE", "CERTIFIED", "COLLISION_FREE", "proves"):
        assert word not in text


def test_the_reproduce_section_names_the_script_the_test_and_the_runner_switch(tmp_path):
    text = both_report(tmp_path)
    assert ".venv/bin/python scripts/make_evaluation_report_v7_replicate.py --repo ." in text
    assert "tests/test_evaluation_report_v7_replicate.py" in text
    assert "--campaign replicate" in text


# --- the command line ---------------------------------------------------------------------------


def run_report(tmp_path, *, repo=None, extra=()):
    paths = {}
    for set_id in ("n1", "e1"):
        path = tmp_path / f"{set_id}.json"
        path.write_text(json.dumps(ENSEMBLES[set_id], indent=1) + "\n", encoding="utf-8")
        paths[set_id] = path
    argv = [
        "--n1",
        str(paths["n1"]),
        "--e1",
        str(paths["e1"]),
        "--records-root",
        str(tmp_path),
        "--out",
        str(tmp_path / "out" / "report.md"),
    ]
    if repo is not None:
        argv += ["--repo", str(repo)]
    return RR.main(argv + list(extra))


def make_protocol_repo(tmp_path, v7_committed, rep_committed=None):
    repo = tmp_path / "repo"
    (repo / "docs").mkdir(parents=True)
    text = f"protocol\n\n{V7.V7_AMENDMENT_HEADING}\nregistered\n"
    protocol = repo / "docs" / "analyst-evaluation-protocol.md"
    protocol.write_text(text, encoding="utf-8")

    def commit(date, message):
        env = {
            **{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
            "GIT_AUTHOR_NAME": "T",
            "GIT_AUTHOR_EMAIL": "t@example.com",
            "GIT_COMMITTER_NAME": "T",
            "GIT_COMMITTER_EMAIL": "t@example.com",
            "GIT_AUTHOR_DATE": date,
            "GIT_COMMITTER_DATE": date,
        }
        if not (repo / ".git").exists():
            subprocess.run(["git", "init", "-q", str(repo)], check=True, env=env)
        for args in (("add", "."), ("commit", "-q", "-m", message)):
            subprocess.run(
                ["git", "-C", str(repo), *args], check=True, capture_output=True, env=env
            )

    commit(v7_committed, "register v7")
    if rep_committed is not None:
        protocol.write_text(
            text + f"\n{REP.REPLICATE_AMENDMENT_HEADING}\nregistered\n", encoding="utf-8"
        )
        commit(rep_committed, "register the replicate")
    return repo


def test_the_defaults_name_the_registered_paths():
    assert RR.DEFAULT_OUT == Path("docs/analyst-evaluation-v7-replicate.md")
    assert RR.DEFAULT_RECORDS_ROOT == Path("assets/evaluation/v7")


def test_main_writes_the_report_when_no_record_exists_and_needs_no_git(tmp_path, capsys):
    assert run_report(tmp_path, repo=tmp_path / "not-a-repository") == 0
    text = (tmp_path / "out" / "report.md").read_text(encoding="utf-8")
    assert "0 of 400 planned runs have a record" in text
    assert "wrote " in capsys.readouterr().out


def test_main_is_byte_deterministic_and_reads_the_folders_h_and_h_rep(tmp_path):
    base.write_records(tmp_path / "h", PLAN[:20], hits({"needle": 7}))
    write_rep(tmp_path / "h-rep", PLAN[:20], hits({"needle": 9}))
    repo = make_protocol_repo(tmp_path, "2026-12-04T07:00:00Z", "2026-12-04T08:00:00Z")
    assert run_report(tmp_path, repo=repo) == 0
    first = (tmp_path / "out" / "report.md").read_bytes()
    assert run_report(tmp_path, repo=repo) == 0
    assert (tmp_path / "out" / "report.md").read_bytes() == first
    assert b"v7 campaign: 7 of 20 scored runs" in first
    assert b"replicate campaign: 9 of 20 scored runs" in first
    assert b"every replicate record started after it" in first


def test_main_needs_only_the_v7_amendment_when_no_replicate_record_exists(tmp_path):
    base.write_records(tmp_path / "h", PLAN[:2], hits(None))
    repo = make_protocol_repo(tmp_path, "2026-12-04T07:00:00Z")
    assert run_report(tmp_path, repo=repo) == 0


def test_main_refuses_replicate_records_when_the_amendment_has_no_commit(tmp_path, capsys):
    write_rep(tmp_path / "h-rep", PLAN[:1], hits(None))
    repo = make_protocol_repo(tmp_path, "2026-12-04T07:00:00Z")
    assert run_report(tmp_path, repo=repo) == 2
    assert "replicate amendment" in capsys.readouterr().out
    assert not (tmp_path / "out").exists()


def test_main_refuses_v7_records_when_the_v7_amendment_has_no_commit(tmp_path, capsys):
    base.write_records(tmp_path / "h", PLAN[:1], hits(None))
    repo = tmp_path / "repo"
    (repo / "docs").mkdir(parents=True)
    (repo / "docs" / "analyst-evaluation-protocol.md").write_text("protocol\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    assert run_report(tmp_path, repo=repo) == 2
    assert "v7 amendment" in capsys.readouterr().out


def test_main_refuses_a_replicate_record_that_started_before_its_amendment(tmp_path, capsys):
    write_rep(tmp_path / "h-rep", PLAN[:2], hits(None, started_at="2026-12-04T08:00:00Z"))
    repo = make_protocol_repo(tmp_path, "2026-12-04T07:00:00Z", "2026-12-04T09:00:00Z")
    assert run_report(tmp_path, repo=repo) == 2
    assert "precedes" in capsys.readouterr().out and not (tmp_path / "out").exists()


def test_main_refuses_a_mix_of_the_campaigns_and_writes_nothing(tmp_path, capsys):
    write_rep(tmp_path / "h", PLAN[:1], hits(None))
    assert run_report(tmp_path, repo=tmp_path / "not-a-repository") == 2
    assert "campaign entry" in capsys.readouterr().out
    assert not (tmp_path / "out").exists()


def test_main_refuses_boxes_that_are_not_the_registered_ones(tmp_path, capsys):
    moved = {**ENSEMBLES["n1"], "seed": 1}
    n1 = tmp_path / "moved.json"
    n1.write_text(json.dumps(moved), encoding="utf-8")
    argv = ["--n1", str(n1), "--out", str(tmp_path / "x" / "r.md")]
    assert RR.main(argv) == 2
    assert "not the registered ones" in capsys.readouterr().out


def test_main_refuses_a_missing_ensemble_file(tmp_path, capsys):
    argv = ["--n1", str(tmp_path / "gone.json"), "--out", str(tmp_path / "x" / "r.md")]
    assert RR.main(argv) == 2
    assert "!! " in capsys.readouterr().out


# --- the book summary ---------------------------------------------------------------------------


def test_the_book_summary_lists_the_replicate_page_after_the_v7_page():
    summary = (ROOT / "docs" / "SUMMARY.md").read_text(encoding="utf-8").splitlines()
    v7 = "- [Analyst evaluation, rung v7, the hybrid](analyst-evaluation-v7.md)"
    replicate = "- [Analyst evaluation, rung v7, replicate](analyst-evaluation-v7-replicate.md)"
    assert summary.count(replicate) == 1
    assert summary.index(replicate) == summary.index(v7) + 1


def test_the_ensemble_loader_of_the_report_runs_the_oracle_check(monkeypatch):
    calls = []

    def check(path):
        calls.append(Path(path).name)
        return json.loads(Path(path).read_text(encoding="utf-8"))

    monkeypatch.setattr(RR.REPORT.GEN, "load", check)
    loaded = RR.load_ensembles({"n1": base.N1_PATH, "e1": base.E1_PATH})
    assert calls == ["ensemble.json", "ensemble.json"] and set(loaded) == {"n1", "e1"}
