# Kiro usage evidence index

State on 2026-11-28: no Kiro activity has been executed in this repository. Every entry below is `planned`. Preparing the `.kiro` files is not Kiro execution, and nothing here claims it is.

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
| Kiro CLI | 3.7.0 | no |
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

## Known gaps in what Kiro documents

- The CLI hook trigger names use PascalCase (`PostFileSave`, `PreTaskExec`, and so on) in the pages read on 2026-11-28. A string search of the installed kiro-cli 3.7.0 binary finds `PreToolUse`, `PostToolUse`, `AgentSpawn` and `UserPromptSubmit` and none of those three names, so the pages may describe the IDE. K05 settles it.
- The docs disagree on whether custom agents inherit steering files. If agents are added, they list `file://.kiro/steering/**/*.md` explicitly.
- Correctness and property-based testing are documented as IDE-only.

## Rules for this file

- No secrets and no raw private transcripts.
- A failure that really happened gets logged here like a success.
- The chronological record, including work by other tools, is `docs/development-log.md`.
