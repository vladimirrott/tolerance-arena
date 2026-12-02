# Implementation Plan

One task per requirement. The feature code belongs to the CLI issues; this spec, its property tests and the evaluation steering file are issue 36. A task turns `[x]` only with an `Evidence:` line. A property test that is waiting for its CLI issue carries `xfail(strict=True)` and the issue number; the implementing issue removes the marker when the code lands.

- [x] 1. AT-T01 Declared parameter box (Kiro CLI, issue #29)
  - Implement `ParameterBox`, the gateway box check before the kernel, the baseline grid from the box, the record field and the `--angle-range` / `--offset-range` script arguments. Keep `verify.validate_scenario` at the full fixture bounds.
  - Linked property: `tests/test_agent_gateway.py::test_property_a_declared_box_never_lets_an_outside_scenario_reach_the_kernel`.
  - _Requirements: AT-01_
  Evidence: Kiro CLI, issue 29, commit 2eb8950, recorded as K08 in `docs/KIRO_USAGE.md`: `OK check-fast: 657 tests passed, no native query issued`, `OK check-geometry: 161 native tests passed`, `OK check-agents: 332 tests passed; all 1150 collected tests belong to a gate`, and 21 `AGX` mutants killed. Re-verified in Kiro IDE on 2026-12-02 (K13): the linked property test passed.

- [ ] 2. AT-T02 First-message problem statement (Kiro CLI, issue #30)
  - Render the first user message from `Gateway.describe_problem`, drop `describe_problem` from the failure analyst manifest and allowlist, and update the number rule. Remove the `xfail` marker from the linked property test.
  - Linked property: `tests/agents/test_analyst.py::test_property_the_first_user_message_carries_only_declared_numbers`.
  - _Requirements: AT-02_

- [x] 3. AT-T03 Labelled terminal analysis (Kiro CLI, issue #31)
  - Add `analysis_source`, the harness summary, the zero-completed case and the last-request notice. Remove the `xfail` marker from the linked property test.
  - Linked property: `tests/agents/test_record.py::test_property_a_run_with_a_completed_evaluation_ends_with_a_labelled_analysis`.
  - _Requirements: AT-03_
  Evidence: Kiro CLI, issue 31, recorded as K22 in `docs/KIRO_USAGE.md`: the linked property test passed, `OK check-fast: 1197 tests passed, no native query issued`, `OK check-geometry: 165 native tests passed`, `OK check-agents: 353 tests passed; all 1719 collected tests belong to a gate`, and `mutants: 3  KILLED=3  SURVIVED=0  CAPPED=0  INVALID=0  BROKEN=0` for `EA01` to `EA03` with clean controls.

- [ ] 4. AT-T04 Boundary-value sampling guidance (Kiro CLI, issue #32)
  - Add the corners, edge midpoints, both-ends and both-sides procedure to the prompt, with no pose or gap. Remove the `xfail` marker from the linked property test.
  - Linked property: `tests/agents/test_analyst.py::test_property_the_prompt_teaches_boundary_sampling_without_a_pose_or_gap`.
  - _Requirements: AT-04_

- [ ] 5. AT-T05 Verifier-derived coverage (Kiro CLI, issue #33)
  - Add the `coverage` block to `evaluate_scenarios`, with distinct completed poses, the third bins, the unsampled ends and the smallest gap. Remove the `xfail` marker from the linked property test.
  - Linked property: `tests/test_agent_gateway.py::test_property_coverage_equals_recomputation_and_counts_never_decrease`.
  - _Requirements: AT-05_

- [ ] 6. AT-T06 Registered evaluation and honest tallies (Kiro CLI, issues #34 and #35)
  - Commit `docs/analyst-evaluation-protocol.md` before any recorded run, implement `scripts/analyst_eval.py` with `wilson_95`, `not_scored_cause` and `tally`, then publish the raw tallies in `docs/analyst-evaluation.md`. Remove the `xfail` marker from the linked property test.
  - Linked property: `tests/test_analyst_eval.py::test_property_a_not_scored_run_never_tallies_as_no_failure_found`.
  - _Requirements: AT-06_
  - Progress (Kiro CLI, issue 34, K28, 2026-12-02): protocol committed at `9037733abef416b767889770ff9af4a1f2710e2c`, `scripts/analyst_eval.py` and 16 offline tests implemented, `TL01` to `TL12` killed, gates `OK check-fast: 1328 tests passed`, `OK check-geometry: 183 native tests passed`, `OK check-agents: 381 tests passed; all 1892 collected tests belong to a gate`. The smoke run is pending the owner's authorization. Issue #35 publishes `docs/analyst-evaluation.md`.

- [x] 7. AT-T07 Kiro IDE: analyst-tuning spec, Correctness review and evaluation steering (issue #36)
  - Write requirements AT-01 to AT-06, review the candidate properties in the Correctness workflow, add the property tests, add `.kiro/steering/evaluation-discipline.md`, extend the contract test, and log row K13.
  - _Requirements: AT-01, AT-02, AT-03, AT-04, AT-05, AT-06_
  Evidence: Kiro IDE 1.5.49, 2026-12-02, row K13 in `docs/KIRO_USAGE.md`: the contract test failed before the spec files existed and passed after them; the Correctness review kept 1 and 3, rewrote 2, 4 and 5, dropped none and added 6; the property tests ran with the blocked ones failing for their recorded reasons; the three gates and the `AT` mutants passed.