# Implementation Plan

One task per unit of work. Task ids are `SA-T01` and up so parallel issues cannot collide. A task
turns `[x]` only with an `Evidence:` line. Every test is written first and watched to fail for its
recorded reason. No requirement, bound or tolerance changes to make a test pass. `types.py` and its
tests do not change.

- [x] 1. SA-T01 Contract test and the strict sidecar parser
  - Extend `tests/test_repo_contract.py` to expect the `step-assembly` spec and watch it fail, then add
    this spec. Write `tests/assembly/test_assembly_sidecar.py` for the strict document (unknown and
    duplicate keys, aliases, extra documents, numbers, identifiers, schema version, size) and
    `sidecar.parse_sidecar`, `SidecarError` and `Sidecar`.
  - Linked properties: `tests/assembly/test_assembly_sidecar.py::test_property_every_refusal_names_its_field`,
    `tests/assembly/test_assembly_sidecar.py::test_property_a_sidecar_written_back_loads_equal`.
  - _Requirements: SA-01, SA-02, SA-05_
  Evidence: `.venv/bin/python -m pytest -q tests/assembly/test_assembly_sidecar.py` printed `233 passed`; `tests/test_repo_contract.py` printed `47 passed` with `step-assembly` in the expected spec list.
- [x] 2. SA-T02 Units and relations in the parser
  - Add the unit conversion, the unknown-id checks and the wrapping of `AssemblyError` and
    `UnitError`, each behind a test that fails when the check is removed.
  - Linked property: `tests/assembly/test_assembly_sidecar.py::test_property_units_convert_and_never_guess`.
  - _Requirements: SA-02, SA-05_
  Evidence: `.venv/bin/python -m pytest -q tests/assembly/test_assembly_sidecar.py` printed `233 passed`; mutants SX19 to SX28 and SX17 were killed.
- [x] 3. SA-T03 Part paths, hashes and bounded reads
  - Add `step_import.read_bounded`, `sidecar.resolve_part_path` and the file part of
    `sidecar.load_assembly` with a stub reader: absolute, `..`, symlink, missing, oversized, hash
    mismatch, duplicate part, too many parts.
  - Linked properties: `tests/assembly/test_assembly_loading.py::test_property_no_path_outside_the_folder_is_opened`,
    `tests/assembly/test_assembly_loading.py::test_property_a_changed_byte_is_refused_before_the_reader`,
    `tests/assembly/test_assembly_loading.py::test_property_an_oversized_file_is_refused_unread`.
  - _Requirements: SA-03_
  Evidence: `.venv/bin/python -m pytest -q tests/assembly/test_assembly_loading.py` printed `47 passed`; mutants SX01 to SX11 were killed.
- [x] 4. SA-T04 The STEP importer
  - Add `step_import.read_step` and `solid_problem`; native tests for millimetre, inch, foot, metre,
    centimetre and micrometre files, an unknown unit, a missing unit, a junk file, a truncated file,
    a file with no solid, an invalid solid, and the `xstep.cascade.unit` guard.
  - Linked property: `tests/assembly/test_assembly_step_import.py::test_property_volumes_survive_the_file_in_every_unit`.
  - _Requirements: SA-04_
  Evidence: `.venv/bin/python -m pytest -q tests/assembly/test_assembly_step_import.py` printed `44 passed`; mutants SX35 to SX41 were killed.
- [x] 5. SA-T05 Solid choice and the typed assembly
  - Add the solid choice, `load_assembly`, `load_assembly_detailed` and the source string.
  - Linked property: `tests/assembly/test_assembly_loading.py::test_property_a_solid_is_chosen_by_index_or_unique_name`,
    `tests/assembly/test_assembly_loading.py::test_property_loading_twice_gives_equal_assemblies`.
  - _Requirements: SA-04, SA-05_
  Evidence: `.venv/bin/python -m pytest -q tests/assembly/test_assembly_loading.py` printed `47 passed`; mutants SX29 to SX34 and SX42 were killed.
- [x] 6. SA-T06 The `arena assembly` commands
  - Add `assembly/cli.py` and the one hook in `cli.py`; tests with a stub reader and with real files.
  - _Requirements: SA-06, SA-07_
  Evidence: `.venv/bin/python -m pytest -q tests/assembly/test_assembly_cli.py` printed `25 passed`; mutants SX43 and SX45 were killed.
- [x] 7. SA-T07 Samples and documentation
  - Add `scripts/make_assembly_samples.py`, commit the output under `fixtures/assembly/`, record it in
    `fixtures/LICENSES.md`, and write `docs/assembly-sidecar.md` with the tested unit behaviour.
  - _Requirements: SA-08_
  Evidence: `.venv/bin/python -m pytest -q tests/assembly/test_assembly_samples.py` printed `8 passed`; `arena assembly validate fixtures/assembly/hinge.assembly.yaml` exited 0.
- [x] 8. SA-T08 Mutants, gates and the usage log
  - Add `SX01` and up to `scripts/mutation_check.py`, run only `SX[0-9]+`, run the three gates, and add
    row K39 to `docs/KIRO_USAGE.md`.
  - _Requirements: SA-01, SA-02, SA-03, SA-04, SA-05, SA-06, SA-07, SA-08_
  Evidence: `mutation_check.py --only 'SX[0-9]+'` ended `KILLED=43 SURVIVED=1 INVALID=1`; after the SX12 pattern fix and the removal of SX44 (a dead guard, see K39) the 44 mutants SX01 to SX43 and SX45 were all killed. Gates: `OK check-fast: 1994 tests passed`, `OK check-geometry: 229 native tests passed`, `OK check-agents: 411 tests passed`.
