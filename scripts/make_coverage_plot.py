# SPDX-License-Identifier: EUPL-1.2
"""Draw a coverage map of one recorded analyst run, in light and dark.

    .venv/bin/python scripts/make_coverage_plot.py

Reads every sanitised ``assets/recorded/analyst-*.json`` and writes
``assets/coverage-<record slug>-light.svg`` and ``-dark.svg``. The shaded region is the set where
``tolerance_arena.oracle`` puts the analytic gap below the frozen 1.5 mm requirement. The numbered
points are the ``measured`` rows of the record in request order, and the crosses are the record's
baseline grid. The caption states one recorded run and the box. It claims no rate and no speed
comparison with numerical search. ``tests/test_coverage_plot.py`` fails when a committed file
differs from what this script draws, when a point leaves the record, or when the region leaves the
oracle.
"""

from __future__ import annotations

import json
import math
import re
import sys
from pathlib import Path
from xml.sax.saxutils import escape

from tolerance_arena.oracle import ANGLE_RANGE_DEG, OFFSET_RANGE_MM, reference_clearance_mm

WIDTH, HEIGHT = 900, 640
LEFT, RIGHT, TOP, BOTTOM = 80, 30, 64, 80
PLOT_LEFT, PLOT_RIGHT = LEFT + 14, WIDTH - RIGHT - 14
PLOT_TOP, PLOT_BOTTOM = TOP + 14, HEIGHT - BOTTOM - 14
REQUIREMENT_MM = 1.5
OUTLINE_ANGLE_STEP_DEG = 0.5
MEASURED_COLOUR, VIOLATION_COLOUR = "#3ed0b4", "#ff8a3d"
FONT_TEXT = "'IBM Plex Sans', system-ui, sans-serif"
FONT_MONO = "'IBM Plex Mono', ui-monospace, monospace"
LABEL_WIDTH_PX, LABEL_HEIGHT_PX = 22, 16
THEMES = {
    "light": {
        "text": "#1f2933",
        "grid": "#d0d7de",
        "muted": "#6b7885",
        "halo": "#f4f6f8",
        "region_opacity": "0.22",
    },
    "dark": {
        "text": "#e8edf0",
        "grid": "#30363d",
        "muted": "#8a98a3",
        "halo": "#0d1117",
        "region_opacity": "0.30",
    },
}
_KEY_PATTERNS = (
    re.compile(r"\bgsk_[A-Za-z0-9]{10,}\b"),
    re.compile(r"\bsk-[A-Za-z0-9]{16,}\b"),
    re.compile(r"\bGROQ_API_KEY\s*[:=]\s*\S+"),
    re.compile(
        r"""(?ix)(?:["']?api[_-]?key["']?|authorization|token|secret)["']?\s*[:=]\s*["'][^"']+"""
    ),
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{8,}"),
)
_CREDENTIALED_URL = re.compile(r"https?://[^\s/\"'<>@]+:[^\s/\"'<>@]+@", re.IGNORECASE)


class RecordError(ValueError):
    """A record is malformed or holds a credential."""


def credential_found(text: str) -> bool:
    return any(pattern.search(text) for pattern in _KEY_PATTERNS)


def credentialed_url_found(text: str) -> bool:
    return _CREDENTIALED_URL.search(text) is not None


def _finite_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def load_record(path: Path) -> dict:
    """Read one record, refusing a credential, a credentialed URL or a bad coordinate."""
    text = Path(path).read_text(encoding="utf-8")
    if credential_found(text):
        raise RecordError("record holds a credential")
    if credentialed_url_found(text):
        raise RecordError("record holds a credentialed URL")
    try:
        record = json.loads(text)
    except json.JSONDecodeError as exc:
        raise RecordError("record is not JSON") from exc
    if not isinstance(record, dict):
        raise RecordError("record is not an object")
    measured = record.get("measured")
    if not isinstance(measured, list) or not measured:
        raise RecordError("record has no measured rows")
    for row in measured:
        if not isinstance(row, dict):
            raise RecordError("measured row is not an object")
        for field in ("angle_deg", "offset_mm", "gap_mm"):
            if not _finite_number(row.get(field)):
                raise RecordError(f"measured row has no finite {field}")
        if not ANGLE_RANGE_DEG[0] <= row["angle_deg"] <= ANGLE_RANGE_DEG[1]:
            raise RecordError("measured row leaves the angle bounds")
        if not OFFSET_RANGE_MM[0] <= row["offset_mm"] <= OFFSET_RANGE_MM[1]:
            raise RecordError("measured row leaves the offset bounds")
        if row.get("verdict") not in {"satisfied", "violated", "indeterminate"}:
            raise RecordError("measured row has an unknown verdict")
    baseline = record.get("baseline")
    if not isinstance(baseline, dict):
        raise RecordError("record has no baseline")
    for field, (low, high) in (
        ("angles_deg", ANGLE_RANGE_DEG),
        ("offsets_mm", OFFSET_RANGE_MM),
    ):
        values = baseline.get(field)
        if not isinstance(values, list) or not values:
            raise RecordError(f"baseline has no {field}")
        for value in values:
            if not _finite_number(value) or not low <= value <= high:
                raise RecordError(f"baseline {field} leaves the fixture bounds")
    return record


def slug(path: Path) -> str:
    return Path(path).stem.removeprefix("analyst-")


def output_name(path: Path, theme: str) -> str:
    return f"coverage-{slug(path)}-{theme}.svg"


def gap(angle_deg: float, offset_mm: float) -> float:
    return reference_clearance_mm(angle_deg, offset_mm)


def x(angle_deg: float) -> float:
    return PLOT_LEFT + (angle_deg - ANGLE_RANGE_DEG[0]) / (
        ANGLE_RANGE_DEG[1] - ANGLE_RANGE_DEG[0]
    ) * (PLOT_RIGHT - PLOT_LEFT)


def y(offset_mm: float) -> float:
    return PLOT_BOTTOM - (offset_mm - OFFSET_RANGE_MM[0]) / (
        OFFSET_RANGE_MM[1] - OFFSET_RANGE_MM[0]
    ) * (PLOT_BOTTOM - PLOT_TOP)


def _offset_root(angle_deg: float) -> float | None:
    low, high = OFFSET_RANGE_MM
    if gap(angle_deg, low) >= REQUIREMENT_MM:
        return None
    if gap(angle_deg, high) < REQUIREMENT_MM:
        return high
    for _ in range(80):
        middle = (low + high) / 2
        if gap(angle_deg, middle) < REQUIREMENT_MM:
            low = middle
        else:
            high = middle
    return (low + high) / 2


def _end_angle(inside: float, outside: float) -> float:
    """The angle between ``inside`` (violating at the lowest offset) and ``outside``."""
    for _ in range(80):
        middle = (inside + outside) / 2
        if gap(middle, OFFSET_RANGE_MM[0]) < REQUIREMENT_MM:
            inside = middle
        else:
            outside = middle
    return (inside + outside) / 2


def violation_outline(
    angle_step_deg: float = OUTLINE_ANGLE_STEP_DEG,
) -> list[tuple[float, float]]:
    """The offset where the oracle gap equals the requirement, from one end angle to the other."""
    start = _end_angle(45.0, ANGLE_RANGE_DEG[0])
    end = _end_angle(45.0, ANGLE_RANGE_DEG[1])
    angles = [start]
    following = math.ceil(start / angle_step_deg) * angle_step_deg
    if following <= start:
        following += angle_step_deg
    while following < end:
        angles.append(following)
        following += angle_step_deg
    angles.append(end)
    outline = []
    for angle in angles:
        offset = _offset_root(angle)
        outline.append((angle, OFFSET_RANGE_MM[0] if offset is None else offset))
    return outline


def point_in_polygon(outline: list[tuple[float, float]], angle: float, offset: float) -> bool:
    """Ray casting in data coordinates. A point on the boundary counts as inside."""
    inside = False
    for index, (x1, y1) in enumerate(outline):
        x2, y2 = outline[index - 1]
        if abs((x2 - x1) * (offset - y1) - (y2 - y1) * (angle - x1)) <= 1e-12 and (
            min(x1, x2) - 1e-12 <= angle <= max(x1, x2) + 1e-12
            and min(y1, y2) - 1e-12 <= offset <= max(y1, y2) + 1e-12
        ):
            return True
        if (y1 > offset) != (y2 > offset):
            crossing = (x2 - x1) * (offset - y1) / (y2 - y1) + x1
            if angle < crossing:
                inside = not inside
    return inside


def region_minimum() -> tuple[float, float, float]:
    """The smallest oracle gap in the box and its pose, from a scan that includes 45 and -1.2."""
    best = (math.inf, ANGLE_RANGE_DEG[0], OFFSET_RANGE_MM[0])
    for index in range(181):
        angle = ANGLE_RANGE_DEG[0] + index * 0.5
        for column in range(121):
            offset = OFFSET_RANGE_MM[0] + column * 0.02
            clearance = gap(angle, offset)
            if clearance < best[0]:
                best = (clearance, angle, offset)
    return best


def baseline_points(record: dict) -> list[tuple[float, float]]:
    baseline = record["baseline"]
    return [
        (float(angle), float(offset))
        for angle in baseline["angles_deg"]
        for offset in baseline["offsets_mm"]
    ]


def caption(record: dict) -> str:
    measured = record["measured"]
    date = str(record.get("started_at", "unknown"))[:10]
    provider = record.get("provider", "unknown")
    model = record.get("model_id", "unknown")
    smallest = min(measured, key=lambda row: float(row["gap_mm"]))
    region_gap, region_angle, region_offset = region_minimum()
    found = (
        "found a violation"
        if any(row["verdict"] == "violated" for row in measured)
        else "found no violation"
    )
    return (
        f"Coverage of one recorded run of {date} ({model} on {provider}). "
        f"The box is 0 to 90 degrees by -1.2 to 1.2 mm. "
        f"The shaded region is where the analytic gap is below the 1.5 mm requirement, "
        f"down to {region_gap:.2f} mm at {region_angle:g} degrees and {region_offset:g} mm. "
        f"The {len(measured)} numbered points are the poses measured in this run in request order, "
        f"and the {len(baseline_points(record))} crosses are the baseline grid. "
        f"This run {found}; its smallest measured gap is {float(smallest['gap_mm']):.2f} mm "
        f"at {float(smallest['angle_deg']):g} degrees and {float(smallest['offset_mm']):g} mm. "
        "One recorded run: it claims no rate and no speed comparison with numerical search."
    )


def _text(
    x_pos: float,
    y_pos: float,
    content: str,
    anchor: str = "start",
    weight: str = "400",
    css_class: str | None = None,
    extra: str = "",
) -> str:
    css = f' class="{css_class}"' if css_class else ""
    return (
        f'<text{css} x="{x_pos:.1f}" y="{y_pos:.1f}" text-anchor="{anchor}" '
        f'font-weight="{weight}"{extra}>{escape(content)}</text>'
    )


def _label_box(x_pos: float, y_pos: float) -> tuple[float, float, float, float]:
    return (x_pos, y_pos - LABEL_HEIGHT_PX, LABEL_WIDTH_PX, LABEL_HEIGHT_PX)


def _overlaps(
    first: tuple[float, float, float, float], second: tuple[float, float, float, float]
) -> bool:
    x1, y1, w1, h1 = first
    x2, y2, w2, h2 = second
    return not (x1 + w1 <= x2 or x2 + w2 <= x1 or y1 + h1 <= y2 or y2 + h2 <= y1)


def _label_positions(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Deterministic greedy placement: eight neighbours per point, then a wider ring."""
    placed: list[tuple[float, float, float, float]] = []
    positions = []
    for point_x, point_y in points:
        offsets = []
        for distance in (12, 24, 36, 52):
            offsets.extend(
                [
                    (distance, -14),
                    (-LABEL_WIDTH_PX - distance, -14),
                    (distance, 20),
                    (-LABEL_WIDTH_PX - distance, 20),
                    (distance, 4),
                    (-LABEL_WIDTH_PX - distance, 4),
                    (-LABEL_WIDTH_PX / 2, -distance - 6),
                    (-LABEL_WIDTH_PX / 2, distance + 10),
                ]
            )
        chosen = None
        for dx, dy in offsets:
            label_x, label_y = point_x + dx, point_y + dy
            box = _label_box(label_x, label_y)
            if not (
                PLOT_LEFT <= label_x
                and label_x + LABEL_WIDTH_PX <= PLOT_RIGHT
                and PLOT_TOP <= label_y - LABEL_HEIGHT_PX
                and label_y <= PLOT_BOTTOM
            ):
                continue
            if any(_overlaps(box, other) for other in placed):
                continue
            chosen = (label_x, label_y)
            break
        if chosen is None:
            chosen = (min(max(point_x + 12, PLOT_LEFT), PLOT_RIGHT - LABEL_WIDTH_PX), point_y + 4)
        placed.append(_label_box(*chosen))
        positions.append(chosen)
    return positions


def _cross(cx: float, cy: float, colour: str) -> str:
    return (
        f'<path d="M{cx - 4:.1f},{cy:.1f}h8 M{cx:.1f},{cy - 4:.1f}v8" fill="none" '
        f'stroke="{colour}" stroke-width="1.6"/>'
    )


def render(record: dict, theme: str) -> str:
    colour = THEMES[theme]
    measured = record["measured"]
    outline = violation_outline()
    region_points = " ".join(f"{x(a):.1f},{y(d):.1f}" for a, d in outline)
    parts: list[str] = []

    for tick in (-1.2, -0.6, 0.0, 0.6, 1.2):
        parts.append(
            f'<line x1="{PLOT_LEFT}" x2="{PLOT_RIGHT}" y1="{y(tick):.1f}" y2="{y(tick):.1f}" '
            f'stroke="{colour["grid"]}" stroke-width="1"/>'
        )
        parts.append(
            _text(
                LEFT - 10,
                y(tick) + 4,
                f"{tick:g}",
                "end",
                extra=f' font-family="{FONT_MONO}" font-size="12"',
            )
        )
    for tick in range(0, 91, 15):
        parts.append(
            f'<line x1="{x(tick):.1f}" x2="{x(tick):.1f}" y1="{PLOT_TOP}" y2="{PLOT_BOTTOM}" '
            f'stroke="{colour["grid"]}" stroke-width="1"/>'
        )
        parts.append(
            _text(
                x(tick),
                PLOT_BOTTOM + 24,
                f"{tick}°",
                "middle",
                extra=f' font-family="{FONT_MONO}" font-size="12"',
            )
        )
    parts.append(
        _text(
            18,
            (PLOT_TOP + PLOT_BOTTOM) / 2,
            "obstacle offset (mm)",
            "middle",
            extra=f' transform="rotate(-90 18 {(PLOT_TOP + PLOT_BOTTOM) / 2:.1f})"',
        )
    )
    parts.append(_text((PLOT_LEFT + PLOT_RIGHT) / 2, HEIGHT - 40, "arm angle (degrees)", "middle"))
    parts.append(
        _text(
            (PLOT_LEFT + PLOT_RIGHT) / 2,
            HEIGHT - 12,
            f"one recorded run, {str(record.get('started_at', 'unknown'))[:10]}",
            "middle",
            extra=f' font-size="12" fill="{colour["muted"]}"',
        )
    )

    parts.append(
        f'<polygon class="violation-region" points="{region_points}" fill="{VIOLATION_COLOUR}" '
        f'fill-opacity="{colour["region_opacity"]}" stroke="none"/>'
    )
    parts.append(
        f'<polyline class="violation-outline" points="{region_points}" fill="none" '
        f'stroke="{VIOLATION_COLOUR}" stroke-width="2" stroke-linejoin="round"/>'
    )

    for angle, offset in baseline_points(record):
        parts.append(
            f'<g class="baseline" data-angle="{angle!r}" data-offset="{offset!r}">'
            f"{_cross(x(angle), y(offset), colour['muted'])}</g>"
        )

    points = [(x(float(row["angle_deg"])), y(float(row["offset_mm"]))) for row in measured]
    for index, (row, (point_x, point_y), (label_x, label_y)) in enumerate(
        zip(measured, points, _label_positions(points), strict=True), start=1
    ):
        fill = VIOLATION_COLOUR if row["verdict"] == "violated" else MEASURED_COLOUR
        parts.append(
            f'<g class="measured" data-index="{index}" data-angle="{float(row["angle_deg"])!r}" '
            f'data-offset="{float(row["offset_mm"])!r}" data-verdict="{row["verdict"]}" '
            f'data-gap="{float(row["gap_mm"])!r}" data-label-x="{label_x:.1f}" '
            f'data-label-y="{label_y:.1f}">'
        )
        parts.append(
            f'<line class="leader" x1="{point_x:.1f}" y1="{point_y:.1f}" x2="{label_x:.1f}" '
            f'y2="{label_y - 4:.1f}" stroke="{colour["muted"]}" stroke-width="0.8"/>'
        )
        parts.append(
            f'<circle class="measured-dot" cx="{point_x:.1f}" cy="{point_y:.1f}" r="4.5" '
            f'fill="{fill}" stroke="{colour["halo"]}" stroke-width="1.5"/>'
        )
        parts.append(
            _text(
                label_x,
                label_y,
                str(index),
                css_class="measured-number",
                weight="600",
                extra=(
                    f' font-family="{FONT_MONO}" font-size="12" fill="{colour["text"]}" '
                    f'stroke="{colour["halo"]}" stroke-width="3" paint-order="stroke"'
                ),
            )
        )
        parts.append("</g>")

    legend_y = 26
    parts.append(
        f'<rect x="{PLOT_LEFT}" y="{legend_y - 12}" width="26" height="14" '
        f'fill="{VIOLATION_COLOUR}" fill-opacity="{colour["region_opacity"]}" '
        f'stroke="{VIOLATION_COLOUR}" stroke-width="1"/>'
    )
    parts.append(_text(PLOT_LEFT + 34, legend_y, "oracle gap below 1.5 mm"))
    parts.append(
        f'<circle cx="{PLOT_LEFT + 270}" cy="{legend_y - 5}" r="4.5" fill="{MEASURED_COLOUR}" '
        f'stroke="{colour["halo"]}" stroke-width="1.5"/>'
    )
    parts.append(_text(PLOT_LEFT + 282, legend_y, "measured pose, request order"))
    parts.append(_cross(PLOT_LEFT + 530, legend_y - 5, colour["muted"]))
    parts.append(
        _text(
            PLOT_LEFT + 542,
            legend_y,
            f"baseline grid ({len(baseline_points(record))} points)",
        )
    )

    found = (
        "a violation found"
        if any(row["verdict"] == "violated" for row in measured)
        else "no violation found"
    )
    title = f"Coverage of one recorded analyst run: {len(measured)} measured poses, {found}"
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {HEIGHT}" '
        f'width="{WIDTH}" height="{HEIGHT}" role="img" font-family="{FONT_TEXT}" '
        f'font-size="14" fill="{colour["text"]}">\n'
        f"<title>{escape(title)}</title>\n<desc>{escape(caption(record))}</desc>\n"
        + "\n".join(parts)
        + "\n</svg>\n"
    )


def main(recorded_dir: Path | None = None, out_dir: Path | None = None) -> None:
    root = Path(__file__).resolve().parents[1]
    recorded = Path(recorded_dir) if recorded_dir is not None else root / "assets" / "recorded"
    out = Path(out_dir) if out_dir is not None else root / "assets"
    out.mkdir(parents=True, exist_ok=True)
    paths = sorted(recorded.glob("analyst-*.json"))
    if not paths:
        raise RecordError(f"no records in {recorded}")
    for path in paths:
        record = load_record(path)
        for theme in THEMES:
            (out / output_name(path, theme)).write_text(render(record, theme), encoding="utf-8")
    print(
        f"wrote {len(paths) * len(THEMES)} coverage maps from {len(paths)} records", file=sys.stderr
    )


if __name__ == "__main__":
    main()
