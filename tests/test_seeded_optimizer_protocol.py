# SPDX-License-Identifier: EUPL-1.2
"""The protocol section of docs/analyst-seeded-optimizer.md, registered before any simulation.

The page registers the analysis of an optimiser that starts from the first call of the
analyst. These tests pin the shape of the protocol, the run counts it states to the stored
records, and the writing rules of the project. They read no model, open no socket and load
no kernel.
"""

from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAGE_PATH = ROOT / "docs" / "analyst-seeded-optimizer.md"


def load_module(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def protocol_text() -> str:
    """The protocol section: its heading up to the next second-level heading."""
    text = PAGE_PATH.read_text(encoding="utf-8")
    start = text.index("## Protocol")
    rest = text[start + 1 :]
    end = rest.find("\n## ")
    return (text[start:] if end < 0 else text[start : start + 1 + end]).rstrip("\n") + "\n"


def subsection(title: str) -> str:
    """One third-level section of the protocol, without its heading."""
    block = protocol_text()
    marker = f"### {title}\n"
    assert marker in block, f"the protocol has no section {title!r}"
    body = block.split(marker, 1)[1]
    return body.split("\n### ", 1)[0]


def test_the_page_exists_with_a_protocol_section():
    assert PAGE_PATH.is_file()
    assert protocol_text().startswith("## Protocol, registered before the simulation\n")


def test_the_protocol_has_the_registered_subsections_in_order():
    headings = re.findall(r"^### (.+)$", protocol_text(), flags=re.M)
    assert headings == [
        "Hypothesis",
        "Data",
        "Seeded variants",
        "Controls",
        "Box sets, unit and metric",
        "Intervals, margin and outcome rule",
    ]


def test_the_protocol_names_the_files_the_analysis_will_use():
    block = protocol_text()
    for name in (
        "scripts/seeded_optimizer_sim.py",
        "scripts/make_seeded_optimizer_report.py",
        "assets/evaluation/seeded/results.json",
        "assets/evaluation/v5/n1",
        "assets/evaluation/v5/e1",
        "assets/evaluation/v4/cell-C-ensemble",
        "assets/evaluation/adaptive/results.json",
        "scripts/eval_baselines_adaptive.py",
    ):
        assert f"`{name}`" in block, name


def test_the_protocol_states_the_seeded_variants_and_the_controls():
    variants = subsection("Seeded variants")
    assert "8 recorded first-call" in variants and "16 adaptive evaluations" in variants
    assert "Nelder-Mead" in variants and "lowest stored gap" in variants
    controls = subsection("Controls")
    for phrase in (
        "8 random poses",
        "8 Sobol poses",
        "alone",
        "reproduce",
        "300 seeds",
    ):
        assert phrase in controls, phrase


def test_the_protocol_names_the_box_sets_the_unit_and_the_hit_rule():
    block = subsection("Box sets, unit and metric")
    for phrase in ("v5 n1 needle", "v5 e1 positive", "v4 cell C positive", "attempt", "violated"):
        assert phrase in block, phrase
    assert "1.5 mm" in block and "1e-5 mm" in block


def test_the_protocol_names_the_intervals_the_margin_and_every_outcome_phrase():
    block = subsection("Intervals, margin and outcome rule")
    for phrase in (
        "Wilson 95%",
        "Newcombe 95%",
        "0.02",
        "greater than 0.02",
        "Equality does not count",
        "outcome_sentence",
        "prior_sentence",
        "above both the analyst alone",
        "above the {name} alone, and the data do not show it above the analyst alone",
        "above the analyst alone, and the data do not show it above the {name} alone",
        "the data do not show the seeded {name} above the analyst alone or above the {name} alone",
        "gives the {name} more than 8 random poses do",
        "give the {name} more than the first call of the analyst does",
        "do not separate the first call of the analyst from 8 random poses",
    ):
        assert phrase in block, phrase


def scored_counts() -> dict[str, tuple[int, int]]:
    """Planned and scored runs of each source on the positive boxes, read from the records."""
    report = load_module("make_evaluation_report_v5")
    v5, ev = report.V5, report.EV
    counts: dict[str, tuple[int, int]] = {}
    for set_id, ensemble_file, folder in (
        ("n1", "needle-ensemble.json", "n1"),
        ("e1", "ensemble.json", "e1"),
    ):
        ensemble = json.loads(
            (ROOT / "assets/evaluation/v5" / ensemble_file).read_text(encoding="utf-8")
        )
        loaded = report.load_set(
            set_id, ensemble, ROOT / "assets/evaluation/v5" / folder, label=folder
        )
        for arm in ("S", "U"):
            planned = [r for r in loaded["plan"] if r["arm"] == arm and r["label"] == "positive"]
            records = [
                loaded["records"][r["name"]] for r in planned if r["name"] in loaded["records"]
            ]
            scored = [r for r in records if ev.v4_not_scored_cause(r) is None]
            counts[f"{set_id} {arm}"] = (len(planned), len(scored))
    ensemble = json.loads((ROOT / "assets/evaluation/v4/ensemble.json").read_text(encoding="utf-8"))
    records = [
        json.loads(path.read_text(encoding="utf-8"))
        for path in sorted((ROOT / "assets/evaluation/v4/cell-C-ensemble").glob("*.json"))
    ]
    positives = ev.v4_split_cell_c(records, ensemble)["positive"]
    scored = [r for r in positives if ev.v4_not_scored_cause(r) is None]
    counts["v4 C"] = (len(positives), len(scored))
    assert v5.V5_RUNS_PER_BOX == 5 and ev.V4_RUNS_PER_BOX == 3
    return counts


def test_the_run_counts_in_the_protocol_equal_the_stored_records():
    rows: dict[str, tuple[int, int]] = {}
    labels = {
        "v5 n1 needle, arm S": "n1 S",
        "v5 n1 needle, arm U": "n1 U",
        "v5 e1 positive, arm S": "e1 S",
        "v5 e1 positive, arm U": "e1 U",
        "v4 cell C positive": "v4 C",
    }
    for line in subsection("Data").splitlines():
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if cells and cells[0] in labels:
            rows[labels[cells[0]]] = (int(cells[3]), int(cells[4]))
    assert rows == scored_counts()


def test_every_scored_first_call_holds_8_distinct_evaluated_poses():
    report = load_module("make_evaluation_report_v5")
    ev = report.EV

    def first_call(record):
        for message in record["trace"]:
            for row in message.get("content") or []:
                text = row.get("text") if isinstance(row, dict) else None
                if row.get("kind") == "tool_result" and str(text).startswith('{"results":'):
                    return json.loads(text)["results"]
        return None

    checked = 0
    for folder in ("v5/n1", "v5/e1", "v4/cell-C-ensemble"):
        for path in sorted((ROOT / "assets/evaluation" / folder).glob("*.json")):
            record = json.loads(path.read_text(encoding="utf-8"))
            if ev.v4_not_scored_cause(record) is not None:
                continue
            results = first_call(record)
            assert results is not None, path.name
            evaluated = [row for row in results if row.get("status") == "evaluated"]
            poses = {(row["angle_deg"], row["offset_mm"]) for row in evaluated}
            assert len(evaluated) == 8 and len(poses) == 8, path.name
            checked += 1
    assert checked > 700


def test_the_protocol_uses_no_dash_no_tool_name_and_no_adverb():
    block = protocol_text()
    assert "—" not in block and "–" not in block
    assert not re.search(r"\b(Claude|Kiro|Codex|Anthropic|OpenAI|ChatGPT|AI)\b", block)
    allowed = {"assembly", "family", "only"}
    found = {w for w in re.findall(r"\b[A-Za-z]+ly\b", block) if w.lower() not in allowed}
    assert not found, found
    for filler in ("just", "really", "basically", "actually", "simply"):
        assert not re.search(rf"\b{filler}\b", block, flags=re.I), filler


def test_the_protocol_has_no_here_is_opener_and_no_not_but_contrast():
    block = protocol_text()
    assert not re.search(r"\b[Hh]ere (is|are)\b", block)
    assert not re.search(r"\bnot\b[^.]{0,60}\bbut\b", block, flags=re.I)


def test_the_protocol_types_no_simulated_result():
    block = protocol_text()
    assert "Share" not in block and "of 6000" not in block
