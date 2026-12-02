<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/logo-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="assets/logo-light.svg">
    <img alt="ToleranceArena" src="assets/logo-light.svg" width="420">
  </picture>
</p>

<p align="center"><strong>A clearance verifier for moving mechanisms, with an AI analyst that hunts for the failing pose.<br>Every verdict rests on a measured number you can re-run.</strong></p>

<p align="center">
  Kiroween 2026 · Frankenstein category · Python 3.12 · EUPL-1.2
</p>

ToleranceArena asks one question about a moving mechanism: does a pin keep its required distance from an obstacle while manufacturing variation shifts the parts? A CAD kernel measures the gap at each pose you name. A second, independent formula computes the same gap. The tool reports a verdict only when the two numbers agree, and it prints what it checked and what it did not.

It has two core parts. **Lean verification** is the deterministic part: a kernel measurement, an independent formula and a verdict rule, with no model and no key. **The AI analyst** is the search part: a language model proposes which poses to measure, and the verifier measures every one of them. The model never decides a verdict, and the campaign outcome comes from stored verdicts.

Where it stands: the verifier, the supervised CAD worker, `arena doctor` and the analyst are built and tested, on one synthetic fixture. The analyst has run only against a scripted model and a faked HTTP wire, so no live run exists yet. The AI repair proposal with a paired before and after comparison, the local app with its viewer, and a hosted demo are planned and not built. Nothing here certifies a design.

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

A coarse sweep can miss the failure, and the tool says so. Four angles pass:

```console
$ arena sweep --angles-deg 0,30,60,90 --offsets-mm=-1.2
points_evaluated: 4
minimum_measured_distance_mm: 8.04831268601
campaign_conclusion: no_failure_found
scope: Sampled grid only: 4 points (4 angles x 1 offsets) ... This says nothing about angles or offsets between grid points ...
[exit 0]
```

Add 45 degrees and the sweep finds it:

```console
$ arena sweep --angles-deg 0,30,45,60,90 --offsets-mm=-1.2
points_evaluated: 5
violated: 1
minimum_measured_distance_mm: 0.8
campaign_conclusion: failure_found
[exit 1]
```

`no_failure_found` means the sampled points held and nothing more.

## Run it

You need Python 3.12 and [uv](https://docs.astral.sh/uv/).

```sh
uv sync --locked
.venv/bin/arena verify --angle-deg 45 --offset-mm 0
.venv/bin/arena verify --angle-deg 45 --offset-mm=-1.2 --json
.venv/bin/arena sweep --angles-deg 0,30,45,60,90 --offsets-mm=-1.2
.venv/bin/arena doctor
```

Write a negative value after an equals sign (`--offset-mm=-1.2`). In a comma list such as `--offsets-mm`, the same rule applies to the whole list.

Exit status: `0` for `satisfied` or `no_failure_found`, `1` for `violated` or `failure_found`, `2` for everything else (invalid input, a failed kernel query, `indeterminate`, `inconclusive`, an unexpected error).

## How a verdict is decided

Two numbers must agree before a pose counts as safe. The OCCT kernel measures the minimum distance between the two solids. An analytic formula that imports no CAD code computes the same distance. Let d_k be the kernel gap, d_o the formula gap, and c = 1.5 mm the requirement.

| Condition | Verdict |
|---|---|
| \|d_k − d_o\| ≤ 1e-5 mm, d_k > c + 1e-5 mm and the solids are `separated` | `satisfied` |
| \|d_k − d_o\| ≤ 1e-5 mm and d_k < c − 1e-5 mm | `violated` |
| the kernel query failed, the numbers disagree, d_k is not a finite number, d_k lies within 1e-5 mm of c, or d_k is above that band and the solids are not `separated` | `indeterminate` |

The tool never fills a missing kernel measurement with the formula. A disagreement between the two is a finding in its own right and shows up as a reason code.

## A kernel crash cannot produce a verdict

Each kernel query runs in a separate worker process under a 10 s deadline. A crash, a hang, a half-sent reply or an unparseable reply discards the worker and reports `indeterminate` with the reason code `kernel_query_failed` and a `worker_*` native error, exit 2. The next query starts a fresh worker. The supervisor strips provider credentials from the worker's environment, and text from the worker loses its control characters before the terminal shows it and never reaches a model.

`arena doctor` checks each capability this build advertises by doing it once: a kernel query, a failed-query report, a worker round trip, and a worker restart after `SIGKILL`. `--in-process` skips the worker for debugging.

## The AI analyst

The analyst is the second core part. A language model proposes poses to measure through three typed tools: describe the problem, evaluate up to eight scenarios, read stored evidence. The model proposes poses and writes a summary. Each measured number comes from the same verifier, and the campaign outcome comes from stored verdicts, not from the model's text, which is advisory and passes only a minimal screen. A budget caps tool calls, scenario evaluations, model requests and active time, and each model request has its own output-token cap. An analysis may cite only results whose kernel query completed.

The analyst uses the core Strands Agents SDK against Groq with one model, `qwen/qwen3.8-27b`, which Groq lists as a preview and may retire. Its dependencies sit in their own install group, so the verifier installs and runs without them:

```sh
uv sync --locked --group agents
bash scripts/check-agents.sh
# one real run: spends Groq quota (at most four model requests) and needs your own key
GROQ_API_KEY=... .venv/bin/python scripts/analyst_live_run.py --out runs/analyst-live.json
```

Status: built and tested against a scripted model and a faked HTTP wire. No live run has been recorded yet, so this README makes no claim about how often a model finds a failure, and none that it beats numerical search. The live-run command above writes a labelled record of one run next to a fixed grid-sweep baseline (`TOLERANCE_ARENA_REASONING_EFFORT` is optional).

## How it is checked

```sh
bash scripts/check-fast.sh       # ruff, format, mypy --strict, tests that issue no kernel query
bash scripts/check-geometry.sh   # the tests that run the real OCCT kernel, under a hard timeout
bash scripts/check-agents.sh     # the analyst layer; needs the agents group
.venv/bin/python scripts/mutation_check.py --workdir <empty scratch dir>
```

The three gates run 627, 161 and 313 tests, 1101 in all, and `check-agents.sh` fails if any collected test belongs to no gate. A git pre-push hook runs all three (`git config core.hooksPath .githooks`). The mutation harness removes one guard at a time and requires a test to fail for each. `docs/progress.md` records what each command printed, the latest mutation run and what is still open.

## Layout

- `src/tolerance_arena/`: `oracle.py` (formula), `fixture.py` (solids), `native.py` (kernel query), `worker.py` (supervised CAD process), `verify.py` (verdict rules and sweep), `doctor.py` (capability check), `kernel_types.py` (types shared without the kernel), `cli.py`, and `agents/` (the optional analyst).
- `.kiro/`: steering files and the `clearance-verifier` spec (requirements, design, tasks). `AGENTS.md` indexes them.
- `assets/`: logo and hackathon images, with the script that draws them.
- `docs/`: the specification this work follows, plus the progress log, the development log, `KIRO_USAGE.md` and `use-cases.md` (notes from a web search).

## What is built, and what is not

Built and measured: the fixture, the kernel measurement, the oracle, the supervised worker, the CLI and `arena doctor`. Built and tested offline only: the analyst.

Not built: motion search beyond a grid, replay of recorded failures, the AI repair proposal with its paired before and after comparison, a viewer, a hosted demo. The fixture is synthetic, one pair of cylinders. The tool checks one named pair at the poses you give it and nothing else.

## How Kiro was used

Kiro has run nothing on this repository yet. `docs/KIRO_USAGE.md` lists every Kiro activity as planned, and the `.kiro/` files are inputs prepared for it, not a record of Kiro sessions. The spec review, hooks, repair policy and the other Kiro-owned tasks are open in the issue tracker.

## License

European Union Public Licence, version 1.2 only (`EUPL-1.2`). The full text is in `LICENSE`.
