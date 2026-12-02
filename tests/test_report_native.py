# SPDX-License-Identifier: EUPL-1.2
"""The report command over a bundle measured by the real OCCT kernel (issue 14)."""

from __future__ import annotations

import json

import pytest

from tolerance_arena import cli, models

pytestmark = pytest.mark.native


def test_report_reads_a_real_kernel_bundle(tmp_path, capsys):
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    spec_path = bundle / "specification.json"
    scenario_path = bundle / "scenario.json"
    spec_path.write_text(
        json.dumps(models.fixture_spec().model_dump(mode="json"), indent=2) + "\n",
        encoding="utf-8",
    )
    scenario_path.write_text(
        json.dumps(models.fixture_scenario_document(), indent=2) + "\n", encoding="utf-8"
    )
    assert (
        cli.main(
            [
                "verify",
                "--spec",
                str(spec_path),
                "--scenario",
                str(scenario_path),
                "--in-process",
                "--json",
            ]
        )
        == 1
    )
    result = json.loads(capsys.readouterr().out)
    (bundle / "result.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    assert cli.main(["report", str(bundle)]) == 0
    out = capsys.readouterr().out
    assert "violated" in out
    assert str(result["query"]["minimum_distance_mm"]) in out
    assert "Nothing else was checked" in out
