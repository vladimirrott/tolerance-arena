# Implementation Plan

M2, issue 8. A task turns `[x]` only with an `Evidence:` line holding the command and the observed
result. Tool: Kiro IDE 1.5.49, model amazon-ergo, 2026-12-02, offline except `gh issue view 8`.

- [x] 1. MV-T01 Transform and kinematic tree
  - `motion.py`: rigid transforms, fixed/revolute joints, nested frames, closed-chain and unit rejection.
  - _Requirements: MV-01, MV-02_
  Evidence: `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_motion.py`: 40 passed, including composition, inverse, nested world transforms, closed chains, a second parent, unknown parents, unsupported kinds, reversed limits and out-of-limit poses. Test first: the file failed at import before `motion.py` existed. Mutants MV01 to MV12 killed.

- [x] 2. MV-T02 Declared bindings and contributors
  - `bindings.py`: closed contributor vocabulary, bounded offset bindings, realized fixture values, angular samples.
  - _Requirements: MV-02, MV-03, MV-06_
  Evidence: `tests/test_bindings.py` passed with the other new fast files: `102 passed in 4.04s`. Tests cover the closed vocabulary, every cap, unit conversion, inconsistent units, realized values, nested angular sample sets and rejection before geometry. Test first: `ModuleNotFoundError: No module named 'tolerance_arena.bindings'`. Mutants MV13 to MV22 killed.

- [x] 3. MV-T03 Independent oracle with contributors
  - `oracle.py`: coating, orbit growth and angular play, same inputs as the kernel, caps rejected.
  - _Requirements: MV-03, MV-04, MV-06_
  Evidence: `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_oracle.py tests/test_bindings.py`: passed in the fast gate. The coating property gives `gap(t1) - gap(t2) = 2 * (t2 - t1)` within 1e-12 mm; the offset property allows 1e-12 mm of float roundoff after a real counterexample of 2e-15 mm. Mutants MV23 to MV29 killed.

- [x] 4. MV-T04 Realized fixture geometry
  - `fixture.py`: parameterized radii and orbit, `build_realized`, checks on realized solids.
  - _Requirements: MV-01, MV-04, MV-07_
  Evidence: `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_variation_native.py`: 17 passed, including q = 45 at offsets 0 and -1.2 mm, both endpoint poses, realized centres, coating on both cylinders, nested common rigid transforms, the 351-point contributor grid and the coarse/fine sweep. Mutants MV30 to MV34 killed.

- [x] 5. MV-T05 Sampled sweep states its grid and spacing
  - `verify.py`, `cli.py`: spacing fields, variation on results, grid-only scope statement.
  - _Requirements: MV-04, MV-05_
  Evidence: `tests/test_sweep_spacing.py` passed in the same `102 passed` run. `arena sweep --angles-deg 0,30,60,90 --offsets-mm=-1.2 --json` carries `angle_spacing_deg` `[30, 30, 30]` and `offset_spacing_mm` `[]`; the text prints the grid, spacing and grid-only scope. Mutants MV35 to MV39 killed.

- [x] 6. MV-T06 Native regression and property tests
  - q = 45 nominal/adverse, endpoints, coarse and fine grids, nested transforms, contributor grid.
  - _Requirements: MV-01, MV-03, MV-04, MV-05, MV-06, MV-07_
  Evidence: linked Correctness property runs: fast `-k property` printed `6 passed, 96 deselected in 4.11s`; native `-k property` printed `1 passed, 16 deselected in 4.77s`. The ordinary pytest versions run in the gates. The property review is recorded in `design.md`.

- [x] 7. MV-T07 Contract, gates and mutants
  - Spec traceability, `MV` mutants, floors, `docs/KIRO_USAGE.md` row K19, `docs/progress.md` counts.
  - _Requirements: MV-08_
  Evidence: `tests/test_repo_contract.py::test_every_feature_spec_has_the_three_kiro_files_and_traceability` failed before the spec existed and passed after. `bash scripts/check-fast.sh`: `OK check-fast: 1216 tests passed, no native query issued`; `bash scripts/check-geometry.sh`: `OK check-geometry: 182 native tests passed`; `bash scripts/check-agents.sh`: `OK check-agents: 333 tests passed; all 1736 collected tests belong to a gate`. `.venv/bin/python scripts/mutation_check.py --workdir runs/mut_8 --only 'MV[0-9]+' --python "$PWD/.venv/bin/python"`: `mutants: 39  KILLED=39  SURVIVED=0  CAPPED=0  INVALID=0  BROKEN=0`, `RESULT: every mutant killed, controls clean`, control 119 passed before and after. Floors 1216, 182, 333.