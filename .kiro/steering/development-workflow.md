---
inclusion: always
---

# Development workflow

## One instruction system

`.kiro/steering/` and `.kiro/specs/` hold the project contract. Root `AGENTS.md` indexes them. There is no `CLAUDE.md`, `CLAUDE.local.md` or second memory tree, and `tests/test_repo_contract.py` fails if one appears. Tools that do not read `.kiro` natively load these files explicitly at session start.

## Who does what

| Work | Owner |
|---|---|
| B0 single-fixture bootstrap | Claude Code (a Codex run is an owner-approved substitute) |
| Remaining H0, M0, M1, then M2, M3, M4, M5, M6 | Kiro CLI |
| Native spec review, Correctness properties, hooks, bugfix specs | Kiro IDE |
| Optional independent review after handoff | Claude Code, only when assigned |
| Requirements, scope, license, spending, publication | The owner |

One writer per spec and per `tasks.md` at a time. Use a branch or worktree for disjoint work.

## Session start

Before any edit: state the milestone, the commit and the task ID. Read the steering files, the active spec and `docs/progress.md`. Print a short readback of scope, acceptance criteria, invariants, license and test commands. Resolve conflicts first.

## Evidence

- A task becomes `[x]` only with an `Evidence:` line holding the command and the observed result. `tests/test_repo_contract.py` enforces this.
- Record the real tool that did each piece of work in `docs/development-log.md`. Record each real Kiro activity in `docs/KIRO_USAGE.md` as `planned`, `executed`, `passed`, `failed` or `blocked`. Writing configuration is not Kiro execution.
- Provenance lives in those two files. Commit messages carry no attribution trailers.
- Never fabricate a result, a transcript, or a completion date.

## Hooks (pending native validation)

Hook files live in `.kiro/hooks/*.json`: `{"version": "v1", "hooks": [...]}`. Per the Kiro docs read on 2026-11-28, CLI V3 trigger names are PascalCase (`PostTaskExec`, `PostFileSave`, `PreTaskExec`, ...). File triggers fire only for agent-made changes. A hook command may only run a reviewed `bash scripts/check-*.sh`. No installs, uploads, paid calls or publishing in hooks. `tests/test_repo_contract.py` validates any hook file against this schema. Register and trigger hooks in a real Kiro session, then log the run.

## Custom agents (optional)

The Kiro docs disagree on whether custom agents inherit steering by default. If a custom agent is added, list `file://.kiro/steering/**/*.md` and `file://AGENTS.md` in its `resources` and confirm in a live session.

## Commits

Small commits to `main` after a green `scripts/check-fast.sh`. Run `scripts/check-geometry.sh` for any change under the native path.
