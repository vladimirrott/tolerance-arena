# Design Document

## Overview

Issue 13 adds one module and one command. `reduce.py` loads a stored counterexample through
`replay.load_bundle`, measures offset magnitudes at the stored angle through the same
`verify.evaluate` path as search, charges each measurement to a `SearchLedger`, and asks
`evidence.write_bundle` to write the reduced case. `evidence.py` owns the new optional bundle
files. `replay.py` accepts both the old eight-file manifest and the extended manifest. `cli.py`
adds `arena reduce BUNDLE [--step-mm 0.1] [--budget 12] [--json] [--in-process]`. No module imports
the agent runtime, a model, a web framework or a network client.

The reducer is a one-parameter grid shrink. It holds the stored angle fixed and reduces the
magnitude of the stored offset toward zero. It does not optimize, interpolate or infer a boundary
between steps. Every number comes from a kernel measurement.

## Architecture

```mermaid
flowchart LR
    B["stored bundle"] --> L["replay.load_bundle: validate old or extended"]
    L --> G["magnitude grid: 0, step, 2*step, ..., original"]
    G --> E["SearchEvaluator: reserve credit, measure, complete"]
    E --> V["verify.evaluate: one verdict rule"]
    E --> K["ledger: reduction-ledger.json"]
    V --> G
    G --> R["ReductionRecord: steps and verdicts"]
    R --> W["evidence.write_bundle: reduced scenario + manifest"]
    K --> W
    W --> P["arena replay: validate hashes, re-measure reduced scenario"]
```

Covers CRD-01 to CRD-06. `reduce.py` imports `evidence.py`, `ledger.py`, `replay.py`, `search.py`,
`verify.py` and `models.py`. The CAD query stays behind `verify.MeasureFn`, so the CLI passes the
supervised worker exactly as `arena search` does.

## Components and interfaces

- `reduce.ReductionBudget(step_mm=0.1, max_steps=12)`: strict validation. `step_mm` is positive and
  finite, `max_steps` is a positive integer and neither is a boolean. Covers CRD-02.
- `reduce.magnitudes(original_mm, step_mm)`: the deterministic grid. It starts at zero, takes
  positive multiples of the step below the original magnitude and ends at the original magnitude
  exactly once. An original magnitude of zero gives `(0.0,)`. Covers CRD-01 and CRD-03.
- `reduce.reduce_bundle(directory, measure, *, step_mm=0.1, max_steps=12, command="arena reduce")`:
  validates the bundle, builds the grid, measures each magnitude in increasing order through one
  `SearchEvaluator`, stops at the first `violated` verdict, and writes the reduced bundle. It
  raises `ReductionError` for a budget stop, a kernel failure, a counterexample that does not
  reproduce, an already reduced bundle and invalid input. Covers CRD-01 to CRD-05.
- `evidence.ReductionStep` and `evidence.ReductionRecord`: the optional record. It holds the
  original scenario and typed result, the reduced scenario, the step and budget, the ordered steps
  with angle, signed offset, measured distance, verdict and reason codes, the next smaller step,
  the `already_minimal` flag, the ledger file name and the credit and native-query counts. A
  canonical seal covers it. Covers CRD-01, CRD-03 and CRD-05.
- `evidence.write_bundle(..., provenance=..., reduction=..., extra_documents=..., replace=False)`:
  the existing writer keeps its defaults, so `arena search` writes the same eight files. A
  reduction passes `replace=True`, a `BundleProvenance`, the record and the ledger document. The
  writer stores `reduction.json` and `reduction-ledger.json` and adds both to `manifest.files`.
  Covers CRD-05.
- `replay.load_bundle`: the base eight files must be present and hashed, and the only optional
  manifest entries are `reduction.json` and `reduction-ledger.json`. Every listed file is hashed
  and checked. Old bundles stay valid. Covers CRD-05.
- `cli._reduce`: `arena reduce BUNDLE [--step-mm ...] [--budget ...] [--json] [--in-process]`.
  Success exits 1 because the reduced case is a confirmed violation. Invalid input, a failed
  reduction and an already reduced bundle exit 2. Covers CRD-01 to CRD-04.

## Data models

`ReductionStep` has `index` (0-based position on the grid), `angle_deg`, signed `offset_mm`,
`measured_distance_mm`, `verdict`, `reason_codes` and `scenario_id`. `ReductionRecord` binds those
steps to `original_scenario`, `original_result`, `reduced_scenario`, `reduced_offset_mm`,
`step_mm`, `step_budget`, `next_smaller_offset_mm`, `next_smaller_verdict`, `already_minimal`,
`credits_spent`, `native_queries`, `ledger_file` and a `reduction_id` seal. The record is evidence,
not a second verdict rule: the verdict in each step is the one `verify.evaluate` returned.

The reduced bundle keeps the section 5.3 layout and replaces `scenario.json`, `result.json`,
`counterexample.json`, `report.md` and `manifest.json` with the reduced case. `reduction.json`
keeps the original scenario and result, so both scenarios remain in the bundle. The manifest
algorithm names `counterexample-reduction`, the method `offset_magnitude_step`, the fixed angle,
the step and the source algorithm from the original manifest. Its budget block is the reduction
budget and the ledger counters. The replay policy keeps the fixture, the 1.5 mm requirement, the
1e-5 mm oracle tolerance, the 1e-5 mm ambiguity band and the 1e-5 mm replay tolerance.

## Reduction algorithm

1. Validate `step_mm` and `max_steps`. Load the bundle with `replay.load_bundle`. Read the
   specification, the stored scenario and the original manifest algorithm. A bundle that already
   contains `reduction.json` or `reduction-ledger.json` is refused.
2. Build the magnitude grid from `abs(offset_mm)`. Map each magnitude back to the stored sign;
   zero is written as `0.0`. The angle stays at the stored angle. `SearchSpace.scenario` validates
   every candidate against the declared bounds.
3. Create an in-memory ledger with budget `max_steps` and one `SearchEvaluator` with retries off.
   For each magnitude in increasing order, call `evaluator.evaluate(scenario, use_cache=False)`.
   This reserves one credit and one native query, calls the injected measure once and stores the
   result. Append a `ReductionStep`. A `BudgetExhausted` becomes `ReductionError` and no reduced
   case is written. A result with `native_error` or no measured distance becomes `ReductionError`
   and no reduced case is written.
4. Stop at the first `violated` result. The previous step, when present, is the next smaller step
   and must not be `violated`. If the first violating magnitude is the stored magnitude, report
   `already_minimal`. If the stored offset is zero, the grid has one point and the same rule
   applies. If no point violates, the stored counterexample does not reproduce: fail closed.
5. Write `reduction.json` and `reduction-ledger.json` into the bundle through
   `evidence.write_bundle(..., replace=True)`. The reduced scenario is the first violating point.
   The writer re-renders the report and the manifest, and the manifest hashes cover both new
   files.

## Correctness properties

Written for the Kiro IDE Correctness workflow and reviewed in this session. Each property has an
ordinary Hypothesis test outside Kiro.

**Property 1: The reduced case violates and the next smaller step does not.** For any stored
counterexample on the fixture, step and budget that completes, the reduced scenario re-measures as
`violated` with a distance below `minimum_clearance_mm - ambiguity_band_mm`, and the recorded next
smaller step, when present, has a verdict other than `violated`. **Validates: Requirements CRD-01,
CRD-03**

**Property 2: Every step is charged exactly once.** For any completed reduction, the number of
ledger entries with one credit and one native query equals the number of recorded steps and the
evaluator's native call count, the ledger budget equals the step budget, and credits never exceed
it. **Validates: Requirement CRD-02**

**Property 3: The grid is deterministic and ends at the original.** For any original magnitude and
step, two calls produce the same grid; the grid starts at zero, increases by the step, ends at the
original magnitude exactly once, and no value leaves the declared offset bounds. **Validates:
Requirements CRD-01, CRD-03**

**Property 4: A reduced bundle replays and an old bundle stays valid.** For any bundle written by
the reducer, `replay.load_bundle` validates the base files plus the two optional files and a fresh
measurement matches the stored reduced verdict and distance within 1e-5 mm. A bundle written
without a reduction loads with the same result as before this feature. **Validates: Requirement
CRD-05**

**Property 5: A budget stop, kernel failure or non-reproducing counterexample writes no reduced
case.** For any failure before the first violating step, the call raises `ReductionError`, the
original `scenario.json`, `result.json` and manifest stay byte-identical, and no reduction file
appears. **Validates: Requirements CRD-02, CRD-04**

**Property 6: A tampered reduction file is rejected before the kernel.** For any edit to
`reduction.json` or `reduction-ledger.json`, or a manifest that lists an unknown extra file,
`replay.load_bundle` raises before the measure function is called. **Validates: Requirement
CRD-05**

### Correctness review

Reviewed in Kiro IDE 1.5.49 on 2026-12-02 (issue 13). The issue's property is property 1. Kept it,
with the next smaller step allowed to be `indeterminate` inside the ambiguity band, because the
frozen decision rule gives no verdict there and the issue says "within the ambiguity band". Added
property 2 because the ledger is the only evidence that a step was measured once. Added property 3
because a grid that skipped the original could call a non-minimal case minimal. Added property 4
because the bundle format change must not invalidate existing evidence. Added property 5 because a
failed reduction must leave the original bundle untouched. Added property 6 because a manifest
hash only helps when replay checks the optional files too. Property 1 is stated over a fresh
measurement, not over the stored verdict, so a written `violated` field cannot make it pass.

## Testing strategy

- `tests/test_reduce.py` (fast): the grid, strict budget and step validation, the 45 degree,
  -1.2 mm fixture case with a perfect kernel, the recorded steps and next smaller step, ledger
  accounting, already minimal cases, budget and kernel failures, no write on failure, the reduction
  record seal, the CLI text and JSON, old-bundle replay compatibility, optional-file hash checks,
  and properties 1, 2, 3, 5 and 6 with injected measurements.
- `tests/test_reduce_native.py` (native): a real-kernel reduction of the search bundle, a
  fresh-process `arena reduce` and `arena replay` on the reduced bundle with a socket guard, and
  property 4.
- `tests/test_repo_contract.py`: the new spec directory is part of the required spec set.
- Mutation check: `CR` mutants in `scripts/mutation_check.py`, run with `--only 'CR[0-9]+'`.

## Decisions

- The step grid starts at zero and ends at the original magnitude. A grid anchored only to the
  original offset would need a special case for an offset smaller than the step and could step
  outside the bounds. Zero anchoring gives every reduction the same next-smaller meaning.
- A reduction rewrites the bundle it names. `reduction.json` keeps the original scenario and
  result, so no evidence is lost, and `arena replay BUNDLE` checks the reduced case immediately.
  Refusing to overwrite would leave the reduced case in a second directory and make the command
  name ambiguous. Re-running on a reduced bundle is refused.
- The reduction ledger is an in-memory `SearchLedger` during the run and is written as
  `reduction-ledger.json` on success. Its budget is the step budget. A failed run leaves no
  reduction file; the CLI names the failed step and the error.
- Retries are off. Search owns retries for a search campaign; a reduction is a short deterministic
  measurement sequence, and a failed query is a reason to stop rather than to spend more credits.
- The reduced verdict is a measured verdict, never a copied one. The writer receives the
  `ClearanceResult` of the first violating step and `typed_verification` rebuilds the result.
- No requirement, bound or tolerance changes. The 1.5 mm requirement, the 1e-5 mm oracle
  tolerance, the 1e-5 mm ambiguity band and the 1e-5 mm replay tolerance keep their values.