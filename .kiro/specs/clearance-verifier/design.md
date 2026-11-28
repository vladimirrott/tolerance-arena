# Design Document

## Overview

B0 measures one pair of cylinders with the OCCT kernel and judges the gap against a 1.5 mm requirement. Three independent paths meet in `verify.py`: the geometry in `fixture.py`, the kernel query in `native.py`, and the analytic formula in `oracle.py`. The verdict is fail-closed: only a completed query that agrees with the oracle can produce `satisfied`.

## Architecture

```mermaid
flowchart LR
    S["Scenario (validated)"] --> F["fixture.py: build pin, obstacle"]
    F --> N["native.py: BRepExtrema_DistShapeShape"]
    S --> O["oracle.py: analytic gap"]
    N --> V["verify.py: verdict rules"]
    O --> V
    V --> C["cli.py: text or JSON, exit 0/1/2"]
```

Module jobs are listed in `.kiro/steering/structure.md`. Covers CV-01 to CV-10.

## Components and interfaces

- `oracle.reference_clearance_mm(q_deg, delta_mm, nominal_radius_mm=46.0)`: planar centre distance minus 4.0. Rejects booleans, strings, NaN, infinity and out-of-bounds values. Imports only `math`. Covers CV-03 and CV-05.
- `fixture.build_pin(q_deg)` and `fixture.build_obstacle(delta_mm, nominal_radius_mm=46.0)`: build123d `Cylinder` solids, placed with `Rot` and `Pos`. `fixture.check_solid(...)` confirms validity, volume, bounding box and centre against first-principles values. Covers CV-01.
- `native.measure_distance(a, b)`: constructs `BRepExtrema_DistShapeShape`, sets the MIN flag, calls `Perform()`, requires `IsDone()` and `NbSolution() >= 1`, reads `Value()` and the first witness pair, and rejects non-finite or negative results with `NativeQueryError`. Covers CV-02 and CV-06.
- `verify.Scenario`: strict pydantic model, `extra="forbid"`, strict float or int fields. `verify.evaluate(scenario, measure=native.measure_pair)` returns a `ClearanceResult`. The `measure` argument is the injection point for the failed-query test. Covers CV-04 to CV-06.
- `verify.sweep(angles, offsets, measure=...)`: evaluates the full grid and aggregates the campaign conclusion. Covers CV-08.
- `cli.main(argv)`: `verify` and `sweep` with `--json`. Covers CV-09.

## Data models

`ClearanceResult` (frozen): `scenario`, `checked_pair` (`["pin", "obstacle"]`), `minimum_clearance_mm`, `minimum_distance_mm` (null on failure), `reference_distance_mm`, `abs_difference_mm`, `relation`, `requirement_verdict`, `reason_codes`, `witness_points_mm`, `settings` (the three named constants), `environment` (python, build123d, OCP versions).

Named settings, kept separate on purpose: `MINIMUM_CLEARANCE_MM = 1.5`, `ORACLE_TOLERANCE_MM = 1e-5`, `AMBIGUITY_BAND_MM = 1e-5`. The 1e-5 candidates are checked against the observed kernel error in `docs/progress.md`.

## Verdict table

| Native query | Oracle agreement | d (mm) | Relation | Verdict | Reason code |
|---|---|---|---|---|---|
| failed | n/a | none | unknown | indeterminate | `kernel_query_failed` |
| done | disagrees | any | any | indeterminate | `native_reference_mismatch` |
| done | agrees | < 1.5 - ε | separated or unknown | violated | `clearance_below_minimum` |
| done | agrees | [1.5 - ε, 1.5 + ε] | separated | indeterminate | `within_ambiguity_band` |
| done | agrees | > 1.5 + ε | separated | satisfied | none |
| done | agrees | > 1.5 + ε | unknown | indeterminate | `relation_unclassified` |

Relation is `separated` when d exceeds the comparison tolerance and the kernel's inclusion flag (`InnerSolution()`) is false. Otherwise it is `unknown`, because B0 has no intersection or containment classifier. A positive boundary distance with inclusion evidence is never `separated` by assumption. A `violated` verdict also carries `relation_unclassified` when the relation is `unknown`. Covers CV-04.

## Error handling

- Invalid scenario: `InvalidScenario` before any CAD work. The CLI prints the reason and exits 2. Covers CV-05.
- `NativeQueryError`: becomes an indeterminate result, never an exception that the caller can swallow into a pass. Covers CV-06.
- A sweep with an empty or out-of-domain grid raises before evaluating anything. Covers CV-08.
- Aggregation: any `violated` gives `failure_found`. Otherwise any `indeterminate` gives `inconclusive`. Otherwise at least one `satisfied` gives `no_failure_found` with the sampled-scope statement.

## Correctness properties

Written for the Kiro IDE Correctness workflow. Native Kiro review of these is pending; see `docs/KIRO_USAGE.md`.

**Property 1: Rigid-transform invariance.** For any valid scenario and any rigid transform applied to both solids, the native distance equals the untransformed distance within 1e-5 mm. **Validates: Requirement CV-07**

**Property 2: Kernel agrees with the oracle.** For any valid scenario, the native distance equals the oracle gap within 1e-5 mm. **Validates: Requirements CV-02, CV-03**

**Property 3: Failure never passes.** For any scenario and any failing measurement function, the verdict is `indeterminate` and never `satisfied`. **Validates: Requirements CV-05, CV-06**

**Property 4: Verdict follows the gap.** For any distance d and tolerance settings, `classify` returns `violated` below 1.5 - ε, `satisfied` above 1.5 + ε with agreement, and `indeterminate` otherwise. **Validates: Requirement CV-04**

**Property 5: Sweep aggregation.** For any non-empty list of scenario verdicts, the conclusion is `failure_found` if any is `violated`, else `inconclusive` if any is `indeterminate`, else `no_failure_found`. **Validates: Requirement CV-08**

**Property 6: Out-of-domain input is rejected.** For any angle outside 0 to 90 or offset outside -1.2 to +1.2, or any non-numeric or non-finite value, validation fails. **Validates: Requirement CV-05**

## Testing strategy

- Oracle tests need no kernel: known values 2.0 and 0.8 mm, bounds, type rejection.
- Native tests carry the `native` marker and run under `scripts/check-geometry.sh` with a hard timeout.
- Verdict tests inject a failing `measure` to prove a failed query cannot pass, and use delta = -0.5 mm, where the true gap is exactly 1.5 mm, to hit the ambiguity band with the real kernel.
- CLI tests run `python -m tolerance_arena.cli` in a subprocess and check exit codes and JSON.
- Mutation check before the checkpoint: remove each guard once and confirm a named test fails.
- `tests/test_repo_contract.py` guards the `.kiro` tree, the license hash and traceability. Covers CV-10.

## Decisions

- Direct OCP query (ADR-003): build123d 0.13.0 `Shape.distance_to` returns `Value()` without checking `IsDone()`, so it cannot signal a failed query.
- Pydantic strict types, not manual checks, reject booleans and strings without coercion.
- The CLI uses `argparse`. Typer waits for a command set that needs it.
