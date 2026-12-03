# SPDX-License-Identifier: EUPL-1.2
"""The assembly report: every value from a stored record, escaped, self-contained (AP-09)."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from pipeline_helpers import write_family_bundle, write_sidecar_bundle

from tolerance_arena.assembly import bundle, report


def nodes(value: object):
    """Every node of a decoded JSON value, as the report would spell it."""
    yield report.show(value)
    if isinstance(value, dict):
        for item in value.values():
            yield from nodes(item)
    elif isinstance(value, list):
        for item in value:
            yield from nodes(item)


def stored_nodes(documents: report.Documents) -> set[str]:
    out: set[str] = set()
    for record in (
        documents.specification,
        documents.scenario,
        documents.result,
        documents.provenance,
    ):
        out.update(nodes(record))
    return out


@pytest.fixture(params=["sidecar", "family", "prismatic"])
def loaded(request: pytest.FixtureRequest, tmp_path: Path) -> bundle.LoadedBundle:
    if request.param == "sidecar":
        return bundle.load_bundle(write_sidecar_bundle(tmp_path)[3].directory)
    kind = "prismatic" if request.param == "prismatic" else "revolute"
    written = write_family_bundle(tmp_path, kind=kind)[2]
    return bundle.load_bundle(written.directory)


def test_property_every_value_in_the_report_is_a_node_of_a_stored_record(
    loaded: bundle.LoadedBundle,
) -> None:
    allowed = stored_nodes(loaded.documents)
    title, sections = report.build_document(loaded.documents)
    rows = [row for section in sections for row in section.rows]
    assert len(rows) >= 25
    for row in rows:
        assert row.value in allowed, f"{row.label!r}: {row.value!r} is in no stored record"
    # the distance on the page is the stored one, spelled as stored
    stored = loaded.documents.result["minimum_distance_mm"]
    assert [r.value for r in rows if r.label == "measured distance (mm)"] == [report.show(stored)]


def test_the_static_text_of_the_report_holds_no_number(loaded: bundle.LoadedBundle) -> None:
    title, sections = report.build_document(loaded.documents)
    static = [title] + [s.text for s in sections] + [s.command for s in sections]
    for text in static:
        assert re.search(r"\d", text) is None, text


def test_the_page_names_the_pair_the_requirement_the_unit_the_source_and_the_replay_command(
    loaded: bundle.LoadedBundle,
) -> None:
    page = report.render(loaded.documents, "markdown")
    first, second = loaded.result.checked_pair
    assert page.startswith(f"# Assembly clearance report: {first} vs {second}")
    assert f"Checked the pair {first}/{second} at this one pose only" in page
    assert "Nothing else was checked" in page
    assert f"joint unit: {loaded.result.joint_unit}" in page
    assert f"scenario joint value \\({loaded.result.joint_unit}\\)" in page
    assert "arena assembly replay BUNDLE_DIRECTORY" in page
    assert f"source kind: {loaded.provenance.kind}" in page
    if loaded.provenance.kind == "family":
        assert "family version: 1" in page and "closed-form gap" in page
    else:
        assert "sidecar sha256:" in page and "independent second measurement" in page
        assert "STEP sha256 of part pin" in page


def test_the_stored_report_is_the_markdown_rendering_of_the_stored_records(
    loaded: bundle.LoadedBundle,
) -> None:
    stored = (loaded.directory / "report.md").read_text(encoding="utf-8")
    assert stored == report.render(loaded.documents, "markdown")


def test_the_html_page_requests_nothing_from_outside_the_file(loaded: bundle.LoadedBundle) -> None:
    page = report.render(loaded.documents, "html")
    for forbidden in (
        "http://",
        "https://",
        "<script",
        "src=",
        "href=",
        "<link",
        "@import",
        "url(",
    ):
        assert forbidden not in page, forbidden
    assert page.startswith("<!DOCTYPE html>") and "<style>" in page


def test_a_hostile_stored_value_is_escaped_in_both_formats(loaded: bundle.LoadedBundle) -> None:
    hostile = "<img src=x onerror=alert(1)> *bold* [x](http://e) # h\n- item"
    provenance = json.loads(json.dumps(loaded.documents.provenance))
    if provenance["kind"] == "sidecar":
        provenance["sidecar"]["path"] = hostile
    else:
        provenance["family"]["id"] = hostile
    documents = report.Documents(
        specification=loaded.documents.specification,
        scenario=loaded.documents.scenario,
        result=loaded.documents.result,
        provenance=provenance,
    )
    html_page = report.render(documents, "html")
    assert "<img" not in html_page and "&lt;img" in html_page
    markdown = report.render(documents, "markdown")
    assert "<img" not in markdown and "&lt;img" in markdown
    assert "\\[x\\]\\(http://e\\)" in markdown and "\\*bold\\*" in markdown
    assert "\n- item" not in markdown


def test_an_unknown_format_is_refused(loaded: bundle.LoadedBundle) -> None:
    with pytest.raises(report.ReportError, match="unknown report format"):
        report.render(loaded.documents, "pdf")


def test_each_row_takes_its_value_from_the_field_it_names() -> None:
    documents = report.Documents(
        specification={
            "assembly_id": "asm",
            "joint": {"id": "j", "kind": "prismatic", "unit": "mm", "range": [1.5, 2.5]},
            "deviation": {"id": "d", "range_mm": [-3.5, 4.5]},
            "requirement": {
                "id": "r",
                "type": "minimum_clearance",
                "parts": ["p1", "p2"],
                "minimum_mm": 5.5,
            },
        },
        scenario={"q": 6.5, "delta_mm": 7.5},
        result={
            "checked_pair": ["p1", "p2"],
            "minimum_distance_mm": 8.5,
            "reference_distance_mm": 9.5,
            "reference_source": "remeasure",
            "abs_difference_mm": 10.5,
            "witness_points_mm": [[11.5, 0.0, 0.0], [12.5, 0.0, 0.0]],
            "relation": "separated",
            "requirement_verdict": "violated",
            "reason_codes": ["clearance_below_minimum"],
            "settings": {"oracle_tolerance_mm": 13.5, "ambiguity_band_mm": 14.5},
        },
        provenance={
            "kind": "sidecar",
            "sidecar": {"path": "a/b.yaml", "sha256": "f" * 64},
            "step_files": {"p1": {"file": "p1.step", "sha256": "1" * 64}},
        },
    )
    _, sections = report.build_document(documents)
    rows = {row.label: row.value for section in sections for row in section.rows}
    expected = {
        "assembly": "asm",
        "requirement id": "r",
        "type": "minimum_clearance",
        "first part": "p1",
        "second part": "p2",
        "minimum clearance (mm)": "5.5",
        "joint id": "j",
        "joint kind": "prismatic",
        "joint unit": "mm",
        "joint range lower (mm)": "1.5",
        "joint range upper (mm)": "2.5",
        "deviation id": "d",
        "deviation range lower (mm)": "-3.5",
        "deviation range upper (mm)": "4.5",
        "scenario joint value (mm)": "6.5",
        "scenario deviation (mm)": "7.5",
        "measured distance (mm)": "8.5",
        "reference distance (mm)": "9.5",
        "reference source": "remeasure",
        "difference (mm)": "10.5",
        "relation": "separated",
        "verdict": "violated",
        "reason codes": '["clearance_below_minimum"]',
        "oracle tolerance (mm)": "13.5",
        "ambiguity band (mm)": "14.5",
        "source kind": "sidecar",
        "sidecar path": "a/b.yaml",
        "sidecar sha256": "f" * 64,
        "STEP file of part p1": "p1.step",
        "STEP sha256 of part p1": "1" * 64,
    }
    for label, value in expected.items():
        assert rows[label] == value, label
    assert rows["witness points (mm)"] == "[[11.5, 0.0, 0.0], [12.5, 0.0, 0.0]]"


def test_a_result_without_one_checked_pair_is_refused() -> None:
    documents = report.Documents({}, {}, {"checked_pair": ["only-one"]}, {})
    with pytest.raises(report.ReportError, match="one checked pair"):
        report.build_document(documents)
