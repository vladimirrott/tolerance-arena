#!/usr/bin/env python3
# SPDX-License-Identifier: EUPL-1.2
"""Scan the web source for the design patterns the steering file refuses (issue 26).

The match-and-refuse list is gradients, ``backdrop-filter``, side borders wider than 1 px, panel
radius above 12 px and the Inter font. ``--web-dir`` defaults to ``web/``; a ``src`` directory is
scanned when present, otherwise the given directory is scanned. ``node_modules``, ``dist``,
``coverage`` and hidden directories are skipped. The exit code is 1 on any hit.

    .venv/bin/python scripts/check_design.py
    .venv/bin/python scripts/check_design.py --web-dir runs/planted/web
"""

import argparse
import re
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_WEB = ROOT / "web"
SUFFIXES = {".css", ".html", ".js", ".jsx", ".ts", ".tsx"}
SKIP_DIRECTORIES = {"node_modules", "dist", "dist-demo", "coverage", ".vite", ".git"}

GRADIENT = re.compile(
    r"\b(?:linear|radial|conic|repeating-linear|repeating-radial)-gradient\s*\(", re.IGNORECASE
)
BACKDROP_FILTER = re.compile(r"(?<![\w-])backdrop-filter\s*:", re.IGNORECASE)
SIDE_BORDER = re.compile(
    r"border-(?:left|right|start|end|inline-start|inline-end)(?:-width)?\s*:\s*([^;}]+)",
    re.IGNORECASE,
)
RADIUS = re.compile(r"border(?:-[a-z-]+)?-radius\s*:\s*([^;}]+)", re.IGNORECASE)
INTER_FONT = re.compile(r"font-?family[a-z]*\s*:[^;}]*\bInter\b|@fontsource/inter\b", re.IGNORECASE)
PIXEL_VALUE = re.compile(r"(-?\d+(?:\.\d+)?)px", re.IGNORECASE)


@dataclass(frozen=True)
class Finding:
    rule: str
    path: str
    line: int
    snippet: str


def _line_at(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def _snippet(text: str, offset: int) -> str:
    line = text[offset:].splitlines()[0] if text[offset:].splitlines() else ""
    return line.strip()[:120]


def _add(findings: list[Finding], rule: str, path: str, text: str, offset: int) -> None:
    findings.append(Finding(rule, path, _line_at(text, offset), _snippet(text, offset)))


def scan_text(text: str, path: str) -> list[Finding]:
    """Every refused pattern in one source text."""
    findings: list[Finding] = []
    for rule, pattern in (
        ("gradient", GRADIENT),
        ("backdrop-filter", BACKDROP_FILTER),
        ("inter-font", INTER_FONT),
    ):
        for match in pattern.finditer(text):
            _add(findings, rule, path, text, match.start())
    for match in SIDE_BORDER.finditer(text):
        widths = [float(value) for value in PIXEL_VALUE.findall(match.group(1))]
        if any(width > 1.0 for width in widths):
            _add(findings, "side-border", path, text, match.start())
    for match in RADIUS.finditer(text):
        radii = [float(value) for value in PIXEL_VALUE.findall(match.group(1))]
        if any(radius > 12.0 for radius in radii):
            _add(findings, "panel-radius", path, text, match.start())
    return findings


def source_files(web_dir: Path) -> list[Path]:
    """Every web source file, skipping dependencies, build output and hidden directories."""
    if not web_dir.is_dir():
        return []
    files: list[Path] = []
    for path in sorted(web_dir.rglob("*")):
        if path.is_symlink() or not path.is_file():
            continue
        parts = path.relative_to(web_dir).parts
        if SKIP_DIRECTORIES & set(parts) or any(part.startswith(".") for part in parts):
            continue
        if path.suffix in SUFFIXES:
            files.append(path)
    return files


def scan_tree(web_dir: Path) -> list[Finding]:
    findings: list[Finding] = []
    for path in source_files(web_dir):
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        findings.extend(scan_text(text, str(path)))
    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--web-dir", type=Path, default=DEFAULT_WEB)
    args = parser.parse_args(argv)
    findings = scan_tree(args.web_dir)
    for finding in findings:
        print(f"{finding.path}:{finding.line}: {finding.rule}: {finding.snippet}")
    if findings:
        print(f"FAIL design: {len(findings)} refused pattern(s) in {args.web_dir}")
        return 1
    print(f"OK design: no refused pattern in {args.web_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
