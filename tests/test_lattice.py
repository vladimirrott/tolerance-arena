# SPDX-License-Identifier: EUPL-1.2
"""The dense measured lattice: grid guards, cell content, determinism and the CLI (issue 48).

The kernel is stubbed here. The native file checks the pin transform against real geometry and the
stored gaps against ``arena verify`` on the OCCT kernel.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import socket

import pytest
from kernel_stubs import measurement, perfect_kernel

from tolerance_arena import cli, hashing, lattice, meshes, verify
from tolerance_arena.kernel_types import NativeQueryError

SCOPE = "Measured on this grid only. Nothing between the grid points was checked."
IDENTITY = [
    [1.0, 0.0, 0.0, 0.0],
    [0.0, 1.0, 0.0, 0.0],
    [0.0, 0.0, 1.0, 0.0],
    [0.0, 0.0, 0.0, 1.0],
]


def _cell(angle_deg: float = 45.0, offset_mm: float = -1.2, measure=perfect_kernel) -> dict:
    scenario = verify.validate_scenario(angle_deg, offset_mm)
    return lattice.build_cell(scenario, verify.evaluate(scenario, measure))


def test_the_default_grid_is_91_by_49_over_the_declared_fixture_box():
    grid = lattice.build_grid()
    assert grid.angle_step_deg == 1.0
    assert grid.offset_step_mm == 0.05
    assert grid.angles_deg == tuple(float(value) for value in range(91))
    assert len(grid.offsets_mm) == 49
    assert grid.offsets_mm[0] == -1.2
    assert grid.offsets_mm[-1] == 1.2
    assert grid.cell_count == 91 * 49


@pytest.mark.parametrize("step", [0.0, -1.0, float("nan"), float("inf"), float("-inf")])
def test_a_non_finite_or_non_positive_step_is_refused(step):
    with pytest.raises(lattice.LatticeError) as caught:
        lattice.axis_values(0.0, 90.0, step, bounds=(0.0, 90.0), label="angle")
    assert caught.value.reason_code == "invalid_step"


def test_an_empty_axis_is_refused():
    with pytest.raises(lattice.LatticeError) as caught:
        lattice.axis_values(50.0, 40.0, 1.0, bounds=(0.0, 90.0), label="angle")
    assert caught.value.reason_code == "empty_axis"


@pytest.mark.parametrize(
    ("low", "high"),
    [(-0.001, 90.0), (0.0, 90.001), (-1.0, 91.0)],
)
def test_a_range_outside_the_fixture_bounds_is_refused(low, high):
    with pytest.raises(lattice.LatticeError) as caught:
        lattice.axis_values(low, high, 1.0, bounds=(0.0, 90.0), label="angle")
    assert caught.value.reason_code == "outside_fixture_bounds"


@pytest.mark.parametrize("bound", [float("nan"), float("inf"), float("-inf")])
def test_a_non_finite_axis_bound_is_refused(bound):
    with pytest.raises(lattice.LatticeError) as caught:
        lattice.axis_values(bound, 90.0, 1.0, bounds=(0.0, 90.0), label="angle")
    assert caught.value.reason_code == "non_finite_axis"


def test_a_cell_carries_the_gap_verdict_reasons_result_id_witness_and_pin_transform():
    scenario = verify.validate_scenario(45.0, -1.2)
    result = verify.evaluate(scenario, perfect_kernel)
    cell = lattice.build_cell(scenario, result)
    assert cell["angle_deg"] == 45.0
    assert cell["offset_mm"] == -1.2
    assert cell["requirement_verdict"] == "violated"
    assert cell["minimum_distance_mm"] == result.minimum_distance_mm
    assert cell["reason_codes"] == ["clearance_below_minimum"]
    assert cell["result_id"] == lattice.cell_result_id(cell)
    assert result.witness_points_mm is not None
    assert cell["witness_points_view_m"] == [
        list(meshes.cad_to_view(point)) for point in result.witness_points_mm
    ]
    assert len(cell["pin_transform"]) == 4
    assert all(len(row) == 4 for row in cell["pin_transform"])


def test_a_cell_the_kernel_cannot_evaluate_is_indeterminate_and_has_no_number():
    scenario = verify.validate_scenario(45.0, -1.2)

    def failing(_scenario):
        raise NativeQueryError("kernel_query_failed", "boom")

    result = verify.evaluate(scenario, failing)
    cell = lattice.build_cell(scenario, result)
    assert result.requirement_verdict == "indeterminate"
    assert cell["requirement_verdict"] == "indeterminate"
    assert cell["minimum_distance_mm"] is None
    assert cell["witness_points_view_m"] is None
    assert cell["reason_codes"] == ["kernel_query_failed"]
    assert cell["pin_transform"] is not None


def test_a_completed_result_without_a_measurement_is_refused():
    scenario = verify.validate_scenario(45.0, -1.2)
    result = verify.evaluate(scenario, perfect_kernel)
    incomplete = result.model_copy(update={"minimum_distance_mm": None})
    with pytest.raises(lattice.LatticeError) as caught:
        lattice.build_cell(scenario, incomplete)
    assert caught.value.reason_code == "incomplete_result"


@pytest.mark.parametrize(
    ("grid", "reason"),
    [
        (
            lattice.LatticeGrid(
                angles_deg=(),
                offsets_mm=(0.0,),
                angle_step_deg=1.0,
                offset_step_mm=0.05,
                angle_bounds_deg=(0.0, 90.0),
                offset_bounds_mm=(-1.2, 1.2),
            ),
            "empty_axis",
        ),
        (
            lattice.LatticeGrid(
                angles_deg=(0.0, 91.0),
                offsets_mm=(0.0,),
                angle_step_deg=1.0,
                offset_step_mm=0.05,
                angle_bounds_deg=(0.0, 90.0),
                offset_bounds_mm=(-1.2, 1.2),
            ),
            "outside_fixture_bounds",
        ),
        (
            lattice.LatticeGrid(
                angles_deg=(0.0,),
                offsets_mm=(0.0,),
                angle_step_deg=0.0,
                offset_step_mm=0.05,
                angle_bounds_deg=(0.0, 0.0),
                offset_bounds_mm=(0.0, 0.0),
            ),
            "invalid_step",
        ),
        (
            lattice.LatticeGrid(
                angles_deg=(0.0, 45.0),
                offsets_mm=(0.0,),
                angle_step_deg=1.0,
                offset_step_mm=0.05,
                angle_bounds_deg=(0.0, 90.0),
                offset_bounds_mm=(-1.2, 1.2),
            ),
            "invalid_grid",
        ),
        (
            lattice.LatticeGrid(
                angles_deg=(float("nan"),),
                offsets_mm=(0.0,),
                angle_step_deg=1.0,
                offset_step_mm=0.05,
                angle_bounds_deg=(0.0, 90.0),
                offset_bounds_mm=(-1.2, 1.2),
            ),
            "non_finite_axis",
        ),
    ],
)
def test_export_refuses_an_invalid_prebuilt_grid_before_writing(tmp_path, grid, reason):
    target = tmp_path / "lattice.json"
    with pytest.raises(lattice.LatticeError) as caught:
        lattice.export_lattice(target, grid=grid, measure=perfect_kernel)
    assert caught.value.reason_code == reason
    assert not target.exists()


def test_the_result_id_is_the_canonical_hash_of_the_cell_content():
    cell = _cell()
    expected = hashing.canonical_sha256(
        {key: value for key, value in cell.items() if key != "result_id"}
    )
    assert cell["result_id"] == expected
    assert cell["result_id"] != "0" * 64


def test_the_result_id_changes_when_the_measured_gap_changes():
    scenario = verify.validate_scenario(45.0, -1.2)
    low = lattice.build_cell(scenario, verify.evaluate(scenario, lambda _s: measurement(0.8)))
    high = lattice.build_cell(scenario, verify.evaluate(scenario, lambda _s: measurement(2.0)))
    assert low["result_id"] != high["result_id"]


def test_the_pin_transform_is_the_identity_at_the_nominal_pose():
    cell = _cell(0.0, 0.0)
    for got_row, want_row in zip(cell["pin_transform"], IDENTITY, strict=True):
        assert got_row == pytest.approx(want_row, abs=1e-15)


def test_export_writes_the_header_and_cells_and_is_byte_identical(tmp_path):
    grid = lattice.build_grid(angle_step_deg=30.0, offset_step_mm=0.6)
    first = tmp_path / "first.json"
    second = tmp_path / "second.json"
    document = lattice.export_lattice(first, grid=grid, measure=perfect_kernel)
    again = lattice.export_lattice(second, grid=grid, measure=perfect_kernel)

    assert first.read_bytes() == second.read_bytes()
    assert (
        hashlib.sha256(first.read_bytes()).hexdigest()
        == hashlib.sha256(second.read_bytes()).hexdigest()
    )
    assert again == document
    assert document["schema_version"] == "1"
    assert document["fixture"] == "rotating_pin_v1"
    assert document["checked_pair"] == ["pin", "obstacle"]
    assert document["scope_statement"] == SCOPE
    assert document["axes"]["angle_deg"] == {
        "bounds": [0.0, 90.0],
        "step": 30.0,
        "count": 4,
        "values": [0.0, 30.0, 60.0, 90.0],
    }
    assert document["axes"]["offset_mm"] == {
        "bounds": [-1.2, 1.2],
        "step": 0.6,
        "count": 5,
        "values": [-1.2, -0.6, 0.0, 0.6, 1.2],
    }
    assert document["steps"] == {"angle_deg": 30.0, "offset_mm": 0.6}
    assert document["requirement"] == {
        "text": "pin-obstacle gap >= 1.5 mm",
        "minimum_clearance_mm": 1.5,
        "oracle_tolerance_mm": 1e-5,
        "ambiguity_band_mm": 1e-5,
    }
    assert document["cad_to_view"] == [list(row) for row in meshes.CAD_TO_VIEW_MATRIX]
    assert document["environment"]["build123d"]
    assert document["environment"]["cadquery-ocp-novtk"]
    assert document["input_sha256"] == lattice.input_hash(document)
    assert len(document["cells"]) == 20
    assert [(cell["angle_deg"], cell["offset_mm"]) for cell in document["cells"]] == [
        (angle, offset)
        for angle in (0.0, 30.0, 60.0, 90.0)
        for offset in (-1.2, -0.6, 0.0, 0.6, 1.2)
    ]


def test_the_file_is_sorted_json_with_one_trailing_newline(tmp_path):
    target = tmp_path / "lattice.json"
    document = lattice.export_lattice(
        target,
        grid=lattice.build_grid(angle_step_deg=45.0, offset_step_mm=1.2),
        measure=perfect_kernel,
    )
    expected = (json.dumps(document, indent=2, sort_keys=True, allow_nan=False) + "\n").encode(
        "utf-8"
    )
    assert target.read_bytes() == expected


def test_a_non_finite_cell_value_never_reaches_the_file(tmp_path, monkeypatch):
    monkeypatch.setattr(
        lattice,
        "pin_transform_view",
        lambda *args: [[float("nan")] * 4 for _ in range(4)],
    )
    monkeypatch.setattr(lattice, "cell_result_id", lambda cell: "0" * 64)
    target = tmp_path / "lattice.json"
    with pytest.raises(ValueError, match="Out of range float values"):
        lattice.export_lattice(
            target,
            grid=lattice.build_grid(angle_step_deg=45.0, offset_step_mm=1.2),
            measure=perfect_kernel,
        )
    assert not target.exists()


def test_the_command_makes_no_network_call_and_reads_no_environment(tmp_path, monkeypatch, capsys):
    class NoEnvironment:
        def __getitem__(self, key):
            raise AssertionError(f"environment read: {key}")

        def get(self, key, default=None):
            raise AssertionError(f"environment read: {key}")

        def __contains__(self, key):
            raise AssertionError(f"environment read: {key}")

        def __iter__(self):
            raise AssertionError("environment iterated")

        def __len__(self):
            return 0

        def keys(self):
            raise AssertionError("environment keys")

        def items(self):
            raise AssertionError("environment items")

        def values(self):
            raise AssertionError("environment values")

        def copy(self):
            return {}

    class NoWorker:
        def __init__(self):
            raise AssertionError("worker started")

    def no_network(self, address, *args, **kwargs):
        raise AssertionError(f"network call to {address!r}")

    target = tmp_path / "lattice.json"
    with monkeypatch.context() as scoped:
        scoped.setattr(os, "environ", NoEnvironment())
        scoped.setattr(socket.socket, "connect", no_network)
        scoped.setattr(cli, "CadWorker", NoWorker)
        scoped.setattr(argparse, "_", lambda message: message)
        scoped.setattr(shutil, "get_terminal_size", lambda: os.terminal_size((80, 24)))
        code = cli.main(
            [
                "export-lattice",
                "--angle-step",
                "45",
                "--offset-step",
                "1.2",
                "--output",
                str(target),
                "--json",
            ],
            measure=perfect_kernel,
        )
    assert code == 0
    document = json.loads(capsys.readouterr().out)
    assert target.is_file()
    assert json.loads(target.read_text(encoding="utf-8")) == document
    assert len(document["cells"]) == 9


@pytest.mark.parametrize(
    ("arguments", "reason"),
    [
        (["--angle-step", "0"], "invalid_step"),
        (["--offset-step", "-0.1"], "invalid_step"),
        (["--angle-step", "1e999"], "invalid_step"),
        (["--angle-low", "-0.001"], "outside_fixture_bounds"),
        (["--angle-high", "91"], "outside_fixture_bounds"),
        (["--offset-low", "-2"], "outside_fixture_bounds"),
        (["--offset-high", "2"], "outside_fixture_bounds"),
        (["--angle-low", "50", "--angle-high", "40"], "empty_axis"),
        (["--offset-low", "1", "--offset-high", "-1"], "empty_axis"),
        (["--angle-low=-1e999"], "non_finite_axis"),
    ],
)
def test_the_cli_refuses_a_bad_grid_before_the_worker_and_writes_no_file(
    tmp_path, monkeypatch, capsys, arguments, reason
):
    class NoWorker:
        def __init__(self):
            raise AssertionError("worker started")

    monkeypatch.setattr(cli, "CadWorker", NoWorker)
    target = tmp_path / "lattice.json"
    code = cli.main(["export-lattice", *arguments, "--output", str(target)])
    assert code == 2
    assert not target.exists()
    assert reason in capsys.readouterr().err


def test_the_cli_writes_one_json_file_with_an_injected_measure(tmp_path, capsys):
    target = tmp_path / "lattice.json"
    code = cli.main(
        [
            "export-lattice",
            "--angle-step",
            "45",
            "--offset-step",
            "1.2",
            "--output",
            str(target),
            "--json",
        ],
        measure=perfect_kernel,
    )
    assert code == 0
    document = json.loads(capsys.readouterr().out)
    assert json.loads(target.read_text(encoding="utf-8")) == document
    assert len(document["cells"]) == 9


def test_an_injected_measure_never_starts_a_worker(tmp_path, monkeypatch):
    class NoWorker:
        def __init__(self):
            raise AssertionError("worker started")

    monkeypatch.setattr(cli, "CadWorker", NoWorker)
    target = tmp_path / "lattice.json"
    code = cli.main(
        ["export-lattice", "--angle-step", "45", "--offset-step", "1.2", "--output", str(target)],
        measure=perfect_kernel,
    )
    assert code == 0
    assert target.is_file()


def test_an_output_path_that_is_a_directory_is_refused(tmp_path):
    with pytest.raises(lattice.LatticeError) as caught:
        lattice.export_lattice(
            tmp_path,
            grid=lattice.build_grid(angle_step_deg=45.0, offset_step_mm=1.2),
            measure=perfect_kernel,
        )
    assert caught.value.reason_code == "invalid_output"
