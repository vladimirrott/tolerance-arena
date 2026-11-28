# Progress

Active milestone: **B0 complete on 2026-11-28. Next owner: Kiro.** Next task: CV-T09 in `.kiro/specs/clearance-verifier/tasks.md` (Kiro IDE review of the spec and the Correctness run).

Checkpoint commit: the commit that contains this file (`git log -1 --format=%h -- docs/progress.md`). Work went straight to `main`; there are no branches and no CI workflow. The local gates are the contract (see "Commands run").

## Build machine

| Item | Value |
|---|---|
| OS | Ubuntu 26.04.1 LTS, kernel 7.0.0-43-generic (spec target is Ubuntu 24.04; not measured there) |
| Python, uv | 3.12.11, 0.13.10 |
| CAD | build123d 0.13.0 on `cadquery-ocp-novtk` 8.0.1.1.0 (`OCP.__version__` 8.0.1.1; OCP exposes no OCCT version call) |
| Libraries | pydantic 2.14.4 |
| Test tools | pytest 9.2.0, hypothesis 6.170.23, ruff 0.17.6 |

## Commands run and what they printed

| Command | Result |
|---|---|
| `bash scripts/check-fast.sh` | exit 0: ruff clean, format clean, 143 passed, 83 deselected |
| `bash scripts/check-geometry.sh` | exit 0: 83 native tests passed (about 21 s) |
| `.venv/bin/python scripts/mutation_check.py --workdir <empty dir>` | 38 mutants, 38 killed, 0 survived, 0 capped, 0 invalid; control 226 passed before and after |
| `.venv/bin/python scripts/kernel_error_survey.py` | 37 angles x 25 offsets = 925 queries; largest kernel/oracle difference 8.882e-15 mm; about 8.8 ms per query including solid construction |
| `.venv/bin/arena verify --angle-deg 45 --offset-mm 0` | gap 2 mm, `satisfied`, exit 0 |
| `.venv/bin/arena verify --angle-deg 45 --offset-mm=-1.2` | gap 0.8 mm, `violated`, exit 1 |
| `.venv/bin/arena verify --angle-deg 45 --offset-mm=-0.5` | `indeterminate` (`within_ambiguity_band`), exit 2 (covered by a test) |
| `.venv/bin/arena sweep --angles-deg 0,30,60,90 --offsets-mm=-1.2` | `no_failure_found`, smallest gap about 8.05 mm, grid-only statement, exit 0 (covered by a test) |
| the same sweep with 45 added | `failure_found`, smallest gap 0.8 mm, exit 1 (covered by a test) |

Test count: 226 (15 repository contract, 25 oracle, 73 native adapter and fixture, 64 verdict layer, 49 CLI). 83 of them issue a native kernel query: all 73 native tests, 4 in the verdict layer and 6 CLI process tests.

### The mutation check found real gaps

The first run killed 31 of 38 mutants. The seven survivors were guards that no test exercised: the `NaN` witness masked a missing non-finite check, the kernel flag was never asserted, the inclusion flag never reached a test, the fixture validity and volume checks had no tampered-solid test, the oracle's non-finite message was unchecked, and an unknown verdict in aggregation was accepted. Eight tests were added (226 total) and the full run was repeated: all 38 killed.

## Decisions

- **ADR-003, direct OCP query.** build123d 0.13.0 `Shape.distance_to` returns `Value()` without checking `IsDone()`. `native.measure_distance` checks completion, solution count, finiteness and sign, and raises `NativeQueryError` with a reason code.
- **Tolerances stay at the spec values.** Comparison tolerance 1e-5 mm and ambiguity band 1e-5 mm. The observed kernel error on the survey grid is 8.9e-15 mm, so the comparison tolerance sits about 10^9 above it.
- **Added criterion CV-04.5.** A gap above 1.5 mm plus the band with an unclassified relation gives `indeterminate` (`relation_unclassified`). The first verdict table had no row for it.
- **LLM provider is Groq** (owner decision, 2026-11-28), recorded in `.kiro/steering/tech.md`. Spec sections 8.8, 9.4.1, 10.2 and 15.1 still say Anthropic first and need a text revision. `GROQ_API_KEY` was not set in the build environment. Groq refuses some VPN exit addresses with HTTP 403.
- **Public name is "ToleranceArena".** The spec title says "Community Edition"; the repository drops that label so it does not suggest a paid edition.
- **AI roles (planned, nothing measured yet).** The model does not find failures faster than numerical search, and no text may say it does. It supplies what search cannot: reading a mechanism from prose (#23), proposing contributors the problem omits, such as a coating on the cylinders (#22, the headline), and choosing among allowed bindings by a design note (#16). Every number still comes from the kernel and carries a result ID. A benchmark on planted cases with published raw tallies (#25) decides what the README may claim.
- **Design direction (planned).** The viewer uses the open Cloudscape design system for its shell and a custom Three.js workbench, with its own tokens, IBM Plex type and live scrubbing against the real kernel. The rules live in `.kiro/steering/design.md`, which loads only for files under `web/`. The `design-taste` skill is installed at user level, pinned to commit `3218793`, and is not part of the repository.

## Known limits

- One fixture, one pair (`pin` and `obstacle`), two cylinders. Nothing else is checked.
- `relation` is `separated` only when the gap exceeds the comparison tolerance and OCCT reports no inclusion. There is no intersection or containment classifier.
- For equal-height cylinders the witness z is not unique (the kernel reports two solutions at z = 8.0). Do not read meaning into witness z.
- Measured on Ubuntu 26.04 only. The 1e-5 mm tolerance was not re-checked on another kernel build or CPU.
- No CI workflow. `.githooks/pre-push` runs both gates; enable with `git config core.hooksPath .githooks`.
- `tasks.md` uses Kiro-style checkboxes and requirement links, but Kiro does not document that syntax. CV-T09 confirms how the IDE reads it.

## Kiro credits (issue 1)

Credit request submitted by the owner about 8 hours before 2026-11-28 07:09 UTC. Review takes up to 48 business hours. Status: pending approval. The rules require redeeming credit codes by 2026-12-04, and unredeemed codes expire. Check the Kiro usage dashboard for the credit amount once approved.

## Open work

Work is tracked as GitHub issues, 26 in total: https://github.com/vladimirrott/tolerance-arena/issues. Each has an owner label (`owner:kiro-ide`, `owner:kiro-cli`, `owner:claude-code`, `owner:human`), a priority, a milestone and native `blocked by` links. The Kiro IDE owns the features whose requirements map to properties (typed verifier, motion and variation, search and replay, repair policy). The first IDE issue is the native spec review and Correctness run (CV-T09). Nothing Kiro-owned has started.

Issues #22 to #25 (omission analyst, prose-to-fixture, sketch input, benchmark) and #26 (design system and motion) were added after the first plan. Issues #3 and #4 have no blocker and belong to Claude Code. Issues #11, #17, #22 to #24 and #26 wait on the Kiro IDE chain (#7, #8, #9, #10), so Claude Code cannot start them without taking work the ownership rule reserves for the IDE.

## Kiroween rules

The owner pasted the official rules on 2026-11-28. Facts taken from them: submission closes 2026-12-04 14:00 PT with no extensions; the credit request form closes 2026-12-01 12:00 PT and codes must be redeemed by 2026-12-04; the entry needs a functional URL that stays free until judging ends on 2027-01-29, a public GitHub repository with a detectable open source license and a root `.kiro/` directory that is not gitignored, a public YouTube video under three minutes, and a write-up on how Kiro was used. Insufficient use of Kiro leads to disqualification. Quebec, Argentina, Brazil, Italy, the Philippines, Russia, the UAE and sanctioned regions are excluded; Mexico and Romania are not on the list. The blog bonus accepts any third-party platform and requires a mention of the Kiroween 2026 hackathon.

Still to confirm by the owner: the Kiro features and models available in the owner's region, and the credit approval (issue 1).
