# SPDX-License-Identifier: EUPL-1.2
"""The deterministic, oracle-labelled box ensemble of the v4 rung (scripts/make_eval_ensemble.py).

Pure Python: the generator imports only the analytic oracle, so no kernel starts and nothing
touches the network. The committed ensemble file must be what the script writes for its seed.
"""

from __future__ import annotations

import importlib.util
import random
from pathlib import Path

import pytest

from tolerance_arena.agents.gateway import ParameterBox

ROOT = Path(__file__).resolve().parents[1]
ENSEMBLE = ROOT / "assets" / "evaluation" / "v4" / "ensemble.json"


def load_generator():
    spec = importlib.util.spec_from_file_location(
        "make_eval_ensemble", ROOT / "scripts" / "make_eval_ensemble.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


GEN = load_generator()


def test_one_seed_gives_one_ensemble_and_the_text_is_stable():
    first = GEN.render(GEN.generate(20261204))
    second = GEN.render(GEN.generate(20261204))
    assert first == second
    assert first.endswith("\n")
    assert GEN.render(GEN.generate(20261205)) != first
    # the seed drives the draws, not only the seed field of the file
    assert GEN.generate(20261205)["boxes"] != GEN.generate(20261204)["boxes"]
    assert GEN.generate(7)["boxes"] == GEN.generate(7)["boxes"]
    assert GEN.generate(7)["seed"] == 7


def test_the_default_is_twenty_positive_and_twenty_negative_boxes_in_acceptance_order():
    ensemble = GEN.generate(20261204)
    boxes = ensemble["boxes"]
    assert [entry["label"] for entry in boxes].count("positive") == 20
    assert [entry["label"] for entry in boxes].count("negative") == 20
    assert [entry["id"] for entry in boxes] == [f"e{index:02d}" for index in range(1, 41)]
    assert ensemble["seed"] == 20261204
    assert ensemble["requirement_mm"] == 1.5


def test_every_label_follows_the_oracle_floor_and_skips_the_ambiguity_band():
    for entry in GEN.generate(20261204)["boxes"]:
        floor = entry["oracle_min_gap_mm"]
        assert floor == GEN.box_gap_floor(entry["box"])
        if entry["label"] == "positive":
            assert floor < 1.5 - 1e-5
        else:
            assert floor > 1.5 + 1e-5
    assert GEN.label_for(1.5) is None
    assert GEN.label_for(1.5 - 1e-5) is None
    assert GEN.label_for(1.5 + 1e-5) is None
    assert GEN.label_for(1.5 - 2e-5) == "positive"
    assert GEN.label_for(1.5 + 2e-5) == "negative"


@pytest.mark.parametrize("seed", [20261204, 7, 99])
def test_the_exact_floor_is_never_beaten_by_a_dense_lattice(seed):
    for entry in GEN.generate(seed, positives=5, negatives=5)["boxes"]:
        a0, a1, o0, o1 = entry["box"]
        lattice = min(
            GEN.gap_mm(a0 + (a1 - a0) * i / 120, o0 + (o1 - o0) * j / 60)
            for i in range(121)
            for j in range(61)
        )
        assert entry["oracle_min_gap_mm"] <= lattice + 1e-12
        # The floor is attained on the box, so a lattice that holds that pose reaches it.
        assert GEN.gap_mm(min(a1, max(a0, 45.0)), o0) == entry["oracle_min_gap_mm"]


def test_boxes_are_clean_decimals_inside_the_fixture_and_accepted_by_the_gateway():
    rng = random.Random(1)
    for _ in range(500):
        a0, a1, o0, o1 = GEN.draw_box(rng)
        assert 0.0 <= a0 < a1 <= 90.0
        assert -1.2 <= o0 < o1 <= 1.2
        assert a1 - a0 >= 20.0 - 0.1 and o1 - o0 >= 0.5 - 0.01
        assert float(f"{a0:.1f}") == a0 and float(f"{a1:.1f}") == a1
        assert float(f"{o0:.2f}") == o0 and float(f"{o1:.2f}") == o1
        ParameterBox(angle_deg=(a0, a1), offset_mm=(o0, o1))


class FixedRandom(random.Random):
    """A generator whose draws are scripted, to reach the float overshoot a real seed may hit."""

    def __init__(self, values):
        super().__init__(0)
        self.values = list(values)

    def uniform(self, a, b):
        return self.values.pop(0)


def test_a_float_overshoot_is_clipped_to_the_range_end():
    box = GEN.draw_box(FixedRandom([10.0, 90.00000000000001, -1.2, 1.2000000000000002]))
    assert box == (10.0, 90.0, -1.2, 1.2)
    box = GEN.draw_box(FixedRandom([10.0, 95.0, -1.25, 1.25]))
    assert box == (10.0, 90.0, -1.2, 1.2)  # rounding alone would leave -1.25 and 1.25


def test_snap_rounds_then_clips():
    assert GEN.snap(1.2000000000000002, -1.2, 1.2, 2) == 1.2
    assert GEN.snap(1.23, -1.2, 1.2, 2) == 1.2
    assert GEN.snap(-1.23, -1.2, 1.2, 2) == -1.2
    assert GEN.snap(0.456, -1.2, 1.2, 2) == 0.46
    assert GEN.snap(89.96, 0.0, 90.0, 1) == 90.0


def test_snap_never_returns_negative_zero():
    for value in (-0.003, -0.0, -0.004999):
        snapped = GEN.snap(value, -1.2, 1.2, 2)
        assert snapped == 0.0
        assert str(snapped) == "0.0"


def test_no_box_end_of_the_committed_ensemble_is_negative_zero():
    for entry in GEN.generate(20261204)["boxes"]:
        assert all(str(value) != "-0.0" for value in entry["box"])


def test_the_oracle_gap_snaps_a_pose_a_hair_outside_the_range():
    assert GEN.gap_mm(90.00000000000001, 1.2000000000000002) == GEN.gap_mm(90.0, 1.2)
    assert GEN.gap_mm(45.0, -1.2) == pytest.approx(0.8)


def test_the_floor_of_the_full_box_is_the_planted_pose():
    assert GEN.box_gap_floor((0.0, 90.0, -1.2, 1.2)) == pytest.approx(0.8)
    assert GEN.box_gap_floor((0.0, 60.0, -1.2, 1.2)) == pytest.approx(0.8)
    # An angle range that excludes 45 degrees takes its floor at the end nearest 45.
    assert GEN.box_gap_floor((50.0, 80.0, -1.2, 0.0)) == GEN.gap_mm(50.0, -1.2)
    assert GEN.box_gap_floor((0.0, 30.0, -1.2, 0.0)) == GEN.gap_mm(30.0, -1.2)


def test_an_impossible_quota_stops_with_a_message(monkeypatch):
    monkeypatch.setattr(GEN, "MAX_DRAWS", 3)
    with pytest.raises(RuntimeError, match="3 draws"):
        GEN.generate(1)
    with pytest.raises(ValueError, match="at least one"):
        GEN.generate(1, positives=0)


def test_the_cli_writes_the_file_and_never_overwrites_it(tmp_path, capsys):
    out = tmp_path / "v4" / "ensemble.json"
    assert GEN.main(["--seed", "20261204", "--out", str(out)]) == 0
    assert out.read_text(encoding="utf-8") == GEN.render(GEN.generate(20261204))
    before = out.read_bytes()
    assert GEN.main(["--seed", "1", "--out", str(out)]) == 2
    assert out.read_bytes() == before
    assert "never overwritten" in capsys.readouterr().out


def test_load_refuses_a_box_that_no_longer_matches_the_oracle(tmp_path):
    out = tmp_path / "ensemble.json"
    assert (
        GEN.main(["--seed", "20261204", "--positives", "2", "--negatives", "2", "--out", str(out)])
        == 0
    )
    assert len(GEN.load(out)["boxes"]) == 4
    text = out.read_text(encoding="utf-8").replace('"positive"', '"negative"', 1)
    out.write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match="regenerate"):
        GEN.load(out)


def test_the_committed_ensemble_is_what_the_script_writes_for_its_seed():
    committed = ENSEMBLE.read_text(encoding="utf-8")
    assert committed == GEN.render(GEN.generate(20261204))
    ensemble = GEN.load(ENSEMBLE)
    assert ensemble["seed"] == 20261204
    assert len(ensemble["boxes"]) == 40


@pytest.mark.parametrize(
    "box",
    [
        (0.0, 20.0, 0.0, 1.0),
        (44.9, 45.1, -1.2, -1.1),
        (20.0, 70.0, -0.6, 0.5),
    ],
)
def test_violated_share_matches_independent_lattice(box):
    from tolerance_arena.oracle import reference_clearance_mm

    a0, a1, o0, o1 = box
    count = sum(
        reference_clearance_mm(
            a0 + (a1 - a0) * (i + 0.5) / 400,
            o0 + (o1 - o0) * (j + 0.5) / 400,
            46.0,
        )
        < 1.5 - 1e-5
        for i in range(400)
        for j in range(400)
    )
    share = GEN.violated_share(box)
    assert share == count / 160000
    if box[1] == 20.0:
        assert share == 0.0
    if box[0] == 44.9:
        assert share > 0.99


def test_needle_predicate_edges():
    assert GEN.is_needle((0.0, 90.0, -1.2, 1.2), 1.0, 0.02)
    assert not GEN.is_needle((0.0, 90.0, -1.2, 1.2), 1.0, 0.020001)
    assert not GEN.is_needle((45.0, 90.0, -1.2, 1.2), 1.0, 0.01)
    assert not GEN.is_needle((0.0, 45.0, -1.2, 1.2), 1.0, 0.01)
    assert GEN.is_needle((44.999, 45.001, -1.2, 1.2), 1.0, 0.01)
    assert not GEN.is_needle((0.0, 90.0, -1.2, 1.2), 1.5, 0.01)


def test_near_miss_predicate_edges():
    assert GEN.is_near_miss(1.5 + 0.15)
    assert not GEN.is_near_miss(1.5 + 0.150001)
    assert not GEN.is_near_miss(1.5 + 1e-5)
    assert GEN.is_near_miss(1.5 + 2e-5)


def test_needle_generation_seed_and_overwrite(tmp_path, capsys):
    first = tmp_path / "first.json"
    second = tmp_path / "second.json"
    other = tmp_path / "other.json"
    for path, seed in [(first, "12"), (second, "12"), (other, "13")]:
        assert GEN.main(["--kind", "needle", "--seed", seed, "--out", str(path)]) == 0
    assert first.read_bytes() == second.read_bytes()
    assert first.read_bytes() != other.read_bytes()
    ensemble = GEN.load(first)
    assert sum(e["kind"] == "needle" for e in ensemble["boxes"]) == 20
    assert sum(e["kind"] == "near_miss" for e in ensemble["boxes"]) == 20
    before = first.read_bytes()
    assert GEN.main(["--kind", "needle", "--out", str(first)]) == 2
    assert first.read_bytes() == before
    assert "never overwritten" in capsys.readouterr().out


@pytest.mark.parametrize(
    "field,value", [("label", "negative"), ("kind", "near_miss"), ("oracle_min_gap_mm", 3.0)]
)
def test_load_rejects_corrupt_needle_entry(tmp_path, field, value):
    import json

    entry = {
        "id": "e01",
        "label": "positive",
        "kind": "needle",
        "box": [0.0, 90.0, -0.51, 1.0],
        "oracle_min_gap_mm": GEN.box_gap_floor([0.0, 90.0, -0.51, 1.0]),
    }
    entry[field] = value
    path = tmp_path / "ensemble.json"
    path.write_text(json.dumps({"boxes": [entry]}), encoding="utf-8")
    with pytest.raises(ValueError, match="regenerate"):
        GEN.load(path)


def test_committed_needle_ensemble_matches_generator(tmp_path):
    out = tmp_path / "needle.json"
    assert GEN.main(["--kind", "needle", "--seed", "20261206", "--out", str(out)]) == 0
    assert out.read_bytes() == (ROOT / "assets/evaluation/v5/needle-ensemble.json").read_bytes()
    entries = GEN.load(out)["boxes"]
    assert sum(entry["kind"] == "needle" for entry in entries) == 20
    assert sum(entry["kind"] == "near_miss" for entry in entries) == 20


def test_needle_mutant_scope_does_not_require_git_repository():
    spec = importlib.util.spec_from_file_location(
        "mutation_check", ROOT / "scripts/mutation_check.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    import sys

    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    assert not module.requires_git_repository(("tests/test_eval_ensemble.py",))
    assert module.requires_git_repository(("tests/test_repo_contract.py",))


def test_load_rejects_missing_kind_in_needle_file(tmp_path):
    import json

    entry = {"id": "e01", "label": "positive", "box": [0.0, 90.0, -0.51, 1.0]}
    entry["oracle_min_gap_mm"] = GEN.box_gap_floor(entry["box"])
    path = tmp_path / "ensemble.json"
    path.write_text(json.dumps({"violated_share_lattice": "400 by 400", "boxes": [entry]}))
    with pytest.raises(ValueError, match="regenerate"):
        GEN.load(path)


def test_committed_v5_ensemble_matches_generator(tmp_path):
    out = tmp_path / "ensemble.json"
    assert GEN.main(["--seed", "20261205", "--out", str(out)]) == 0
    assert out.read_bytes() == (ROOT / "assets/evaluation/v5/ensemble.json").read_bytes()
    entries = GEN.load(out)["boxes"]
    assert sum(entry["label"] == "positive" for entry in entries) == 20
    assert sum(entry["label"] == "negative" for entry in entries) == 20
