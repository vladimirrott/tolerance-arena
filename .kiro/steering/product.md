---
inclusion: always
---

# Product

ToleranceArena finds clearance violations in a moving mechanism under declared manufacturing variation. A deterministic CAD kernel measures every candidate, and the measured numbers decide the verdict. It is an investigation tool for engineers. It does not certify a design.

Contest: Kiroween 2026, Frankenstein category. The stitched parts are OCCT B-rep geometry, bounded numerical search, a restricted LLM that proposes scenarios and one repair, and counterexamples that replay offline without a model.

## Demo flow

1. Open the built-in `rotating_pin_v1` fixture and read its units, joint, bounds and 1.5 mm requirement.
2. Run the sampled sweep and read the scope it prints.
3. Run classical search or AI-assisted discovery.
4. Select the confirmed violation: pose, pair, distance, threshold, deviations.
5. Export the counterexample and replay it in a fresh process, offline.
6. Ask the repair role for one nominal obstacle radius in 46.0 to 47.0 mm and review it.
7. Retest both designs under the unchanged requirement.
8. Compare both designs at the same pose and export the comparison.

## Priorities

- P0: native compatibility, analytical fixtures, static verifier, one revolute joint, bounded variation, seeded search, replay, CLI, basic 3D viewer, real Kiro implementation.
- P1: one Strands failure analyst on Groq, one AI-proposed repair, paired before/after comparison.
- P2: counterexample reduction, STEP import UI, persistent projects, more mechanisms.
- Out of scope: multi-agent co-evolution, free-form geometry generation, GD&T, certification, FEA, dynamics, hosting for many users, payments.

## Checkpoint

B0 is complete: one fixture, one measurement, one small CLI. A supervised CAD worker, `arena doctor` and an offline-tested Strands analyst sit on top of it, all built by Claude Code. The live analyst run and every Kiro-owned milestone are open. See `docs/progress.md`.

## Limits to state in every demo

- One declared pair is checked. Nothing else is claimed about the assembly.
- A finite search that finds nothing proves nothing about poses it did not sample.
- The model proposes. The verifier measures. A model sentence is never a result.
- No claim of AI advantage, production readiness or safety.
