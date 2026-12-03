# SPDX-License-Identifier: EUPL-1.2
"""The issue 26 scrub latency script: one query at a time and an honest percentile."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "scrub_latency.py"


def load_module():
    spec = importlib.util.spec_from_file_location("scrub_latency", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_percentiles_use_the_nearest_rank():
    module = load_module()
    values = [float(value) for value in range(1, 101)]
    assert module.percentile(values, 0.50) == 50.0
    assert module.percentile(values, 0.95) == 95.0
    assert module.percentile(values, 1.0) == 100.0
    assert module.percentile([1.0, 2.0, 3.0], 0.95) == 3.0
    with pytest.raises(ValueError):
        module.percentile([], 0.5)


def test_200_updates_keep_one_query_in_flight_and_alternate_the_pose():
    module = load_module()
    active = 0
    maximum = 0
    calls: list[tuple[float, float]] = []

    def request(angle: float, offset: float) -> float:
        nonlocal active, maximum
        active += 1
        maximum = max(maximum, active)
        calls.append((angle, offset))
        active -= 1
        return 1.0

    samples = module.run_updates(request, ((45.0, 0.0), (45.0, -1.2)), 200)
    assert len(samples) == 200
    assert maximum == 1
    assert calls[0] == (45.0, 0.0)
    assert calls[1] == (45.0, -1.2)
    assert calls[-1] == (45.0, -1.2)


def test_a_reentrant_query_is_refused():
    module = load_module()
    guard = module.OneInFlight()
    with pytest.raises(RuntimeError, match="already in flight"):
        guard.run(lambda: guard.run(lambda: 1.0))


def test_the_report_is_a_nearest_rank_summary_of_the_sample():
    module = load_module()
    samples = [float(value) for value in range(1, 201)]
    report = module.build_report(
        samples,
        requests=200,
        client="one loopback HTTP/1.1 connection",
        poses=((45.0, 0.0), (45.0, -1.2)),
        warm_up_ms=12.5,
    )
    assert report["requests"] == 200
    assert report["p50_ms"] == 100.0
    assert report["p95_ms"] == 190.0
    assert report["max_ms"] == 200.0
    assert report["min_ms"] == 1.0
    assert report["mean_ms"] == 100.5
    assert report["one_in_flight"] is True


def test_a_result_for_another_pose_or_without_a_gap_is_refused():
    module = load_module()
    result = {
        "result": {
            "scenario": {"angle_deg": 45.0, "offset_mm": -1.2},
            "query": {"minimum_distance_mm": 0.8},
        }
    }
    payload = json.dumps(result).encode()
    module.parse_result(payload, 45.0, -1.2)
    with pytest.raises(RuntimeError, match="another pose"):
        module.parse_result(payload, 45.0, 0.0)
    result["result"]["query"]["minimum_distance_mm"] = None
    with pytest.raises(RuntimeError, match="no measured distance"):
        module.parse_result(json.dumps(result).encode(), 45.0, -1.2)


def test_fewer_than_200_updates_is_refused():
    module = load_module()
    with pytest.raises(ValueError, match="at least 200"):
        module.run_updates(lambda angle, offset: 1.0, ((45.0, 0.0),), 199)
