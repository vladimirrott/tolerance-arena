#!/usr/bin/env python3
# SPDX-License-Identifier: EUPL-1.2
"""Check a built public demo (issue 17): one origin, every data file present, the banner there.

    .venv/bin/python scripts/check_demo.py --dist web/dist-demo

The demo is a static replay under /tolerance-arena/demo/. A judge's network or an ad blocker
must not be able to break it, so the build may name no other origin. The only http(s) address
allowed is a plain anchor to this repository on github.com, and a short list of strings that a
bundled library holds as inert text (an XML namespace, an error-page address) and never requests.
The checker exits 1 on any problem, and an absent, empty or data-free build is a problem.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

REPO_LINK = "https://github.com/vladimirrott/tolerance-arena"
TEXT_SUFFIXES = {".html", ".js", ".mjs", ".css"}

# Strings that bundled libraries carry as text and never request. Each entry is a full prefix.
INERT_PREFIXES = (
    "http://www.w3.org/",
    "https://www.w3.org/",
    "https://react.dev/errors",
    "https://reactjs.org/docs/error-decoder.html",
)
# Phrases the page must show (the issue asks for a plain statement of what it is).
REQUIRED_PHRASES = ("Recorded kernel output", "arena verify", "docs/install.md")
VIOLATION_FILE = "recorded/verify-45-m1.2.json"

URL = re.compile(r"(?:https?|wss?)://[^\s\"'`)<>\\]+", re.IGNORECASE)
PROTOCOL_RELATIVE = re.compile(
    r"""(?:(?:src|href|action|poster)\s*=\s*["']?|url\(\s*["']?|["'`])//[A-Za-z0-9-]+\.[A-Za-z]""",
    re.IGNORECASE,
)
DATA_REFERENCE = re.compile(r"""["'`](recorded/[A-Za-z0-9_./-]+\.(?:json|glb))["'`]""")


class _Anchors(HTMLParser):
    """Collect each start tag with its attributes, to tell a plain anchor from a request."""

    def __init__(self) -> None:
        super().__init__()
        self.tags: list[tuple[str, dict[str, str], str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.append((tag, {k: v or "" for k, v in attrs}, self.get_starttag_text() or ""))


def _is_repo_link(value: str) -> bool:
    return value == REPO_LINK or value.startswith(
        (REPO_LINK + "/", REPO_LINK + "?", REPO_LINK + "#")
    )


def _origin_hits(text: str) -> list[str]:
    hits = [m.group(0) for m in URL.finditer(text) if not m.group(0).startswith(INERT_PREFIXES)]
    hits += [m.group(0) for m in PROTOCOL_RELATIVE.finditer(text)]
    return hits


def find_origin_problems(text: str, name: str) -> list[str]:
    """Every address in one text that could make a request to another origin."""
    if name.endswith(".html"):
        parser = _Anchors()
        parser.feed(text)
        for tag, attrs, raw in parser.tags:
            plain = (
                tag == "a"
                and _is_repo_link(attrs.get("href", ""))
                and not any(
                    key != "href" and ("//" in value or URL.search(value))
                    for key, value in attrs.items()
                )
            )
            if plain:
                text = text.replace(raw, "", 1)
    else:
        text = text.replace(REPO_LINK, "")
    return [f"{name}: another origin: {hit}" for hit in _origin_hits(text)]


def _files(dist: Path) -> list[Path]:
    return sorted(p for p in dist.rglob("*") if p.is_file())


def _check_manifest(dist: Path, manifest: Path) -> list[str]:
    rel = manifest.relative_to(dist).as_posix()
    try:
        pieces = json.loads(manifest.read_text(encoding="utf-8"))["pieces"]
    except (ValueError, KeyError, TypeError) as error:
        return [f"{rel}: unreadable manifest ({error})"]
    problems: list[str] = []
    for piece in pieces:
        file = manifest.parent / str(piece.get("file_name", ""))
        label = file.relative_to(dist).as_posix() if file.is_relative_to(dist) else str(file)
        if not file.is_file():
            problems.append(f"{rel}: piece {label} is missing from the build")
        elif hashlib.sha256(file.read_bytes()).hexdigest() != piece.get("sha256"):
            problems.append(f"{rel}: piece {label} does not match its sha256")
    return problems


def check_build(dist: Path) -> list[str]:
    """Origins and data files of one built demo. An empty list means the build passes."""
    if not dist.is_dir():
        return [f"{dist}: build directory does not exist"]
    files = _files(dist)
    if not any(p.name == "index.html" for p in files if p.parent == dist):
        return [f"{dist}: no index.html in the build"]
    problems: list[str] = []
    referenced: set[str] = set()
    for path in files:
        if path.suffix not in TEXT_SUFFIXES:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        rel = path.relative_to(dist).as_posix()
        problems += find_origin_problems(text, rel)
        if path.suffix != ".css":
            referenced.update(DATA_REFERENCE.findall(text))
    if not referenced:
        problems.append("the build names no data file: the demo would show nothing")
    for ref in sorted(referenced):
        if not (dist / ref).is_file():
            problems.append(f"{ref}: data file the demo fetches is missing from the build")
    for manifest in (p for p in files if p.name == "manifest.json"):
        problems += _check_manifest(dist, manifest)
    return problems


def check_content(dist: Path) -> list[str]:
    """The page must say what it is: a replay of recorded output, where to re-run it."""
    blob = "".join(
        p.read_text(encoding="utf-8", errors="replace")
        for p in _files(dist)
        if p.suffix in TEXT_SUFFIXES
    )
    return [
        f"the built page never says {phrase!r}" for phrase in REQUIRED_PHRASES if phrase not in blob
    ]


def check_violation(dist: Path) -> list[str]:
    """The recorded verify result the page opens on must be the 0.8 mm violation, not a pass."""
    path = dist / VIOLATION_FILE
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
        verdict = record["requirement_verdict"]
        gap = float(record["minimum_distance_mm"])
    except (OSError, ValueError, KeyError, TypeError) as error:
        return [f"{VIOLATION_FILE}: the recorded verify result is unreadable ({error})"]
    if verdict != "violated" or abs(gap - 0.8) > 1e-6:
        return [f"{VIOLATION_FILE}: expected a violated 0.8 mm gap, got {verdict} at {gap} mm"]
    return []


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dist", required=True, type=Path)
    parser.add_argument("--no-content", action="store_true", help="skip the banner text check")
    args = parser.parse_args(argv)
    problems = check_build(args.dist)
    if not args.no_content and args.dist.is_dir():
        problems += check_content(args.dist) + check_violation(args.dist)
    for problem in problems:
        print(f"!! {problem}", file=sys.stderr)
    if problems:
        return 1
    count = len(_files(args.dist))
    print(f"OK check_demo: {count} files, no other origin, every data file present")
    return 0


if __name__ == "__main__":
    sys.exit(main())
