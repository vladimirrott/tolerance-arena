# SPDX-License-Identifier: EUPL-1.2
"""The local API over the real OCCT worker (issue 11).

One fixture verification, its artifacts, replay and one evaluate query. The fake-measure tests in
``tests/test_api.py`` cover the route contract; this file proves that the same handlers drive the
real kernel and the real mesh exporter.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tolerance_arena import api
from tolerance_arena.worker import CadWorker

pytestmark = pytest.mark.native


def test_a_real_fixture_run_replays_and_evaluates(tmp_path: Path) -> None:
    with CadWorker() as worker:
        app = api.ApiApp(tmp_path / "runs", measure=worker.measure)
        try:
            response = app.dispatch(
                "POST",
                "/api/v1/runs",
                {"kind": "verify", "angle_deg": 45.0, "offset_mm": -1.2},
            )
            assert response.status == 202, response
            run_id = str(response.body["run_id"])
            assert app.wait_for_run(run_id, timeout=90)

            status = app.dispatch("GET", f"/api/v1/runs/{run_id}/status", None)
            assert status.status == 200
            assert status.body["status"] == "completed"
            assert status.body["verdict"] == "violated"
            assert {"result.json", "mesh-manifest.json", "pin.glb", "obstacle.glb"} <= set(
                status.body["artifacts"]
            )

            findings = app.dispatch("GET", f"/api/v1/runs/{run_id}/findings", None)
            assert findings.status == 200
            finding = findings.body["findings"][0]
            assert finding["verdict"] == "violated"
            assert finding["distance_mm"] == pytest.approx(0.8, abs=1e-9)
            assert finding["result_id"] == status.body["result_id"]

            artifact = app.dispatch(
                "GET", f"/api/v1/runs/{run_id}/artifacts/mesh-manifest.json", None
            )
            assert artifact.status == 200
            manifest = json.loads(artifact.content)
            assert manifest["pose"] == {
                "fixture": "rotating_pin_v1",
                "angle_deg": 45.0,
                "offset_mm": -1.2,
            }
            assert {piece["name"] for piece in manifest["pieces"]} == {"pin", "obstacle"}

            replayed = app.dispatch("POST", f"/api/v1/runs/{run_id}/replay", {})
            assert replayed.status == 200, replayed
            assert replayed.body["matched"] is True
            assert replayed.body["distance_difference_mm"] <= 1e-5

            evaluated = app.dispatch(
                "POST", "/api/v1/evaluate", {"angle_deg": 45.0, "offset_mm": -1.2}
            )
            assert evaluated.status == 200, evaluated
            result = evaluated.body["result"]
            assert result["constraints"][0]["verdict"] == "violated"
            assert result["query"]["minimum_distance_mm"] == pytest.approx(0.8, abs=1e-9)
        finally:
            app.close()
