# SPDX-License-Identifier: EUPL-1.2
"""Contract for the ToleranceArena verification Power (issue 43).

The Power packages the verification skill and the testing steering of this repository for
any Kiro workspace. The installer reads ``plugin.json`` and copies the directory into
``~/.kiro/powers/installed/``. These tests pin the manifest rules from the Kiro docs read on
2026-12-02 and the byte-for-byte copies, so a packaged file cannot drift from its source.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
POWER = ROOT / "power" / "tolerance-arena-verification"
PLUGIN = POWER / "plugin.json"
SKILL = POWER / "skills" / "verify-before-done" / "SKILL.md"
INSTRUCTIONS = POWER / "dev.kiro" / "INSTRUCTIONS.md"
POWER_STEERING = POWER / "dev.kiro" / "steering" / "testing.md"
SOURCE_SKILL = ROOT / ".kiro" / "skills" / "verify-before-done" / "SKILL.md"
SOURCE_STEERING = ROOT / ".kiro" / "steering" / "testing.md"

REQUIRED_KEYS = ("$schema", "name", "version", "description", "author", "keywords")
# The Kiro loader accepts https://agent-plugins.org/schemas/1.<minor>.<patch>/plugin.schema.json.
SCHEMA_PATTERN = re.compile(r"https://agent-plugins\.org/schemas/1\.\d+\.\d+/plugin\.schema\.json")
NAME_PATTERN = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
SEMVER_PATTERN = re.compile(
    r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-((?:0|[1-9]\d*|\d*[a-zA-Z-][0-9a-zA-Z-]*)"
    r"(?:\.(?:0|[1-9]\d*|\d*[a-zA-Z-][0-9a-zA-Z-]*))*))?"
    r"(?:\+([0-9a-zA-Z-]+(?:\.[0-9a-zA-Z-]+)*))?"
)


def plugin_errors(doc: object) -> list[str]:
    """Every way a plugin.json fails the manifest rules, as a list of messages."""
    if not isinstance(doc, dict):
        return ["plugin.json must be a JSON object"]
    errors = [f"missing required key {key!r}" for key in REQUIRED_KEYS if key not in doc]
    schema = doc.get("$schema")
    if not isinstance(schema, str) or SCHEMA_PATTERN.fullmatch(schema) is None:
        errors.append("$schema must be the agent-plugins.org 1.x plugin schema")
    name = doc.get("name")
    if (
        not isinstance(name, str)
        or not 1 <= len(name) <= 64
        or NAME_PATTERN.fullmatch(name) is None
    ):
        errors.append("name must be kebab-case")
    version = doc.get("version")
    if not isinstance(version, str) or SEMVER_PATTERN.fullmatch(version) is None:
        errors.append("version must be semantic")
    description = doc.get("description")
    if not isinstance(description, str) or not description.strip():
        errors.append("description must be a non-empty string")
    author = doc.get("author")
    if (
        not isinstance(author, dict)
        or not isinstance(author.get("name"), str)
        or not author["name"].strip()
    ):
        errors.append("author must be an object with a non-empty name")
    keywords = doc.get("keywords")
    if (
        not isinstance(keywords, list)
        or not keywords
        or not all(isinstance(keyword, str) and keyword.strip() for keyword in keywords)
    ):
        errors.append("keywords must be a non-empty list of non-empty strings")
    return errors


def byte_drift(source: Path, copy: Path) -> list[str]:
    """A copy differs from its source unless both exist and hold the same bytes."""
    if not source.is_file():
        return [f"missing source {source}"]
    if not copy.is_file():
        return [f"missing copy {copy}"]
    if source.read_bytes() != copy.read_bytes():
        return [f"{copy} drifted from {source}"]
    return []


def valid_plugin() -> dict[str, object]:
    return {
        "$schema": "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json",
        "name": "tolerance-arena-verification",
        "version": "0.1.0",
        "description": "Verification skill and testing steering.",
        "author": {"name": "vladimirrott"},
        "keywords": ["verification"],
    }


def load_plugin() -> object:
    return json.loads(PLUGIN.read_text(encoding="utf-8"))


def test_the_power_directory_holds_the_manifest_skill_instructions_and_steering():
    for path in (PLUGIN, SKILL, INSTRUCTIONS, POWER_STEERING):
        assert path.is_file(), f"missing {path.relative_to(ROOT)}"


def test_the_real_plugin_manifest_satisfies_every_rule():
    assert plugin_errors(load_plugin()) == []


@pytest.mark.parametrize("key", REQUIRED_KEYS)
def test_plugin_requires_each_documented_key(key):
    doc = valid_plugin()
    del doc[key]
    assert f"missing required key {key!r}" in plugin_errors(doc)


@pytest.mark.parametrize(
    "schema",
    [
        "",
        "https://agent-plugins.org/schemas/2.0.0/plugin.schema.json",
        "https://agent-plugins.org/schemas/1.0/plugin.schema.json",
        "http://agent-plugins.org/schemas/1.0.0/plugin.schema.json",
        "https://example.com/schemas/1.0.0/plugin.schema.json",
        None,
    ],
)
def test_plugin_rejects_an_unsupported_or_missing_schema(schema):
    doc = valid_plugin()
    doc["$schema"] = schema
    assert "$schema must be the agent-plugins.org 1.x plugin schema" in plugin_errors(doc)


@pytest.mark.parametrize(
    "name",
    [
        "",
        "Tolerance-Arena",
        "tolerance_arena",
        "tolerance arena",
        "-tolerance-arena",
        "tolerance-arena-",
        "tolerance--arena",
        "a" * 65,
    ],
)
def test_plugin_name_must_be_kebab_case(name):
    doc = valid_plugin()
    doc["name"] = name
    assert "name must be kebab-case" in plugin_errors(doc)


@pytest.mark.parametrize(
    "version",
    ["", "1", "1.0", "v1.0.0", "1.0.0.0", "01.0.0", "1.0.0-", "1.0.0 beta", None],
)
def test_plugin_version_must_be_semantic(version):
    doc = valid_plugin()
    doc["version"] = version
    assert "version must be semantic" in plugin_errors(doc)


@pytest.mark.parametrize("version", ["0.0.0", "0.1.0", "1.2.3-beta.1", "1.2.3+build.5"])
def test_plugin_accepts_semantic_versions(version):
    doc = valid_plugin()
    doc["version"] = version
    assert plugin_errors(doc) == []


@pytest.mark.parametrize("description", ["", "   ", None, 7])
def test_plugin_description_must_be_a_non_empty_string(description):
    doc = valid_plugin()
    doc["description"] = description
    assert "description must be a non-empty string" in plugin_errors(doc)


@pytest.mark.parametrize(
    "author",
    [None, {}, {"name": ""}, {"name": "  "}, {"name": 7}, ["vladimirrott"], "vladimirrott"],
)
def test_plugin_author_must_be_an_object_with_a_name(author):
    doc = valid_plugin()
    doc["author"] = author
    assert "author must be an object with a non-empty name" in plugin_errors(doc)


@pytest.mark.parametrize(
    "keywords",
    [None, [], [""], ["ok", ""], ["ok", 3], "verification", ["  "]],
)
def test_plugin_keywords_must_be_a_non_empty_list_of_strings(keywords):
    doc = valid_plugin()
    doc["keywords"] = keywords
    assert "keywords must be a non-empty list of non-empty strings" in plugin_errors(doc)


def test_the_skill_copy_matches_its_source_byte_for_byte():
    assert byte_drift(SOURCE_SKILL, SKILL) == []


def test_the_steering_copy_matches_its_source_byte_for_byte():
    assert byte_drift(SOURCE_STEERING, POWER_STEERING) == []


def test_the_drift_check_bites_on_a_missing_file_or_one_changed_byte(tmp_path):
    source = tmp_path / "source.md"
    copy = tmp_path / "copy.md"
    source.write_bytes(b"first\nsecond\n")
    copy.write_bytes(b"first\nsecond\n")
    assert byte_drift(source, copy) == []
    copy.write_bytes(b"first\nsecond \n")
    assert byte_drift(source, copy)
    copy.unlink()
    assert byte_drift(source, copy)
    assert byte_drift(tmp_path / "absent.md", source)


def test_the_instructions_name_the_skill_the_steering_and_the_mcp_limit():
    text = INSTRUCTIONS.read_text(encoding="utf-8")
    for needle in (
        "verify-before-done",
        "testing.md",
        "mcp.json",
        "${PLUGIN_ROOT}",
        "checkout",
        ".venv",
    ):
        assert needle in text, f"INSTRUCTIONS.md must mention {needle}"
    assert "—" not in text and "–" not in text


def test_the_power_ships_no_mcp_server_it_cannot_point_at_a_checkout():
    # The installer resolves ${PLUGIN_ROOT} to the installed copy under ~/.kiro/powers,
    # which holds no ToleranceArena checkout and no virtual environment.
    assert not (POWER / "mcp.json").exists()
