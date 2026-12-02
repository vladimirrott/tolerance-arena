# SPDX-License-Identifier: EUPL-1.2
"""The evaluation tally never reads a not-scored run as a miss (issue 36, AT-06).
The runner itself is issue 34. This test is written against the interface the analyst-tuning
spec fixes, and stays an expected failure until that script exists.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

pytestmark = pytest.mark.agents
ROOT = Path(__file__).resolve().parents[1]


def load_eval():
    spec = importlib.util.spec_from_file_location(
        "analyst_eval", ROOT / "scripts" / "analyst_eval.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _record(status, *, model_requests, outcome="no_failure_found"):
    return {
        "status": status,
        "outcome": outcome,
        "budget": {"model_requests": {"used": model_requests, "limit": 4}},
        "measured": [
            {
                "result_id": "res-satisfied",
                "angle_deg": 45.0,
                "offset_mm": 0.0,
                "verdict": "satisfied",
                "gap_mm": 2.0,
            }
        ],
    }


@pytest.mark.xfail(strict=True, reason="the evaluation runner lands with issue #34")
def test_property_a_not_scored_run_never_tallies_as_no_failure_found():
    evaluate = load_eval()
    cases = [
        (
            _record("missing_credentials", model_requests=0, outcome="inconclusive"),
            "zero_model_calls",
        ),
        (_record("provider_error", model_requests=1), "provider_error"),
        (_record("provider_rate_limited", model_requests=1), "rate_limit"),
    ]
    for record, cause in cases:
        assert evaluate.not_scored_cause(record) == cause
        tallied = evaluate.tally([record])
        assert tallied["scored"] == 0
        assert tallied["k"] == 0
        assert tallied["no_failure_found"] == 0
        assert tallied["not_scored"][cause] == 1
    scored = evaluate.tally([_record("completed", model_requests=2)])
    assert scored["scored"] == 1
    assert scored["no_failure_found"] == 1
