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

## Known limits

- One fixture, one pair (`pin` and `obstacle`), two cylinders. Nothing else is checked.
- `relation` is `separated` only when the gap exceeds the comparison tolerance and OCCT reports no inclusion. There is no intersection or containment classifier.
- For equal-height cylinders the witness z is not unique (the kernel reports two solutions at z = 8.0). Do not read meaning into witness z.
- Measured on Ubuntu 26.04 only. The 1e-5 mm tolerance was not re-checked on another kernel build or CPU.
- No CI workflow. `.githooks/pre-push` runs both gates; enable with `git config core.hooksPath .githooks`.
- `tasks.md` uses Kiro-style checkboxes and requirement links, but Kiro does not document that syntax. CV-T09 confirms how the IDE reads it.

## Open work (Kiro-owned, nothing started)

| Task | Owner | State |
|---|---|---|
| CV-T09 IDE spec review and Correctness run | Kiro IDE | pending |
| CV-T10 register and trigger hooks | Kiro IDE or CLI | pending |
| H0, M0, M1, M2 and later milestones in the spec | Kiro | pending |

## Kiroween facts that are not verified

Devpost refuses automated reads, so the following come from third-party pages and need a check in a browser by the owner: deadline 4 December 2026 14:00 PT, the eligibility list (Mexico is not named either way), a claimed 16 November eligibility amendment, the blog bonus rules (2025 required dev.to; the hashtag differs between sources) and the requirement for a public repository with an OSI license and a root `.kiro` directory.
