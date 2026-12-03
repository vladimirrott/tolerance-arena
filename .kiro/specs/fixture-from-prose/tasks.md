# Implementation Plan

Issue 23, Kiro IDE 1.5.49, model amazon-ergo, 2026-12-02, baseline 1c4fd87 on main. Offline
except `gh issue view 23`. A task turns `[x]` only with an `Evidence:` line holding the command
and the observed result. The `MIN_TESTS` floors stay 1564, 198 and 411; the integrator sets them.

- [x] 1. FP-T01 Spec and Correctness review
  - `.kiro/specs/fixture-from-prose/requirements.md`, `design.md`, `tasks.md`; properties 1 to 8 reviewed in Correctness; the repository contract test accepts the new spec.
  - _Requirements: FP-01, FP-02, FP-03, FP-04, FP-05, FP-06, FP-07, FP-08, FP-09_
  Evidence: `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_repo_contract.py`: `47 passed in 1.17s`, including the new spec directory, its EARS lines, requirement links and Evidence lines. The design records the Correctness review: kept 1 to 5, rewrote 3 to an explicit tolerance comparison, added 6, 7 and 8. Before the spec existed, the same test failed with `At index 2 diff: 'fixture-from-prose' != 'motion-variation'`.

- [x] 2. FP-T02 Proposal types and spec builder, test first
  - `prose_fixture.py`: frozen `Quantity` and `FixtureProposal`, `build_spec`, questions, unit conversion, quote grounding, unsupported mechanism and prompt-injection screens, the issue 7 target type.
  - _Requirements: FP-01, FP-02, FP-03, FP-06_
  Evidence: `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_prose_fixture.py`: `58 passed in 1.70s`; the `-k property` selection printed `5 passed, 53 deselected in 1.09s`. Test first: the module failed at import with `ImportError: cannot import name 'prose_fixture'`. The literal issue sentence returns questions for `obstacle_radius` and `cylinder_height`; `2 cm` becomes 20 mm, `inch` is refused, and missing fields never read the template. Mutants FB01, FB02, FB03, FB06, FB07, FB10, FB11, FB12, FB13 and FB16 killed.

- [x] 3. FP-T03 Kernel-measured echo and tolerance, test first
  - `prose_fixture.py`: lazy build123d solids, six measured dimensions, the 1e-6 mm and 1e-6 deg comparison, echo rows, refusal on a mismatch.
  - _Requirements: FP-04_
  Evidence: `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_prose_fixture_native.py`: `4 passed in 5.45s`. Real solids measure 2, 40, 2, 8, 46 mm and 45 degrees; a deliberately oversized pin is refused with `built_value_mismatch`. Test first: the file failed at import before `prose_fixture` existed. Mutants FB04, FB05 and FB14 killed.

- [x] 4. FP-T04 Confirmation gate and two commands, test first
  - `prose_fixture.py`: the 12-character hash and constant-time confirmation. `cli.py`: `fixture-from-prose` writes the echo and the spec and runs no clearance query; `verify-fixture --confirm` re-measures and only then uses `require_verifiable`, `evaluate` and `typed_verification`.
  - _Requirements: FP-05_
  Evidence: `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_prose_cli.py`: `9 passed in 5.35s`. The first command writes the spec with a counting clearance measure at 0 calls; the matching hash runs one query and prints `verdict: satisfied`; a wrong hash, a changed description, a changed spec and a confirmed non-nominal design each stop at 0 calls. The real-kernel echo printed `confirmation_sha256: dbd32369d960` and `clearance verification: not run`. Mutants FB08, FB09 and FB15 killed.

- [x] 5. FP-T05 One-request Strands wiring and prompt, test first
  - `agents/fixture_builder.py`, `agents/prompts/fixture_builder.md`, the `FixtureProposal` output-tool allowlist union in `agents/provider.py`; one request without domain tools, one-request budget, typed malformed-output error, no runtime import from a normal command.
  - _Requirements: FP-07_
  Evidence: `.venv/bin/python -m pytest -q -p no:cacheprovider tests/agents/test_fixture_builder.py`: `6 passed in 2.47s`. The fake wire saw one request whose only tool is `FixtureProposal`, with `temperature 0.2`, `max_completion_tokens 2000`, `reasoning_format hidden`, no `response_format` and `model_requests` used 1 of limit 1. A text answer and a malformed answer each stop at one request with `no_structured_output`. `tests/test_agent_isolation.py` passes with the new runtime module. Mutants FB17 and FB18 killed.

- [x] 6. FP-T06 Live script and sanitized record, test first
  - `scripts/fixture_live_run.py`: environment-only key, refusal without it, no print or write of the key, exclusive record under `runs/`, sanitized proposal/spec/measurement/hash record, offline test with a fake transport.
  - _Requirements: FP-08_
  Evidence: `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_fixture_live_run.py`: `5 passed in 2.51s`. A missing key exits 2 and writes nothing; the key is removed from `os.environ` before the builder; the record holds the spec, measured dimensions and echo hash and no key; an existing record is not overwritten. Test first: the script did not exist. Mutants FB19, FB20 and FB21 killed. The live script is written and not run in this session.

- [x] 7. FP-T07 Mutants, gates and records
  - `FB` mutants for every guard and the duplicate-id check; the three gates at or above their floors; `docs/KIRO_USAGE.md` row K35 and evidence; `docs/progress.md`; the echo output for the complete example description.
  - _Requirements: FP-09_
  Evidence: `.venv/bin/python scripts/mutation_check.py --workdir runs/mut_23 --only '^FB' --python "$PWD/.venv/bin/python"`: `mutants: 21  KILLED=21  SURVIVED=0  CAPPED=0  INVALID=0  BROKEN=0`, `RESULT: every mutant killed, controls clean`, control 82 passed before and after; the duplicate-id grep printed nothing. `bash scripts/check-fast.sh`: `OK check-fast: 1631 tests passed, no native query issued`; `bash scripts/check-geometry.sh`: `OK check-geometry: 202 native tests passed`; `bash scripts/check-agents.sh`: `OK check-agents: 422 tests passed; all 2255 collected tests belong to a gate`. Floors unchanged at 1564, 198 and 411. K35 logged.