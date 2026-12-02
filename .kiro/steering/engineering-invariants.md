---
inclusion: always
---

# Engineering invariants

These hold for every change. A task that breaks one stops and records the conflict.

| ID | Rule |
|---|---|
| REQ-01 | The verifier runs without an LLM, network, web server or commercial package. |
| REQ-02 | Kernel errors, unsupported queries, invalid geometry and ambiguous numbers never become a passing result. |
| REQ-03 | Every result names its geometry, specification, scenario, verifier and numerical settings. |
| REQ-04 | Search success means a valid counterexample. Search exhaustion does not prove safety. |
| REQ-05 | Requirements, uncertainty bounds, allowed contacts and verifier settings stay fixed during a campaign. |
| REQ-06 | Redesign changes only declared design variables or trusted operations. |
| REQ-07 | Imported STEP geometry does not become an editable parametric model by itself. |
| REQ-08 | CLI, API, UI and AI tools share result definitions and core checks. |
| REQ-09 | User data is not uploaded to a model provider, published or reused for training by default. |
| REQ-10 | A meaningful result replays from saved inputs without replaying an LLM conversation. |
| REQ-11 | Model output never sets a measured value, verdict or revision approval. |
| REQ-12 | Every role and tool shares controller-enforced request, time and evaluation allowances. |
| REQ-13 | The runtime tool allowlist excludes general shell, code, files, web, memory and recursive delegation. |
| REQ-14 | A repair preserves the policy hash and the original revision. Each design gets its own native evaluation identity. |
| REQ-15 | A passing source-case retest does not mean the final validation plan passed. |
| REQ-16 | Everything advertised is reproducible from public code, fixtures and deterministic replay. |

## Units and frames

- Millimetres for length. Degrees at the input boundary and in `Scenario`. The oracle and the fixture each convert to radians for themselves, on purpose, so neither depends on the other.
- Right-handed frame, +Z up. Joint motion is relative to an explicit joint frame.
- Keep four numbers apart: the engineering clearance (1.5 mm), the kernel-versus-oracle tolerance, the decision ambiguity band, and mesh deflection.
- Reject NaN, infinity, booleans, strings and reversed bounds. Never clip or coerce.

## Result levels

1. Execution: completed, failed, cancelled, timed out.
2. Scenario verdict: `satisfied`, `violated`, `indeterminate`.
3. Campaign: `failure_found`, `no_failure_found`, `inconclusive`.

A confirmed violation is a finding even if other cases are indeterminate. Report both. `no_failure_found` needs at least one completed evaluation and must state its sampled scope. Never print `SAFE`, `CERTIFIED` or `COLLISION_FREE` for a sampled search.

## Decision rule (frozen for B0)

The code checks agreement first, so every bullet below except the last assumes kernel and oracle agree.

With distance d, requirement c = 1.5 mm and band ε = 1e-5 mm:

- d < c − ε: `violated`, with `relation_unclassified` added when the relation is not `separated`.
- d > c + ε and the relation is `separated`: `satisfied`.
- c − ε ≤ d ≤ c + ε: `indeterminate`.
- d > c + ε and the relation is not `separated`: `indeterminate` (`relation_unclassified`).
- Any failed query, kernel and oracle mismatch, or implausible (non-finite) value: `indeterminate`.

Settings are named constants: `MINIMUM_CLEARANCE_MM`, `ORACLE_TOLERANCE_MM`, `AMBIGUITY_BAND_MM`.
