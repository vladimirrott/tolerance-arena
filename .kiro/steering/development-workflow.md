---
inclusion: always
---

# Development workflow

## One instruction system

`.kiro/steering/` and `.kiro/specs/` hold the project contract. Root `AGENTS.md` indexes them. There is no `CLAUDE.md`, `CLAUDE.local.md` or second memory tree, and `tests/test_repo_contract.py` fails if one appears. Tools that do not read `.kiro` natively load these files explicitly at session start.

## Who does what

| Work | Owner |
|---|---|
| B0 single-fixture bootstrap, the supervised worker, `arena doctor` and the offline analyst (done 2026-11-28 to 2026-11-30) | Claude Code |
| Features where requirements map to properties: typed verifier and evidence contract, motion and variation, search and replay, repair-policy immutability, counterexample reduction | Kiro IDE: spec, design properties, linked property tests, implementation, bugfix specs |
| Web and image work: local API and viewer, design system and motion, prose-to-fixture, sketch input (the IDE loads `design.md` by `fileMatch` on `web/**/*` and takes image attachments) | Kiro IDE |
| Terminal work: the live analyst run, the mutation run, the omission analyst, the repair runtime, the hosted demo, release engineering | Kiro CLI |
| Independent review, test hardening, polish, advanced features that stay in the public tool (yield estimate, report export) | Kiro CLI |
| Hooks, a custom reviewer agent, an MCP server for the verifier | Kiro IDE or CLI, whichever the installed docs support; logged only after a real run |
| Requirements, scope, license, spending, publication, the Devpost entry, the blog and social posts | The owner |

The Correctness workflow (property extraction from EARS requirements, linked Hypothesis tests, counterexample review) exists only in the Kiro IDE. Claude Code and Kiro CLI run ordinary Hypothesis tests but never claim that workflow.

One writer per spec and per `tasks.md` at a time. Use a branch or worktree for disjoint work.

## Session start

Before any edit: state the milestone, the commit and the task ID. Read the steering files, the active spec and `docs/progress.md`. Print a short readback of scope, acceptance criteria, invariants, license and test commands. Resolve conflicts first.

## Evidence

- A task becomes `[x]` only with an `Evidence:` line holding the command and the observed result. `tests/test_repo_contract.py` enforces this.
- Record the real tool that did each piece of work in `docs/development-log.md`. Record each real Kiro activity in `docs/KIRO_USAGE.md` as `planned`, `executed`, `passed`, `failed` or `blocked`. Writing configuration is not Kiro execution.
- Provenance lives in those two files. Commit messages carry no attribution trailers.
- Never fabricate a result, a transcript, or a completion date.

## Hooks

Hook files live in `.kiro/hooks/*.json`: `{"version": "v1", "hooks": [...]}`. Per the Kiro docs read on 2026-11-28, CLI V3 trigger names are PascalCase (`PostTaskExec`, `PostFileSave`, `PreTaskExec`, ...). File triggers fire only for agent-made changes. A hook command may only run a reviewed `bash scripts/check-*.sh` or the reviewed wrapper `bash scripts/hook-*.sh` (issue 39: the `Stop` gate reads stdin and keeps a counter, so its wrapper only changes to the repo root and execs the venv Python; issue 40: the `PreToolUse` tool guard denies writes outside the workspace, secret paths, `git push`, destructive git, new branches, secrets in argv, and a live analyst run without `ARENA_LIVE_RUN_OK=1` or while Mullvad is connected, and its wrapper does the same; the tested logic lives in `src/tolerance_arena/kiro_hooks/`). Every deny carries a stable code and an actionable reason, and there are no advisory rules. No installs, uploads, paid calls or publishing in hooks. `tests/test_repo_contract.py` validates any hook file against this schema. Register and trigger hooks in a real Kiro session, then log the run. `Stop` and `PreToolUse` are validated in CLI 3.8.1; file and task triggers stay pending (K05).

## Custom agents

The Kiro docs disagree on whether custom agents inherit steering by default. If a custom agent is added, list `file://.kiro/steering/**/*.md` and `file://AGENTS.md` in its `resources` and confirm in a live session.

## Issues

Every unit of work is a GitHub issue with one owner label (`owner:kiro-ide`, `owner:kiro-cli`, `owner:claude-code`, `owner:human`), one priority label (`prio:must`, `prio:should`, `prio:stretch`), one type label and one milestone. The body holds Outcome, Scope, Context, Acceptance criteria and Proof, plus `Blocked by` when a true prerequisite exists. An issue closes only when its Proof ran and its output is quoted in the closing comment. Commit messages name the issue number.

## Commits

Commits go straight to `main`; there is no pull-request flow and no hosted CI. Run `scripts/check-fast.sh` before each commit and `scripts/check-geometry.sh` for any change under the native path. `.githooks/pre-push` runs `check-fast.sh`, `check-geometry.sh` and `check-agents.sh` on every push; enable it once per clone with `git config core.hooksPath .githooks`. After any affected change, rerun the tests before the next change.
