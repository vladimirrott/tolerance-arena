# SPDX-License-Identifier: EUPL-1.2
"""The optional agent runtime stays optional (spec 8.1).

A normal verifier command, a replay or a non-AI search must not import the agent runtime or need a
provider key. This scan reads the source of every module, so it holds in an install that lacks the
agent packages, where an import test could pass for the wrong reason.
"""

from __future__ import annotations

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src" / "tolerance_arena"
RUNTIME = {"strands", "strands_harness", "openai", "httpx2", "anthropic", "boto3"}
# The only modules allowed to import the runtime. Everything else must stay free of it.
RUNTIME_MODULES = {
    "agents/factory.py",
    "agents/tools.py",
    "agents/provider.py",
    "agents/analyst.py",
    "agents/record.py",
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


def test_the_runtime_modules_are_the_only_modules_that_name_the_provider_key():
    offenders = [
        relative(path)
        for path in SRC.rglob("*.py")
        if "GROQ_API_KEY" in path.read_text(encoding="utf-8")
        and relative(path) not in RUNTIME_MODULES | KEY_SCRUBBERS
    ]
    assert offenders == []
