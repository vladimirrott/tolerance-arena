# SPDX-License-Identifier: EUPL-1.2
"""The community files tell the truth about the repository and keep the owner's rules.

These tests read SECURITY.md, CONTRIBUTING.md, CODE_OF_CONDUCT.md, CHANGELOG.md, ROADMAP.md,
CITATION.cff and the files under .github/ and check what a machine can check: the issue forms
parse and carry unique field ids, the citation version follows pyproject.toml, no file names an
email address, no prose uses an em or en dash, and CONTRIBUTING.md names every gate script that
exists. The checks are plain functions with their own good and bad samples.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
GITHUB = ROOT / ".github"
ISSUE_FORMS = ("bug.yml", "feature.yml")
PROSE_FILES = (
    "SECURITY.md",
    "CONTRIBUTING.md",
    "CODE_OF_CONDUCT.md",
    "CHANGELOG.md",
    "ROADMAP.md",
    "THIRD_PARTY_NOTICES.md",
    ".github/PULL_REQUEST_TEMPLATE.md",
    ".github/ISSUE_TEMPLATE/bug.yml",
    ".github/ISSUE_TEMPLATE/feature.yml",
    ".github/ISSUE_TEMPLATE/config.yml",
    "CITATION.cff",
)
SECURITY_URL = "https://github.com/vladimirrott/tolerance-arena/security/advisories/new"
DOCS_URL = "https://vladimirrott.github.io/tolerance-arena/"
DISCUSSIONS_URL = "https://github.com/vladimirrott/tolerance-arena/discussions"
PRE_PUSH_GATES = {"check-fast.sh", "check-geometry.sh", "check-agents.sh"}
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+\.[A-Za-z0-9.-]+")
DASHES = ("–", "—")


def without_fences(text: str) -> str:
    """The text outside fenced code blocks. Verbatim third-party text lives inside fences."""
    return re.sub(r"```.*?```", "", text, flags=re.DOTALL)


def dash_lines(text: str) -> list[int]:
    return [n for n, line in enumerate(text.splitlines(), 1) if any(d in line for d in DASHES)]


def issue_form_errors(form: object) -> list[str]:
    """Problems that make GitHub reject an issue form or that break its fields."""
    if not isinstance(form, dict):
        return ["the form is not a mapping"]
    errors = [f"missing '{key}'" for key in ("name", "description", "body") if not form.get(key)]
    ids: list[str] = []
    for item in form.get("body") or []:
        kind = item.get("type") if isinstance(item, dict) else None
        if kind not in {"markdown", "textarea", "input", "dropdown", "checkboxes"}:
            errors.append(f"unknown field type {kind!r}")
            continue
        if kind == "markdown":
            continue
        attributes = item.get("attributes") or {}
        if not attributes.get("label"):
            errors.append(f"field {item.get('id')!r} has no label")
        if not item.get("id"):
            errors.append("a field has no id")
        ids.append(str(item.get("id")))
        if kind == "dropdown":
            options = attributes.get("options") or []
            if not options or len(set(options)) != len(options):
                errors.append(f"dropdown {item.get('id')!r} needs distinct options")
    if len(ids) != len(set(ids)):
        errors.append(f"field ids repeat: {sorted({i for i in ids if ids.count(i) > 1})}")
    return errors


def gate_scripts_mentioned(text: str) -> set[str]:
    return set(re.findall(r"scripts/(check-[a-z-]+\.sh)", text))


# --- the checks must bite ---------------------------------------------------------------------

GOOD_FORM = {
    "name": "Bug",
    "description": "d",
    "body": [
        {"type": "markdown", "attributes": {"value": "x"}},
        {"type": "input", "id": "a", "attributes": {"label": "A"}},
        {"type": "dropdown", "id": "b", "attributes": {"label": "B", "options": ["x", "y"]}},
    ],
}


def test_issue_form_check_accepts_a_good_form_and_rejects_broken_ones():
    assert issue_form_errors(GOOD_FORM) == []
    duplicate = {**GOOD_FORM, "body": [*GOOD_FORM["body"], GOOD_FORM["body"][1]]}
    assert issue_form_errors(duplicate)
    no_label = {**GOOD_FORM, "body": [{"type": "input", "id": "a", "attributes": {}}]}
    assert issue_form_errors(no_label)
    repeated_option = {
        **GOOD_FORM,
        "body": [
            {"type": "dropdown", "id": "b", "attributes": {"label": "B", "options": ["x", "x"]}}
        ],
    }
    assert issue_form_errors(repeated_option)
    assert issue_form_errors({**GOOD_FORM, "body": [{"type": "radio", "id": "c"}]})
    assert issue_form_errors({"name": "n"})


def test_prose_checks_see_dashes_outside_fences_and_emails():
    text = "plain\n```\nverbatim – text\n```\nprose — here\n"
    assert dash_lines(without_fences(text)) == [3]
    assert dash_lines("no dash here") == []
    assert EMAIL.search("write to someone@example.org")
    assert not EMAIL.search("@scope/package and `user@` alone")


def test_gate_script_mentions_are_found():
    assert gate_scripts_mentioned("run `scripts/check-fast.sh` and scripts/check-web.sh") == {
        "check-fast.sh",
        "check-web.sh",
    }


# --- the real repository ----------------------------------------------------------------------


@pytest.mark.parametrize("name", ISSUE_FORMS)
def test_issue_form_parses_and_is_valid(name: str):
    form = yaml.safe_load((GITHUB / "ISSUE_TEMPLATE" / name).read_text(encoding="utf-8"))
    assert issue_form_errors(form) == []


def test_issue_template_config_disables_blank_issues_and_links_the_docs_and_discussions():
    config = yaml.safe_load((GITHUB / "ISSUE_TEMPLATE" / "config.yml").read_text(encoding="utf-8"))
    assert config["blank_issues_enabled"] is False
    urls = {link["url"] for link in config["contact_links"]}
    assert {DOCS_URL, DISCUSSIONS_URL} <= urls
    assert all({"name", "url", "about"} <= set(link) for link in config["contact_links"])


def test_bug_form_asks_for_the_fields_the_maintainer_needs():
    form = yaml.safe_load((GITHUB / "ISSUE_TEMPLATE" / "bug.yml").read_text(encoding="utf-8"))
    required = {i["id"] for i in form["body"] if i.get("validations", {}).get("required")}
    assert {"command", "expected", "actual", "version", "os", "install-route"} <= required
    assert "evidence-bundle" in {i.get("id") for i in form["body"]}


def test_citation_follows_pyproject():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    citation = yaml.safe_load((ROOT / "CITATION.cff").read_text(encoding="utf-8"))
    assert citation["cff-version"] == "1.2.0"
    assert citation["version"] == project["version"]
    assert citation["license"] == project["license"]
    assert citation["abstract"] == project["description"]
    assert citation["repository-code"] == "https://github.com/vladimirrott/tolerance-arena"
    assert all("email" not in author for author in citation["authors"])


def test_changelog_leads_with_the_project_version():
    version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"][
        "version"
    ]
    headings = re.findall(r"^## \[([^\]]+)\]", (ROOT / "CHANGELOG.md").read_text("utf-8"), re.M)
    assert headings[0] == version


def test_changelog_and_roadmap_hold_no_unfilled_placeholder():
    for name in ("CHANGELOG.md", "ROADMAP.md"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert not re.search(r"\{[A-Z_]+\}|TODO|TBD|XXX", text), f"{name} has a placeholder"


def test_security_policy_names_the_private_reporting_page():
    assert SECURITY_URL in (ROOT / "SECURITY.md").read_text(encoding="utf-8")


def test_code_of_conduct_names_a_contact_method():
    text = (ROOT / "CODE_OF_CONDUCT.md").read_text(encoding="utf-8")
    assert "[INSERT CONTACT METHOD]" not in text
    assert SECURITY_URL in text
    assert "Contributor Covenant" in text and "version 2.1" in text


@pytest.mark.parametrize("name", PROSE_FILES)
def test_prose_file_names_no_email_address_and_uses_no_em_or_en_dash(name: str):
    text = (ROOT / name).read_text(encoding="utf-8")
    assert EMAIL.search(text) is None, f"{name} names an email address"
    assert dash_lines(without_fences(text)) == [], f"{name} uses an em or en dash in prose"


def test_contributing_names_every_gate_script_and_only_real_ones():
    on_disk = {p.name for p in (ROOT / "scripts").glob("check-*.sh")}
    mentioned = gate_scripts_mentioned((ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8"))
    assert on_disk, "positive control: the scripts folder must hold gate scripts"
    assert mentioned == on_disk


def test_contributing_describes_the_pre_push_hook_truthfully():
    hook = (ROOT / ".githooks" / "pre-push").read_text(encoding="utf-8")
    run_by_hook = {name.split("/")[-1] for name in re.findall(r"scripts/check-[a-z]+\.sh", hook)}
    assert run_by_hook == PRE_PUSH_GATES
    text = (ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8")
    assert "does not run `check-web.sh` or `check-design.sh`" in text
    assert "core.hooksPath .githooks" in text
