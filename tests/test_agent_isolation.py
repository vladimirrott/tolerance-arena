# SPDX-License-Identifier: EUPL-1.2
"""The optional agent runtime stays optional (spec 8.1).

A normal verifier command, a replay or a non-AI search must not import the agent runtime or need a
provider key. This scan reads the source of every module, so it holds in an install that lacks the
agent packages, where an import test could pass for the wrong reason.
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "tolerance_arena"
RUNTIME = {"strands", "openai", "httpx2", "anthropic", "boto3"}
# Spec 8.1: the assembled harness is not selected. The name is built in pieces so that this file,
# which scans the tree, does not contain what it forbids.
HARNESS_NAMES = ("strands" + "-harness", "strands" + "_harness")
# The only modules allowed to import the runtime. Everything else must stay free of it.
RUNTIME_MODULES = {
    "agents/factory.py",
    "agents/tools.py",
    "agents/provider.py",
    "agents/analyst.py",
    "agents/record.py",
    "agents/hybrid.py",
    "agents/omission.py",
    "agents/fixture_builder.py",
    "agents/repair.py",
    "agents/sketch_reader.py",
}

# worker.py names the key only to remove it: the CAD child must never inherit it.
KEY_SCRUBBERS = {"worker.py"}


def imported_roots(path: Path) -> set[str]:
    """Top-level package of every import in the file, at any depth (including lazy imports)."""
    roots: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            roots |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            roots.add(node.module.split(".")[0])
    return roots


def relative(path: Path) -> str:
    return path.relative_to(SRC).as_posix()


def test_the_scan_sees_the_runtime_imports_where_they_are_expected():
    for name in RUNTIME_MODULES:
        assert imported_roots(SRC / name) & RUNTIME, f"{name} should import the runtime"


def test_every_other_module_is_free_of_the_agent_runtime():
    offenders = {
        relative(path): sorted(imported_roots(path) & RUNTIME)
        for path in SRC.rglob("*.py")
        if relative(path) not in RUNTIME_MODULES and imported_roots(path) & RUNTIME
    }
    assert offenders == {}


def harness_mentions(root: Path) -> list[str]:
    """Every file under ``root`` that declares or imports the assembled harness.

    It reads the dependency declaration, the lock, every script and every source module.
    """
    candidates = [
        root / "pyproject.toml",
        root / "uv.lock",
        *sorted((root / "scripts").glob("*")),
        *sorted((root / "src").rglob("*.py")),
    ]
    return [
        path.relative_to(root).as_posix()
        for path in candidates
        if path.is_file()
        and any(name in path.read_text(encoding="utf-8") for name in HARNESS_NAMES)
    ]


def test_the_assembled_harness_is_declared_and_imported_nowhere():
    assert harness_mentions(ROOT) == []


def test_the_harness_scan_sees_a_mention_when_one_exists(tmp_path):
    (tmp_path / "scripts").mkdir()
    (tmp_path / "src").mkdir()
    (tmp_path / "pyproject.toml").write_text(f'agents = ["{HARNESS_NAMES[0]}==0.6.0"]\n')
    (tmp_path / "src" / "m.py").write_text(f"import {HARNESS_NAMES[1]}\n")
    assert harness_mentions(tmp_path) == ["pyproject.toml", "src/m.py"]


def test_the_runtime_modules_are_the_only_modules_that_name_the_provider_key():
    offenders = [
        relative(path)
        for path in SRC.rglob("*.py")
        if "GROQ_API_KEY" in path.read_text(encoding="utf-8")
        and relative(path) not in RUNTIME_MODULES | KEY_SCRUBBERS
    ]
    assert offenders == []
