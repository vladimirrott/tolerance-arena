# Requirements Document

## Introduction

M6 issue 16 adds one reviewed repair to the verified workflow. A restricted repair role proposes one
permitted nominal design change. The backend validates it, creates the immutable candidate only
after an explicit evaluation action, regenerates real geometry, screens the source case, and runs
the selected original and candidate revisions through one frozen paired plan. The model never
applies an edit, measures geometry, sets a verdict, or approves a revision.

The default edit is `obstacle_placement_radius`, resolving to
`obstacle_placement_radius_mm`, in [46.0, 47.0] mm. The policy from issue 10 may declare two or
three allowed bindings so the design note can guide a choice; the proposal still names one
candidate and identifies the binding it changes. Native paired comparison supports the default
obstacle-radius binding only. This issue adds no other editable geometry parameter.

The frozen plan has 90 attempts per design: 57 grid cases, 32 scrambled Sobol cases and one fresh
source-case replay. The 180 paired evaluations are reserved inside the 200-evaluation repair cap
before any source-case screening. Source-case results and paired-validation outcomes stay
separate. No output claims global safety, optimality, or a result outside the declared cases.

## Requirements

### Requirement RP-01: Frozen plan before proposal

**User Story:** As a reviewer, I want the final validation cases fixed before a proposal exists, so that a proposal cannot be selected against them.

#### Acceptance Criteria

1. WHEN a repair campaign is created THE SYSTEM SHALL write a canonical frozen validation plan of exactly 90 ordered cases per design before any proposal: 19 angles from 0 through 90 degrees in 5-degree steps crossed with offsets -1.2, 0 and +1.2 mm, then 32 scrambled Sobol points with seed 20261201, then one explicit source-case replay.
2. WHEN a plan is created THE SYSTEM SHALL record the actual case values, order, comparison case ids, source counterexample id, seed, generator configuration, NumPy and SciPy versions, degree-to-radian mapping, plan hash and required attempt count.
3. WHEN a proposal scope is built THE SYSTEM SHALL expose only the allowed bindings, ranges, original values, fixed-policy summary, advisory guard and approved source evidence, and SHALL NOT expose the frozen validation cases or their results.
4. WHEN the frozen cases or their stored hash are altered THE SYSTEM SHALL reject the plan before geometry evaluation.

### Requirement RP-02: Review before CAD work

**User Story:** As an engineer, I want to see the proposed edit and the unchanged requirements before evaluating it, so that the model cannot change the problem or act without my review.

#### Acceptance Criteria

1. WHEN a proposal is created THE SYSTEM SHALL show the binding, previous value, proposed value, controller-computed displacement, unit, inclusive limits, fixed requirement, motion and uncertainty bounds, source counterexample and evidence ids.
2. WHEN the policy hash, base revision id or source counterexample id is stale or mismatched THE SYSTEM SHALL reject the proposal without geometry evaluation.
3. WHEN an edit is undeclared, unsupported, out of range, non-finite, boolean, string, or unchanged THE SYSTEM SHALL reject it without clipping and without geometry evaluation.
4. WHEN a proposal is generated THE SYSTEM SHALL NOT create a candidate revision or call the kernel; a separate explicit evaluation action SHALL do both.
5. WHEN two or three bindings are declared THE SYSTEM SHALL let the proposal choose exactly one binding and SHALL show which binding changed and why with cited result ids.

### Requirement RP-03: Restricted repair role and grounded explanation

**User Story:** As a reviewer, I want the repair role limited to proposal tools and measured evidence, so that its prose cannot become an engineering result.

#### Acceptance Criteria

1. WHEN the repair role is built THE SYSTEM SHALL use the existing direct Strands factory with exactly `describe_problem`, `read_evidence` and `propose_revision`, plus the structured-output tool, and SHALL provide no search, evaluation, apply, shell, file, web, memory or delegation capability.
2. WHEN a model calls a repair tool THE SYSTEM SHALL validate raw JSON, charge the shared budget first, and permit at most one AI proposal per invocation.
3. WHEN an explanation cites a result id THE SYSTEM SHALL require that id to belong to approved source evidence, and WHEN an explanation contains a number THE SYSTEM SHALL require that number to occur in a stored source result.
4. WHEN the explanation claims global safety, optimality, certification or an AI advantage THE SYSTEM SHALL reject it.
5. WHEN the model path is exercised in this issue THE SYSTEM SHALL use a scripted model or fake wire and SHALL make no Groq call.

### Requirement RP-04: Design-specific native evaluation and source case

**User Story:** As an engineer, I want the candidate measured as a different design with real regenerated geometry, so that a result cannot leak from the original.

#### Acceptance Criteria

1. WHEN a candidate is evaluated THE SYSTEM SHALL regenerate the trusted fixture with the candidate nominal obstacle radius and SHALL measure it through the same verifier and 1.5 mm requirement as the original.
2. WHEN a result is stored THE SYSTEM SHALL bind its result id and evaluation key to the policy hash, design revision id and hash, canonical scenario, verifier versions and numerical settings.
3. WHEN the source case is screened THE SYSTEM SHALL use the original source result and a fresh candidate evaluation at the same scenario, and SHALL report `source_case_fixed` as true only for a determinate satisfied candidate, false for a confirmed violation, and null for an untested, failed or indeterminate retest.
4. WHEN the source-case result is reported THE SYSTEM SHALL keep it separate from the full paired-validation status.

### Requirement RP-05: Reserved paired validation and honest outcomes

**User Story:** As a reviewer, I want both revisions to run the same frozen plan with the budget reserved in advance, so that optional work cannot consume final validation.

#### Acceptance Criteria

1. WHEN a campaign is created THE SYSTEM SHALL reserve 180 evaluations inside the 200-evaluation repair cap and SHALL permit at most 8 source-case screenings before paired validation.
2. WHEN a source screening or retry is requested THE SYSTEM SHALL NOT consume the 180-evaluation reservation, and a duplicate delivery SHALL return the existing attempt without a second dispatch or charge.
3. WHEN paired validation runs THE SYSTEM SHALL make fresh original and candidate evaluations for every plan case, with a shared comparison case id and distinct design-specific result ids, and SHALL NOT use cached screening results.
4. WHEN results are aggregated THE SYSTEM SHALL report completed, failed, indeterminate and missing counts for each design, and SHALL report `no_failure_found` only when all 90 candidate cases completed as satisfied; any missing or indeterminate case SHALL prevent validation success.
5. WHEN a confirmed violation exists THE SYSTEM SHALL retain `failure_found` even if a later case is interrupted or fails, and an interrupted plan SHALL remain incomplete and inconclusive for a design with no confirmed violation.
6. WHEN the hard requirement and the 0.05 mm advisory guard are reported THE SYSTEM SHALL keep them separate and SHALL represent guard ambiguity rather than rounding it into success.

### Requirement RP-06: Synchronized comparison data

**User Story:** As an engineer, I want before and after geometry and both clearance curves at the same poses, so that I can inspect the actual paired evidence.

#### Acceptance Criteria

1. WHEN a comparison is produced THE SYSTEM SHALL include both revision ids, the nominal parameter diff, unchanged requirement and bounds, shared case ids, source-case results, both 90-point clearance curves, completion counts and separate hard-requirement and advisory-guard outcomes.
2. WHEN geometry is described THE SYSTEM SHALL provide original and candidate obstacle placements and the displacement `(R_new-R_old)*(cos(pi/4), sin(pi/4), 0)` in millimetres, using one declared CAD-to-view conversion.
3. WHEN a curve point or geometry marker is displayed THE SYSTEM SHALL take it from a stored native result or trusted revision, never from model text.

### Requirement RP-07: Self-contained bundle and offline replay

**User Story:** As a reviewer, I want one bundle that replays both designs without a model, so that the comparison does not depend on a provider conversation.

#### Acceptance Criteria

1. WHEN a comparison is exported THE SYSTEM SHALL include both revisions, fixed policy, source counterexample, frozen validation cases and plan hash, native results, numerical settings, model/tool metadata, review and selection records, budgets, stop reasons and a sealed manifest.
2. WHEN a bundle is opened THE SYSTEM SHALL verify file hashes, seals, policy, revisions, plan and cross-references before any kernel query.
3. WHEN replay runs THE SYSTEM SHALL import no agent runtime, open no network socket and need no provider credential, and SHALL reconstruct both geometries and re-measure every stored completed result.
4. WHEN a stored verdict differs or a stored and replayed distance differs by more than 1e-5 mm THE SYSTEM SHALL report a replay mismatch.
5. WHEN a bundle is incomplete or interrupted THE SYSTEM SHALL preserve the completed evidence and SHALL NOT report a complete paired validation.

### Requirement RP-08: Apply and undo are controller actions

**User Story:** As an engineer, I want to choose the active revision after reviewing the comparison, so that the original design and its evidence survive.

#### Acceptance Criteria

1. WHEN a reviewed candidate is applied THE SYSTEM SHALL require a completed paired comparison and an explicit controller action, and SHALL preserve the original revision, original file digests and evidence.
2. WHEN undo is requested THE SYSTEM SHALL restore the original revision as active and leave the original revision, file digests and evidence byte-identical.
3. WHEN the model or a tool calls apply or undo THE SYSTEM SHALL refuse because no such tool exists.

### Requirement RP-09: Negative paths and scope

**User Story:** As a reviewer, I want invalid, stale, tampered, infeasible, failed and interrupted work to fail closed, so that no partial result reads as success.

#### Acceptance Criteria

1. WHEN tests exercise a valid improvement, threshold ambiguity, an invalid edit, an infeasible range, stale identity, policy tampering, interrupted validation, native failure and replay mismatch THE SYSTEM SHALL produce the typed result or refusal named by this spec.
2. WHEN an invalid proposal is rejected THE SYSTEM SHALL spend no geometry evaluation, and WHEN the evaluation allowance is exhausted THE SYSTEM SHALL refuse new work without resetting the ledger.
3. WHEN any text is rendered THE SYSTEM SHALL avoid claims of global safety, certification, optimality or AI superiority and SHALL state the finite checked scope.
4. WHEN the implementation and tests run THE SYSTEM SHALL preserve the existing three Python gates, EUPL-1.2 licensing and the existing verifier semantics for the default design.

### Requirement RP-10: Evidence and provenance

**User Story:** As the next developer, I want the real commands and observed results recorded, so that the completion claim is reproducible.

#### Acceptance Criteria

1. WHEN a task is complete THE SYSTEM SHALL record an `Evidence:` line with the command and observed result in `tasks.md`.
2. WHEN the three gates and RP mutants run THE SYSTEM SHALL record their observed counts, raise the test floors, and update `docs/progress.md`, `docs/development-log.md` and `docs/KIRO_USAGE.md` row K44.
3. WHEN a check needs live Groq access THE SYSTEM SHALL mark it pending the owner and SHALL NOT represent a scripted run as a live provider run.

## Proof

`tests/test_repair.py`, `tests/test_repair_native.py`, `tests/agents/test_repair_role.py`, the three
Python gates, the `RP` mutants through `scripts/mutation_check.py`, a recorded scripted repair run,
and a fresh-process offline replay of a real native comparison bundle. `docs/KIRO_USAGE.md` row K44
records the commands and limits, including the live checks the owner still has to run.