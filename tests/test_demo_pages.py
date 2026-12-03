# SPDX-License-Identifier: EUPL-1.2
"""The public demo's Pages wiring and its ADR (issue 17), checked from the files that state them."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "docs.yml"
ADR = ROOT / "docs" / "adr" / "0001-public-demo-on-github-pages.md"
DEMO_URL = "https://vladimirrott.github.io/tolerance-arena/demo/"
DASHES = ("—", "–")


def workflow_text() -> str:
    return WORKFLOW.read_text(encoding="utf-8")


def test_there_is_still_exactly_one_workflow():
    names = sorted(p.name for p in (ROOT / ".github" / "workflows").iterdir())
    assert names == ["docs.yml"]


def test_every_action_is_pinned_by_a_full_sha():
    uses = re.findall(r"^\s*-?\s*uses:\s*(\S+)", workflow_text(), flags=re.MULTILINE)
    assert len(uses) >= 4, "positive control: checkout, setup-node, upload, deploy"
    for ref in uses:
        assert re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", ref), ref
    assert any(ref.startswith("actions/setup-node@") for ref in uses)


def test_the_workflow_builds_the_demo_from_the_lockfile_and_publishes_it_under_demo():
    text = workflow_text()
    assert "npm ci --prefix web" in text
    assert "npm run build:demo" in text
    assert "scripts/check_demo.py" in text
    assert "book/demo" in text
    assert "scripts/check-demo.sh" not in text, "the shell gate is a local script, not CI"


def test_the_demo_is_built_and_checked_before_the_pages_artifact_is_uploaded():
    text = workflow_text()
    build = text.index("run: |\n          set -euo pipefail\n          npm ci --prefix web")
    check = text.index("run: python3 scripts/check_demo.py")
    assert build < check < text.index("uses: actions/upload-pages-artifact")


def test_a_demo_change_redeploys_the_site():
    text = workflow_text()
    paths = text.split("paths:")[1].split("workflow_dispatch")[0]
    for needed in (
        "web/src/**",
        "web/demo/**",
        "web/public-demo/**",
        "web/package-lock.json",
        "web/vite.demo.config.ts",
        "scripts/check_demo.py",
    ):
        assert f'"{needed}"' in paths, needed


def test_permissions_stay_minimal_and_the_public_gate_stays():
    text = workflow_text()
    assert text.count("permissions:\n  contents: read") == 1
    assert text.count("pages: write") == 1 and text.count("id-token: write") == 1
    assert text.count("github.event.repository.visibility == 'public'") == 2


def test_the_adr_records_the_decision_the_owner_took():
    text = ADR.read_text(encoding="utf-8")
    for needed in (
        "Issue 17",
        "2027-01-29",
        DEMO_URL,
        "GitHub Pages",
        "0 USD",
        "recorded",
        "arena verify",
        "docs/install.md",
        "Teardown",
        "no API key",
        "rate limit",
        "Differences from the issue",
    ):
        assert needed in text, needed
    assert not any(d in text for d in DASHES)


def test_the_adr_is_in_the_book_summary_under_project_record():
    summary = (ROOT / "docs" / "SUMMARY.md").read_text(encoding="utf-8")
    record = summary.split("# Project record")[1]
    assert "(adr/0001-public-demo-on-github-pages.md)" in record


def test_readme_and_introduction_link_the_demo():
    for name in ("README.md", "docs/introduction.md"):
        assert DEMO_URL in (ROOT / name).read_text(encoding="utf-8"), name


def test_the_demo_page_is_in_the_gitignore_build_output_list():
    assert "web/dist-demo/" in (ROOT / ".gitignore").read_text(encoding="utf-8")


def test_contributing_lists_the_demo_gate():
    text = (ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8")
    assert "scripts/check-demo.sh" in text
    assert "Nine scripts" in text
