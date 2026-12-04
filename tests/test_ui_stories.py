# SPDX-License-Identifier: EUPL-1.2
"""docs/user-stories.md and scripts/ui-stories/check.cjs tell the same fifteen stories.

The page promises one Playwright check per story and a result that comes from a run. The tests
keep the two files in step (same ids, same titles, same count), keep the page linked from the book
and the README, and test the script that writes the result lines from a run's results file, so a
story reads "passed" only when the check ran and passed.
"""

from __future__ import annotations

import importlib.util
import json
import re
import stat
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs" / "user-stories.md"
CHECK = ROOT / "scripts" / "ui-stories" / "check.cjs"
RECORD = ROOT / "scripts" / "ui-stories" / "record_results.py"
WRAPPER = ROOT / "scripts" / "check-ui.sh"
STORY_COUNT = 15
RESULT = re.compile(r"^(passed \d{4}-\d{2}-\d{2}|failed \d{4}-\d{2}-\d{2}: .+|not run)$")


def script_stories() -> dict[str, str]:
    source = CHECK.read_text(encoding="utf-8")
    found = re.findall(r"^story\('(S\d\d)', '((?:[^'\\]|\\.)*)'", source, re.M)
    return {story_id: title.replace("\\'", "'") for story_id, title in found}


def doc_sections() -> dict[str, str]:
    text = DOC.read_text(encoding="utf-8")
    parts = re.split(r"^## (S\d\d) (.+)$", text, flags=re.M)
    # parts: preface, id, title, body, id, title, body ...
    return {parts[i]: parts[i + 1].strip() + "\n" + parts[i + 2] for i in range(1, len(parts), 3)}


def load_record():
    spec = importlib.util.spec_from_file_location("record_results", RECORD)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_script_holds_exactly_fifteen_stories_with_consecutive_ids() -> None:
    stories = script_stories()
    assert list(stories) == [f"S{n:02d}" for n in range(1, STORY_COUNT + 1)]
    assert f"const STORY_COUNT = {STORY_COUNT};" in CHECK.read_text(encoding="utf-8")


def test_the_page_holds_the_same_fifteen_stories_with_the_same_titles() -> None:
    sections = doc_sections()
    assert list(sections) == list(script_stories())
    for story_id, section in sections.items():
        assert section.splitlines()[0] == script_stories()[story_id], story_id


def test_every_story_names_its_check_and_carries_a_well_formed_result() -> None:
    for story_id, section in doc_sections().items():
        assert f"- Check: `{story_id}` in `scripts/ui-stories/check.cjs`" in section, story_id
        results = re.findall(r"^- Result: (.+)$", section, flags=re.M)
        assert len(results) == 1, story_id
        assert RESULT.match(results[0]), f"{story_id}: {results[0]!r}"
        assert re.search(r"^As an? .+, I .+\.$", section, flags=re.M), story_id
        assert re.search(r"^- The check: .+", section, flags=re.M), story_id


def test_the_page_is_linked_from_the_book_and_the_readme() -> None:
    assert "(user-stories.md)" in (ROOT / "docs" / "SUMMARY.md").read_text(encoding="utf-8")
    assert "docs/user-stories.md" in (ROOT / "README.md").read_text(encoding="utf-8")


def test_the_wrapper_is_executable_and_runs_the_script_without_a_browser_stub() -> None:
    assert WRAPPER.stat().st_mode & stat.S_IXUSR
    text = WRAPPER.read_text(encoding="utf-8")
    assert "scripts/ui-stories/check.cjs" in text
    assert "arena serve" in text or "tolerance_arena.cli serve" in text
    assert subprocess.run(["bash", "-n", str(WRAPPER)], check=False).returncode == 0


SAMPLE = """# Stories

## S01 First story

As an engineer, I do a thing.

- Check: `S01` in `scripts/ui-stories/check.cjs`
- The check: does it.
- Result: not run

## S02 Second story

As an engineer, I do another thing.

- Check: `S02` in `scripts/ui-stories/check.cjs`
- The check: does that.
- Result: passed 2020-01-01
"""


def write_results(path: Path, rows: list[dict[str, str]]) -> None:
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")


def test_a_passing_run_writes_passed_with_the_date(tmp_path: Path) -> None:
    record = load_record()
    results = tmp_path / "results.jsonl"
    write_results(
        results,
        [
            {"id": "S01", "title": "First story", "status": "passed"},
            {"id": "S02", "title": "Second story", "status": "passed"},
        ],
    )
    updated = record.apply(SAMPLE, record.read_results(results), "2026-12-04")
    assert "- Result: passed 2026-12-04" in updated
    assert updated.count("- Result: passed 2026-12-04") == 2
    assert "not run" not in updated


def test_a_failing_story_is_recorded_as_failed_with_its_reason(tmp_path: Path) -> None:
    record = load_record()
    results = tmp_path / "results.jsonl"
    write_results(
        results,
        [
            {
                "id": "S01",
                "title": "First story",
                "status": "failed",
                "reason": "the scope differs",
            },
            {"id": "S02", "title": "Second story", "status": "passed"},
        ],
    )
    updated = record.apply(SAMPLE, record.read_results(results), "2026-12-04")
    assert "- Result: failed 2026-12-04: the scope differs" in updated
    assert "- Result: passed 2026-12-04" in updated


def test_a_story_that_did_not_run_is_never_marked_passing(tmp_path: Path) -> None:
    record = load_record()
    results = tmp_path / "results.jsonl"
    write_results(results, [{"id": "S01", "title": "First story", "status": "passed"}])
    updated = record.apply(SAMPLE, record.read_results(results), "2026-12-04")
    section_two = updated.split("## S02")[1]
    assert "- Result: not run" in section_two
    assert "passed 2020-01-01" not in updated


def test_a_results_file_for_other_stories_is_refused(tmp_path: Path) -> None:
    record = load_record()
    results = tmp_path / "results.jsonl"
    write_results(results, [{"id": "S99", "title": "Unknown", "status": "passed"}])
    with pytest.raises(ValueError, match="S99"):
        record.apply(SAMPLE, record.read_results(results), "2026-12-04")


def test_an_empty_or_damaged_results_file_is_refused(tmp_path: Path) -> None:
    record = load_record()
    empty = tmp_path / "empty.jsonl"
    empty.write_text("", encoding="utf-8")
    with pytest.raises(ValueError, match="no story"):
        record.read_results(empty)
    damaged = tmp_path / "damaged.jsonl"
    damaged.write_text("{not json\n", encoding="utf-8")
    with pytest.raises(ValueError, match="line 1"):
        record.read_results(damaged)
