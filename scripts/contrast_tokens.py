#!/usr/bin/env python3
# SPDX-License-Identifier: EUPL-1.2
"""Compute WCAG contrast from the viewer token file (issue 26).

The token file is the only colour source under ``web/src``. Dark is read from ``:root`` and light
from ``:root[data-theme="light"]``; light inherits any token it does not override. Body text pairs
need 4.5:1, large text and graphical objects need 3:1. A missing token or a failing pair exits 1.

    .venv/bin/python scripts/contrast_tokens.py
    .venv/bin/python scripts/contrast_tokens.py --tokens path/to/tokens.css
"""

import argparse
import re
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_TOKENS = ROOT / "web" / "src" / "theme" / "tokens.css"
HEX_COLOR = re.compile(r"#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})\b")
CUSTOM_PROPERTY = re.compile(r"(--[a-z0-9-]+)\s*:\s*(#[0-9a-fA-F]{3,6})\b")
DARK_BLOCK = re.compile(r":root\s*\{(.*?)\}", re.DOTALL)
LIGHT_BLOCK = re.compile(r""":root\[data-theme=["']light["']\]\s*\{(.*?)\}""", re.DOTALL)


@dataclass(frozen=True)
class Pair:
    label: str
    foreground: str
    background: str
    required: float


@dataclass(frozen=True)
class Result:
    mode: str
    label: str
    ratio: float
    required: float
    passed: bool
    detail: str = ""


PAIRS = (
    Pair("body text on background", "--color-text", "--color-background", 4.5),
    Pair("body text on surface", "--color-text", "--color-surface", 4.5),
    Pair("muted text on background", "--color-text-muted", "--color-background", 4.5),
    Pair("muted text on surface", "--color-text-muted", "--color-surface", 4.5),
    Pair("gap signal on background", "--color-gap", "--color-background", 3.0),
    Pair("gap signal on surface", "--color-gap", "--color-surface", 3.0),
    Pair("violation signal on background", "--color-violation", "--color-background", 3.0),
    Pair("violation signal on surface", "--color-violation", "--color-surface", 3.0),
    Pair("focus ring on background", "--focus-ring", "--color-background", 3.0),
    Pair("focus ring on surface", "--focus-ring", "--color-surface", 3.0),
    Pair("text on gap signal", "--color-on-signal", "--color-gap", 4.5),
    Pair("text on violation signal", "--color-on-signal", "--color-violation", 4.5),
    Pair("body text on the guide background", "--color-text", "--color-guide-bg", 4.5),
    Pair("muted text on the guide background", "--color-text-muted", "--color-guide-bg", 4.5),
    Pair("gap text on surface", "--color-gap", "--color-surface", 4.5),
    Pair("caution text on surface", "--color-unknown", "--color-surface", 4.5),
    Pair("clear text on surface", "--color-clear", "--color-surface", 4.5),
    Pair("violation text on surface", "--color-violation", "--color-surface", 4.5),
    Pair("pin in the 3D view", "--scene-pin", "--scene-background", 3.0),
    Pair("obstacle in the 3D view", "--scene-obstacle", "--scene-background", 3.0),
    Pair("other piece in the 3D view", "--scene-piece-other", "--scene-background", 3.0),
)


def _expand(hex_color: str) -> str:
    value = hex_color.lstrip("#")
    if len(value) == 3:
        value = "".join(channel * 2 for channel in value)
    return value.lower()


def relative_luminance(hex_color: str) -> float:
    """WCAG 2.x relative luminance of one sRGB colour."""
    if HEX_COLOR.fullmatch(hex_color) is None:
        raise ValueError(f"not a hex colour: {hex_color!r}")
    channels = [int(part, 16) / 255.0 for part in re.findall("..", _expand(hex_color))]
    linear = [
        channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4
        for channel in channels
    ]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast_ratio(first: str, second: str) -> float:
    """The WCAG contrast ratio, independent of argument order."""
    lighter, darker = sorted((relative_luminance(first), relative_luminance(second)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


def _block(pattern: re.Pattern[str], text: str) -> dict[str, str]:
    match = pattern.search(text)
    if match is None:
        return {}
    return dict(CUSTOM_PROPERTY.findall(match.group(1)))


def parse_tokens(text: str) -> dict[str, dict[str, str]]:
    """Read dark and light custom properties; light inherits the dark values."""
    dark = _block(DARK_BLOCK, text)
    light = {**dark, **_block(LIGHT_BLOCK, text)}
    return {"dark": dark, "light": light}


def check_tokens(text: str) -> list[Result]:
    tokens = parse_tokens(text)
    results: list[Result] = []
    for mode in ("dark", "light"):
        values = tokens[mode]
        for pair in PAIRS:
            foreground = values.get(pair.foreground)
            background = values.get(pair.background)
            if foreground is None or background is None:
                missing = pair.foreground if foreground is None else pair.background
                results.append(
                    Result(mode, pair.label, 0.0, pair.required, False, f"missing {missing}")
                )
                continue
            ratio = contrast_ratio(foreground, background)
            results.append(
                Result(
                    mode,
                    pair.label,
                    ratio,
                    pair.required,
                    ratio >= pair.required,
                )
            )
    return results


def format_report(results: list[Result]) -> str:
    lines = []
    for result in results:
        status = "PASS" if result.passed else "FAIL"
        value = result.detail if result.detail else f"{result.ratio:.2f}:1"
        lines.append(
            f"{result.mode}: {result.label}: {value} need {result.required:.1f}:1 {status}"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tokens", type=Path, default=DEFAULT_TOKENS)
    args = parser.parse_args(argv)
    try:
        text = args.tokens.read_text(encoding="utf-8")
    except OSError as exc:
        print(f"FAIL: cannot read {args.tokens}: {exc}")
        return 1
    results = check_tokens(text)
    print(format_report(results))
    failed = [result for result in results if not result.passed]
    if failed:
        print(f"FAIL contrast: {len(failed)} pair(s) below the requirement")
        return 1
    print(f"OK contrast: {len(results)} pairs in dark and light meet the requirement")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
