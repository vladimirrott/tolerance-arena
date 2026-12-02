# SPDX-License-Identifier: EUPL-1.2
"""Sampled yield estimate beside the deterministic worst-case result (issue 12).

The distributions are assumptions. The estimate never replaces or softens the worst-case verdict.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from kernel_stubs import measurement, perfect_kernel

from tolerance_arena import cli, verify
from tolerance_arena import yield_estimate as ye
from tolerance_arena.native import NativeQueryError

SRC = Path(__file__).resolve().parents[1] / "src"


class Counting:
    """Wraps a measure function and counts how often the CLI reached the kernel layer."""

    def __init__(self, inner):
        self.inner, self.calls = inner, 0

    def __call__(self, scenario):
        self.calls += 1
        return self.inner(scenario)


def run(argv, measure=perfect_kernel):
    return cli.main(argv, measure=measure)


def uniform(low=None, high=None):
    return {"kind": "uniform", "low": low, "high": high}


def make_distribution(spec, bounds):
    low = bounds[0] if spec["low"] is None else spec["low"]
    high = bounds[1] if spec["high"] is None else spec["high"]
    return ye.Distribution(
        kind=spec["kind"],
        low=low,
        high=high,
        mean=spec.get("mean"),
        std=spec.get("std"),
    )


def angle_distribution(spec=None):
    return make_distribution(spec or uniform(), verify.ANGLE_RANGE_DEG)


def offset_distribution(spec=None):
    return make_distribution(spec or uniform(), verify.OFFSET_RANGE_MM)


def request(samples=100, seed=7, angle=None, offset=None):
    return ye.YieldRequest(
        samples=samples,
        seed=seed,
        angle=angle or angle_distribution(),
        offset=offset or offset_distribution(),
    )


# --- sampling ---------------------------------------------------------------------------------


def test_uniform_samples_are_deterministic_and_inside_the_declared_bounds():
    first = ye.sample_scenarios(angle_distribution(), offset_distribution(), 50, 7)
    second = ye.sample_scenarios(angle_distribution(), offset_distribution(), 50, 7)
    assert first == second
    assert len(first) == 50
    assert len({scenario.angle_deg for scenario in first}) > 1
    assert all(0.0 <= scenario.angle_deg <= 90.0 for scenario in first)
    assert all(-1.2 <= scenario.offset_mm <= 1.2 for scenario in first)


def test_a_different_seed_gives_different_samples():
    first = ye.sample_scenarios(angle_distribution(), offset_distribution(), 20, 7)
    other = ye.sample_scenarios(angle_distribution(), offset_distribution(), 20, 8)
    assert first != other


def test_normal_samples_are_truncated_to_the_fixture_bounds():
    angle = ye.Distribution(kind="normal", low=0.0, high=90.0, mean=0.0, std=100.0)
    offset = ye.Distribution(kind="normal", low=-1.2, high=1.2, mean=1.2, std=100.0)
    scenarios = ye.sample_scenarios(angle, offset, 300, 3)
    assert len({scenario.angle_deg for scenario in scenarios}) > 1
    assert all(0.0 <= scenario.angle_deg <= 90.0 for scenario in scenarios)
    assert all(-1.2 <= scenario.offset_mm <= 1.2 for scenario in scenarios)
    assert any(scenario.angle_deg < 5.0 for scenario in scenarios)
    assert any(scenario.offset_mm > 1.0 for scenario in scenarios)


def test_the_same_seed_gives_the_same_scenarios_in_a_fresh_process():
    program = (
        "import json; "
        "from tolerance_arena.yield_estimate import Distribution, sample_scenarios; "
        "angle = Distribution(kind='normal', low=0.0, high=90.0, mean=45.0, std=10.0); "
        "offset = Distribution(kind='uniform', low=-1.2, high=1.2); "
        "print(json.dumps([(s.angle_deg, s.offset_mm) "
        "for s in sample_scenarios(angle, offset, 10, 20261202)]))"
    )
    env = {**os.environ, "PYTHONPATH": str(SRC), "PYTHONDONTWRITEBYTECODE": "1"}
    outputs = []
    for _ in range(2):
        done = subprocess.run(
            [sys.executable, "-c", program],
            capture_output=True,
            text=True,
            timeout=120,
            env=env,
            check=False,
        )
        assert done.returncode == 0, done.stderr
        outputs.append(json.loads(done.stdout))
    assert outputs[0] == outputs[1]


# --- Wilson interval --------------------------------------------------------------------------


def test_wilson_95_matches_the_published_values():
    low, high = ye.wilson_95(0, 10)
    assert low == 0.0
    assert high == pytest.approx(0.2775, abs=5e-4)
    low, high = ye.wilson_95(5, 10)
    assert low == pytest.approx(0.2366, abs=5e-4)
    assert high == pytest.approx(0.7634, abs=5e-4)
    low, high = ye.wilson_95(10, 10)
    assert low == pytest.approx(0.7225, abs=5e-4)
    assert high == 1.0


@pytest.mark.parametrize(
    ("violations", "samples"),
    [(-1, 10), (11, 10), (0, 0), (1, -1), (True, 10), (1, False)],
)
def test_wilson_95_rejects_impossible_counts(violations, samples):
    with pytest.raises(ValueError):
        ye.wilson_95(violations, samples)


def test_sample_scenarios_rejects_an_invalid_count_or_seed():
    angle = angle_distribution()
    offset = offset_distribution()
    for count in (0, -1, True, 1.5):
        with pytest.raises(ValueError):
            ye.sample_scenarios(angle, offset, count, 1)
    for seed in (True, 1.5, "7"):
        with pytest.raises(ValueError):
            ye.sample_scenarios(angle, offset, 10, seed)


def test_a_distribution_rejects_low_above_high_and_a_non_positive_std():
    with pytest.raises(ValueError):
        ye.Distribution(kind="uniform", low=80.0, high=20.0)
    with pytest.raises(ValueError):
        ye.Distribution(kind="normal", low=0.0, high=90.0, mean=45.0, std=0.0)
    with pytest.raises(ValueError):
        ye.Distribution(kind="normal", low=0.0, high=90.0, mean=45.0, std=-1.0)


# --- the estimate -----------------------------------------------------------------------------


def test_yield_reports_the_sample_seed_distributions_fraction_and_worst_case():
    result = ye.estimate(request(samples=200, seed=11), perfect_kernel)
    assert result.samples == 200
    assert result.seed == 11
    assert result.angle_distribution.assumed is True
    assert result.offset_distribution.assumed is True
    assert result.violated + result.indeterminate + result.satisfied == 200
    assert result.violating_fraction == pytest.approx(result.violated / 200)
    assert result.wilson_95 == ye.wilson_95(result.violated, 200)
    assert result.worst_case.scenario == ye.worst_case_scenario()
    assert result.worst_case.scenario.angle_deg == 45.0
    assert result.worst_case.scenario.offset_mm == -1.2
    assert result.worst_case.minimum_distance_mm == pytest.approx(0.8)
    assert result.worst_case.requirement_verdict == "violated"
    assert result.requirement == "pin-obstacle gap >= 1.5 mm"
    assert result.fixture == "rotating_pin_v1"
    assert result.checked_pair == ("pin", "obstacle")


def test_the_worst_case_is_the_minimum_over_the_declared_bounds():
    grid = verify.sweep(
        [0.0, 15.0, 30.0, 45.0, 60.0, 75.0, 90.0],
        [-1.2, -0.6, 0.0, 0.6, 1.2],
        perfect_kernel,
    )
    result = ye.estimate(request(samples=50, seed=5), perfect_kernel)
    assert grid.minimum_measured_distance_mm == pytest.approx(0.8)
    assert result.worst_case.minimum_distance_mm == pytest.approx(0.8)
    sampled = [r.minimum_distance_mm for r in result.results if r.minimum_distance_mm is not None]
    assert all(result.worst_case.minimum_distance_mm <= distance for distance in sampled)


def test_the_estimate_never_softens_the_worst_case_verdict():
    quiet_angle = angle_distribution(uniform(0.0, 10.0))
    quiet_offset = offset_distribution(uniform(1.2, 1.2))
    result = ye.estimate(
        request(samples=100, seed=4, angle=quiet_angle, offset=quiet_offset), perfect_kernel
    )
    assert result.violated == 0
    assert result.violating_fraction == 0.0
    assert result.worst_case.requirement_verdict == "violated"
    assert result.campaign_conclusion == "failure_found"


def test_indeterminate_samples_are_reported_and_not_counted_as_violations():
    def ambiguous(_scenario):
        return measurement(1.5)

    result = ye.estimate(request(samples=25, seed=2), ambiguous)
    assert result.indeterminate == 25
    assert result.violated == 0
    assert result.satisfied == 0
    assert result.violating_fraction == 0.0
    assert result.campaign_conclusion == "inconclusive"


def test_worst_sampled_keeps_a_failed_query_ahead_of_a_satisfied_one():
    def failing(_scenario):
        raise NativeQueryError("kernel_not_done", "injected")

    failed = verify.evaluate(verify.validate_scenario(10.0, 0.0), failing)
    satisfied = verify.evaluate(verify.validate_scenario(10.0, 0.0), perfect_kernel)
    assert failed.requirement_verdict == "indeterminate"
    assert satisfied.requirement_verdict == "satisfied"
    assert ye.worst_sampled_result((satisfied, failed)) is failed


def test_a_failed_worst_case_query_is_indeterminate_and_exits_two(capsys):
    def failing(_scenario):
        raise NativeQueryError("kernel_not_done", "injected")

    assert run(["yield", "--samples", "5", "--seed", "1"], failing) == 2
    out = capsys.readouterr().out
    assert "worst_case_result" in out
    assert "verdict=indeterminate" in out
    assert "verdict=satisfied" not in out


def test_a_tampered_summary_is_rejected():
    result = ye.estimate(request(samples=20, seed=1), perfect_kernel)
    document = result.model_dump(mode="json")
    with pytest.raises(ValueError):
        ye.YieldResult.model_validate(document | {"violating_fraction": 0.5})
    with pytest.raises(ValueError):
        ye.YieldResult.model_validate(document | {"samples": 21})
    with pytest.raises(ValueError):
        ye.YieldResult.model_validate(document | {"wilson_95": [0.0, 1.0]})


# --- command line -----------------------------------------------------------------------------


def test_text_output_states_the_assumptions_and_that_it_is_not_a_safety_claim(capsys):
    assert run(["yield", "--samples", "20", "--seed", "3"]) == 1
    out = capsys.readouterr().out
    for label in (
        "samples: 20",
        "seed: 3",
        "angle_distribution:",
        "offset_distribution:",
        "violating_fraction:",
        "wilson_95_interval:",
        "worst_case_result:",
        "campaign_conclusion:",
        "checked_pair:",
        "scope:",
    ):
        assert label in out, label
    assert "assumed" in out
    assert "The distributions are assumptions, not measured data" in out
    assert "the estimate is not a safety claim" in out
    assert "worst-case" in out


def test_json_output_carries_every_required_field(capsys):
    assert run(["yield", "--samples", "20", "--seed", "3", "--json"]) == 1
    document = json.loads(capsys.readouterr().out)
    assert document["samples"] == 20
    assert document["seed"] == 3
    assert document["angle_distribution"]["assumed"] is True
    assert document["offset_distribution"]["assumed"] is True
    assert document["violating_fraction"] == pytest.approx(
        document["violated"] / document["samples"]
    )
    low, high = document["wilson_95"]
    assert 0.0 <= low <= document["violating_fraction"] <= high <= 1.0
    assert document["worst_case"]["scenario"] == {"angle_deg": 45.0, "offset_mm": -1.2}
    assert document["worst_case"]["requirement_verdict"] == "violated"
    assert document["campaign_conclusion"] == "failure_found"
    assert "not a safety claim" in document["scope_statement"]
    assert len(document["results"]) == 20


def test_declared_distribution_parameters_reach_the_json(capsys):
    code = run(
        [
            "yield",
            "--samples",
            "10",
            "--seed",
            "1",
            "--angle-distribution",
            "normal",
            "--angle-mean",
            "45",
            "--angle-std",
            "5",
            "--offset-distribution",
            "uniform",
            "--offset-low",
            "-0.5",
            "--offset-high",
            "0.5",
            "--json",
        ]
    )
    assert code == 1
    document = json.loads(capsys.readouterr().out)
    assert document["angle_distribution"] == {
        "kind": "normal",
        "low": 0.0,
        "high": 90.0,
        "mean": 45.0,
        "std": 5.0,
        "assumed": True,
    }
    assert document["offset_distribution"] == {
        "kind": "uniform",
        "low": -0.5,
        "high": 0.5,
        "mean": None,
        "std": None,
        "assumed": True,
    }


@pytest.mark.parametrize(
    "argv",
    [
        ["yield"],
        ["yield", "--seed", "1"],
        ["yield", "--samples", "10"],
        ["yield", "--samples", "0", "--seed", "1"],
        ["yield", "--samples", "-3", "--seed", "1"],
        ["yield", "--samples", "1.5", "--seed", "1"],
        ["yield", "--samples", "10", "--seed", "1.5"],
        ["yield", "--samples", "10", "--seed", "x"],
        ["yield", "--samples", "10", "--seed", "1", "--angle-distribution", "gaussian"],
        ["yield", "--samples", "10", "--seed", "1", "--angle-low", "80", "--angle-high", "20"],
        ["yield", "--samples", "10", "--seed", "1", "--angle-low", "-0.1"],
        ["yield", "--samples", "10", "--seed", "1", "--angle-high", "90.1"],
        ["yield", "--samples", "10", "--seed", "1", "--offset-low", "-1.3"],
        ["yield", "--samples", "10", "--seed", "1", "--offset-high", "1.3"],
        ["yield", "--samples", "10", "--seed", "1", "--angle-mean", "45"],
        ["yield", "--samples", "10", "--seed", "1", "--offset-std", "0.1"],
        [
            "yield",
            "--samples",
            "10",
            "--seed",
            "1",
            "--angle-distribution",
            "normal",
            "--angle-std",
            "1",
        ],
        [
            "yield",
            "--samples",
            "10",
            "--seed",
            "1",
            "--angle-distribution",
            "normal",
            "--angle-mean",
            "45",
        ],
        [
            "yield",
            "--samples",
            "10",
            "--seed",
            "1",
            "--angle-distribution",
            "normal",
            "--angle-mean",
            "91",
            "--angle-std",
            "1",
        ],
        [
            "yield",
            "--samples",
            "10",
            "--seed",
            "1",
            "--angle-distribution",
            "normal",
            "--angle-mean",
            "45",
            "--angle-std",
            "0",
        ],
        [
            "yield",
            "--samples",
            "10",
            "--seed",
            "1",
            "--angle-distribution",
            "normal",
            "--angle-mean",
            "45",
            "--angle-std",
            "-1",
        ],
        [
            "yield",
            "--samples",
            "10",
            "--seed",
            "1",
            "--angle-distribution",
            "normal",
            "--angle-mean",
            "45",
            "--angle-std",
            "1",
            "--angle-low",
            "0",
        ],
        [
            "yield",
            "--samples",
            "10",
            "--seed",
            "1",
            "--offset-distribution",
            "normal",
            "--offset-mean",
            "-1.3",
            "--offset-std",
            "0.1",
        ],
    ],
)
def test_invalid_distribution_parameters_exit_two_before_any_measurement(argv, capsys):
    counting = Counting(perfect_kernel)
    assert run(argv, counting) == 2
    captured = capsys.readouterr()
    assert counting.calls == 0
    assert captured.err.strip(), "a rejection must say why on stderr"
    assert "satisfied" not in captured.out


def test_help_lists_the_yield_command_without_touching_the_kernel(capsys):
    counting = Counting(perfect_kernel)
    assert run(["--help"], counting) == 0
    assert counting.calls == 0
    assert "yield" in capsys.readouterr().out
