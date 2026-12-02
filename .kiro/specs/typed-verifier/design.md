# Design Document

## Overview

M1 adds a typed, versioned contract around the B0 verifier. It has three new modules and one
extended command module. `units.py` normalizes quantities to mm and degrees with decimal
arithmetic. `hashing.py` writes canonical JSON and SHA-256. `models.py` holds the frozen domain
models, the safe loaders, the registered template and the result-level invariants. `cli.py` adds
`fixture` and `validate-spec` and a `--spec`/`--scenario` mode to `verify`. The verdict rule stays
in `verify.classify_clearance`; the typed result validates that a result built from it keeps the
four levels separate.

## Architecture

```mermaid
flowchart LR
    F["arena fixture"] --> M["models.py: frozen domain models"]
    VS["arena validate-spec"] --> L["safe YAML/JSON loader"]
    L --> M
    V["arena verify --spec --scenario"] --> L
    V --> E["verify.evaluate: one verdict rule"]
    E --> M
    U["units.py: mm, deg"] --> M
    H["hashing.py: canonical JSON, SHA-256"] --> M
    M --> OUT["VerificationResult / CampaignResult"]
```

Covers TV-01 to TV-08. `models.py` imports `oracle.py` for the fixture bounds and
`kernel_types.py` for points. It imports no CAD library, no provider SDK and no web framework.

## Components and interfaces

- `units.parse_quantity(value, dimension, unit=None)`, `length_to_mm`, `length_from_mm`,
  `angle_to_deg`, `angle_from_deg`, `canonical_unit`, `canonical_decimal`. Decimal factors convert
  supported spellings once; a radian factor uses a 60-digit pi. Covers TV-02.
- `hashing.canonical_bytes(value)` and `canonical_sha256(value)`. Mappings sort by key, sequences
  keep order, numbers use `canonical_decimal`, booleans are JSON booleans, non-finite numbers and
  non-string keys are refused. Covers TV-03.
- `models.MechanismSpec`, `DesignRevision`, `Scenario`, `QueryResult`, `ConstraintResult`,
  `VerificationResult`, `CampaignResult`, `Scope`, `NumericalSettings`. All are frozen with
  `extra="forbid"`; numeric fields are strict. Covers TV-01 and TV-04.
- `models.parse_spec_document`, `load_spec`, `parse_scenario_document`, `load_scenario`: the safe
  input boundary. `yaml.safe_load` reads both YAML and JSON, one document only, with a 1 MB limit.
  Covers TV-01 and TV-06.
- `models.fixture_spec`, `fixture_scenario_document`: the registered sidecar and the adverse
  example scenario. Covers TV-05.
- `models.require_verifiable`: refuses an edited design or a multi-requirement spec in M1. Covers
  TV-07.
- `cli._fixture`, `cli._validate_spec`, `cli._verify_typed`: the three commands. The legacy
  `verify --angle-deg --offset-mm`, `sweep` and `doctor` keep their contracts. Covers TV-05 to
  TV-07.

## Data models

`MechanismSpec` holds `schema_version`, `project_id`, `units`, `geometry`, `bindings`, `joints`,
`uncertainties`, `requirements`, `allowed_contacts`, `design_space` and an optional parsed-only
`search` block. The registered template is authoritative: parameter names must match exactly, a
`template_version` other than `1.0` is stale, every binding must name a real parameter with the
matching unit, every uncertainty and editable target must resolve through a binding, the
`arm_hinge` revolute joint must be the only joint, uncertainty bounds must stay in [-1.2, 1.2] mm,
design bounds in [46, 47] mm, the immutable list must equal the registered list, and any
`allowed_contacts` entry is refused because M1 has no reviewed region.

`DesignRevision` carries the template identity, all nominal parameters, the trusted regeneration
operation and a `geometry_hash` over them. `MechanismSpec.policy_document()` excludes the current
value of the editable parameter and includes the requirements, bindings, joints, uncertainties,
allowed contacts, design space, immutable parameters and numerical settings. `policy_hash()` and
`geometry_hash` therefore change for different reasons.

`Scenario` holds the canonical joint positions and deviations, the derived `angle_deg` and
`offset_mm`, the policy and design hashes, and a `scenario_id` derived from them. A scenario must
name exactly the declared joints and uncertainties and stay inside their bounds.

`QueryResult` holds `kernel_status`, `relation`, `minimum_distance_mm`, `witness_points_mm`, the
inclusion flag, numerical settings and the native error. `ConstraintResult` holds the requirement
id, verdict, measured distance, threshold and reason codes. `VerificationResult` holds `execution`,
the query, the constraints, the pair scope, verifier versions and a content-derived `result_id`.
`CampaignResult` holds the campaign `execution`, `conclusion`, sampled scope and results.

`Scope` is a pair scope or a sampled-grid scope. Its statement must say that nothing else was
checked and may not contain `safe`, `certified` or `collision_free`. There is no whole-assembly
scope type.

## Result-level invariants

- A `VerificationResult` with `execution == "completed"` needs a completed kernel query; any other
  execution needs a query that did not complete. A `satisfied` constraint needs a completed
  execution, a `separated` relation without inclusion, a distance above `threshold + band`, and no
  reason codes. A `violated` constraint needs a distance below `threshold - band`. A gap inside the
  closed band is neither.
- A `CampaignResult` is `failure_found` if any constraint is violated, else `inconclusive` if any
  is indeterminate or any execution is unfinished, else `no_failure_found`. It needs at least one
  result and one constraint, and `no_failure_found` needs only satisfied completed evaluations.
- Both ids are content hashes: changing any field changes the id, and a supplied id that does not
  match the content is refused.

Covers TV-04 and TV-07.

## Correctness properties

Written for the Kiro IDE Correctness workflow. Each property has a linked ordinary Hypothesis
test in `tests/test_units.py`, `tests/test_models.py` or `tests/test_typed_cli.py`.

**Property 1: Canonical hash ignores key order and unit spelling.** For any two raw documents that
differ only in mapping insertion order or in the spelling of a unit for the same physical quantity,
the canonical bytes and SHA-256 hashes are identical. **Validates: Requirements TV-02, TV-03**

**Property 2: Any engineering change changes the identity.** For any change to a requirement, an
uncertainty bound, a design bound, an immutable parameter or the editable design value, the policy
hash or the design hash changes, and a change to the editable value leaves the policy hash alone.
**Validates: Requirement TV-03**

**Property 3: Unit conversion round-trips.** For any finite value and any supported unit, converting
to the canonical unit and back is within 1e-12 relative error. **Validates: Requirement TV-02**

**Property 4: A failed, indeterminate or unknown state never maps to `satisfied`.** For any
execution state other than `completed`, any `indeterminate` constraint, and any relation other than
`separated` or any inclusion evidence, the scenario and campaign validators refuse `satisfied` and
`no_failure_found`. **Validates: Requirements TV-04, TV-07**

**Property 5: One violation never becomes a whole-assembly safety statement.** For any non-empty
list of scenario verdicts, the campaign conclusion is `failure_found` if any is violated, else
`inconclusive` if any is indeterminate or unfinished, else `no_failure_found`; the scope always
names one pair and states that nothing else was checked, and a safety phrase is rejected.
**Validates: Requirements TV-04, TV-08**

## Testing strategy

- `tests/test_units.py`: aliases, malformed quantities, booleans, non-finite values, canonical
  decimals and the two round-trip properties.
- `tests/test_hashing.py`: canonical bytes, key order, int/float and negative zero, a one-ulp
  change, nested models and unicode, and values outside the JSON contract.
- `tests/test_models.py`: the documented sidecar, immutability, safe YAML/JSON, unknown fields and
  versions, stale bindings, unsupported templates and sources, empty and invalid scopes, the hash
  properties, scenario ids, threshold ambiguity, inclusion, failed executions, campaign
  aggregation and the scope statement.
- `tests/test_typed_cli.py`: the three commands with an injected kernel, the result document,
  edited-design refusal, mixed input modes and an import check that no agent runtime or network is
  loaded.
- `tests/test_typed_native.py`: the real kernel at 45 degrees with offsets 0, -1.2 and -0.5 mm.
- Mutation check: `TV` mutants in `scripts/mutation_check.py`, run with `--only 'TV[0-9]+'`.

## Decisions

- PyYAML `safe_load` is a declared runtime dependency, not a transitive accident. It reads JSON as
  a YAML subset, refuses `!!python` constructors and refuses a second document.
- Decimal arithmetic converts units once. A float is admitted only after a finite check, so the
  canonical hash does not depend on binary multiplication by 1000 or on a unit spelling.
- The editable design value is excluded from the policy hash and included in the design hash, so a
  later repair can change it without rewriting the engineering policy.
- M1 verifies only the registered nominal design and one requirement. A valid edited design is
  refused by `verify` until the repair issue gives it a regeneration and evaluation identity.
- The verdict rule remains in `verify.classify_clearance`. The typed models enforce its
  consequences; they do not fork it.