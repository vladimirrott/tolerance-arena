# Kiro usage evidence index

State on 2026-12-02: one Kiro CLI session has been executed in this repository (K08, issue 29, `passed`). Every other entry below is `planned`. Preparing the `.kiro` files is not Kiro execution, and nothing here claims it is.

## What exists, and who made it

| Item | Path | Made by | Kiro executed it |
|---|---|---|---|
| Steering (7 files: 6 with `inclusion: always`, `design.md` with `fileMatch` on `web/**/*`) | `.kiro/steering/` | Claude Code, 2026-11-28 | no |
| Spec: `clearance-verifier` (requirements, design, tasks) | `.kiro/specs/clearance-verifier/` | Claude Code, 2026-11-28 | no |
| Shared instructions | `AGENTS.md` | Claude Code, copied from spec section 12.3 | no |
| Hooks | `.kiro/hooks/` | not created | no |
| Custom agents | `.kiro/agents/` | not created | no |

The hook and agent folders do not exist, on purpose. The hook schema was read from the Kiro docs but has not been validated in an installed Kiro, so a hook file written now would be a guess. Hooks are created in step K05 below, on a real supported event.

## Installed surfaces on the build machine

Seen on 2026-11-28 with `--version`. Installed is not used.

| Surface | Version | Used for this repo |
|---|---|---|
| Kiro CLI | 3.8.1 | yes, K08 (3.7.0 was the version when this table was first written) |
| Kiro IDE | 1.5.49 | no |

## Evidence index

Status values: `planned`, `executed`, `passed`, `failed`, `blocked`. Each row gets date, surface and version, task and requirement IDs, the steering, spec or hook used, the commit or diff, the executed command, the observed output, the result and any limit. Rows stay `planned` until that record exists.

| ID | Activity | Surface | Requirement or task | Status |
|---|---|---|---|---|
| K01 | Open the repository and confirm the installed IDE lists the seven steering files, the spec and `AGENTS.md` | IDE | CV-T09, spec section 12.6 step 2 | planned |
| K02 | Run the Correctness workflow on the six properties in `design.md`; record which properties it keeps, rewrites or drops | IDE | CV-T09, CV-02 to CV-08 | planned |
| K03 | Confirm how the IDE reads `tasks.md` (the checkbox and requirement-link syntax is not documented by Kiro) and adjust the file if it does not parse | IDE | CV-T09, CV-10 | planned |
| K04 | Implement the next reserved milestones (H0, M1, then M2) with checks run in gate order. M0 process supervision and `arena doctor` are done, by Claude Code (issue 3) | CLI | spec section 12.6 step 3 | planned |
| K05 | Create hooks that call `bash scripts/check-fast.sh`, trigger one on a real event, and inspect the command output | IDE or CLI | CV-T10 | planned |
| K06 | Execute the linked property tests and examine any failing input; open a bugfix spec only for a real defect | IDE | CV-T09, CV-02 to CV-08 | planned |
| K07 | Compare how IDE property extraction and CLI implementation fit together, using one real example | IDE and CLI | write-up | planned |
| K08 | Implement issue 29 (a declared parameter box for the analyst run), test first, three gates, 21 `AGX` mutants | CLI | issue 29 | passed |

## K08 evidence: issue 29 in Kiro CLI

- Date and tool: 2026-12-02, Kiro CLI 3.8.1 (`kiro-cli --version`), non-interactive session, model claude-sonnet-5.5, starting at b698c0e on main. Offline only: no Groq call, no `GROQ_API_KEY`, one `gh issue view 29`.
- Steering and spec: the seven steering rules in `AGENTS.md`'s index (`AGENTS.md`, `development-workflow`, `engineering-invariants`, `product`, `security-and-license`, `structure`, `tech`) were injected into the session as workspace rules. `/context` is an interactive slash command and this session could not run it, so the list of loaded files comes from the injected rules, not from `/context`. I did not open `design.md` or the clearance-verifier spec: the issue touches only the agent layer and states that the verifier contract stays unchanged. No hook, custom agent or MCP server was used, and no Kiro-only feature was exercised.
- Test first: the new gateway tests failed at import (`ImportError: cannot import name 'InvalidBox'`) and the script test failed with `unrecognized arguments: --angle-range 0 60 --offset-range -1.2 0.6`, before any production code changed.
- Change: `ParameterBox` and `InvalidBox` in `gateway.py` (validated at construction), `Gateway(box=...)`, `baseline_grid` and `execute(box=...)` in `record.py`, `--angle-range` and `--offset-range` in `scripts/analyst_live_run.py`.
- Mutants: `.venv/bin/python scripts/mutation_check.py --workdir runs/mut_29 --only '^AGX(29|3[0-9]|4[0-9])$' --python "$PWD/.venv/bin/python"` ended `mutants: 21  KILLED=21` with the control at 507 passed before and after (the final tree needed a second run of `AGX34` alone because the mutant's pattern moved with a refactor: `mutants: 1  KILLED=1`). The first run also marked `AGX30` and `AGX31` invalid for a wrong indent in the mutant pattern; they were fixed and killed.
- One real obstacle: `mypy --strict` rejected the first `_checked_range` (14 errors, `Cannot determine type of "low"`), so the first `check-fast.sh` run failed. The function was rewritten with typed locals and the gate passed.
- Gate output (final tree): `OK check-fast: 657 tests passed, no native query issued`, `OK check-geometry: 161 native tests passed`, `OK check-agents: 332 tests passed; all 1150 collected tests belong to a gate`. The `MIN_TESTS` floors are now 657 and 332 (geometry stays 161).
- Result: passed. The issue stays open until the owner reads this record.

## Known gaps in what Kiro documents

- The CLI hook trigger names use PascalCase (`PostFileSave`, `PreTaskExec`, and so on) in the pages read on 2026-11-28. A string search of the installed kiro-cli 3.7.0 binary finds `PreToolUse`, `PostToolUse`, `AgentSpawn` and `UserPromptSubmit` and none of those three names, so the pages may describe the IDE. K05 settles it.
- The docs disagree on whether custom agents inherit steering files. If agents are added, they list `file://.kiro/steering/**/*.md` explicitly.
- Correctness and property-based testing are documented as IDE-only.

## Rules for this file

- No secrets and no raw private transcripts.
- A failure that really happened gets logged here like a success.
- The chronological record, including work by other tools, is `docs/development-log.md`.
