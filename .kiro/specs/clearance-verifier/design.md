# Design Document

## Overview

B0 measures one pair of cylinders with the OCCT kernel and judges the gap against a 1.5 mm requirement. Three independent paths meet in `verify.py`: the geometry in `fixture.py`, the kernel query in `native.py`, and the analytic formula in `oracle.py`. The verdict is fail-closed: only a completed query that agrees with the oracle can produce `satisfied`. The command line runs the kernel query in a supervised worker process by default (`worker.py`) and in its own process with `--in-process`.

## Architecture

```mermaid
flowchart LR
    CLI["cli.py: verify, sweep, doctor"] --> V["verify.py: evaluate, sweep"]
    V -->|"default measure"| W["worker.py: spawned child, JSON over a pipe"]
    V -->|"--in-process"| M["verify.measure_scenario"]
    W --> M
    M --> F["fixture.py: build pin, obstacle"]
    F --> N["native.py: BRepExtrema_DistShapeShape"]
    O["oracle.py: analytic gap"] --> V
    N --> V
    V --> CLI
```

Module jobs are listed in `.kiro/steering/structure.md`. Covers CV-01 to CV-10.

## Components and interfaces

- `oracle.reference_clearance_mm(q_deg, delta_mm, nominal_radius_mm=46.0)`: planar centre distance minus 4.0. Rejects booleans, strings, NaN, infinity and out-of-bounds values. Imports only `math`. Covers CV-03 and CV-05.
- `fixture.build_pin(q_deg)` and `fixture.build_obstacle(delta_mm, nominal_radius_mm=46.0)`: build123d `Solid.make_cylinder` solids on `Plane.XY`, placed with `Location` and rotated about `Axis.Z`. Each refuses an out-of-domain value with `FixtureError` before it builds anything. `fixture.check_cylinder(...)` confirms validity, volume, the z interval, the x and y widths and the centre against first-principles values, and raises `FixtureError` on a mismatch. Covers CV-01.
- `native.measure_distance(a, b)`: refuses an empty shape (`empty_shape`) and an invalid shape (`invalid_shape`), then constructs `BRepExtrema_DistShapeShape`, sets the MIN flag, calls `Perform()`, requires `IsDone()` and `NbSolution() >= 1`, reads `Value()`, the first witness pair and the inclusion flag `InnerSolution()`, and rejects a non-finite or negative result. Every failure raises `NativeQueryError` with a reason code (`empty_shape`, `invalid_shape`, `kernel_exception`, `kernel_not_done`, `kernel_no_solution`, `kernel_non_finite`, `kernel_negative_distance`). `NativeMeasurement` and the error types live in `kernel_types.py`, which imports no CAD library. Covers CV-02 and CV-06.
- `verify.Scenario`: frozen pydantic model with `extra="forbid"`, strict mode and revalidation on every use, so a `model_construct` instance with an out-of-domain value is refused. `angle_deg` and `offset_mm` are finite numbers inside the fixture bounds. `verify.evaluate(scenario, measure=verify.measure_scenario)` returns a `ClearanceResult`. The `measure` argument is the injection point: the command line passes `CadWorker.measure` by default, and the failed-query tests pass a function that raises. Covers CV-04 to CV-06.
- `verify.classify_clearance(distance_mm, *, agrees, relation, settings=None)`: the decision rule that returns the verdict and the reason codes. Covers CV-04.
- `verify.sweep(angles, offsets, measure=...)`: evaluates the full grid and aggregates the campaign conclusion into a `SweepResult`. Covers CV-08.
- `cli.main(argv)`: `verify`, `sweep` and `doctor`, each with `--json`; `verify` and `sweep` also take `--in-process`. Covers CV-09.

## Data models

`ClearanceResult` (frozen): `scenario`, `fixture` (`rotating_pin_v1`), `requirement` (text such as `pin-obstacle gap >= 1.5 mm`), `checked_pair` (`["pin", "obstacle"]`), `minimum_clearance_mm`, `minimum_distance_mm` (null on failure), `reference_distance_mm`, `abs_difference_mm` (null on failure), `relation`, `requirement_verdict`, `reason_codes`, `witness_points_mm` (null on failure), `native_error` (null on success, otherwise the failure code), `native_detail` (null on success, otherwise printable ASCII cut to 200 characters) and `settings` (the three named constants). A validator recomputes the verdict, the reason codes, the relation and the difference from the stored fields, so a result that was edited or built by hand cannot disagree with itself.

`SweepResult` (frozen): `checked_pair`, `sampled` (always true), `angles_deg`, `offsets_mm`, `points_evaluated`, `violated`, `indeterminate`, `satisfied`, `minimum_measured_distance_mm`, `campaign_conclusion`, `scope_statement`, `results` and `settings`. A validator checks the counts, the conclusion and the grid against the results.

The JSON output of `verify` is the `ClearanceResult` plus `environment` (python, build123d, cadquery-ocp-novtk and tolerance-arena versions) and `scope_statement`. The JSON output of `sweep` is the `SweepResult` plus `environment`. The JSON output of `doctor` holds `ok`, `environment`, `capabilities`, `measurements`, `relation_policy`, `not_advertised` and, when a worker was checked, a `worker` block with `start_method`, `deadline_s`, `terminate_grace_s` and `kill_wait_s`.

Named settings, kept separate on purpose: `MINIMUM_CLEARANCE_MM = 1.5`, `ORACLE_TOLERANCE_MM = 1e-5`, `AMBIGUITY_BAND_MM = 1e-5`. The `Settings` model carries them and requires the band to be smaller than the requirement. The 1e-5 candidates are checked against the observed kernel error in `docs/progress.md`.

## Verdict table

| Native query | Oracle agreement | d (mm) | Relation | Verdict | Reason code |
|---|---|---|---|---|---|
| failed | n/a | none | unknown | indeterminate | `kernel_query_failed` |
| solid does not match the fixture | n/a | none | unknown | indeterminate | `fixture_check_failed` |
| done | n/a | not finite | any | indeterminate | `implausible_distance` |
| done | disagrees | any | any | indeterminate | `native_reference_mismatch` |
| done | agrees | < 1.5 - ε | separated or unknown | violated | `clearance_below_minimum` |
| done | agrees | [1.5 - ε, 1.5 + ε] | separated | indeterminate | `within_ambiguity_band` |
| done | agrees | > 1.5 + ε | separated | satisfied | none |
| done | agrees | > 1.5 + ε | unknown | indeterminate | `relation_unclassified` |

Relation is `separated` when d exceeds the comparison tolerance and the kernel's inclusion flag (`InnerSolution()`) is false. Otherwise it is `unknown`, because B0 has no intersection or containment classifier. A positive boundary distance with inclusion evidence is never `separated` by assumption. A `violated` verdict also carries `relation_unclassified` when the relation is `unknown`. A failed query carries the specific failure code in `native_error` (for example `invalid_shape` or, from the worker, `worker_timeout`). The `implausible_distance` row is reachable through `classify_clearance`: a completed query cannot produce a non-finite distance, because `NativeMeasurement` refuses one. Covers CV-04 and CV-06.

## Error handling

- Invalid scenario: `InvalidScenario` before any CAD work. The CLI prints the reason to standard error and exits 2. Covers CV-05.
- `NativeQueryError` (including every `worker_*` code the supervisor raises) becomes an indeterminate result with reason code `kernel_query_failed`. `FixtureError` becomes an indeterminate result with reason code `fixture_check_failed`. Neither is an exception the caller can swallow into a pass. Covers CV-06.
- A sweep with an empty or out-of-domain grid raises before evaluating anything. Covers CV-08.
- Aggregation: any `violated` gives `failure_found`. Otherwise any `indeterminate` gives `inconclusive`. Otherwise at least one `satisfied` gives `no_failure_found` with the sampled-scope statement. An empty campaign raises `ValueError`.
- An unexpected exception in the CLI prints `error: <class>: <message>` and exits 2.

## Correctness properties

Written for the Kiro IDE Correctness workflow. Reviewed in Kiro IDE 1.5.49 on 2026-12-02 (issue 2); see `docs/KIRO_USAGE.md` rows K02 and K06.

**Property 1: Rigid-transform invariance.** For any valid scenario and any rigid transform applied to both solids, the native distance equals the untransformed distance within 1e-5 mm. **Validates: Requirement CV-07**

**Property 2: Kernel agrees with the oracle.** For any valid scenario, the native distance equals the oracle gap within 1e-5 mm. **Validates: Requirements CV-02, CV-03**

**Property 3: Failure never passes.** For any scenario and any measurement function that raises `NativeQueryError` or `FixtureError`, the verdict is `indeterminate` and never `satisfied`. **Validates: Requirements CV-05, CV-06**

**Property 4: Verdict follows the gap.** For any finite distance d and tolerance settings, `classify_clearance` returns `indeterminate` when kernel and oracle disagree. With agreement it returns `violated` below 1.5 - ε, `satisfied` above 1.5 + ε with a `separated` relation, and `indeterminate` otherwise. **Validates: Requirement CV-04**

**Property 5: Sweep aggregation.** For any non-empty list of scenario verdicts, the conclusion is `failure_found` if any is `violated`, else `inconclusive` if any is `indeterminate`, else `no_failure_found`. **Validates: Requirement CV-08**

**Property 6: Out-of-domain input is rejected.** For any angle outside 0 to 90 or offset outside -1.2 to +1.2, or any non-numeric or non-finite value, validation fails. **Validates: Requirement CV-05**

**Property 7: The gap grows with the offset.** For any angle q in 0 to 90 degrees and offsets d1 < d2 in -1.2 to +1.2 mm, the gap at d1 is at most the gap at d2. The obstacle centre radius 46 + d stays above 40 mm, so the planar centre distance grows with it. **Validates: Requirements CV-01, CV-02, CV-03**

**Property 8: Failure survives a larger grid.** For any non-empty grids G and G' with G a subset of G', `failure_found` on G implies `failure_found` on G'. **Validates: Requirement CV-08**

## Testing strategy

- Oracle tests need no kernel: known values 2.0 and 0.8 mm, bounds, type rejection.
- Native tests carry the `native` marker and run under `scripts/check-geometry.sh` with a hard timeout.
- Verdict tests inject a failing `measure` to prove a failed query cannot pass, and use delta = -0.5 mm, where the true gap is exactly 1.5 mm, to hit the ambiguity band with the real kernel.
- CLI tests run `python -m tolerance_arena.cli` in a subprocess and check exit codes and JSON.
- Mutation check before the checkpoint: remove each guard once and confirm a named test fails. `scripts/mutation_check.py` holds the mutants; `docs/progress.md` records the latest run.
- `tests/test_repo_contract.py` guards the `.kiro` tree, the license hash and traceability. Covers CV-10.

## Decisions

- Direct OCP query (ADR-003): build123d 0.13.0 `Shape.distance_to` returns `Value()` without checking `IsDone()`, so it cannot signal a failed query.
- Pydantic strict types reject booleans and strings without coercion.
- The CLI uses `argparse`. Typer waits for a command set that needs it.

## Implemented, not yet in the Kiro spec workflow

The supervised CAD worker (`worker.py`), `arena doctor` (`doctor.py`) and the failure analyst (`agents/`) are implemented and tested, and this design has no component text or correctness property for them yet. Issue #27 assigns that work to the Kiro IDE, which writes the new requirements (CV-11 to CV-13) and properties through its spec workflow. Until then `docs/progress.md` records what these parts do and what was measured.
