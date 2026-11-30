# SPDX-License-Identifier: EUPL-1.2
"""Every test under tests/agents needs the optional agent runtime, so each one is marked.

The gate selects agent tests with ``-m agents``. A new file here that forgot ``pytestmark`` would
be selected by no gate and would never run, so the marker is added at collection instead.
"""

from __future__ import annotations

from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        if HERE in Path(str(item.path)).resolve().parents:
            item.add_marker(pytest.mark.agents)
