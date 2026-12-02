# SPDX-License-Identifier: EUPL-1.2
"""The M1 commands: ``arena fixture``, ``arena validate-spec`` and ``arena verify --spec``.

Pure tests inject the measurement. The native tests live in ``tests/test_typed_native.py``.
"""

from __future__ import annotations

import json
import math
import subprocess
import sys
from pathlib import Path

import yaml
from kernel_stubs import perfect_kernel

from tolerance_arena import cli, models
from tolerance_arena.native import NativeQueryError

SRC = Path(__file__).resolve().parents[1] / "src"


def failing_kernel(scenario):
    raise NativeQueryError("kernel_not_done", "injected")


def write_fixture(tmp_path: Path) -> tuple[Path, Path]:
    spec = tmp_path / "mechanism.yaml"
    scenario = tmp_path / "scenario.json"
    spec.write_text(yaml.safe_dump(models.fixture_document(), sort_keys=False), encoding="utf-8")
    scenario.write_text(json.dumps(models.fixture_scenario_document()), encoding="utf-8")
    return spec, scenario


def run_json(argv, capsys, measure=perfect_kernel):
    code = cli.main(argv, measure=measure)
    return code, json.loads(capsys.readouterr().out)


# --- fixture -----------------------------------------------------------------------------------


def test_fixture_writes_the_documented_sidecar_and_scenario(tmp_path, capsys):
    assert cli.main(["fixture", "rotating-pin", "--output", str(tmp_path)]) == 0
    spec_path = tmp_path / "mechanism.yaml"
    scenario_path = tmp_path / "scenario.json"
    assert spec_path.is_file() and scenario_path.is_file()
    assert models.load_spec(spec_path).policy_hash() == models.fixture_spec().policy_hash()
    scenario = models.load_scenario(models.fixture_spec(), scenario_path)
    assert (scenario.angle_deg, scenario.offset_mm) == (45.0, -1.2)
    out = capsys.readouterr().out
    assert "mechanism.yaml" in out and "scenario.json" in out


def test_fixture_prints_yaml_to_stdout_without_an_output_directory(capsys):
    assert cli.main(["fixture", "rotating-pin"]) == 0
    document = yaml.safe_load(capsys.readouterr().out)
    assert document["geometry"]["template_id"] == "rotating_pin_v1"
    assert document["requirements"][0]["minimum_mm"] == 1.5


def test_fixture_json_carries_both_hashes(capsys):
    code, document = run_json(["fixture", "rotating-pin", "--json"], capsys)
    assert code == 0
    assert document["policy_sha256"] == models.fixture_spec().policy_hash()
    assert (
        document["design_sha256"]
        == models.DesignRevision.from_spec(models.fixture_spec()).geometry_hash
    )
    assert document["scenario"]["deviations_mm"] == {"placement_error": -1.2}


def test_an_unknown_fixture_template_is_invalid_input(capsys):
    assert cli.main(["fixture", "assembly"]) == 2
    assert "unknown fixture" in capsys.readouterr().err


# --- validate-spec -----------------------------------------------------------------------------


def test_validate_spec_accepts_the_fixture(tmp_path, capsys):
    spec, _ = write_fixture(tmp_path)
    assert cli.main(["validate-spec", str(spec)]) == 0
    out = capsys.readouterr().out
    assert "valid" in out
    assert models.fixture_spec().policy_hash() in out


def test_validate_spec_json_reports_validity_and_hashes(tmp_path, capsys):
    spec, _ = write_fixture(tmp_path)
    code, document = run_json(["validate-spec", str(spec), "--json"], capsys)
    assert code == 0
    assert document["valid"] is True
    assert document["schema_version"] == "1.0"
    assert document["policy_sha256"] == models.fixture_spec().policy_hash()
    assert len(document["design_sha256"]) == 64


def test_validate_spec_rejects_a_stale_binding(tmp_path, capsys):
    doc = models.fixture_document()
    doc["bindings"]["obstacle_placement_radius"]["parameter"] = "removed_mm"
    spec = tmp_path / "stale.yaml"
    spec.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    assert cli.main(["validate-spec", str(spec)]) == 2
    assert "binding" in capsys.readouterr().err
    code, document = run_json(["validate-spec", str(spec), "--json"], capsys)
    assert code == 2
    assert document["valid"] is False
    assert "binding" in document["error"]


def test_validate_spec_rejects_a_missing_file(tmp_path, capsys):
    assert cli.main(["validate-spec", str(tmp_path / "absent.yaml")]) == 2
    assert "invalid spec" in capsys.readouterr().err


# --- verify --spec -----------------------------------------------------------------------------


def test_verify_with_spec_and_scenario_returns_the_typed_result(tmp_path, capsys):
    spec, scenario = write_fixture(tmp_path)
    code, document = run_json(
        ["verify", "--spec", str(spec), "--scenario", str(scenario), "--json"], capsys
    )
    assert code == 1
    assert document["schema_version"] == "1.0"
    assert document["execution"] == "completed"
    assert document["query"]["relation"] == "separated"
    assert math.isclose(document["query"]["minimum_distance_mm"], 0.8, abs_tol=1e-9)
    assert document["constraints"][0]["verdict"] == "violated"
    assert document["constraints"][0]["reason_codes"] == ["clearance_below_minimum"]
    assert document["scope"]["checked_pair"] == ["pin", "obstacle"]
    assert "nothing else" in document["scope"]["statement"].lower()
    assert document["scenario"]["scenario_id"].startswith("scenario-")
    assert len(document["result_id"]) == 64
    assert document["policy_hash"] == models.fixture_spec().policy_hash()
    assert (
        document["design_hash"]
        == models.DesignRevision.from_spec(models.fixture_spec()).geometry_hash
    )
    assert {fact["name"] for fact in document["verifier"]} >= {
        "python",
        "build123d",
        "cadquery-ocp-novtk",
        "tolerance-arena",
    }


def test_verify_with_spec_text_names_the_levels(tmp_path, capsys):
    spec, scenario = write_fixture(tmp_path)
    assert (
        cli.main(
            ["verify", "--spec", str(spec), "--scenario", str(scenario)], measure=perfect_kernel
        )
        == 1
    )
    out = capsys.readouterr().out
    for label in (
        "fixture: rotating_pin_v1",
        "execution: completed",
        "relation: separated",
        "verdict: violated",
        "scenario_id: scenario-",
        "policy_sha256:",
        "design_sha256:",
        "result_id:",
    ):
        assert label in out, label


def test_verify_with_spec_nominal_is_satisfied(tmp_path, capsys):
    spec, scenario = write_fixture(tmp_path)
    scenario.write_text(
        json.dumps(
            {"joint_positions_deg": {"arm_hinge": 45.0}, "deviations_mm": {"placement_error": 0}}
        ),
        encoding="utf-8",
    )
    code, document = run_json(
        ["verify", "--spec", str(spec), "--scenario", str(scenario), "--json"], capsys
    )
    assert code == 0
    assert document["constraints"][0]["verdict"] == "satisfied"
    assert math.isclose(document["query"]["minimum_distance_mm"], 2.0, abs_tol=1e-9)


def test_verify_with_spec_failed_query_is_failed_execution_and_indeterminate(tmp_path, capsys):
    spec, scenario = write_fixture(tmp_path)
    code, document = run_json(
        ["verify", "--spec", str(spec), "--scenario", str(scenario), "--json"],
        capsys,
        measure=failing_kernel,
    )
    assert code == 2
    assert document["execution"] == "failed"
    assert document["query"]["kernel_status"] == "kernel_query_failed"
    assert document["query"]["minimum_distance_mm"] is None
    assert document["query"]["native_error"] == "kernel_not_done"
    assert document["constraints"][0]["verdict"] == "indeterminate"
    assert document["constraints"][0]["reason_codes"] == ["kernel_query_failed"]


def test_verify_with_spec_threshold_ambiguity_is_indeterminate(tmp_path, capsys):
    spec, scenario = write_fixture(tmp_path)
    scenario.write_text(
        json.dumps(
            {
                "joint_positions_deg": {"arm_hinge": 45.0},
                "deviations_mm": {"placement_error": -0.5},
            }
        ),
        encoding="utf-8",
    )
    code, document = run_json(
        ["verify", "--spec", str(spec), "--scenario", str(scenario), "--json"], capsys
    )
    assert code == 2
    assert document["constraints"][0]["verdict"] == "indeterminate"
    assert document["constraints"][0]["reason_codes"] == ["within_ambiguity_band"]


def test_verify_refuses_an_edited_design_in_m1(tmp_path, capsys):
    doc = models.fixture_document()
    doc["geometry"]["parameters"]["obstacle_placement_radius_mm"] = 46.5
    spec = tmp_path / "edited.yaml"
    spec.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    scenario = tmp_path / "scenario.json"
    scenario.write_text(json.dumps(models.fixture_scenario_document()), encoding="utf-8")
    assert cli.main(["validate-spec", str(spec)]) == 0
    capsys.readouterr()
    assert (
        cli.main(
            ["verify", "--spec", str(spec), "--scenario", str(scenario)], measure=perfect_kernel
        )
        == 2
    )
    assert "nominal design" in capsys.readouterr().err


def test_verify_rejects_missing_or_mixed_input_modes(tmp_path, capsys):
    spec, scenario = write_fixture(tmp_path)
    assert cli.main(["verify", "--angle-deg", "45"]) == 2
    assert cli.main(["verify", "--spec", str(spec)]) == 2
    assert (
        cli.main(
            [
                "verify",
                "--angle-deg",
                "45",
                "--offset-mm",
                "0",
                "--spec",
                str(spec),
                "--scenario",
                str(scenario),
            ],
            measure=perfect_kernel,
        )
        == 2
    )
    assert "invalid input" in capsys.readouterr().err


def test_typed_models_import_no_agent_runtime_or_network():
    code = (
        "import socket, sys; "
        "socket.socket.connect = lambda *a, **k: (_ for _ in ()).throw(AssertionError('network')); "
        "import tolerance_arena.models; "
        "assert 'strands' not in sys.modules; "
        "assert 'openai' not in sys.modules; "
        "assert 'httpx2' not in sys.modules; "
        "print('offline')"
    )
    done = subprocess.run(
        [sys.executable, "-c", code],
        cwd=SRC.parent,
        env={"PYTHONPATH": str(SRC), "PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "offline"


def test_fixture_refuses_an_output_path_that_is_a_file(tmp_path, capsys):
    target = tmp_path / "file"
    target.write_text("x", encoding="utf-8")
    assert cli.main(["fixture", "rotating-pin", "--output", str(target)]) == 2
    assert "not a directory" in capsys.readouterr().err


def test_validate_spec_rejects_a_directory(tmp_path, capsys):
    assert cli.main(["validate-spec", str(tmp_path)]) == 2
    assert "invalid spec" in capsys.readouterr().err


def test_verify_needs_both_spec_and_scenario(tmp_path, capsys):
    spec, _ = write_fixture(tmp_path)
    assert cli.main(["verify", "--spec", str(spec)], measure=perfect_kernel) == 2
    assert "give either" in capsys.readouterr().err


def test_verify_needs_both_legacy_numbers(capsys):
    assert cli.main(["verify", "--angle-deg", "45"], measure=perfect_kernel) == 2
    assert "verify needs" in capsys.readouterr().err


def test_a_fixture_check_failure_keeps_its_own_kernel_status(tmp_path, capsys):
    from tolerance_arena.fixture import FixtureError

    def broken_fixture(scenario):
        raise FixtureError("tampered solid")

    spec, scenario = write_fixture(tmp_path)
    code, document = run_json(
        ["verify", "--spec", str(spec), "--scenario", str(scenario), "--json"],
        capsys,
        measure=broken_fixture,
    )
    assert code == 2
    assert document["execution"] == "failed"
    assert document["query"]["kernel_status"] == "fixture_check_failed"
    assert document["query"]["native_error"] == "fixture_check_failed"
    assert document["constraints"][0]["reason_codes"] == ["fixture_check_failed"]
