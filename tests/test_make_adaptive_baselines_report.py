# SPDX-License-Identifier: EUPL-1.2
"""The adaptive baselines page (scripts/make_adaptive_baselines_report.py).

The page is generated offline from ``assets/evaluation/adaptive/results.json``. These tests pin it
to the stored results, the stored results to a recomputation of sample boxes, the analyst numbers
to the committed reports of rungs v4 and v5, and the published seeded baselines to the numbers of
those reports. No provider call and no kernel are involved.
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
PAGE_PATH = ROOT / "docs" / "analyst-baselines-adaptive.md"
RESULTS_PATH = ROOT / "assets" / "evaluation" / "adaptive" / "results.json"
V5_DOC = ROOT / "docs" / "analyst-evaluation-v5.md"
V4_DOC = ROOT / "docs" / "analyst-evaluation.md"


def load_module(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


REPORT = load_module("make_adaptive_baselines_report")
AD = load_module("eval_baselines_adaptive")
V5 = load_module("analyst_eval_v5")
EV = V5.EV

STORED = json.loads(RESULTS_PATH.read_text(encoding="utf-8"))
PAGE = PAGE_PATH.read_text(encoding="utf-8")
ADAPTIVE = AD.METHODS


def rows_of(results, set_id, label):
    return [row for row in results["sets"][set_id]["boxes"] if row["label"] == label]


def pooled(results, set_id, label, group, name):
    rows = rows_of(results, set_id, label)
    return sum(r[group][name]["k"] for r in rows), sum(r[group][name]["n"] for r in rows)


def best_adaptive(results, set_id):
    """The highest pooled adaptive share on the positive boxes, with its method, computed here."""
    shares = {m: pooled(results, set_id, "positive", "methods", m) for m in ADAPTIVE}
    name = max(ADAPTIVE, key=lambda m: shares[m][0] / shares[m][1])
    return name, shares[name]


# --- the page is what the generator writes ---


def test_the_committed_page_is_what_the_generator_writes_from_the_stored_results():
    results = REPORT.load_results(ROOT)
    assert REPORT.render(results) == PAGE


def test_the_page_says_that_it_is_generated_and_not_to_be_edited_by_hand():
    assert "scripts/make_adaptive_baselines_report.py" in PAGE
    assert "Do not edit it by hand." in PAGE


def test_main_writes_the_page_and_a_second_run_writes_the_same_bytes(tmp_path):
    out = tmp_path / "page.md"
    argv = ["--results", str(RESULTS_PATH), "--out", str(out)]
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
    assert REPORT.main(["--results", str(path), "--out", str(out)]) == 2
    assert "!!" in capsys.readouterr().out and not out.exists()


def test_main_recompute_stores_the_new_results_and_renders_them(tmp_path, monkeypatch):
    calls = []

    def fake_compute(root=ROOT, *, seeds=AD.SEEDS, jobs=1):
        calls.append((Path(root), seeds, jobs))
        return copy.deepcopy(STORED)

    monkeypatch.setattr(REPORT.AD, "compute_results", fake_compute)
    results, out = tmp_path / "results.json", tmp_path / "page.md"
    argv = ["--recompute", "--jobs", "3", "--results", str(results), "--out", str(out)]
    assert REPORT.main(argv) == 0
    assert calls == [(ROOT, 300, 3)]
    assert results.read_text(encoding="utf-8") == AD.render_results(STORED)
    assert out.read_text(encoding="utf-8") == PAGE


def test_the_stored_results_file_is_in_the_form_the_module_writes():
    assert RESULTS_PATH.read_text(encoding="utf-8") == AD.render_results(STORED)


# --- the stored results are a measurement, not a story ---


def test_the_stored_results_name_the_settings_and_the_ensembles_that_produced_them():
    assert STORED["schema"] == AD.SCHEMA
    assert STORED["config"] == AD.config(300)
    assert STORED["config_sha256"] == AD.config_sha256(300)
    for set_id, relative in AD.SETS.items():
        item = STORED["sets"][set_id]
        assert item["ensemble"] == relative
        digest = hashlib.sha256((ROOT / relative).read_bytes()).hexdigest()
        assert item["ensemble_sha256"] == digest
        assert len(item["boxes"]) == 40


def test_every_method_ran_300_seeds_and_24_poses_on_every_box():
    for set_id in AD.SETS:
        for row in STORED["sets"][set_id]["boxes"]:
            for name in ADAPTIVE:
                entry = row["methods"][name]
                assert entry["n"] == 300 and entry["poses_min"] == entry["poses_max"] == 24
                assert sum(entry["first_hit_counts"]) == entry["k"]


def test_no_baseline_hit_a_negative_box_in_the_stored_results():
    for set_id in AD.SETS:
        for row in rows_of(STORED, set_id, "negative"):
            assert "reference" not in row
            for name, entry in row["methods"].items():
                assert entry["k"] == 0, (set_id, row["id"], name)
                assert entry["min_gap_mm"] > 1.5 - 1e-5


def test_the_stored_results_match_a_recomputation_of_sample_boxes():
    # One needle box with its reference baselines, one near-miss box and one v4 positive box, all
    # 300 seeds. A change to any method that alters a hit or a closest gap fails here.
    samples = [("n1", "e01"), ("n1", "e21"), ("v4", "e03")]
    for set_id, box_id in samples:
        row = next(r for r in STORED["sets"][set_id]["boxes"] if r["id"] == box_id)
        assert AD.evaluate_box(row["box"], seeds=300) == row["methods"], (set_id, box_id)
        if row["label"] == "positive":
            assert AD.reference_box(row["box"], seeds=300) == row["reference"], (set_id, box_id)


def test_the_reference_baselines_equal_the_numbers_of_the_published_reports():
    # Same boxes, same 300 seeds, same methods as scripts/eval_baselines.py: the pooled counts
    # must equal the counts printed in the v5 and v4 reports. A mismatch means this harness reads
    # other boxes or other seeds than the reports it is compared with.
    v5_text, v4_text = V5_DOC.read_text(encoding="utf-8"), V4_DOC.read_text(encoding="utf-8")

    def count(text, title, label):
        block = text[text.index(f"baselines on {title}") :]
        found = re.search(rf"^{label}: (\d+) of (\d+) seed", block, flags=re.M)
        assert found, (title, label)
        return int(found[1]), int(found[2])

    for set_id, title in (("n1", "n1 needle"), ("e1", "e1 positive")):
        assert pooled(STORED, set_id, "positive", "reference", "random") == count(
            v5_text, title, "random baseline"
        )
        assert pooled(STORED, set_id, "positive", "reference", "sobol") == count(
            v5_text, title, "Sobol baseline"
        )
    assert pooled(STORED, "v4", "positive", "reference", "random") == count(
        v4_text, "cell C positives", "random baseline"
    )
    assert pooled(STORED, "v4", "positive", "reference", "sobol") == count(
        v4_text, "cell C positives", "sobol baseline"
    )
    assert pooled(STORED, "v4", "positive", "reference", "de_repo") == count(
        v4_text, "cell C positives", "differential evolution baseline"
    )


# --- the analyst numbers are copied from the committed reports ---


def parse_arm(text, arm, stratum_title):
    """Hits, scored runs, boxes hit and median evaluations of one arm block of the v5 report."""
    marker = re.search(rf"^arm {arm} \(eval-v\d\) on the {stratum_title} boxes", text, flags=re.M)
    assert marker, (arm, stratum_title)
    block = text[marker.start() :].split("\n\n")[0]
    hits = re.search(r"hits: (\d+) of (\d+) scored runs", block)
    boxes = re.search(r"boxes: (\d+) of (\d+) scored boxes", block)
    median = re.search(r"median evaluations to first violation=([\d.]+)", block)
    assert hits and boxes and median, (arm, stratum_title)
    return {
        "k": int(hits[1]),
        "n": int(hits[2]),
        "boxes_hit": int(boxes[1]),
        "boxes": int(boxes[2]),
        "median": float(median[1]),
    }


def test_the_analyst_numbers_of_the_v5_sets_equal_those_parsed_from_the_v5_report():
    text = V5_DOC.read_text(encoding="utf-8")
    for set_id, title in (("n1", "n1 needle"), ("e1", "e1 positive")):
        for arm in ("S", "U"):
            parsed = parse_arm(text, arm, title)
            held = REPORT.ANALYST[set_id]["arms"][arm]
            assert {key: held[key] for key in parsed} == parsed, (set_id, arm)


def test_the_analyst_numbers_of_cell_c_equal_those_parsed_from_the_v4_report():
    text = V4_DOC.read_text(encoding="utf-8")
    block = text[text.index("### v4 cell C: ensemble") :].split("-- negative boxes")[0]
    agent = re.search(r"agent: (\d+) of (\d+) scored runs on positive boxes", block)
    boxes = re.search(r"boxes: (\d+) of (\d+) scored positive boxes", block)
    median = re.search(r"median evaluations to first violation=([\d.]+)", block)
    assert agent and boxes and median
    held = REPORT.ANALYST["v4"]["arms"]["C"]
    assert (held["k"], held["n"]) == (int(agent[1]), int(agent[2]))
    assert (held["boxes_hit"], held["boxes"]) == (int(boxes[1]), int(boxes[2]))
    assert held["median"] == float(median[1])


def test_the_runs_per_box_of_each_set_equal_the_registered_plans():
    assert REPORT.ANALYST["n1"]["per_box"] == V5.V5_RUNS_PER_BOX == 5
    assert REPORT.ANALYST["e1"]["per_box"] == V5.V5_RUNS_PER_BOX
    assert REPORT.ANALYST["v4"]["per_box"] == EV.V4_RUNS_PER_BOX == 3


def test_the_page_prints_every_analyst_count():
    for set_id, item in REPORT.ANALYST.items():
        for arm in item["arms"].values():
            assert f"{arm['k']} of {arm['n']}" in PAGE, (set_id, arm)


# --- the numbers in the page equal the pooled stored results ---


def table_after(heading: str) -> list[list[str]]:
    """The cells of the first Markdown table after ``heading``."""
    block = PAGE[PAGE.index(heading) :]
    lines = []
    for line in block.splitlines()[1:]:
        if line.startswith("|"):
            lines.append([cell.strip() for cell in line.strip("|").split("|")])
        elif lines:
            break
    return lines[2:]


@pytest.mark.parametrize(
    ("set_id", "heading"),
    [
        ("n1", "### n1 needle boxes"),
        ("e1", "### e1 positive boxes"),
        ("v4", "### v4 cell C positive boxes"),
    ],
)
def test_the_attempt_table_prints_the_pooled_counts_of_every_method(set_id, heading):
    table = {cells[0].strip("`"): cells for cells in table_after(heading)}
    for name in (*ADAPTIVE, "random", "sobol", "de_repo"):
        group = "methods" if name in ADAPTIVE else "reference"
        k, n = pooled(STORED, set_id, "positive", group, name)
        low, high = V5.wilson_interval(k, n)
        cells = table[name]
        assert cells[2] == f"{k} of {n}", (set_id, name)
        assert cells[3] == f"{k / n:.3f}", (set_id, name)
        assert cells[4] == f"[{low:.3f}, {high:.3f}]", (set_id, name)
        rows = rows_of(STORED, set_id, "positive")
        with_hit = sum(1 for r in rows if r[group][name]["k"] > 0)
        assert cells[5] == f"{with_hit} of {len(rows)}", (set_id, name)


@pytest.mark.parametrize("set_id", ["n1", "e1", "v4"])
def test_the_expected_boxes_with_a_hit_follow_from_the_per_box_shares(set_id):
    per_box = REPORT.ANALYST[set_id]["per_box"]
    heading = {"n1": "### n1 needle boxes", "e1": "### e1 positive boxes"}.get(
        set_id, "### v4 cell C positive boxes"
    )
    table = {cells[0].strip("`"): cells for cells in table_after(heading)}
    rows = rows_of(STORED, set_id, "positive")
    for name in ADAPTIVE:
        expected = sum(
            1 - (1 - r["methods"][name]["k"] / r["methods"][name]["n"]) ** per_box for r in rows
        )
        assert table[name][6] == f"{expected:.1f}", (set_id, name)


def test_the_per_box_tables_print_each_box_share():
    for set_id, heading in (
        ("n1", "#### n1 needle boxes, hit share per box"),
        ("e1", "#### e1 positive boxes, hit share per box"),
        ("v4", "#### v4 cell C positive boxes, hit share per box"),
    ):
        table = {cells[0]: cells for cells in table_after(heading)}
        rows = rows_of(STORED, set_id, "positive")
        assert len(table) == len(rows) == 20
        for row in rows:
            cells = table[row["id"]]
            assert cells[1] == f"{row['oracle_min_gap_mm']:.3f}"
            for offset, name in enumerate(ADAPTIVE):
                entry = row["methods"][name]
                assert cells[2 + offset] == f"{entry['k'] / entry['n']:.3f}"


def test_the_page_prints_the_median_pose_of_the_first_hit():
    for set_id in AD.SETS:
        for name in ADAPTIVE:
            total = [0] * 24
            for row in rows_of(STORED, set_id, "positive"):
                for index, count in enumerate(row["methods"][name]["first_hit_counts"]):
                    total[index] += count
            expanded = [pose + 1 for pose, count in enumerate(total) for _ in range(count)]
            middle = len(expanded) // 2
            median = (
                expanded[middle]
                if len(expanded) % 2
                else (expanded[middle - 1] + expanded[middle]) / 2
            )
            assert REPORT.median_of_counts(total) == median


def test_median_of_counts_on_hand_built_histograms():
    assert REPORT.median_of_counts([0] * 24) is None
    assert REPORT.median_of_counts([0, 0, 5] + [0] * 21) == 3
    assert REPORT.median_of_counts([2, 2] + [0] * 22) == 1.5
    assert REPORT.median_of_counts([1, 0, 1] + [0] * 21) == 2


def test_expected_boxes_with_a_hit_on_hand_built_shares():
    assert REPORT.expected_boxes_hit([0.0, 1.0], 5) == 1.0
    assert REPORT.expected_boxes_hit([0.5], 1) == 0.5
    assert REPORT.expected_boxes_hit([0.5, 0.5], 2) == pytest.approx(1.5)


def test_the_negative_table_prints_the_hits_and_the_smallest_gap_of_each_set():
    table = {cells[0]: cells for cells in table_after("## Negative boxes")}
    titles = {
        "n1": "n1 near-miss boxes",
        "e1": "e1 negative boxes",
        "v4": "v4 cell C negative boxes",
    }
    for set_id, title in titles.items():
        rows = rows_of(STORED, set_id, "negative")
        cells = table[title]
        assert cells[1] == str(len(rows)) == "20"
        for offset, name in enumerate(ADAPTIVE):
            k, n = pooled(STORED, set_id, "negative", "methods", name)
            assert cells[2 + offset] == f"{k} of {n}" == "0 of 6000"
        closest = min(r["methods"][m]["min_gap_mm"] for r in rows for m in ADAPTIVE)
        assert cells[-1] == f"{closest:.3f}"


# --- the sentences are written by code from the counts ---


def arm_rows():
    return [
        ("n1", "S", "n1 needle"),
        ("n1", "U", "n1 needle"),
        ("e1", "S", "e1 positive"),
        ("e1", "U", "e1 positive"),
    ]


def test_each_claim_sentence_of_a_v5_arm_is_the_registered_sentence_for_the_counts():
    for set_id, arm, stratum in arm_rows():
        name, (k_base, n_base) = best_adaptive(STORED, set_id)
        held = REPORT.ANALYST[set_id]["arms"][arm]
        expected = V5.baseline_sentence(arm, held["k"], held["n"], k_base / n_base, stratum)
        assert expected in PAGE, (set_id, arm)
        assert f"{name}" in PAGE


def test_the_claim_sentence_of_cell_c_is_the_registered_claim_rule_for_the_counts():
    name, (k_base, n_base) = best_adaptive(STORED, "v4")
    held = REPORT.ANALYST["v4"]["arms"]["C"]
    expected = EV.claim_rule(
        held["k"],
        held["n"],
        k_base / n_base,
        model=EV.MODEL_ID,
        effort="low",
        date="2026-12-03",
        boxes=20,
    )["sentence"]
    assert expected in PAGE


def test_each_claim_sentence_of_the_shape_matched_baselines_is_present():
    for set_id, arm, stratum in arm_rows():
        shaped = {m: pooled(STORED, set_id, "positive", "methods", m) for m in ("de24", "bo_batch")}
        name = max(shaped, key=lambda m: shaped[m][0] / shaped[m][1])
        k_base, n_base = shaped[name]
        held = REPORT.ANALYST[set_id]["arms"][arm]
        expected = V5.baseline_sentence(arm, held["k"], held["n"], k_base / n_base, stratum)
        assert expected in PAGE, (set_id, arm)


def synthetic(rate_k):
    """The stored results with every adaptive method at ``rate_k`` hits of 300 on every positive."""
    doctored = copy.deepcopy(STORED)
    for set_id in AD.SETS:
        for row in rows_of(doctored, set_id, "positive"):
            for entry in row["methods"].values():
                entry["k"] = rate_k
                entry["first_hit_counts"] = [rate_k] + [0] * 23
    return doctored


def test_the_sentences_follow_the_counts():
    weak, strong = REPORT.render(synthetic(0)), REPORT.render(synthetic(300))
    assert "exceeds the best no-model baseline rate, 0.000" in weak
    assert "does not exceed the best no-model baseline rate, 1.000" in strong
    assert "does not exceed the best no-model baseline rate, 0.000" not in weak
    assert "exceeds the best no-model baseline rate, 1.000" not in strong
    assert weak != strong


def test_the_interval_line_compares_the_two_wilson_intervals():
    above, below = REPORT.render(synthetic(0)), REPORT.render(synthetic(300))
    close = REPORT.render(synthetic(250))
    assert "The Wilson intervals do not overlap: the analyst is above the baseline." in above
    assert "The Wilson intervals do not overlap: the analyst is below the baseline." in below
    assert "The Wilson intervals overlap: no difference was detected." in close
    assert "no difference was detected" not in above
    assert "the analyst is above the baseline." not in below


def test_the_interval_sentence_on_hand_built_intervals():
    assert REPORT.interval_sentence((0.5, 0.7), (0.1, 0.3)) == (
        "The Wilson intervals do not overlap: the analyst is above the baseline."
    )
    assert REPORT.interval_sentence((0.1, 0.3), (0.5, 0.7)) == (
        "The Wilson intervals do not overlap: the analyst is below the baseline."
    )
    assert REPORT.interval_sentence((0.1, 0.5), (0.5, 0.7)) == (
        "The Wilson intervals overlap: no difference was detected."
    )
    assert REPORT.interval_sentence((0.3, 0.6), (0.4, 0.5)) == (
        "The Wilson intervals overlap: no difference was detected."
    )


# --- the guards ---


def test_the_renderer_refuses_a_hit_on_a_negative_box():
    doctored = copy.deepcopy(STORED)
    negative = rows_of(doctored, "e1", "negative")[0]
    negative["methods"]["bo_seq"]["k"] = 1
    with pytest.raises(REPORT.AD.NegativeBoxHit, match=negative["id"]):
        REPORT.render(doctored)


def test_the_renderer_refuses_a_reference_hit_on_a_negative_box():
    doctored = copy.deepcopy(STORED)
    negative = rows_of(doctored, "v4", "negative")[0]
    negative["reference"] = {"sobol": {"k": 2, "n": 300}}
    with pytest.raises(REPORT.AD.NegativeBoxHit, match="sobol"):
        REPORT.render(doctored)


def test_the_loader_refuses_results_made_under_other_settings():
    doctored = copy.deepcopy(STORED)
    doctored["config"]["candidates"] = 1024
    with pytest.raises(ValueError, match="settings"):
        REPORT.check_results(doctored)
    other = copy.deepcopy(STORED)
    other["config_sha256"] = "0" * 64
    with pytest.raises(ValueError, match="settings"):
        REPORT.check_results(other)


def test_the_loader_refuses_an_ensemble_that_changed_since_the_results(tmp_path):
    doctored = copy.deepcopy(STORED)
    doctored["sets"]["e1"]["ensemble_sha256"] = "f" * 64
    path = tmp_path / "results.json"
    path.write_text(json.dumps(doctored), encoding="utf-8")
    with pytest.raises(ValueError, match="ensemble"):
        REPORT.load_results(ROOT, path)


def test_the_renderer_refuses_a_set_with_the_wrong_number_of_boxes():
    doctored = copy.deepcopy(STORED)
    doctored["sets"]["n1"]["boxes"].pop()
    with pytest.raises(ValueError, match="40 boxes"):
        REPORT.render(doctored)


# --- the prose ---


def test_the_page_has_the_registered_sections_in_order():
    headings = [line for line in PAGE.splitlines() if line.startswith("## ")]
    assert headings == [
        "## Purpose",
        "## Methods and exact configurations",
        "## Results",
        "## Negative boxes",
        "## Claim sentences",
        "## Limits",
        "## Reproduction",
    ]


def test_the_page_uses_no_em_dash_no_en_dash_and_names_no_tool_or_author():
    assert "—" not in PAGE and "–" not in PAGE
    assert not re.search(r"\b(Claude|Kiro|Codex|Anthropic|OpenAI|ChatGPT|AI)\b", PAGE)


def test_the_page_uses_no_adverb_ending_in_ly():
    # "only" sits in the registered claim_rule sentence, which the page quotes word for word.
    allowed = {"assembly", "family", "only"}
    found = {word for word in re.findall(r"\b[A-Za-z]+ly\b", PAGE) if word.lower() not in allowed}
    assert not found, found


def test_the_page_says_that_runs_and_seeds_are_the_same_kind_of_unit():
    assert "an attempt is one try on one box" in PAGE.lower()
    assert "same kind of unit" in PAGE


def test_the_page_names_the_sequential_method_as_an_upper_bound_and_not_a_fair_match():
    assert "upper bound" in PAGE and "not a fair match" in PAGE


def test_the_page_states_each_registered_limit():
    for phrase in (
        "analytic oracle",
        "not tuned per box",
        "one fixture",
        "other runs",
        "upper bound",
    ):
        assert phrase in PAGE.lower(), phrase


def test_the_summary_links_the_page():
    summary = (ROOT / "docs" / "SUMMARY.md").read_text(encoding="utf-8")
    assert "- [Adaptive no-model baselines](analyst-baselines-adaptive.md)" in summary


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
        (ROOT / "scripts" / "make_adaptive_baselines_report.py").read_text(encoding="utf-8")
    )
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert imported.isdisjoint(forbidden), imported & forbidden


def test_importing_and_rendering_the_report_loads_no_cad_kernel():
    script = ROOT / "scripts" / "make_adaptive_baselines_report.py"
    code = (
        "import importlib.util, sys\n"
        f"spec = importlib.util.spec_from_file_location('m', {str(script)!r})\n"
        "module = importlib.util.module_from_spec(spec)\n"
        "spec.loader.exec_module(module)\n"
        f"module.render(module.load_results(module.Path({str(ROOT)!r})))\n"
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
    assert REPORT.render(REPORT.load_results(ROOT)) == PAGE
