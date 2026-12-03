# SPDX-License-Identifier: EUPL-1.2
"""Equal-budget baselines with no model, for the v4 evaluation rung.

They mirror ``runs/explore/baselines.py`` of 2026-12-03 and give the analyst's registered
comparison: on each box, with the analyst's evaluation budget of 24 poses,

- a grid of ``rows`` angles by ``cols`` offsets, ``rows * cols <= 24``, whose aspect ratio is the
  closest to the box's (ties go to the smaller measured gap);
- the scripted three-round procedure: the four corners and four edge midpoints, then two rings of
  eight poses around the smallest gap so far, the step halving after each ring (the analyst prompt
  asks the model for the same three calls);
- 24 uniform random poses, repeated for 300 seeds (0 to 299).

A baseline hit is a smallest measured gap that the verifier would call ``violated``: below the
1.5 mm requirement by more than the 1e-5 mm ambiguity band. Every pose is measured by the analytic
oracle through ``make_eval_ensemble.gap_mm``, which the kernel matches to 1e-14 mm. The script
imports no CAD kernel and no model and makes no network call.

    .venv/bin/python scripts/eval_baselines.py --ensemble assets/evaluation/v4/ensemble.json
"""

from __future__ import annotations

import argparse
import importlib.util
import itertools
import json
import math
import random
import sys
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

EVALUATION_BUDGET = 24
RANDOM_SEEDS = 300
SCRIPTS = Path(__file__).resolve().parent


def _sibling(name: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


GEN = _sibling("make_eval_ensemble")
EVAL = _sibling("analyst_eval")
Point = tuple[float, float]


def is_hit(gap_mm: float) -> bool:
    """True for a gap the verifier calls ``violated``."""
    return bool(gap_mm < GEN.REQUIREMENT_MM - GEN.AMBIGUITY_BAND_MM)


def _clip(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def aspect_matched_grid(box: Sequence[float], budget: int = EVALUATION_BUDGET) -> dict[str, Any]:
    """The grid of at most ``budget`` poses whose rows-to-columns ratio best matches the box."""
    a0, a1, o0, o1 = box
    best: tuple[float, float, int, int, list[Point]] | None = None
    for rows in range(2, budget // 2 + 1):
        cols = budget // rows
        if cols < 2:
            continue
        points = [
            (a0 + (a1 - a0) * i / (rows - 1), o0 + (o1 - o0) * j / (cols - 1))
            for i in range(rows)
            for j in range(cols)
        ]
        error = abs(math.log((a1 - a0 + 1e-9) / (o1 - o0 + 1e-9)) - math.log(rows / cols))
        gap = min(GEN.gap_mm(*point) for point in points)
        if best is None or (error, gap) < best[:2]:
            best = (error, gap, rows, cols, points)
    assert best is not None
    _, gap, rows, cols, points = best
    return {
        "rows": rows,
        "cols": cols,
        "evaluations": len(points),
        "points": points,
        "min_gap_mm": gap,
        "hit": is_hit(gap),
    }


def scripted_procedure(box: Sequence[float]) -> dict[str, Any]:
    """Corners and edge midpoints, then two rings of eight around the smallest gap so far."""
    a0, a1, o0, o1 = box
    am, om = (a0 + a1) / 2, (o0 + o1) / 2
    first = [(a0, o0), (a0, o1), (a1, o0), (a1, o1), (a0, om), (a1, om), (am, o0), (am, o1)]
    seen: dict[Point, float] = {point: GEN.gap_mm(*point) for point in first}
    da, do = (a1 - a0) / 4, (o1 - o0) / 4
    for _ in range(2):
        ca, co = min(seen, key=lambda point: seen[point])
        ring = [
            (_clip(ca + sa * da, a0, a1), _clip(co + so * do, o0, o1))
            for sa, so in itertools.product((-1, 0, 1), repeat=2)
            if (sa, so) != (0, 0)
        ]
        for point in ring:
            if point not in seen:
                seen[point] = GEN.gap_mm(*point)
        da, do = da / 2, do / 2
    gap = min(seen.values())
    return {
        "evaluations": len(seen),
        "points": list(seen),
        "min_gap_mm": gap,
        "hit": is_hit(gap),
    }


def random_min_gap(box: Sequence[float], evaluations: int, seed: int) -> float:
    """The smallest gap of ``evaluations`` uniform poses drawn from ``random.Random(seed)``."""
    a0, a1, o0, o1 = box
    rng = random.Random(seed)
    return min(GEN.gap_mm(rng.uniform(a0, a1), rng.uniform(o0, o1)) for _ in range(evaluations))


def random_draws(
    box: Sequence[float],
    evaluations: int = EVALUATION_BUDGET,
    seeds: Iterable[int] = range(RANDOM_SEEDS),
) -> dict[str, Any]:
    """Uniform random sampling over ``seeds``: how many seeds found a violated pose."""
    hits = [is_hit(random_min_gap(box, evaluations, seed)) for seed in seeds]
    return {
        "k": sum(hits),
        "n": len(hits),
        "evaluations_per_seed": evaluations,
    }


def evaluate_box(box: Sequence[float]) -> dict[str, Any]:
    """All three baselines on one box."""
    return {
        "box": list(box),
        "grid": aspect_matched_grid(box),
        "procedure": scripted_procedure(box),
        "random": random_draws(box),
    }


def _rate(entry: Mapping[str, Any]) -> float:
    return float(entry["k"]) / float(entry["n"]) if entry["n"] else 0.0


def _pool(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Counts over the rows of one label. The best baseline is the highest hit rate."""
    pooled: dict[str, Any] = {"boxes": len(rows)}
    pooled["grid"] = {"k": sum(1 for r in rows if r["grid"]["hit"]), "n": len(rows)}
    pooled["procedure"] = {"k": sum(1 for r in rows if r["procedure"]["hit"]), "n": len(rows)}
    pooled["random"] = {
        "k": sum(r["random"]["k"] for r in rows),
        "n": sum(r["random"]["n"] for r in rows),
    }
    pooled["best"] = max(_rate(pooled[name]) for name in ("grid", "procedure", "random"))
    return pooled


def evaluate_ensemble(ensemble: Mapping[str, Any]) -> dict[str, Any]:
    """Per-box rows in ensemble order, pooled over the positive boxes and over the negative ones."""
    rows = []
    for entry in ensemble["boxes"]:
        row = evaluate_box(entry["box"])
        rows.append(
            {
                "id": entry["id"],
                "label": entry["label"],
                "oracle_min_gap_mm": entry["oracle_min_gap_mm"],
                **{key: value for key, value in row.items() if key != "box"},
                "box": row["box"],
            }
        )
    return {
        "boxes": rows,
        "positives": _pool([r for r in rows if r["label"] == "positive"]),
        "negatives": _pool([r for r in rows if r["label"] == "negative"]),
    }


def _line(name: str, entry: Mapping[str, Any], unit: str) -> str:
    low, high = EVAL.wilson_95(entry["k"], entry["n"])
    return (
        f"{name}: {entry['k']} of {entry['n']} {unit} found a violated pose "
        f"(Wilson 95% [{low:.3f}, {high:.3f}])"
    )


def format_lines(title: str, pooled: Mapping[str, Any]) -> list[str]:
    """The printed baseline block for one set of boxes."""
    return [
        f"baselines on {title}: {pooled['boxes']} boxes, at most {EVALUATION_BUDGET} poses each",
        _line("grid baseline", pooled["grid"], "boxes"),
        _line("scripted procedure baseline", pooled["procedure"], "boxes"),
        _line("random baseline", pooled["random"], "seeds"),
        f"best baseline hit rate: {pooled['best']:.3f}",
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--ensemble", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        result = evaluate_ensemble(GEN.load(args.ensemble))
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        print(f"!! cannot read the ensemble: {type(exc).__name__}: {exc}")
        return 2
    for title, key in (("cell C positives", "positives"), ("cell C negatives", "negatives")):
        print("\n".join(format_lines(title, result[key])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
