# Development log

Chronological record of the work, including work done by tools other than Kiro. The Kiro evidence index is `docs/KIRO_USAGE.md`. Measured results and open tasks are in `docs/progress.md`.

## Who did what

| Tool | Version | Work |
|---|---|---|
| Claude Code (model `claude-sonnet-5-5`) | 2.1.332 | All of B0 on 2026-11-28: research, steering, spec, tests, code, scripts, docs |
| Kiro IDE | 1.5.49 installed | none |
| Kiro CLI | 3.7.0 installed | none |
| Codex | n/a | none |

No Kiro feature ran during B0. The `.kiro` files were written by Claude Code and have not been opened in Kiro.

## 2026-11-28

### Research before any code

- Read the community spec. Version 1.3 replaced 1.2 during the session; the repository carries 1.3 (`docs/community-spec.md`, sha256 `2923ed73...1e9a`, byte-identical to the file in the owner's Downloads folder).
- Read the Kiro documentation pages on steering, specs, hooks, custom agents and `AGENTS.md`, and checked the installed CLI and IDE versions. Three points the pages do not settle are recorded in `docs/KIRO_USAGE.md`: the `tasks.md` checkbox syntax, whether custom agents inherit steering, and the exact hook trigger names in the installed build.
- Looked up the Kiroween 2026 rules. Devpost refused automated reads (a Cloudflare challenge). A browser-based workaround was started and then stopped at the owner's request, and nothing from it was used. The facts in `docs/progress.md` come from third-party pages and are unverified. The owner has to confirm eligibility on Devpost.
- The owner chose Groq as the LLM provider. This overrides spec section 8.8 and is recorded in `.kiro/steering/tech.md`. The spec text still names Anthropic in sections 8.8, 9.4.1, 10.2 and 15.1.

### Build, test first

Every module followed the same loop: write the tests, run them, watch them fail for the stated reason, write the minimum code, run again.

1. `tests/test_repo_contract.py` first. It checks the `.kiro` tree (front matter, hook schema, spec traceability), the license hash, that `.kiro` is not gitignored, and that no `CLAUDE.md` exists. Each validator has a bad-sample self-test so it cannot pass by accident.
2. `oracle.py`. The formula imports only `math`. It rejects booleans, strings, NaN, infinity and out-of-range values.
3. `fixture.py` and `native.py`. Reading build123d 0.13.0 showed that `Shape.distance_to` returns `Value()` without checking `IsDone()`. A failed query would come back as a number, so `native.py` calls `BRepExtrema_DistShapeShape` directly and raises `NativeQueryError` with a reason code for each failure (decision ADR-003).
4. `verify.py`. Fail-closed rules: `satisfied` needs a completed query, oracle agreement, a gap above 1.5 mm plus the band, and a `separated` relation. I added requirement CV-04 criterion 5 (`relation_unclassified`) when the first table left one combination with no verdict.
5. `cli.py`. Exit status 0, 1 or 2. An unexpected exception and an unknown outcome both exit 2, because an uncaught Python exception would exit 1 and read as "violation found".

### Defects found by the checks themselves

- Ruff 0.17 formats Python code blocks inside Markdown and tried to rewrite the verbatim spec copy. `docs` is now excluded in `pyproject.toml`, and the spec hash was compared before and after.
- The mutation harness's own control run failed on its first launch: its scratch copy had no `.git`, so a contract test that calls `git check-ignore` had nothing to ask. The harness now runs `git init` in the copy with every `GIT_*` variable removed, and it prints the failing test names when the control fails.
- The kernel error survey first covered 24 offsets instead of 25 and never queried +1.2 mm, because `int(2.4 / 0.1)` is 23 in floating point. The grid now uses `round` and stops with an error if it does not span the fixture domain.
- A guard in `cli.py` (decimal-only number parsing) had no test: `float()` accepts `4_5` and ` 45`. Three bad-input cases were added, and the mutation check confirms they fail when the guard is removed.

### Not done

Everything after B0: H0, M0 to M7, the Kiro-native review, hooks, and the Strands agent. Spec section 11 makes those Kiro-owned.

### Planning, later on 2026-11-28

- The owner pasted the official Kiroween 2026 rules. They replaced the third-party summaries: eligibility, the blog and social bonus rules, the credit deadline and the write-up topics all come from them now (`docs/progress.md`).
- Searched for how mechanical engineers work with tolerances and clearances (`docs/use-cases.md`) and for the Kiro IDE features the CLI lacks. The IDE alone offers the spec Correctness workflow, so the IDE owns only the features whose requirements map to properties.
- Created 21 GitHub issues with owner, priority and milestone labels and native blocked-by links. A first run of the issue script left the text `Blocked by` lines out of the bodies because the helper never received the lists; the validator had nothing to check. The lines were added afterwards and read back.
- Claude Code did this planning work. No Kiro surface was used.

### Later planning, 2026-11-28: AI roles and design

- The owner asked for something only an AI could do. The plan keeps the claim narrow: the model does not search better than numerical search, so it takes three jobs search cannot do. It reads a mechanism from prose (#23), proposes contributors the problem omits (#22) and picks among allowed bindings by a design note (#16). Issues #22 to #25 were added and #4, #8, #10, #16 and #19 were amended. The result was read back from the remote.
- The owner asked for a distinctive interface. Research found Cloudscape (open design system) and the usual signs of generated interfaces (gradients, Inter, glass, identical cards, invented metrics). Three GitHub skills were considered. Two were dropped: one is a single file last updated in 2025 and one targets marketing pages. `h3nryprod01/design-taste` fits an application screen. Its files were read, scanned for shell and network instructions (none) and installed at user level, byte-identical, pinned to commit `3218793`, markdown only. They are not part of this repository, which keeps `.kiro` as the only instruction tree.
- `.kiro/steering/design.md` carries the rules for Kiro, loaded only for `web/**/*`. A contract test checks its front matter and the invariants; deleting one invariant made the test fail.
- Issue #26 (design system and motion) was added with a native blocker on #11, and #11 and #17 were amended. The scrubbing latency over HTTP is unmeasured; the steering file says so.
