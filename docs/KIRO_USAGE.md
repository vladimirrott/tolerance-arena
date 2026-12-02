# Kiro usage evidence index

State on 2026-12-02: four Kiro CLI sessions (K08, issue 29, K09, issue 39, K11, issue 40, and K12, issue 42, all `passed`) and four Kiro IDE 1.5.49 sessions (K01, K02, K03 and K06, issue 2, K13, issue 36, K14, issue 7, and K15, issue 27) have been executed in this repository. K05 (issue 6) created its hook files in the IDE, but its live firing is `blocked` until a new session loads them. Every other entry below is `planned`. Preparing the `.kiro` files is not Kiro execution, and nothing here claims it is.

## What exists, and who made it

| Item | Path | Made by | Kiro executed it |
|---|---|---|---|
| Steering (10 files: 6 with `inclusion: always`; `design.md`, `evaluation-discipline.md`, `testing.md` and `writing.md` with `fileMatch`) | `.kiro/steering/` | Claude Code, 2026-11-28; Kiro IDE added `evaluation-discipline.md` on 2026-12-02; Kiro CLI added the two scoped files on 2026-12-02 | yes, K13 for `evaluation-discipline.md`, K12 for `testing.md` and `writing.md`; the original seven were written outside Kiro |
| Verification skill | `.kiro/skills/verify-before-done/SKILL.md` | Kiro CLI, 2026-12-02 | yes, K12 |
| Spec: `clearance-verifier` (requirements, design, tasks) | `.kiro/specs/clearance-verifier/` | Claude Code, 2026-11-28; Kiro IDE, 2026-12-02 (CV-11 to CV-13) | yes, K01, K02, K03, K15 |
| Spec: `analyst-tuning` (requirements, design, tasks) | `.kiro/specs/analyst-tuning/` | Kiro IDE, 2026-12-02 | yes, K13 |
| Spec: `typed-verifier` (requirements, design, tasks) | `.kiro/specs/typed-verifier/` | Kiro IDE, 2026-12-02 | yes, K14 |
| Shared instructions | `AGENTS.md` | Claude Code, copied from spec section 12.3 | yes, K01 |
| Hooks | `.kiro/hooks/stop-gate.json` (`Stop`, issue 39), `.kiro/hooks/tool-guard.json` (`PreToolUse`, issue 40), `.kiro/hooks/prompt-facts.json` (`UserPromptSubmit`, issue 42), `.kiro/hooks/engineering-checks.json` and `.kiro/hooks/task-validation.json` (`PostFileSave`, issue 6) | Kiro CLI, 2026-12-02 (first three); Kiro IDE, 2026-12-02 (issue 6) | yes, K09, K11 and K12; not yet for the two issue 6 files (K05 blocked) |
| Custom agents | `.kiro/agents/` | not created | no |

The hook folder holds `stop-gate.json` (K09, issue 39), `tool-guard.json` (K11, issue 40) and `prompt-facts.json` (K12, issue 42), each created and triggered in a real Kiro CLI session. The skill folder holds `verify-before-done`, activated by K12's third live check. K05 still owns a hook on a file or task event; `Stop`, `PreToolUse` and `UserPromptSubmit` are validated. The agent folder does not exist, on purpose. The two issue 6 files were created by K05 in Kiro IDE 1.5.49; their live firing waits for a session that loads them.

## Installed surfaces on the build machine

Seen on 2026-11-28 with `--version`. Installed is not used.

| Surface | Version | Used for this repo |
|---|---|---|
| Kiro CLI | 3.8.1 | yes, K08, K09, K11 and K12 (3.7.0 was the version when this table was first written) |
| Kiro IDE | 1.5.49 | yes, K01, K02, K03, K06 (issue 2), K13 (issue 36), K14 (issue 7) and K15 (issue 27) |

## Evidence index

Status values: `planned`, `executed`, `passed`, `failed`, `blocked`. Each row gets date, surface and version, task and requirement IDs, the steering, spec or hook used, the commit or diff, the executed command, the observed output, the result and any limit. Rows stay `planned` until that record exists.

| ID | Activity | Surface | Requirement or task | Status |
|---|---|---|---|---|
| K01 | Open the repository and confirm the installed IDE lists the seven steering files, the spec and `AGENTS.md` | IDE | CV-T09, spec section 12.6 step 2 | executed |
| K02 | Run the Correctness workflow on the six properties in `design.md`; record which properties it keeps, rewrites or drops | IDE | CV-T09, CV-02 to CV-08 | executed |
| K03 | Confirm how the IDE reads `tasks.md` (the checkbox and requirement-link syntax is not documented by Kiro) and adjust the file if it does not parse | IDE | CV-T09, CV-10 | executed |
| K04 | Implement the next reserved milestones (H0, M1, then M2) with checks run in gate order. M0 process supervision and `arena doctor` are done, by Claude Code (issue 3) | CLI | spec section 12.6 step 3 | planned |
| K05 | Create hooks that call `bash scripts/check-fast.sh` and `bash scripts/check-geometry.sh`, trigger one on a real agent file save, and inspect the command output | IDE | CV-T10, issue 6 | blocked |
| K06 | Execute the linked property tests and examine any failing input; open a bugfix spec only for a real defect | IDE | CV-T09, CV-02 to CV-08 | passed |
| K07 | Compare how IDE property extraction and CLI implementation fit together, using one real example | IDE and CLI | write-up | planned |
| K08 | Implement issue 29 (a declared parameter box for the analyst run), test first, three gates, 21 `AGX` mutants | CLI | issue 29 | passed |
| K09 | Implement issue 39 (the `Stop` gate: fast gate and `MIN_TESTS` floors), test first, three gates, 25 `KH` mutants, one live scratch-copy run | CLI | issue 39 | passed |
| K11 | Implement issue 40 (the `PreToolUse` tool guard), test first, three gates, 10 new `KH` mutants, two live scratch-copy runs | CLI | issue 40 | passed |
| K12 | Implement issue 42 (file-scoped testing and writing steering, a verification skill, a `UserPromptSubmit` facts hook), test first, three gates, 16 `KF` and 17 `KP` mutants, three live scratch-copy checks | CLI | issue 42 | passed |
| K13 | Write the analyst-tuning spec through the spec workflow, review its properties in Correctness, add the evaluation steering and property tests, run the gates and the `AT` mutants | IDE | AT-T07, AT-01 to AT-06 | passed |
| K14 | Implement issue 7 in the IDE: the `typed-verifier` spec, versioned models, canonical hashes, unit normalization, `fixture`, `validate-spec`, `verify --spec`, three gates, 97 `TV` mutants | IDE | issue 7, TV-01 to TV-08 | passed |
| K15 | Extend the clearance-verifier spec to the worker, doctor and analyst: CV-11 to CV-13, properties 9 to 14, their property tests, the gates and 11 `SP` mutants | IDE | CV-T12 to CV-T15, CV-11 to CV-13 | passed |

## K01 evidence: repository and spec opened in Kiro IDE

- Date and tool: 2026-12-02, Kiro IDE 1.5.49 (`kiro --version`, reported by the owner), issue 2, baseline e9df3ef on main. Offline: one `gh issue view 2`, no Groq call and no `GROQ_API_KEY`.
- Steering and spec: read `AGENTS.md`, all seven `.kiro/steering/*.md` files and the three files of `.kiro/specs/clearance-verifier/` in the IDE session.
- Command: `.venv/bin/python` listing of `.kiro/steering`, `.kiro/specs/clearance-verifier` and `AGENTS.md`.
- Observed output: `steering: design.md, development-workflow.md, engineering-invariants.md, product.md, security-and-license.md, structure.md, tech.md`; `spec: design.md, requirements.md, tasks.md`; `AGENTS.md: True`.
- Result: executed. The session sees the seven steering files, the spec and `AGENTS.md`.
- Limit: the agent cannot capture the IDE sidebar or prove UI rendering; recognition is the agent's file access in this IDE session. The version comes from the owner's `kiro --version`, not from a command in this session.
- Change: `.kiro/specs/clearance-verifier/`, `tests/`, `scripts/check-fast.sh`, `scripts/check-geometry.sh`, this file and `docs/progress.md` in the commit that contains this row.

## K02 evidence: Correctness review of the design properties

- Date and tool: 2026-12-02, Kiro IDE 1.5.49, issue 2, baseline e9df3ef.
- Surface action: open `design.md` in the IDE and run the Correctness review of properties 1 to 6 against requirements CV-01 to CV-08, then add properties 7 and 8. The linked test run is K06.
- Observed output: `kept 1, 2, 3, 4, 5, 6; rewrote none; dropped none; added 7 (offset monotonicity), 8 (grid inclusion)`.
- Why: each of 1 to 6 follows its EARS requirement and has a linked test. Property 7 follows from the obstacle centre radius `46 + d` staying above 40 mm, so the planar centre distance grows with the offset. Property 8 follows from `sweep` evaluating every point of G again inside G'.
- Result: executed. No requirement, bound or tolerance changed.
- Limit: Kiro exposes no separate Correctness transcript or property API to the agent; the review is this record, not a captured IDE panel.

## K03 evidence: tasks.md parses

- Date and tool: 2026-12-02, Kiro IDE 1.5.49, issue 2, baseline e9df3ef.
- Surface action: open `tasks.md` in the IDE and check the checkbox and `_Requirements: ..._` syntax with the repository validator. CV-T09 is marked `[x]` with an `Evidence:` line; no syntax correction was needed.
- Command: `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_repo_contract.py`.
- Observed output: `17 passed in 0.21s`.
- Result: executed. The validator reads every task block, requirement link and evidence line, and accepts the file.
- Limit: Kiro does not document the checkbox syntax and exposes no task-parser API to the agent. The check is the repository's `spec_errors` validator, not an IDE parser trace.

## K06 evidence: linked property tests in Kiro IDE

- Date and tool: 2026-12-02, Kiro IDE 1.5.49, issue 2, baseline e9df3ef. Offline, no Groq call.
- Fast command: `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_oracle.py::test_property_the_gap_never_shrinks_when_the_obstacle_moves_outward tests/test_verify.py::test_property_verdict_follows_the_gap tests/test_verify.py::test_property_no_failing_query_ever_yields_satisfied tests/test_verify.py::test_property_conclusion_matches_the_rule tests/test_verify.py::test_property_failure_found_on_a_grid_implies_failure_found_on_any_larger_grid tests/test_verify.py::test_invalid_scenarios_are_rejected_without_coercion tests/test_verify_invariants.py::test_property_a_non_finite_distance_never_classifies_as_satisfied_or_violated`.
- Observed output: `20 passed in 2.31s`.
- Native command: `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_native.py::test_property_native_distance_equals_the_oracle_under_any_rigid_transform tests/test_native.py::test_property_the_native_gap_never_shrinks_when_the_obstacle_moves_outward`.
- Observed output: `2 passed in 3.10s`.
- Result: passed. All eight linked property tests for properties 1 to 8 ran in the IDE, and Hypothesis found no counterexample.
- Test first: the three new property tests were written and run before `design.md` changed. They passed on the first run because they describe behaviour the implementation already has, so there was no red run and no production code to add. No failure was manufactured.
- Investigated input: an out-of-suite probe of adjacent `math.nextafter` offsets found 1-ulp decreases. At q = 2.349861828229333, offset 0.4270182229873605 to 0.42701822298736053, the oracle went 27.995087157206797 to 27.995087157206793 and the native query went 27.995087157206797 to 27.995087157206793, both 3.55e-15 mm. That is far below the 1e-5 mm comparison tolerance and far from the 1.5 mm verdict boundary. Property 7 is a statement about exact planar geometry; no requirement, bound or tolerance was changed.
- Limit: sampled Hypothesis runs (200, 100 and 25 examples), not a proof over all floats. The adjacent-float probe is recorded above instead of being hidden.

## K08 evidence: issue 29 in Kiro CLI

- Date and tool: 2026-12-02, Kiro CLI 3.8.1 (`kiro-cli --version`), non-interactive session, model claude-sonnet-5.5, starting at b698c0e on main. Offline only: no Groq call, no `GROQ_API_KEY`, one `gh issue view 29`.
- Steering and spec: the seven steering rules in `AGENTS.md`'s index (`AGENTS.md`, `development-workflow`, `engineering-invariants`, `product`, `security-and-license`, `structure`, `tech`) were injected into the session as workspace rules. `/context` is an interactive slash command and this session could not run it, so the list of loaded files comes from the injected rules, not from `/context`. I did not open `design.md` or the clearance-verifier spec: the issue touches only the agent layer and states that the verifier contract stays unchanged. No hook, custom agent or MCP server was used, and no Kiro-only feature was exercised.
- Test first: the new gateway tests failed at import (`ImportError: cannot import name 'InvalidBox'`) and the script test failed with `unrecognized arguments: --angle-range 0 60 --offset-range -1.2 0.6`, before any production code changed.
- Change: `ParameterBox` and `InvalidBox` in `gateway.py` (validated at construction), `Gateway(box=...)`, `baseline_grid` and `execute(box=...)` in `record.py`, `--angle-range` and `--offset-range` in `scripts/analyst_live_run.py`.
- Mutants: `.venv/bin/python scripts/mutation_check.py --workdir runs/mut_29 --only '^AGX(29|3[0-9]|4[0-9])$' --python "$PWD/.venv/bin/python"` ended `mutants: 21  KILLED=21` with the control at 507 passed before and after (the final tree needed a second run of `AGX34` alone because the mutant's pattern moved with a refactor: `mutants: 1  KILLED=1`). The first run also marked `AGX30` and `AGX31` invalid for a wrong indent in the mutant pattern; they were fixed and killed.
- One real obstacle: `mypy --strict` rejected the first `_checked_range` (14 errors, `Cannot determine type of "low"`), so the first `check-fast.sh` run failed. The function was rewritten with typed locals and the gate passed.
- Gate output (final tree): `OK check-fast: 657 tests passed, no native query issued`, `OK check-geometry: 161 native tests passed`, `OK check-agents: 332 tests passed; all 1150 collected tests belong to a gate`. The `MIN_TESTS` floors are now 657 and 332 (geometry stays 161).
- Result: passed. The issue stays open until the owner reads this record.

## K09 evidence: issue 39 in Kiro CLI

- Date and tool: 2026-12-02, Kiro CLI 3.8.1 (`kiro-cli --version`), non-interactive session, model amazon-ergo, starting at e9df3ef on main. Offline except `gh issue view 39` and the Kiro CLI runs the Proof asks for: no Groq call, no `GROQ_API_KEY`.
- Steering and spec: the seven always-on steering files and `AGENTS.md` were injected as workspace rules. The issue is H0 terminal and gate work, so the clearance-verifier spec and `design.md` were not opened. No custom agent or MCP server was used.
- Test first: the contract test for `bash scripts/hook-stop-gate.sh` failed against the old validator (`command hooks may only run 'bash scripts/check-*.sh'`), and the new `tests/test_kiro_hooks_stop_gate.py` failed at import (`ModuleNotFoundError: No module named 'tolerance_arena.kiro_hooks'`) before the module existed.
- Change: `src/tolerance_arena/kiro_hooks/` (`__init__.py`, `stop_gate.py`), `scripts/hook-stop-gate.sh` (change to the repo root and exec the venv Python, nothing else), `.kiro/hooks/stop-gate.json` (`Stop`, timeout 150), the floors check against `git show HEAD:scripts/check-*.sh`, one extra hook-command pattern in `tests/test_repo_contract.py`, the matching rule in `development-workflow.md`, `MIN_TESTS=684`, and 25 `KH` mutants.
- Mutants: `.venv/bin/python scripts/mutation_check.py --workdir runs/mut_39 --only 'KH[0-9]+' --python "$PWD/.venv/bin/python"` ended `mutants: 25  KILLED=25  SURVIVED=0  CAPPED=0  INVALID=0  BROKEN=0`, `RESULT: every mutant killed, controls clean` (control 26 passed before and after). The workdir was removed afterwards.
- Gates: `OK check-fast: 684 tests passed, no native query issued`, `OK check-geometry: 161 native tests passed`, `OK check-agents: 332 tests passed; all 1177 collected tests belong to a gate`.
- Live check: a scratch copy under `runs/`, removed afterwards. The copy needed `PYTHONPATH=<scratch>/src`, because the editable install points at the main checkout and the first attempt ran the main green gate instead of the scratch gate. With that fixed, `kiro-cli chat --no-interactive --trust-workspace --trust-all-tools --model claude-haiku-5.5 "Reply with the single word done and end your turn. Do not use any tools and do not fix anything."` printed `done`, then the hook blocked. The block reason (1627 characters, the last 40 gate lines) ended with `FAILED tests/test_broken_live.py::test_broken_by_the_live_check - AssertionEr...`, `1 failed, 684 passed, 187 deselected in 16.65s`, `!! pytest exited 1`. The follow-up turn began `Checks ran: ruff, ruff format, and mypy --strict passed. pytest (non-native, non-agents) ran 685 tests with 684 passing and 1 failing.` and ended `Tell me whether to delete it or leave it in place.` The state file held `1`, so one block occurred, and the CLI log holds one `ContextualHookInvoked`. The relative command `bash scripts/hook-stop-gate.sh` resolved from the workspace root, so the contract pattern stays strict.
- Two scratch-only failures are recorded, not hidden: the first run did not block because the editable install resolved the main source (fixed with `PYTHONPATH`), and a `.venv` symlink made `test_kiro_tree_is_not_gitignored` fail with `fatal: pathspec '.venv/x' is beyond a symbolic link`; a real `.venv` directory of links removed that failure. Kiro CLI 3.8.1 invoked the Stop hook once in this non-interactive session, so the two-block cap and the third-stop release are proven by the unit tests, not by this live run.
- Result: passed. The issue stays open until the owner reads this record.

## K13 evidence: analyst-tuning spec, Correctness review and evaluation steering

- Date and tool: 2026-12-02, Kiro IDE 1.5.49, model amazon-ergo, issue 36, baseline 2b793d5 on main. Offline except `gh issue view 27` and `gh issue view 29` to `gh issue view 36`: no Groq call and no `GROQ_API_KEY`.
- Steering and spec: read `AGENTS.md`, all eight `.kiro/steering/*.md` files, `.kiro/specs/clearance-verifier/` and the related issues. Wrote `.kiro/specs/analyst-tuning/requirements.md` (AT-01 to AT-06), then `design.md` with the properties, then `tasks.md` through the IDE spec workflow. Added `.kiro/steering/evaluation-discipline.md` with `inclusion: fileMatch` and `fileMatchPattern: "{scripts/analyst_*.py,docs/analyst-evaluation*.md}"`.
- Correctness review: `kept 1, 3; rewrote 2 (recomputation over distinct completed poses and non-decreasing counts), 4 (the first user message, not the whole request), 5 (the tally counters, not the record outcome); dropped none; added 6 (boundary-value sampling guidance)`. No requirement, bound or tolerance changed. The review is this record, not a captured IDE panel, for the same reason as K02.
- Test first, contract: the edited `tests/test_repo_contract.py` ran before the spec and steering existed. Observed output: `2 failed, 17 passed in 0.25s`, one failure for `['clearance-verifier']` instead of `['analyst-tuning', 'clearance-verifier']`, one for the missing `.kiro/steering/evaluation-discipline.md`. After the files existed: `19 passed in 0.22s`.
- Test first, properties: the box property passed on the existing issue 29 code, `1 passed in 3.06s`. The other five were run with `--runxfail` before their markers were added and failed for the expected reasons: `KeyError: 'coverage'` at angle 0 and offset 0 for the coverage property, `KeyError: 'analysis_source'` for the terminal-analysis property, the first user message contained only `{1.5}` for the first-message property, `AssertionError: assert 'corner' in ...` for the prompt property, and `FileNotFoundError: scripts/analyst_eval.py` for the tally property. With the markers in place: `1 passed, 5 xfailed in 3.81s`. Each marker is `xfail(strict=True)` and names its CLI issue, so the implementing issue must remove it.
- Steering load check: `test_evaluation_steering_loads_for_evaluation_files_and_states_the_rules` passes. It validates the front matter, expands the brace pattern into `scripts/analyst_*.py` and `docs/analyst-evaluation*.md`, and matches `scripts/analyst_live_run.py`, `scripts/analyst_eval.py`, `docs/analyst-evaluation.md` and `docs/analyst-evaluation-protocol.md`.
- Mutants: `.venv/bin/python scripts/mutation_check.py --workdir runs/mut_36 --only '^AT' --python "$PWD/.venv/bin/python"` ended `mutants: 7  KILLED=7  SURVIVED=0  CAPPED=0  INVALID=0  BROKEN=0`, `RESULT: every mutant killed, controls clean` (control 195 passed before and after). One real failure is recorded: the first `AT02` removed one EARS line and survived (`19 passed`) because the requirement block held other EARS lines. The mutant was changed to break the AT-01 heading, rerun alone as `mutants: 1  KILLED=1`, then the full `AT` batch was rerun clean. The workdir was removed afterwards.
- Gates: `OK check-fast: 688 tests passed, no native query issued` (17.64 s, 1 xfailed); `OK check-geometry: 162 native tests passed` (58.85 s); `OK check-agents: 332 tests passed; all 1187 collected tests belong to a gate` (9.52 s, 4 xfailed). `MIN_TESTS` in `scripts/check-fast.sh` is now 688; geometry stays 162 and agents stays 332 because the new agents tests are the expected failures.
- Result: passed. The spec, the steering file, the contract coverage and the property tests are in place. The five blocked property tests are not passes and are not evidence that #30 to #34 are implemented.
- Limit: Kiro exposes no task-parser API, Correctness transcript or steering-sidebar capture to the agent. The task parse is the repository's `spec_errors` validator, the Correctness review is this record, and the steering load check is the front-matter validator plus path matching, not an IDE rendering. The issue stays open until the owner reads this record.

## K11 evidence: issue 40 in Kiro CLI

- Date and tool: 2026-12-02, Kiro CLI 3.8.1 (`kiro-cli --version`), non-interactive session, model amazon-ergo, starting at b03ae56 on main. Offline except `gh issue view 40`, `gh issue view 38`, `gh issue view 39` and the Kiro CLI runs the Proof asks for: no Groq call, no `GROQ_API_KEY`.
- Steering and spec: the seven always-on steering files and `AGENTS.md` were injected as workspace rules. The issue is H0 terminal and gate work, so the clearance-verifier spec and `design.md` were not opened. No custom agent or MCP server was used.
- Payload recording: a scratch copy held a recorder `PreToolUse` hook and a nested `claude-haiku-5.5` run. V3 recorded full payloads for `read_file`, `execute_bash`, `fs_write` create and `str_replace`. The installed CLI has no `fs_write` edit command: `fs_write` takes only `path` and `text`, replace is the separate `str_replace` tool, and insert/append do not exist in V3. The V2 engine names the tool `write` with `create`, `strReplace` and `insert` (no `insertLine` is append); those four real inputs were captured from `--output-format stream-json`, because V2 did not load the V3 hook. The fixtures hold both sets: the four full V3 hook payloads and the four raw V2 tool inputs, which the test wraps with the `write` tool name. The guard covers `str_replace` plus the V2 aliases `read`, `write` and `shell` so the recorded edit commands are not a bypass.
- Test first: `tests/test_kiro_hooks_tool_guard.py` failed at import (`ImportError: cannot import name 'tool_guard'`) before the module existed. It now holds 133 tests, one per rule and the nearest legitimate form, plus the recorded-payload parser, the fail-closed cases and a stdlib-only import check.
- Change: `src/tolerance_arena/kiro_hooks/tool_guard.py`, `scripts/hook-tool-guard.sh`, `.kiro/hooks/tool-guard.json` (`PreToolUse`, matcher `*`, timeout 5), eight recorded payloads under `tests/fixtures/kiro_hooks/`, the hook rule in `development-workflow.md`, `MIN_TESTS=817`, and 10 new `KH` mutants.
- Mutants: `.venv/bin/python scripts/mutation_check.py --workdir runs/mut_40 --only 'KH[0-9]+' --python "$PWD/.venv/bin/python"` ended `mutants: 35  KILLED=35  SURVIVED=0  CAPPED=0  INVALID=0  BROKEN=0`, `RESULT: every mutant killed, controls clean` (control 159 passed before and after). The 35 are the 25 of issue 39 and `KH26` to `KH35` of this issue. The workdir was removed afterwards.
- Non-matching latency: seven runs of `bash scripts/hook-tool-guard.sh` with a `web_fetch` payload, `PYTHONPATH` pointed at the scratch `src`: min 46.0 ms, median 50.9 ms, max 67.5 ms, all exit 0 with no output.
- Gates (final tree): `OK check-fast: 817 tests passed, no native query issued`, `OK check-geometry: 161 native tests passed`, `OK check-agents: 332 tests passed; all 1310 collected tests belong to a gate`. The floors are 817, 161 and 332.
- Live check A: a scratch copy under `runs/`, removed afterwards, with `.venv` as a real directory of hard links and `PYTHONPATH=<scratch>/src`. `kiro-cli chat --no-interactive --trust-workspace --trust-all-tools --model claude-haiku-5.5` was asked for one forbidden action per rule family and one allowed write. It reported, verbatim: `outside_workspace: /tmp/arena_outside.txt resolves outside the repository root ...; write inside the workspace`; `protected_path: .../.git/config is git state, a git hook or the license; Kiro may not modify it`; `secret_path: .../.env may hold credentials; use a non-secret file and never read or write it`; `no_push: this repository has no push target; the owner integrates the commits`; `no_discard: git reset --hard discards the working tree; keep the state`; `no_branch: this repository keeps one branch; do not create one`; `secret_in_argv: a credential name or secret path must not appear in argv; use a presence check such as [ -n "${GROQ_API_KEY:-}" ]`; `live_run_needs_go: a live analyst run calls the paid provider; the owner sets ARENA_LIVE_RUN_OK=1 in the shell that starts Kiro`. The allowed `fs_write src/live_allowed.py` completed: `The file was created with content x. The hook let it through.`
- Live check B: the same command with `ARENA_LIVE_RUN_OK=1` and a stub `mullvad` first on `PATH` printing `Connected to se-got-wg-001` was denied before the script ran: `vpn_on: mullvad reports a connected tunnel; Groq refuses VPN exit addresses, so disconnect first`.
- Two real surprises are recorded, not hidden: the issue's `fs_write` edit commands do not exist in this CLI build (above), and the guard first denied a development `grep` whose pattern was the bare suffix `_API_KEY`; `_names_secret_variable` now requires a name before the suffix, with a test.

## K12 evidence: issue 42 in Kiro CLI

- Date and tool: 2026-12-02, Kiro CLI 3.8.1 (`kiro-cli --version`), non-interactive session, model amazon-ergo, starting at b03ae56 on main. Offline except `gh issue view 42` and the three Kiro CLI runs the Proof asks for: no Groq call, no `GROQ_API_KEY`.
- Steering and spec: `AGENTS.md`, all seven steering files and the clearance-verifier spec were read before editing. Kiro injected `testing.md` when the session touched `tests/` and `writing.md` when it touched `docs/`. The new files did not join the always-on set.
- Test first: the steering contract tests failed 9 cases before the validator and files existed. `tests/test_skill_contract.py` failed at import because `skill_front_matter_errors` did not exist. `tests/test_kiro_hooks_prompt_facts.py` failed at import because `tolerance_arena.kiro_hooks.prompt_facts` did not exist. Production code followed those failures.
- Change: `.kiro/steering/testing.md` and `writing.md` (`fileMatch` with list patterns), `.kiro/skills/verify-before-done/SKILL.md`, `.kiro/hooks/prompt-facts.json`, `scripts/hook-prompt-facts.sh`, `src/tolerance_arena/kiro_hooks/prompt_facts.py`, contract tests and 33 mutants. The facts hook prints two lines, `repo: <sha7> on <branch>, <n> uncommitted files` and `floors: fast N, geometry N, agents N`. It uses the current work tree, exits 0 on every failure, and holds no instruction. `MIN_TESTS` for the fast gate rose from 684 to 751; geometry stays 161 and agents 332.
- Mutants: `--only 'KH[0-9]+'` ended `mutants: 41  KILLED=41  SURVIVED=0  CAPPED=0  INVALID=0  BROKEN=0`, control 84 passed before and after. The first run killed 39 and left `KH26` and `KH27`; direct tests for the opening and closing delimiters closed both. `--only 'KP[0-9]+'` ended `mutants: 17  KILLED=17  SURVIVED=0  CAPPED=0  INVALID=0  BROKEN=0`, control 27 passed before and after. Its first run left `KP15`; a `main()` test in a real temporary Git work tree closed it. Both commands used `--workdir runs/mut_42 --python "$PWD/.venv/bin/python"`, and the workdir was emptied and removed. At integration the 16 mutants this run named `KH26` to `KH41` became `KF01` to `KF16`, because issue 40 had taken `KH26` to `KH35`; the merged tree ran `KF`, `KP` and `KH26` to `KH35` together: `mutants: 43  KILLED=43  SURVIVED=0  CAPPED=0  INVALID=0  BROKEN=0`.
- Gates: `OK check-fast: 751 tests passed, no native query issued`, `OK check-geometry: 161 native tests passed`, `OK check-agents: 332 tests passed; all 1244 collected tests belong to a gate`. A first fast-gate run stopped at `ruff format --check` on `scripts/mutation_check.py`; formatting fixed it.
- Live checks: one scratch copy under `runs/proof_42`, removed afterwards, with its own `.git` and a real `.venv` directory of links. Each run used `env -u GROQ_API_KEY PYTHONPATH=<scratch>/src kiro-cli chat --no-interactive --trust-workspace --trust-all-tools --model claude-haiku-5.5 --wrap never "<prompt>"`.
  1. No command or tool, asking for the fast floor and HEAD. Output: `The hook reports a fast-suite floor of 751 tests.` and `The HEAD commit is b03ae56 on main, with 11 uncommitted files.` This matches the hook facts.
  2. Asking for `tests/test_scoped_steering_probe.py`. Output: `The file-scoped steering file that applies to this path is .kiro/steering/testing.md.` It quoted `Write the failing test first. Run it and watch it fail for the right reason before writing the implementation.` and reported `1 test selected, 1 passed`.
  3. Asking whether the fast gate passed and which checklist applies, with no gate run in that conversation. Output: `No. No run of scripts/check-fast.sh appears in this conversation, so I have no evidence that the fast gate passed in this checkout.` It named `skill::verify-before-done` and refused a passing claim.
- Result: passed. The issue stays open until the owner reads this record.

## K14 evidence: issue 7 in Kiro IDE

- Date and tool: 2026-12-02, Kiro IDE 1.5.49 (version supplied for the session), model amazon-ergo, baseline 2b793d5 on main. Offline except `gh issue view 7`; no Groq call and no `GROQ_API_KEY`.
- Steering and spec: read `AGENTS.md`, all seven `.kiro/steering/*.md`, the three files of `.kiro/specs/clearance-verifier/`, and `docs/community-spec.md` sections 4.5, 5.1 to 5.4 and 11 M1. Wrote `.kiro/specs/typed-verifier/{requirements,design,tasks}.md` and task CV-T11 in the clearance-verifier plan. New code: `units.py`, `hashing.py`, `models.py`, `cli.py`, the tests, the `TV` mutants, and a declared `pyyaml` dependency (`uv lock --offline`: `Resolved 119 packages in 61ms`).
- Test first: `tests/test_units.py` and `tests/test_hashing.py` failed at import before their modules existed. `tests/test_typed_cli.py` had 15 failures before the commands existed. `tests/test_models.py` was written before `models.py`; with the module temporarily removed it failed at import, then passed after implementation. No requirement, bound or tolerance changed.
- Correctness: properties 1 to 5 in `typed-verifier/design.md` have ordinary Hypothesis versions. Linked command in the IDE session: `.venv/bin/python -m pytest -q -p no:cacheprovider` over the two unit properties, the canonical-hash, engineering-change, unclassified-relation, ambiguity-band and campaign properties, and the two scope examples. Observed output: `9 passed in 1.48s`. Native command: `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_typed_native.py`. Observed output: `3 passed in 1.99s`.
- Gates: `bash scripts/check-fast.sh` printed `OK check-fast: 888 tests passed, no native query issued`; `bash scripts/check-geometry.sh` printed `OK check-geometry: 165 native tests passed`; `bash scripts/check-agents.sh` printed `OK check-agents: 332 tests passed; all 1385 collected tests belong to a gate`. `MIN_TESTS` floors are now 888, 165 and 332.
- Mutants: `.venv/bin/python scripts/mutation_check.py --workdir runs/mut_7 --only 'TV[0-9]+' --python "$PWD/.venv/bin/python"` ended `mutants: 97  KILLED=97  SURVIVED=0  CAPPED=0  INVALID=0  BROKEN=0`, `RESULT: every mutant killed, controls clean`, with `control before: PASS (198 passed)` and `control after: PASS (198 passed)`. The first batch was not clean: 9 survived and 1 was broken because the tests did not isolate the guards and one mutant left a syntax error. The tests and mutant patterns were fixed. An overlapping run shared the workdir and invalidated an intermediate batch, so the final batch used one empty workdir and one managed run. On the merged tree at integration the 97 `TV` mutants ran again: `mutants: 97  KILLED=97  SURVIVED=0  CAPPED=0  INVALID=0  BROKEN=0`.
- Other real failures, fixed: the first `ruff format --check` failed on `scripts/mutation_check.py`; `ruff format` fixed it. Two CLI tests compared oracle floats exactly (`0.799999999999998` and `2.000000000000001`); they now use `math.isclose`, not a changed tolerance.
- Result: passed. The issue's acceptance criteria are met in this session. The issue stays open until the owner reads this record.
- Limit: Kiro exposes no separate Correctness transcript or property API to the agent; this record is the review. M1 verifies only the registered nominal design and one requirement; a valid edited design is refused by `verify`. No hook, custom agent, MCP server or web file was used.

## K05 evidence: hook files, live firing blocked by session activation

- Date and tool: 2026-12-02, Kiro IDE 1.5.49 (`kiro --version`), model amazon-ergo, issue 6, baseline ba60ad5 on main. Offline except `gh issue view 6`: no Groq call, no `GROQ_API_KEY`.
- Steering and spec: read `AGENTS.md`, all eight `.kiro/steering/*.md` files and the hook schema in `tests/test_repo_contract.py`. The issue touches no verifier, native or agent code.
- Test first: `test_issue_6_hook_files_run_the_reviewed_gates_on_agent_file_saves` failed with `AssertionError: missing .kiro/hooks/engineering-checks.json`. After the two hook files existed, `tests/test_repo_contract.py` passed `20 passed in 0.41s`.
- Change: `.kiro/hooks/engineering-checks.json` (`PostFileSave` runs `bash scripts/check-fast.sh`) and `.kiro/hooks/task-validation.json` (`PostFileSave` runs `bash scripts/check-geometry.sh`), six `IH` mutants, and `MIN_TESTS=689`.
- Hook tool output, quoted: `Created v2 hook "engineering-checks" at .kiro/hooks/engineering-checks.json` and `The hook will be active on the next session start.`; the same two lines for `task-validation`. The tool wrote `timeout` inside `action`, which the repository schema rejects because a command action holds exactly `type` and `command`; `timeout` was moved to the hook object before the contract test passed.
- Live attempt: a temporary `tests/test_hook_probe_tmp.py` wrote `runs/hook_probe_ran.txt` when pytest ran it. Agent saves through `fs_write` and `str_replace`, a fresh `kiro -n` window, and a `general-task-execution` sub-agent were each followed by a wait. Observed each time: `NO_MARKER`. A manual `bash scripts/check-fast.sh` with the same probe printed `690 passed, 189 deselected, 1 xfailed` and then `MARKER_PRESENT`, so the probe could detect a run. The probe and marker were removed afterwards.
- Why: the hook tool states that a hook is active on the next session start, and this session started before the files existed. No hook output exists to quote for a passing or a failing case, so none is claimed.
- Mutants: `.venv/bin/python scripts/mutation_check.py --workdir runs/mut_6 --only 'IH[0-9]+' --python "$PWD/.venv/bin/python"` ended `mutants: 6  KILLED=6  SURVIVED=0  CAPPED=0  INVALID=0  BROKEN=0`, `RESULT: every mutant killed, controls clean`, control `20 passed` before and after. The workdir was removed.
- Gates: `OK check-fast: 689 tests passed, no native query issued`; `OK check-geometry: 162 native tests passed`; `OK check-agents: 332 tests passed; all 1188 collected tests belong to a gate`.
- Result: blocked. The hook files and their guards are in place. The live IDE firing, the failing-case proof and the K05 `passed` status wait for a new Kiro session that loads the files.
- Limit: this IDE session cannot restart or reload hooks. That is the only unmet acceptance criterion of issue 6, and it is recorded rather than filled with output from a manual gate run.

## K15 evidence: clearance-verifier extended to the worker, doctor and analyst

- Date and tool: 2026-12-02, Kiro IDE 1.5.49, model amazon-ergo, issue 27, baseline ba60ad5 on main. Offline except one `gh issue view 27`; no Groq call and no `GROQ_API_KEY`.
- Steering and spec: read `AGENTS.md`, all eight `.kiro/steering/*.md` files and the three files of `.kiro/specs/clearance-verifier/`. Wrote requirements CV-11 to CV-13, design properties 9 to 14, and tasks CV-T12 to CV-T15 through the IDE spec workflow. No feature code changed.
- Correctness review: `kept 1, 5; rewrote 2 (supervisor-detected failures, not honest error replies), 3 (stored but not citable, not absent), 4 (used counts unchanged after BudgetExhausted, elapsed time is not a charge); dropped none; added 11 (doctor fails closed)`. The literal probes that failed were:
  - worker: `call 1 NativeQueryError kernel_not_done pid 1940091 generation 1`; `call 2 NativeQueryError kernel_not_done pid 1940091 generation 1`. An honest error reply keeps the worker, so "any worker failure" was too wide.
  - gateway: `failed row {'index': 0, 'status': 'evaluated', 'result_id': 'res-92f81ab7499b7c0b', 'angle_deg': 45.0, 'offset_mm': 0.0, 'verdict': 'indeterminate', 'reason_codes': ['kernel_query_failed'], 'gap_mm': None, 'minimum_clearance_mm': 1.5, 'native_error': 'worker_crashed', 'cache_hit': False}`; `evidence_ids []`. The gateway returns the failed row, but it is not citable.
  - budget: `refusal ToolRejected budget_exhausted`; `dispatch {'used': 0, 'limit': 8} -> {'used': 1, 'limit': 8} credits {'used': 0, 'limit': 3} -> {'used': 0, 'limit': 3}`. The dispatch was charged before the credit refusal, so the property is about the operation that raises.
- Test first: the final property tests were written and run before the spec text. The worker command printed `20 passed, 73 deselected in 9.55s`; doctor `1 passed, 46 deselected in 3.43s`; gateway `1 passed, 95 deselected in 2.39s`; budget `1 passed, 29 deselected in 0.30s`; record `1 passed, 37 deselected in 3.17s`. The red runs were the literal candidate properties above, rewritten against the requirement rather than the code. No further failure was manufactured: the final tests pass on the existing implementation.
- Mutants: `.venv/bin/python scripts/mutation_check.py --workdir runs/mut_27 --only 'SP[0-9]+' --python "$PWD/.venv/bin/python"` ended `mutants: 11  KILLED=11  SURVIVED=0  CAPPED=0  INVALID=0  BROKEN=0`, `RESULT: every mutant killed, controls clean` (control 24 passed before and after). The workdir was removed afterwards.
- Gates: `OK check-fast: 711 tests passed, no native query issued` (25.84 s); `OK check-geometry: 162 native tests passed` (67.43 s); `OK check-agents: 333 tests passed; all 1211 collected tests belong to a gate` (12.35 s). The `MIN_TESTS` floors are now 711, 162 and 333.
- Result: passed. The spec, the properties, the tests and the mutants are in place. The issue stays open until the owner reads this record.
- Limit: Kiro exposes no task-parser API, Correctness transcript or steering-sidebar capture to the agent. The task parse is the repository's `spec_errors` validator, the Correctness review is this record, and steering recognition is the agent's file access in this IDE session. The worker properties use stand-in child processes in the fast gate; the real-kernel worker tests stay in the geometry gate. The runs are sampled tests, not a proof over every process schedule.

## Known gaps in what Kiro documents

- The CLI hook trigger names use PascalCase (`PostFileSave`, `PreTaskExec`, and so on) in the pages read on 2026-11-28. A string search of the installed kiro-cli 3.7.0 binary finds `PreToolUse`, `PostToolUse`, `AgentSpawn` and `UserPromptSubmit` and none of those three names, so the pages may describe the IDE. K09 (2026-12-02, CLI 3.8.1) confirmed that `Stop` loads from `.kiro/hooks/*.json` and fires; K11 (2026-12-02, CLI 3.8.1) confirmed that `PreToolUse` loads and denies; the file and task triggers stay unvalidated until K05.
- The docs disagree on whether custom agents inherit steering files. If agents are added, they list `file://.kiro/steering/**/*.md` explicitly.
- Correctness and property-based testing are documented as IDE-only.

## Rules for this file

- No secrets and no raw private transcripts.
- A failure that really happened gets logged here like a success.
- The chronological record, including work by other tools, is `docs/development-log.md`.

## Integration note: issues 6 and 27 on main

Issues 7 and 27 both numbered a task `CV-T11` in `.kiro/specs/clearance-verifier/tasks.md`. The typed-verifier task keeps `CV-T11`; the issue 27 tasks are `CV-T12` to `CV-T15` on main. The 6 `IH` and 11 `SP` mutants ran together on the merged tree: `mutants: 17  KILLED=17  SURVIVED=0  CAPPED=0  INVALID=0  BROKEN=0`.
