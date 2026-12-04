<p align="center"><b>Kiro Usage</b> → <a href="#how-kiro-is-used">overview</a> · <a href="docs/KIRO_USAGE.md#k14-evidence-issue-7-in-kiro-ide">Specs</a> · <a href="docs/KIRO_USAGE.md#k13-evidence-analyst-tuning-spec-correctness-review-and-evaluation-steering">Steering</a> · <a href="docs/KIRO_USAGE.md#k09-evidence-issue-39-in-kiro-cli">Hooks</a> · <a href="docs/KIRO_USAGE.md#k10-evidence-issue-41-in-kiro-cli">Agents</a> · <a href="docs/KIRO_USAGE.md#k16-evidence-issue-43-in-kiro-cli">Power</a> · <a href="docs/KIRO_USAGE.md">full log</a></p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/logo-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="assets/logo-light.svg">
    <img alt="ToleranceArena logo" src="assets/logo-light.svg" width="360">
  </picture>
</p>

<h1 align="center">ToleranceArena</h1>

<p align="center"><em>Four sampled angles pass. An AI adversary hunts for a fifth, and the CAD kernel measures a 0.8 mm gap where the requirement is 1.5 mm.</em></p>

<p align="center">The model proposes poses. The kernel measures every one of them and alone writes the verdict, so anyone can replay the failure and get the same gap.</p>

<p align="center">
  <a href="LICENSE"><img alt="License: EUPL-1.2" src="https://img.shields.io/badge/license-EUPL--1.2-blue?style=flat-square"></a>
  <a href="pyproject.toml"><img alt="Python 3.12" src="https://img.shields.io/badge/python-3.12-blue?style=flat-square&logo=python&logoColor=white"></a>
  <a href="https://kiroween.devpost.com/"><img alt="Kiroween 2026" src="https://img.shields.io/badge/Kiroween-2026-ff8a3d?style=flat-square"></a>
  <a href="https://vladimirrott.github.io/tolerance-arena/"><img alt="Docs site" src="https://img.shields.io/badge/docs-site-3ed0b4?style=flat-square"></a>
  <a href="https://github.com/vladimirrott/tolerance-arena/stargazers"><img alt="GitHub stars" src="https://img.shields.io/github/stars/vladimirrott/tolerance-arena?style=flat-square&logo=github"></a>
  <a href="https://github.com/vladimirrott/tolerance-arena/issues"><img alt="GitHub issues" src="https://img.shields.io/github/issues/vladimirrott/tolerance-arena?style=flat-square"></a>
</p>

<p align="center">
  <a href="#where-to-look-first">Where to look first</a> ·
  <a href="#how-kiro-is-used">Kiro</a> ·
  <a href="#install">Install</a> ·
  <a href="#quick-start">Quick start</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="#evidence">Evidence</a> ·
  <a href="#the-ai-analyst">AI analyst</a> ·
  <a href="#what-it-will-not-claim">Limits</a> ·
  <a href="#docs">Docs</a> ·
  <a href="ROADMAP.md">Roadmap</a> ·
  <a href="CONTRIBUTING.md">Contribute</a>
</p>

<!-- readme-media:start -->
<p align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="assets/media/hero.png">
    <img
      alt="Terminal and 3D viewer side by side. The terminal prints no_failure_found for a sweep over four angles, failure_found with a gap of 0.8 mm for a search, and replay: match for the stored bundle. The viewer moves to each pose and ends on the failing pose inside the clearance shell."
      src="assets/media/hero.gif"
      width="830">
  </picture>
</p>

<p align="center"><sub>Real runs, waiting cut. Left, a real shell. Right, the evidence viewer, drawn frame by frame from recorded kernel results. The sweep reads <code>no_failure_found</code>, the search finds a gap of 0.8 mm at 45 degrees and -1.2 mm, and the replay ends on <code>replay: match</code>. <a href="assets/media/hero.mp4">Sharper copy (MP4)</a>.</sub></p>

<details>
<summary>What the clip shows and how it was recorded</summary>

<sub>The recording skips the seconds each command takes. A real shell types <code>arena sweep --angles-deg 0,30,60,90 --offsets-mm=-1.2</code>, <code>arena search --spec mechanism.yaml --budget 12 --seed 42 --output bundle</code> and <code>arena replay bundle</code>, and <code>grep</code> keeps the result lines on screen. The sweep reads <code>no_failure_found</code>, and the viewer shows the four sampled poses. The search prints <code>failure_found</code> at 45 degrees and -1.2 mm with a gap of 0.8 mm, and the viewer moves the pin into the clearance shell, which turns to the violation colour. The replay re-measures the stored scenario in a fresh process, with no model code and no key, and ends on <code>replay: match</code> for the scenario ID <code>scenario-bddcb450a86a87761837efc7837bc40304a3d6944919096373918f7ba478e396</code>. The terminal is a real shell recorded with vhs. The viewer is the public demo page, drawn frame by frame from the recorded kernel results and aligned to the moment each result prints, so it replays recorded data and measures nothing while the clip plays. Recorded by <a href="scripts/readme-media/hero.record.sh">scripts/readme-media/hero.record.sh</a> from <a href="scripts/readme-media/hero.timeline.json">hero.timeline.json</a>, built by <code>bash scripts/readme-media/build.sh --only hero</code> (<a href="docs/readme-media.md">docs/readme-media.md</a>).</sub>

</details>

<!-- readme-media:end -->

<!-- readme-summary:start -->
ToleranceArena finds the pose where a moving mechanism breaks its clearance. An AI adversary, a language model behind a typed tool gateway with a fixed budget, proposes the poses to measure. A CAD kernel measures each one and only the kernel's number decides the verdict, so every verdict replays offline without a model or a key. On the fixture, four sampled angles pass and a fifth finds a 0.8 mm gap where the requirement is 1.5 mm. On needle boxes the analyst's hit rate is above the best no-model baseline of the evaluation reports and above a batch Bayesian optimiser, and ties a sequential one that sees more than it does, and, when the prompt leaves the poses to the model, the analyst finds most of its hits after a first batch of 8 poses that it picks before it sees a result; on ordinary positive boxes it is comparable to a plain grid and below Bayesian optimisation, and the [adversarial mechanism page](docs/adversarial-mechanism.md) states every claim with its limits. Try the [live demo](https://vladimirrott.github.io/tolerance-arena/demo/), which replays recorded kernel output, or read what the [evaluation](docs/analyst-evaluation.md) does and does not show about the adversary.
<!-- readme-summary:end -->

## Where to look first

| Time | Open | What you get |
|---|---|---|
| 30 seconds | The clip above, then the [live demo](https://vladimirrott.github.io/tolerance-arena/demo/) | A sweep passes, a search finds the 0.8 mm gap and a replay matches. The demo needs no install and replays recorded kernel output. |
| 2 minutes | [How Kiro is used](#how-kiro-is-used) and the [usage log](docs/KIRO_USAGE.md) | 52 evidence rows: what Kiro ran in the IDE and the CLI, and the rows that stay `blocked` or `planned`. |
| 5 minutes | [Install](#install) and the [quick start](#quick-start) | One command and no API key. `arena serve` opens the workbench in your browser, where one pose at 45 degrees and -1.2 mm reads `Violation found` with a gap of 0.8 mm. `arena sweep` prints the same from a terminal. |
| 10 minutes | The [adversarial mechanism](docs/adversarial-mechanism.md) and [what it will not claim](#what-it-will-not-claim) | How the AI adversary is bounded and tested, what the numbers show and where they stop. |

## How Kiro is used

For the Frankenstein category, ToleranceArena stitches a CAD kernel, a language-model analyst and a 3D viewer into a clearance investigation tool. Kiro wrote most of the later work across the IDE and CLI, and the usage log marks each file it did not write.

- **Specs:** 16 specs each contain requirements, design and tasks; Kiro IDE reviewed properties and built features against them ([K14](docs/KIRO_USAGE.md#k14-evidence-issue-7-in-kiro-ide)).
- **Steering:** 10 steering files guide project work; Kiro IDE added evaluation guidance and CLI added testing and writing guidance ([K13](docs/KIRO_USAGE.md#k13-evidence-analyst-tuning-spec-correctness-review-and-evaluation-steering), [K12](docs/KIRO_USAGE.md#k12-evidence-issue-42-in-kiro-cli)).
- **Hooks:** Of 5 hooks, `Stop` refuses to end a turn on a red gate ([K09](docs/KIRO_USAGE.md#k09-evidence-issue-39-in-kiro-cli)), `PreToolUse` denies writes outside the repository ([K11](docs/KIRO_USAGE.md#k11-evidence-issue-40-in-kiro-cli)), and file-event hooks remain `blocked` because Kiro could not show their output ([K05](docs/KIRO_USAGE.md#k05-evidence-hook-files-no-visible-live-firing-in-a-fresh-session)).
- **Custom agents:** 2 custom agents support analysis and review; Kiro ran the analyst against the verifier MCP server ([K10](docs/KIRO_USAGE.md#k10-evidence-issue-41-in-kiro-cli), [K20](docs/KIRO_USAGE.md#k20-evidence-reviewer-agent-and-verifier-mcp-server)).
- **Power and skill:** Kiro CLI installed 1 Power and activated its 1 skill to guide verification ([K16](docs/KIRO_USAGE.md#k16-evidence-issue-43-in-kiro-cli)).
- **IDE and CLI:** Kiro IDE 1.5.49 built the viewer and design work ([K34](docs/KIRO_USAGE.md#k34-evidence-issue-49-in-kiro-ide), [K41](docs/KIRO_USAGE.md#k41-evidence-issue-11-in-kiro-ide)); Kiro CLI 3.8.1 built backend features ([K10](docs/KIRO_USAGE.md#k10-evidence-issue-41-in-kiro-cli)).

The [usage log](docs/KIRO_USAGE.md) records 52 rows: 43 `passed`, 6 `executed`, 1 `blocked` and 2 `planned`, including 31 CLI rows, 19 IDE rows and 2 IDE and CLI rows.

The first verifier, supervised worker, `arena doctor` and offline analyst predate the Kiro sessions and were written by Claude Code.

<!-- readme-media:start -->
<details>
<summary>More recordings of real runs</summary>

<p align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="assets/media/real-cad.png">
    <img
      alt="Terminal recording on a STEP sample. arena assembly validate loads a sidecar and prints that nothing was measured. arena assembly search finds three poses below the 1.5 mm requirement. arena assembly replay of the stored bundle prints replay: match with the same gap of 1.3640300979238842 mm."
      src="assets/media/real-cad.gif"
      width="830">
  </picture>
</p>

<p align="center"><sub>Terminal recording of real runs on the STEP sample <code>latch-hook</code>, waiting cut: the recording skips the seconds each command takes (the search measured 100 poses with the OCCT kernel in about 30 s). <code>arena assembly validate latch-hook.assembly.yaml</code> loads the sidecar and its STEP file and measures nothing. <code>arena assembly search --sidecar latch-hook.assembly.yaml --output bundle</code> finds three poses below the 1.5 mm requirement, the lowest at 26.34 degrees and 0.536 mm with a gap of 1.364 mm. <code>arena assembly replay bundle</code> measures that stored pose again in a fresh process and ends on <code>replay: match</code>. The assembly commands print no result ID, so the clip is identified by the digest of the sidecar that <code>validate</code> and <code>search</code> print: <code>ecfba2808771f3d638e7fde19cf8340f240f6f9feaf88d1f26d39567eeadd77e</code>. Recorded by <a href="scripts/readme-media/real-cad.tape">scripts/readme-media/real-cad.tape</a>, built by <code>bash scripts/readme-media/build.sh</code> (<a href="docs/readme-media.md">docs/readme-media.md</a>).</sub></p>


<p align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="assets/media/viewer-pose.png">
    <img
      alt="The evidence viewer. A slider moves the arm angle from 0 to 45 degrees at an offset of -1.2 mm, and the gap readout falls to 0.7999999999999959 mm against the 1.5 mm requirement. The 3D view then moves the two pieces from the sample pose to that pose. The findings panel reads violated and the replay panel reads Replay: match."
      src="assets/media/viewer-pose.gif"
      width="830">
  </picture>
</p>

<p align="center"><sub>Recording of the real evidence viewer (<code>web/dist</code>, served by <code>arena serve</code> on a loopback port), driven by a Playwright script. The clip predates the workbench, and that view is now the Stored poses tab. The page load and the first start of the CAD kernel are cut (page load cut, kernel start cut); everything else runs in real time, and the mouse pointer is not part of the recording. The live scrubber moves from 0 to 45 degrees at an offset of -1.2 mm. It keeps one query to the OCCT kernel in flight and shows the gap of the last pose measured, so the readout follows the slider with a delay and ends at 0.7999999999999959 mm against the 1.5 mm requirement. <code>Run verification</code> at that pose moves the two pieces of the 3D view from the committed sample pose, and <code>Replay run</code> prints <code>Replay: match</code> for the result ID <code>3574ba9393f6b03cdc3be186cac5b45a2992b853414be43c140398e239c898d7</code>. Recorded by <a href="scripts/readme-media/viewer-pose.record.sh">scripts/readme-media/viewer-pose.record.sh</a> and <a href="scripts/readme-media/clips.cjs">scripts/readme-media/clips.cjs</a>, built by <code>bash scripts/readme-media/build.sh</code>.</sub></p>

<p align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="assets/media/gap-map.png">
    <img
      alt="The gap map of the whole measured box: a seven by seven grid over angle and offset, mostly a bright neutral colour except one row where two cells turn the violation colour. A click on the marked failing cell jumps the live scrubber, which moves to 45 degrees and -1.2 mm and reads a gap of 0.7999999999999959 mm, below the 1.5 mm requirement, with the verdict violated."
      src="assets/media/gap-map.gif"
      width="830">
  </picture>
</p>

<p align="center"><sub>Recording of the real evidence viewer (<code>web/dist</code>, served by <code>arena serve</code> on a loopback port), driven by a Playwright script. The clip predates the workbench, and that view is now the Stored poses tab. The page load and the first start of the CAD kernel are cut (page load cut, kernel start cut); everything else runs in real time, and the mouse pointer is not part of the recording. The map is the lattice <code>arena export-lattice</code> wrote to <code>web/public/data/lattice/lattice.json</code>, a seven by seven grid over the declared angle and offset box; its colour comes from each cell's own stored gap, never from a formula in the viewer. A click on the cell marked <code>Cell at 45 deg, -1.2 mm</code>, the first stored violation, jumps the live scrubber to that pose: it queries the OCCT kernel once and ends on a gap of 0.7999999999999959 mm against the 1.5 mm requirement, verdict <code>violated</code>, result ID <code>3574ba9393f6b03cdc3be186cac5b45a2992b853414be43c140398e239c898d7</code>. Recorded by <a href="scripts/readme-media/gap-map.record.sh">scripts/readme-media/gap-map.record.sh</a> and <a href="scripts/readme-media/clips.cjs">scripts/readme-media/clips.cjs</a>, built by <code>bash scripts/readme-media/build.sh</code>.</sub></p>

<p align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="assets/media/analyst.png">
    <img
      alt="The coverage map of one recorded analyst run, drawn over the angle by offset box with the region where the gap is below 1.5 mm. Fourteen numbered points appear in the order the run requested them. Point 8, at 45 degrees and -1.2 mm, is the only violation, with a gap of 0.80 mm."
      src="assets/media/analyst.gif"
      width="830">
  </picture>
</p>

<p align="center"><sub>Playback of a recorded run, with no model call: the committed coverage map (<code>assets/coverage-2026-12-02-none-failure-found-14-poses-dark.svg</code>, drawn by <code>scripts/make_coverage_plot.py</code>) of the analyst run of 2026-12-02 (qwen/qwen3.8-27b on Groq), driven by a Playwright script. The page load is cut (page load cut). The script shows the 14 measured points in the order the run requested them and reads each row from the committed record. Nothing is measured while the clip plays: no model and no CAD query run. It ends on the one violation, the result ID <code>res-7e78f36ae53fc1d7</code> at 45 degrees and -1.2 mm with a gap of 0.80 mm. It is one recorded run and claims no rate and no comparison with numerical search. Recorded by <a href="scripts/readme-media/analyst.record.sh">scripts/readme-media/analyst.record.sh</a> and <a href="scripts/readme-media/clips.cjs">scripts/readme-media/clips.cjs</a>.</sub></p>

<p align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="assets/media/prose-fixture.png">
    <img
      alt="A recorded prose-to-fixture run. A description of a pin on an arm and a post is shown. Eight quantities the model read from it appear one by one, each with the phrase it quoted, and six of them with the value measured on the built fixture. The clip ends on status completed, the confirmation hash 2ed4f3c8fb0d and clearance verification not run."
      src="assets/media/prose-fixture.gif"
      width="830">
  </picture>
</p>

<p align="center"><sub>Playback of a recorded run, with no model call: the record <code>assets/recorded/fixture-2026-12-03-live-completed.json</code>, written on 2026-12-03 by <code>scripts/fixture_live_run.py --description runs/description.txt --out runs/fixture-live.json</code> (qwen/qwen3.8-27b on Groq, one request), driven by a Playwright script. The page load is cut (page load cut). The script shows the description, then each quantity the model read from it with the phrase it quoted and, where the run has one, the value measured on the fixture built from it. Nothing is measured while the clip plays: no model and no CAD query run. It ends on <code>confirmation_sha256: 2ed4f3c8fb0d</code> and <code>clearance verification: not run</code>: the run built the fixture and measured its dimensions, and verified no clearance. It is one description and claims no accuracy on other descriptions. Recorded by <a href="scripts/readme-media/prose-fixture.record.sh">scripts/readme-media/prose-fixture.record.sh</a> and <a href="scripts/readme-media/clips.cjs">scripts/readme-media/clips.cjs</a>.</sub></p>

</details>
<!-- readme-media:end -->

## Install

```sh
# Linux x86_64, no API key. install.sh asks before it fetches uv and Python 3.12.
curl -fsSLO https://raw.githubusercontent.com/vladimirrott/tolerance-arena/v0.1.0/install.sh && sh install.sh
arena sweep --angles-deg 0,30,45,60,90 --offsets-mm=-1.2   # failure_found: a 0.8 mm gap at 45 degrees
uvx --from git+https://github.com/vladimirrott/tolerance-arena@v0.1.0 arena doctor   # or try it without installing
# Other routes, requirements and fixes: docs/install.md
```

Every route, the requirements and the fixes for the failures seen in clean containers are in [docs/install.md](docs/install.md).

To work from a clone, which the viewer, the scripts and the tests need:

```sh
git clone https://github.com/vladimirrott/tolerance-arena.git && cd tolerance-arena
uv sync --locked --group agents   # the verifier, the test tools and the analyst runtime
```

Plain `uv sync --locked` installs the verifier and the test tools without the analyst runtime. In a clone, write `.venv/bin/arena` where this README says `arena`.

Prerequisites: [uv](https://docs.astral.sh/uv/) and Python 3.12. The viewer also needs Node.js and npm. Installing the locked dependencies, and `npm ci` for the viewer, need a network. The analyst commands need a Groq key and a network. Everything else here runs offline.

## Quick start

The browser workbench is the main way to run an analysis. The terminal repeats the same steps further down. Both call the real CAD kernel on your machine, run offline and need no key, except `npm ci` in the first step. Each kernel run starts a CAD worker, so the first answer takes a few seconds.

The fixture `rotating_pin_v1` has a pin that orbits the origin at radius 40 mm while its arm turns from 0 to 90 degrees. A fixed obstacle stands at radius 46 mm and 45 degrees. Both are cylinders of radius 2 mm. Tolerance can shift the obstacle 1.2 mm along its radius (the offset). The requirement is a surface gap of at least 1.5 mm. A pose is an arm angle plus an offset. At the nominal position the gap is 2.0 mm at 45 degrees, and with the obstacle shifted 1.2 mm toward the origin it drops to 0.8 mm.

### In the browser

The built viewer is not in any installed package, so this needs a clone and Node.js ([docs/install.md](docs/install.md#the-web-viewer)):

```sh
(cd web && npm ci --ignore-scripts && npm run build)
.venv/bin/arena serve        # http://127.0.0.1:8765, bound to loopback only
```

Open `http://127.0.0.1:8765`. The Analyze tab holds one form and the evidence of every run.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/media/ui-analyze-landing-1440-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/media/ui-analyze-landing-1440-light.png">
    <img alt="The Analyze tab of the workbench: six mechanism cards, the declared box of the rotating pin with its requirement of a 1.5 mm gap, its checked pair, joint and deviation range, and the analysis choice below." src="assets/media/ui-analyze-landing-1440-light.png" width="830">
  </picture>
</p>

<p align="center"><sub>The Analyze tab on a fresh server. A <a href="assets/media/ui-analyze-verdict-1440-light.png">full run</a> adds the verdict, the 3D view, the findings, the export links and the list of past runs.</sub></p>

1. **Choose a mechanism.** Six cards: the built-in rotating pin, the families `hinged-flap-post`, `sliding-block-post` and `lever-stop`, and the STEP samples `drawer-carriage` and `latch-hook`. The declared box under the cards shows the checked pair, the requirement, the joint and the deviation range as the engine declares them. It has no editable field.
2. **Run one analysis.** Measure one pose, sweep a grid of at most 40 poses (not offered for the rotating pin), or search with a budget from 1 to 500 and a seed. The page shows live progress and a Cancel button. A cancelled run keeps what it measured and says it has no verdict, unless it already found a violation.
3. **Read the verdict and its scope.** The header quotes the scope sentence of the API, so `no_failure_found` never reads as more than the poses that were checked. A sweep adds a gap map with one cell per pose. Every run shows a 3D view, the findings, a replay that measures the stored pose again, the stored files to export and the list of earlier runs.

On the rotating pin, one pose at 45 degrees and 0 mm reads clear with a gap of 2 mm, and one pose at 45 degrees and -1.2 mm reads `Violation found` with a gap of 0.8 mm against the requirement of 1.5 mm. The terminal steps below repeat both runs.

The Guide switch in the header turns the explanations off and on, and a label on each step says whether the same input gives the same result again. The AI adversary tab shows recorded results, the needle case first and the limits one click away. It calls no model, and its live control is disabled. The Stored poses tab loads a pose exported with `arena assembly export-meshes`, which writes into `web/public/data/NAME` and needs a rebuild ([docs/assembly-viewer.md](docs/assembly-viewer.md)).

The browser runs the six mechanisms above. A STEP file of your own goes through `arena assembly` with `--sidecar` ([Bring your own STEP](#bring-your-own-step)).

`scripts/check-ui.sh` drives fifteen user stories in a real browser against a real `arena serve` with the real kernel, and no model call ([docs/user-stories.md](docs/user-stories.md)). It reads Playwright from the global npm folder, because Playwright is not a repository dependency.

### The same steps from the terminal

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

(Output trimmed to the decisive lines. Each run also prints the tolerances, the relation, the checked pair and a scope line.) `native_gap_mm` is the kernel's number and `reference_gap_mm` is the formula's.

A coarse sweep misses the failure, and the sweep says so:

```console
$ arena sweep --angles-deg 0,30,60,90 --offsets-mm=-1.2
points_evaluated: 4
minimum_measured_distance_mm: 8.04831268601
campaign_conclusion: no_failure_found
scope: Sampled grid only: 4 points (4 angles x 1 offsets), ... This says nothing about angles or offsets between grid points, ...
[exit 0]

$ arena sweep --angles-deg 0,30,45,60,90 --offsets-mm=-1.2
points_evaluated: 5
violated: 1
minimum_measured_distance_mm: 0.8
campaign_conclusion: failure_found
[exit 1]
```

(Trimmed, with `...` where the scope line continues.) `no_failure_found` means the sampled points held and nothing more.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/gap-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="assets/gap-light.svg">
    <img alt="Gap against arm angle. Four grid angles all stay above 8 mm, while the gap falls to 0.8 mm at 45 degrees, below the 1.5 mm requirement." src="assets/gap-light.svg" width="760">
  </picture>
</p>

<p align="center"><sub>The gap between pin and obstacle as the arm turns, from the closed-form formula (<code>scripts/make_gap_plot.py</code>). In one 925-query survey on the kernel (<code>scripts/kernel_error_survey.py</code>) the largest difference from the formula was 1.421e-14 mm.</sub></p>

Search for the failure, replay it, report it and reduce it:

```sh
arena fixture rotating-pin --output .      # writes mechanism.yaml and scenario.json
arena search --spec mechanism.yaml --budget 12 --seed 42 --output bundle
arena replay bundle                        # a fresh process re-measures the stored scenario
arena report bundle --format html --output report.html
arena reduce bundle                        # smallest failing offset on a 0.1 mm grid
```

`arena search` takes `--strategy seeded`, `sobol` or `differential-evolution` (the default is the strategy in the specification, here differential evolution). With seed 42 and 12 credits all three found the 0.8 mm pose at 45 degrees and -1.2 mm. `arena replay` ends on `replay: match`. `arena reduce` measured 7 steps and stopped at -0.6 mm, where the gap is 1.4 mm and the verdict is `violated`, because the next step, -0.5 mm, reads 1.5 mm and `indeterminate`. Reduction writes into the bundle, so a later `replay` or `report` shows the reduced scenario.

Three mechanism families and STEP assemblies use the same pipeline under `arena assembly`:

```sh
arena assembly verify --family hinged-flap-post --planted --q 45 --delta-mm=-1.2   # 0.906 mm, violated
arena assembly sweep --family hinged-flap-post --planted --four-point              # 12 points, no_failure_found
arena assembly search --family hinged-flap-post --planted --budget 24 --seed 42 --output abundle
arena assembly replay abundle
```

The families are `hinged-flap-post`, `sliding-block-post` and `lever-stop`. With `--sidecar FILE` in place of `--family` the same commands load a STEP assembly from a sidecar YAML file. A sample sits in `fixtures/assembly/`, and `arena assembly validate` and `arena assembly inspect` check a sidecar and a STEP file before any measurement. Clone only, because the sample is not in the installed package.

`arena doctor` checks each capability this build advertises by doing it once: a kernel query, a failed-query report, a worker round trip, and a worker restart after `SIGKILL`. `--in-process` on `verify`, `sweep` and `search` skips the worker for debugging, and `--json` prints one JSON document.

<details>
<summary><b>All the commands</b></summary>

Run `arena COMMAND --help` for flags.

| Command | What it does |
|---|---|
| `verify`, `sweep`, `yield` | One pose, a finite grid, and a sampled yield estimate beside the worst case |
| `doctor` | Environment and capability check |
| `fixture`, `validate-spec` | Write the built-in mechanism specification, validate one and print its hashes |
| `search`, `replay`, `reduce`, `report` | Bounded search with a credit ledger, offline replay, counterexample reduction, one-page report |
| `export-meshes`, `export-lattice` | One glTF per piece of a pose, and a measured angle-by-offset grid as JSON |
| `assembly validate`, `inspect`, `verify`, `sweep`, `search`, `replay`, `report`, `export-meshes` | The same steps for a family or a STEP assembly |
| `serve` | Local API and evidence viewer on 127.0.0.1 |
| `omissions`, `repair-replay` | Render or replay a stored omission report or repair comparison, with no model |
| `fixture-from-prose`, `verify-fixture` | Build the fixture from a text description (calls a model), then verify it after a confirmation hash |
| `fixture-from-sketch` | Read one dimensioned sketch (PNG or JPEG) into text with one vision request, then use the prose path unchanged (calls a model); see [docs/sketch-input.md](docs/sketch-input.md) |

Write a negative value after an equals sign (`--offset-mm=-1.2`). In a comma list such as `--offsets-mm`, the same rule applies to the whole list.

Exit status: `0` for `satisfied` or `no_failure_found`, `1` for `violated` or `failure_found` (a matched replay of a violated scenario also exits 1), `2` for everything else (invalid input, a failed kernel query, `indeterminate`, `inconclusive`, an unexpected error), `130` after an interrupt.

</details>

## How it works

```mermaid
flowchart LR
    S["Searchers<br/>grid sweep<br/>seeded, Sobol and differential-evolution search<br/>AI analyst"] -- "poses to try" --> V
    V{{"Referee: the verifier<br/>OCCT kernel + second number"}} -- "measured gap and verdict" --> L[("Credit ledger and evidence bundle")]
    L -- "campaign outcome" --> O["failure found / no failure found"]
    L -- "replay without a model" --> R["Fresh process"]
    L -. "reduce, report, viewer" .-> F["Smallest failing offset, one-page report, 3D view"]
```

ToleranceArena has two core parts.

- **Lean verification** is the deterministic part: a kernel measurement, a second number and a verdict rule, with no model and no key.
- **The AI analyst** is the search part: a language model proposes which poses to measure, and the verifier measures every one of them. The model never decides a verdict, and the campaign outcome comes from stored verdicts.

The adversary is a search for the worst case. No model fights another model. The requirement is a gap of at least 1.5 mm, and a searcher looks for a pose (the arm angle) and a placement offset, both inside the declared bounds, where the measured gap drops below that. Three searchers share one referee: the grid sweep, the seeded searches (seeded random, Sobol and differential evolution, each with a credit budget that counts every evaluation) and the AI analyst.

The fixture has two parameters and a known answer, 0.8 mm at 45 degrees and -1.2 mm, so a plain seeded search finds the same failure and this README claims no advantage for the model. Three model roles aim at what a search cannot do: proposing contributors the declared problem leaves out, reading a mechanism from prose and proposing a repair. They are built, and none has a live result that supports a claim (see [the analyst](#the-ai-analyst)).

| Piece | Command or path | State |
|---|---|---|
| Kernel measurement, second number, verdict rule | `arena verify` | built, measured |
| Supervised CAD worker, capability check | `arena doctor` | built, measured |
| Grid sweep that states what it sampled | `arena sweep` | built, measured |
| Sampled yield estimate beside the worst case | `arena yield` | built, measured |
| Bounded search (seeded, Sobol, differential evolution), credit ledger, evidence bundle | `arena search` | built, measured |
| Stored counterexample that replays offline | `arena replay` | built, measured |
| Counterexample reduction, one-page report, mesh and lattice export | `arena reduce`, `report`, `export-meshes`, `export-lattice` | built, measured |
| Three mechanism families with closed-form references | `arena assembly ... --family` | built, measured |
| STEP assemblies from a sidecar file, two STEP sample mechanisms | `arena assembly ... --sidecar`, `assets/step-samples/` | built, measured |
| Local API and evidence viewer | `arena serve`, `web/` | built, API run over real HTTP |
| AI failure analyst ([Strands Agents SDK](https://strandsagents.com/docs/) on [Groq](https://console.groq.com/docs)) | `scripts/analyst_live_run.py` | built, tested offline, 160 registered live runs, no claim of an advantage over a grid |
| Omission analyst | `arena omissions` (renders and replays a stored report) | built, tested offline, three live planted-case runs |
| Prose to fixture | `arena fixture-from-prose`, `arena verify-fixture` | built, tested offline, one live request recorded |
| Sketch to fixture | `arena fixture-from-sketch`, then `arena verify-fixture` | built, tested offline; the live gate read 5 of 5 clean sketches and 2 defective ones ended in a question ([record](docs/sketch-live-gate/README.md)); no end-to-end live run of the shipped command is recorded |
| AI repair proposal with a frozen paired comparison | `arena repair-replay` | built, tested offline, three live planted-case runs, the first one poor |
| Planted-case benchmark of the omission and repair roles | `scripts/planted_benchmark.py` | built, offline run committed, three live runs recorded |
| Hosted demo (a replay of recorded output) | GitHub Pages | built |
| Sketch image input | none | not built |

"Measured" means the geometry gate runs it against the real OCCT kernel. "Tested offline" means the tests drive the code with a scripted model or a faked HTTP wire. No committed example bundle exists for `omissions` or `repair-replay`, so a reader cannot run them without a model run.

## Bring your own STEP

[`docs/bring-your-own-step.md`](docs/bring-your-own-step.md) walks from a STEP file to a verified, searched and replayed result with the real `arena assembly` commands. It runs on the two samples in `assets/step-samples/`, and a test repeats every run and compares the printed lines and numbers with the page. The tool handles one joint, one scalar deviation and one checked pair of solids per sidecar. It reads solids only, does not apply the placement of a nested sub-assembly, and knows no datums or form tolerances. The result is not a certification. The samples were written by the build123d kernel, and no vendor-exported file was tested.

## Evidence

**Two numbers must agree.** The [Open CASCADE](https://occt3d.com/open-cascade-technology/index.html) (OCCT) kernel measures the minimum distance between the two solids, through [build123d](https://build123d.readthedocs.io/) and OCP. A second number comes from a different route. Let d_k be the kernel gap, d_o the second number, and c = 1.5 mm the requirement.

| Condition | Verdict |
|---|---|
| \|d_k − d_o\| ≤ 1e-5 mm, d_k > c + 1e-5 mm and the solids are `separated` | `satisfied` |
| \|d_k − d_o\| ≤ 1e-5 mm and d_k < c − 1e-5 mm | `violated` |
| the kernel query failed, the numbers disagree, d_k is not a finite number, d_k lies within 1e-5 mm of c, or d_k is above that band and the solids are not `separated` | `indeterminate` |

The tool never fills a missing kernel measurement with the second number. A disagreement is a finding in its own right and shows up as a reason code.

**What the second number is.** For `rotating_pin_v1` and the three families it is a closed-form formula that imports no CAD code (`reference_source: analytic`). For a STEP assembly it is a second kernel measurement of the same pose (`reference_source: remeasure`), which checks that the kernel repeats itself and adds no independent geometry. The two STEP sample mechanisms carry a sampled reference gap that the tests compare with the kernel ([docs/assembly-step-samples.md](docs/assembly-step-samples.md)).

**A kernel crash cannot produce a verdict.** Each kernel query runs in a separate worker process under a 10 s deadline. A crash, a hang, a half-sent reply or an unparseable reply discards the worker and reports `indeterminate` with the reason code `kernel_query_failed` and a `worker_*` native error, exit 2. The next query starts a fresh worker. The supervisor strips provider credentials from the worker's environment, and text from the worker loses its control characters before the terminal shows it and never reaches a model.

**A counterexample replays.** A search that finds a violation writes a bundle: specification, design, scenario, result, ledger, a counterexample record and a manifest that binds them by hash and ID. `arena replay` re-measures it in a fresh process and compares verdict and distance within 1e-5 mm.

**Every verdict names its scope.** Each run prints what it checked and what it did not.

**The checks.** Three Python gates split the tests that pytest collects, and a fourth gate covers the viewer:

```sh
bash scripts/check-fast.sh       # ruff, format, mypy --strict, then at least 5015 tests that issue no kernel query
bash scripts/check-geometry.sh   # at least 385 tests that run the real OCCT kernel, under a hard timeout
bash scripts/check-agents.sh     # at least 663 tests of the analyst layer; needs the agents group
bash scripts/check-web.sh        # typecheck, build and the Vitest tests of the viewer in web/; needs Node.js
```

Each Python gate fails below a floor read from its `MIN_TESTS=` line, `check-agents.sh` fails if a collected test belongs to no gate, and the web gate fails when Vitest selects no test. A git pre-push hook runs the three Python gates (`git config core.hooksPath .githooks`). The repository has no CI workflow.

The mutation harness (`scripts/mutation_check.py`) removes one guard at a time and requires a test to fail for each. It defines 2215 mutants. [docs/progress.md](docs/progress.md) records a full run of 2026-12-01 over the first 273 mutants (272 killed, 0 survived, 1 capped) and the batches that followed, and it states that no full run has been repeated since. Run it with `.venv/bin/python scripts/mutation_check.py --workdir <empty scratch dir>`, or with `--only REGEX` for a subset.

`docs/progress.md` also records what each command printed, with dates and the machine. Every measurement here comes from Linux x86-64. The 1e-5 mm tolerance was not re-checked on another kernel build or CPU, and small numbers such as the 1.4e-14 mm above differ from machine to machine.

## The AI analyst

Four roles use the core Strands Agents SDK against Groq with one model, `qwen/qwen3.8-27b`, which Groq lists as a preview model and may retire. The dependencies sit in their own install group, so the verifier installs and runs without them.

- **Failure analyst.** It reads the declared problem in its first message, proposes poses through two typed tools (`evaluate_scenarios`, up to eight scenarios a call, and `read_evidence`) and ends with a structured `FailureAnalysis`. Each measured number comes from the verifier, and the campaign outcome comes from stored verdicts. The analysis text is advisory and passes only a minimal phrase screen. A budget caps evaluation credits at 500, model requests at 4, tool dispatches at 8, active time at 120 s and agent invocations at 1, and each model request has a 2000-token output cap.
- **Omission analyst.** It proposes contributors the declared problem leaves out, such as a coating on the cylinders. The verifier measures the worst gap with each contributor at its adverse bound, and `arena omissions` renders or replays the stored report. A contributor is an assumption and is labelled as one.
- **Prose to fixture.** It extracts the six fixture dimensions from a text description with an exact quote for each, the verifier measures real solids and prints an echo with a confirmation hash, and `arena verify-fixture` runs only after that hash matches.
- **Repair proposer.** It proposes one nominal obstacle radius between 46.0 and 47.0 mm. A controller, not the model, creates the candidate, runs a frozen 90-case paired plan on both designs and seals a comparison bundle that `arena repair-replay` re-measures offline.

```sh
uv sync --locked --group agents
bash scripts/check-agents.sh
# one real run: spends Groq quota (at most four model requests) and needs your own key
GROQ_API_KEY=... .venv/bin/python scripts/analyst_live_run.py --out runs/analyst-live.json
```

`TOLERANCE_ARENA_REASONING_EFFORT` is optional (`none`, `default`, `low`, `medium` or `high`). The run writes a labelled record next to a fixed 21-point grid-sweep baseline.

**What the runs have shown.** The registered evaluation ([report](docs/analyst-evaluation.md), [protocol](docs/analyst-evaluation-protocol.md), [rungs](docs/analyst-evaluation-rungs.md)) fixed its cells before any run. Rungs v0 to v3 ran 12 cells of 10 runs on 2026-12-03. Eleven cells read 0 of 10 scored runs measured a violated pose and one read 1 of 10, because the provider dropped the minus sign of negative tool arguments (issue 58). Rung v4 sits on the fix and on a three-call sampling procedure in the prompt, and its 160 runs finished on 2026-12-03 (`assets/evaluation/v4/`):

- Full box: 19 of 19 scored runs measured a violated pose. The 24-pose grid baseline misses the 0.8 mm pose, the scripted three-round procedure finds it, and 31 percent of random seeds find it.
- Off-lattice box: 18 of 18.
- 20 sampled positive boxes, 3 runs each: 47 of 52 (Wilson 95 percent [0.794, 0.958]). The grid baseline hit all 20 boxes, so the claim rule prints "comparable to or lower than the no-model baseline". This README claims no advantage over numerical search.
- 20 negative boxes: no false alarm in 53 scored runs.
- 18 of 160 runs were not scored. The provider refused 14 tool calls as `tool_use_failed` (the model named a tool that does not exist in 7, left out `scenarios` in 6 and gave `ids` as a string in 1), 3 runs stopped at the token limit and 1 timed out. 3 runs ended as `unsupported_claim`.
- Rung v4 bundles three changes, so no run says which one helped.

**Rungs v5 to v7.** The [mechanism page](docs/adversarial-mechanism.md) holds the loop, the tests and every number in this paragraph. The three rungs recorded 800, 900 and 400 runs of one model on two families of box. On 20 positive boxes the analyst hit 83 of 96 scored runs with the scripted procedure in its prompt (arm S) and 82 of 97 without it (arm U). The grid baseline hit 18 of 20 of those boxes, so the report reads comparable to or lower. On 20 needle boxes, built so that a corner-and-midpoint pattern can miss them, the analyst hit 86 of 97 (arm S) and 77 of 97 (arm U), and the best baseline is 0.400. The report prints for them: "On the n1 needle boxes arm U hit 77 of 97 scored runs and arm S hit 86 of 97. Arm U is at least as high as arm S minus 10 percentage points: the model plans without the script on these boxes." A sequential Bayesian optimiser reaches 0.834 per attempt on the same boxes with no model, and the analyst does not exceed it. Withholding the results from the analyst cuts its needle hits to 37 of 192, so the reading of results is what adds hits. No arm raised a false alarm on the near-miss boxes. Rung v7 tested a hybrid: one model call of up to 8 poses, then a bounded Nelder-Mead search spends the rest of 24 poses with no further model request. On the needle boxes it hit 186 of 199 scored runs (Wilson 95% [0.891, 0.961]), above arm U of rung v6 (139 of 196) and above the sequential Bayesian optimiser (0.834). On the E1 positive boxes it hit 87 of 100 and stays below that optimiser (0.967). The 400 runs cost about 1.58 USD and make one campaign on one model, and a simulation on stored records, written after the results of rung v5, predicted both outcomes.

The other roles have live records too. The prose-to-fixture path has one completed live request on Groq (`assets/recorded/fixture-2026-12-03-live-completed.json`, no clearance verification). The omission analyst has one live run on the real fixture (`assets/recorded/omission-2026-12-03-live-unsupported-claim-3-results.json`): the verifier measured 3 proposals and the summary guard refused the model's text as `unsupported_claim`. Three live runs of the planted-case benchmark ([docs/evaluation-live.md](docs/evaluation-live.md)) scored both roles on 15 cases that the repository author planted. The omission analyst ranked the planted contributor first in every scored variant (29 of 29, 29 of 29 and 28 of 28) and raised no false alarm on the negative runs (0 of 15, 0 of 15 and 0 of 14). The repair proposer scored 0 of 26 on its first live run, because it spent its four requests on a redundant tool and on a rounded number that the number check rejects. After a prompt change it met the hidden constraint in 24 of 28 runs and fixed the source case in 17 of 28, and a repeat with the same prompt read 22 of 28 and 21 of 28, against 20 of 30 and 30 of 30 for the constraint-blind optimizer. The prompt was tuned on those same six cases, so the second and third runs are not held-out results, and all three runs stay published.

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

## What it will not claim

- It checks one named pair at the poses you give it and nothing else. A STEP assembly has one joint, one deviation and one requirement.
- A search that finds nothing proves nothing about the poses it did not sample.
- It makes no general claim that the model beats numerical search: the one measured advantage is on the needle boxes, where a sequential Bayesian optimiser ties the analyst alone and the hybrid of rung v7 exceeds it in one campaign. It makes no accuracy or speed claim for any model role until a recorded run measures one.
- The omission and repair results rest on 15 cases that the repository author planted. They say nothing about real designs.
- A STEP assembly has no independent formula behind its second number.
- Hosting for many users, GD&T, finite-element analysis and dynamics are out of scope.
- It does not certify a design.

## Built with

| Part | What it does here |
|---|---|
| [Kiro](https://kiro.dev/) (from [AWS](https://aws.amazon.com/)) | IDE and CLI for specs, steering, hooks, agents and implementation. See [How Kiro is used](#how-kiro-is-used) and the [usage log](docs/KIRO_USAGE.md) for what has run. |
| [Strands Agents SDK](https://strandsagents.com/docs/) | The agent loop of the model roles, used directly with no harness. |
| [Groq](https://console.groq.com/docs) | The model endpoint, with `qwen/qwen3.8-27b` as the only allowed model. |
| [Open CASCADE](https://occt3d.com/open-cascade-technology/index.html), [build123d](https://build123d.readthedocs.io/) and [OCP](https://github.com/CadQuery/OCP) | The solids and the minimum-distance query, [`BRepExtrema_DistShapeShape`](https://occt3d.com/dev/doc/refman/html/class_b_rep_extrema___dist_shape_shape.html). |
| [React](https://react.dev/), [Three.js](https://threejs.org/) and [Cloudscape](https://cloudscape.design/) | The evidence viewer in `web/`. |
| [uv](https://docs.astral.sh/uv/) and [Hypothesis](https://hypothesis.readthedocs.io/) | The locked environment and the property tests. |

## Docs

| File | Content |
|---|---|
| [`docs/progress.md`](docs/progress.md) | What each command printed, the latest runs, known limits and open work |
| [`docs/KIRO_USAGE.md`](docs/KIRO_USAGE.md) | The Kiro evidence log |
| [`docs/development-log.md`](docs/development-log.md) | The work in order, with who did what |
| [`docs/analyst-evaluation-protocol.md`](docs/analyst-evaluation-protocol.md), [`docs/analyst-evaluation-rungs.md`](docs/analyst-evaluation-rungs.md) | The registered analyst evaluation and its four rungs |
| [`docs/assembly-families.md`](docs/assembly-families.md), [`docs/assembly-sidecar.md`](docs/assembly-sidecar.md), [`docs/assembly-step-samples.md`](docs/assembly-step-samples.md), [`docs/assembly-viewer.md`](docs/assembly-viewer.md) | Families, the sidecar schema, the STEP samples, the assembly export and viewer |
| [`docs/readme-media.md`](docs/readme-media.md) | How the README animation is recorded |
| [`docs/user-stories.md`](docs/user-stories.md), [`docs/ui-api-contract.md`](docs/ui-api-contract.md), [`docs/ui-audit.md`](docs/ui-audit.md) | The fifteen browser user stories and the checks behind them, the `/api/v1` routes the page uses, and the audit of the first viewer |
| [`docs/community-spec.md`](docs/community-spec.md), [`docs/use-cases.md`](docs/use-cases.md) | The specification this work follows, and notes from a web search |
| [`ROADMAP.md`](ROADMAP.md), [`CONTRIBUTING.md`](CONTRIBUTING.md), [`SECURITY.md`](SECURITY.md), [`CHANGELOG.md`](CHANGELOG.md), [`NOTICE`](NOTICE) | Project files |

The docs site is at [vladimirrott.github.io/tolerance-arena](https://vladimirrott.github.io/tolerance-arena/).

<details>
<summary><b>Layout</b></summary>

- `src/tolerance_arena/`: `oracle.py` (formula), `fixture.py` (solids), `native.py` (kernel query), `worker.py` (supervised CAD process), `verify.py` (verdict rules and sweep), `search.py`, `ledger.py`, `evidence.py`, `replay.py`, `reduce.py` and `report.py` (search and its evidence), `api.py` (local API), `assembly/` (families, STEP sidecar, pipeline), `agents/` (the model roles) and `cli.py`.
- `web/`: the React and Three.js evidence viewer.
- `.kiro/`: steering, specs, hooks, agents and MCP settings. `AGENTS.md` indexes them. `power/` holds the Kiro Power.
- `assets/`: logo, figures, README media, recorded runs, the evaluation records and the STEP samples.
- `fixtures/assembly/`: a sample sidecar assembly with its STEP files.
- `scripts/`: the gates, the mutation harness, the live-run and evaluation scripts, and the figure scripts.

</details>

## License

[European Union Public Licence, version 1.2 only](https://opensource.org/license/EUPL-1.2) (`EUPL-1.2`). The full text is in [`LICENSE`](LICENSE).

---

To cite this project: Rotariu, V. (2026). *ToleranceArena* [Computer software]. <https://github.com/vladimirrott/tolerance-arena> (metadata in [CITATION.cff](CITATION.cff))
