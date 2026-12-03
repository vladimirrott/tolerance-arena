# Implementation Plan

M3, issue 13. A task turns `[x]` only with an `Evidence:` line holding the command and the observed
result. Tool: Kiro IDE 1.5.49, model amazon-ergo, 2026-12-02, offline except `gh issue view 13`.

- [x] 1. CRD-T01 Spec and repository contract
  - `.kiro/specs/counterexample-reduction/`: requirements, design, six properties, the
    Correctness review and this plan.
  - _Requirements: CRD-01, CRD-02, CRD-03, CRD-04, CRD-05, CRD-06_
  Evidence: `tests/test_repo_contract.py::test_every_feature_spec_has_the_three_kiro_files_and_traceability` failed with `At index 2 diff: 'counterexample-reduction' != 'motion-variation'` before the expected spec list was updated and passed after. The requirements use EARS lines, the design mentions every CRD id, and all seven tasks carry requirement links.

- [x] 2. CRD-T02 Reduction record, grid and strict inputs
  - `evidence.py`: `ReductionStep`, `ReductionRecord`, optional file names. `reduce.py`:
    `ReductionBudget`, `magnitudes`, strict step and budget validation.
  - _Requirements: CRD-01, CRD-02, CRD-03_
  Evidence: `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_reduce.py`: `57 passed in 14.16s`. Test first: the module failed at import with `ImportError: cannot import name 'reduce'`. Covers the zero-anchored grid, the exact original at the end, a rounded step that reaches the original without a duplicate, strict step and budget values, the record seal and every record consistency guard. Mutants CR01 to CR10, CR16 to CR23 and CR31 to CR38 killed.

- [x] 3. CRD-T03 Measured reduction through the credit ledger
  - `reduce.py`: load the bundle, measure the grid through `SearchEvaluator`, stop at the first
    violation, report already minimal, fail closed on budget and kernel failure, write the reduced
    bundle and its ledger.
  - _Requirements: CRD-01, CRD-02, CRD-03, CRD-04, CRD-05_
  Evidence: `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_reduce.py -k property`: `3 passed, 54 deselected in 5.39s`. The planted 45 degree, -1.2 mm case reduces to -0.6 mm at 1.4 mm and the next smaller step -0.5 mm is `indeterminate` inside the ambiguity band. Every step spends one credit and one native query; a budget stop and a kernel failure leave the original bundle byte-identical and write no reduction file. Mutants CR11 to CR15 killed.

- [x] 4. CRD-T04 Extended bundle writer and replay compatibility
  - `evidence.py`: optional reduction files and provenance in the manifest. `replay.py`: base
    files required, only the two optional files allowed, every listed file hashed. Old bundles
    replay unchanged.
  - _Requirements: CRD-05_
  Evidence: `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_reduce.py tests/test_replay.py`: `85 passed in 19.79s`. The old eight-file bundle replays, the reduced bundle lists `reduction.json` and `reduction-ledger.json` in `manifest.files` with matching SHA-256, a tampered optional file and an unknown extra manifest entry are rejected before the kernel, and the reduced replay matches at 1.4 mm. Mutants CR24 and CR25 killed.

- [x] 5. CRD-T05 `arena reduce` CLI
  - `cli.py`: text and JSON output, exit 1 for a reduced violation, exit 2 for invalid input and a
    failed reduction.
  - _Requirements: CRD-01, CRD-02, CRD-03, CRD-04_
  Evidence: `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_reduce.py -k cli`: `4 passed, 53 deselected in 4.90s`. Text output carries the reduced and next smaller offsets, the seven measured steps and the ledger counts, JSON carries the same values, an invalid budget exits 2 before a kernel call, a budget stop exits 2, and `arena replay` on the reduced bundle exits 1 with `replay: match`. Mutants CR26 to CR28 killed.

- [x] 6. CRD-T06 Native regression and planted-fixture demo
  - `tests/test_reduce_native.py`: real-kernel reduction, fresh-process reduce and replay with
    sockets blocked. Demo: search the planted fixture, reduce the bundle, replay it, quote both
    outputs in `docs/KIRO_USAGE.md` row K37.
  - _Requirements: CRD-01, CRD-05, CRD-06_
  Evidence: `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_reduce_native.py`: `3 passed in 21.49s`; `-k property`: `1 passed, 2 deselected in 24.16s`. The fresh process printed `agent_runtime: not imported`, `REDUCE_EXIT 1`, `REPLAY_EXIT 1` and `replay: match` with internet sockets blocked. The demo commands and their full outputs are quoted in `docs/KIRO_USAGE.md` row K37.

- [x] 7. CRD-T07 Mutants, gates and records
  - `CR` mutants, three gates, `docs/KIRO_USAGE.md` row K37, `docs/progress.md` and
    `docs/development-log.md`.
  - _Requirements: CRD-06_
  Evidence: `.venv/bin/python scripts/mutation_check.py --workdir runs/mut_13 --only 'CR[0-9]+' --python "$PWD/.venv/bin/python"`: `mutants: 38  KILLED=38  SURVIVED=0  CAPPED=0  INVALID=0  BROKEN=0`, `RESULT: every mutant killed, controls clean`, control `85 passed` before and after. `bash scripts/check-fast.sh`: `OK check-fast: 1621 tests passed, no native query issued`; `bash scripts/check-geometry.sh`: `OK check-geometry: 201 native tests passed`; `bash scripts/check-agents.sh`: `OK check-agents: 411 tests passed; all 2233 collected tests belong to a gate`. Floors stay 1564, 198 and 411.