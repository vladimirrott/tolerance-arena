# SPDX-License-Identifier: EUPL-1.2
"""The analyst-seeded optimiser page (scripts/make_seeded_optimizer_report.py).

The page is generated offline from ``assets/evaluation/seeded/results.json`` and keeps the protocol
section that was committed before the simulation ran. These tests pin the committed page to a
regeneration, the protocol to a registered digest and to the first commit of the page, the outcome
functions to hand-made counts, every table to the stored results, the controls to the committed
adaptive baselines, and the stored results to a recomputation of sample runs and boxes. No provider
call and no kernel are involved.
"""

from __future__ import annotations

import ast
import copy
import hashlib
import importlib.util
import json
import re
import socket
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PAGE_PATH = ROOT / "docs" / "analyst-seeded-optimizer.md"
RESULTS_PATH = ROOT / "assets" / "evaluation" / "seeded" / "results.json"
ADAPTIVE_PAGE = ROOT / "docs" / "analyst-baselines-adaptive.md"
# The SHA-256 of the protocol section as it stood in the commit that registered it, before the
# simulation ran. A changed protocol changes this digest, so the edit shows in a test diff.
PROTOCOL_SHA256 = "71e39389765275923f4ea596f1f92af63404d19968f605951ea5c427d1609a61"
PROTOCOL_COMMIT_SUBJECT = (
    "Register the analyst-seeded optimiser analysis before any simulation runs"
)


def load_module(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


REPORT = load_module("make_seeded_optimizer_report")
SIM = REPORT.SIM
V5 = REPORT.V5
AD = SIM.AD

STORED = json.loads(RESULTS_PATH.read_text(encoding="utf-8"))
PAGE = PAGE_PATH.read_text(encoding="utf-8")
PROTOCOL = REPORT.protocol_section(PAGE)
SOURCES = [(set_id, arm) for set_id in SIM.SETS for arm in SIM.ARMS[set_id]]
NAMES = REPORT.VARIANT_NAMES


def pooled(rows, key):
    return sum(row[key] for row in rows)


def hits(k, n):
    low, high = V5.wilson_interval(k, n)
    return f"{k} of {n}", f"{k / n:.3f}", f"[{low:.3f}, {high:.3f}]"


def difference_cell(k_base, n_base, k, n):
    difference, low, high = V5.newcombe_difference(k_base, n_base, k, n)
    r = REPORT.rounded
    return f"{r(difference):+.3f} [{r(low):.3f}, {r(high):.3f}]"


def table_after(heading: str) -> list[list[str]]:
    """The cells of the first Markdown table after ``heading``, without header and rule lines."""
    block = PAGE[PAGE.index(heading) :]
    lines = []
    for line in block.splitlines()[1:]:
        if line.startswith("|"):
            lines.append([cell.strip() for cell in line.strip().strip("|").split("|")])
        elif lines:
            break
    return lines[2:]


SET_TITLES = {
    "n1": "### v5 n1 needle boxes",
    "e1": "### v5 e1 positive boxes",
    "v4": "### v4 cell C positive boxes",
}
SOURCE_LABELS = {"S": "arm S", "U": "arm U", "C": "cell C"}


# --- the page is what the generator writes ---


def test_the_committed_page_is_what_the_generator_writes_from_the_stored_results():
    results = REPORT.load_results(ROOT)
    assert REPORT.render(results, PROTOCOL) == PAGE


def test_the_page_says_that_it_is_generated_and_not_to_be_edited_by_hand():
    assert "scripts/make_seeded_optimizer_report.py" in PAGE
    assert "Do not edit it by hand." in PAGE


def test_main_writes_the_page_and_a_second_run_writes_the_same_bytes(tmp_path):
    out = tmp_path / "page.md"
    argv = ["--results", str(RESULTS_PATH), "--out", str(out), "--protocol-from", str(PAGE_PATH)]
    assert REPORT.main(argv) == 0
    first = out.read_bytes()
    assert first == PAGE.encode("utf-8")
    assert REPORT.main(argv) == 0
    assert out.read_bytes() == first


def test_main_refuses_a_stale_result_file_and_writes_no_page(tmp_path, capsys):
    stale = copy.deepcopy(STORED)
    stale["config"]["budget"] = 25
    path = tmp_path / "results.json"
    path.write_text(json.dumps(stale), encoding="utf-8")
    out = tmp_path / "page.md"
    argv = ["--results", str(path), "--out", str(out), "--protocol-from", str(PAGE_PATH)]
    assert REPORT.main(argv) == 2
    assert "!!" in capsys.readouterr().out and not out.exists()


def test_main_recompute_stores_the_new_results_and_renders_them(tmp_path, monkeypatch):
    calls = []

    def fake_compute(root=ROOT, *, jobs=1):
        calls.append((Path(root), jobs))
        return copy.deepcopy(STORED)

    monkeypatch.setattr(REPORT.SIM, "compute_results", fake_compute)
    results, out = tmp_path / "results.json", tmp_path / "page.md"
    argv = [
        "--recompute",
        "--jobs",
        "3",
        "--results",
        str(results),
        "--out",
        str(out),
        "--protocol-from",
        str(PAGE_PATH),
    ]
    assert REPORT.main(argv) == 0
    assert calls == [(ROOT, 3)]
    assert results.read_text(encoding="utf-8") == SIM.render_results(STORED)
    assert out.read_text(encoding="utf-8") == PAGE


def test_the_stored_results_file_is_in_the_form_the_module_writes():
    assert RESULTS_PATH.read_text(encoding="utf-8") == SIM.render_results(STORED)


def test_the_generator_refuses_a_page_without_a_protocol_section(tmp_path, capsys):
    bare = tmp_path / "bare.md"
    bare.write_text("# Analyst-seeded optimiser\n\nNothing registered here.\n", encoding="utf-8")
    out = tmp_path / "page.md"
    argv = ["--results", str(RESULTS_PATH), "--out", str(out), "--protocol-from", str(bare)]
    assert REPORT.main(argv) == 2
    assert "protocol" in capsys.readouterr().out and not out.exists()


# --- the protocol came before the numbers ---


def test_the_protocol_section_is_the_one_that_was_registered():
    assert hashlib.sha256(PROTOCOL.encode("utf-8")).hexdigest() == PROTOCOL_SHA256


def git(*args: str) -> str:
    env = {k: v for k, v in __import__("os").environ.items() if not k.startswith("GIT_")}
    done = subprocess.run(
        ["git", "-C", str(ROOT), *args], capture_output=True, text=True, env=env, check=False
    )
    return done.stdout if done.returncode == 0 else ""


def page_history() -> list[str]:
    """Commits that touched the page, oldest first (empty without history)."""
    out = git("log", "--format=%H", "--reverse", "--", "docs/analyst-seeded-optimizer.md")
    return out.split()


def test_the_first_commit_of_the_page_holds_this_protocol_and_no_simulated_number():
    history = page_history()
    if len(history) < 1 or git("rev-parse", "--is-shallow-repository").strip() == "true":
        pytest.skip("no usable git history in this tree")
    first = git("show", f"{history[0]}:docs/analyst-seeded-optimizer.md")
    if not first or "## Results" in first:
        pytest.skip("the page was first committed together with its results (a squashed history)")
    assert REPORT.protocol_section(first) == PROTOCOL
    assert git("log", "-1", "--format=%s", history[0]).strip() == PROTOCOL_COMMIT_SUBJECT
    # Neither the simulation nor its results existed in that commit.
    for path in ("scripts/seeded_optimizer_sim.py", "assets/evaluation/seeded/results.json"):
        probe = subprocess.run(
            ["git", "-C", str(ROOT), "cat-file", "-e", f"{history[0]}:{path}"],
            capture_output=True,
            check=False,
        )
        assert probe.returncode != 0, path


# --- the outcome functions on hand-made counts ---


def fake_newcombe(monkeypatch, table):
    """Make ``newcombe_difference`` answer ``table[(k_base, n_base)]`` as a triple."""

    def newcombe(k1, n1, k2, n2):
        return table[(k1, n1)]

    monkeypatch.setattr(REPORT.V5, "newcombe_difference", newcombe)


NAME = NAMES["bo"]
HYBRID, ANALYST, ALONE = (90, 100), (50, 100), (60, 100)


def outcome(monkeypatch, vs_analyst, vs_alone, **kwargs):
    fake_newcombe(monkeypatch, {ANALYST: vs_analyst, ALONE: vs_alone})
    return REPORT.outcome_sentence(NAME, "n1 needle", "arm S", HYBRID, ANALYST, ALONE, **kwargs)


def test_the_outcome_says_above_both_when_both_lower_ends_clear_the_margin(monkeypatch):
    text = outcome(monkeypatch, (0.4, 0.3, 0.5), (0.3, 0.21, 0.39))
    assert text.endswith(REPORT.ABOVE_BOTH.format(name=NAME) + ".")
    assert "hit 90 of 100 attempts" in text and "hit 50 of 100 scored runs" in text
    assert "hit 60 of 100 attempts" in text
    assert "+0.400 (Newcombe 95% [0.300, 0.500])" in text
    assert "+0.300 (Newcombe 95% [0.210, 0.390])" in text


def test_the_outcome_says_above_the_optimiser_only_when_only_that_lower_end_clears(monkeypatch):
    text = outcome(monkeypatch, (0.1, 0.0, 0.2), (0.3, 0.21, 0.39))
    assert text.endswith(REPORT.ABOVE_OPTIMISER.format(name=NAME) + ".")


def test_the_outcome_says_above_the_analyst_only_when_only_that_lower_end_clears(monkeypatch):
    text = outcome(monkeypatch, (0.4, 0.3, 0.5), (0.0, -0.05, 0.05))
    assert text.endswith(REPORT.ABOVE_ANALYST.format(name=NAME) + ".")


def test_the_outcome_says_above_neither_when_no_lower_end_clears_the_margin(monkeypatch):
    text = outcome(monkeypatch, (0.1, -0.05, 0.25), (-0.1, -0.2, 0.0))
    assert text.endswith(REPORT.ABOVE_NEITHER.format(name=NAME) + ".")


def test_a_lower_end_equal_to_the_margin_does_not_clear_it(monkeypatch):
    # 0.0204 prints as 0.020, which equals the margin; 0.0206 prints as 0.021, which exceeds it.
    equal = outcome(monkeypatch, (0.1, 0.0204, 0.2), (0.1, 0.0204, 0.2))
    assert equal.endswith(REPORT.ABOVE_NEITHER.format(name=NAME) + ".")
    over = outcome(monkeypatch, (0.1, 0.0206, 0.2), (0.1, 0.0206, 0.2))
    assert over.endswith(REPORT.ABOVE_BOTH.format(name=NAME) + ".")


def test_the_outcome_follows_the_rounded_lower_end_as_printed(monkeypatch):
    text = outcome(monkeypatch, (0.1, 0.0204, 0.2), (0.1, 0.0204, 0.2))
    assert "[0.020, 0.200]" in text


def test_the_outcome_with_real_counts_matches_a_by_hand_newcombe_comparison():
    k_h, n_h, k_a, n_a, k_o, n_o = 580, 600, 86, 97, 500, 600
    text = REPORT.outcome_sentence(NAME, "n1 needle", "arm S", (k_h, n_h), (k_a, n_a), (k_o, n_o))
    _, low_a, _ = V5.newcombe_difference(k_a, n_a, k_h, n_h)
    _, low_o, _ = V5.newcombe_difference(k_o, n_o, k_h, n_h)
    expected = (
        REPORT.ABOVE_BOTH
        if round(low_a, 3) > 0.02 and round(low_o, 3) > 0.02
        else REPORT.ABOVE_NEITHER
    )
    assert text.endswith(expected.format(name=NAME) + ".")
    assert text.startswith("On the n1 needle boxes, with the first calls of arm S, ")


def test_the_outcome_is_not_evaluated_when_a_count_has_no_attempt():
    for hybrid, analyst, alone in (
        ((0, 0), (5, 10), (5, 10)),
        ((5, 10), (0, 0), (5, 10)),
        ((5, 10), (5, 10), (0, 0)),
    ):
        text = REPORT.outcome_sentence(NAME, "e1 positive", "arm U", hybrid, analyst, alone)
        assert "is not evaluated" in text
        assert REPORT.ABOVE_BOTH.format(name=NAME) not in text


def test_the_outcome_refuses_a_count_that_is_not_a_proportion():
    with pytest.raises(ValueError, match="proportion"):
        REPORT.outcome_sentence(NAME, "n1 needle", "arm S", (11, 10), (5, 10), (5, 10))
    with pytest.raises(ValueError, match="proportion"):
        REPORT.outcome_sentence(NAME, "n1 needle", "arm S", (5, 10), (-1, 10), (5, 10))


def prior(monkeypatch, result):
    fake_newcombe(monkeypatch, {(40, 100): result})
    return REPORT.prior_sentence(NAME, "e1 positive", "arm U", (90, 100), (40, 100))


def test_the_prior_says_the_first_call_gives_more_when_the_lower_end_clears_the_margin(monkeypatch):
    text = prior(monkeypatch, (0.5, 0.4, 0.6))
    assert text.endswith(REPORT.PRIOR_ABOVE.format(name=NAME) + ".")
    assert "hit 90 of 100 attempts" in text and "hit 40 of 100" in text


def test_the_prior_says_random_poses_give_more_when_the_upper_end_is_below_minus_the_margin(
    monkeypatch,
):
    text = prior(monkeypatch, (-0.5, -0.6, -0.4))
    assert text.endswith(REPORT.PRIOR_BELOW.format(name=NAME) + ".")


def test_the_prior_does_not_separate_the_two_when_the_interval_holds_the_margin(monkeypatch):
    text = prior(monkeypatch, (0.0, -0.1, 0.1))
    assert text.endswith(REPORT.PRIOR_EVEN.format(name=NAME) + ".")


def test_the_prior_margin_edges_follow_the_printed_ends(monkeypatch):
    assert prior(monkeypatch, (0.1, 0.0204, 0.2)).endswith(
        REPORT.PRIOR_EVEN.format(name=NAME) + "."
    )
    assert prior(monkeypatch, (0.1, 0.0206, 0.2)).endswith(
        REPORT.PRIOR_ABOVE.format(name=NAME) + "."
    )
    assert prior(monkeypatch, (-0.1, -0.2, -0.0204)).endswith(
        REPORT.PRIOR_EVEN.format(name=NAME) + "."
    )
    assert prior(monkeypatch, (-0.1, -0.2, -0.0206)).endswith(
        REPORT.PRIOR_BELOW.format(name=NAME) + "."
    )


def test_the_prior_is_not_evaluated_without_an_attempt():
    text = REPORT.prior_sentence(NAME, "e1 positive", "arm U", (0, 0), (4, 10))
    assert "is not evaluated" in text


def test_above_margin_on_hand_built_ends():
    assert REPORT.above_margin(0.021) and REPORT.above_margin(0.5)
    assert not REPORT.above_margin(0.02) and not REPORT.above_margin(0.0204)
    assert not REPORT.above_margin(-0.3) and not REPORT.above_margin(0.0)


def test_every_outcome_phrase_of_the_code_stands_in_the_protocol_word_for_word():
    for phrase in (
        REPORT.ABOVE_BOTH,
        REPORT.ABOVE_OPTIMISER,
        REPORT.ABOVE_ANALYST,
        REPORT.ABOVE_NEITHER,
        REPORT.PRIOR_ABOVE,
        REPORT.PRIOR_BELOW,
        REPORT.PRIOR_EVEN,
    ):
        assert phrase in PROTOCOL, phrase


def test_the_margin_of_the_code_is_the_margin_of_the_protocol():
    assert REPORT.MARGIN == 0.02
    assert "The margin is 0.02." in PROTOCOL


# --- the tables equal the stored results ---


def arm_rows(set_id, arm):
    return STORED["sets"][set_id]["arms"][arm]["runs"]


def control_rows(set_id):
    return STORED["sets"][set_id]["controls"]


@pytest.mark.parametrize("set_id", list(SIM.SETS))
def test_the_hit_table_prints_the_pooled_counts_of_every_source(set_id):
    table = {cells[0]: cells for cells in table_after(SET_TITLES[set_id])}
    controls = control_rows(set_id)
    n_controls = pooled(controls, "n")
    expected: dict[str, tuple[int, int]] = {}
    for arm in SIM.ARMS[set_id]:
        label, rows = SOURCE_LABELS[arm], arm_rows(set_id, arm)
        expected[f"analyst alone, {label}"] = (sum(r["analyst_hit"] for r in rows), len(rows))
        expected[f"first call alone, {label}"] = (sum(r["first_call_hit"] for r in rows), len(rows))
        for key, name in NAMES.items():
            cap = name[0].upper() + name[1:]
            if key == "bo":
                expected[f"{cap} seeded with the first call, {label}"] = (
                    pooled(rows, "bo_k"),
                    pooled(rows, "bo_n"),
                )
            else:
                expected[f"{cap} seeded with the first call, {label}"] = (
                    sum(r["nm_hit"] for r in rows),
                    len(rows),
                )
    expected["8 random poses alone"] = (pooled(controls, "eight_random"), n_controls)
    expected["8 Sobol poses alone"] = (pooled(controls, "eight_sobol"), n_controls)
    for key, name in NAMES.items():
        cap = name[0].upper() + name[1:]
        expected[f"{cap} alone (seeded with 8 Sobol poses)"] = (
            pooled(controls, f"{key}_sobol"),
            n_controls,
        )
        expected[f"{cap} seeded with 8 random poses"] = (
            pooled(controls, f"{key}_random"),
            n_controls,
        )
    assert set(table) == set(expected)
    for label, (k, n) in expected.items():
        cells = table[label]
        assert (cells[2], cells[3], cells[4]) == hits(k, n), label


@pytest.mark.parametrize("set_id", list(SIM.SETS))
def test_the_difference_table_prints_each_newcombe_difference(set_id):
    heading = f"#### Differences, seeded minus comparator, {SET_TITLES[set_id][4:]}"
    table = {(cells[0], cells[1]): cells for cells in table_after(heading)}
    controls = control_rows(set_id)
    n_c = pooled(controls, "n")
    for arm in SIM.ARMS[set_id]:
        rows = arm_rows(set_id, arm)
        analyst = (sum(r["analyst_hit"] for r in rows), len(rows))
        for key, name in NAMES.items():
            seeded = (
                (pooled(rows, "bo_k"), pooled(rows, "bo_n"))
                if key == "bo"
                else (sum(r["nm_hit"] for r in rows), len(rows))
            )
            alone = (pooled(controls, f"{key}_sobol"), n_c)
            random = (pooled(controls, f"{key}_random"), n_c)
            cells = table[(name[0].upper() + name[1:], SOURCE_LABELS[arm])]
            assert cells[2] == difference_cell(*analyst, *seeded)
            assert cells[3] == difference_cell(*alone, *seeded)
            assert cells[4] == difference_cell(*random, *seeded)


@pytest.mark.parametrize("set_id", list(SIM.SETS))
def test_the_page_prints_the_outcome_and_prior_sentence_of_every_source_and_variant(set_id):
    controls = control_rows(set_id)
    n_c = pooled(controls, "n")
    stratum = SET_TITLES[set_id][4:].removesuffix(" boxes")
    for arm in SIM.ARMS[set_id]:
        rows = arm_rows(set_id, arm)
        analyst = (sum(r["analyst_hit"] for r in rows), len(rows))
        for key, name in NAMES.items():
            seeded = (
                (pooled(rows, "bo_k"), pooled(rows, "bo_n"))
                if key == "bo"
                else (sum(r["nm_hit"] for r in rows), len(rows))
            )
            source = SOURCE_LABELS[arm]
            alone = (pooled(controls, f"{key}_sobol"), n_c)
            random = (pooled(controls, f"{key}_random"), n_c)
            assert REPORT.outcome_sentence(name, stratum, source, seeded, analyst, alone) in PAGE
            assert REPORT.prior_sentence(name, stratum, source, seeded, random) in PAGE


@pytest.mark.parametrize("set_id", list(SIM.SETS))
def test_the_per_box_table_prints_each_box_share(set_id):
    heading = f"#### Hit share per box, {SET_TITLES[set_id][4:]}"
    table = {cells[0]: cells for cells in table_after(heading)}
    controls = control_rows(set_id)
    assert len(table) == len(controls) == 20
    for row in controls:
        cells = table[row["id"]]
        assert cells[1] == f"{row['oracle_min_gap_mm']:.3f}"
        assert cells[-2] == f"{row['bo_sobol'] / row['n']:.3f}"
        assert cells[-1] == f"{row['bo_random'] / row['n']:.3f}"


def test_the_data_check_table_prints_the_oracle_comparison_of_every_source():
    table = {cells[0]: cells for cells in table_after("## Data check")}
    for set_id, arm in SOURCES:
        check = STORED["sets"][set_id]["arms"][arm]["check"]
        label = {"n1": "v5 n1 needle", "e1": "v5 e1 positive", "v4": "v4 cell C positive"}[set_id]
        cells = table[f"{label}, {SOURCE_LABELS[arm]}" if arm != "C" else label]
        assert cells[1:] == [
            str(check["poses"]),
            str(check["differ"]),
            f"{check['max_abs_diff_mm']:.2e}",
            str(check["over_tolerance"]),
            str(check["verdict_disagreements"]),
            str(check["in_band"]),
        ]
        assert check["poses"] == 8 * len(STORED["sets"][set_id]["arms"][arm]["runs"])


# --- the controls are the committed baselines ---


def adaptive_best_sequential(set_id):
    return sum(
        row["methods"]["bo_seq"]["k"]
        for row in json.loads(
            (ROOT / "assets/evaluation/adaptive/results.json").read_text(encoding="utf-8")
        )["sets"][set_id]["boxes"]
        if row["label"] == "positive"
    )


def adaptive_page_count(set_id: str) -> str:
    """The `bo_seq` count that the committed adaptive baselines page prints for a set."""
    text = ADAPTIVE_PAGE.read_text(encoding="utf-8")
    title = {"n1": "### n1 needle boxes", "e1": "### e1 positive boxes"}.get(
        set_id, "### v4 cell C positive boxes"
    )
    block = text[text.index(title) :]
    row = next(line for line in block.splitlines() if line.startswith("| `bo_seq` |"))
    return row.strip("|").split("|")[2].strip()


@pytest.mark.parametrize("set_id", list(SIM.SETS))
def test_the_sobol_seeded_sequential_control_equals_the_committed_bo_seq_count(set_id):
    assert pooled(control_rows(set_id), "bo_sobol") == adaptive_best_sequential(set_id)
    row = next(
        cells
        for cells in table_after(SET_TITLES[set_id])
        if cells[0] == "Sequential Bayesian optimiser alone (seeded with 8 Sobol poses)"
    )
    assert row[2] == adaptive_page_count(set_id)
    assert adaptive_page_count(set_id) == f"{adaptive_best_sequential(set_id)} of 6000"


def test_the_loader_refuses_a_control_count_that_differs_from_the_committed_bo_seq(tmp_path):
    doctored = copy.deepcopy(STORED)
    doctored["sets"]["n1"]["controls"][3]["bo_sobol"] += 1
    path = tmp_path / "results.json"
    path.write_text(SIM.render_results(doctored), encoding="utf-8")
    with pytest.raises(SIM.ReproductionError, match=doctored["sets"]["n1"]["controls"][3]["id"]):
        REPORT.load_results(ROOT, path)


def test_the_loader_refuses_an_analyst_hit_that_the_committed_counts_do_not_hold(tmp_path):
    doctored = copy.deepcopy(STORED)
    run = next(r for r in doctored["sets"]["e1"]["arms"]["U"]["runs"] if not r["analyst_hit"])
    run["analyst_hit"] = True
    path = tmp_path / "results.json"
    path.write_text(SIM.render_results(doctored), encoding="utf-8")
    with pytest.raises(SIM.ReproductionError, match="analyst"):
        REPORT.load_results(ROOT, path)


def test_the_loader_refuses_two_swapped_analyst_flags_that_keep_the_count(tmp_path):
    doctored = copy.deepcopy(STORED)
    runs = doctored["sets"]["n1"]["arms"]["S"]["runs"]
    hit = next(r for r in runs if r["analyst_hit"])
    miss = next(r for r in runs if not r["analyst_hit"])
    hit["analyst_hit"], miss["analyst_hit"] = False, True
    assert sum(r["analyst_hit"] for r in runs) == sum(
        r["analyst_hit"] for r in STORED["sets"]["n1"]["arms"]["S"]["runs"]
    )
    path = tmp_path / "results.json"
    path.write_text(SIM.render_results(doctored), encoding="utf-8")
    with pytest.raises(SIM.ReproductionError, match="analyst"):
        REPORT.load_results(ROOT, path)


def test_the_loader_refuses_a_control_with_another_number_of_seeds(tmp_path):
    doctored = copy.deepcopy(STORED)
    doctored["sets"]["v4"]["controls"][0]["n"] = 299
    path = tmp_path / "results.json"
    path.write_text(SIM.render_results(doctored), encoding="utf-8")
    with pytest.raises(ValueError, match="seeds"):
        REPORT.load_results(ROOT, path)


def test_the_loader_refuses_first_calls_that_differ_from_the_stored_records(tmp_path):
    doctored = copy.deepcopy(STORED)
    doctored["sets"]["v4"]["arms"]["C"]["first_calls_sha256"] = "0" * 64
    path = tmp_path / "results.json"
    path.write_text(SIM.render_results(doctored), encoding="utf-8")
    with pytest.raises(ValueError, match="first calls"):
        REPORT.load_results(ROOT, path)


def test_the_loader_refuses_results_made_under_other_settings(tmp_path):
    doctored = copy.deepcopy(STORED)
    doctored["config"]["seed_poses"] = 7
    path = tmp_path / "results.json"
    path.write_text(SIM.render_results(doctored), encoding="utf-8")
    with pytest.raises(ValueError, match="settings"):
        REPORT.load_results(ROOT, path)
    other = copy.deepcopy(STORED)
    other["config_sha256"] = "0" * 64
    path.write_text(SIM.render_results(other), encoding="utf-8")
    with pytest.raises(ValueError, match="settings"):
        REPORT.load_results(ROOT, path)


def test_the_loader_refuses_an_ensemble_that_changed_since_the_results(tmp_path):
    doctored = copy.deepcopy(STORED)
    doctored["sets"]["e1"]["ensemble_sha256"] = "f" * 64
    path = tmp_path / "results.json"
    path.write_text(SIM.render_results(doctored), encoding="utf-8")
    with pytest.raises(ValueError, match="ensemble"):
        REPORT.load_results(ROOT, path)


def test_the_loader_refuses_a_run_count_that_differs_from_the_scored_records(tmp_path):
    doctored = copy.deepcopy(STORED)
    doctored["sets"]["n1"]["arms"]["S"]["runs"].pop()
    path = tmp_path / "results.json"
    path.write_text(SIM.render_results(doctored), encoding="utf-8")
    with pytest.raises(ValueError, match="runs"):
        REPORT.load_results(ROOT, path)


def test_the_loader_refuses_a_seed_count_that_differs_from_the_registered_one(tmp_path):
    doctored = copy.deepcopy(STORED)
    doctored["sets"]["e1"]["arms"]["S"]["runs"][0]["bo_n"] = 59
    path = tmp_path / "results.json"
    path.write_text(SIM.render_results(doctored), encoding="utf-8")
    with pytest.raises(ValueError, match="seeds"):
        REPORT.load_results(ROOT, path)


# --- the stored results are a measurement, not a story ---


def test_the_stored_results_name_the_settings_and_the_ensembles_that_produced_them():
    assert STORED["schema"] == SIM.SCHEMA
    assert STORED["config"] == SIM.config()
    assert STORED["config_sha256"] == SIM.config_sha256()
    for set_id, relative in SIM.SETS.items():
        item = STORED["sets"][set_id]
        assert item["ensemble"] == relative
        assert item["ensemble_sha256"] == hashlib.sha256((ROOT / relative).read_bytes()).hexdigest()
        assert len(item["controls"]) == 20
        assert all(row["n"] == 300 for row in item["controls"])


def test_every_attempt_count_equals_the_registered_one():
    for set_id, arm in SOURCES:
        rows = arm_rows(set_id, arm)
        assert all(row["bo_n"] == SIM.SEEDS_PER_RUN[set_id] for row in rows)
        assert all(0 <= row["bo_k"] <= row["bo_n"] for row in rows)


def test_a_run_with_a_first_call_hit_has_every_attempt_a_hit():
    for set_id, arm in SOURCES:
        for row in arm_rows(set_id, arm):
            if row["first_call_hit"]:
                assert row["bo_k"] == row["bo_n"] and row["nm_hit"] is True


def test_a_control_counts_its_first_8_poses_inside_its_hits():
    for set_id in SIM.SETS:
        for row in control_rows(set_id):
            for kind in SIM.SEEDINGS:
                for optimiser in SIM.OPTIMISERS:
                    assert row[f"eight_{kind}"] <= row[f"{optimiser}_{kind}"] <= row["n"]


@pytest.fixture
def fast_ensemble_loader(monkeypatch):
    def read(path):
        return json.loads(Path(path).read_text(encoding="utf-8"))

    monkeypatch.setattr(SIM.GEN, "load", read)


def test_the_stored_results_match_a_recomputation_of_sample_runs(fast_ensemble_loader):
    # One run of each source with its attempts, recomputed from the stored records.
    for set_id, arm in SOURCES:
        ensemble = SIM.GEN.load(ROOT / SIM.SETS[set_id])
        runs = SIM.load_runs(ROOT, set_id, ensemble)[arm]
        stored = arm_rows(set_id, arm)
        assert len(runs) == len(stored)
        for index in (0, len(runs) // 2, len(runs) - 1):
            fresh = SIM.evaluate_run(runs[index], SIM.SEEDS_PER_RUN[set_id])
            assert fresh == stored[index], (set_id, arm, index)


@pytest.mark.parametrize(("set_id", "box_id"), [("n1", "e01"), ("e1", "e29"), ("v4", "e22")])
def test_the_stored_results_match_a_recomputation_of_sample_boxes(set_id, box_id):
    row = next(r for r in control_rows(set_id) if r["id"] == box_id)
    fresh = SIM.evaluate_controls(row["box"], seeds=300)
    assert {key: row[key] for key in fresh} == fresh


# --- the sentences are written by code from the counts ---


def test_the_page_prints_one_hypothesis_verdict_per_source_for_the_sequential_optimiser():
    verdicts = [
        phrase
        for phrase in (
            REPORT.ABOVE_BOTH,
            REPORT.ABOVE_OPTIMISER,
            REPORT.ABOVE_ANALYST,
            REPORT.ABOVE_NEITHER,
        )
        if phrase.format(name=NAMES["bo"]) in PAGE
    ]
    assert verdicts, "the page prints no outcome phrase for the sequential optimiser"
    total = sum(PAGE.count(phrase.format(name=NAMES["bo"]) + ".") for phrase in verdicts)
    assert total == len(SOURCES)


def synthetic(strength):
    """The stored results with the seeded attempts of every run at ``strength``."""
    doctored = copy.deepcopy(STORED)
    for set_id, arm in SOURCES:
        for row in doctored["sets"][set_id]["arms"][arm]["runs"]:
            row["bo_k"] = row["bo_n"] if strength else 0
            row["nm_hit"] = bool(strength)
            row["first_call_hit"] = bool(strength)
    return doctored


def test_the_sentences_follow_the_counts():
    weak = REPORT.render(synthetic(0), PROTOCOL)
    strong = REPORT.render(synthetic(1), PROTOCOL)
    both, neither = (
        p.format(name=NAMES["bo"]) + "." for p in (REPORT.ABOVE_BOTH, REPORT.ABOVE_NEITHER)
    )
    assert weak != strong
    assert both not in weak and weak.count(neither) == len(SOURCES)
    assert both in strong


# --- a planted wrong value is caught ---


def test_a_planted_wrong_count_in_the_page_differs_from_the_regeneration():
    k, n = pooled(arm_rows("n1", "S"), "bo_k"), pooled(arm_rows("n1", "S"), "bo_n")
    needle = f"{k} of {n}"
    assert PAGE.count(needle) >= 1
    planted = PAGE.replace(needle, f"{k + 1} of {n}", 1)
    assert planted != PAGE
    assert REPORT.render(REPORT.load_results(ROOT), PROTOCOL) != planted


def test_a_planted_wrong_stored_count_changes_the_page_it_renders():
    doctored = copy.deepcopy(STORED)
    doctored["sets"]["n1"]["arms"]["S"]["runs"][0]["bo_k"] = (
        doctored["sets"]["n1"]["arms"]["S"]["runs"][0]["bo_k"] + 1
    ) % (SIM.SEEDS_PER_RUN["n1"] + 1)
    assert REPORT.render(doctored, PROTOCOL) != PAGE


def test_a_planted_change_of_the_protocol_changes_its_digest():
    planted = PROTOCOL.replace("The margin is 0.02.", "The margin is 0.03.")
    assert planted != PROTOCOL
    assert hashlib.sha256(planted.encode("utf-8")).hexdigest() != PROTOCOL_SHA256


# --- the prose ---


def test_the_page_has_the_registered_sections_in_order():
    headings = [line for line in PAGE.splitlines() if line.startswith("## ")]
    assert headings == [
        "## Protocol, registered before the simulation",
        "## Data check",
        "## Results",
        "## Limits",
        "## Reproduction",
    ]


def test_the_page_states_each_registered_limit():
    limits = PAGE[PAGE.index("## Limits") : PAGE.index("## Reproduction")].lower()
    for phrase in (
        "analytic oracle",
        "one model",
        "one day",
        "fixed hyperparameters",
        "post hoc",
        "no new model run",
        "run-level",
        "attempt-level",
    ):
        assert phrase in limits, phrase


def test_the_page_uses_no_em_dash_no_en_dash_and_names_no_tool_or_author():
    assert "—" not in PAGE and "–" not in PAGE
    assert not re.search(r"\b(Claude|Kiro|Codex|Anthropic|OpenAI|ChatGPT|AI)\b", PAGE)


def test_the_page_uses_no_adverb_ending_in_ly_and_no_filler_word():
    allowed = {"assembly", "family", "only"}
    found = {w for w in re.findall(r"\b[A-Za-z]+ly\b", PAGE) if w.lower() not in allowed}
    assert not found, found
    for filler in ("just", "really", "basically", "actually", "simply"):
        assert not re.search(rf"\b{filler}\b", PAGE, flags=re.I), filler


def test_the_page_has_no_here_is_opener_and_no_not_but_contrast():
    assert not re.search(r"\b[Hh]ere (is|are)\b", PAGE)
    assert not re.search(r"\bnot\b[^.\n]{0,60}\bbut\b", PAGE, flags=re.I)


def test_the_page_says_that_the_optimiser_alone_is_the_sobol_seeded_run():
    assert "alone" in PAGE and "seeded with 8 Sobol poses" in PAGE


def test_the_summary_links_the_page_after_the_adaptive_baselines():
    summary = (ROOT / "docs" / "SUMMARY.md").read_text(encoding="utf-8")
    line = "- [Analyst-seeded optimiser](analyst-seeded-optimizer.md)"
    assert line in summary
    assert summary.index("analyst-baselines-adaptive.md") < summary.index(line)


# --- offline and kernel free ---


def test_the_report_imports_no_kernel_no_model_and_no_network_library():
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
    tree = ast.parse(
        (ROOT / "scripts" / "make_seeded_optimizer_report.py").read_text(encoding="utf-8")
    )
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert imported.isdisjoint(forbidden), imported & forbidden


def test_importing_and_rendering_the_report_loads_no_cad_kernel():
    script = ROOT / "scripts" / "make_seeded_optimizer_report.py"
    code = (
        "import importlib.util, sys\n"
        f"spec = importlib.util.spec_from_file_location('m', {str(script)!r})\n"
        "module = importlib.util.module_from_spec(spec)\n"
        "spec.loader.exec_module(module)\n"
        f"root = module.Path({str(ROOT)!r})\n"
        "results = module.load_results(root)\n"
        "module.render(results, module.protocol_section((root / 'docs' / "
        "'analyst-seeded-optimizer.md').read_text(encoding='utf-8')))\n"
        "bad = [n for n in ('build123d', 'OCP', 'cadquery') if n in sys.modules]\n"
        "print('KERNEL', bad)\n"
    )
    env = {"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1"}
    out = subprocess.run(
        [sys.executable, "-I", "-c", code], capture_output=True, text=True, env=env, check=True
    )
    assert out.stdout.strip() == "KERNEL []"


def test_rendering_opens_no_socket(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("the report opened a socket")

    monkeypatch.setattr(socket, "socket", forbidden)
    assert REPORT.render(REPORT.load_results(ROOT), PROTOCOL) == PAGE
