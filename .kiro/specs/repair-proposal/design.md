# Design Document

## Overview

The repair-proposal layer is a controller, not a second verifier. It reuses `repair_policy.py` for
the frozen policy, allowed bindings, candidate validation and apply/undo ledger. It adds the
runtime that issue 16 owns: the frozen 90-case plan, the restricted proposal gateway, explicit
source screening, reserved paired evaluation, synchronized comparison data, and a sealed bundle
with offline replay.

The default design path stays unchanged at 46.0 mm. `verify.evaluate` and `measure_scenario` gain
an optional nominal obstacle radius defaulting to 46.0 mm. Existing calls produce the same
measurements and documents apart from the new field that names the design radius. Repair results
wrap a `ClearanceResult` with separate policy, design and evaluation identities, so an original
result cannot be reused as a candidate result.

## Architecture

```mermaid
flowchart LR
    P["repair_policy: frozen policy and bindings"] --> S["RepairCampaign"]
    X["confirmed source evidence"] --> S
    S --> V["freeze 90 cases before proposal"]
    V --> G["RepairGateway: scope, evidence, propose_revision"]
    G --> R["RepairProposal: pending review"]
    R -->|"explicit evaluate action"| C["ValidatedCandidate + source screening"]
    C -->|"explicit selection"| Q["reserved paired validation"]
    Q --> B["RepairComparison"]
    B --> E["sealed comparison bundle"]
    E --> O["offline replay: fresh original and candidate queries"]
    B -->|"separate controller action"| L["RevisionLedger apply / undo"]
```

## Components and interfaces

- `build_validation_cases(source, seed=20261201)`: the exact 57 grid cases, 32 Sobol cases and
  final source replay. `freeze_validation_plan(policy, source, seed=...)` requires the policy's
  frozen cases to equal these cases and returns a sealed `ValidationPlan`. `create_campaign(...)`
  freezes this plan before a proposal exists. Covers RP-01.
- `ValidationPlan`: schema version, source counterexample id, seed, generator configuration and
  versions, ordered `PlannedCase` values, both degree and radian forms, comparison case ids,
  attempts per design and `plan_hash`. `plan_hash` is recomputed on load. Covers RP-01.
- `ProposalReview` and `review_proposal`: binding ids, previous and proposed values, unit, bounds,
  controller-computed delta, fixed requirement, angle and offset bounds, advisory guard and source
  evidence. Validation uses `repair_policy.validate_candidate` as a pure check, then discards the
  unpersisted revision. Candidate creation happens only in `create_candidate` after the explicit
  evaluation action. Covers RP-02.
- `RepairProposal`: the typed `RepairCandidate`, controller-generated `proposal_id` and provenance
  `model` or `manual`. `edit_proposal` creates a manual candidate with the same source and policy
  identities. `RepairCampaign` is immutable; controller methods return an updated campaign.
- `agents/repair.py`: `RepairGateway` exposes `describe_problem`, `read_evidence` and
  `propose_revision`. The gateway stores only approved source results. `propose_revision` accepts
  exactly one binding change, a rationale and evidence ids, charges the budget first, and permits
  one accepted AI proposal per invocation. `run_repair_proposal` uses the existing direct-SDK
  factory and a scripted model in tests. Covers RP-03.
- Grounded explanations: result ids are resolved against source evidence. Evidence ids are removed
  from prose before numeric tokens are read. Every remaining number must equal a number stored in
  a source result. `agents.schemas.validate_analysis` also screens unsupported global claims.
  Covers RP-03.
- `evaluate_design(...)`: calls `verify.evaluate(..., nominal_radius_mm=R)` and returns a
  `RepairResult` with `result_id`, `evaluation_key`, policy hash, design revision id and hash,
  comparison case id, attempt id, scenario, verifier facts and the full `ClearanceResult`.
  `RepairMeasure` takes `(scenario, nominal_radius_mm)`. `worker_measure(worker)` adapts
  `CadWorker.measure`; the worker request gains an optional validated nominal radius defaulting to
  46.0 mm. Covers RP-04.
- `screen_source_case(campaign, measure, request_id=None)`: explicit candidate source evaluation.
  It creates the candidate first, checks the source counterexample id, charges at most one of eight
  screenings, and returns `SourceCaseComparison`. `source_case_fixed` follows only the candidate
  source verdict. A repeated request id returns the stored delivery. Covers RP-04 and RP-05.
- `RepairBudget`: cap 200, reservation 180, at most 8 source screenings and at most 20 optional
  evaluations. The reservation exists from campaign creation. Each dispatched attempt counts once;
  duplicate delivery does not count. Covers RP-05.
- `select_candidate(campaign)`: explicit selection after a source screening. `run_paired_validation`
  requires that selection and makes 90 original plus 90 candidate fresh calls. Each pair has one
  comparison case id and two design-specific attempt ids. Interruption is caught and stored. No
  full-plan rerun is allowed in the same campaign. Covers RP-05.
- `PairedValidation`: plan hash, execution state, stop reason, per-design `DesignValidation`
  summaries, pair rows, counts and advisory-guard state. A confirmed violation survives missing
  later cases; no missing or indeterminate case can produce `no_failure_found`.
- `comparison_document(campaign)`: both clearance curves, paired rows, source-case comparison,
  revision diff, fixed policy, result counts, budget and a geometry block with obstacle centres,
  displacement in CAD millimetres and `p_view = 0.001 * (x, z, -y)`. Covers RP-06.
- `write_bundle`, `load_bundle`, `replay_bundle`: `comparison.json`, `validation_cases.json` and a
  sealed `manifest.json`. The comparison contains every policy, revision, source, proposal, review,
  selection, result, budget, environment and model/tool metadata field needed for replay. Loading
  re-checks all hashes and re-derives the fixed plan from the source. Replay uses stored verifier
  facts to reproduce result ids, then fresh measurements for both designs and compares verdicts
  exactly and distances within 1e-5 mm. Covers RP-07.
- `apply_reviewed(ledger, campaign)` and `undo`: thin controller actions over
  `repair_policy.RevisionLedger`. Applying requires a completed comparison and returns a ledger;
  no model-facing path exists. Covers RP-08.

## Data models

The frozen plan document contains `schema_version`, `source_counterexample_id`, `seed`, generator
configuration and versions, `attempts_per_design: 90`, `cases` and `plan_hash`. Each case contains
`case_id`, `comparison_case_id`, `kind` (`grid`, `sobol` or `source_replay`), `angle_deg`,
`angle_rad` and `offset_mm`. The source replay can share a comparison case id with an equal grid
case but has its own case id and attempt ids.

A `RepairResult` wraps `ClearanceResult`:

```json
{
  "result_id": "res-<16 lowercase hex>",
  "evaluation_key": "<64 lowercase hex>",
  "policy_hash": "<64 lowercase hex>",
  "design_revision_id": "rev-<64 lowercase hex>",
  "design_hash": "<64 lowercase hex>",
  "comparison_case_id": "cmp-<16 lowercase hex>",
  "attempt_id": "attempt-<16 lowercase hex>",
  "scenario": {"angle_deg": 45.0, "offset_mm": -1.2},
  "verifier": [{"name": "python", "version": "..."}],
  "clearance": {"minimum_distance_mm": 1.6, "requirement_verdict": "satisfied"}
}
```

`evaluation_key` hashes the policy, design, canonical scenario, verifier facts and numerical
settings. `result_id` hashes that key. A repeated attempt has a new attempt id but the same
expected deterministic result id. Result ids never contain a model-written number.

`RepairComparison` holds the source-case comparison, paired validation, review and selection
records, both curves, budget and scope. `source_case_fixed` and `paired_validation` are separate
fields. `paired_validation.scope` is `declared_finite_validation_cases` and states that nothing
between cases or beyond the declared pair is checked.

## Error handling

- `RepairError`, `InvalidProposal`, `InvalidPlan`, `RepairBudgetExhausted`, `ReplayMismatch` and
  `NotReady` are explicit refusals. Invalid proposals and plans fail before a kernel call.
- A candidate with another policy, base revision or source counterexample is stale. An undeclared
  binding is unsupported. A real comparison with a binding other than the default obstacle radius
  is refused before dispatch because this issue adds no other editable geometry parameter.
- A failed native query remains an indeterminate `ClearanceResult` with no measured distance. It
  counts as a failed attempt and is never replaced by the oracle.
- A `KeyboardInterrupt` or controller stop during paired validation is caught, recorded as
  `interrupted`, and leaves missing counts. Completed results before it stay in the bundle.
- A bundle with a changed policy, plan, revision or cross-reference is rejected before replay.
  A resealed bundle whose stored measurements differ from fresh replay produces `matched: false`
  with per-case mismatches.

## Correctness properties

These are ordinary design properties for the CLI. They are not a Kiro IDE Correctness run.

**Property 1: The plan is fixed and complete.** For any source case, the frozen plan has 90 unique
attempt positions, 57 grid cases, 32 Sobol cases and one final source case, and any altered case or
plan hash is rejected. **Validates: Requirements RP-01, RP-02**

**Property 2: Proposal validation never dispatches geometry.** For any stale, unsupported,
out-of-range, non-finite, unchanged or wrongly typed edit, proposal validation raises and the
measure call count stays zero. **Validates: Requirements RP-02, RP-09**

**Property 3: Design identity separates results.** For any scenario and two different nominal
radii in [46,47], the original and candidate revision ids, evaluation keys and result ids differ,
while the policy hash and comparison case id stay equal. **Validates: Requirement RP-04**

**Property 4: Source-case truth is separate from paired validation.** For any candidate source
verdict, `source_case_fixed` is true exactly for `satisfied`, false exactly for `violated`, and
null otherwise; the candidate paired outcome still depends on all 90 paired cases.
**Validates: Requirements RP-04, RP-05**

**Property 5: The reservation cannot be spent by optional work.** For any sequence of at most 20
source screenings, 180 evaluations remain reserved; a ninth screening is refused, and a duplicate
request id leaves the used counts unchanged. **Validates: Requirement RP-05**

**Property 6: Missing and indeterminate cases never validate.** For any paired result set with a
missing or indeterminate candidate case, the candidate outcome is not `no_failure_found`; any
confirmed violation remains `failure_found` despite later missing cases.
**Validates: Requirements RP-05, RP-09**

**Property 7: Comparison curves are paired.** For any completed comparison, each pair row names the
same scenario and comparison case id on both sides, both curves have 90 points, and obstacle
displacement equals the nominal radius difference along 45 degrees. **Validates: Requirement RP-06**

**Property 8: Replay detects changed measurements.** For any stored comparison, a fresh result
with another verdict or a distance outside 1e-5 mm yields `matched: false` and a named mismatch.
**Validates: Requirements RP-07, RP-09**

**Property 9: Apply and undo preserve the original.** For any reviewed candidate and completed
comparison, applying makes the candidate active; undo restores the original and leaves the
original revision, file digests and evidence byte-identical. **Validates: Requirement RP-08**

## Testing strategy

- `tests/test_repair.py` runs in the fast gate with an oracle-backed measure. It covers plan shape
  and hashing, review, stale/invalid/out-of-range edits, one- and multi-binding proposals, source
  screening, 46.7 mm ambiguity, 46.1 mm ineffective repair, reservation, duplicate delivery,
  interruption, native failure, curves, apply/undo, bundle tampering and replay mismatch.
- `tests/agents/test_repair_role.py` uses the real Strands loop with a scripted model and the fake
  Groq wire. It checks the exact tool set, grounded result ids and numbers, single-proposal limit,
  one-binding choice, design-note visibility, no evaluation/apply capability and no network.
- `tests/test_repair_native.py` runs the real kernel: 46.0 mm gives 0.8 mm and 46.8 mm gives 1.6 mm
  at the adverse pose, actual placements differ by the declared displacement, the 90-case paired
  plan runs 180 fresh queries, and a bundle replays in a fresh offline process.
- Every guard added to `repair.py` and `agents/repair.py` gets an `RP` mutant from `RP15` upward
  because issue 14 already owns `RP01` to `RP14`. The required run is
  `.venv/bin/python scripts/mutation_check.py --workdir runs/mut_16 --only 'RP[0-9]+' --python "$PWD/.venv/bin/python"`.
- `tests/test_repo_contract.py` lists `repair-proposal` between `repair-policy` and `search-replay`
  and checks requirement traceability and evidence lines.

## Decisions

- The plan is generated with the already locked SciPy `qmc.Sobol(d=2, scramble=True, seed=...)`,
  `random_base2(m=5)`. The generated values, not just the seed, are frozen and hashed.
- The default fixture's existing `bindings.realize` gains an optional nominal radius defaulting to
  46.0 mm. It still computes the realized obstacle centre as `(R + delta)` at 45 degrees.
- A repair result is a wrapper around `ClearanceResult`, not a fork of the verdict logic. The
  existing `ClearanceResult` still recomputes the oracle gap and verdict from its own fields.
- The source screening and the final source replay are distinct attempts. The final plan uses
  fresh evaluations even where its source case repeats a grid case.
- The proposal, execution and engineering states are separate. A proposal can be pending while no
  geometry exists; a completed comparison can still contain a violated candidate; neither state
  is inferred from the other.
- No web or `apps/` file is changed. The issue is owned by the CLI and the comparison document is
  the interface contract for a later viewer. The CLI exposes offline `repair-replay` over the same
  runtime; the controller functions for plan, review, explicit evaluation, comparison, apply and undo
  are the interface for a later local API and viewer.

## Evidence and provenance

The task evidence lines, gate counts, mutant results, native replay and K44 record cover RP-10.