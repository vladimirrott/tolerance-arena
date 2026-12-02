# SPDX-License-Identifier: EUPL-1.2
"""At run time, the plain-Python layers import none of the agent runtime (spec 8.1).

The static scan in ``tests/test_agent_isolation.py`` covers installs without the runtime. This
check runs a clean interpreter with the runtime installed and looks at ``sys.modules``. The
positive control proves the probe can see the runtime when something does import it.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.agents

SRC = Path(__file__).resolve().parents[2] / "src"
PROBE = """
import importlib, json, sys
sys.path.insert(0, sys.argv[1])
for name in sys.argv[2:]:
    importlib.import_module(name)
runtime = ("strands", "openai", "httpx2", "boto3")
print(json.dumps(sorted(m for m in runtime if m in sys.modules)))
"""


def loaded_runtime(*modules: str) -> list[str]:
    done = subprocess.run(
        [sys.executable, "-I", "-c", PROBE, str(SRC), *modules],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_the_probe_sees_the_runtime_when_the_factory_imports_it():
    assert "strands" in loaded_runtime("tolerance_arena.agents.factory")


def test_the_cli_the_doctor_and_the_plain_agent_layers_load_none_of_it():
    plain = [
        "tolerance_arena.cli",
        "tolerance_arena.doctor",
        "tolerance_arena.worker",
        "tolerance_arena.omissions",
        "tolerance_arena.omissions_api",
        "tolerance_arena.agents.budget",
        "tolerance_arena.agents.gateway",
        "tolerance_arena.agents.schemas",
    ]
    assert loaded_runtime(*plain) == []
