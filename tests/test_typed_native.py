# SPDX-License-Identifier: EUPL-1.2
"""The M1 verify command against the real OCCT kernel (issue 7).

The injected-kernel tests prove the result mapping. These prove that the same command with
``--in-process`` measures the fixture and lands in the same result classes.
"""

from __future__ import annotations

import json

import pytest
import yaml

from tolerance_arena import cli, models

pytestmark = pytest.mark.native


def write_fixture(tmp_path, offset_mm: float) -> tuple[str, str]:
    spec = tmp_path / "mechanism.yaml"
    scenario = tmp_path / "scenario.json"
    spec.write_text(yaml.safe_dump(models.fixture_document(), sort_keys=False), encoding="utf-8")
    scenario.write_text(
        json.dumps(
            {
                "joint_positions_deg": {"arm_hinge": 45.0},
                "deviations_mm": {"placement_error": offset_mm},
            }
        ),
        encoding="utf-8",
    )
    return str(spec), str(scenario)


def run_json(argv, capsys):
    code = cli.main(argv)
    return code, json.loads(capsys.readouterr().out)


def test_nominal_gap_is_satisfied_with_the_real_kernel(tmp_path, capsys):
    spec, scenario = write_fixture(tmp_path, 0.0)
    code, document = run_json(
        ["verify", "--spec", spec, "--scenario", scenario, "--in-process", "--json"], capsys
    )
    assert code == 0
    assert document["execution"] == "completed"
    assert document["query"]["kernel_status"] == "completed"
    assert document["query"]["minimum_distance_mm"] == pytest.approx(2.0, abs=1e-9)
    assert document["constraints"][0]["verdict"] == "satisfied"


def test_adverse_gap_is_violated_with_the_real_kernel(tmp_path, capsys):
    spec, scenario = write_fixture(tmp_path, -1.2)
    code, document = run_json(
        ["verify", "--spec", spec, "--scenario", scenario, "--in-process", "--json"], capsys
    )
    assert code == 1
    assert document["query"]["minimum_distance_mm"] == pytest.approx(0.8, abs=1e-9)
    assert document["constraints"][0]["verdict"] == "violated"
    assert document["constraints"][0]["reason_codes"] == ["clearance_below_minimum"]


def test_threshold_band_is_indeterminate_with_the_real_kernel(tmp_path, capsys):
    spec, scenario = write_fixture(tmp_path, -0.5)
    code, document = run_json(
        ["verify", "--spec", spec, "--scenario", scenario, "--in-process", "--json"], capsys
    )
    assert code == 2
    assert document["query"]["minimum_distance_mm"] == pytest.approx(1.5, abs=1e-9)
    assert document["constraints"][0]["verdict"] == "indeterminate"
    assert document["constraints"][0]["reason_codes"] == ["within_ambiguity_band"]
