# SPDX-License-Identifier: EUPL-1.2
"""THIRD_PARTY_NOTICES.md stays in step with uv.lock and web/package-lock.json.

The notice file lists the license of every locked Python package and every locked runtime npm
package, carries the Apache-2.0 NOTICE text of the dependencies that ship one, and explains the
Open CASCADE Technology (OCCT) terms. These tests parse the two lock files, so a dependency that
joins a lock file without a row in the notice file turns the fast gate red.

The parsers are plain functions with their own good and bad samples, so the tests prove that they
reject a notice file with a missing row or a stale version.
"""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NOTICE = ROOT / "THIRD_PARTY_NOTICES.md"

PYTHON_HEADING = "## Python packages"
NPM_HEADING = "## Web viewer packages"
APACHE_HEADING = "## Apache-2.0 NOTICE files"
OCCT_HEADING = "## Open CASCADE Technology (OCCT)"
FONT_HEADING = "## Fonts"
GROUPS = {"runtime", "agents", "dev"}

# Each package below ships an Apache-2.0 NOTICE file in its wheel. The line is the first line of
# that file that carries text a reader can search for.
AMAZON_LINE = "Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved."
APACHE_NOTICE_PACKAGES = {
    "aws-bedrock-token-generator": AMAZON_LINE,
    "boto3": "Copyright 2013-2017 Amazon.com, Inc. or its affiliates. All Rights Reserved.",
    "botocore": "Copyright 2012-2022 Amazon.com, Inc. or its affiliates. All Rights Reserved.",
    "build123d": "Copyright (c) 2022–2025 The build123d Contributors",
    "requests": "Copyright 2019 Kenneth Reitz",
    "s3transfer": "Copyright 2016 Amazon.com, Inc. or its affiliates. All Rights Reserved.",
    "strands-agents": AMAZON_LINE,
}
OCCT_EXCEPTION_FIRST_LINE = "Open CASCADE exception (version 1.0) to GNU LGPL version 2.1."


def canonical(name: str) -> str:
    """The PEP 503 form of a package name."""
    return re.sub(r"[-_.]+", "-", name).lower()


def locked_python_packages(lock_text: str) -> dict[str, str]:
    """Every locked package except the project itself, as canonical name to locked version."""
    lock = tomllib.loads(lock_text)
    packages: dict[str, str] = {}
    for package in lock["package"]:
        source = package.get("source", {})
        if "editable" in source or "virtual" in source:
            continue
        packages[canonical(package["name"])] = package["version"]
    return packages


def section(text: str, heading: str) -> str:
    """The text under a level 2 heading, up to the next level 2 heading. Empty when absent."""
    lines = text.splitlines()
    for start, line in enumerate(lines):
        if line.strip() == heading:
            body: list[str] = []
            for following in lines[start + 1 :]:
                if following.startswith("## "):
                    break
                body.append(following)
            return "\n".join(body)
    return ""


def table_rows(body: str) -> list[list[str]]:
    """The cells of every table row in a section, header and separator rows excluded."""
    rows = []
    for line in body.splitlines():
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if set("".join(cells)) <= set("-: "):
            continue
        rows.append(cells)
    return rows[1:]  # the first row is the header


def notice_python_rows(notice_text: str) -> dict[str, tuple[str, str, str]]:
    """Canonical package name to (version, group, license) from the Python table."""
    rows: dict[str, tuple[str, str, str]] = {}
    for cells in table_rows(section(notice_text, PYTHON_HEADING)):
        name, version, group, license_text = cells[0], cells[1], cells[2], cells[3]
        rows[canonical(name)] = (version, group, license_text)
    return rows


def python_notice_errors(lock_text: str, notice_text: str) -> list[str]:
    """One message per locked package that the notice file lacks or lists at another version."""
    listed = notice_python_rows(notice_text)
    errors = []
    for name, version in sorted(locked_python_packages(lock_text).items()):
        if name not in listed:
            errors.append(f"{name} {version} is locked but has no row in the Python table")
        elif listed[name][0] != version:
            errors.append(f"{name} is locked at {version}, the notice lists {listed[name][0]}")
        elif listed[name][1] not in GROUPS or not listed[name][2]:
            errors.append(f"{name} needs a group ({sorted(GROUPS)}) and a license")
    return errors


def locked_npm_runtime_packages(lock_text: str) -> set[tuple[str, str]]:
    """(name, version) of every locked npm package that is not a development tool."""
    lock = json.loads(lock_text)
    found = set()
    for path, package in lock["packages"].items():
        if not path or package.get("dev"):
            continue
        found.add((path.rsplit("node_modules/", 1)[-1], package["version"]))
    return found


def npm_notice_errors(lock_text: str, notice_text: str) -> list[str]:
    """One message per locked runtime npm package that the notice file lacks."""
    listed = {(cells[0], cells[1]) for cells in table_rows(section(notice_text, NPM_HEADING))}
    return [
        f"{name} {version} is locked for the viewer but has no row in the npm table"
        for name, version in sorted(locked_npm_runtime_packages(lock_text) - listed)
    ]


# --- the validators must bite ---------------------------------------------------------------

SAMPLE_LOCK = """
version = 1

[[package]]
name = "demo-project"
version = "0.1.0"
source = { editable = "." }

[[package]]
name = "Some_Package"
version = "1.2.3"
source = { registry = "https://pypi.org/simple" }
"""
SAMPLE_NOTICE = f"""
{PYTHON_HEADING}

| Package | Version | Group | License | Evidence |
|---|---|---|---|---|
| some-package | 1.2.3 | runtime | MIT | License-Expression |

{NPM_HEADING}

| Package | Version | License | Evidence |
|---|---|---|---|
| left-pad | 1.3.0 | MIT | LICENSE |
"""
SAMPLE_NPM_LOCK = json.dumps(
    {
        "packages": {
            "": {"name": "demo"},
            "node_modules/left-pad": {"version": "1.3.0"},
            "node_modules/tool": {"version": "2.0.0", "dev": True},
            "node_modules/a/node_modules/left-pad": {"version": "1.2.0"},
        }
    }
)


def test_python_validator_accepts_a_complete_table_and_ignores_the_project_itself():
    assert python_notice_errors(SAMPLE_LOCK, SAMPLE_NOTICE) == []


def test_python_validator_reports_a_missing_row():
    broken = SAMPLE_NOTICE.replace(
        "| some-package | 1.2.3 | runtime | MIT | License-Expression |\n", ""
    )
    errors = python_notice_errors(SAMPLE_LOCK, broken)
    assert errors == ["some-package 1.2.3 is locked but has no row in the Python table"]


def test_python_validator_reports_a_stale_version():
    errors = python_notice_errors(SAMPLE_LOCK, SAMPLE_NOTICE.replace("1.2.3", "1.2.2"))
    assert errors == ["some-package is locked at 1.2.3, the notice lists 1.2.2"]


def test_python_validator_reports_an_unknown_group_and_an_empty_license():
    assert python_notice_errors(SAMPLE_LOCK, SAMPLE_NOTICE.replace("| runtime |", "| other |"))
    assert python_notice_errors(SAMPLE_LOCK, SAMPLE_NOTICE.replace("| MIT |", "|  |", 1))


def test_python_validator_reports_a_package_under_the_wrong_heading():
    moved = SAMPLE_NOTICE.replace(PYTHON_HEADING, "## Somewhere else")
    assert python_notice_errors(SAMPLE_LOCK, moved)


def test_npm_validator_keeps_nested_versions_apart_and_skips_development_tools():
    assert locked_npm_runtime_packages(SAMPLE_NPM_LOCK) == {
        ("left-pad", "1.3.0"),
        ("left-pad", "1.2.0"),
    }
    assert npm_notice_errors(SAMPLE_NPM_LOCK, SAMPLE_NOTICE) == [
        "left-pad 1.2.0 is locked for the viewer but has no row in the npm table"
    ]


def test_section_reads_up_to_the_next_level_two_heading_only():
    text = "## One\nalpha\n### Inner\nbeta\n## Two\ngamma\n"
    assert section(text, "## One") == "alpha\n### Inner\nbeta"
    assert section(text, "## Missing") == ""


# --- the real repository --------------------------------------------------------------------


def test_every_locked_python_package_has_a_row_at_its_locked_version():
    lock_text = (ROOT / "uv.lock").read_text(encoding="utf-8")
    notice_text = NOTICE.read_text(encoding="utf-8")
    assert len(locked_python_packages(lock_text)) > 100, "the lock parser found too few packages"
    assert python_notice_errors(lock_text, notice_text) == []


def test_every_locked_runtime_npm_package_has_a_row():
    lock_text = (ROOT / "web" / "package-lock.json").read_text(encoding="utf-8")
    notice_text = NOTICE.read_text(encoding="utf-8")
    assert len(locked_npm_runtime_packages(lock_text)) > 40, "the lock parser found too few"
    assert npm_notice_errors(lock_text, notice_text) == []


def test_notice_file_carries_each_apache_notice_text():
    """The Apache NOTICE files that the locked wheels ship appear under their own headings."""
    notice_text = NOTICE.read_text(encoding="utf-8")
    body = section(notice_text, APACHE_HEADING)
    assert body, f"the notice file needs a '{APACHE_HEADING}' section"
    locked = locked_python_packages((ROOT / "uv.lock").read_text(encoding="utf-8"))
    for name, first_line in APACHE_NOTICE_PACKAGES.items():
        heading = f"### {name} {locked[name]}"
        assert heading in body, f"missing the NOTICE heading '{heading}'"
        part = body.split(heading, 1)[1].split("\n### ", 1)[0]
        assert first_line in part, f"the {name} section lost its NOTICE text"


def test_notice_file_explains_the_occt_terms():
    notice_text = NOTICE.read_text(encoding="utf-8")
    body = section(notice_text, OCCT_HEADING)
    assert body, f"the notice file needs a '{OCCT_HEADING}' section"
    assert OCCT_EXCEPTION_FIRST_LINE in body, "the OCCT exception text is missing"
    for needle in ("LGPL-2.1", "cadquery-ocp-novtk", "unmodified", "dynamic"):
        assert needle in body, f"the OCCT section never says '{needle}'"


def test_notice_file_names_the_font_licenses():
    body = section(NOTICE.read_text(encoding="utf-8"), FONT_HEADING)
    assert body, f"the notice file needs a '{FONT_HEADING}' section"
    for needle in ("IBM Plex Sans", "IBM Plex Mono", "Inter Display", "OFL-1.1"):
        assert needle in body, f"the font section never says '{needle}'"
