# Implementation Plan

M6 issue 16. Tool: Kiro CLI, model amazon-ergo, 2026-12-03, baseline 9a0a781, offline except
`gh issue view 16`. No Groq call and no `GROQ_API_KEY`. Model paths use a scripted model and a fake
wire. A task turns `[x]` only with an `Evidence:` line holding the command and observed result.
The first session ended at its time limit with the work uncommitted. The continuation fixed the two
remaining fast-gate failures, added the guard tests and `RP` mutants, ran the gates and the live
replay, and committed.

- [x] 1. RP-T01 Repair-proposal spec and frozen plan
  - `requirements.md` RP-01 to RP-10, `design.md` properties 1 to 9. Plan generation, sealed plan,
    pre-proposal validation boundary and campaign creation. Test first.
  - _Requirements: RP-01, RP-02, RP-10_
  Evidence: `.venv/bin/python -m pytest tests/test_repair.py tests/test_repair_guards.py -q -p no:cacheprovider`: 59 passed, including the 57 grid, 32 Sobol and source-replay plan, the pre-proposal freeze and the re-sealed plan guards. Mutants RP15 and RP17 to RP21 killed.
- [x] 2. RP-T02 Proposal review and restricted role
  - One-binding proposal, manual edit provenance, controller-computed diff, fixed policy display,
    repair gateway, grounded ids and numbers, one AI proposal per invocation. Test first.
  - _Requirements: RP-02, RP-03_
  Evidence: `.venv/bin/python -m pytest tests/agents/test_repair_role.py -q -p no:cacheprovider`: 17 passed, including the three-tool manifest, the design note, one candidate for a multi-binding policy, grounded numbers, the proposal limit and HTTP 429. Mutants RP55 to RP67 killed.
- [x] 3. RP-T03 Design-specific measurement and source screening
  - Optional nominal radius in verifier, worker and realized fixture; repair result identity;
    explicit candidate creation, source-case result and `source_case_fixed`. Test first.
  - _Requirements: RP-04_
  Evidence: `bash scripts/check-geometry.sh`: `OK check-geometry: 266 native tests passed`, including real source gaps 0.8 mm at 46.0 mm and 1.6 mm at 46.8 mm and the design-specific identities. Mutants RP22 to RP25 and RP36 killed.
- [x] 4. RP-T04 Reserved paired validation and comparison
  - 200-credit cap, 180 reservation, 8 screenings, duplicate delivery, fresh 90 by 2 evaluation,
    interruption, separate outcomes and advisory guard, synchronized curves and geometry. Test
    first.
  - _Requirements: RP-05, RP-06, RP-09_
  Evidence: the fast repair files ran 59 passed, including the 181-call paired run, the 46.7 mm ambiguity case, interruption, the advisory guard and the displacement. The native test ran 180 fresh paired queries with candidate outcome `no_failure_found` and guard `met`. Mutants RP26 to RP44 killed.
- [x] 5. RP-T05 Comparison bundle and offline replay
  - Sealed self-contained bundle, strict load, fresh-process replay of both designs, replay
    mismatch and interrupted bundle honesty. Test first.
  - _Requirements: RP-07, RP-09_
  Evidence: a native scratch bundle `comparison-07ef8f8133607019` replayed with `.venv/bin/python -m tolerance_arena.cli repair-replay bundle --json --in-process`: `"replay": "match"`, `"complete": true`, `"model_required": false`, `"checks": 182`, `"mismatches": []`. Mutants RP45 to RP52 killed.
- [x] 6. RP-T06 Apply and undo
  - Completed-comparison precondition, explicit controller apply and undo over the issue 10 ledger,
    original files and evidence preserved. Test first.
  - _Requirements: RP-08_
  Evidence: the fast repair files include `test_apply_and_undo_are_controller_actions_and_preserve_the_original`, `test_an_interrupted_bundle_replays_only_its_completed_evidence` and the foreign-ledger guard. Mutants RP53 and RP54 killed.
- [x] 7. RP-T07 Native proof and RP mutants
  - Real 0.8 and 1.6 mm source measurements, actual placement, 180 fresh paired queries, offline
    replay, and one mutant per new guard from RP15 upward.
  - _Requirements: RP-04, RP-05, RP-07, RP-09, RP-10_
  Evidence: `bash scripts/check-geometry.sh`: 266 passed. The `RP` mutant runs used parallel chunks under `runs/mut_16_a` to `runs/mut_16_f`, then the exact `--only '^RP[0-9]+$'` run in `runs/mut_16`: 66 mutants, all killed, controls clean. `RP16` was removed as equivalent because the 57/32/source kind counts already force 90 cases. The first runs left RP21, RP24 and RP39 alive; new tests killed all three.
- [x] 8. RP-T08 Gates, CLI and K44
  - CLI offline `repair-replay`; controller plan, review, evaluate, compare, apply and undo; three
    gates with raised floors; `repair-proposal` spec registry; `docs/KIRO_USAGE.md` K44, development
    log and progress.
  - _Requirements: RP-09, RP-10_
  Evidence: `bash scripts/check-fast.sh`: `OK check-fast: 2127 tests passed, no native query issued`; `bash scripts/check-geometry.sh`: `OK check-geometry: 266 native tests passed`; `bash scripts/check-agents.sh`: `OK check-agents: 439 tests passed; all 2832 collected tests belong to a gate`. Floors 2127, 266 and 439. The Kiro CLI 3.8.1 live check in a scratch copy ran the offline `repair-replay` and printed `"replay": "match"`, `"checks": 182`, `"model_required": false`. `docs/KIRO_USAGE.md` row K44 records it.