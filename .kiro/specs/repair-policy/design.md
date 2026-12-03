# Design Document

## Overview

`repair_policy.py` is the offline M6 contract for one bounded repair. It holds the fixed
engineering policy, the frozen validation set, the original and candidate design revisions, and
the validation that admits a candidate. It performs no AI call, geometry regeneration, comparison,
CLI command or API route. Canonical identity comes from `hashing.canonical_sha256` (community spec
5.2), the same function the typed verifier and evidence bundle use.

The policy hash covers the requirement, the motion and uncertainty bounds, the allowed bindings
and their ranges, the frozen validation cases and the design note. The design-revision hash covers
the trusted template id and version, the nominal parameter values and the regeneration identifier.
The two hashes therefore move independently: a design edit moves only the revision hash, and a
requirement, bound, frozen-case or design-note edit moves only the policy hash.

## Architecture

```mermaid
flowchart LR
    F["freeze_validation_cases"] --> P["RepairPolicy"]
    P -->|"policy_hash()"| C["RepairCandidate"]
    P -->|"proposal_scope()"| S["ProposalScope: allowed bindings and ranges only"]
    O["original RepairRevision"] --> V["validate_candidate"]
    C --> V
    P --> V
    V --> R["ValidatedCandidate: candidate RepairRevision"]
    R --> L["RevisionLedger.apply / undo"]
    L --> O
```

`freeze_validation_cases` is the first boundary: a policy cannot exist without its non-empty
frozen set and canonical hash. `proposal_scope` is the second boundary: it returns a
`ProposalScope` whose only field is the allowed bindings, so a caller cannot read the frozen
cases, design note, requirement or bounds through it.

## Components and interfaces

- `AllowedBinding(binding_id, parameter, unit, minimum, maximum)`: one declared editable binding
  with an inclusive finite range. A reversed range is rejected as infeasible. `contains(value)`
  is the range check. Covers RPL-01.
- `ClearanceRequirement`: requirement id, checked pair, minimum clearance in mm and statement.
  Covers RPL-03.
- `ValidationCase(case_id, angle_deg, offset_mm)` and
  `freeze_validation_cases(cases) -> FrozenValidationSet`: the non-empty ordered case tuple and
  its canonical SHA-256, computed before a proposal exists. `FrozenValidationSet.cases_sha256`
  is checked against a fresh `content_hash()` on every validation. Covers RPL-02.
- `RepairPolicy`: requirement, `angle_bounds_deg`, `offset_bounds_mm`, one to three
  `allowed_bindings`, `design_note` and `frozen_validation`. `default_policy(frozen_validation,
  ...)` declares the single `obstacle_placement_radius` binding in [46.0, 47.0] mm. `policy_hash()`
  hashes the full policy document. Covers RPL-01, RPL-02 and RPL-03.
- `ParameterValue(binding_id, value_mm)` and
  `RepairRevision`: template id and version, policy hash, nominal parameter values, regeneration
  id and optional parent revision id. `design_revision_hash()` hashes only template id, template
  version, parameters and regeneration. `revision_id` is `rev-` plus that hash. Covers RPL-04.
- `original_revision(policy, values=None)`: the original revision. The default binding starts at
  46.0 mm. An explicit value is required for any other declared binding. A value outside its
  declared range is an infeasible range and is rejected. Covers RPL-01 and RPL-04.
- `ProposalScope` and `proposal_scope(policy)`: a projection with exactly one field,
  `allowed_bindings`. The function refuses a policy whose frozen set was forged empty. Covers
  RPL-02.
- `BindingChange(binding_id, new_nominal_value_mm)`, `RepairCandidate` and
  `validate_candidate(candidate, policy, original) -> ValidatedCandidate`: checks the policy hash,
  the original policy hash, the base revision id, declared bindings, actual change, and inclusive
  ranges, then builds the candidate revision with the same policy hash and the original as parent.
  Covers RPL-05.
- `FileDigest(name, sha256)`, `EvidenceArtifact(name, sha256)`, `RevisionLedger`: the policy, the
  original revision, original file digests, evidence, candidate history and active revision id.
  `apply(validated)` appends the candidate and makes it active. `undo()` restores the original
  revision id and keeps the candidate history. Covers RPL-06.
- Errors: `RepairPolicyError`, `InvalidPolicy`, `InvalidCandidate`. Candidate rejection messages
  carry a stable reason: `policy_hash_mismatch`, `stale_original_policy`,
  `stale_base_revision`, `unsupported_binding`, `no_design_change`, `out_of_range`,
  `infeasible_range`. Covers RPL-05.

## Data models

`RepairPolicy.policy_document()` returns:

```json
{
  "schema_version": "1.0",
  "requirement": {"requirement_id": "clearance", "checked_pair": ["pin", "obstacle"],
                  "minimum_clearance_mm": 1.5, "statement": "pin-obstacle gap >= 1.5 mm"},
  "angle_bounds_deg": [0.0, 90.0],
  "offset_bounds_mm": [-1.2, 1.2],
  "allowed_bindings": [{"binding_id": "obstacle_placement_radius",
                         "parameter": "obstacle_placement_radius_mm",
                         "unit": "mm", "minimum": 46.0, "maximum": 47.0}],
  "design_note": "...",
  "frozen_validation": {"schema_version": "1.0", "cases": [...]}
}
```

`RepairRevision.geometry_document()` returns the template id and version, the ordered parameter
values and the regeneration identifier. `policy_hash`, `parent_revision_id`, `revision_id` and
`design_revision_hash` are not in it.

`RepairCandidate` carries `source_counterexample_id`, `base_design_revision_id`, `policy_hash`,
one to three unique `changes`, a rationale and evidence ids. The controller supplies the previous
values; the candidate's claimed delta is not trusted.

## Error handling

- A policy with zero or more than three allowed bindings, duplicate binding ids, reversed motion
  or uncertainty bounds, an infeasible allowed range, an empty frozen set or a frozen hash
  mismatch raises `InvalidPolicy` before a proposal can exist.
- A candidate with a policy hash that differs from the current policy raises
  `policy_hash_mismatch`. A base revision id that differs from the original raises
  `stale_base_revision`. An original revision bound to another policy raises
  `stale_original_policy`.
- An undeclared binding raises `unsupported_binding`. A value outside its range raises
  `out_of_range`. An unchanged value raises `no_design_change`. No rejection clips or coerces.
- `RevisionLedger` rejects an original revision whose policy hash differs from the ledger policy,
  an unknown active revision id, and an apply from a different policy.

## Correctness properties

**Property 1: A valid candidate changes only declared bindings and keeps the policy.** For any
policy with one to three allowed bindings, any original revision and any non-empty set of changes
to declared bindings with distinct values inside their ranges, `validate_candidate` returns a
revision whose parameters equal the original except at the changed bindings, whose policy hash
equals the original and current policy hash, and whose design-revision hash differs from the
original. **Validates: Requirements RPL-01, RPL-04, RPL-05**

**Property 2: The policy hash binds the fixed policy.** For any policy and any change to the
requirement, a motion or uncertainty bound, an allowed binding range, the frozen validation cases
or the design note, the policy hash changes; a candidate carrying the previous policy hash is
rejected with `policy_hash_mismatch`. A change to nominal design values leaves the policy hash
unchanged. **Validates: Requirements RPL-02, RPL-03**

**Property 3: The design-revision hash moves independently.** For any policy, original revision
and nominal design edit, the design-revision hash and revision id change while the policy hash
stays equal. For any policy edit, the design-revision hash stays equal. **Validates:
Requirement RPL-04**

**Property 4: An out-of-range value is rejected.** For any declared binding and any finite value
strictly below its minimum or above its maximum, `validate_candidate` raises `InvalidCandidate`
with `out_of_range`, and no candidate revision is produced. **Validates: Requirement RPL-05**

**Property 5: Stale and tampered identities are rejected.** For any candidate, a base revision id
other than the original revision id raises `stale_base_revision`, and a policy hash other than the
current policy hash raises `policy_hash_mismatch`. An original revision bound to another policy
raises `stale_original_policy`. **Validates: Requirement RPL-05**

**Property 6: Apply and undo preserve the original.** For any valid candidate, applying it makes
the candidate active and leaves the original revision, original file digests and evidence
unchanged; undoing then makes the original active and leaves the same three values byte-identical.
**Validates: Requirement RPL-06**

**Property 7: The proposal boundary exposes only bindings and ranges.** For any policy,
`proposal_scope(policy)` returns exactly the declared allowed bindings and ranges; its canonical
bytes contain no frozen case id, design note text, requirement text or motion and uncertainty
bounds. Changing only the frozen cases leaves the scope unchanged and changes the policy hash. A
policy with a forged empty frozen set is refused. **Validates: Requirement RPL-02**

**Property 8: A two-binding candidate needs both bindings declared and in range.** For any policy
with at least two allowed bindings, a candidate that changes two bindings is accepted only when
both binding ids are declared, both values are inside their own ranges, and both differ from the
original. **Validates: Requirements RPL-01, RPL-05**

### Correctness review

Reviewed in Kiro IDE 1.5.49 on 2026-12-02 (issue 10). Kiro exposes no separate Correctness
transcript or property API to the agent, so the review is this record, not a captured IDE panel.
The panel reported nothing that can be quoted in this session.

- Kept properties 1 to 8 as written. Each maps to an EARS acceptance criterion and has an
  ordinary Hypothesis test in `tests/test_repair_policy.py`.
- Rewrote none, dropped none.
- Added property 7 because the candidate list did not make the frozen-case boundary explicit, and
  property 8 because the 2026-11-28 amendment adds multi-binding candidates.
- No requirement, bound or tolerance changed during the review.

## Testing strategy

- `tests/test_repair_policy.py` runs in the fast gate. It uses no CAD, model, network or provider
  credential.
- Unit tests cover the default single binding, at most three bindings, an infeasible range, stale
  identity, policy tampering, an invalid edit, an unchanged value, an out-of-range value, a
  two-binding candidate, the proposal boundary and apply/undo.
- Hypothesis tests are the ordinary versions of properties 1 to 8, with at least 100 examples
  each and no deadline.
- Every guard has a `PI` mutant in `scripts/mutation_check.py`, run with
  `--only 'PI[0-9]+'` against `tests/test_repair_policy.py`.
- `tests/test_repo_contract.py` lists `repair-policy` as a feature spec and checks requirement
  traceability and evidence lines.

## Decisions

- The policy stores the frozen validation set, not just its hash, so the policy hash covers the
  actual cases and a forged hash is detectable. The proposal projection is the only path to the
  proposal step and holds no case data.
- `RepairRevision.policy_hash` is a field but is excluded from `geometry_document()`, so a policy
  edit cannot move the design-revision hash.
- The original value is not part of `AllowedBinding`. It belongs to the design revision, so a
  design edit cannot move the policy hash.
- `revision_id` and `policy_id` are derived from their hashes, not stored, so a `model_copy`
  tamper cannot leave a stale identity.
- No 90-case validation plan is generated here. `freeze_validation_cases` freezes the cases it is
  given; the M6 comparison issue owns plan generation and execution.
## Scope and evidence

RPL-07 keeps this module offline and inside the repair-policy contract. It imports only `math`,
`hashing`, `oracle` constants and pydantic. It imports no CAD kernel, agent runtime, web server or
provider client. It issues no network call and needs no `GROQ_API_KEY`. It adds no CLI command, API
route, AI proposal or comparison run. The three gates run with their existing floors unchanged.

RPL-08 is the evidence requirement. `docs/KIRO_USAGE.md` row K36 records the Correctness review
outcome and the observed property-test output, or states that the Correctness panel exposed no
transcript. The ordinary Hypothesis tests run in `tests/test_repair_policy.py` through
`bash scripts/check-fast.sh`. The `PI` mutants run through `scripts/mutation_check.py`, and the
final gate counts are recorded in `docs/progress.md` and this spec's tasks.