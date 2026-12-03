# SPDX-License-Identifier: EUPL-1.2
"""A sidecar on disk and a stub STEP reader, shared by the loading and CLI tests of issue 50."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from assembly_sidecar_docs import doc, text

from tolerance_arena.assembly import step_import as si

PIN_BYTES = b"pin step bytes"
BLOCK_BYTES = b"block step bytes"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def info(index: int, name: str = "", volume: float = 100.0, valid: bool = True, **box: Any):
    return si.StepSolid(
        index=index,
        name=name,
        volume_mm3=volume,
        bbox_min_mm=box.get("lo", (0.0, 0.0, 0.0)),
        bbox_max_mm=box.get("hi", (1.0, 2.0, 3.0)),
        valid=valid,
    )


class FakeReader:
    """Stands in for ``step_import.read_step``: records each path and returns marker solids."""

    def __init__(self, solids: dict[str, list[si.StepSolid]] | None = None) -> None:
        self.solids = solids or {}
        self.calls: list[Path] = []

    def __call__(self, path: Path) -> si.StepContent:
        self.calls.append(Path(path))
        listed = self.solids.get(Path(path).name, [info(0, "one")])
        return si.StepContent(
            inspection=si.StepInspection("millimetre", 1.0, tuple(listed)),
            solids=tuple(f"{Path(path).name}#{item.index}" for item in listed),
        )


def write_world(folder: Path, document: dict | None = None) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "pin.step").write_bytes(PIN_BYTES)
    (folder / "block.step").write_bytes(BLOCK_BYTES)
    body = document if document is not None else good_document()
    path = folder / "hinge.assembly.yaml"
    path.write_text(text(body), encoding="utf-8")
    return path


def good_document() -> dict:
    document = doc()
    document["parts"][0]["step"].update(file="pin.step", sha256=sha(PIN_BYTES), solid=0)
    document["parts"][1]["step"].update(file="block.step", sha256=sha(BLOCK_BYTES), solid="block")
    return document


def named_solids() -> dict[str, list[si.StepSolid]]:
    return {"pin.step": [info(0, "pin")], "block.step": [info(0, "x"), info(1, "block")]}
