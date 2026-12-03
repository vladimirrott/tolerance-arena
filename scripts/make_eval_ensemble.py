# SPDX-License-Identifier: EUPL-1.2
"""Generate the oracle-labelled box ensemble of the v4 evaluation rung, deterministically.

The registration is "Amendment 2026-12-03: rung v4" in ``docs/analyst-evaluation-protocol.md``.
One seed gives one ensemble: ``random.Random(seed)`` draws boxes, the analytic oracle labels each
one, and the first ``positives`` positive boxes and the first ``negatives`` negative boxes are kept
in the order they were accepted. The script imports only ``math``, ``json`` and the oracle, so it
needs no CAD kernel and no model, and it makes no network call.

    .venv/bin/python scripts/make_eval_ensemble.py --seed 20261204 \
        --out assets/evaluation/v4/ensemble.json

A box is ``(angle low, angle high, offset low, offset high)``. Angles keep one decimal, offsets keep
two, and every value is clipped into the fixture range after rounding, so a float overshoot such as
1.2000000000000002 cannot reach a record or a request.

The label is exact, not sampled. The pin centre orbits at 40 mm and the obstacle centre sits at
polar radius ``46 + offset`` and 45 degrees. For a fixed angle the centre distance squared is
``40^2 + r^2 - 80 r cos(q - 45 deg)`` with ``r >= 44.8``, which grows with ``r`` because
``2 r - 80 cos(q - 45 deg) > 0``. For a fixed offset it falls as ``|q - 45 deg|`` falls, and
``|q - 45 deg| <= 45 deg`` inside the fixture. The smallest gap of a box therefore sits at the
angle of the box that is nearest 45 degrees and at the box's lowest offset, and
``test_the_exact_floor_is_never_beaten_by_a_dense_lattice`` checks that claim against a lattice.

A box is positive when its smallest gap is below the 1.5 mm requirement by more than the 1e-5 mm
ambiguity band (the verifier calls such a pose ``violated``) and negative when it is above the
requirement by more than the band. A box inside the band has no verdict that can be hit or missed,
so the generator skips it.
"""

from __future__ import annotations

import argparse
import json
import math
import random
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from tolerance_arena.oracle import (
    ANGLE_RANGE_DEG,
    OBSTACLE_ANGLE_RAD,
    OFFSET_RANGE_MM,
    reference_clearance_mm,
)

SEED = 20261204
POSITIVES = 20
NEGATIVES = 20
RADIUS_MM = 46.0
REQUIREMENT_MM = 1.5
AMBIGUITY_BAND_MM = 1e-5
MAX_DRAWS = 100_000
OBSTACLE_ANGLE_DEG = math.degrees(OBSTACLE_ANGLE_RAD)
Box = tuple[float, float, float, float]


def snap(value: float, low: float, high: float, digits: int) -> float:
    """Round to ``digits`` decimals, then clip into ``[low, high]``. Negative zero becomes zero.

    A box end written as ``-0.0`` would reach the first message with a minus sign in front of
    nothing, the very sign the provider is known to drop.
    """
    return min(high, max(low, round(value, digits))) + 0.0


def gap_mm(angle_deg: float, offset_mm: float) -> float:
    """The oracle gap at a pose, with the pose snapped into the fixture ranges first.

    The snap absorbs a float step that lands a hair outside a range (for example 90.00000000000001)
    and leaves every in-range pose unchanged to nine decimals.
    """
    angle = snap(angle_deg, ANGLE_RANGE_DEG[0], ANGLE_RANGE_DEG[1], 9)
    offset = snap(offset_mm, OFFSET_RANGE_MM[0], OFFSET_RANGE_MM[1], 9)
    return reference_clearance_mm(angle, offset, RADIUS_MM)


def box_gap_floor(box: Sequence[float]) -> float:
    """The exact smallest oracle gap over the closed box (see the module docstring)."""
    angle_low, angle_high, offset_low, _ = box
    nearest = min(angle_high, max(angle_low, OBSTACLE_ANGLE_DEG))
    return gap_mm(nearest, offset_low)


def violated_share(box: Sequence[float]) -> float:
    """Fraction of the 400 by 400 cell-centre lattice below the violation threshold."""
    a0, a1, o0, o1 = box
    count = sum(
        reference_clearance_mm(
            a0 + (a1 - a0) * (i + 0.5) / 400,
            o0 + (o1 - o0) * (j + 0.5) / 400,
            RADIUS_MM,
        )
        < REQUIREMENT_MM - AMBIGUITY_BAND_MM
        for i in range(400)
        for j in range(400)
    )
    return count / 160000


def label_for(floor_mm: float) -> str | None:
    """``positive``, ``negative`` or ``None`` for a box inside the ambiguity band."""
    if floor_mm < REQUIREMENT_MM - AMBIGUITY_BAND_MM:
        return "positive"
    if floor_mm > REQUIREMENT_MM + AMBIGUITY_BAND_MM:
        return "negative"
    return None


def is_needle(box: Sequence[float], floor_mm: float, share: float) -> bool:
    """Check the positive floor, interior angle and lattice share of a needle box."""
    return (
        label_for(floor_mm) == "positive" and box[0] < OBSTACLE_ANGLE_DEG < box[1] and share <= 0.02
    )


def is_near_miss(floor_mm: float) -> bool:
    """Check the negative floor and upper gap limit of a near-miss box."""
    return label_for(floor_mm) == "negative" and floor_mm <= REQUIREMENT_MM + 0.15


def draw_box(rng: random.Random) -> Box:
    """One box: at least 20 degrees and 0.5 mm wide, rounded and clipped into the fixture."""
    angle_low = rng.uniform(0, 70)
    angle_high = rng.uniform(angle_low + 20, 90)
    offset_low = rng.uniform(-1.2, 0.4)
    offset_high = rng.uniform(offset_low + 0.5, 1.2)
    return (
        snap(angle_low, *ANGLE_RANGE_DEG, 1),
        snap(angle_high, *ANGLE_RANGE_DEG, 1),
        snap(offset_low, *OFFSET_RANGE_MM, 2),
        snap(offset_high, *OFFSET_RANGE_MM, 2),
    )


def generate(
    seed: int = SEED, positives: int = POSITIVES, negatives: int = NEGATIVES
) -> dict[str, Any]:
    """The ensemble for ``seed``: the first ``positives`` and ``negatives`` boxes of each label."""
    if positives < 1 or negatives < 1:
        raise ValueError("an ensemble needs at least one positive and one negative box")
    rng = random.Random(seed)
    wanted = {"positive": positives, "negative": negatives}
    got = {"positive": 0, "negative": 0}
    boxes: list[dict[str, Any]] = []
    for _ in range(MAX_DRAWS):
        if got == wanted:
            break
        box = draw_box(rng)
        if not (box[0] < box[1] and box[2] < box[3]):
            continue
        floor = box_gap_floor(box)
        label = label_for(floor)
        if label is None or got[label] >= wanted[label]:
            continue
        got[label] += 1
        boxes.append(
            {
                "id": f"e{len(boxes) + 1:02d}",
                "label": label,
                "box": list(box),
                "oracle_min_gap_mm": floor,
            }
        )
    if got != wanted:
        raise RuntimeError(f"{MAX_DRAWS} draws gave {got}, wanted {wanted}")
    return {
        "seed": seed,
        "requirement_mm": REQUIREMENT_MM,
        "ambiguity_band_mm": AMBIGUITY_BAND_MM,
        "radius_mm": RADIUS_MM,
        "positives": positives,
        "negatives": negatives,
        "generator": "scripts/make_eval_ensemble.py",
        "boxes": boxes,
    }


def generate_needle(seed: int, positives: int, negatives: int) -> dict[str, Any]:
    """Draw narrow positive and near-miss boxes using the analytic oracle."""
    if positives < 1 or negatives < 1:
        raise ValueError("an ensemble needs at least one positive and one negative box")
    rng = random.Random(seed)
    boxes: list[dict[str, Any]] = []
    for kind, count in (("needle", positives), ("near_miss", negatives)):
        for _ in range(count):
            for _ in range(MAX_DRAWS):
                low = rng.uniform(-0.60, -0.51) if kind == "needle" else rng.uniform(-0.49, -0.35)
                box = (
                    snap(rng.uniform(0, 25), *ANGLE_RANGE_DEG, 1),
                    snap(rng.uniform(65, 90), *ANGLE_RANGE_DEG, 1),
                    snap(low, *OFFSET_RANGE_MM, 3),
                    snap(rng.uniform(0.5, 1.2), *OFFSET_RANGE_MM, 2),
                )
                floor = box_gap_floor(box)
                if kind == "needle":
                    valid = is_needle(box, floor, violated_share(box))
                else:
                    valid = is_near_miss(floor)
                if valid:
                    boxes.append(
                        {
                            "id": f"e{len(boxes) + 1:02d}",
                            "label": label_for(floor),
                            "kind": kind,
                            "box": list(box),
                            "oracle_min_gap_mm": floor,
                        }
                    )
                    break
            else:
                raise RuntimeError(f"{MAX_DRAWS} draws could not produce {kind}")
    return {
        "seed": seed,
        "requirement_mm": REQUIREMENT_MM,
        "ambiguity_band_mm": AMBIGUITY_BAND_MM,
        "radius_mm": RADIUS_MM,
        "positives": positives,
        "negatives": negatives,
        "generator": "scripts/make_eval_ensemble.py",
        "violated_share_lattice": (
            "400 by 400 cell centres; gap < requirement_mm - ambiguity_band_mm"
        ),
        "boxes": boxes,
    }


def render(ensemble: dict[str, Any]) -> str:
    """The file's exact text: sorted keys, one box per object, a final newline."""
    return json.dumps(ensemble, indent=1, allow_nan=False) + "\n"


def load(path: Path) -> dict[str, Any]:
    """Read an ensemble file and check its labels against the oracle again."""
    ensemble = json.loads(Path(path).read_text(encoding="utf-8"))
    for entry in ensemble["boxes"]:
        floor = box_gap_floor(entry["box"])
        label = label_for(floor)
        kind = (
            entry.get("kind") if "violated_share_lattice" in ensemble else entry.get("kind", label)
        )
        kind_valid = (
            (kind in ("positive", "negative") and kind == label)
            or (kind == "needle" and is_needle(entry["box"], floor, violated_share(entry["box"])))
            or (kind == "near_miss" and is_near_miss(floor))
        )
        if label != entry["label"] or floor != entry["oracle_min_gap_mm"] or not kind_valid:
            raise ValueError(f"box {entry['id']} no longer matches the oracle: regenerate it")
    return dict(ensemble)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--positives", type=int, default=POSITIVES)
    parser.add_argument("--negatives", type=int, default=NEGATIVES)
    parser.add_argument("--kind", choices=["needle"], default=None)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.out.exists():
        print(f"!! {args.out} exists: the registered ensemble is never overwritten")
        return 2
    try:
        ensemble = (
            generate_needle(args.seed, args.positives, args.negatives)
            if args.kind == "needle"
            else generate(args.seed, args.positives, args.negatives)
        )
        text = render(ensemble)
    except (ValueError, RuntimeError) as exc:
        print(f"!! {exc}")
        return 2
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(text, encoding="utf-8")
    print(
        f"wrote {args.out}: seed {args.seed}, {args.positives} positive, {args.negatives} negative"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
