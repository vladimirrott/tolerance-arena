# SPDX-License-Identifier: EUPL-1.2
"""Generate the ToleranceArena logo files into a directory.

The mark is a schematic of the one thing the tool measures: a pin (light disc) and an obstacle
(grey disc) face each other across a gap. The teal line is the measured gap. The dashed orange ring
is the obstacle at the position where the gap falls below the requirement. The disc sizes are
exaggerated; the gap ratio is real (nominal 2.0 mm, adverse 0.8 mm).

Text becomes outline paths, so every viewer draws the wordmark alike. Needs fontTools:

    uv run --with fonttools python scripts/make_brand.py assets

The two PNG cards are not written here. Open ``card-*.html`` in a browser and screenshot it, or run
Firefox with ``--headless --screenshot`` (the assets README gives the exact commands).
"""

from __future__ import annotations

import math
import pathlib
import sys

from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont

FONT = "/usr/share/fonts/opentype/inter/InterDisplay-{weight}.otf"  # Inter Display, SIL OFL 1.1
THEMES = {
    "dark": {
        "tile": "#11161a",
        "ink": "#e6ecef",
        "mid": "#7f8d96",
        "gap": "#38d1b8",
        "bad": "#ff7f35",
    },
    "light": {
        "tile": "#f4f6f7",
        "ink": "#1c262c",
        "mid": "#66747d",
        "gap": "#0d9a85",
        "bad": "#e0561a",
    },
}
BACKDROP = "#0b0e10"
DESC = (
    "A pin approaches a fixed obstacle. A teal line marks the measured gap between them. "
    "A dashed orange ring shows the obstacle at the position where the gap falls below "
    "the requirement."
)


def text_path(text: str, weight: str, size: float, tracking: float) -> tuple[str, float]:
    """Outline path of ``text`` with its origin at (0, 0) on the baseline, and its advance width."""
    font = TTFont(FONT.format(weight=weight))
    glyphs, cmap = font.getGlyphSet(), font.getBestCmap()
    scale = size / font["head"].unitsPerEm
    pen, cursor = SVGPathPen(glyphs), 0.0
    for char in text:
        name = cmap[ord(char)]
        glyphs[name].draw(TransformPen(pen, (scale, 0, 0, -scale, cursor * scale, 0)))
        cursor += font["hmtx"][name][0] + tracking * font["head"].unitsPerEm
    return pen.getCommands(), cursor * scale


def wordmark(theme: str, size: float) -> tuple[str, float]:
    ink = THEMES[theme]["ink"]
    left, left_width = text_path("Tolerance", "Medium", size, -0.012)
    right, right_width = text_path("Arena", "Bold", size, -0.012)
    shift = left_width + size * 0.02
    body = (
        f'<path d="{left}" fill="{ink}"/>'
        f'<path d="{right}" fill="{ink}" transform="translate({shift:.2f} 0)"/>'
    )
    return body, shift + right_width


def mark(theme: str, tile: bool) -> str:
    """The mark on a 256 x 256 field. Content spans x 48..218 and y 38..208."""
    c = THEMES[theme]
    radius, centres = 40.0, 127.3
    u = (math.cos(math.pi / 4), -math.sin(math.pi / 4))  # gap axis, up and to the right
    pin = (88.0, 168.0)

    def at(d: float) -> tuple[float, float]:
        return pin[0] + d * u[0], pin[1] + d * u[1]

    shift = 0.6 * (centres - 2 * radius)  # the real ratio: a 2.0 mm gap falls to 0.8 mm
    ghost, obstacle = at(centres - shift), at(centres)
    px, py = -u[1], u[0]

    def segment(d0: float, d1: float, colour: str, width: float) -> str:
        (x0, y0), (x1, y1) = at(d0), at(d1)
        return (
            f'<line x1="{x0:.2f}" y1="{y0:.2f}" x2="{x1:.2f}" y2="{y1:.2f}" '
            f'stroke="{colour}" stroke-width="{width}" stroke-linecap="round"/>'
        )

    def tick(d: float, colour: str) -> str:
        x, y = at(d)
        return (
            f'<line x1="{x - px * 15:.2f}" y1="{y - py * 15:.2f}" x2="{x + px * 15:.2f}" '
            f'y2="{y + py * 15:.2f}" stroke="{colour}" stroke-width="6" stroke-linecap="round"/>'
        )

    def disc(centre: tuple[float, float], extra: str) -> str:
        return f'<circle cx="{centre[0]:.2f}" cy="{centre[1]:.2f}" r="{radius}" {extra}/>'

    parts = [
        disc(obstacle, f'fill="{c["mid"]}"'),
        segment(radius, centres - radius, c["gap"], 6),
        tick(radius, c["gap"]),
        tick(centres - radius, c["gap"]),
        disc(ghost, f'fill="none" stroke="{c["bad"]}" stroke-width="6" stroke-dasharray="12 9"'),
        segment(radius, centres - shift - radius, c["bad"], 8),
        tick(centres - shift - radius, c["bad"]),
        disc(pin, f'fill="{c["ink"]}"'),
    ]
    inner = "".join(parts)
    if tile:
        backdrop = f'<rect width="256" height="256" rx="52" fill="{c["tile"]}"/>'
        return f'{backdrop}<g transform="translate(-5 5)">{inner}</g>'
    return inner


def svg(width: int, height: int, body: str, title: str, desc: str = DESC) -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" '
        f'height="{height}" role="img" aria-labelledby="t d">\n<title id="t">{title}</title>\n'
        f'<desc id="d">{desc}</desc>\n{body}\n</svg>\n'
    )


def lockup(theme: str) -> str:
    word, width = wordmark(theme, 104)
    body = (
        f'<g transform="translate(-42 -32)">{mark(theme, tile=False)}</g>'
        f'<g transform="translate(226 128)">{word}</g>'
    )
    return svg(int(226 + width + 6), 176, body, "ToleranceArena")


def card(width: int, height: int, mark_scale: float, word_size: float, tagline: str | None) -> str:
    """A full-bleed dark card: the mark above the wordmark, centred, with an optional tagline."""
    word, word_width = wordmark("dark", word_size)
    mark_size = 170 * mark_scale  # the content box of the mark, in pixels
    gap = word_size * 0.42
    tag_size = word_size * 0.26
    stack = mark_size + gap + word_size * 0.72 + (tag_size * 2.1 if tagline else 0)
    top = (height - stack) / 2
    word_y = top + mark_size + gap + word_size * 0.72
    mark_x = (width - mark_size) / 2 - 48 * mark_scale  # the content starts at x 48, y 38
    mark_y = top - 38 * mark_scale
    inner = mark("dark", tile=False)
    body = [
        f'<rect width="{width}" height="{height}" fill="{BACKDROP}"/>',
        f'<g transform="translate({mark_x:.2f} {mark_y:.2f}) scale({mark_scale})">{inner}</g>',
        f'<g transform="translate({(width - word_width) / 2:.2f} {word_y:.2f})">{word}</g>',
    ]
    if tagline:
        baseline = word_y + tag_size * 2.0
        face = "Inter Display, Inter, sans-serif"
        body.append(
            f'<text x="{width / 2}" y="{baseline:.2f}" text-anchor="middle" font-family="{face}" '
            f'font-size="{tag_size:.1f}" fill="{THEMES["dark"]["mid"]}">{tagline}</text>'
        )
    return svg(width, height, "".join(body), "ToleranceArena")


def main(out: pathlib.Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / "icon.svg").write_text(svg(256, 256, mark("dark", tile=True), "ToleranceArena icon"))
    for theme in ("dark", "light"):
        (out / f"logo-{theme}.svg").write_text(lockup(theme))
    # the two cards are screenshotted from these pages
    cards = {
        "card-social": card(
            1280, 640, 1.9, 96, "Replayable clearance checks for moving mechanisms"
        ),
        "card-devpost": card(1500, 1000, 3.1, 150, None),
    }
    for name, markup in cards.items():
        width = markup.split('width="')[1].split('"')[0]
        height = markup.split('height="')[1].split('"')[0]
        page = (
            f'<!doctype html><meta charset="utf-8"><title>{name}</title>'
            f"<style>html,body{{margin:0;background:{BACKDROP}}}svg{{display:block}}</style>"
            f"{markup}"
        )
        (out / f"{name}.html").write_text(page)
        print(name, width, "x", height)


if __name__ == "__main__":
    main(pathlib.Path(sys.argv[1]))
