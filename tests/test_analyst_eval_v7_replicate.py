# SPDX-License-Identifier: EUPL-1.2
"""The pure part of the v7 replicate campaign (scripts/analyst_eval_v7_replicate.py).

Registered in "Amendment 2026-12-04: rung v7, replicate campaign" of
docs/analyst-evaluation-protocol.md. The tests check the constants against that text, the campaign
entry of a record, the registration time and the sentence that says whether the needle hit rate of
the replicate is within the margin of the v7 campaign. No test spends quota or starts a kernel.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
from datetime import UTC, datetime
from fractions import Fraction
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def load_module(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


REP = load_module("analyst_eval_v7_replicate")
V7 = load_module("analyst_eval_v7")
PROTOCOL = (ROOT / "docs" / "analyst-evaluation-protocol.md").read_text(encoding="utf-8")
AMENDMENT = PROTOCOL[PROTOCOL.index(REP.REPLICATE_AMENDMENT_HEADING) :]
FLAT = " ".join(AMENDMENT.split())  # the protocol wraps its lines, a phrase may span two of them


# --- the registration text ----------------------------------------------------------------------


def test_the_heading_is_a_whole_line_of_the_protocol_and_starts_with_the_v7_heading():
    assert REP.REPLICATE_AMENDMENT_HEADING == "## Amendment 2026-12-04: rung v7, replicate campaign"
    assert PROTOCOL.splitlines().count(REP.REPLICATE_AMENDMENT_HEADING) == 1
    assert REP.REPLICATE_AMENDMENT_HEADING.startswith(V7.V7_AMENDMENT_HEADING)


def test_the_replicate_amendment_is_the_last_section_of_the_protocol():
    assert PROTOCOL.index(V7.V7_AMENDMENT_HEADING) < PROTOCOL.index(REP.REPLICATE_AMENDMENT_HEADING)
    later = [line for line in AMENDMENT.splitlines()[1:] if line.startswith("## ")]
    assert later == []


def test_the_folders_the_limit_and_the_margin_are_the_registered_ones():
    assert (REP.REPLICATE_LIVE_FOLDER, REP.REPLICATE_DRY_FOLDER) == ("h-rep", "h-rep-dry")
    assert "`assets/evaluation/v7/h-rep`" in AMENDMENT and "`h-rep-dry`" in AMENDMENT
    assert REP.TOTAL_LIMIT_USD == V7.TOTAL_LIMIT_USD == 3.0
    assert "3 USD for the replicate alone" in FLAT
    assert REP.MARGIN == V7.MARGIN == 0.10
    assert "The margin is 0.10, the margin of the v7 amendment" in FLAT
    assert REP.CAMPAIGN_KEY == "campaign" and '"campaign": "replicate"' in AMENDMENT


def test_the_amendment_fixes_the_same_code_prompt_settings_boxes_and_counts_as_v7():
    for fixed in (
        V7.PROMPT_SHA256,
        V7.CONFIG_SHA256,
        "`eval-v7`",
        "qwen/qwen3.8-27b",
        "temperature 0.2",
        "reasoning effort `low`",
        "200 needle runs (10 per box), 100 near-miss runs (5 per box) and 100 E1 positive runs",
    ):
        assert fixed in FLAT, fixed
    assert V7.V7_RUNS_IN_ALL == 400 and "400 runs" in AMENDMENT
    assert "generation seed 20261206" in AMENDMENT and "generation seed 20261205" in AMENDMENT


def test_the_amendment_names_the_commit_that_every_v7_record_names():
    shas = set()
    for path in (ROOT / "assets" / "evaluation" / "v7" / "h").glob("v7-*.json"):
        shas.add(json.loads(path.read_text(encoding="utf-8"))["rung_sha"])
    assert len(shas) == 1
    assert shas <= set(re.findall(r"`([0-9a-f]{40})`", AMENDMENT))


def test_the_amendment_states_the_reading_and_the_two_sentences_of_the_code():
    assert "not pooled" in AMENDMENT
    assert "`replication_sentence` in `scripts/analyst_eval_v7_replicate.py`" in AMENDMENT
    assert f'"{REP.replicates_phrase("needle")}"' in FLAT
    assert f'"{REP.does_not_replicate_phrase("needle")}"' in FLAT
    assert f'"{REP.CAVEAT_BEYOND}"' in FLAT and f'"{REP.CAVEAT_INSIDE}"' in FLAT


def test_the_amendment_states_that_the_campaigns_never_share_a_folder_or_a_count():
    assert (
        "A run of one campaign refuses a folder that holds a record of the other campaign." in FLAT
    )
    assert (
        "`scripts/make_evaluation_report_v7.py` refuses a record that carries the campaign entry"
        in FLAT
    )
    assert "No count, rate or interval of any page adds a v7 record to a replicate record." in FLAT
    assert "`--campaign replicate`" in FLAT and "(the default is `v7`)" in FLAT


def test_the_amendment_threshold_for_200_scored_runs_follows_from_the_stored_v7_count():
    k_v7, n_v7 = 186, 199
    assert f"{k_v7} of {n_v7}" in FLAT
    within = [
        k for k in range(201) if abs(Fraction(k, 200) - Fraction(k_v7, n_v7)) < Fraction(1, 10)
    ]
    assert min(within) == 167 and max(within) == 200
    assert (
        "replicates at 167 hits or more (0.835) and does not replicate at 166 hits or fewer" in FLAT
    )
    assert "(165 of 191, 0.864)" in FLAT and round(165 / 191, 3) == 0.864


def test_the_stored_v7_records_give_the_counts_that_the_amendment_states():
    tallied = {"needle": [0, 0], "near_miss": [0, 0], "e1_positive": [0, 0]}
    records = {"needle": [], "near_miss": [], "e1_positive": []}
    folder = ROOT / "assets" / "evaluation" / "v7" / "h"
    n1 = json.loads((ROOT / V7.SET_FILES["n1"]).read_text(encoding="utf-8"))
    e1 = json.loads((ROOT / V7.SET_FILES["e1"]).read_text(encoding="utf-8"))
    for run in V7.h_plan({"n1": n1, "e1": e1}):
        record = json.loads((folder / f"{run['name']}.json").read_text(encoding="utf-8"))
        records[run["stratum"]].append(record)
    for stratum in tallied:
        tallied[stratum] = V7.tally_stratum(records[stratum], stratum)
    assert (tallied["needle"]["k"], tallied["needle"]["n"]) == (186, 199)
    assert (tallied["near_miss"]["false_alarms"], tallied["near_miss"]["n"]) == (0, 100)
    assert (tallied["e1_positive"]["k"], tallied["e1_positive"]["n"]) == (87, 100)
    assert "186 of 199 scored needle runs (0.935)" in FLAT
    assert "0 false alarms in 100 scored near-miss runs" in FLAT
    assert "87 of 100 E1 positive runs" in FLAT


# --- the campaigns ------------------------------------------------------------------------------


def test_the_v7_campaign_keeps_the_names_of_rung_v7():
    campaign = REP.campaign("v7")
    assert campaign.name == "v7" and campaign.mark is None
    assert (campaign.live_folder, campaign.dry_folder) == (V7.LIVE_FOLDER, V7.DRY_FOLDER)
    assert campaign.heading == V7.V7_AMENDMENT_HEADING and campaign.log_label == "v7"


def test_the_replicate_campaign_names_its_folders_heading_and_mark():
    campaign = REP.campaign("replicate")
    assert campaign.name == "replicate" and campaign.mark == "replicate"
    assert (campaign.live_folder, campaign.dry_folder) == ("h-rep", "h-rep-dry")
    assert campaign.heading == REP.REPLICATE_AMENDMENT_HEADING
    assert campaign.log_label == "v7 replicate"
    assert REP.CAMPAIGNS == ("v7", "replicate")


def test_an_unknown_campaign_is_refused():
    with pytest.raises(ValueError, match="unknown campaign"):
        REP.campaign("v8")


def test_a_dry_folder_of_one_campaign_never_ends_like_the_dry_folder_of_the_other():
    assert not REP.REPLICATE_DRY_FOLDER.endswith(V7.DRY_FOLDER)
    assert not V7.DRY_FOLDER.endswith(REP.REPLICATE_DRY_FOLDER)
    assert REP.REPLICATE_LIVE_FOLDER != V7.LIVE_FOLDER


# --- the campaign entry of a record -------------------------------------------------------------


def record_of(mark=None, **cell):
    body = {"rung": "eval-v7", "arm": "H", **cell}
    if mark is not None:
        body["campaign"] = mark
    return {"evaluation_cell": body}


def test_a_v7_record_has_no_campaign_entry_and_a_replicate_record_has_one():
    assert REP.campaign_problem(record_of(), REP.campaign("v7")) is None
    assert REP.campaign_problem(record_of("replicate"), REP.campaign("replicate")) is None


def test_a_record_of_the_other_campaign_is_a_problem_in_either_direction():
    assert "replicate" in (REP.campaign_problem(record_of("replicate"), REP.campaign("v7")) or "")
    assert "not a replicate" in (REP.campaign_problem(record_of(), REP.campaign("replicate")) or "")


@pytest.mark.parametrize("mark", ["v7", "", "Replicate", None, 1])
def test_a_replicate_folder_refuses_any_entry_but_replicate(mark):
    record = {"evaluation_cell": {"rung": "eval-v7", "campaign": mark}}
    assert REP.campaign_problem(record, REP.campaign("replicate")) is not None


@pytest.mark.parametrize("mark", ["v7", "", "replicate", 0, None])
def test_a_v7_folder_refuses_any_campaign_entry(mark):
    record = {"evaluation_cell": {"rung": "eval-v7", "campaign": mark}}
    assert REP.campaign_problem(record, REP.campaign("v7")) is not None


@pytest.mark.parametrize("record", [{}, {"evaluation_cell": None}, {"evaluation_cell": "x"}])
def test_a_record_without_a_cell_has_no_entry(record):
    assert REP.campaign_problem(record, REP.campaign("v7")) is None
    assert REP.campaign_problem(record, REP.campaign("replicate")) is not None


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


def test_the_replicate_time_is_the_first_commit_of_its_own_heading_not_of_the_v7_one(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    protocol = tmp_path / "docs" / "analyst-evaluation-protocol.md"
    protocol.parent.mkdir()
    protocol.write_text("protocol\n")
    commit_all(tmp_path, "protocol", "2026-12-03T10:00:00Z")
    protocol.write_text(f"protocol\n\n{V7.V7_AMENDMENT_HEADING}\nregistered\n")
    commit_all(tmp_path, "v7", "2026-12-04T07:30:00Z")
    with pytest.raises(ValueError, match="replicate amendment"):
        REP.amendment_commit_time(tmp_path)
    protocol.write_text(
        f"protocol\n\n{V7.V7_AMENDMENT_HEADING}\nregistered\n\n"
        f"{REP.REPLICATE_AMENDMENT_HEADING}\nreplicate\n"
    )
    commit_all(tmp_path, "replicate", "2026-12-04T11:30:00Z")
    protocol.write_text(
        f"protocol\n\n{V7.V7_AMENDMENT_HEADING}\nregistered\n\n"
        f"{REP.REPLICATE_AMENDMENT_HEADING}\nreplicate, edited\n"
    )
    commit_all(tmp_path, "edited", "2026-12-04T12:00:00Z")
    assert REP.amendment_commit_time(tmp_path) == datetime(2026, 12, 4, 11, 30, tzinfo=UTC)
    assert V7.amendment_commit_time(tmp_path) == datetime(2026, 12, 4, 7, 30, tzinfo=UTC)


def test_a_repository_that_is_not_a_repository_has_no_replicate_time(tmp_path):
    with pytest.raises(ValueError, match="replicate amendment"):
        REP.amendment_commit_time(tmp_path / "nowhere")


# --- the counts of a reading --------------------------------------------------------------------


def test_the_counts_of_a_reading_are_hits_or_false_alarms_over_scored_runs():
    tallied = {"k": 7, "n": 9, "false_alarms": 2}
    assert REP.reading_counts("needle", tallied) == (7, 9)
    assert REP.reading_counts("e1_positive", tallied) == (7, 9)
    assert REP.reading_counts("near_miss", tallied) == (2, 9)
    with pytest.raises(ValueError, match="stratum"):
        REP.reading_counts("other", tallied)


def test_the_needle_is_the_headline_and_the_others_are_secondary():
    assert REP.HEADLINE_STRATUM == "needle"
    assert REP.is_headline("needle") and not REP.is_headline("e1_positive")
    assert not REP.is_headline("near_miss")


# --- the sentence -------------------------------------------------------------------------------

SCOPE_WORDS = ("qwen/qwen3.8-27b", "effort low", "2026-12-04")


def says_replicates(text, stratum="needle"):
    return (
        REP.replicates_phrase(stratum) in text
        and REP.does_not_replicate_phrase(stratum) not in text
    )


def says_does_not_replicate(text, stratum="needle"):
    return (
        REP.does_not_replicate_phrase(stratum) in text
        and REP.replicates_phrase(stratum) not in text
    )


def test_a_difference_below_the_margin_says_the_needle_hit_rate_replicates():
    text = REP.replication_sentence("needle", 190, 200, 186, 199)
    assert says_replicates(text)
    assert "the replicate hit 190 of 200 scored runs and the v7 campaign hit 186 of 199" in text
    assert "The difference replicate minus v7 is +0.015 (Newcombe 95% [-0.033, 0.064])" in text
    assert "within the margin of 0.10" in text
    for word in (*SCOPE_WORDS, "the 20 needle boxes of ensemble N1"):
        assert word in text, word


def test_a_difference_of_the_margin_or_more_says_the_hit_rate_does_not_replicate():
    text = REP.replication_sentence("needle", 150, 200, 186, 199)
    assert says_does_not_replicate(text)
    assert "The difference replicate minus v7 is -0.185" in text
    assert "outside the margin of 0.10" in text


def test_a_difference_of_exactly_the_margin_is_outside_on_exact_fractions():
    below = REP.replication_sentence("needle", 80, 100, 90, 100)
    above = REP.replication_sentence("needle", 90, 100, 80, 100)
    assert says_does_not_replicate(below) and says_does_not_replicate(above)
    assert says_replicates(REP.replication_sentence("needle", 81, 100, 90, 100))
    assert says_replicates(REP.replication_sentence("needle", 89, 100, 80, 100))


def test_the_margin_applies_on_both_sides_of_zero():
    low = REP.replication_sentence("needle", 70, 100, 90, 100)
    high = REP.replication_sentence("needle", 90, 100, 70, 100)
    assert says_does_not_replicate(low) and "-0.200" in low
    assert says_does_not_replicate(high) and "+0.200" in high


@pytest.mark.parametrize("hits, replicated", [(166, False), (167, True), (200, True)])
def test_with_200_scored_runs_167_hits_replicate_186_of_199_and_166_do_not(hits, replicated):
    text = REP.replication_sentence("needle", hits, 200, 186, 199)
    assert says_replicates(text) if replicated else says_does_not_replicate(text)


def test_a_side_without_a_scored_run_leaves_the_reading_not_evaluated():
    for counts in ((0, 0, 186, 199), (186, 199, 0, 0)):
        text = REP.replication_sentence("needle", *counts)
        assert "is not evaluated" in text and "needs a scored run on both sides" in text
        assert REP.replicates_phrase("needle") not in text
        assert REP.does_not_replicate_phrase("needle") not in text
        assert "the 20 needle boxes of ensemble N1" in text


def test_the_interval_caveat_names_a_difference_that_the_interval_does_not_exclude():
    # 168 of 200 against 186 of 199 is inside the margin, and its interval reaches below -0.10.
    text = REP.replication_sentence("needle", 168, 200, 186, 199)
    assert says_replicates(text) and REP.CAVEAT_BEYOND in text
    assert REP.CAVEAT_INSIDE not in text
    assert "Newcombe 95% [-0.1" in text


def test_a_replicated_reading_with_a_narrow_interval_has_no_caveat():
    text = REP.replication_sentence("needle", 1000, 1000, 995, 1000)
    assert says_replicates(text)
    assert REP.CAVEAT_BEYOND not in text and REP.CAVEAT_INSIDE not in text


def test_a_not_replicated_reading_whose_interval_reaches_inside_the_margin_says_so():
    text = REP.replication_sentence("needle", 80, 100, 90, 100)
    assert says_does_not_replicate(text) and REP.CAVEAT_INSIDE in text
    assert REP.CAVEAT_BEYOND not in text


def test_a_not_replicated_reading_with_an_interval_wholly_outside_the_margin_has_no_caveat():
    text = REP.replication_sentence("needle", 500, 1000, 900, 1000)
    assert says_does_not_replicate(text)
    assert REP.CAVEAT_INSIDE not in text and REP.CAVEAT_BEYOND not in text


def test_the_caveat_prints_the_interval_it_talks_about():
    text = REP.replication_sentence("needle", 168, 200, 186, 199)
    match = re.search(r"Newcombe 95% \[(-?\d\.\d{3}), (-?\d\.\d{3})\]", text)
    assert match is not None
    assert f"The interval [{match.group(1)}, {match.group(2)}]" in text


def test_the_e1_reading_names_the_e1_boxes_and_the_e1_hit_rate():
    text = REP.replication_sentence("e1_positive", 85, 100, 87, 100)
    assert says_replicates(text, "e1_positive")
    assert "E1 hit rate" in text and "the 20 positive boxes of ensemble E1" in text
    assert "needle" not in text


def test_the_near_miss_reading_counts_false_alarms():
    text = REP.replication_sentence("near_miss", 0, 100, 0, 100)
    assert says_replicates(text, "near_miss")
    assert "the replicate had 0 false alarms in 100 scored runs" in text
    assert "the v7 campaign had 0 false alarms in 100" in text
    assert "near-miss false alarm rate" in text and "the 20 near-miss boxes of ensemble N1" in text


def test_the_phrases_name_the_rate_they_talk_about():
    assert REP.replicates_phrase("needle").startswith("the needle hit rate replicates")
    assert REP.does_not_replicate_phrase("e1_positive").startswith("the E1 hit rate does not")
    assert "near-miss false alarm rate" in REP.replicates_phrase("near_miss")
    for stratum in ("needle", "e1_positive", "near_miss"):
        assert "within the margin of the v7 campaign" in REP.replicates_phrase(stratum)
        assert "by the margin or more" in REP.does_not_replicate_phrase(stratum)


def test_a_count_that_is_no_proportion_or_an_unknown_stratum_is_refused():
    for counts in ((3, 2, 1, 1), (-1, 5, 1, 1), (1, 1, 5, 4), (1, 1, -1, 5)):
        with pytest.raises(ValueError, match="not a proportion"):
            REP.replication_sentence("needle", *counts)
    with pytest.raises(ValueError, match="stratum"):
        REP.replication_sentence("other", 1, 1, 1, 1)
    with pytest.raises(ValueError, match="stratum"):
        REP.replicates_phrase("other")


def test_a_sentence_is_one_paragraph_without_dashes_and_without_a_claim_about_safety():
    for stratum in ("needle", "e1_positive", "near_miss"):
        for counts in ((190, 200, 186, 199), (100, 200, 186, 199), (0, 0, 5, 5)):
            text = REP.replication_sentence(stratum, *counts)
            assert "\n" not in text and "—" not in text and "–" not in text
            assert text.endswith(".")
            for word in ("SAFE", "CERTIFIED", "pooled", "combined"):
                assert word not in text


def test_a_tiny_negative_difference_prints_as_zero_without_a_sign_of_minus():
    text = REP.replication_sentence("needle", 1249, 2500, 1250, 2500)  # d = -0.0004
    assert "is +0.000 (" in text and "-0.000" not in text
