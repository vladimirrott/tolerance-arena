# SPDX-License-Identifier: EUPL-1.2
"""The coverage maps are drawn from sanitised records and the analytic oracle.

The measured points must equal the ``measured`` rows of each committed record in request order,
the shaded region must be the region where ``tolerance_arena.oracle`` is below the frozen
requirement, and a committed SVG must equal what the generator draws now. The records are the only
inputs and no test opens a network connection.
"""

from __future__ import annotations

import importlib.util
import json
import math
import re
import sys
import xml.etree.ElementTree as ET
from functools import lru_cache
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

ROOT = Path(__file__).resolve().parents[1]
RECORDED = ROOT / "assets" / "recorded"
EXPECTED_RECORDS = {
    "analyst-2026-12-02-low-budget-exhausted-19-poses.json": 19,
    "analyst-2026-12-02-low-limit-total-tokens-11-poses.json": 11,
    "analyst-2026-12-02-medium-no-failure-6-poses.json": 6,
    "analyst-2026-12-02-none-failure-found-14-poses.json": 14,
}
RECORD_PATHS = sorted(RECORDED.glob("analyst-*.json"))
COMMITTED = {path.name: path.read_text(encoding="utf-8") for path in RECORD_PATHS}


@lru_cache(maxsize=1)
def plot():
    path = ROOT / "scripts" / "make_coverage_plot.py"
    spec = importlib.util.spec_from_file_location("make_coverage_plot", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["make_coverage_plot"] = module
    spec.loader.exec_module(module)
    return module


def record_for(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def elements(svg: str, css_class: str) -> list[ET.Element]:
    root = ET.fromstring(svg)
    return [el for el in root.iter() if el.get("class") == css_class]


def child(element: ET.Element, css_class: str) -> ET.Element:
    return next(el for el in element.iter() if el.get("class") == css_class)


def distance_in_steps(outline, angle, offset, step_angle=0.25, step_offset=0.02) -> float:
    """Distance from a data point to the closed outline, in units of the dense scan step."""
    px, py = angle / step_angle, offset / step_offset
    best = math.inf
    for (a1, d1), (a2, d2) in zip(outline, [*outline[1:], outline[0]], strict=True):
        x1, y1 = a1 / step_angle, d1 / step_offset
        x2, y2 = a2 / step_angle, d2 / step_offset
        dx, dy = x2 - x1, y2 - y1
        length_squared = dx * dx + dy * dy
        t = 0.0 if length_squared == 0 else ((px - x1) * dx + (py - y1) * dy) / length_squared
        t = max(0.0, min(1.0, t))
        best = min(best, math.hypot(px - (x1 + t * dx), py - (y1 + t * dy)))
    return best


def test_the_four_recorded_runs_are_committed_with_their_measured_counts():
    assert {path.name for path in RECORD_PATHS} == set(EXPECTED_RECORDS)
    for path in RECORD_PATHS:
        record = record_for(path)
        assert len(record["measured"]) == EXPECTED_RECORDS[path.name]
        assert record["started_at"].startswith("2026-12-02")
        assert record["provider"] == "groq"
        assert record["model_id"] == "qwen/qwen3.8-27b"
        assert record["baseline"]["evaluations"] == 21


def minimal_record() -> dict:
    return {
        "started_at": "2026-12-02T08:32:22Z",
        "provider": "groq",
        "model_id": "qwen/qwen3.8-27b",
        "measured": [{"angle_deg": 45.0, "offset_mm": -1.2, "verdict": "violated", "gap_mm": 0.8}],
        "baseline": {"angles_deg": [0.0, 45.0], "offsets_mm": [-1.2, 0.0]},
    }


def write_record(tmp_path: Path, record: dict) -> Path:
    path = tmp_path / "analyst-test.json"
    path.write_text(json.dumps(record), encoding="utf-8")
    return path


def test_a_minimal_record_loads(tmp_path):
    module = plot()
    assert module.load_record(write_record(tmp_path, minimal_record()))["measured"]


def test_a_record_with_a_credential_or_a_credentialed_url_is_refused(tmp_path):
    module = plot()
    keyed = minimal_record()
    keyed["api_key"] = "gsk_abcdefghijklmnopqrstuvwx"
    with pytest.raises(module.RecordError, match="credential"):
        module.load_record(write_record(tmp_path, keyed))
    linked = minimal_record()
    linked["base_url"] = "https://user:password@api.groq.com/openai/v1"
    with pytest.raises(module.RecordError, match="credentialed URL"):
        module.load_record(write_record(tmp_path, linked))


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("angle_deg", True),
        ("angle_deg", float("nan")),
        ("angle_deg", "45"),
        ("angle_deg", 91.0),
        ("offset_mm", float("inf")),
        ("offset_mm", -1.3),
        ("gap_mm", None),
    ],
)
def test_a_measured_row_with_a_bad_number_is_refused(tmp_path, field, value):
    module = plot()
    record = minimal_record()
    record["measured"][0][field] = value
    with pytest.raises(module.RecordError):
        module.load_record(write_record(tmp_path, record))


@pytest.mark.parametrize("value", [True, float("nan"), "0", 91.0, -1.3])
def test_a_baseline_value_outside_the_fixture_is_refused(tmp_path, value):
    module = plot()
    record = minimal_record()
    record["baseline"]["angles_deg"] = [0.0, value]
    with pytest.raises(module.RecordError):
        module.load_record(write_record(tmp_path, record))


@pytest.mark.parametrize("path", RECORD_PATHS, ids=lambda p: p.stem)
def test_each_committed_record_holds_no_key_and_no_credentialed_url(path):
    module = plot()
    text = path.read_text(encoding="utf-8")
    assert not module.credential_found(text)
    assert not module.credentialed_url_found(text)
    assert "GROQ_API_KEY" not in text
    assert re.search(r"https?://[^\s\"']+@", text) is None


@settings(max_examples=40, deadline=None)
@given(
    secret=st.from_regex(r"gsk_[A-Za-z0-9]{24}", fullmatch=True),
    user=st.from_regex(r"[a-z]{3,8}", fullmatch=True),
    password=st.from_regex(r"[A-Za-z0-9]{8,16}", fullmatch=True),
)
def test_property_a_committed_record_holds_no_credential_or_credentialed_url(
    secret, user, password
):
    module = plot()
    for text in COMMITTED.values():
        assert not module.credential_found(text)
        assert not module.credentialed_url_found(text)
    assert module.credential_found(f'{{"api_key": "{secret}"}}')
    assert module.credential_found(f"GROQ_API_KEY={secret}")
    assert module.credentialed_url_found(f"https://{user}:{password}@api.groq.com/openai/v1")


def test_the_region_outline_lies_on_the_oracle_requirement_contour():
    module = plot()
    outline = module.violation_outline()
    assert len(outline) >= 4
    for angle, offset in outline:
        assert module.ANGLE_RANGE_DEG[0] <= angle <= module.ANGLE_RANGE_DEG[1]
        assert module.OFFSET_RANGE_MM[0] <= offset <= module.OFFSET_RANGE_MM[1]
        assert module.gap(angle, offset) == pytest.approx(module.REQUIREMENT_MM, abs=1e-7)


def test_the_region_holds_the_planted_violation_and_no_nominal_pose():
    module = plot()
    outline = module.violation_outline()
    smallest, angle, offset = module.region_minimum()
    assert smallest == pytest.approx(0.8, abs=1e-9)
    assert (angle, offset) == (45.0, -1.2)
    assert module.point_in_polygon(outline, 45.0, -1.2)
    assert not module.point_in_polygon(outline, 45.0, 0.0)
    assert not module.point_in_polygon(outline, 0.0, -1.2)
    assert not module.point_in_polygon(outline, 90.0, -1.2)


def test_the_outline_matches_a_dense_oracle_scan_within_one_sampling_step():
    module = plot()
    outline = module.violation_outline()
    mismatches = []
    inside = 0
    for index in range(361):
        angle = index * 0.25
        for column in range(121):
            offset = -1.2 + column * 0.02
            truth = module.gap(angle, offset) < module.REQUIREMENT_MM
            inside += truth
            if module.point_in_polygon(outline, angle, offset) != truth:
                mismatches.append((angle, offset))
    assert inside > 0, "the dense scan must see the violating region"
    assert 0 < len(mismatches) < 300, "the outline must approximate, not copy, the scan"
    for angle, offset in mismatches:
        assert distance_in_steps(outline, angle, offset) <= 1.0


@settings(max_examples=150, deadline=None)
@given(
    angle=st.floats(min_value=0.0, max_value=90.0),
    offset=st.floats(min_value=-1.2, max_value=1.2),
)
def test_property_the_region_is_the_oracle_sub_requirement_region(angle, offset):
    module = plot()
    clearance = module.gap(angle, offset)
    if abs(clearance - module.REQUIREMENT_MM) > 0.05:
        assert module.point_in_polygon(module.violation_outline(), angle, offset) == (
            clearance < module.REQUIREMENT_MM
        )


@pytest.mark.parametrize("theme", ["light", "dark"])
@pytest.mark.parametrize("path", RECORD_PATHS, ids=lambda p: p.stem)
def test_the_drawn_points_are_the_measured_rows_in_request_order(path, theme):
    module = plot()
    record = record_for(path)
    drawn = elements(module.render(record, theme), "measured")
    assert len(drawn) == len(record["measured"])
    for index, (element, row) in enumerate(zip(drawn, record["measured"], strict=True), start=1):
        assert element.get("data-index") == str(index)
        assert float(element.get("data-angle")) == row["angle_deg"]
        assert float(element.get("data-offset")) == row["offset_mm"]
        assert element.get("data-verdict") == row["verdict"]
        assert float(element.get("data-gap")) == row["gap_mm"]
        dot = child(element, "measured-dot")
        assert float(dot.get("cx")) == pytest.approx(module.x(row["angle_deg"]), abs=0.051)
        assert float(dot.get("cy")) == pytest.approx(module.y(row["offset_mm"]), abs=0.051)
        assert child(element, "measured-number").text == str(index)


@pytest.mark.parametrize("theme", ["light", "dark"])
@pytest.mark.parametrize("path", RECORD_PATHS, ids=lambda p: p.stem)
def test_the_point_numbers_stay_inside_the_plot_and_do_not_overlap(path, theme):
    module = plot()
    drawn = elements(module.render(record_for(path), theme), "measured")
    boxes = []
    for element in drawn:
        label_x = float(element.get("data-label-x"))
        label_y = float(element.get("data-label-y"))
        assert module.PLOT_LEFT <= label_x <= module.PLOT_RIGHT
        assert module.PLOT_TOP <= label_y <= module.PLOT_BOTTOM
        boxes.append((label_x, label_y))
    for index, (x1, y1) in enumerate(boxes):
        for x2, y2 in boxes[index + 1 :]:
            assert abs(x1 - x2) >= 20 or abs(y1 - y2) >= 16


@pytest.mark.parametrize("theme", ["light", "dark"])
@pytest.mark.parametrize("path", RECORD_PATHS, ids=lambda p: p.stem)
def test_the_baseline_crosses_are_the_record_grid(path, theme):
    module = plot()
    record = record_for(path)
    baseline = record["baseline"]
    expected = {
        (angle, offset) for angle in baseline["angles_deg"] for offset in baseline["offsets_mm"]
    }
    crosses = elements(module.render(record, theme), "baseline")
    assert len(expected) == 21
    assert len(crosses) == len(expected)
    assert {
        (float(el.get("data-angle")), float(el.get("data-offset"))) for el in crosses
    } == expected


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_the_figure_carries_title_description_counts_and_the_requirement(theme):
    module = plot()
    record = record_for(RECORD_PATHS[0])
    svg = module.render(record, theme)
    assert "<title>" in svg and "<desc>" in svg
    assert svg.count('class="measured"') == len(record["measured"])
    assert svg.count('class="baseline"') == 21
    assert svg.count('class="violation-region"') == 1
    assert "1.5 mm" in svg
    assert module.THEMES[theme]["text"] in svg


@pytest.mark.parametrize("theme", ["light", "dark"])
@pytest.mark.parametrize("path", RECORD_PATHS, ids=lambda p: p.stem)
def test_the_committed_figure_equals_the_generated_one(path, theme):
    module = plot()
    committed = (ROOT / "assets" / module.output_name(path, theme)).read_text(encoding="utf-8")
    assert committed == module.render(record_for(path), theme), (
        "run: .venv/bin/python scripts/make_coverage_plot.py"
    )


@pytest.mark.parametrize("path", RECORD_PATHS, ids=lambda p: p.stem)
def test_light_and_dark_share_signal_colours_and_differ_in_neutrals(path):
    module = plot()
    record = record_for(path)
    light, dark = module.render(record, "light"), module.render(record, "dark")
    assert light != dark
    for svg in (light, dark):
        assert module.MEASURED_COLOUR in svg
        assert module.VIOLATION_COLOUR in svg
    assert "#1f2933" in light and "#e8edf0" in dark


@pytest.mark.parametrize("path", RECORD_PATHS, ids=lambda p: p.stem)
def test_the_caption_names_one_run_the_box_and_no_rate(path):
    module = plot()
    record = record_for(path)
    text = module.caption(record)
    assert "one recorded run" in text
    assert "0 to 90 degrees" in text
    assert "-1.2 to 1.2 mm" in text
    assert str(len(record["measured"])) in text
    assert "no rate" in text and "no speed comparison" in text
    assert "faster" not in text and "quicker" not in text
    smallest = min(row["gap_mm"] for row in record["measured"])
    assert f"{smallest:.2f}" in text
    assert f"{module.region_minimum()[0]:.2f}" in text


def test_main_writes_a_light_and_dark_map_for_every_record(tmp_path):
    module = plot()
    module.main(RECORDED, tmp_path)
    names = {path.name for path in tmp_path.glob("*.svg")}
    assert names == {
        module.output_name(path, theme) for path in RECORD_PATHS for theme in ("light", "dark")
    }


def test_the_readme_shows_the_19_pose_run_and_the_failure_found_run_side_by_side():
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "assets/coverage-2026-12-02-low-budget-exhausted-19-poses-light.svg" in text
    assert "assets/coverage-2026-12-02-none-failure-found-14-poses-light.svg" in text
    assert "one recorded run" in text
    assert "no rate" in text and "no speed comparison" in text
    assert "—" not in text and "–" not in text


def test_the_assets_readme_documents_the_command_and_the_recorded_inputs():
    text = (ROOT / "assets" / "README.md").read_text(encoding="utf-8")
    assert "scripts/make_coverage_plot.py" in text
    assert "assets/recorded" in text
    assert "coverage-" in text
