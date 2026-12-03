# Implementation Plan

M6 issue 10. A task turns `[x]` only with an `Evidence:` line holding the command and the observed
result. Tool: Kiro IDE 1.5.49, model amazon-ergo, 2026-12-02, offline except two timed-out
`gh issue view 10` attempts; the owner supplied the issue text. No Groq call, no `GROQ_API_KEY`,
no `npm`, no environment or home-directory inspection.

- [x] 1. RPL-T01 Repair-policy spec and Correctness review
  - `requirements.md` RPL-01 to RPL-08, `design.md` properties 1 to 8 and the Correctness review record.
  - _Requirements: RPL-01, RPL-02, RPL-03, RPL-04, RPL-05, RPL-06, RPL-07, RPL-08_
  Evidence: `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_repo_contract.py`: 47 passed, including `repair-policy` traceability. The Correctness review kept properties 1 to 8 and added 7 and 8; the panel exposed no transcript to this session, so the review is recorded in `design.md` and K36.
- [x] 2. RPL-T02 Policy and frozen validation models
  - `AllowedBinding`, `ClearanceRequirement`, `ValidationCase`, `FrozenValidationSet`, `freeze_validation_cases`, `RepairPolicy`, `default_policy`, policy hash. Test first.
  - _Requirements: RPL-01, RPL-02, RPL-03_
  Evidence: first run `ImportError: cannot import name 'repair_policy'`; after the model, `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_repair_policy.py`: 6 passed. Final file: 41 passed. Mutants PI01 to PI09 and PI46 to PI51 killed.
- [x] 3. RPL-T03 Design revision model and independent hashes
  - `ParameterValue`, `RepairRevision`, `original_revision`, design-revision hash, revision id. Test first.
  - _Requirements: RPL-03, RPL-04_
  Evidence: the revision tests failed with `AttributeError: module 'tolerance_arena.repair_policy' has no attribute 'original_revision'` before the model existed. `test_a_design_edit_changes_only_the_revision_hash` and `test_a_policy_edit_changes_only_the_policy_hash` pass in the 41-test file. Mutants PI11 to PI17, PI52 and PI53 killed.
- [x] 4. RPL-T04 Candidate validation
  - `BindingChange`, `RepairCandidate`, `ValidatedCandidate`, `validate_candidate`: policy hash, stale identity, declared bindings, range, no-change and two-binding rules. Test first.
  - _Requirements: RPL-01, RPL-05_
  Evidence: the candidate tests failed with `AttributeError: ... has no attribute 'validate_candidate'` before the implementation. The final file covers `stale_base_revision`, `policy_hash_mismatch`, `stale_original_policy`, `unsupported_binding`, `out_of_range`, `no_design_change` and a valid two-binding candidate. Mutants PI18 to PI32 killed.
- [x] 5. RPL-T05 Proposal boundary
  - `ProposalScope`, `proposal_scope`: allowed bindings and ranges only, frozen cases never exposed, forged empty frozen set refused. Test first.
  - _Requirements: RPL-02_
  Evidence: the boundary tests failed with `AttributeError: ... has no attribute 'proposal_scope'` before the implementation. `test_the_proposal_scope_exposes_only_allowed_bindings_and_ranges`, `test_frozen_cases_change_the_policy_hash_but_not_the_proposal_scope` and `test_the_proposal_scope_refuses_a_forged_empty_frozen_set` pass. Mutants PI33, PI34 and PI54 killed.
- [x] 6. RPL-T06 Apply and undo
  - `FileDigest`, `EvidenceArtifact`, `RevisionLedger.apply` and `undo`: original revision, file digests and evidence preserved. Test first.
  - _Requirements: RPL-06_
  Evidence: the ledger tests failed with `AttributeError: ... has no attribute 'FileDigest'` before the implementation. `test_apply_and_undo_leave_the_original_files_and_evidence_intact` and the forged-policy, parent and unchanged-revision tests pass. Mutants PI35 to PI45 killed.
- [x] 7. RPL-T07 Properties and PI mutants
  - Ordinary Hypothesis versions of properties 1 to 8 in `tests/test_repair_policy.py`; one `PI` mutant per guard in `scripts/mutation_check.py`; no duplicate mutant ids.
  - _Requirements: RPL-01, RPL-02, RPL-03, RPL-04, RPL-05, RPL-06, RPL-08_
  Evidence: `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_repair_policy.py -k property`: `8 passed, 33 deselected in 10.56s`. `.venv/bin/python scripts/mutation_check.py --workdir runs/mut_10 --only 'PI[0-9]+' --python "$PWD/.venv/bin/python"`: `mutants: 53  KILLED=53  SURVIVED=0  CAPPED=0  INVALID=0  BROKEN=0`, `RESULT: every mutant killed, controls clean`, control 41 passed before and after. The first run had 10 broken malformed mutants and three survivors; the malformed replacements were fixed, a redundant policy-level frozen-hash guard was removed, and a test now covers an undeclared binding that the original happens to carry.
- [x] 8. RPL-T08 Gates, spec contract and K36
  - `tests/test_repo_contract.py` lists `repair-policy`; three gates pass with unchanged floors; `docs/KIRO_USAGE.md` row K36, `docs/development-log.md`, `docs/progress.md` and this plan updated with observed output.
  - _Requirements: RPL-07, RPL-08_
  Evidence: `bash scripts/check-fast.sh`: `OK check-fast: 1605 tests passed, no native query issued`; `bash scripts/check-geometry.sh`: `OK check-geometry: 198 native tests passed`; `bash scripts/check-agents.sh`: `OK check-agents: 411 tests passed; all 2214 collected tests belong to a gate`. `MIN_TESTS` floors unchanged at 1564, 198 and 411. `docs/KIRO_USAGE.md` row K36.