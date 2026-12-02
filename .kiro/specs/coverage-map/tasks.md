# Implementation Plan

One task per unit of work. Task ids are `CM-T01` and up so parallel issues cannot collide. A task
turns `[x]` only with an `Evidence:` line. Every code and contract test is written first and watched
to fail for its recorded reason. No requirement, bound or tolerance changes to make a test pass.

- [ ] 1. CM-T01 Sanitised records and the contract test
  - Extend `tests/test_repo_contract.py` to expect the `coverage-map` spec, watch it fail, then add
    this spec. Commit the four records under `assets/recorded/` unchanged after a credential and
    credentialed-URL scan. Add `load_record`, `credential_found`, `credentialed_url_found` and their
    tests, including the Hypothesis property with a generated key and a generated URL.
  - Linked property: `tests/test_coverage_plot.py::test_property_a_committed_record_holds_no_credential_or_credentialed_url`.
  - _Requirements: CM-01_
- [ ] 2. CM-T02 Oracle outline and region properties
  - Add `gap`, `violation_outline`, `point_in_polygon`, `region_minimum` and the dense-scan test,
    plus the Hypothesis property away from the boundary.
  - Linked property: `tests/test_coverage_plot.py::test_property_the_region_is_the_oracle_sub_requirement_region`.
  - _Requirements: CM-03_
- [ ] 3. CM-T03 Renderer, measured order, baseline grid and themes
  - Add `render`, `baseline_points`, `caption`, `slug`, `output_name` and `main`; the measured-order
    and baseline tests, the light and dark structural tests, and the committed-file equality test.
  - Linked properties: `tests/test_coverage_plot.py::test_property_the_drawn_points_are_the_measured_rows_in_request_order`,
    `tests/test_coverage_plot.py::test_property_the_baseline_crosses_are_the_record_grid`.
  - _Requirements: CM-02, CM-04_
- [ ] 4. CM-T04 README figures and asset documentation
  - Embed the 19-pose map and the failure-found map side by side with the caption, document the
    command and the inputs in `assets/README.md`, and test both texts.
  - Linked property: `tests/test_coverage_plot.py::test_the_readme_shows_the_two_runs_and_claims_no_rate`.
  - _Requirements: CM-05_
- [ ] 5. CM-T05 Mutants, gates, SVG review and the usage log
  - Add `CM01` and up to `scripts/mutation_check.py`, run only `CM[0-9]+`, run the three gates, raise
    the `MIN_TESTS` floors, look at all eight SVGs in the IDE image preview, record what was seen and
    fixed, and add row K31 to `docs/KIRO_USAGE.md` and the counts to `docs/progress.md`.
  - _Requirements: CM-01, CM-02, CM-03, CM-04, CM-05_