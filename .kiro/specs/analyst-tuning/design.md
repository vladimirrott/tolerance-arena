# Design Document

## Overview

The tuning keeps one rule: the verifier measures, the model proposes, and code derives every number in a record. Issues #29 to #33 change the analyst run. Issues #34 and #35 register the evaluation and publish its tallies. This document fixes the interfaces those issues share, so a property test can be written before the code and can be checked against the requirement rather than against an implementation accident.

The first live run of 2026-12-02 is the baseline for the work: four model requests, 20 evaluations over 19 poses, status `budget_exhausted`, stop reason `limit_turns`, `analysis: null`, and no measurement of the planted 0.8 mm pose. The full box cannot separate a model that explores from one that samples the declared lattice, because 45 degrees is the midpoint of the angle range. The off-lattice box, angle 0 to 60 degrees, can: its first-batch lattice and its 7 by 3 baseline both miss the violating region.

## Architecture

| Requirement | Issue | Files that change | What this spec fixes |
|---|---|---|---|
| AT-01 | #29 | `agents/gateway.py`, `agents/record.py`, `scripts/analyst_live_run.py` | `ParameterBox`, the box check before the kernel, the 7 by 3 baseline from the box |
| AT-02 | #30 | `prompts/failure_analyst.md`, `agents/analyst.py`, `agents/tools.py`, `agents/provider.py` | the first user message rendered from `Gateway.describe_problem` |
| AT-03 | #31 | `agents/analyst.py`, `agents/gateway.py`, `agents/record.py`, `agents/schemas.py` | `analysis_source`, the harness summary, the last-request notice |
| AT-04 | #32 | `prompts/failure_analyst.md` | the boundary-value procedure, with no pose, gap or extra number |
| AT-05 | #33 | `agents/gateway.py`, `agents/tools.py`, the prompt | the `coverage` block and its recomputation rule |
| AT-06 | #34, #35 | `docs/analyst-evaluation-protocol.md`, `scripts/analyst_eval.py`, `docs/analyst-evaluation.md` | registration, not-scored causes, Wilson intervals, unchanged tallies |

The verifier, the fixture, the worker and the budget ceilings do not change. `verify.validate_scenario` keeps the full fixture bounds. The turn cap stays 4. A declared box narrows only what the gateway accepts and what the baseline samples.

## Components and interfaces

### Declared box (AT-01)

`ParameterBox(angle_deg=(0.0, 90.0), offset_mm=(-1.2, 1.2))` validates at construction: each range is a pair of finite real numbers, low strictly below high, inside the fixture bounds. `Gateway(box=...)` stores it, `describe_problem` reports it, and `_one` checks `box.contains(scenario)` after `validate_scenario` and before any budget native call or kernel query. A scenario outside the box returns `status: "invalid"` with the box named in the problem, and the batch reserves its credit like any invalid proposal. `record.baseline_grid(box)` returns seven evenly spaced angles and the minimum, middle and maximum offset of the box. The record stores `parameter_box`.

### First user message (AT-02)

`analyst.py` builds the first user message from `Gateway.describe_problem({})`, not from a second copy of the numbers. The message states the declared angle range, the declared offset range, the minimum clearance and the budget limits. It carries no pose, gap, result id or other number. The failure analyst no longer lists `describe_problem`; `ALLOWED_TOOL_NAMES` and the prompt manifest drop it together. The prompt's number rule names the first message as a source of ranges, requirement and budgets only.

### Terminal analysis (AT-03)

`AnalysisRun.status` stays `budget_exhausted` when the model gave no answer. The record gains:

- `analysis_source`: `"model"`, `"harness"` or `null`;
- `harness_summary`: the object below when `analysis_source` is `"harness"`, otherwise `null`.

The harness summary is derived only from `Gateway.measured()` rows whose `gap_mm` is not null:

```json
{
  "poses_measured": 1,
  "smallest_gap": {
    "result_id": "res-...",
    "angle_deg": 45.0,
    "offset_mm": -1.2,
    "gap_mm": 0.8
  },
  "violated_result_ids": ["res-..."],
  "parameter_box": {"angle_deg": [0.0, 90.0], "offset_mm": [-1.2, 1.2]}
}
```

`smallest_gap` is `null` when no evaluation completed. `poses_measured` counts distinct completed poses. `violated_result_ids` is sorted. No model text enters any field. The notice for the last request is added to the tool result only when the budget snapshot shows one model request left: `requests_remaining: 1` and an instruction that the next reply must be the final answer.

### Boundary-value procedure (AT-04)

The prompt gains a section that says: spend the first batch on the corners and edge midpoints of the declared box; sample both ends of every range before refining around a minimum; back a claim about a direction with measurements on both sides. It names no pose, no gap and no number outside the budget values. The effect on behaviour is measured in #35, not asserted by a test.

### Coverage block (AT-05)

`evaluate_scenarios` adds `coverage` to its result. Its shape is fixed:

```json
{
  "distinct_poses": 2,
  "angle_deg": {
    "min": 0.0,
    "max": 45.0,
    "thirds": [1, 0, 1],
    "unsampled_ends": ["high"]
  },
  "offset_mm": {
    "min": -1.2,
    "max": 0.0,
    "thirds": [1, 1, 0],
    "unsampled_ends": ["high"]
  },
  "smallest_gap": {
    "result_id": "res-...",
    "angle_deg": 45.0,
    "offset_mm": -1.2,
    "gap_mm": 0.8
  }
}
```

`measured()` is the source. Only rows with a non-null `gap_mm` count. Distinct poses are distinct `(angle_deg, offset_mm)` pairs, so a repeat inside a batch or across batches counts once. For a parameter range `[lo, hi]` with `w = (hi - lo) / 3`, the bins are `[lo, lo + w)`, `[lo + w, lo + 2w)` and `[lo + 2w, hi]`. `unsampled_ends` lists `"low"` and `"high"` when no measured pose lies exactly on that declared end. `min` and `max` are null when nothing completed. The block has no free text and stays under `MAX_RESULT_BYTES`.

### Evaluation runner (AT-06)

`scripts/analyst_eval.py` keeps its pure tally code importable without a provider call. The property test uses these names:

- `wilson_95(k: int, n: int) -> tuple[float, float]`, rounded to three decimals by the caller;
- `not_scored_cause(record: Mapping[str, Any]) -> str | None`, returning `"zero_model_calls"`, `"provider_error"`, `"rate_limit"` or `None`;
- `tally(records: Sequence[Mapping[str, Any]]) -> dict` with at least `scored`, `k`, `not_scored` (a count per cause) and `no_failure_found`.

A record is not scored when its budget shows zero model requests, when its status is `provider_error`, or when its status is `provider_rate_limited`. Such a record never increments `scored`, `k` or `no_failure_found`, even if its stored outcome says `no_failure_found`. The runner replaces it up to three times per cell and reports the cause. Registration compares `started_at` with the first commit of the protocol file. The protocol fixes the cells, the 120 planned runs, the model, temperature 0.2, the 160-run ceiling and the environment-only key.

## Correctness properties

Written for the Kiro IDE Correctness workflow. Reviewed in Kiro IDE 1.5.49 on 2026-12-02 (issue 36); see `docs/KIRO_USAGE.md` row K13. The review kept properties 1 and 3, rewrote 2, 4 and 5 so each names an observable object, dropped none, and added property 6 for AT-04. The candidate list came from the issue, not from the implementation.

**Property 1: A declared box is a hard boundary.** For any declared box inside the fixture and any scenario inside the fixture but outside that box, `evaluate_scenarios` returns `invalid`, charges one evaluation credit and never calls the measurement function. **Validates: Requirement AT-01**

Linked test: `tests/test_agent_gateway.py::test_property_a_declared_box_never_lets_an_outside_scenario_reach_the_kernel`.

**Property 2: Coverage is a recomputation.** For any sequence of batches, the `coverage` block equals a recomputation from `Gateway.measured()` over distinct completed poses, and every count is non-decreasing from one batch to the next. Failed queries contribute nothing. **Validates: Requirement AT-05**

Linked test: `tests/test_agent_gateway.py::test_property_coverage_equals_recomputation_and_counts_never_decrease`.

**Property 3: A measured run ends with a labelled analysis.** For any run with at least one completed evaluation, the record carries `analysis_source` equal to `model` when the model answered and `harness` otherwise. A harness summary equals the recomputation from stored results and contains no model text. With no completed evaluation there is no summary. **Validates: Requirement AT-03**

Linked test: `tests/agents/test_record.py::test_property_a_run_with_a_completed_evaluation_ends_with_a_labelled_analysis`.

**Property 4: The first user message carries only declared numbers.** For any declared box, the first user message of the run contains the declared ranges, the minimum clearance and the budget limits, and no other number. The review narrowed the candidate from the whole request to the first user message: the system prompt and tool schemas legitimately carry field limits, and a pose or gap in the first user message is the leak the requirement forbids. **Validates: Requirement AT-02**

Linked test: `tests/agents/test_analyst.py::test_property_the_first_user_message_carries_only_declared_numbers`.

**Property 5: Not scored is not a miss.** For any record with zero model calls, a provider error or a rate limit, `not_scored_cause` names the cause and `tally` leaves `scored`, `k` and `no_failure_found` unchanged, whatever outcome the record stores. **Validates: Requirement AT-06**

Linked test: `tests/test_analyst_eval.py::test_property_a_not_scored_run_never_tallies_as_no_failure_found`.

**Property 6: The prompt teaches boundary sampling without planting an answer.** The prompt names corners, edge midpoints, both ends of a range and measurements on both sides, and contains no planted pose or gap. **Validates: Requirement AT-04**

Linked test: `tests/agents/test_analyst.py::test_property_the_prompt_teaches_boundary_sampling_without_a_pose_or_gap`.

## Testing strategy

- Property 1 runs in the fast gate. It uses a measurement function that raises if called, so a box that leaks fails the test instead of reaching a kernel.
- Properties 2 to 6 are expected failures until their CLI issues land. Each carries `pytest.mark.xfail(strict=True)` with the issue number, so the gate stays honest and a passing run forces the implementing issue to remove the marker. The failing inputs observed before the marker was added are recorded in `docs/KIRO_USAGE.md` row K13.
- The property tests use the oracle-backed `OracleMeasure`, a scripted model or a fake wire. Nothing calls Groq, reads a provider key or opens a socket. `tests/test_agent_network_guard.py` fails any test that does.
- The contract test enumerates both spec directories and validates the evaluation steering front matter and rules.
- Mutants for this issue target the box boundary, the spec traceability, the task links and the steering pattern and rules. They run with `scripts/mutation_check.py --only`.

## Decisions

- The spec is written before the code. A property that fails on the current tree is an investigated input, not a reason to weaken the requirement.
- The first-message property names the first user message, not the whole request, because the system prompt and tool schemas carry limits of their own.
- The coverage and harness-summary schemas are fixed here so the tests compare objects, not key names chosen by an implementation.
- `describe_problem` stays available to the repair role if #16 needs it. Only the failure analyst's manifest and the allowlist drop it, and the departure from spec section 8 is recorded in `docs/progress.md` by #30.
- No property asserts a live success rate. #35 reports what the registered runs show, including a poor result.