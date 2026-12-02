# Implementation Plan

M1, issue 7. A task turns `[x]` only with an `Evidence:` line holding the command and the observed
result. Tool: Kiro IDE 1.5.49, model amazon-ergo, 2026-12-02, offline except `gh issue view 7`.

- [x] 1. TV-T01 Unit normalization
  - `units.py`: strict quantity parsing, supported unit spellings, decimal conversion, canonical decimals, round-trip properties.
  - _Requirements: TV-02_
  Evidence: `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_units.py`: 51 passed, including the length and angle round-trip properties and rejection of booleans, non-finite values and unknown units. Test first: the file failed at import before `units.py` existed. Mutants TV01 to TV09 killed.

- [x] 2. TV-T02 Canonical hashing
  - `hashing.py`: sorted-key, whitespace-free UTF-8 JSON, plain decimals, SHA-256.
  - _Requirements: TV-03_
  Evidence: `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_hashing.py`: 11 passed, including key order, int/float equality, negative zero and a one-ulp change. Test first: the file failed at import before `hashing.py` existed. Mutants TV10 and TV11 killed.

- [x] 3. TV-T03 Versioned domain models and safe loading
  - Frozen models, `schema_version`, safe YAML/JSON, the registered template, binding and scope validation, policy/design hashes and scenario ids.
  - _Requirements: TV-01, TV-02, TV-03, TV-06_
  Evidence: `tests/test_models.py` (74 tests) and `tests/test_model_guards.py` (45 tests) passed, with `tests/test_units.py` and `tests/test_hashing.py` 202 passed in one run. The tests cover safe `!!python` rejection, multi-document refusal, unknown fields and versions, stale bindings, unsupported templates, empty scopes, key order, unit spelling and hash changes. Test first: the model test file failed at import with `models.py` removed. Mutants TV12 to TV46 killed.

- [x] 4. TV-T04 Separated result levels
  - `QueryResult`, `ConstraintResult`, `VerificationResult`, `CampaignResult`, `Scope`; failed/indeterminate/unknown never satisfied; inclusion; ambiguity band; pair-scoped campaign.
  - _Requirements: TV-04, TV-08_
  Evidence: the linked property run printed `9 passed in 1.48s`, including the campaign aggregation property and the ambiguity and unclassified-relation properties. `tests/test_models.py` covers failed execution, inclusion, threshold ambiguity, one violation with an indeterminate point, and the pair-scoped statement. Mutants TV47 to TV78 killed.

- [x] 5. TV-T05 Fixture command
  - `arena fixture rotating-pin`, stdout or `--output` with `mechanism.yaml` and `scenario.json`, `--json` with both hashes.
  - _Requirements: TV-05_
  Evidence: `tests/test_typed_cli.py` (21 tests) passed, including the written sidecar, the stdout YAML, the JSON hashes, an unknown template and an output path that is a file. `arena fixture rotating-pin` writes a spec whose policy hash equals `models.fixture_spec()`. Mutants TV89 and TV93 killed.

- [x] 6. TV-T06 Validate-spec command
  - `arena validate-spec`, text and JSON, exit 0/2, no kernel query.
  - _Requirements: TV-06_
  Evidence: `tests/test_typed_cli.py` passed valid, stale-binding, missing-file and directory cases, in text and JSON, with exit 0 or 2 and no measurement call. The command imports `models` only; the typed import test printed `offline`. Mutants TV79, TV90, TV91 and TV92 killed.

- [x] 7. TV-T07 Typed verify command
  - `arena verify --spec --scenario`, typed result, failed execution, ambiguity, edited-design refusal, legacy mode unchanged.
  - _Requirements: TV-07_
  Evidence: `tests/test_typed_cli.py` passed with an injected kernel: nominal 2.0 mm `satisfied` exit 0, adverse 0.8 mm `violated` exit 1, failed query execution `failed` exit 2, -0.5 mm `within_ambiguity_band` exit 2, and edited design refused. `tests/test_typed_native.py` against the real kernel: `3 passed in 1.99s`. Mutants TV80 to TV88 and TV94 to TV98 killed.

- [x] 8. TV-T08 Gates, properties and mutants
  - Linked property tests in the IDE and in ordinary pytest, `check-fast.sh`, `check-geometry.sh`, `check-agents.sh`, `TV` mutants, floors raised, K14 logged.
  - _Requirements: TV-01, TV-02, TV-03, TV-04, TV-05, TV-06, TV-07, TV-08_
  Evidence: linked property run in the IDE session: `9 passed in 1.48s`. `bash scripts/check-fast.sh`: `OK check-fast: 888 tests passed, no native query issued`; `bash scripts/check-geometry.sh`: `OK check-geometry: 165 native tests passed`; `bash scripts/check-agents.sh`: `OK check-agents: 332 tests passed; all 1385 collected tests belong to a gate`. `.venv/bin/python scripts/mutation_check.py --workdir runs/mut_7 --only 'TV[0-9]+' --python "$PWD/.venv/bin/python"`: `mutants: 97  KILLED=97  SURVIVED=0  CAPPED=0  INVALID=0  BROKEN=0`, `RESULT: every mutant killed, controls clean` (control 198 passed before and after). Floors: 888, 165, 332.