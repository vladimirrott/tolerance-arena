# SPDX-License-Identifier: EUPL-1.2
"""Draw the README figure: the pin-obstacle gap against the arm angle, from the analytic oracle.

    .venv/bin/python scripts/make_gap_plot.py

Writes assets/gap-light.svg and assets/gap-dark.svg. The numbers come from
``tolerance_arena.oracle`` only, and ``tests/test_gap_plot.py`` fails when a committed file differs
from what this script draws, so the figure cannot drift from the numbers.
"""

from __future__ import annotations

import sys
from pathlib import Path

from tolerance_arena.oracle import reference_clearance_mm

WIDTH, HEIGHT = 880, 400
LEFT, RIGHT, TOP, BOTTOM = 64, 28, 28, 56
Y_MAX_MM = 30.0
REQUIREMENT_MM = 1.5
SHIFT_MM = -1.2
GRID_ANGLES_DEG = (0, 30, 60, 90)
FOUND_ANGLE_DEG = 45
ORANGE, TEAL = "#ff8a3d", "#3ed0b4"
THEMES = {
    "light": {"text": "#1f2933", "grid": "#d0d7de", "nominal": "#6b7885"},
    "dark": {"text": "#e8edf0", "grid": "#30363d", "nominal": "#8a98a3"},
}


def gap(angle_deg: float, offset_mm: float) -> float:
    return reference_clearance_mm(angle_deg, offset_mm)


def minimum_gap(offset_mm: float) -> tuple[float, float]:
    """The angle in 0..90 (0.5 degree steps) with the smallest gap, and that gap."""
    angles = [step / 2 for step in range(181)]
    return min(((a, gap(a, offset_mm)) for a in angles), key=lambda point: point[1])


def _x(angle_deg: float) -> float:
    return LEFT + angle_deg / 90 * (WIDTH - LEFT - RIGHT)


def _y(gap_mm: float) -> float:
    return TOP + (1 - gap_mm / Y_MAX_MM) * (HEIGHT - TOP - BOTTOM)


def _curve(offset_mm: float) -> str:
    angles = [step / 2 for step in range(181)]
    return " ".join(f"{_x(a):.1f},{_y(gap(a, offset_mm)):.1f}" for a in angles)


def _text(x: float, y: float, content: str, anchor: str = "start", weight: str = "400") -> str:
    return (
        f'<text x="{x:.1f}" y="{y:.1f}" text-anchor="{anchor}" font-weight="{weight}">'
        f"{content}</text>"
    )


def render(theme: str) -> str:
    colour = THEMES[theme]
    parts: list[str] = []
    for tick in (0, 10, 20, 30):
        parts.append(
            f'<line x1="{LEFT}" x2="{WIDTH - RIGHT}" y1="{_y(tick):.1f}" y2="{_y(tick):.1f}" '
            f'stroke="{colour["grid"]}" stroke-width="1"/>'
        )
        parts.append(_text(LEFT - 10, _y(tick) + 4, f"{tick}", "end"))
    for tick in range(0, 91, 15):
        parts.append(_text(_x(tick), HEIGHT - BOTTOM + 22, f"{tick}°", "middle"))
    parts.append(_text((LEFT + WIDTH - RIGHT) / 2, HEIGHT - 10, "arm angle", "middle"))
    parts.append(_text(16, TOP - 10, "gap between pin and obstacle (mm)"))

    parts.append(
        f'<polyline points="{_curve(0.0)}" fill="none" stroke="{colour["nominal"]}" '
        'stroke-width="2.5" stroke-dasharray="2 5" stroke-linecap="round"/>'
    )
    parts.append(
        f'<polyline points="{_curve(SHIFT_MM)}" fill="none" stroke="{TEAL}" stroke-width="3.5" '
        'stroke-linejoin="round"/>'
    )
    parts.append(
        f'<line x1="{LEFT}" x2="{WIDTH - RIGHT}" y1="{_y(REQUIREMENT_MM):.1f}" '
        f'y2="{_y(REQUIREMENT_MM):.1f}" stroke="{ORANGE}" stroke-width="2" stroke-dasharray="8 6"/>'
    )
    parts.append(_text(WIDTH - RIGHT, _y(REQUIREMENT_MM) - 8, "requirement 1.5 mm", "end", "600"))

    for angle in GRID_ANGLES_DEG:
        parts.append(
            f'<circle class="miss" cx="{_x(angle):.1f}" cy="{_y(gap(angle, SHIFT_MM)):.1f}" r="7" '
            f'fill="none" stroke="{colour["text"]}" stroke-width="2.5"/>'
        )
    low = min(gap(angle, SHIFT_MM) for angle in GRID_ANGLES_DEG)
    parts.append(_text(_x(61), _y(low) + 30, f"4 grid angles, smallest gap {low:.2f} mm", "start"))

    found = gap(FOUND_ANGLE_DEG, SHIFT_MM)
    parts.append(
        f'<circle class="found" cx="{_x(FOUND_ANGLE_DEG):.1f}" cy="{_y(found):.1f}" r="8" '
        f'fill="{ORANGE}" stroke="{colour["text"]}" stroke-width="2"/>'
    )
    parts.append(
        f'<line x1="{_x(FOUND_ANGLE_DEG):.1f}" x2="{_x(FOUND_ANGLE_DEG):.1f}" '
        f'y1="{_y(found) - 12:.1f}" y2="{_y(9):.1f}" stroke="{ORANGE}" stroke-width="2"/>'
    )
    parts.append(
        _text(
            _x(FOUND_ANGLE_DEG), _y(9) - 8, f"45\u00b0: {found:.1f} mm, violated", "middle", "700"
        )
    )
    nominal = gap(FOUND_ANGLE_DEG, 0.0)
    legend_x, legend_y = _x(24), _y(27)
    parts.append(
        f'<line x1="{legend_x:.1f}" x2="{legend_x + 34:.1f}" y1="{legend_y:.1f}" '
        f'y2="{legend_y:.1f}" stroke="{TEAL}" stroke-width="3.5"/>'
    )
    parts.append(
        _text(legend_x + 44, legend_y + 5, "obstacle shifted 1.2 mm inward", "start", "600")
    )
    parts.append(
        f'<line x1="{legend_x:.1f}" x2="{legend_x + 34:.1f}" y1="{legend_y + 26:.1f}" '
        f'y2="{legend_y + 26:.1f}" stroke="{colour["nominal"]}" stroke-width="2.5" '
        'stroke-dasharray="2 5" stroke-linecap="round"/>'
    )
    parts.append(
        _text(legend_x + 44, legend_y + 31, f"nominal placement, minimum {nominal:.1f} mm", "start")
    )

    title = "Gap against arm angle: four grid angles miss a 0.8 mm failure at 45 degrees"
    desc = (
        "The pin-obstacle gap in millimetres for arm angles from 0 to 90 degrees, from the "
        "analytic oracle. With the obstacle shifted 1.2 mm inward the gap falls to 0.8 mm at "
        "45 degrees, below the 1.5 mm requirement. Four grid angles (0, 30, 60, 90) all "
        "stay above 8 mm."
    )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {HEIGHT}" '
        f'width="{WIDTH}" height="{HEIGHT}" role="img" font-family="Inter, system-ui, sans-serif" '
        f'font-size="14" fill="{colour["text"]}">\n'
        f"<title>{title}</title>\n<desc>{desc}</desc>\n" + "\n".join(parts) + "\n</svg>\n"
    )


def main(out: Path) -> None:
    for theme in THEMES:
        (out / f"gap-{theme}.svg").write_text(render(theme))


if __name__ == "__main__":
    main(Path(__file__).resolve().parents[1] / "assets")
    print("wrote assets/gap-light.svg and assets/gap-dark.svg", file=sys.stderr)
