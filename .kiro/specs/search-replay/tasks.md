# Implementation Plan

M3, issue 9. A task turns `[x]` only with an `Evidence:` line holding the command and the observed
result. Tool: Kiro IDE 1.5.49, model amazon-ergo, 2026-12-02, offline except `gh issue view 9`.

- [x] 1. SR-T01 Spec and repository contract
  - `.kiro/specs/search-replay/`: requirements, design, properties and this plan.
  - _Requirements: SR-01, SR-02, SR-03, SR-04, SR-05, SR-06, SR-07_
  Evidence: `tests/test_repo_contract.py::test_every_feature_spec_has_the_three_kiro_files_and_traceability` failed with `At index 3 diff: 'typed-verifier' != 'search-replay'` before the spec existed and passed after the three files were written. The design holds eight properties and the Correctness review.

- [x] 2. SR-T02 Persisted credit ledger
  - `ledger.py`: strict budgets, reserve before query, separate native counts, cache, rejected requests, terminal states, seal and restart reconciliation.
  - _Requirements: SR-02, SR-03_
  Evidence: `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_ledger.py`: `24 passed in 0.96s`. Test first: `ImportError: cannot import name 'ledger'`. Covers reserve-before-query, cache hits, rejected requests, retries, confirmations, polishing, terminal states, seal and sequence validation, restart with the remaining budget and findings. Mutants BS01 to BS12 killed.

- [x] 3. SR-T03 Bounded search and evaluator
  - `search.py`: diagnostics, seeded random, Sobol, SciPy differential evolution, confirmation, cancellation, exhaustion and latency.
  - _Requirements: SR-01, SR-02, SR-03, SR-06_
  Evidence: `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_search.py`: `69 passed in 19.41s`. Test first: `ImportError: cannot import name 'search'`. The same seed gives the same candidates, every finding re-measures as violated, cancellation and exhaustion keep findings, and credits and native queries match. A real failure was found and fixed: SciPy wraps a `BudgetExhausted` from the initial population in `RuntimeError`; `test_differential_evolution_budget_exhaustion_is_a_result_not_an_exception` failed with that `RuntimeError` and now passes for budgets 11, 12 and 13. Mutants BS13 to BS35 and BS52 killed.

- [x] 4. SR-T04 Counterexample evidence bundle
  - `evidence.py`: eight files, canonical JSON, manifest hashes, environment, replay policy and report.
  - _Requirements: SR-04_
  Evidence: `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_evidence.py`: `7 passed in 5.64s`. Test first: `ImportError: cannot import name 'evidence'`. The bundle holds the frozen specification, design, scenario, typed result, environment, algorithm, budget, completion reason and replay policy, with a manifest hash for every evidence file. Mutants BS36 to BS41 killed.

- [x] 5. SR-T05 Offline replay and CLI
  - `replay.py`, `cli.py`: `arena replay`, tamper and stale rejection, numerical and verdict comparison, no agent runtime.
  - _Requirements: SR-05_
  Evidence: `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_replay.py`: `28 passed in 12.32s`. Test first: the replay tests failed before the CLI and replay module existed. Covers matching replay, numerical and verdict mismatch, tampered files, manifest and counterexample seals, stale replay policy, a changed requirement, missing files and the no-agent-import subprocess check. Mutants BS38, BS39 and BS42 to BS51 killed.

- [x] 6. SR-T06 Search CLI and latency record
  - `cli.py`: `arena search`, JSON and text output, exit codes, bundle export, latency over seeds.
  - _Requirements: SR-01, SR-04, SR-06_
  Evidence: `.venv/bin/arena search --spec runs/issue9_demo/mechanism.yaml --budget 12 --seed 42 --output runs/issue9_demo/bundle` printed `conclusion: failure_found`, `angle_deg=45 offset_mm=-1.2 native_gap_mm=0.8 verdict=violated`, `latency_s: 4.396723`, exit 1, and wrote all eight bundle files. Real in-process latency over seeds 1, 2 and 3 was `0.239934`, `0.253542` and `0.222854` s, each `failure_found` at 45 degrees and -1.2 mm with 12 credits and 12 native queries. No AI advantage claim appears.

- [x] 7. SR-T07 Native regressions and fresh-process replay
  - `tests/test_search_native.py`, `tests/test_replay_native.py`: real kernel search, findings re-measured, fresh-process replay within 1e-5 mm.
  - _Requirements: SR-05, SR-06_
  Evidence: `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_search_native.py tests/test_replay_native.py`: `8 passed in 18.63s`; `-k property`: `2 passed, 6 deselected in 23.12s`. A fresh process ran `arena replay runs/issue9_demo/bundle` and printed `replay: match`, `stored_verdict: violated`, `replayed_verdict: violated`, `stored_distance_mm: 0.7999999999999959`, `replayed_distance_mm: 0.7999999999999959`, `distance_difference_mm: 0.0`, `numerical_match: true`, exit 1. The native subprocess also printed `agent_runtime: not imported`.

- [x] 8. SR-T08 Contract, gates, mutants and records
  - `BS` mutants, floors, `docs/KIRO_USAGE.md` row K27, `docs/progress.md` counts.
  - _Requirements: SR-07_
  Evidence: `.venv/bin/python scripts/mutation_check.py --workdir runs/mut_9 --only 'BS[0-9]+' --python "$PWD/.venv/bin/python"`: `mutants: 52  KILLED=52  SURVIVED=0  CAPPED=0  INVALID=0  BROKEN=0`, `RESULT: every mutant killed, controls clean`, control `128 passed` before and after. `bash scripts/check-fast.sh`: `OK check-fast: 1441 tests passed, no native query issued`; `bash scripts/check-geometry.sh`: `OK check-geometry: 191 native tests passed`; `bash scripts/check-agents.sh`: `OK check-agents: 346 tests passed; all 1983 collected tests belong to a gate`. Floors 1441, 191 and 346. Property runs: fast `-k property` `4 passed, 119 deselected in 7.28s`; native `-k property` `2 passed, 6 deselected in 23.12s`.