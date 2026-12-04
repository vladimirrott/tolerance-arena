# SPDX-License-Identifier: EUPL-1.2
"""Write the result line of every story in docs/user-stories.md from one run of the stories.

    record_results.py DOC RESULTS [--date YYYY-MM-DD]

RESULTS is the file check.cjs writes (one JSON line per story). A story that passed reads
``passed DATE``, a story that failed reads ``failed DATE: reason`` and a story the run did not
cover reads ``not run``. A results file that names a story the page does not have, or a title that
differs from the page, is refused, so a stale file cannot mark a story passing.
"""

from __future__ import annotations

import argparse
import datetime
import json
import re
import sys
from pathlib import Path
from typing import Any

SECTION = re.compile(r"^## (S\d\d) (.+)$", re.M)
RESULT_LINE = re.compile(r"^- Result: .*$", re.M)


def read_results(path: Path) -> dict[str, dict[str, Any]]:
    """The stories of one run by id. An empty or damaged file is a ValueError."""
    found: dict[str, dict[str, Any]] = {}
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as error:
            raise ValueError(f"line {number} of {path.name} is not JSON: {error.msg}") from None
        if not isinstance(row, dict) or not isinstance(row.get("id"), str):
            raise ValueError(f"line {number} of {path.name} has no story id")
        found[row["id"]] = row
    if not found:
        raise ValueError(f"{path.name} holds no story")
    return found


def result_text(row: dict[str, Any] | None, date: str) -> str:
    if row is None:
        return "not run"
    status = row.get("status")
    if status == "passed":
        return f"passed {date}"
    reason = " ".join(str(row.get("reason") or "no reason recorded").split())[:200]
    return f"failed {date}: {reason}"


def apply(document: str, results: dict[str, dict[str, Any]], date: str) -> str:
    """The page with every story's result line rewritten from ``results``."""
    sections = {match.group(1): match.group(2) for match in SECTION.finditer(document)}
    unknown = sorted(set(results) - set(sections))
    if unknown:
        raise ValueError(f"the results name stories the page does not have: {', '.join(unknown)}")
    for story_id, row in results.items():
        if row.get("title") != sections[story_id]:
            raise ValueError(f"{story_id}: the title differs from the page ({row.get('title')!r})")
    pieces = re.split(r"(?m)^(?=## S\d\d )", document)
    out: list[str] = []
    for piece in pieces:
        match = SECTION.match(piece)
        if match is None:
            out.append(piece)
            continue
        line = f"- Result: {result_text(results.get(match.group(1)), date)}"
        if len(RESULT_LINE.findall(piece)) != 1:
            raise ValueError(f"{match.group(1)} needs exactly one '- Result:' line")
        out.append(RESULT_LINE.sub(lambda _, text=line: text, piece))
    return "".join(out)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("doc", type=Path)
    parser.add_argument("results", type=Path)
    parser.add_argument("--date", default=datetime.date.today().isoformat())
    args = parser.parse_args(argv)
    try:
        updated = apply(args.doc.read_text(encoding="utf-8"), read_results(args.results), args.date)
    except ValueError as error:
        print(f"!! {error}", file=sys.stderr)
        return 1
    args.doc.write_text(updated, encoding="utf-8")
    print(f"recorded {len(read_results(args.results))} stories in {args.doc}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
