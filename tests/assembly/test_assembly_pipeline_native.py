# SPDX-License-Identifier: EUPL-1.2
"""The chain on the real kernel: three families and two STEP sidecars (AP-05 to AP-10).

For each family the sweep on the four-point grid reads the requirement as met, the search finds the
planted violation within the default budget, and the stored bundle replays offline. The same chain
runs on the two STEP sample mechanisms of ``assets/step-samples``, written as sidecar assemblies.
A changed STEP file, a changed sidecar and a changed family version refuse the replay with the
reason. Replay also runs in a fresh process that imports no agent runtime.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tolerance_arena import cli as arena_cli
from tolerance_arena.assembly import cli as acli
from tolerance_arena.assembly import families, sidecar
from tolerance_arena.assembly import types as t

pytestmark = pytest.mark.native

ROOT = Path(__file__).resolve().parents[2]
SAMPLES = ROOT / "assets" / "step-samples"
FAMILY_IDS = ("hinged-flap-post", "sliding-block-post", "lever-stop")
STEP_SAMPLES = ("latch-hook", "drawer-carriage")


def run(argv: list[str], capsys: pytest.CaptureFixture[str]) -> tuple[int, str, str]:
    code = acli.main(argv)
    out, err = capsys.readouterr()
    return code, out, err


def numbers(values: tuple[float, ...]) -> str:
    return ",".join(repr(float(v)) for v in values)


# --- the families -----------------------------------------------------------------------------


@pytest.mark.parametrize("family_id", FAMILY_IDS)
def test_a_family_sweeps_clean_on_the_four_point_grid_and_the_search_finds_the_planted_violation(
    family_id: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    planted = families.planted(family_id)
    code, out, _ = run(
        [
            "sweep", "--family", family_id, "--planted",
            "--q-values", numbers(planted.grid_q),
            f"--delta-values={planted.adverse_delta_mm!r}",
        ],
        capsys,
    )  # fmt: skip
    assert code == 0, out
    assert "campaign_conclusion: no_failure_found" in out
    assert "satisfied: 4" in out and "violated: 0" in out and "points_evaluated: 4" in out

    bundle_dir = tmp_path / "bundle"
    code, out, err = run(
        ["search", "--family", family_id, "--planted", "--output", str(bundle_dir), "--json"],
        capsys,
    )
    assert code == 1, (out, err)
    document = json.loads(out)
    assert document["conclusion"] == "failure_found" and document["budget"] == 100
    assert document["credits_spent"] <= 100 and document["native_queries"] <= 100
    finding = document["findings"][0]
    assert finding["verdict"] == "violated" and finding["distance_mm"] < planted.minimum_mm
    reference = families.reference_distance(
        family_id, planted.params, finding["q"], finding["delta_mm"]
    )
    assert abs(reference - finding["distance_mm"]) < 1e-5

    code, out, _ = run(["replay", str(bundle_dir)], capsys)
    assert code == 1 and "replay: match" in out and "reference_source: analytic" in out
    assert "numerical_match: true" in out
    code, out, _ = run(["report", str(bundle_dir)], capsys)
    assert code == 0 and "reference source: analytic" in out
    assert f"family id: {family_id}" in out


def test_a_changed_family_version_refuses_a_stored_family_bundle(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    bundle_dir = tmp_path / "bundle"
    code, _, _ = run(
        [
            "search",
            "--family",
            "lever-stop",
            "--planted",
            "--budget",
            "20",
            "--output",
            str(bundle_dir),
        ],
        capsys,
    )
    assert code == 1
    real = families.family("lever-stop")
    monkeypatch.setattr(families, "family", lambda fid: dataclasses.replace(real, version="2"))
    code, out, err = run(["replay", str(bundle_dir)], capsys)
    assert code == 2 and out == ""
    assert "family lever-stop version changed: recorded 1, current 2" in err


# --- the STEP samples as sidecar assemblies ---------------------------------------------------


def write_sample_sidecar(name: str, folder: Path) -> tuple[Path, dict[str, object]]:
    """A sidecar over the committed STEP sample, with the joint and deviation of its truth file."""
    truth = json.loads((SAMPLES / f"{name}.truth.json").read_text(encoding="utf-8"))
    folder.mkdir(parents=True, exist_ok=True)
    step = folder / truth["step_file"]
    shutil.copyfile(SAMPLES / truth["step_file"], step)
    digest = hashlib.sha256(step.read_bytes()).hexdigest()
    joint, deviation, requirement = truth["joint"], truth["deviation"], truth["requirement"]
    document = sidecar.Sidecar(
        parts=tuple(
            sidecar.PartRef(part["id"], step.name, digest, part["step_index"])
            for part in truth["parts"]
        ),
        joint=t.JointSpec(
            id=joint["id"],
            kind=joint["kind"],
            fixed_part=joint["fixed_part"],
            moving_part=joint["moving_part"],
            axis=tuple(joint["axis"]),
            origin_mm=tuple(joint["origin_mm"]),
            range=tuple(joint["range"]),
        ),
        deviation=t.DeviationSpec(
            id=deviation["id"],
            part=deviation["part"],
            direction=tuple(deviation["direction"]),
            range_mm=tuple(deviation["range_mm"]),
        ),
        requirement=t.RequirementSpec(
            id=requirement["id"],
            type=requirement["type"],
            parts=tuple(requirement["parts"]),
            minimum_mm=requirement["minimum_mm"],
        ),
    )
    path = folder / f"{name}.assembly.yaml"
    path.write_text(document.to_text(), encoding="utf-8")
    return path, truth


@pytest.mark.parametrize("sample", STEP_SAMPLES)
def test_a_step_sidecar_runs_the_chain_and_a_changed_file_refuses_the_replay(
    sample: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path, truth = write_sample_sidecar(sample, tmp_path / "world")
    planted = truth["planted"]
    low, high = truth["joint"]["range"]
    step = (high - low) / 3.0
    grid = (low, low + step, low + 2 * step, high)

    code, out, err = run(["validate", str(path)], capsys)
    assert code == 0, err

    code, out, _ = run(
        ["sweep", "--sidecar", str(path), "--q-values", numbers(grid),
         f"--delta-values={planted['delta_mm']!r}"],
        capsys,
    )  # fmt: skip
    assert code == 0, out
    assert "campaign_conclusion: no_failure_found" in out and "satisfied: 4" in out
    assert "reference_source" not in out  # the sweep text lists points, the source is in verify

    code, out, _ = run(
        ["verify", "--sidecar", str(path), "--q", repr(float(planted["joint_value"])),
         f"--delta-mm={planted['delta_mm']!r}"],
        capsys,
    )  # fmt: skip
    assert code == 1 and "verdict: violated" in out and "reference_source: remeasure" in out
    gap = float(next(x for x in out.splitlines() if x.startswith("native_gap_mm:")).split()[1])
    assert abs(gap - planted["gap_mm"]) < 0.02  # the sampled truth of issue 56

    bundle_dir = tmp_path / "bundle"
    code, out, err = run(
        ["search", "--sidecar", str(path), "--output", str(bundle_dir)],
        capsys,
    )
    assert code == 1, (out, err)
    assert "conclusion: failure_found" in out and "budget: 100" in out

    code, out, _ = run(["replay", str(bundle_dir)], capsys)
    assert code == 1 and "replay: match" in out and "reference_source: remeasure" in out
    code, out, _ = run(["report", str(bundle_dir)], capsys)
    assert code == 0 and "independent second measurement" in out

    # one changed byte of the STEP file, then of the sidecar: refused with the reason
    step_file = path.parent / truth["step_file"]
    original = step_file.read_bytes()
    changed = bytearray(original)
    changed[len(changed) // 2] ^= 0x01
    step_file.write_bytes(bytes(changed))
    code, out, err = run(["replay", str(bundle_dir)], capsys)
    assert code == 2 and out == "" and f"STEP file {truth['step_file']}" in err and "changed" in err
    step_file.write_bytes(original)
    assert run(["replay", str(bundle_dir)], capsys)[0] == 1
    sidecar_bytes = path.read_bytes()
    path.write_bytes(sidecar_bytes + b"\n# edited\n")
    code, out, err = run(["replay", str(bundle_dir)], capsys)
    assert code == 2 and f"sidecar {path.name} changed" in err
    path.write_bytes(sidecar_bytes)


def test_replay_in_a_fresh_process_matches_offline_and_imports_no_agent_runtime(
    tmp_path: Path,
) -> None:
    path, truth = write_sample_sidecar("drawer-carriage", tmp_path / "world")
    bundle_dir = tmp_path / "bundle"
    first = acli.main(
        ["search", "--sidecar", str(path), "--budget", "40", "--output", str(bundle_dir)],
    )
    assert first == 1
    program = (
        "import sys\n"
        "from tolerance_arena import cli\n"
        f"code = cli.main(['assembly', 'replay', {str(bundle_dir)!r}])\n"
        "banned = [m for m in ('strands', 'groq', 'openai', 'anthropic', 'httpx2') "
        "if m in sys.modules]\n"
        "print('agent_runtime:', banned or 'not imported')\n"
        "raise SystemExit(code)\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", program], capture_output=True, text=True, timeout=600, check=False
    )
    assert done.returncode == 1, done.stderr
    assert "replay: match" in done.stdout and "agent_runtime: not imported" in done.stdout


def test_the_pin_commands_still_print_the_same_after_assembly_checks_ran_in_the_process(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from test_pin_output_golden import COMMANDS, GOLDEN, capture

    capsys.readouterr()
    path, _ = write_sample_sidecar("drawer-carriage", tmp_path / "world")
    assert run(["validate", str(path)], capsys)[0] == 0
    assert arena_cli.main(["assembly", "validate", str(path)]) == 0
    capsys.readouterr()
    stored = json.loads(GOLDEN.read_text(encoding="utf-8"))
    now = (
        capture(tmp_path / "pin", capsys, monkeypatch) if (tmp_path / "pin").mkdir() is None else {}
    )
    assert [name for name, _ in COMMANDS] == list(now) == list(stored)
    assert all(now[n]["stdout"] == stored[n]["stdout"] for n in stored)
