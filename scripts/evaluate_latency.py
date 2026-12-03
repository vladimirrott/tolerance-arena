#!/usr/bin/env python3
# SPDX-License-Identifier: EUPL-1.2
"""Measure POST /api/v1/evaluate over real loopback HTTP (issue 11).

One client sends at least 200 sequential requests, alternating the nominal pose (45 deg, 0 mm)
and the near-failure pose (45 deg, -1.2 mm). One warm-up request starts the CAD worker and is not
counted. The report gives p50, p95 and max in milliseconds, using nearest-rank percentiles.

    .venv/bin/python scripts/evaluate_latency.py --requests 200 --output runs/evaluate-latency.json
"""

from __future__ import annotations

import argparse
import http.client
import json
import math
import threading
import time
from pathlib import Path

from tolerance_arena import api
from tolerance_arena.worker import CadWorker

POSES = ((45.0, 0.0), (45.0, -1.2))


def percentile(sorted_values: list[float], fraction: float) -> float:
    """Nearest rank: the value at ceil(fraction * n) in the sorted sample."""
    if not sorted_values:
        raise ValueError("no latency sample")
    rank = max(1, math.ceil(fraction * len(sorted_values)))
    return sorted_values[rank - 1]


def _request(connection: http.client.HTTPConnection, angle: float, offset: float) -> float:
    body = json.dumps({"angle_deg": angle, "offset_mm": offset})
    started = time.perf_counter()
    connection.request(
        "POST",
        "/api/v1/evaluate",
        body=body,
        headers={"Content-Type": "application/json"},
    )
    response = connection.getresponse()
    payload = response.read()
    elapsed_ms = (time.perf_counter() - started) * 1000.0
    if response.status != 200:
        raise RuntimeError(f"evaluate returned {response.status}: {payload[:300]!r}")
    document = json.loads(payload)
    result = document["result"]
    if result["scenario"]["angle_deg"] != angle or result["scenario"]["offset_mm"] != offset:
        raise RuntimeError("the result is for another pose")
    if result["query"]["minimum_distance_mm"] is None:
        raise RuntimeError("the engine returned no measured distance")
    return elapsed_ms


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--requests", type=int, default=200, help="measured requests")
    parser.add_argument(
        "--run-dir",
        type=Path,
        default=Path("runs/evaluate-latency"),
        help="run directory for the server",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("runs/evaluate-latency.json"),
        help="JSON report path",
    )
    args = parser.parse_args()
    if args.requests < 200:
        parser.error("--requests must be at least 200")

    with CadWorker() as worker:
        app = api.ApiApp(args.run_dir, measure=worker.measure)
        server = api.make_server(app, port=0)
        thread = threading.Thread(
            target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True
        )
        thread.start()
        try:
            port = int(server.server_address[1])
            connection = http.client.HTTPConnection(api.HOST, port, timeout=30)
            warm_up_ms = _request(connection, *POSES[0])
            samples = [
                _request(connection, *POSES[index % len(POSES)]) for index in range(args.requests)
            ]
            connection.close()
        finally:
            server.shutdown()
            server.server_close()
            thread.join(5)
            app.close()

    ordered = sorted(samples)
    report = {
        "route": "POST /api/v1/evaluate",
        "requests": len(samples),
        "client": "one loopback HTTP/1.1 connection",
        "poses": [
            {"angle_deg": POSES[0][0], "offset_mm": POSES[0][1]},
            {"angle_deg": POSES[1][0], "offset_mm": POSES[1][1]},
        ],
        "warm_up_ms": round(warm_up_ms, 3),
        "p50_ms": round(percentile(ordered, 0.50), 3),
        "p95_ms": round(percentile(ordered, 0.95), 3),
        "max_ms": round(max(ordered), 3),
        "min_ms": round(min(ordered), 3),
        "mean_ms": round(sum(ordered) / len(ordered), 3),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
