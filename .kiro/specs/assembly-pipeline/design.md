
# Design Document

## Overview

Issue 53 adds an adapter in `src/tolerance_arena/assembly/` that feeds an assembly to the existing
verify, search, ledger, evidence, replay and report code. The adapter supplies three things the pin
path keeps in constants: the measurement function, the scenario domain and the checked pair.

Reading the existing code gave four facts that shape the design.

1. `verify.Scenario` fixes its bounds in the field types (`Angle` 0 to 90, `Offset` plus or minus
   1.2), `verify.ClearanceResult` and `verify.SweepResult` fix `fixture`, `CHECKED_PAIR` and an
   oracle consistency check (`reference_clearance_mm`), and `SearchSpace.__post_init__` refuses
   bounds outside the fixture domain. None of these can take another domain without an edit.
2. `search.run_search`, `SearchEvaluator` and `ledger.SearchLedger` do not care what a scenario is,
   except through `verify.Scenario`, `verify.evaluate` and `verify.ClearanceResult.model_validate`.
   The ledger stores a result as a plain dict.
3. `models.VerificationResult`, `QueryResult`, `ConstraintResult` and `Scope` are generic: any pair
   name, any threshold. `Scope` already refuses a whole-assembly safety claim.
4. `replay.load_bundle` and `evidence.Manifest` require exactly the pin evidence files, and
   `_check_replay_policy` pins the fixture and the template. An assembly bundle is refused by the
   pin loader today, which is the behaviour AP-07 wants and must be kept.

The pin constants are not edited (AP-01). The assembly path gets sibling types where a pin type
hardwires the fixture, and additive keyword seams where the algorithm is already generic.

## Architecture

```mermaid
flowchart LR
  CLI[arena assembly ...] --> AD[assembly/adapter.py]
  AD --> LD[sidecar + STEP loader #50]
  AD --> MS[pose + measure #51]
  AD --> CTX[AssemblyContext: domain, pair, requirement]
  CTX --> EV[assembly/results.py: evaluate, sweep]
  EV --> CL[verify.classify_clearance]
  AD --> SR[search.run_search with injected evaluator]
  SR --> LG[ledger.SearchLedger]
  SR --> BN[assembly/bundle.py]
  BN --> PV[provenance.json: hashes or family version]
  BN --> RP[assembly/replay.py]
  BN --> RE[assembly/report.py]
```

Dependency rule: `assembly/results.py`, `bundle.py`, `replay.py` and `report.py` import no CAD
library and no agent runtime. Only `adapter.py` reaches the kernel through #51, so replay of a
refused bundle fails before any kernel module loads.

## Components and interfaces

New modules (all under `src/tolerance_arena/assembly/`, none of them in the files owned by issues
50 and 51):

- `context.py`: `AssemblyContext`, a frozen dataclass built from a `types.Assembly`. It holds the
  checked pair, the requirement minimum, the joint (kind, unit, range), the deviation range and the
  assembly id. `scenario(q, delta)` validates and returns an `AssemblyScenario` or raises
  `InvalidScenario`. It never clamps (AP-03).
- `results.py`: `AssemblyScenario`, `AssemblyClearanceResult`, `AssemblySweepResult`, `evaluate`
  and `sweep`. They reuse `verify.Settings`, `verify.classify_clearance`, `verify.aggregate_conclusion`,
  `verify.adjacent_spacing`, `verify.spacing_text` and `verify.printable_ascii`, so the decision rule
  and the band are the same code (AP-02, AP-04, AP-05).
- `adapter.py`: `load(source)` returns an `AssemblyHandle` holding the `Assembly`, its provenance,
  the `AssemblyContext` and `measure(scenario) -> NativeMeasurement`. It is the only module that
  imports #50 and #51.
- `provenance.py`: `Provenance` (kind `sidecar` or `family`), `capture(handle)` and
  `recheck(provenance, base)`. The recheck re-hashes the live files and compares the family
  version (AP-07, AP-08).
- `bundle.py`: `write_bundle` and `load_bundle` for the assembly bundle kind (AP-07, AP-08).
- `replay.py`: `replay_bundle` (AP-08).
- `report.py`: `build_document` for an assembly bundle (AP-09).
- `commands.py`: the five subcommands and their exit codes (AP-10).

Additive seams in existing files, each with a default that reproduces today's path exactly:

- `search.SearchSpace`: optional `limits` argument (default: the fixture domain). The existing
  check "bounds leave the fixture domain" compares against `limits`. `from_spec` is unchanged.
  `SearchSpace.scenario` and `contains` call an injected `validate` (default `verify.validate_scenario`
  and `verify.Scenario`).
- `search.SearchEvaluator` and `run_search`: optional `evaluate`, `scenario_type` and `result_type`
  arguments (default `verify.evaluate`, `verify.Scenario`, `verify.ClearanceResult`). The scope
  statement in `run_search` names the pair from an optional `pair_label` argument (default
  `pin/obstacle`) and keeps the default text byte for byte.
- `report`: the rendering of sections to Markdown and HTML is split into `render_sections_markdown`
  and `render_sections_html`; `render_markdown` and `render_html` call them with the same sections.
  The pin output must stay byte-identical (property 1).

No other existing file changes, except one registration call in `cli.py` and the spec name list in
`tests/test_repo_contract.py`.

### Assumptions about issues 50, 51 and 52, checked against the code in phase 2

Checked on 2026-12-02 against `assembly/sidecar.py`, `step_import.py`, `cli.py`, `pose.py`,
`measure.py`, `families.py` and `references.py` at commit f595f7d. "Right" means the code matches the
phase 1 text. The corrected text is in the last column.

| ID | Phase 1 assumption | Result | What the code has |
|---|---|---|---|
| A1 | The loader exposes the SHA-256 of the sidecar and of each STEP file. | Right | `sidecar.load_assembly_detailed(path, reader=None)` returns `LoadedAssembly(assembly, parts, sidecar_sha256)`; each `LoadedPart` has `id`, `file`, `sha256`. The sidecar itself pins each STEP hash and the loader refuses a mismatch with `SidecarError("parts[i].step.sha256", ...)` before it reads any STEP file. |
| A2 | One error type for a bad STEP file. | Wrong | Two types: `sidecar.SidecarError(field, reason)` and `step_import.StepImportError`. Both are an input refusal (exit 2), not a measurement failure. |
| A3 | `pose.place` raises `AssemblyError` out of range. | Right, narrower | It raises `pose.PoseError`, a subclass of `AssemblyError`. Signature `place(assembly, part, q, delta) -> motion.Transform`. |
| A4 | `measure` returns a `NativeMeasurement` with an inclusion flag. | Wrong | `measure.PoseMeter(assembly).measure(q, delta)` returns `PoseMeasurement(parts, q, delta, distance_mm, point_on_first_mm, point_on_second_mm, overlap)`, with `overlap` true exactly when the distance is 0. It raises `NativeQueryError` on a failed query and `PoseError` for a refused pose. The relation is therefore `separated` when `overlap` is false and the distance exceeds the oracle tolerance, else `unknown`. |
| A5 | The kernel runs in a supervised worker. | Right | Always: `PoseMeter` starts a spawned child under a deadline (default 10 s). There is no in-process mode, so no `--in-process` flag exists for the assembly commands. `PoseMeter.close()` must be called. |
| A6 | `assembly/cli.py` owns an `arena assembly` group and offers a hook. | Wrong in detail | `assembly/cli.py` has its own `_parser()` with `validate` and `inspect` and a `main(argv, *, reader=None)`. `tolerance_arena/cli.py` hands every `arena assembly ...` call to it. The five commands are added there: `_parser()` calls `commands.add_parsers` and `main` dispatches to `commands.run`. `tolerance_arena/cli.py` is not edited. |
| A7 | A family registry with a reference and a planted case. | Right, names differ | `families.family(id)` returns `Family(id, version, summary, joint_kind, joint_limit, parameters)`; `build(id, params) -> Assembly`; `validate_params`; `reference_distance(id, params, q, delta)` for all three families; `planted(id) -> Planted(family_id, params, minimum_mm, adverse_delta_mm, grid_q, interior_q)`. There is no `reference_gap_mm`. All three families have an analytic reference, so `remeasure` applies to STEP sidecars only. |
| A8 | The family version follows the geometry. | Not guaranteed | The version is the constant string `"1"` in each `Family`. A test pins it to `docs/assembly-families.md`, but nothing ties it to the geometry. Stays a recorded limit. |
| A9 | STEP paths are relative to the sidecar directory. | Right | `sidecar.resolve_part_path(folder, relative, field)` resolves them and refuses an escape. |
| A10 | (new) `families` can be imported without the kernel. | Wrong | `families.py` imports `build123d` at import time. Importing it does not run a query, but the claim "replay of a refused bundle loads no CAD module" is dropped; the property is that the measure function is not called. |
| A11 | (new) A STEP sidecar for the acceptance chain exists. | Partly | `fixtures/assembly/hinge.assembly.yaml` (pin and block) is a real sidecar. `assets/step-samples/` holds STEP files and truth files but no sidecar. The chain test writes a sidecar over STEP files exported from the planted family parts, so its planted violation has a closed-form value. |

Changes to the design caused by the check:

- The assembly measure function wraps `PoseMeter`, not a `NativeMeasurement` producer (A4).
- A family is chosen on the command line with `--family ID` and either `--planted` or one
  `--param NAME=VALUE` per parameter, because `validate_params` needs every parameter (A7).
- `remeasure` (AP-04.3) is a second query in a second, independent `PoseMeter` child process. The
  same child answering twice would agree by construction.
- `result.json` is the stored `AssemblyClearanceResult`, not a `models.VerificationResult`. That
  model needs a `MechanismSpec` policy hash and a `models.Scenario`, which an assembly has no
  equivalent of, and it adds no number the assembly result lacks. The manifest `policy_hash` is the
  SHA-256 of `specification.json` and `design_hash` is the SHA-256 of `provenance.json`.
- The default search budget is 100 evaluations (the pin default is 500; 100 is enough for the
  diagnostics plus a sample, and a run with a real kernel stays short).

## Data models

`AssemblyScenario`: `joint_value` (degrees for revolute, mm for prismatic) and `deviation_mm`,
frozen, strict, built only by `AssemblyContext.scenario`. It is revalidated whenever it is used, as
`verify.Scenario` is. A scenario built around the context cannot reach the measure function.

`AssemblyClearanceResult`: the fields of `ClearanceResult`, with these differences. `fixture` is
replaced by `assembly_id`. `checked_pair` is a pair of part ids. `reference_distance_mm` is the
analytic reference when the family has one, else the independent second measurement, and
`reference_source` is `analytic` or `remeasure`. The validator recomputes the verdict, the reason
codes and the relation from the stored fields through `classify_clearance`, as the pin result does.
`requirement` is `"{part}-{part} gap >= {minimum:g} mm"`.

`AssemblySweepResult`: the fields of `SweepResult` with the same validator rules (grid order,
counts, minimum, conclusion, `Sampled grid only` prefix, `spacing` in the statement).

`Provenance` (file `provenance.json`):

```
{"kind": "sidecar", "assembly_id": ..., "sidecar": {"path": ..., "sha256": ...},
 "step_files": {"<part id>": {"path": ..., "sha256": ...}}, "loader": {"name": ..., "version": ...}}
{"kind": "family", "assembly_id": ..., "family": {"id": ..., "version": ..., "parameters": {...}}}
```

Assembly bundle files: the pin names for `specification.json` (the normalized assembly document),
`scenario.json`, `result.json` (the stored `AssemblyClearanceResult`),
`counterexample.json`, `events.jsonl`, `report.md`, plus `provenance.json` and `manifest.json`. The
manifest has `kind: "assembly"` and lists all evidence files including `provenance.json`. The pin
loader requires exactly its own file set, so it refuses this bundle, and the assembly loader
requires `kind: "assembly"`, so it refuses a pin bundle (AP-07.5).

The scenario names the joint value `q` (degrees for revolute, mm for prismatic). The search code reads the names `angle_deg` and `offset_mm` from a scenario, so `AssemblyScenario` offers them as read-only aliases of `q` and `delta_mm`. The unit comes from the assembly document and the report prints it from there. This is a naming limit of the search code, recorded in Decisions.

Replay policy (inside `counterexample.json`): the pin `ReplayPolicy` fields minus `fixture`,
`template_id` and `template_version`, plus `assembly_id` and the requirement. `distance_tolerance_mm`
stays 1e-5. Unlike the pin counterexample, which binds only the specification and scenario hashes,
the assembly counterexample binds the SHA-256 of every evidence file (specification, scenario,
result, provenance, events, report). A manifest recomputed after a file change therefore no longer
agrees with the counterexample, and replay refuses (AP-08.3).

## Correctness properties

Written for the Kiro IDE Correctness workflow. Each has an ordinary Hypothesis or pytest test
outside Kiro. A property is derived from the requirement it names and fixed against that
requirement when the two disagree.

**Property 1: The pin commands print the same bytes.** For each pin command and a fixed set of
arguments (verify at three poses, sweep on the four-point grid, search with seeds 1 to 3 and a
budget of 12 on a stubbed measure, report of a stored bundle in both formats), the standard output
and the exit code equal the output stored before the first source change. **Validates:
Requirements AP-01, AP-09, AP-10**

**Property 2: The pin domain does not move.** For any angle outside 0 to 90 or offset outside plus
or minus 1.2, `verify.validate_scenario` raises, in a process that has also built an assembly
context with a wider range. **Validates: Requirement AP-01**

**Property 3: A scenario outside the declared range is refused, never clamped.** For any joint
value or deviation outside the declared range of a generated assembly context, and for NaN,
infinity, booleans and text, `AssemblyContext.scenario` raises and the measure function is not
called. A request the evaluator refuses is a rejected ledger entry with no credit and no native
query, and a search never proposes a candidate outside the ranges (property 5). **Validates:
Requirement AP-03**

**Property 4: Credits spent never exceed the budget, and native queries equal measure calls.** For
any positive budget, seed and strategy on an assembly with a stub measure, the credits in the ledger
are at most the budget, and the ledger native-query total equals the number of calls the stub
counted. **Validates: Requirement AP-06**

**Property 5: One seed gives one candidate sequence, inside the bounds.** For any strategy, seed and
budget, two runs on the same assembly propose the same candidates in the same order, and every
candidate lies inside the declared joint and deviation ranges. **Validates: Requirements AP-03,
AP-06**

**Property 6: Every finding re-measures as violated.** For any finding in an outcome, a fresh
measurement of its scenario gives `violated`, and a candidate whose confirmation does not violate is
not a finding. **Validates: Requirement AP-06**

**Property 7: The verdict follows the decision rule.** For any finite distance, requirement minimum
and relation, `AssemblyClearanceResult` is `violated` only below minimum minus band, `satisfied` only
above minimum plus band with a separated relation and an agreeing reference, and `indeterminate`
otherwise. A failed query, a non-finite distance and a reference mismatch are `indeterminate`,
including a mismatch at a distance below the minimum, because the pin rule checks agreement first.
The result built from these inputs equals the verdict that `classify_clearance` returns for the
same inputs. **Validates: Requirements AP-02, AP-04**

**Property 8: A sweep is its grid.** For any valid angles and offsets, the results are the
joint-major product in order, the counts add up to the point count, the conclusion equals
`aggregate_conclusion` of the verdicts, and one invalid point refuses the grid before any measure
call. **Validates: Requirement AP-05**

**Property 9: A bundle of an assembly replays to the same verdict offline.** For a bundle written
from a violated stub measurement of a generated assembly, replay in the same process with the same
stub returns `match`, the stored verdict and a distance within 1e-5 mm. For the real family and the
real STEP sidecar, a fresh process running `arena assembly replay` prints `match` and the process
has imported no agent runtime, model client or network client. **Validates: Requirements AP-07,
AP-08**

**Property 10: One changed byte makes replay refuse, before any measurement.** For any single byte
changed in a STEP file, in the sidecar or in a bundle file, and for a changed family version,
`load_bundle` or `provenance.recheck` raises with the reason (file name, or the recorded and the
current version), and the measure function is not called. For a bundle file changed and the manifest
alone recomputed, the counterexample hashes of the evidence files (below) still refuse it. A bundle
resealed consistently in every document is outside this property by AP-08.3; for it the property
is that replay re-measures and a different verdict or distance reads as a mismatch.
**Validates: Requirements AP-07, AP-08**

**Property 11: A bundle is refused by the wrong loader.** An assembly bundle is refused by the pin
loader and a pin bundle by the assembly loader, each with a reason, and neither measures.
**Validates: Requirement AP-07**

**Property 12: Every number in a report comes from a stored record.** For any bundle, every numeric
value in the rows of `build_document` (not a scan of the page text, which would also match digits
inside hashes and ids) appears, with the same spelling, in `result.json`, `scenario.json`,
`specification.json`, `provenance.json`, `counterexample.json` or `manifest.json` of that bundle, and
the report of a changed bundle is refused. The Markdown and HTML pages are rendered from those same
rows. **Validates: Requirement AP-09**

**Property 13: The exit code follows `exit_code_for`, and a refused input exits 2.** For any verdict
or conclusion the command returns `exit_code_for` of it, and for any bad path, bad family id, both
or neither source, or refused bundle the command exits 2 and writes no bundle file. **Validates:
Requirement AP-10**

### Correctness review

Written by reading each property against its requirement. The Kiro IDE Correctness panel was not
reachable from this session (no tool reads it), so this review is the author's own and the panel
result is still pending; see the task log for AP-T01.

Changes made to the properties, each against the requirement:

- Property 3 first said a search records a rejected entry for an out-of-range candidate. AP-03.2
  says a search draws candidates only inside the ranges, so it never proposes one; only a direct
  evaluator request can be refused. The property now separates the two.
- Property 7 first said the verdict is `violated` below minimum minus band. AP-02.3 says the same
  decision rule as the pin, which checks agreement first, so a mismatch at a low distance is
  `indeterminate`. The property now says so and compares with `classify_clearance`.
- Property 9 first replayed in a fresh process with a stub, which a fresh process cannot hold. It
  now uses a stub in-process and the real kernel in a fresh process.
- Property 10 first covered any change including a manifest recomputed with the changed file. For
  the pin bundle that is not detectable for `events.jsonl` and `report.md`, which only the manifest
  hashes. AP-08.3 as first written over-claimed, and a requirement cannot demand what hashes cannot
  give. The requirement now separates a manifest-only recompute (refused, because the assembly
  counterexample binds every evidence file hash) from a fully consistent reseal (not detectable by
  hashes, decided by re-measurement). This is a change to the requirement, made because the
  original text could not be met by any implementation; the owner should confirm it.
- Property 12 first scanned the page text for numbers, which also matches digits inside hashes and
  ids. It now ranges over the numeric values of the document rows and over six stored records.
- AP-10.2 first mapped an indeterminate verdict to 0 or 1. `exit_code_for` returns 2 for it, so the
  requirement was corrected to the pin mapping, and property 13 follows it.
- Property 1 was added because AP-01 has no other check.

## Testing strategy

- Before any source change: capture the pin outputs of property 1 into `tests/data/` (stored
  files), run the capture twice to show it is stable, and commit them first (AP-T02).
- `tests/test_assembly_context.py`, `test_assembly_results.py`, `test_assembly_search.py`,
  `test_assembly_bundle.py`, `test_assembly_replay.py`, `test_assembly_report.py`,
  `test_assembly_commands.py`: stub measure functions, no kernel, in `check-fast.sh`.
- `tests/test_assembly_native.py`: one family and one STEP sidecar through the real kernel, the full
  chain (verify, sweep, search, replay offline, report), in `check-geometry.sh`. Skipped nowhere;
  a missing runtime fails closed.
- Property tests with Hypothesis for properties 3, 4, 5, 7, 8 and 10.
- Mutants for each guard under a new prefix `AS` in `scripts/mutation_check.py`, run with
  `--only 'AS[0-9]+'` and an absolute `--python` path.
- The three gates, with the `MIN_TESTS` floor raised for each gate that gains tests (AP-11). The
  chain output, the unchanged pin output, the gate output and the mutant run go into
  `docs/assembly-sidecar.md` and the K40 record in `docs/KIRO_USAGE.md` (AP-12).

## Decisions

- Sibling result types over editing the pin types. `ClearanceResult` and `SweepResult` check the
  oracle of the pin geometry in their validators and fix the fixture name and the pair. Making them
  generic would edit the pin path and risk AP-01. The assembly types share the decision rule, the
  settings and the aggregation by calling the same functions. The cost is two parallel model
  definitions; the golden test of property 1 and a test that both types classify the same distances
  alike keep them in step. Open question for the owner: issue 53 says "the same result types". This
  design reads that as the same verdicts, settings, ledger and bundle
  layout, not the same Python class.
- The measurement agrees with a reference or with a second measurement (AP-04.3). The pin rule says
  only a query that agrees with the oracle can be `satisfied`. A STEP assembly has no analytic
  oracle. Accepting a lone kernel distance would weaken REQ-02. The second measurement rebuilds the
  pose from the stored inputs and measures again inside the same measure call, so it adds no ledger
  query. It catches an unstable or non-deterministic placement but not a systematic kernel or
  loader error, and the result says `reference_source: remeasure`. This is stated in the report.
- A bundle binds the source files by hash and records the path (AP-07). Replay needs the source
  files next to the bundle or at the recorded path, and refuses to run without them. The alternative,
  copying the STEP files into the bundle, makes the bundle self-contained but large and copies
  third-party geometry. Not chosen; it can be added later behind a flag.
- Family replay trusts the family version string (A8). A family whose geometry changes without a
  version change replays on the new geometry. The design asks issue 52 for a version that follows
  the geometry and the parameter hash covers the parameters.
- The joint value of a prismatic joint is read by the search code as `angle_deg`. Renaming the search fields would edit the pin path. `AssemblyScenario` stores `q` and `delta_mm` and exposes the two aliases; the stored scenario, the result and the report use `q` and the unit.
- One credit per evaluation, a cache hit costs a credit, a rejected request costs none. These are
  the pin ledger rules and are not touched (AP-06.6).
