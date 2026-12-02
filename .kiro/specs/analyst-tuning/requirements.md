# Requirements Document

## Introduction

This spec tunes the failure analyst after its first recorded live run on 2026-12-02. That run used all four model requests, measured 20 poses and ended `budget_exhausted` with no `FailureAnalysis`. It did not reach the planted violation at 45 degrees and offset -1.2 mm, which the declared grid finds by construction. The work is split across the CLI issues #29 to #35: a declared parameter box, the problem in the first message, a labelled analysis at the turn cap, boundary-value sampling guidance, a verifier-derived coverage block, and a registered evaluation that reports raw tallies.

The analyst stays advisory. The verifier measures every pose, a model sentence is never a result, and no requirement, bound or tolerance changes to make a property pass. The properties in `design.md` are written before the code lands, so a property test may be an expected failure until its CLI issue is implemented. An investigated failing input is recorded instead of a fabricated pass.

Non-goals: a new verifier rule, a new tool, a larger turn cap, a provider change, a claim of AI advantage, and any live run without the owner's authorization and a stated budget.

## Requirements

### Requirement AT-01: Declared parameter box

**User Story:** As an evaluation designer, I want each analyst run to declare the angle and offset ranges it may search, so that the full box and a narrower off-lattice box are comparable without changing the verifier.

#### Acceptance Criteria

1. WHEN a run declares no box THE SYSTEM SHALL describe the fixture ranges and record the baseline grid exactly as it did before boxes existed.
2. WHEN a declared box is empty, non-finite, holds a non-numeric bound or lies outside the fixture bounds THE SYSTEM SHALL refuse it before any model request is sent.
3. WHEN a scenario lies inside the fixture bounds and outside the declared box THE SYSTEM SHALL return it as `invalid`, charge one evaluation credit, and never call the kernel.
4. WHEN a run declares a box THE SYSTEM SHALL store the box and compute the baseline grid of seven evenly spaced angles by the minimum, middle and maximum offset of that box.
5. WHERE a declared box narrows the search THE SYSTEM SHALL keep `verify.validate_scenario` at the full fixture bounds, so the verifier contract does not change.

### Requirement AT-02: The problem is in the first message

**User Story:** As an analyst, I want the declared box, the requirement and the budget limits in the first message, so that I spend no model request reading them.

#### Acceptance Criteria

1. WHEN the first model request is built THE SYSTEM SHALL render the first user message from the gateway's own describe output, including each declared range, the minimum clearance and the budget limits.
2. WHEN the first user message is rendered THE SYSTEM SHALL include no number beyond the declared ranges, the requirement and the budget limits.
3. WHEN the failure analyst's tool manifest is built THE SYSTEM SHALL omit `describe_problem` and keep the provider allowlist in line with the remaining tools.
4. WHEN a scripted model takes n measurement turns and then answers THE SYSTEM SHALL send n + 1 model requests.
5. WHEN the prompt states the number rule THE SYSTEM SHALL name the first message as a source of ranges, requirement and budget limits only, and keep tool results as the source of poses and gaps.

### Requirement AT-03: Every measured run ends with a labelled analysis

**User Story:** As a reviewer, I want a run that measured at least one pose to end with an analysis whose author is labelled, so that a turn cap cannot erase the measurements.

#### Acceptance Criteria

1. WHEN a run has at least one completed evaluation and the model gives no `FailureAnalysis` THE SYSTEM SHALL keep status `budget_exhausted`, set `analysis_source` to `harness`, and store a summary computed from the stored results.
2. WHEN the model answers on its last request THE SYSTEM SHALL set `analysis_source` to `model` and store no harness summary.
3. IF no evaluation completed THEN THE SYSTEM SHALL store no summary and leave the run status unchanged.
4. WHEN the tool result for the request before the last is built THE SYSTEM SHALL add `requests_remaining: 1` and the instruction to make the next reply the final answer, and leave both out of earlier results.
5. WHEN the harness writes the summary THE SYSTEM SHALL report the number of poses measured, the smallest gap with its pose and result id, the result ids with verdict `violated`, and the declared box, and include no model text.

### Requirement AT-04: Boundary-value sampling guidance

**User Story:** As an analyst, I want a sampling procedure that starts at the boundary of the declared box, so that I do not refine around a familiar interior point while an end of a range stays unmeasured.

#### Acceptance Criteria

1. WHEN the failure analyst prompt is rendered THE SYSTEM SHALL tell the model to spend its first batch on the corners and the edge midpoints of the declared box.
2. WHEN the prompt describes refinement THE SYSTEM SHALL tell the model to sample both ends of every range before it refines around a minimum.
3. WHEN the prompt describes directional claims THE SYSTEM SHALL require measurements on both sides of the claimed direction.
4. WHEN the guidance is written THE SYSTEM SHALL name no pose, no gap and no number beyond the budget values the first-message test allows.

### Requirement AT-05: Verifier-derived coverage

**User Story:** As an analyst, I want each measurement batch to carry a coverage summary computed by code, so that I can see which parts of the declared box remain unsampled without trusting a model's recollection.

#### Acceptance Criteria

1. WHEN `evaluate_scenarios` returns THE SYSTEM SHALL include a `coverage` block computed from the stored verifier results.
2. WHEN coverage is computed for each parameter THE SYSTEM SHALL give the sampled minimum and maximum and the number of distinct measured poses in each third of the declared range, with bins `[lo, lo + w)`, `[lo + w, lo + 2w)` and `[lo + 2w, hi]`.
3. WHEN a pose repeats inside a batch or across batches THE SYSTEM SHALL count it once, and a failed query SHALL contribute nothing.
4. WHEN coverage is computed THE SYSTEM SHALL give the smallest gap so far with its pose and result id, and the declared range ends that no measured pose has reached.
5. WHEN the block is serialized THE SYSTEM SHALL use fixed keys, carry no free text from the kernel, and stay inside the existing tool-result size bound.

### Requirement AT-06: Registered evaluation and honest tallies

**User Story:** As a reviewer, I want the evaluation protocol committed before any recorded run and the tallies published unchanged, so that a not-scored run cannot read as a miss and a claim cannot outrun its interval.

#### Acceptance Criteria

1. WHEN a record is tallied THE SYSTEM SHALL compare its `started_at` with the first commit of `docs/analyst-evaluation-protocol.md` and refuse a record that precedes it.
2. WHEN the runner reports a cell THE SYSTEM SHALL print raw k of n, a Wilson 95 percent interval, not-scored counts by cause, the secondary metrics, and the declared grid and seeded random baselines.
3. IF a run has zero model calls, a provider error or a rate limit THEN THE SYSTEM SHALL classify it as not scored, count it by cause, replace it up to three times per cell, and never tally it as `no_failure_found`.
4. WHEN two intervals overlap THE SYSTEM SHALL report that no difference was detected, and claim a difference only where the intervals do not overlap.
5. WHEN a live run is planned THE SYSTEM SHALL require the owner's authorization and the stated budget, take the provider key from the environment only, and keep it out of argv, logs and records.