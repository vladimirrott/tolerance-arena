# SPDX-License-Identifier: EUPL-1.2
"""``arena assembly verify``, ``sweep``, ``search``, ``replay`` and ``report`` (AP-10).

The kernel is replaced by a stand-in measure function through the ``measurer_factory`` seam, and
the STEP reader by a fake. The native tests run the real chain.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from assembly_world import FakeReader, named_solids, write_world
from pipeline_helpers import StubFactory

from tolerance_arena import cli as arena_cli
from tolerance_arena import verify
from tolerance_arena.assembly import cli as acli
from tolerance_arena.assembly import families

SRC = Path(__file__).resolve().parents[2] / "src" / "tolerance_arena" / "assembly"


@pytest.fixture
def world(tmp_path: Path) -> Path:
    return write_world(tmp_path / "world")


def run(
    argv: list[str], capsys: pytest.CaptureFixture[str], factory: StubFactory | None = None, **kw
) -> tuple[int, str, str]:
    code = acli.main(
        argv,
        reader=FakeReader(named_solids()),
        measurer_factory=factory or StubFactory(),
        **kw,
    )
    out, err = capsys.readouterr()
    return code, out, err


# --- verify -----------------------------------------------------------------------------------


def test_verify_a_satisfied_pose_exits_0_and_prints_the_result(
    world: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, _ = run(["verify", "--sidecar", str(world), "--q", "10", "--delta-mm", "0"], capsys)
    assert code == 0
    lines = out.splitlines()
    assert lines[0] == "ToleranceArena assembly clearance check: pin vs block"
    for expected in (
        "assembly: hinge.assembly",
        "requirement: pin-block gap >= 1.5 mm",
        "joint_value_deg: 10.0",
        "deviation_mm: 0.0",
        "native_gap_mm: 4.0",
        "reference_source: remeasure",
        "verdict: satisfied",
        "reason_codes: none",
        "checked_pair: pin, block",
    ):
        assert expected in lines, expected
    assert any(
        line.startswith("scope: Checked the pair pin/block at this one pose only") for line in lines
    )
    assert "Nothing else was checked" in out


def test_verify_a_violated_pose_exits_1_and_an_indeterminate_pose_exits_2(
    world: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, _ = run(["verify", "--sidecar", str(world), "--q", "45", "--delta-mm=-0.5"], capsys)
    assert code == 1 and "verdict: violated" in out
    band = StubFactory(lambda q, d: 1.5)
    code, out, _ = run(
        ["verify", "--sidecar", str(world), "--q", "45", "--delta-mm", "0"], capsys, band
    )
    assert code == 2 and "reason_codes: within_ambiguity_band" in out


def test_verify_json_is_the_stored_result_with_the_scope(
    world: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, _ = run(
        ["verify", "--sidecar", str(world), "--q", "45", "--delta-mm=-0.5", "--json"], capsys
    )
    document = json.loads(out)
    assert code == 1
    assert document["result"]["requirement_verdict"] == "violated"
    assert document["result"]["checked_pair"] == ["pin", "block"]
    assert "Nothing else was checked" in document["scope_statement"]
    assert document["source"]["kind"] == "sidecar"


def test_every_outcome_maps_to_the_pin_exit_code(
    world: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    for gap, verdict in ((4.0, "satisfied"), (1.0, "violated"), (1.5, "indeterminate")):
        code, out, _ = run(
            ["verify", "--sidecar", str(world), "--q", "10", "--delta-mm", "0"],
            capsys,
            StubFactory(lambda q, d, g=gap: g),
        )
        assert f"verdict: {verdict}" in out
        assert code == arena_cli.exit_code_for(verdict)


@pytest.mark.parametrize(
    "extra",
    [
        ["--q", "91", "--delta-mm", "0"],
        ["--q", "10", "--delta-mm", "0.6"],
        ["--q", "nan", "--delta-mm", "0"],
        ["--q", "10", "--delta-mm", "inf"],
    ],
)
def test_a_pose_outside_the_declared_ranges_exits_2_and_measures_nothing(
    world: Path, capsys: pytest.CaptureFixture[str], extra: list[str]
) -> None:
    factory = StubFactory()
    code, out, err = run(["verify", "--sidecar", str(world), *extra], capsys, factory)
    assert code == 2 and out == "" and "invalid input" in err
    assert all(measure.calls == [] for measure in factory.measures)


def test_the_source_is_one_sidecar_or_one_family(
    world: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pose = ["--q", "10", "--delta-mm", "0"]
    for argv, message in (
        (["verify", *pose], "give --sidecar or --family"),
        (["verify", "--sidecar", str(world), "--family", "lever-stop", *pose], "not both"),
        (["verify", "--sidecar", str(world), "--planted", *pose], "only with --family"),
        (["verify", "--sidecar", str(world), "--param", "a=1", *pose], "only with --family"),
        (["verify", "--family", "lever-stop", "--planted", "--param", "a=1", *pose], "not both"),
        (["verify", "--family", "no-such", "--planted", *pose], "unknown family"),
        (["verify", "--family", "lever-stop", *pose], "missing parameters"),
    ):
        code, out, err = run(argv, capsys)
        assert code == 2 and out == "", argv
        assert message in err, (argv, err)


def test_a_refused_sidecar_exits_2_and_names_the_field(
    world: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (world.parent / "pin.step").write_bytes(b"changed")
    code, out, err = run(["verify", "--sidecar", str(world), "--q", "1", "--delta-mm", "0"], capsys)
    assert code == 2 and out == "" and "refused: parts[0].step.sha256" in err


# --- sweep ------------------------------------------------------------------------------------


def test_sweep_a_clean_grid_exits_0_with_the_grid_and_its_scope(
    world: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, _ = run(
        ["sweep", "--sidecar", str(world), "--four-point", "--delta-values=-0.5,0,0.5"],
        capsys,
        StubFactory(lambda q, d: 4.0),
    )
    assert code == 0
    assert "points_evaluated: 12" in out and "campaign_conclusion: no_failure_found" in out
    assert "q_values_deg: 0.0, 30.0, 60.0, 90.0 (spacing: 30.0, 30.0, 30.0)" in out
    assert "satisfied: 12" in out and "violated: 0" in out
    assert "scope: Sampled grid only: 12 points (4 q values x 3 deviations)" in out


def test_sweep_that_meets_the_dip_exits_1_and_a_bad_grid_point_exits_2(
    world: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, _ = run(
        ["sweep", "--sidecar", str(world), "--q-values", "30,45,60", "--delta-values=-0.5"], capsys
    )
    assert code == 1 and "campaign_conclusion: failure_found" in out and "verdict=violated" in out
    code, out, err = run(
        ["sweep", "--sidecar", str(world), "--q-values", "30,95", "--delta-values", "0"], capsys
    )
    assert code == 2 and out == "" and "invalid input" in err


def test_sweep_needs_a_joint_grid_and_json_carries_the_scope(
    world: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, _, err = run(["sweep", "--sidecar", str(world), "--delta-values", "0"], capsys)
    assert code == 2 and "--q-values or --four-point" in err
    code, out, _ = run(
        ["sweep", "--sidecar", str(world), "--q-values", "0,90", "--delta-values", "0", "--json"],
        capsys,
        StubFactory(lambda q, d: 4.0),
    )
    document = json.loads(out)
    assert code == 0 and document["sweep"]["campaign_conclusion"] == "no_failure_found"
    assert document["sweep"]["scope_statement"].startswith("Sampled grid only")


# --- search, replay, report -------------------------------------------------------------------


def test_search_finds_the_dip_writes_the_ledger_and_the_bundle_and_exits_1(
    world: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out_dir = tmp_path / "found"
    code, out, _ = run(
        [
            "search",
            "--sidecar",
            str(world),
            "--budget",
            "30",
            "--seed",
            "1",
            "--output",
            str(out_dir),
        ],
        capsys,
    )
    assert code == 1
    for line in (
        "ToleranceArena bounded search: pin vs block",
        "strategy: seeded",
        "budget: 30",
        "conclusion: failure_found",
        f"bundle: {out_dir}",
    ):
        assert line in out.splitlines(), line
    assert (out_dir / "ledger.json").is_file() and (out_dir / "manifest.json").is_file()
    assert re.search(r"credits_spent: \d+", out) and "latency_s:" in out


def test_search_without_a_finding_exits_0_and_writes_no_bundle(
    world: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out_dir = tmp_path / "clean"
    code, out, _ = run(
        ["search", "--sidecar", str(world), "--budget", "12", "--output", str(out_dir)],
        capsys,
        StubFactory(lambda q, d: 4.0),
    )
    assert code == 0 and "conclusion: no_failure_found" in out
    assert "bundle: not written (use --output)" in out or f"bundle: {out_dir}" not in out
    assert (out_dir / "ledger.json").is_file() and not (out_dir / "manifest.json").exists()


def test_search_default_budget_is_100_and_an_invalid_budget_exits_2(
    world: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, _ = run(["search", "--sidecar", str(world)], capsys, StubFactory(lambda q, d: 4.0))
    assert code == 0 and "budget: 100" in out and "credits_spent: 100" in out
    assert "seed: 42" in out and "strategy: seeded" in out
    for bad in ("0", "-3"):
        code, out, err = run(["search", "--sidecar", str(world), "--budget", bad], capsys)
        assert code == 2 and out == "" and "invalid input" in err


def test_search_json_replay_and_report_chain(
    world: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out_dir = tmp_path / "chain"
    code, out, _ = run(
        ["search", "--sidecar", str(world), "--budget", "30", "--output", str(out_dir), "--json"],
        capsys,
    )
    document = json.loads(out)
    assert code == 1 and document["conclusion"] == "failure_found"
    assert document["bundle"] == str(out_dir) and document["findings"][0]["verdict"] == "violated"

    code, out, _ = run(["replay", str(out_dir)], capsys)
    assert code == 1  # a matching replay of a violated bundle exits like the pin replay
    for line in (
        "replay: match",
        "stored_verdict: violated",
        "replayed_verdict: violated",
        "stored_distance_mm: 1.0",
        "replayed_distance_mm: 1.0",
        "numerical_match: true",
    ):
        assert line in out.splitlines(), line
    code, out, _ = run(["replay", str(out_dir), "--json"], capsys)
    assert json.loads(out)["matched"] is True

    code, out, _ = run(["report", str(out_dir)], capsys)
    assert code == 0 and out.startswith("# Assembly clearance report: pin vs block")
    target = tmp_path / "page.html"
    code, _, _ = run(["report", str(out_dir), "--format", "html", "--output", str(target)], capsys)
    assert code == 0 and target.read_text(encoding="utf-8").startswith("<!DOCTYPE html>")


def test_replay_of_a_mismatch_exits_2_and_a_refusal_exits_2_with_the_reason(
    world: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out_dir = tmp_path / "b"
    run(["search", "--sidecar", str(world), "--budget", "30", "--output", str(out_dir)], capsys)
    code, out, _ = run(["replay", str(out_dir)], capsys, StubFactory(lambda q, d: 4.0))
    assert (
        code == 2 and "replay: mismatch" in out and "reason: verdict and numerical mismatch" in out
    )
    data = bytearray((world.parent / "block.step").read_bytes())
    data[0] ^= 1
    (world.parent / "block.step").write_bytes(bytes(data))
    factory = StubFactory()
    code, out, err = run(["replay", str(out_dir)], capsys, factory)
    assert code == 2 and out == "" and "STEP file block.step of part block changed" in err
    assert factory.made == 0


def test_report_refuses_a_changed_bundle_and_a_missing_directory(
    world: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out_dir = tmp_path / "b"
    run(["search", "--sidecar", str(world), "--budget", "30", "--output", str(out_dir)], capsys)
    data = bytearray((out_dir / "result.json").read_bytes())
    data[10] ^= 1
    (out_dir / "result.json").write_bytes(bytes(data))
    code, out, err = run(["report", str(out_dir)], capsys)
    assert code == 2 and out == "" and "invalid bundle" in err
    code, _, err = run(["report", str(tmp_path / "nowhere")], capsys)
    assert code == 2 and "invalid bundle" in err
    code, _, err = run(["replay", str(tmp_path / "nowhere")], capsys)
    assert code == 2 and "invalid bundle" in err


# --- families ---------------------------------------------------------------------------------


def test_a_planted_family_runs_the_chain_with_the_analytic_reference(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from pipeline_helpers import make_assembly

    monkeypatch.setattr(families, "build", lambda fid, params: make_assembly(assembly_id=fid))
    factory = StubFactory(use_reference=True)
    out_dir = tmp_path / "fam"
    code, out, _ = run(
        [
            "search",
            "--family",
            "lever-stop",
            "--planted",
            "--budget",
            "30",
            "--output",
            str(out_dir),
        ],
        capsys,
        factory,
    )
    assert code == 1 and "conclusion: failure_found" in out
    code, out, _ = run(["replay", str(out_dir)], capsys, factory)
    assert "replay: match" in out and code == 1
    code, out, _ = run(
        ["verify", "--family", "lever-stop", "--planted", "--q", "10", "--delta-mm", "0"],
        capsys,
        factory,
    )
    assert "reference_source: analytic" in out and "source: family lever-stop version 1" in out


def test_a_family_given_by_parameters_equals_the_planted_one(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from pipeline_helpers import make_assembly

    monkeypatch.setattr(families, "build", lambda fid, params: make_assembly(assembly_id=fid))
    planted = families.planted("lever-stop")
    flags = [f"--param={name}={value!r}" for name, value in planted.params.items()]
    pose = ["--q", "10", "--delta-mm", "0", "--json"]
    one = run(
        ["verify", "--family", "lever-stop", *flags, *pose], capsys, StubFactory(use_reference=True)
    )
    two = run(
        ["verify", "--family", "lever-stop", "--planted", *pose],
        capsys,
        StubFactory(use_reference=True),
    )
    assert one[0] == two[0] and json.loads(one[1]) == json.loads(two[1])


# --- routing and constraints ------------------------------------------------------------------


def test_the_arena_entry_point_routes_assembly_verify_and_usage_errors_exit_2(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert arena_cli.main(["assembly", "verify"]) == 2
    assert arena_cli.main(["assembly", "--help"]) == 0
    out = capsys.readouterr().out
    for name in ("validate", "inspect", "verify", "sweep", "search", "replay", "report"):
        assert name in out


def test_the_pipeline_modules_read_no_environment_and_import_no_model_or_network_client() -> None:
    forbidden = re.compile(
        r"\b(os\.environ|getenv|GROQ|strands|openai|anthropic|requests|httpx|urllib|socket|"
        r"http\.client|aiohttp|subprocess)\b"
    )
    for name in (
        "context", "results", "provenance", "pipeline", "bundle", "replay", "report", "commands",
    ):  # fmt: skip
        text = (SRC / f"{name}.py").read_text(encoding="utf-8")
        assert forbidden.search(text) is None, (name, forbidden.search(text))
        assert "\u2014" not in text and "\u2013" not in text


def test_the_default_budget_constant_is_the_one_the_command_uses() -> None:
    from tolerance_arena.assembly import pipeline

    assert pipeline.DEFAULT_BUDGET == 100 and verify.CHECKED_PAIR == ("pin", "obstacle")
