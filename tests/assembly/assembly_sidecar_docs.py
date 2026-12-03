# SPDX-License-Identifier: EUPL-1.2
"""Valid sidecar documents and their text, shared by the sidecar tests of issue 50."""

from __future__ import annotations

import copy
from typing import Any

import yaml

SHA_A = "a" * 64
SHA_B = "b" * 64


class _NoAliasDumper(yaml.SafeDumper):
    """A generated document may reuse one list object; write it out twice, not as an alias."""

    def ignore_aliases(self, data: Any) -> bool:
        return True


def doc() -> dict[str, Any]:
    """A valid sidecar document in millimetres and degrees."""
    return {
        "schema_version": 1,
        "units": {"length": "mm", "angle": "deg"},
        "parts": [
            {"id": "pin", "step": {"file": "pin.step", "sha256": SHA_A, "solid": 0}},
            {"id": "block", "step": {"file": "block.step", "sha256": SHA_B, "solid": "block"}},
        ],
        "joint": {
            "id": "hinge",
            "type": "revolute",
            "fixed_part": "block",
            "moving_part": "pin",
            "axis": [0, 0, 1],
            "origin_mm": [0, 0, 0],
            "range": [0, 90],
        },
        "deviation": {
            "id": "shift",
            "part": "block",
            "direction": [0, 1, 0],
            "range_mm": [-0.5, 0.5],
        },
        "requirement": {
            "id": "gap",
            "type": "minimum_clearance",
            "parts": ["pin", "block"],
            "minimum_mm": 1.5,
        },
    }


def text(document: dict[str, Any] | None = None) -> str:
    return yaml.dump(
        document if document is not None else doc(), Dumper=_NoAliasDumper, sort_keys=False
    )


def changed(path: tuple[Any, ...], value: Any) -> dict[str, Any]:
    """A copy of the valid document with the value at ``path`` replaced."""
    result = copy.deepcopy(doc())
    node: Any = result
    for step in path[:-1]:
        node = node[step]
    node[path[-1]] = value
    return result


def without(path: tuple[Any, ...]) -> dict[str, Any]:
    result = copy.deepcopy(doc())
    node: Any = result
    for step in path[:-1]:
        node = node[step]
    del node[path[-1]]
    return result
