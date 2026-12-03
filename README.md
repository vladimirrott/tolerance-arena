<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/logo-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="assets/logo-light.svg">
    <img alt="ToleranceArena" src="assets/logo-light.svg" width="420">
  </picture>
</p>

<h3 align="center">Four angles say the mechanism is safe.<br>A fifth angle finds a 0.8 mm gap where 1.5 mm is required.</h3>

<p align="center">ToleranceArena hunts for the pose where a moving mechanism breaks its clearance.<br>A CAD kernel measures every candidate, an independent formula checks the kernel,<br>and every verdict rests on a number you can re-run.</p>

<p align="center">
  <a href="https://kiroween.devpost.com/"><img alt="Kiroween 2026" src="https://img.shields.io/badge/Kiroween-2026-ff8a3d?style=for-the-badge&labelColor=0a0e11"></a>
  <a href="https://kiroween.devpost.com/"><img alt="Category: Frankenstein" src="https://img.shields.io/badge/category-Frankenstein-3ed0b4?style=for-the-badge&labelColor=0a0e11"></a>
  <a href="https://strandsagents.com/docs/"><img alt="Strands Agents SDK" src="https://img.shields.io/badge/agents-Strands%20SDK-ff8a3d?style=for-the-badge&labelColor=0a0e11"></a>
  <a href="https://console.groq.com/docs"><img alt="Groq" src="https://img.shields.io/badge/inference-Groq-3ed0b4?style=for-the-badge&labelColor=0a0e11"></a>
  <a href="https://opensource.org/license/EUPL-1.2"><img alt="License EUPL-1.2" src="https://img.shields.io/badge/license-EUPL--1.2-ff8a3d?style=for-the-badge&labelColor=0a0e11"></a>
</p>

<p align="center">
  <a href="#see-it-in-30-seconds">Quick start</a> ·
  <a href="#how-it-fits-together">How it works</a> ·
  <a href="#what-adversarial-means-here">Adversarial search</a> ·
  <a href="#the-demo-a-gap-that-vanishes-at-one-pose">Demo</a> ·
  <a href="#why-you-can-trust-a-verdict">Trust</a> ·
  <a href="#the-ai-analyst">AI analyst</a> ·
  <a href="#how-kiro-is-used">Kiro</a>
</p>

> [!TIP]
> **For judges.** Run the 30-second demo below, then read [`docs/progress.md`](docs/progress.md) for what each command printed and [`docs/KIRO_USAGE.md`](docs/KIRO_USAGE.md) for the Kiro log. The status table says what is built and what is planned, and this README claims nothing beyond it. Contest: [Kiroween 2026](https://kiroween.devpost.com/) and its [official rules](https://kiroween.devpost.com/rules).

**Frankenstein, on purpose.** A CAD kernel, a closed-form formula, a bounded search and a language model do not belong in one tool. A referee makes them work together. The search and the model propose poses, the kernel measures them, the formula checks the kernel, and a verdict exists only when the two numbers agree.

## See it in 30 seconds

You need Python 3.12 and [uv](https://docs.astral.sh/uv/).

```sh
uv sync --locked
.venv/bin/arena sweep --angles-deg 0,30,60,90 --offsets-mm=-1.2      # no_failure_found
.venv/bin/arena sweep --angles-deg 0,30,45,60,90 --offsets-mm=-1.2   # failure_found: 0.8 mm
```

The first sweep passes. It checked four angles and says so: it makes no claim about the angles between them. The second sweep adds 45 degrees and finds the failure.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/gap-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="assets/gap-light.svg">
    <img alt="Gap against arm angle. Four grid angles all stay above 8 mm, while the gap falls to 0.8 mm at 45 degrees, below the 1.5 mm requirement." src="assets/gap-light.svg" width="760">
  </picture>
</p>

<p align="center"><sub>The gap between pin and obstacle as the arm turns, from the analytic oracle (<code>scripts/make_gap_plot.py</code>). The kernel agrees with the oracle to 1e-14 mm in a 925-query survey.</sub></p>

<!-- readme-media:start -->
<p align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="assets/media/core-story.png">
    <img
      alt="Terminal recording. A sweep over four angles prints no_failure_found. A search with a budget of 12 evaluations prints failure_found with a gap of 0.8 mm at 45 degrees and -1.2 mm. A replay of the stored bundle prints replay: match."
      src="assets/media/core-story.gif"
      width="830">
  </picture>
</p>

<p align="center"><sub>Terminal recording of real runs, waiting cut: the recording skips the seconds each command takes. <code>arena sweep --angles-deg 0,30,60,90 --offsets-mm=-1.2</code> reads <code>no_failure_found</code> on four angles. <code>arena search --spec mechanism.yaml --budget 12 --seed 42 --output bundle</code> finds the 0.8 mm gap at 45 degrees. <code>arena replay bundle</code> re-measures the stored scenario in a fresh process, with no model code and no key, and ends on <code>replay: match</code> for the scenario ID <code>scenario-bddcb450a86a87761837efc7837bc40304a3d6944919096373918f7ba478e396</code>. Recorded by <a href="scripts/readme-media/core-story.tape">scripts/readme-media/core-story.tape</a>, built by <code>bash scripts/readme-media/build.sh</code> (<a href="docs/readme-media.md">docs/readme-media.md</a>).</sub></p>
<!-- readme-media:end -->

## How it fits together

```mermaid
flowchart LR
    S["Searchers<br/>grid sweep (built)<br/>AI analyst (built, tested offline)<br/>seeded search (planned)"] -- "poses to try" --> V
    V{{"Referee: the verifier<br/>OCCT kernel + independent formula"}} -- "measured gap and verdict" --> L[("Stored verdicts")]
    L -- "campaign outcome" --> O["failure found / no failure found"]
    L -. "replay without a model (planned)" .-> R["Fresh process"]
    O -. "AI repair and paired comparison (planned)" .-> F["Verified before and after"]
```

ToleranceArena has two core parts.

- **Lean verification** is the deterministic part: a kernel measurement, an independent formula and a verdict rule, with no model and no key.
- **The AI analyst** is the search part: a language model proposes which poses to measure, and the verifier measures every one of them. The model never decides a verdict, and the campaign outcome comes from stored verdicts.

| Piece | State |
|---|---|
| Kernel measurement, independent formula, verdict rule | ✅ built, measured |
| Supervised CAD worker and `arena doctor` | ✅ built, measured |
| Grid sweep that states what it sampled | ✅ built, measured |
| AI analyst: [Strands Agents SDK](https://strandsagents.com/docs/) on [Groq](https://console.groq.com/docs), model `qwen/qwen3.8-27b` | 🧪 built, tested offline, [120 scored evaluation runs](docs/analyst-evaluation.md) on 2026-12-03 (1 measured a violated pose) |
| Seeded random, Sobol and differential-evolution search | ⬜ planned (#9) |
| Stored counterexample that replays offline | ⬜ planned (#9) |
| AI repair proposal with a paired before and after comparison | ⬜ planned (#16) |
| Local API and evidence viewer | ⬜ planned (#11, #26) |
| Hosted demo | ⬜ planned (#17) |
| Omission analyst, prose-to-fixture, sketch input | ⬜ planned (#22 to #24) |

The fixture is synthetic: one pair of cylinders. Nothing here certifies a design.

## What adversarial means here

The adversary is a search for the worst case. No model fights another model. The requirement is a gap of at least 1.5 mm, and the search looks for a pose (the arm angle) and a placement offset, both inside the declared bounds, where the measured gap drops below that. Three searchers share one referee, the verifier:

- a coarse grid sweep (built): four angles miss the failure and five find it, as the demo below shows;
- seeded random search, Sobol sampling and differential evolution (planned, issue #9);
- the AI analyst (built, tested offline): it proposes poses through typed tools, inside a budget that counts every evaluation.

The verifier decides what counts as a failure, never the model. A failure found is meant to be stored with its frozen problem and replayed offline without a model (planned). The fixture has two parameters and a known answer, 0.8 mm at 45 degrees and -1.2 mm, so a plain seeded search finds the same failure and this README claims no advantage for the model. What only a model can add is planned and not built: proposing contributors the declared model leaves out (#22), building the fixture from a prose description (#23) and from a dimensioned sketch (#24).

## The demo: a gap that vanishes at one pose

The `rotating_pin_v1` fixture has a pin that orbits the origin at radius 40 mm while its arm turns from 0 to 90 degrees. A fixed obstacle stands at radius 46 mm and 45 degrees. Tolerance can shift the obstacle 1.2 mm in either radial direction. The requirement is a surface gap of at least 1.5 mm.

At the nominal position the gap is 2.0 mm. With the obstacle shifted 1.2 mm toward the origin, the gap at 45 degrees drops to 0.8 mm.

```console
$ arena verify --angle-deg 45 --offset-mm 0
fixture: rotating_pin_v1
requirement: pin-obstacle gap >= 1.5 mm
native_gap_mm: 2
reference_gap_mm: 2
verdict: satisfied
[exit 0]

$ arena verify --angle-deg 45 --offset-mm=-1.2
native_gap_mm: 0.8
reference_gap_mm: 0.8
verdict: violated
reason_codes: clearance_below_minimum
[exit 1]
```

(Output trimmed to the decisive lines. Each run also prints the tolerances, the relation and the checked pair.)

The coarse sweep from the top, in full:

```console
$ arena sweep --angles-deg 0,30,60,90 --offsets-mm=-1.2
points_evaluated: 4
minimum_measured_distance_mm: 8.04831268601
campaign_conclusion: no_failure_found
scope: Sampled grid only: 4 points (4 angles x 1 offsets) ... This says nothing about angles or offsets between grid points ...
[exit 0]

$ arena sweep --angles-deg 0,30,45,60,90 --offsets-mm=-1.2
points_evaluated: 5
violated: 1
minimum_measured_distance_mm: 0.8
campaign_conclusion: failure_found
[exit 1]
```

`no_failure_found` means the sampled points held and nothing more.

## Why you can trust a verdict

- **Two numbers must agree.** The [Open CASCADE](https://occt3d.com/open-cascade-technology/index.html) (OCCT) kernel measures the minimum distance between the two solids, through [build123d](https://build123d.readthedocs.io/) and OCP. An analytic formula that imports no CAD code computes the same distance. Let d_k be the kernel gap, d_o the formula gap, and c = 1.5 mm the requirement.

  | Condition | Verdict |
  |---|---|
  | \|d_k − d_o\| ≤ 1e-5 mm, d_k > c + 1e-5 mm and the solids are `separated` | `satisfied` |
  | \|d_k − d_o\| ≤ 1e-5 mm and d_k < c − 1e-5 mm | `violated` |
  | the kernel query failed, the numbers disagree, d_k is not a finite number, d_k lies within 1e-5 mm of c, or d_k is above that band and the solids are not `separated` | `indeterminate` |

  The tool never fills a missing kernel measurement with the formula. A disagreement between the two is a finding in its own right and shows up as a reason code.
- **A kernel crash cannot produce a verdict.** Each kernel query runs in a separate worker process under a 10 s deadline. A crash, a hang, a half-sent reply or an unparseable reply discards the worker and reports `indeterminate` with the reason code `kernel_query_failed` and a `worker_*` native error, exit 2. The next query starts a fresh worker. The supervisor strips provider credentials from the worker's environment, and text from the worker loses its control characters before the terminal shows it and never reaches a model.
- **The model never decides.** It proposes poses. Every measured number comes from the verifier, and the campaign outcome comes from stored verdicts.
- **Guards are mutation-tested.** The harness removes one guard at a time and requires a test to fail for each. It holds 324 mutants, and 1162 tests back them.
- **Every verdict names its scope.** Each run prints what it checked and what it did not.

`arena doctor` checks each capability this build advertises by doing it once: a kernel query, a failed-query report, a worker round trip, and a worker restart after `SIGKILL`. `--in-process` skips the worker for debugging.

## The AI analyst

The analyst is the second core part. A language model proposes poses to measure through three typed tools: describe the problem, evaluate up to eight scenarios, read stored evidence. The model proposes poses and writes a summary. Each measured number comes from the same verifier, and the campaign outcome comes from stored verdicts, not from the model's text, which is advisory and passes only a minimal screen. A budget caps tool calls, scenario evaluations, model requests and active time, and each model request has its own output-token cap. An analysis may cite only results whose kernel query completed.

The analyst uses the core [Strands Agents SDK](https://strandsagents.com/docs/) (open source, from [AWS](https://aws.amazon.com/)) against [Groq](https://console.groq.com/docs) with one model, `qwen/qwen3.8-27b`, which Groq lists as a preview and may retire. Its dependencies sit in their own install group, so the verifier installs and runs without them:

```sh
uv sync --locked --group agents
bash scripts/check-agents.sh
# one real run: spends Groq quota (at most four model requests) and needs your own key
GROQ_API_KEY=... .venv/bin/python scripts/analyst_live_run.py --out runs/analyst-live.json
```

Status: built and tested against a scripted model and a faked HTTP wire. One live run was recorded on 2026-12-02: the model spent its four turns near the nominal pose and found no violation, while the 21-point grid baseline found the 0.8 mm gap. On 2026-12-03 the registered 12-cell matrix added 125 records, and [`docs/analyst-evaluation.md`](docs/analyst-evaluation.md) publishes the raw tallies. On the full box, cells 1, 3, 7, 9 and 11 measured a violated pose in 0 of 10 scored runs each (Wilson 95% [0.000, 0.277]) and cell 5 measured 1 of 10 (Wilson 95% [0.018, 0.404]); every full-box comparison reads `no difference detected` beside the seeded random baseline (30 of 100 seeds). On the off-lattice box all six cells measured 0 of 10 (Wilson 95% [0.000, 0.277]); the seeded random baseline found a violation in 37 to 42 of 100 seeds, and every comparison reads `intervals do not overlap` with the agent interval below the random interval. This README claims nothing beyond those non-overlapping intervals, and it claims no speed or success-rate advantage. The live-run command above writes a labelled record of one run next to a fixed grid-sweep baseline (`TOLERANCE_ARENA_REASONING_EFFORT` is optional).

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/coverage-2026-12-02-low-budget-exhausted-19-poses-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="assets/coverage-2026-12-02-low-budget-exhausted-19-poses-light.svg">
    <img alt="Coverage of one recorded run of 2026-12-02: 19 measured poses, no violation found. The box is 0 to 90 degrees by -1.2 to 1.2 mm. The shaded region below the 1.5 mm requirement lies at negative offsets around 45 degrees, where this run measured nothing." src="assets/coverage-2026-12-02-low-budget-exhausted-19-poses-light.svg" width="440">
  </picture>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/coverage-2026-12-02-none-failure-found-14-poses-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="assets/coverage-2026-12-02-none-failure-found-14-poses-light.svg">
    <img alt="Coverage of one recorded run of 2026-12-02: 14 measured poses, a violation found at 45 degrees and -1.2 mm. The box is 0 to 90 degrees by -1.2 to 1.2 mm, with the shaded region below the 1.5 mm requirement." src="assets/coverage-2026-12-02-none-failure-found-14-poses-light.svg" width="440">
  </picture>
</p>

<p align="center"><sub>Where two recorded analyst runs of 2026-12-02 measured, from <code>scripts/make_coverage_plot.py</code>. Left: one recorded run, 19 poses, no violation found. Right: one recorded run, 14 poses, the violation found. Each box is 0 to 90 degrees by -1.2 to 1.2 mm. The shaded region is where the analytic gap is below the 1.5 mm requirement, down to 0.80 mm at 45 degrees and -1.2 mm. Numbered points are the poses each run measured in request order; the 21 crosses are the baseline grid. One recorded run per figure: it claims no rate and no speed comparison with numerical search.</sub></p>

<details>
<summary><b>All the commands</b></summary>

```sh
uv sync --locked
.venv/bin/arena verify --angle-deg 45 --offset-mm 0
.venv/bin/arena verify --angle-deg 45 --offset-mm=-1.2 --json
.venv/bin/arena sweep --angles-deg 0,30,45,60,90 --offsets-mm=-1.2
.venv/bin/arena doctor
```

Write a negative value after an equals sign (`--offset-mm=-1.2`). In a comma list such as `--offsets-mm`, the same rule applies to the whole list.

Exit status: `0` for `satisfied` or `no_failure_found`, `1` for `violated` or `failure_found`, `2` for everything else (invalid input, a failed kernel query, `indeterminate`, `inconclusive`, an unexpected error), `130` after an interrupt.

</details>

## How it is checked

```sh
bash scripts/check-fast.sh       # ruff, format, mypy --strict, tests that issue no kernel query
bash scripts/check-geometry.sh   # the tests that run the real OCCT kernel, under a hard timeout
bash scripts/check-agents.sh     # the analyst layer; needs the agents group
.venv/bin/python scripts/mutation_check.py --workdir <empty scratch dir>
```

The three gates run 657, 161 and 344 tests, 1162 in all, and `check-agents.sh` fails if any collected test belongs to no gate. A git pre-push hook runs all three (`git config core.hooksPath .githooks`). `docs/progress.md` records what each command printed, the latest mutation run and what is still open.

<details>
<summary><b>Layout</b></summary>

- `src/tolerance_arena/`: `oracle.py` (formula), `fixture.py` (solids), `native.py` (kernel query), `worker.py` (supervised CAD process), `verify.py` (verdict rules and sweep), `doctor.py` (capability check), `kernel_types.py` (types shared without the kernel), `cli.py`, and `agents/` (the analyst).
- `.kiro/`: steering files and the `clearance-verifier` spec (requirements, design, tasks). `AGENTS.md` indexes them.
- `assets/`: logo, hackathon images and the gap figure, with the scripts that draw them.
- `docs/`: the specification this work follows, plus the progress log, the development log, `KIRO_USAGE.md` and `use-cases.md` (notes from a web search).

</details>

## What it will not claim

- It checks one named pair at the poses you give it and nothing else.
- A search that finds nothing proves nothing about the poses it did not sample.
- It makes no claim that the model beats numerical search, and no accuracy or speed claim until a recorded run measures one.
- It does not certify a design.

## Built with

| Part | What it does here |
|---|---|
| [Kiro](https://kiro.dev/) (from [AWS](https://aws.amazon.com/)) | IDE and CLI for specs, steering and hooks. See the next section for what has run. |
| [Strands Agents SDK](https://strandsagents.com/docs/) | The agent loop of the analyst, used directly with no harness. |
| [Groq](https://console.groq.com/docs) | The model endpoint, with `qwen/qwen3.8-27b` as the only allowed model. |
| [Open CASCADE](https://occt3d.com/open-cascade-technology/index.html), [build123d](https://build123d.readthedocs.io/) and [OCP](https://github.com/CadQuery/OCP) | The solids and the minimum-distance query, [`BRepExtrema_DistShapeShape`](https://occt3d.com/dev/doc/refman/html/class_b_rep_extrema___dist_shape_shape.html). |
| [uv](https://docs.astral.sh/uv/) and [Hypothesis](https://hypothesis.readthedocs.io/) | The locked environment and the property tests. |

## How Kiro is used

Kiro CLI has run two tasks on this repository so far: issue 29 (row K08) and issue 41 (row K10). [`docs/KIRO_USAGE.md`](docs/KIRO_USAGE.md) is the log: each Kiro activity gets a row with its date, surface, version, command, output and result, and every other row reads `planned`. The `.kiro/` files are inputs prepared for Kiro, not a record of Kiro sessions.

| Kiro feature | Planned use here | State |
|---|---|---|
| [Steering](https://kiro.dev/docs/steering/) | Seven files in `.kiro/steering/` carry the product, stack, structure, invariants, workflow and security rules. File-scoped testing and writing files and a verification skill follow in #42. | ⬜ written, not yet read by Kiro |
| [Specs](https://kiro.dev/docs/specs/) | The `clearance-verifier` spec (requirements, design, tasks) in `.kiro/specs/`, reviewed and extended in the IDE (#2, #27), plus an `analyst-tuning` spec (#36). | ⬜ planned |
| [Correctness](https://kiro.dev/docs/specs/correctness/) | Property extraction from the requirements, with linked property tests (#2). | ⬜ planned |
| [Hooks](https://kiro.dev/docs/hooks/) | A stop gate that runs the fast checks, a tool guard, a facts hook (#39, #40, #42), and the check scripts on a file event (#6). | ⬜ planned |
| Custom agents and MCP servers | A read-only reviewer agent and an MCP server that exposes the verifier (#5), and an `analyst` agent that works through an MCP gateway with the analyst budget (#41, row K10). | ✅ #41 / ⬜ #5 |
| [Powers](https://kiro.dev/docs/powers/) | `power/tolerance-arena-verification/` packages the verification skill and the testing steering (#43). | ✅ installed from a scratch copy, skill activated, uninstalled, K16 |
| Kiro CLI | Terminal implementation: the live analyst runs and their evaluation, deploy and release (#4, #5, #16 to #18, #22, #29 to #35, #38 to #43). | ⬜ planned |

## License

[European Union Public Licence, version 1.2 only](https://opensource.org/license/EUPL-1.2) (`EUPL-1.2`). The full text is in [`LICENSE`](LICENSE).
