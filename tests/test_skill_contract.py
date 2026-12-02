# SPDX-License-Identifier: EUPL-1.2
"""Contract for .kiro/skills/<name>/SKILL.md (issue 42)."""

from __future__ import annotations

from pathlib import Path

import pytest
from test_repo_contract import parse_front_matter, skill_front_matter_errors

ROOT = Path(__file__).resolve().parents[1]
SKILL_DIR = ROOT / ".kiro" / "skills" / "verify-before-done"
SKILL = SKILL_DIR / "SKILL.md"
GOOD = (
    "---\n"
    "name: verify-before-done\n"
    "description: Use before reporting a check result.\n"
    "---\n"
    "# Verify before done\n"
)


def test_the_repository_skill_has_valid_front_matter_and_five_questions():
    text = SKILL.read_text(encoding="utf-8")
    fields, errors = parse_front_matter(text)
    assert errors == []
    assert fields["name"] == SKILL_DIR.name
    assert skill_front_matter_errors(text, SKILL_DIR.name) == []
    assert len(text.splitlines()) < 60
    for question in (
        "Did it run?",
        "Which tree",
        "Does the guard fail when it should?",
        "Did you read back what you wrote?",
        "could not run",
    ):
        assert question in text
    assert "git rev-parse --short HEAD" in text
    assert "—" not in text and "–" not in text


@pytest.mark.parametrize(
    "name",
    ["Verify-before-done", "verify_before_done", "verify before done", "a" * 65, ""],
)
def test_skill_name_must_be_a_short_lowercase_hyphenated_slug(name):
    text = GOOD.replace("verify-before-done", name)
    assert skill_front_matter_errors(text, name)


def test_skill_name_must_equal_its_directory_name():
    text = GOOD.replace("verify-before-done", "another-skill")
    assert skill_front_matter_errors(text, "verify-before-done")


@pytest.mark.parametrize("line", ["", 'name: ""'])
def test_skill_name_is_required(line):
    text = GOOD.replace("name: verify-before-done", line)
    assert skill_front_matter_errors(text, "verify-before-done")


@pytest.mark.parametrize("line", ["", 'description: ""'])
def test_skill_description_is_required(line):
    text = GOOD.replace("description: Use before reporting a check result.", line)
    assert skill_front_matter_errors(text, "verify-before-done")


def test_skill_description_accepts_1024_characters_and_rejects_1025():
    at_limit = GOOD.replace("Use before reporting a check result.", "d" * 1024)
    over_limit = GOOD.replace("Use before reporting a check result.", "d" * 1025)
    assert skill_front_matter_errors(at_limit, "verify-before-done") == []
    assert skill_front_matter_errors(over_limit, "verify-before-done")


def test_skill_front_matter_must_open_the_file():
    assert skill_front_matter_errors("\n" + GOOD, "verify-before-done")
