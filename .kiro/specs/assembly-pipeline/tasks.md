# Implementation Plan

Issue 53. A task turns `[x]` only with an `Evidence:` line holding the command and the observed
result. Phase 1 was the spec (commit f1939b9). Phase 2 started with the loader (issue 50), the measurement
code (issue 51), the families (issue 52) and the STEP samples (issue 56) in the checkout, and began
with the check of the assumptions in `design.md`. Do not edit `assembly/sidecar.py`, `step_import.py`, `cli.py`,
`pose.py` or `measure.py`.

- [x] 1. AP-T01 Spec and repository contract
  - `.kiro/specs/assembly-pipeline/`: requirements, design, properties, this plan; the spec name list in `tests/test_repo_contract.py` gains `assembly-pipeline`.
  - _Requirements: AP-01, AP-02, AP-03, AP-04, AP-05, AP-06, AP-07, AP-08, AP-09, AP-10, AP-11, AP-12_
  Evidence: `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_repo_contract.py -k "feature_spec or spec_validator"` first printed `1 failed, 1 passed` with `assembly-pipeline: requirement 'AP-12: Documentation states the scope' has no EARS 'WHEN ... SHALL ...' line`; after AP-12 was rewritten with `WHEN`, the full file printed `47 passed in 0.45s`. The design holds 13 properties. The Kiro IDE Correctness panel could not be read from this session, so its result is pending; the review in `design.md` is the author's.

- [x] 2. AP-T02 Golden pin output, before any source change
  - Capture the pin command output of property 1 into `tests/data/`, twice, and compare. Commit before AP-T03. Check assumptions A1 to A9 against the real #50 and #51 code and write the result into `design.md`.
  - _Requirements: AP-01, AP-09, AP-10_
  Evidence: `tests/test_pin_output_golden.py` stores 14 pin command outputs (`tests/data/pin_golden.json`) captured before the first source change, twice with `cmp` equal. `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_pin_output_golden.py`: `3 passed`; the same test passed after every later source change and the gates. Assumptions A1 to A11 were checked against the code (see `design.md`): A2, A4, A6, A8 and A10 were wrong or only partly right and the design was corrected.

- [x] 3. AP-T03 Injection seams in search and report
  - `SearchSpace` limits, `SearchEvaluator` and `run_search` evaluate, scenario type, result type and pair label; report section rendering split. Defaults reproduce the pin path.
  - _Requirements: AP-01, AP-03, AP-06, AP-09_
  Evidence: `tests/assembly/test_assembly_seams.py`: first run `8 failed, 1 passed` (`TypeError: unexpected keyword argument`, `no attribute 'render_document_markdown'`), then `9 passed`. `SearchSpace.limits` and `domain`, `SearchEvaluator` and `run_search` `settings`, `check`, `evaluate`, `result_type`, `pair_label`, and `report.render_document_markdown` and `render_document_html`, all with the pin defaults. Mutants AP87 to AP96 killed.

- [x] 4. AP-T04 Assembly context and result types
  - `assembly/context.py`, `assembly/results.py`: domain from the assembly, refusal without clamping, verdict by `classify_clearance`, fail-closed rules, reference or second measurement.
  - _Requirements: AP-02, AP-03, AP-04_
  Evidence: `tests/assembly/test_assembly_context.py` and `test_assembly_results.py`: collection failed with `No module named 'tolerance_arena.assembly.context'`, then `19 passed` and `25 passed`. Properties 3 and 7 run as Hypothesis tests. Mutants AP01 to AP24, AP98 and AP99 killed (AP15 and AP20 survived once and got tests).

- [x] 5. AP-T05 Adapter and sweep
  - `assembly/adapter.py`: load a sidecar or a family, build the measure function; `sweep` on a grid with scope statement.
  - _Requirements: AP-02, AP-04, AP-05_
  Evidence: `tests/assembly/test_assembly_provenance.py`: `ModuleNotFoundError` for `pipeline` and `provenance` first, then `18 passed`, `20 passed` after two more tests. Sidecar and family handles, source errors before any solid exists, the measurer with one or two independent children. Mutants AP25 to AP34 and AP40 killed.

- [x] 6. AP-T06 Bounded search on an assembly
  - Run `run_search` with the assembly space and evaluator; credits against budget, native queries against calls, confirmation, same-seed determinism.
  - _Requirements: AP-03, AP-06_
  Evidence: `tests/assembly/test_assembly_search.py`: `8 failed, 2 passed` (`pipeline.run_search` missing), then `11 passed`. Property 4: credits at most the budget and ledger native queries equal measure calls, over seeded and Sobol, 25 examples. Mutants AP35 to AP39 killed.

- [x] 7. AP-T07 Provenance and assembly bundle
  - `assembly/provenance.py`, `assembly/bundle.py`: hashes of the sidecar and STEP files or the family id, version and parameters; counterexample binds every evidence file; wrong-kind refusal.
  - _Requirements: AP-07_
  Evidence: `tests/assembly/test_assembly_bundle.py`: collection error before `bundle.py`, then `48 passed`. Seven evidence files and a manifest of kind `assembly`; the counterexample binds six file hashes; 18 consistent forgeries, a changed byte of each file, a manifest-only recompute and the wrong loaders are refused. Mutants AP41 to AP60 killed (AP53 survived once and got a stronger forgery).

- [x] 8. AP-T08 Offline replay that fails closed
  - `assembly/replay.py`: re-hash sources, check version, refuse before any measurement, name the changed file or versions, compare verdict and distance.
  - _Requirements: AP-07, AP-08_
  Evidence: `tests/assembly/test_assembly_replay.py`: collection error before `replay.py`, then `12 passed`. A changed STEP file, sidecar, missing file, bundle file or family version refuses the replay with the reason and the measurer factory is never called. Mutants AP61 to AP66 killed.

- [x] 9. AP-T09 One-page report
  - `assembly/report.py`: sections from stored records, unit from the joint kind, reference source, scope limits, replay command.
  - _Requirements: AP-09_
  Evidence: `tests/assembly/test_assembly_report.py`: `23 passed`, three bundle kinds (sidecar, family, prismatic). Property 12: every row value is a node of a stored record; the static text holds no digit; the HTML requests nothing from outside. Mutants AP67 to AP71 killed.

- [x] 10. AP-T10 The five commands
  - `assembly/commands.py` and one registration call: `verify`, `sweep`, `search`, `replay`, `report`, exit codes by `exit_code_for`, source selection errors.
  - _Requirements: AP-10_
  Evidence: `tests/assembly/test_assembly_commands.py`: `TypeError: main() got an unexpected keyword argument 'measurer_factory'`, then `24 passed`, with the 27 issue 50 CLI tests unchanged and green in the same run (`51 passed`). The five commands are added to the parser of `assembly/cli.py`; `tolerance_arena/cli.py` is not edited. Mutants AP72 to AP86 and AP97 killed.

- [x] 11. AP-T11 Acceptance chain on a family and a STEP sidecar
  - `tests/test_assembly_native.py`: for each family the four-point sweep reads the requirement as met, the search finds the planted violation within the default budget, replay matches offline; the same on a STEP sidecar; a changed STEP file, sidecar or family version refuses replay with the reason. Needs issue 52 for the planted cases.
  - _Requirements: AP-05, AP-06, AP-07, AP-08_
  Evidence: `tests/assembly/test_assembly_pipeline_native.py`: `8 passed` on the real kernel (three families, `latch-hook` and `drawer-carriage` as sidecars, a fresh-process replay that imports no agent runtime, the version refusal and the pin output after assembly checks). One failure was logged: the fresh-process check first banned `requests`, which the existing pin replay also imports; it now bans the same modules as `tests/test_replay_native.py`. Chain output in `docs/assembly-sidecar.md`.

- [x] 12. AP-T12 Mutants for the new guards
  - `AS` mutants in `scripts/mutation_check.py`, one per guard of AP-11.1, each killed by a named test.
  - _Requirements: AP-11_
  Evidence: `scripts/mutation_check.py` gained AP01 to AP99. Three chunks (AP01 to AP33, AP34 to AP66, AP67 to AP97) ran in parallel: `KILLED=31 SURVIVED=2`, `KILLED=32 SURVIVED=1`, `KILLED=31`. The three survivors (AP15, AP20, AP53) each got a test and a rerun: `KILLED=3`. AP98 and AP99 were added after a review of redundant guards and killed. All 99 killed, controls clean. Not mutated, with the reason: `revalidate_instances` on `AssemblyScenario` (the range check after it repeats the validation, so no behaviour differs) and the `overlap` clause in the relation (it is implied by `distance == 0`, which `AssemblyMeasurement` enforces).

- [x] 13. AP-T13 Documents, gates and proof
  - `docs/assembly-sidecar.md` additions, `docs/development-log.md`, `docs/progress.md`; the three gates; `MIN_TESTS` raised where tests were added, none lowered; chain output, pin output, gate output and the mutant run recorded.
  - _Requirements: AP-11, AP-12_
  Evidence: `bash scripts/check-fast.sh`: `OK check-fast: 2886 tests passed`, floor 2692 raised to 2886. `GEOMETRY_TIMEOUT_S=3000 bash scripts/check-geometry.sh`: `OK check-geometry: 346 native tests passed` in 865.71 s, floor 338 raised to 346; the first run with the default 900 s limit hit `native tests hit the hard timeout (exit 124)` on a loaded machine. `bash scripts/check-agents.sh`: `OK check-agents: 437 tests passed; all 3669 collected tests belong to a gate`, floor 437 unchanged (no agent test was added). `docs/assembly-sidecar.md` has the commands, bundle, replay, reference rule, observed chain output and limits. `docs/progress.md` was not edited, as instructed.
