# SPDX-License-Identifier: EUPL-1.2
"""The committed page of the v7 replicate campaign is the page its generator writes.

The generator reads the committed records of both campaigns and asks git for the first commit of
each amendment, so this test needs the history of the repository. It sits apart from
tests/test_evaluation_report_v7_replicate.py, whose mutation scope runs in a copy of the tree
without history.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load_module(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_committed_page_is_the_page_the_generator_writes_from_the_committed_records(
    tmp_path, monkeypatch
):
    report = load_module("make_evaluation_report_v7_replicate")
    monkeypatch.chdir(ROOT)  # the page names the record folders by their relative default paths
    out = tmp_path / "page.md"
    assert report.main(["--out", str(out), "--repo", str(ROOT)]) == 0
    assert (ROOT / "docs" / "analyst-evaluation-v7-replicate.md").read_bytes() == out.read_bytes()
