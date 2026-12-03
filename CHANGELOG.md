# Changelog

All notable changes to ToleranceArena are documented here.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). The project has not tagged a release yet. The entry below describes the content of `0.1.0` as the repository stands, and its date stays `Unreleased` until the maintainer tags it.

Each line comes from [docs/progress.md](docs/progress.md), [docs/KIRO_USAGE.md](docs/KIRO_USAGE.md), the closed GitHub issues or the code, read on 2026-12-03 at commit `0e5f062`. Where a claim rests on a record that this changelog could not re-run, the line says so.

## [0.1.0] - Unreleased

### Added

**The verifier**

- `arena verify` and `arena sweep` measure the gap between the pin and the obstacle of the `rotating_pin_v1` fixture with the Open CASCADE kernel (`BRepExtrema_DistShapeShape`, through build123d and OCP). A closed-form formula that imports no CAD code computes the same gap. The verdict is `satisfied`, `violated` or `indeterminate` against a 1.5 mm requirement, with a comparison tolerance and an ambiguity band of 1e-5 mm. A sweep states the grid it sampled and claims nothing between the grid points.
- A kernel crash, a hang or a malformed reply cannot produce a verdict. Each query runs in a spawned worker process with a 10 s deadline, a JSON-only pipe and a fresh process after any failure. `arena doctor` checks each capability it advertises by doing it once, including a worker restart after `SIGKILL`.
- A typed verifier contract with canonical hashes and normalised units, motion transforms, offset bindings and sampled sweeps (`arena fixture`, `arena validate-spec`).
- Bounded search with a credit ledger (`arena search`, strategies `seeded`, `sobol` and `differential-evolution`), a stored counterexample bundle, and `arena replay`, which re-measures the bundle in a fresh process with no model code and no key.
- `arena reduce` (smallest failing offset of a stored counterexample), `arena yield` (sampled violating fraction beside the worst case), `arena report` (one Markdown or HTML page from a bundle, with escaped values), `arena export-meshes` (one glTF per piece) and `arena export-lattice` (a dense measured grid for a server-free viewer).
- Repair policy immutability (`repair_policy.py`) and `arena repair-replay`, which replays a sealed before-and-after comparison offline. The repair proposer role and the controller are built and tested offline.

**Inputs**

- STEP assemblies through a sidecar YAML file that pins each STEP file by SHA-256 and declares one joint, one deviation and one requirement. `arena assembly` offers `validate`, `inspect`, `verify`, `sweep`, `search`, `replay`, `report` and `export-meshes`.
- Three mechanism families (`hinged-flap-post`, `sliding-block-post`, `lever-stop`) with closed-form reference distances, and two STEP samples (`latch-hook`, `drawer-carriage`) whose reference gap comes from sampling both surfaces without the kernel's distance query.
- `arena fixture-from-prose` and `arena verify-fixture`: a model reads a prose description, the kernel measures the solids and echoes their dimensions, and verification runs only after the echoed confirmation hash matches.

**The AI analysts**

- A failure analyst on the core Strands Agents SDK and Groq, with `qwen/qwen3.8-27b` as the only allowed model. It reaches the verifier through typed tools behind a gateway that charges a budget before it does any work, refuses malformed input and derives the campaign outcome from stored verdicts. A request-admission hook checks every outgoing request. The same analyst runs as a Kiro agent through an MCP server.
- An omission analyst (`arena omissions`) that proposes unmodelled contributors from a closed vocabulary, measures their effect, and renders or replays a stored report without a model.
- A registered evaluation protocol, a runner that tallies recorded runs (`scripts/analyst_eval.py`, `scripts/run_analyst_matrix.sh`) and a coverage map of one recorded run (`scripts/make_coverage_plot.py`).

**The viewer and the local API**

- `arena serve` runs a local HTTP API on `127.0.0.1` that checks the Host and Origin headers and serves the stored evidence of a run directory.
- A static viewer under `web/` (React, TypeScript, Three.js and Cloudscape) with one design system, live scrubbing against the real kernel, and a view of a sidecar assembly and its exported pieces.

**Engineering**

- Five local gates (`scripts/check-fast.sh`, `check-geometry.sh`, `check-agents.sh`, `check-web.sh`, `check-design.sh`) and a pre-push hook that runs the first three. The repository has no hosted CI.
- A mutation harness (`scripts/mutation_check.py`) with 1569 mutants, the length of its `MUTANTS` list on 2026-12-03. `docs/progress.md` records which batches were killed in which run.
- A suite of 4140 collected tests on 2026-12-03: 3319 in the fast gate, 367 native tests in the geometry gate and 454 in the agents gate (one run of each script). `check-agents.sh` fails when a collected test belongs to no gate, and each gate fails below its `MIN_TESTS` floor.
- A Kiro project setup: ten steering files, fifteen feature specs, five hooks, two custom agents, one skill and one Power in `.kiro/` and `power/`. `docs/KIRO_USAGE.md` logs only the sessions that ran.
- Community files: `SECURITY.md`, `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`, issue forms, a pull request template, `CITATION.cff`, `THIRD_PARTY_NOTICES.md`, this changelog and `ROADMAP.md`.

### Deferred

Open issues at the time of writing, each in [ROADMAP.md](ROADMAP.md):

- the pieces panel and the gap map of the whole box in the viewer (#47), the README animations beyond the first clip (#57) and a hosted demo (#17)
- a sketch image as input to prose-to-fixture (#24) and a bring-your-own-STEP guide (#55)
- a benchmark of the omission analyst and the repair step against planted cases (#25)
- the public release work: a fresh-clone install check, a history audit and the tag (#18)
- Kiro hooks on file and task events: the hook files exist, and their firing in a fresh session stays `blocked` in `docs/KIRO_USAGE.md` (#6)

Known limits that `docs/progress.md` records and that this release keeps:

- The 1e-5 mm kernel tolerance was measured on Ubuntu 26.04 and not on another kernel build or CPU.
- `relation` reads `separated` only when the gap exceeds the comparison tolerance and the kernel reports no inclusion. No intersection or containment classifier exists.
- The worker sets none of the thread-count environment variables and has no process-group supervision. The analyst runs in the parent process, and its budget ledger sits in memory.

### No live evidence yet

- **Failure analyst.** One live run exists (2026-12-02). It ended with status `budget_exhausted` and outcome `no_failure_found` after four requests and never reached the pose at 45 degrees and -1.2 mm, where the grid baseline finds the 0.8 mm gap. A registered evaluation of recorded runs sits under `assets/evaluation/`, and its tallies are not published (#35). Issue #58 reports that the provider drops the minus sign on number fields for this model, so, by that issue's count, none of the 126 recorded runs measured a negative offset and 1 of 120 scored runs measured a violated pose. This changelog could not re-run that measurement. The analyst's result says nothing about how often a model finds a failure, and no text here claims it beats numerical search.
- **Repair proposal.** The proposer, the controller, the paired comparison and the offline replay passed their tests and a scratch-copy replay. No live Groq repair-proposal run exists (#16).
- **Omission analyst.** Its tests ran against a scripted model and a fake HTTP wire. No live provider run exists, and the planted-case benchmark is not built (#25).
- **Prose to fixture.** One live request is recorded (`assets/recorded/fixture-2026-12-03-live-completed.json`) for one description, without a clearance verification. The earlier live attempts failed until a schema fix (`docs/KIRO_USAGE.md`). The record supports no claim about extraction accuracy on other descriptions.
