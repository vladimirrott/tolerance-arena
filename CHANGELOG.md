# Changelog

All notable changes to ToleranceArena are documented here.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). The project has not tagged a release yet. The entry below describes the content of `0.1.0` as the repository stands, and its date stays `Unreleased` until the maintainer tags it.

Each line comes from [docs/progress.md](docs/progress.md), [docs/KIRO_USAGE.md](docs/KIRO_USAGE.md), the evaluation pages under `docs/`, the GitHub issues or the code, read on 2026-12-04 at commit `c373fed`. Counts come from the gate logs of that tree and from the files that own them. Where a claim rests on a record that this changelog could not re-run, the line says so.

## [0.1.0] - Unreleased

### Added

**The verifier**

- `arena verify` and `arena sweep` measure the gap between the pin and the obstacle of the `rotating_pin_v1` fixture with the Open CASCADE kernel (`BRepExtrema_DistShapeShape`, through build123d and OCP). A closed-form formula that imports no CAD code computes the same gap. The verdict is `satisfied`, `violated` or `indeterminate` against a 1.5 mm requirement, with a comparison tolerance and an ambiguity band of 1e-5 mm. A sweep states the grid it sampled and claims nothing between the grid points.
- A kernel crash, a hang or a malformed reply cannot produce a verdict. Each query runs in a spawned worker process with a 10 s deadline, a JSON-only pipe and a fresh process after any failure. `arena doctor` checks each capability it advertises by doing it once, including a worker restart after `SIGKILL`.
- A typed verifier contract with canonical hashes and normalised units, motion transforms, offset bindings and sampled sweeps (`arena fixture`, `arena validate-spec`).
- Bounded search with a credit ledger (`arena search`, strategies `seeded`, `sobol` and `differential-evolution`), a stored counterexample bundle, and `arena replay`, which re-measures the bundle in a fresh process with no model code and no key.
- `arena reduce` (smallest failing offset of a stored counterexample), `arena yield` (sampled violating fraction beside the worst case), `arena report` (one Markdown or HTML page from a bundle, with escaped values), `arena export-meshes` (one glTF per piece) and `arena export-lattice` (a dense measured grid for a server-free viewer).
- Repair policy immutability (`repair_policy.py`), a reviewed repair proposal with a frozen paired validation plan, and `arena repair-replay`, which replays a sealed before-and-after comparison offline.

**Inputs**

- STEP assemblies through a sidecar YAML file that pins each STEP file by SHA-256 and declares one joint, one deviation and one requirement. `arena assembly` offers `validate`, `inspect`, `verify`, `sweep`, `search`, `replay`, `report` and `export-meshes`. [Bring your own STEP](docs/bring-your-own-step.md) walks from a STEP file to a replayed result.
- Three mechanism families (`hinged-flap-post`, `sliding-block-post`, `lever-stop`) with closed-form reference distances, and two STEP samples (`latch-hook`, `drawer-carriage`) whose reference gap comes from sampling both surfaces without the kernel's distance query.
- `arena fixture-from-prose` and `arena verify-fixture`: a model reads a prose description, the kernel measures the solids and echoes their dimensions, and verification runs only after the echoed confirmation hash matches.
- `arena fixture-from-sketch` (issue [#24](https://github.com/vladimirrott/tolerance-arena/issues/24)): one vision request turns a PNG or JPEG of a dimensioned sketch into plain text, and that text takes the prose path unchanged, with the same screen, echo and confirmation hash. The command refuses an image that is not a regular PNG or JPEG file, one over 4 MiB or one over 4096 by 4096 pixels, and it adds no supported mechanism. A recorded gate ran the two model steps on seven drawn sketches: five clean sketches reached an echo that measured the sketched values, and two defective sketches ended in a question ([docs/sketch-input.md](docs/sketch-input.md)).

**The AI analysts**

- A failure analyst on the core Strands Agents SDK and Groq, with `qwen/qwen3.8-27b` as the only allowed model. It reaches the verifier through typed tools behind a gateway that charges a budget before it does any work, refuses malformed input and derives the campaign outcome from stored verdicts. A request-admission hook checks every outgoing request. The first message declares the parameter box, the requirement and the budget, every tool result carries a coverage block that the verifier computes, and a run ends with an analysis that the model wrote or that code labels as written by code. The same analyst runs as a Kiro agent through an MCP server.
- The analyst writes the offset as signed decimal text (issue [#58](https://github.com/vladimirrott/tolerance-arena/issues/58)). The provider dropped the minus sign of a `number` field for this model: 0 of 40 negative signs survived in the first probe and 4 of 40 in a repeat, and the same field as signed decimal text kept 40 of 40 in both ([docs/groq-negative-number-defect.md](docs/groq-negative-number-defect.md)). Any other text is an invalid scenario and costs one credit.
- An omission analyst (`arena omissions`) that proposes unmodelled contributors from a closed vocabulary, measures their effect, and renders or replays a stored report without a model.
- [The adversarial mechanism page](docs/adversarial-mechanism.md) (issue [#66](https://github.com/vladimirrott/tolerance-arena/issues/66)): what the model may and may not do and which file enforces each rule, how the rungs were tested, what the numbers show and what they leave open. A test recomputes its numbers from the stored records.

**The evaluation**

- A registered protocol ([docs/analyst-evaluation-protocol.md](docs/analyst-evaluation-protocol.md)) with a runner that tallies recorded runs, Wilson intervals and a claim rule that code applies. Each rung is an annotated tag that the runner exports with `git archive`, and the runner refuses a record that starts before the commit that registered its rung ([docs/analyst-evaluation-rungs.md](docs/analyst-evaluation-rungs.md)).
- The 12-cell matrix of rungs v0 to v3 ran on 2026-12-03: 125 records, of which 120 count as scored runs ([docs/analyst-evaluation.md](docs/analyst-evaluation.md)). The protocol gained one amendment per later rung, each dated 2026-12-03 and committed before its first record. Rung v4 ran 160 registered runs, and rung v5 ran 800 ([docs/analyst-evaluation-v5.md](docs/analyst-evaluation-v5.md)) with two arms: arm S keeps the sampling procedure in the prompt and arm U removes it.
- An ensemble generator (`scripts/make_eval_ensemble.py`) that draws positive and negative boxes, needle boxes (a thin violated sliver) and near-miss boxes (a smallest gap just above the requirement), each labelled by the analytic oracle and each committed file checked against what the script writes.
- Baselines that use no model: an aspect-matched grid, a scripted three-round procedure, seeded random sampling, a scrambled Sobol sequence and differential evolution, each limited to the analyst's 24 poses per box. The [adaptive baselines page](docs/analyst-baselines-adaptive.md) adds differential evolution, batch and sequential Bayesian optimisation and multistart Nelder-Mead, generated offline from stored results.
- A planted-case benchmark of the omission analyst and the repair step (`scripts/planted_benchmark.py`, issue [#25](https://github.com/vladimirrott/tolerance-arena/issues/25)) with 9 omission cases and 6 repair cases, a committed offline run and three live runs ([docs/evaluation.md](docs/evaluation.md), [docs/evaluation-live.md](docs/evaluation-live.md)).
- The rung v6 harness: three arms with the same prompt, boxes and budget that differ in what the evaluation result returns (everything, no coverage block, or the result id and the status only), 900 planned runs and spend limits of 7 USD per arm and 15 USD in all ([docs/analyst-evaluation-v6.md](docs/analyst-evaluation-v6.md)).
- The rung v7 harness (arm H, the hybrid): one model call of up to 8 poses, then a bounded Nelder-Mead search that spends the rest of 24 poses, 400 planned runs and a spend limit of 3 USD ([docs/analyst-evaluation-v7.md](docs/analyst-evaluation-v7.md)).
- The rung v7 replicate harness (`--campaign replicate`): the same arm H design run a second time into `assets/evaluation/v7/h-rep` under its own registered amendment and a spend limit of 3 USD, and a page that sets the two campaigns side by side without pooling them ([docs/analyst-evaluation-v7-replicate.md](docs/analyst-evaluation-v7-replicate.md)). No replicate record exists yet.
- Offline scripts for the analyst runs: `scripts/analyst_eval.py`, `scripts/run_analyst_matrix.sh` and the matrix runners for rungs v4 to v6, and a coverage map of one recorded run (`scripts/make_coverage_plot.py`).

**The viewer, the demo and the media**

- `arena serve` runs a local HTTP API on `127.0.0.1` that checks the Host and Origin headers and serves the stored evidence of a run directory.
- A static viewer under `web/` (React, TypeScript, Three.js and Cloudscape) with one design system, live scrubbing against the real kernel, a studio-lit 3D view with a clearance shell around the obstacle, and a view of a sidecar assembly and its exported pieces. The viewer computes no verdict.
- A browser workbench on `arena serve` for a real analysis: choose one of six mechanisms and read its declared requirement, measure one pose, sweep a grid or search with a budget and a seed, follow live progress and cancel, and read a verdict that quotes the scope the API returns, with a gap map, the 3D view, findings, replay, export and a list of past runs. It adds a recorded AI adversary view, a guide layer and a determinism label on each step. Fifteen user stories ([docs/user-stories.md](docs/user-stories.md)) run in a real browser against the real kernel with `scripts/check-ui.sh`, and `scripts/ui-stories/mutate.py` breaks the page one line at a time to see the stories go red (17 of its 29 changes have run: 16 killed, 1 survivor, 12 not run). The page still computes no verdict.
- A pieces panel and a gap map of the whole angle-by-offset box (issue [#47](https://github.com/vladimirrott/tolerance-arena/issues/47)). The map reads a lattice that `arena export-lattice` measured and marks the cell nearest the current pose. In the scene, a ribbon joins the stored witness points of the failing pose and an orbit path follows the stored cells.
- A static demo on GitHub Pages ([ADR 0001](docs/adr/0001-public-demo-on-github-pages.md)) that opens on a 12 second tour of the 0.8 mm failure, drawn from recorded kernel output, with a skip button and a replay button. A mdBook docs site deploys from the same workflow.
- Six README clips recorded from real runs or from committed records, one command to rebuild them (`bash scripts/readme-media/build.sh`), and a hero clip that shows the terminal and the viewer side by side. The README opens on the logo, the hero clip, a summary and a section on how Kiro was used ([docs/readme-media.md](docs/readme-media.md)).

**Install and release**

- `install.sh`, `uvx` and `uv tool install` from a git tag, the release wheel, a `Containerfile` and the source checkout, with an `arena` entry point that prints the cause and the fix when a system library of the CAD wheel is missing. `scripts/build-release.sh` builds `dist/` and `SHA256SUMS`. It uploads nothing ([docs/install.md](docs/install.md)).

**Engineering**

- Nine check scripts: `check-fast.sh`, `check-geometry.sh`, `check-agents.sh`, `check-web.sh`, `check-design.sh`, `check-docs.sh`, `check-demo.sh`, `check-mdbook-links.sh` and `check-install.sh`. A pre-push hook runs the first three. The repository has no hosted CI beyond the workflow that publishes the docs site.
- A mutation harness (`scripts/mutation_check.py`) with 2215 mutants, the length of its `MUTANTS` list on 2026-12-04. `docs/progress.md` records which batches were killed in which run.
- A suite of 5949 collected tests on 2026-12-04: 4890 in the fast gate, 385 native tests in the geometry gate, 663 in the agents gate and 11 install tests that only `check-install.sh` runs (one run of each script). `check-agents.sh` fails when a collected test belongs to no gate, and each gate fails below its `MIN_TESTS` floor.
- A final review of the finished repository (issue [#38](https://github.com/vladimirrott/tolerance-arena/issues/38), [docs/final-review.md](docs/final-review.md)) in five lanes, with each finding reproduced before its fix.
- A Kiro project setup: 10 steering files, 16 feature specs, 5 hooks, 2 custom agents, one skill and one Power in `.kiro/` and `power/`. `docs/KIRO_USAGE.md` logs only the sessions that ran and records 52 rows.
- Community files: `SECURITY.md`, `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`, issue forms, a pull request template, `CITATION.cff`, `THIRD_PARTY_NOTICES.md`, this changelog and `ROADMAP.md`.

### Fixed

- The design scan filtered on the absolute path, so a checkout below a hidden or build-named directory such as `~/.cache` scanned no file and exited zero. It now filters on the path below `web/`, and three tests and one mutant pin it.
- `arena doctor` listed STEP import and GLB export as missing although `arena assembly` and `arena export-meshes` provide them. It names the two limits that remain.
- The analyst offset sign (issue #58, above).

### Not in 0.1.0

Open issues at the time of writing, each in [ROADMAP.md](ROADMAP.md):

- the public release work: a fresh-clone install check, a history audit and the tag (#18)
- Kiro hooks on file and task events: the hook files exist, and their firing stays `blocked` in `docs/KIRO_USAGE.md` (#6)
- the hackathon submission steps that the owner performs (#1, #19, #20, #21)
- a live end-to-end run of `arena fixture-from-sketch`

Known limits that the pages record and that this release keeps:

- The 1e-5 mm kernel tolerance was measured on Ubuntu 26.04 and not on another kernel build or CPU.
- `relation` reads `separated` only when the gap exceeds the comparison tolerance and the kernel reports no inclusion. No intersection or containment classifier exists.
- The worker sets none of the thread-count environment variables and has no process-group supervision. The analyst runs in the parent process, and its budget ledger sits in memory.
- The install routes were checked on Linux x86_64. Alpine fails because the CAD wheel has no musl build, and aarch64, macOS and Windows are unverified.

### Evidence and its limits

Every row below comes from a stored record or a generated report. None of it supports a claim about a model on designs that the repository author did not plant or draw.

- **One model.** The analyst runs `qwen/qwen3.8-27b` on Groq, a preview model that the provider may retire, at one reasoning effort (`low`) in the registered v4 and v5 runs, on one mechanism family (`rotating_pin_v1`).
- **Rungs v0 to v3.** 1 of 120 scored runs measured a violated pose. These runs used a `number` field for the offset, so the provider dropped the minus sign, and the tallies say nothing about the analyst when it can write the negative half of the range. The full box supports no capability claim.
- **Rung v4.** On the positive boxes of cell C the analyst hit in 47 of 52 scored runs (Wilson 95% [0.794, 0.958]), and the report calls that comparable to or lower than the no-model baseline, whose grid found 20 of 20 boxes.
- **Rung v5.** On the needle boxes arm S hit in 86 of 97 scored runs and arm U in 77 of 97, above the best one-pass baseline rate of 0.400. On the e1 positive boxes the arms hit in 83 of 96 and 82 of 97, comparable to or lower than the best baseline rate of 0.900. The report compares run-level hit rates with box-level baseline rates, and its n1 interval does not exclude a drop larger than 10 percentage points between the arms.
- **Adaptive baselines.** On the needle boxes both analyst arms lie above a batch Bayesian optimiser that works in rounds of 8 poses. A sequential Bayesian optimiser, which sees every result before it picks the next pose, shows no detected difference. On the positive boxes the analyst lies below both optimisers.
- **Rung v6.** 900 records exist (300 per arm), and [the v6 report](docs/analyst-evaluation-v6.md) and the [pose-matched analysis](docs/analyst-v6-pose-matched.md) read them. The pose-matched analysis was written after the results, so it explores and confirms nothing.
- **Rung v7.** 400 records exist. On the needle boxes the hybrid hit 186 of 199 scored runs and on the E1 positive boxes 87 of 100, below a sequential Bayesian optimiser there (0.967). It is one campaign of one model, and the [mechanism page](docs/adversarial-mechanism.md) holds the comparison and the limits.
- **Planted cases.** Three live runs on cases that the repository author planted. The omission analyst ranked the planted contributor first in every scored variant, and the verifier confirmed the flip in about two thirds of them. The repair step met the hidden constraint in 24 of 28 and 22 of 28 scored runs on runs 2 and 3 and fixed the source case less often than the no-model optimizer. The repair prompt was tuned on the same six cases, so they are no held-out measurement.
- **Failure analyst, first live run.** One live run of 2026-12-02 ended `budget_exhausted` with outcome `no_failure_found` after four requests and never reached the pose at 45 degrees and -1.2 mm.
- **Omission analyst, live run.** One run of 2026-12-03 measured 3 proposals and ended `unsupported_claim`: the summary guard refused the model's text and kept the measured results.
- **Prose to fixture.** One live request is recorded (`assets/recorded/fixture-2026-12-03-live-completed.json`) for one description, without a clearance verification. The record supports no claim about extraction accuracy on other descriptions.
- **Sketch input.** The recorded gate proves the two model steps as they ran on 2026-12-03. It is no live end-to-end run of the shipped command.
