# SPDX-License-Identifier: EUPL-1.2
"""Sampled yield estimate beside the deterministic worst-case result (issue 12).

The angle and offset distributions are assumptions, never fitted to data. A fixed seed draws the
sample, so the same seed gives the same scenarios in a fresh process. The estimate reports the
fraction of sampled scenarios that violate the requirement with a Wilson 95 percent interval, and
it never replaces or softens the deterministic worst-case verdict.

For ``rotating_pin_v1`` the worst case over the declared bounds is the pin at the obstacle's polar
angle with the offset at its lower bound: the obstacle radius 46 + offset stays above the 40 mm pin
orbit, so the centre distance is smallest at 45 degrees and offset -1.2 mm (MV-07). The command
measures that pose with the same kernel as the sample. It is not a sample and not a bound proved by
search.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from statistics import NormalDist
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from tolerance_arena import verify as v
from tolerance_arena.oracle import OBSTACLE_ANGLE_RAD, OFFSET_RANGE_MM

WILSON_Z_95 = 1.959963984540054
WORST_CASE_ANGLE_DEG = math.degrees(OBSTACLE_ANGLE_RAD)
WORST_CASE_OFFSET_MM = OFFSET_RANGE_MM[0]
YIELD_SCOPE_PREFIX = "Sampled yield estimate only"
ASSUMPTION_TEXT = "The distributions are assumptions, not measured data"
NOT_SAFETY_TEXT = "the estimate is not a safety claim"

DistributionKind = Literal["uniform", "normal"]
Finite = Annotated[float, Field(allow_inf_nan=False)]
Fraction = Annotated[float, Field(ge=0.0, le=1.0, allow_inf_nan=False)]
Count = Annotated[int, Field(ge=0)]


class YieldInputError(v.InvalidScenario):
    """A sample count, seed or distribution parameter is invalid or out of bounds."""


class Distribution(BaseModel):
    """One declared sampling distribution. Every instance is labelled as an assumption."""

    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    kind: DistributionKind
    low: Finite
    high: Finite
    mean: Finite | None = None
    std: Finite | None = None
    assumed: Literal[True] = True

    @model_validator(mode="after")
    def _parameters_are_consistent(self) -> Distribution:
        if self.low > self.high:
            raise ValueError("low must not exceed high")
        if self.kind == "uniform":
            if self.mean is not None or self.std is not None:
                raise ValueError("a uniform distribution takes low and high, not mean or std")
        else:
            if self.mean is None or self.std is None:
                raise ValueError("a normal distribution needs mean and std")
            if self.std <= 0:
                raise ValueError("std must be positive")
            if not self.low <= self.mean <= self.high:
                raise ValueError("mean must lie inside the truncation bounds")
        return self

    def describe(self) -> str:
        """The declared parameters in words, always labelled as assumed."""
        if self.kind == "uniform":
            return f"uniform low={_num(self.low)} high={_num(self.high)} (assumed)"
        mean, std = self.mean, self.std
        assert mean is not None and std is not None  # the validator requires both
        return (
            f"normal mean={_num(mean)} std={_num(std)} "
            f"truncated to [{_num(self.low)}, {_num(self.high)}] (assumed)"
        )

    def sample(self, rng: random.Random) -> float:
        """One draw inside the declared bounds, from ``rng`` only."""
        if self.kind == "uniform":
            value = self.low + (self.high - self.low) * rng.random()
        else:
            mean, std = self.mean, self.std
            assert mean is not None and std is not None  # the validator requires both
            normal = NormalDist(mean, std)
            p_low = normal.cdf(self.low)
            p_high = normal.cdf(self.high)
            u = p_low + (p_high - p_low) * rng.random()
            if u <= 0.0:
                value = self.low
            elif u >= 1.0:
                value = self.high
            else:
                value = normal.inv_cdf(u)
        # The inverse CDF can land one ulp outside a bound. This is sampling, not input coercion.
        return min(self.high, max(self.low, value))


@dataclass(frozen=True)
class YieldRequest:
    """A validated sample count, seed and the two declared distributions."""

    samples: int
    seed: int
    angle: Distribution
    offset: Distribution

    def __post_init__(self) -> None:
        if isinstance(self.samples, bool) or not isinstance(self.samples, int) or self.samples < 1:
            raise YieldInputError("samples must be a positive integer")
        if isinstance(self.seed, bool) or not isinstance(self.seed, int):
            raise YieldInputError("seed must be an integer")
        if not isinstance(self.angle, Distribution) or not isinstance(self.offset, Distribution):
            raise YieldInputError("angle and offset must be distributions")


class YieldResult(BaseModel):
    """The sampled estimate and the deterministic worst-case result, kept distinct."""

    model_config = ConfigDict(frozen=True)

    fixture: Literal["rotating_pin_v1"] = v.FIXTURE_NAME
    requirement: str
    checked_pair: v.CheckedPair
    samples: int = Field(ge=1)
    seed: int
    angle_distribution: Distribution
    offset_distribution: Distribution
    violated: Count
    indeterminate: Count
    satisfied: Count
    violating_fraction: Fraction
    wilson_95: tuple[float, float]
    worst_case: v.ClearanceResult
    worst_sampled: v.ClearanceResult
    campaign_conclusion: v.Conclusion
    scope_statement: str
    results: tuple[v.ClearanceResult, ...]
    settings: v.Settings

    @model_validator(mode="after")
    def _summary_matches_the_results(self) -> YieldResult:
        if self.samples != len(self.results):
            raise ValueError("samples differs from the number of results")
        verdicts = [result.requirement_verdict for result in self.results]
        counts = (
            verdicts.count("violated"),
            verdicts.count("indeterminate"),
            verdicts.count("satisfied"),
        )
        if (self.violated, self.indeterminate, self.satisfied) != counts:
            raise ValueError("the verdict counts differ from the results")
        if not math.isclose(self.violating_fraction, self.violated / self.samples, abs_tol=1e-15):
            raise ValueError("violating_fraction is not violated / samples")
        if self.wilson_95 != wilson_95(self.violated, self.samples):
            raise ValueError("wilson_95 is not the interval for these counts")
        low, high = self.wilson_95
        if not 0.0 <= low <= high <= 1.0:
            raise ValueError("wilson_95 is not an interval inside [0, 1]")
        if self.worst_case.scenario != worst_case_scenario():
            raise ValueError("worst_case is not the declared fixture worst-case scenario")
        if self.worst_sampled != worst_sampled_result(self.results):
            raise ValueError("worst_sampled is not the worst sampled result")
        expected = v.aggregate_conclusion([*verdicts, self.worst_case.requirement_verdict])
        if self.campaign_conclusion != expected:
            raise ValueError("campaign_conclusion does not follow from the results")
        if not self.scope_statement.startswith(YIELD_SCOPE_PREFIX):
            raise ValueError(f"scope_statement must start with {YIELD_SCOPE_PREFIX!r}")
        if ASSUMPTION_TEXT not in self.scope_statement:
            raise ValueError("scope_statement must label the distributions as assumptions")
        if NOT_SAFETY_TEXT not in self.scope_statement:
            raise ValueError("scope_statement must say the estimate is not a safety claim")
        return self


def _num(value: float | None) -> str:
    return "none" if value is None else format(value, ".12g")


def make_distribution(
    kind: object,
    *,
    label: str,
    bounds: tuple[float, float],
    low: float | None,
    high: float | None,
    mean: float | None,
    std: float | None,
) -> Distribution:
    """Build a declared distribution, refusing invalid or out-of-bound parameters."""
    if kind not in ("uniform", "normal"):
        raise YieldInputError(f"{label}: unknown distribution {kind!r}")
    if kind == "uniform":
        if mean is not None or std is not None:
            raise YieldInputError(f"{label}: uniform takes low and high, not mean or std")
        low = bounds[0] if low is None else low
        high = bounds[1] if high is None else high
    else:
        if low is not None or high is not None:
            raise YieldInputError(
                f"{label}: normal truncates to the fixture bounds; low and high are not parameters"
            )
        if mean is None or std is None:
            raise YieldInputError(f"{label}: normal needs mean and std")
        low, high = bounds
    try:
        distribution = Distribution(kind=kind, low=low, high=high, mean=mean, std=std)
    except ValidationError as exc:
        problems = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())
        raise YieldInputError(f"{label}: {problems}") from exc
    if not bounds[0] <= distribution.low <= distribution.high <= bounds[1]:
        raise YieldInputError(
            f"{label}: bounds [{_num(distribution.low)}, {_num(distribution.high)}] lie outside "
            f"the fixture bounds [{_num(bounds[0])}, {_num(bounds[1])}]"
        )
    return distribution


def sample_scenarios(
    angle: Distribution,
    offset: Distribution,
    count: int,
    seed: int,
) -> tuple[v.Scenario, ...]:
    """Draw ``count`` scenarios from ``seed``. The angle is drawn first for each sample."""
    if isinstance(count, bool) or not isinstance(count, int) or count < 1:
        raise YieldInputError("samples must be a positive integer")
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise YieldInputError("seed must be an integer")
    if not isinstance(angle, Distribution) or not isinstance(offset, Distribution):
        raise YieldInputError("angle and offset must be distributions")
    rng = random.Random(seed)
    return tuple(v.validate_scenario(angle.sample(rng), offset.sample(rng)) for _ in range(count))


def wilson_95(violations: int, samples: int) -> tuple[float, float]:
    """The Wilson score interval for a binomial proportion at 95 percent confidence."""
    if isinstance(samples, bool) or not isinstance(samples, int) or samples < 1:
        raise ValueError("samples must be a positive integer")
    if (
        isinstance(violations, bool)
        or not isinstance(violations, int)
        or not 0 <= violations <= samples
    ):
        raise ValueError("violations must be an integer from 0 to samples")
    z = WILSON_Z_95
    proportion = violations / samples
    denominator = 1.0 + z * z / samples
    centre = (proportion + z * z / (2.0 * samples)) / denominator
    half = (
        z
        * math.sqrt(proportion * (1.0 - proportion) / samples + z * z / (4.0 * samples * samples))
        / denominator
    )
    return (
        0.0 if violations == 0 else max(0.0, centre - half),
        1.0 if violations == samples else min(1.0, centre + half),
    )


def worst_case_scenario() -> v.Scenario:
    """The fixture's deterministic adverse pose over the declared bounds (MV-07)."""
    return v.validate_scenario(WORST_CASE_ANGLE_DEG, WORST_CASE_OFFSET_MM)


def worst_sampled_result(results: tuple[v.ClearanceResult, ...]) -> v.ClearanceResult:
    """The worst sampled result: violated first, then indeterminate, then the smallest gap."""
    if not results:
        raise ValueError("no sampled result")
    rank = {"violated": 0, "indeterminate": 1, "satisfied": 2}

    def key(result: v.ClearanceResult) -> tuple[int, float]:
        distance = result.minimum_distance_mm
        return rank[result.requirement_verdict], math.inf if distance is None else distance

    return min(results, key=key)


def estimate(
    request: YieldRequest,
    measure: v.MeasureFn | None = None,
    settings: v.Settings | None = None,
) -> YieldResult:
    """Measure the sample and the deterministic worst case, then report them side by side."""
    if not isinstance(request, YieldRequest):
        raise YieldInputError(f"request must be a YieldRequest, got {type(request).__name__}")
    settings = settings or v.Settings()
    scenarios = sample_scenarios(request.angle, request.offset, request.samples, request.seed)
    results = tuple(v.evaluate(scenario, measure, settings) for scenario in scenarios)
    worst_case = v.evaluate(worst_case_scenario(), measure, settings)
    verdicts = [result.requirement_verdict for result in results]
    violated = verdicts.count("violated")
    statement = (
        f"{YIELD_SCOPE_PREFIX}: {len(results)} scenarios drawn from assumed distributions "
        f"(angle: {request.angle.describe()}; offset: {request.offset.describe()}) "
        f"with seed {request.seed}. {ASSUMPTION_TEXT}, and {NOT_SAFETY_TEXT}. "
        f"The worst-case result is the deterministic fixture adverse pose over the declared "
        f"fixture bounds ({_num(WORST_CASE_ANGLE_DEG)} deg, {_num(WORST_CASE_OFFSET_MM)} mm), "
        "not a sample; the campaign conclusion includes that verdict, so the estimate never "
        "softens it. A finite sample says nothing about scenarios it did not draw, other "
        "occurrence pairs, or any assembly."
    )
    return YieldResult(
        requirement=v.requirement_text(settings.minimum_clearance_mm),
        checked_pair=v.CHECKED_PAIR,
        samples=request.samples,
        seed=request.seed,
        angle_distribution=request.angle,
        offset_distribution=request.offset,
        violated=violated,
        indeterminate=verdicts.count("indeterminate"),
        satisfied=verdicts.count("satisfied"),
        violating_fraction=violated / request.samples,
        wilson_95=wilson_95(violated, request.samples),
        worst_case=worst_case,
        worst_sampled=worst_sampled_result(results),
        campaign_conclusion=v.aggregate_conclusion([*verdicts, worst_case.requirement_verdict]),
        scope_statement=statement,
        results=results,
        settings=settings,
    )
