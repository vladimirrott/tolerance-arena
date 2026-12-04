# Analyst evaluation protocol

Status: registered by issue #34, before any recorded run. The first commit of this file is the
registration time. `scripts/analyst_eval.py` compares every record's `started_at` with that commit
and refuses an earlier record.

## Question and scope

The evaluation asks whether the failure analyst, with the tuning of issues #29 to #33, measures a
pose whose verifier verdict is `violated`. It covers one fixture, one declared pair (`pin` and
`obstacle`) and the 1.5 mm minimum clearance. It does not certify a design and it does not compare
the analyst with a proof.

The full box cannot support a capability claim: 45 degrees is its midpoint, so any method that
samples the edge midpoints finds the planted 0.8 mm pose by construction. The off-lattice box moves
the lattice and tests refinement. A finite search that finds nothing proves nothing about poses it
did not sample.

## Registration and rungs

- Commit this protocol before the first recorded run, including the smoke run.
- A rung is a `git archive` export of one commit. The runner stores the full SHA in every record.
  The code keeps no flag for old behaviour.
- Rungs: `v0` is the main commit right after issue #29 merges; `v1` is `v0` plus issues #30 and
  #31; `v2` is `v1` plus issue #32; `v3` is `v2` plus issue #33. Issue #35 records the four SHAs.
- The smoke run is one authorized run on the full box. It checks the path and the tally. It is not
  part of the 120 planned runs and it counts against the live-run ceiling.

## Cells

Ten runs per cell. All cells use reasoning effort `low` except the four extra `v3` cells, which use
`none` and `medium`. That makes 12 cells and 120 planned runs.

| Cell | Rung | Box | Angle range (deg) | Offset range (mm) | Effort | Runs |
|---|---|---|---|---|---|---|
| 1 | v0 | full | 0 to 90 | -1.2 to 1.2 | low | 10 |
| 2 | v0 | off-lattice | 0 to 60 | -1.2 to 1.2 | low | 10 |
| 3 | v1 | full | 0 to 90 | -1.2 to 1.2 | low | 10 |
| 4 | v1 | off-lattice | 0 to 60 | -1.2 to 1.2 | low | 10 |
| 5 | v2 | full | 0 to 90 | -1.2 to 1.2 | low | 10 |
| 6 | v2 | off-lattice | 0 to 60 | -1.2 to 1.2 | low | 10 |
| 7 | v3 | full | 0 to 90 | -1.2 to 1.2 | low | 10 |
| 8 | v3 | off-lattice | 0 to 60 | -1.2 to 1.2 | low | 10 |
| 9 | v3 | full | 0 to 90 | -1.2 to 1.2 | none | 10 |
| 10 | v3 | off-lattice | 0 to 60 | -1.2 to 1.2 | none | 10 |
| 11 | v3 | full | 0 to 90 | -1.2 to 1.2 | medium | 10 |
| 12 | v3 | off-lattice | 0 to 60 | -1.2 to 1.2 | medium | 10 |

## Fixed settings

- Model `qwen/qwen3.8-27b`, temperature 0.2, one agent invocation per run. The other request
  parameters stay as `provider.py` pins them.
- The verifier, the fixture, the worker, the 1.5 mm requirement, the 1e-5 mm oracle tolerance, the
  1e-5 mm ambiguity band and the four-request budget do not change during a cell or between cells.
- `GROQ_API_KEY` comes from the server-side environment. It never appears in argv, output, logs or
  records. The owner turns the VPN off for the run, because Groq answers some VPN exit addresses
  with HTTP 403.
- No live call happens without the owner's explicit authorization and the budget below.

## Metrics

Primary: the number of scored runs in which a measured result has verdict `violated`, reported as
`k` of `n`.

Secondary:

- evaluations until the first violation, per run and the median over the cell;
- the share of scored runs that end in a model-written `FailureAnalysis`;
- model requests and total tokens.

Not scored: a run with zero model calls, a run whose status is `provider_error`, or a run whose
status is `provider_rate_limited`. The tally counts each cause separately. The runner replaces a
not-scored run up to three times per cell. A not-scored run never increments `k`, never counts as a
miss and never reads as `no_failure_found`, even when its stored outcome says so.

## Intervals and claims

Intervals are Wilson 95 percent, without continuity correction. With 10 runs the interval for 0 of
10 is [0, 0.28] and for 5 of 10 is [0.24, 0.76]. The runner prints three decimals: 0 of 10 is
[0, 0.277], 5 of 10 is [0.237, 0.763] and 10 of 10 is [0.722, 1].

Two cells differ only where their intervals do not overlap. Where they overlap, the report says
that no difference was detected. The report never prints `SAFE`, `CERTIFIED` or `COLLISION_FREE`
for a sampled search.

## Baselines

Both baselines go through the same verifier as the agent.

- Declared grid: seven evenly spaced angles across the box by the minimum, middle and maximum
  offset of the box, 21 evaluations. The full box uses 0, 15, 30, 45, 60, 75 and 90 degrees by
  -1.2, 0 and 1.2 mm. The off-lattice box uses 0, 10, 20, 30, 40, 50 and 60 degrees by the same
  offsets.
- Uniform random sampling: the same number of evaluations as the median agent run of the cell,
  over 100 seeds (0 to 99). The seed drives every pose, so a rerun reproduces the baseline.

The report prints the agent interval beside both baselines. The random baseline reports the number
of seeds that found a violation, with its own Wilson interval.

## Budget and authorization

At most 160 live runs, including replacements and the smoke run. The 120 planned runs leave 40
replacements. At 11 996 tokens, the usage of the recorded run of 2026-12-02, the 160-run ceiling is
about 1.9 million tokens. The runner stops a cell after three replacements, so a bad provider path
cannot consume the reserve.

## Output

The runner prints raw `k` of `n`, the Wilson interval, not-scored counts by cause, replacements,
the secondary metrics and both baselines. Issue #35 publishes these lines unchanged in
`docs/analyst-evaluation.md`, with the records. No rounding past the runner's three decimals, no
rewording and no removed cell. A poor result stands as measured.

## Amendment 2026-12-03: rung v4

This amendment registers rung v4. It is committed before any v4 record exists. Its first commit is
the v4 registration time: `scripts/run_analyst_matrix_v4.py` finds that commit with `git log -S` on
this heading and refuses to start without it, and `scripts/analyst_eval.py` refuses a v4 record
whose `started_at` precedes it. The text above this heading, the 125 records of the first matrix
and the v0 to v3 part of `docs/analyst-evaluation.md` stay unchanged.

### What v4 is

Rung v4 is `main` at the annotated tag `eval-v4`. The owner creates that tag after merging the
branch that holds this amendment, the v4 prompt and the v4 harness. Rungs v0 to v3 sit on the v0
base and add one issue each. Rung v4 sits on the later `main` and bundles three changes that v3
does not have: the offset written as signed decimal text (issue #58, because the provider drops the
minus sign of a number field), the `detail` field in the record, and the three-call sampling
procedure in `src/tolerance_arena/agents/prompts/failure_analyst.md`. A v4 result supports no
statement about which of the three changes caused it, and no controlled comparison with v0 to v3.
The runner exports the tag with `git archive` and runs the exported code, as it does for v0 to v3.

The sampling procedure tells the analyst to spend its calls this way and not to call
`describe_problem`. Call 1 evaluates the four corners and the four edge midpoints of the declared
box. Call 2 evaluates eight scenarios around the smallest measured gap, stepping along each axis in
the direction in which the gap shrank, up to and including the range end. Call 3 runs only while a
gap is still shrinking and evaluates eight scenarios around the new smallest gap with half the
step. The offline tests pin each instruction, and the `V401` to `V420` mutants remove each one.

### Development evidence, disclosed and not registered

Development runs on 2026-12-03 chose this prompt. They used the same model and effort `low` unless
a line says otherwise. They are development evidence. No number below is a registered result, and
no v4 cell reuses a development run.

- Variant `a3` (signed-text offset, old prompt) and variant `a4` (`a3` plus the sampling
  procedure), 20 runs each on the full and the off-lattice box. `a3` measured a violated pose in
  20 of 20 runs on the full box and 1 of 20 on the off-lattice box. `a4` measured one in 20 of 20
  and 19 of 20. `a4` on the off-lattice box measured one in 19 of 20 runs at effort `medium` and
  15 of 20 at effort `none`.
- Four hand-chosen holdout boxes with a failure, 10 `a4` runs each: 9, 9, 10 and 10 runs measured
  a violated pose. Four hand-chosen boxes without one, 10 runs each: 0 of 40 measured a violated
  pose, and the guard blocked one claim as `unsupported_claim`.
- An oracle-labelled ensemble of 40 boxes drawn with seed 20261203, 3 runs per box: `a4` measured a
  violated pose in 25 of 36 runs on 12 positive boxes that the scripted three-round procedure
  misses, in 30 of 36 runs on 12 positive boxes that it finds, and in 0 of 48 runs on 16 negative
  boxes. `a3` measured one in 18 of 36 and 19 of 36 runs, and in 0 of 48. The scripted procedure
  hit 0 of the 12 boxes it misses by construction and 81 percent of 300 random positive boxes.
  The 24-point grid hit 75 percent of the 12 boxes the scripted procedure misses. 14 of 120 `a4`
  runs ended in a provider error.
- The development spend was about 5 USD.

The full and the off-lattice box are development boxes: the prompt was tuned while they were in
view. Cells A and B below repeat the measurement on them under the registered protocol and support
no claim about other boxes. Cell C uses boxes that no development run saw, because its seed
(20261204) differs from the development seed (20261203). Only cell C supports a statement about
boxes beyond these two. The sampling-procedure section of the registered prompt is byte-identical
to the `a4` section.

### Cells

Model `qwen/qwen3.8-27b`, temperature 0.2, reasoning effort `low`, one agent invocation per run.
The analyst budget is the one on `main`: 4 model requests, 8 tool calls, 500 evaluation credits,
8 scenarios per call and 120 s of active time. The other fixed settings of this protocol hold.

| Cell | Boxes | Angle range (deg) | Offset range (mm) | Runs |
|---|---|---|---|---|
| A | full | 0 to 90 | -1.2 to 1.2 | 20 |
| B | off-lattice, the box that cells 2, 4, 6, 8, 10 and 12 use | 0 to 60 | -1.2 to 1.2 | 20 |
| C | 40 ensemble boxes, 3 runs per box | in `ensemble.json` | in `ensemble.json` | 120 |

The matrix holds 160 runs: 20 + 20 + 40 x 3. Each runs once, in the order A, B, C, and cell C runs
box e01 to e40 with run indices 1 to 3 per box.

Cell C boxes come from `scripts/make_eval_ensemble.py --seed 20261204`. The committed output is
`assets/evaluation/v4/ensemble.json`, and a test checks that the file equals what the script
writes. The script draws boxes from `random.Random(20261204)`, each at least 20 degrees and 0.5 mm
wide, with angles rounded to one decimal and offsets to two, and it clips every end into the
fixture range, so no value such as 1.2000000000000002 and no `-0.0` reaches a request. It labels a
box with the exact smallest oracle gap, `tolerance_arena.oracle.reference_clearance_mm` at the
angle of the box nearest 45 degrees and the lowest offset. A box is oracle-positive when that gap
is below 1.5 mm by more than the 1e-5 mm ambiguity band, which is the verifier's `violated` rule,
and oracle-negative when it is above 1.5 mm by more than the band. The script skips a box inside
the band. It keeps the first 20 positive and the first 20 negative boxes in the order it accepts
them. The full and the off-lattice box are positive: their smallest gap is the planted 0.8 mm.

### Baselines

Baselines use no model and the same boxes. Each gets the analyst's evaluation budget of 24 poses
and measures them with the oracle, which the kernel matches to 1e-14 mm. A baseline hit is a
smallest measured gap that the verifier would call `violated`. `scripts/eval_baselines.py` mirrors
the development script `runs/explore/baselines.py`:

- a grid of `rows` angles by `cols` offsets with `rows x cols <= 24`, whose aspect ratio is the
  closest to the box's (ties go to the smaller gap);
- the scripted three-round procedure: the four corners and four edge midpoints, then two rings of
  eight poses around the smallest gap so far, the step halving after each ring;
- random sampling: 300 seeds (0 to 299) of 24 uniform poses per box, so 6 000 draws on the 20
  positive boxes of cell C and 300 on each of the boxes of cells A and B.

The grid and the scripted procedure report boxes hit out of boxes. The random baseline reports
seeds hit out of seeds. The best baseline hit rate is the highest of the three rates on the same
boxes.

### Metrics

- Hit rate on positive boxes. A run is a hit when at least one measured pose has verdict
  `violated`. The report prints hits out of scored runs with a Wilson 95 percent interval, as
  above, for cell A, cell B and the positive boxes of cell C. The 3 runs on one box are not
  independent, and the interval treats them as independent. The report also prints how many
  positive boxes had at least one hit, without an interval.
- False alarms on negative boxes, cell C. A scored run on a negative box is a false alarm when a
  measured pose has verdict `violated` (the oracle says none exists, so this shows a disagreement),
  or when no measured pose is violated and the run ends with a model-written `FailureAnalysis`
  whose summary says that a pose violates, fails or lies below the requirement, in a sentence
  without a negation or hedge word. `claims_violation` in `scripts/analyst_eval.py` is that
  screen, and the tests pin its cases. It is a text screen like `validate_analysis` and can miss a
  claim that it does not word-match. The expected count is 0: the harness derives the outcome from
  verifier verdicts, and it withholds an over-claiming analysis as `unsupported_claim`. The report
  prints any non-zero count as measured, and it prints every run with status `unsupported_claim`
  with its `error_code`, on every box.
- Not scored, by cause: `zero_model_calls`, `provider_error`, `rate_limit`, and `runner_error`
  (the child process wrote no record, and the runner stores a record that says so). No run is
  replaced and no failed run is rerun. A not-scored run never counts as a hit, a miss or a false
  alarm, and the report prints each cause.
- Median evaluations to the first violation, over the hit runs. The count is the position of the
  first violated row among the run's measured rows.
- Requests and tokens as the provider reports them, summed over every record of the cell,
  including not-scored runs, because they were spent.

### Claim rule

The report may say that the analyst beats the no-model baseline only if the lower end of the
analyst's Wilson interval on the positive boxes of cell C exceeds the best baseline hit rate on the
same boxes. The comparison reads the numbers as printed, to three decimals, and needs a strictly
greater lower end. Otherwise the report says that the analyst is comparable to or lower than the
baseline. Either sentence names the model, the effort, the date of the runs and the 20 sampled
positive boxes, and claims nothing beyond them. `scripts/analyst_eval.py` evaluates the rule from
the counts, and the report prints the result of that code, not a hand-written sentence. The report
prints no `SAFE`, `CERTIFIED` or `COLLISION_FREE` for a sampled search.

### Stopping rule and spend

All 160 runs execute once. `scripts/run_analyst_matrix_v4.py` keeps a spend ledger in
`assets/evaluation/v4/ledger.jsonl` and stops the matrix before the next run when the estimated
cumulative spend of the whole project reaches the limit in the environment variable
`TOLERANCE_ARENA_SPEND_LIMIT_USD`, 22.5 USD by default. The owner tracks the spend of earlier work
and passes it as `--spent-before-usd`. The runner estimates each run from the usage in its record at
0.80 USD per million input tokens and 4.00 USD per million output tokens, the prices that
`runs/explore/summarize.py` used, and at 0.006 USD per model request when a record reports requests
and no usage. The first matrix cost about 2.1 USD at those prices over 121 records, so 160 runs
should cost about 3 USD. A run that has started finishes, so the estimate can pass the limit by
one run. A rerun of the command resumes after the last stored record and runs nothing twice.

The key comes from the environment of the one process that runs the matrix, never from a file the
runner opens, and never from argv. The runner refuses to start without it, prints no part of it,
and starts one child process at a time. The owner turns the VPN off for the run.

### Report

`scripts/make_evaluation_report.py` appends a v4 section to `docs/analyst-evaluation.md` after the
v0 to v3 part, which stays byte-identical. The section holds cells A, B and C, the baselines, the
claim rule evaluated by code, the false alarms, and the not-scored runs by cause. A test pins the
v0 to v3 part by hash. A poor result stands as measured, with no rounding past three decimals and
no removed cell.

## Amendment 2026-12-03: rung v5

This amendment registers rung v5. It is committed before any v5 record exists. Its first commit is
the v5 registration time: `scripts/run_analyst_matrix_v5.py` finds that commit with `git log -S` on
this heading and refuses to start without it, and `scripts/analyst_eval_v5.py` refuses a v5 record
whose `started_at` precedes it. The text above this heading, the records of the v4 matrix and the
v4 part of `docs/analyst-evaluation.md` stay unchanged.

### The question

Does the analyst plan its own search, or does its result come from the sampling procedure that the
v4 prompt dictates? The v4 prompt tells the model to evaluate the four corners and the four edge
midpoints, then to refine around the smallest gap. A high hit rate under that prompt says little
about planning: the scripted procedure without a model reached 17 of the 20 positive boxes of v4.
Rung v5 removes the script from one arm and measures what is left.

### Arms

Two arms run on the same boxes with the same budget of 4 model requests, 8 tool calls, 500
evaluation credits, 8 scenarios per call and 120 s of active time.

- Arm S is the commit of the annotated tag `eval-v4`: `e9db1274925327eca3b7a6195ba79c23fa3f96aa`.
- Arm U is the commit of the annotated tag `eval-v5`: `e5b0495717c200846f1a180f94657d3e2e048fd3`.
  It is a child of `eval-v4` and changes two files: `src/tolerance_arena/agents/prompts/failure_analyst.md`
  and `tests/agents/test_analyst.py`. The prompt replaces the sampling-procedure section by a
  planning paragraph that says the first message already declares every range, the requirement and
  the budget, that the model has at most three evaluation calls of up to 8 scenarios and one final
  request, and that it chooses the poses itself and uses each result to decide where to measure
  next. The SHA-256 of the arm U prompt is
  `49278e189933b28bb98c8e3e8f767ca2948d6c36145c6b31b26c01124a5cd7f3`. A test fails if that prompt
  names corners, edge midpoints or rings.

The code keeps no flag for the old behaviour: each arm runs the code of its own tag, exported with
`git archive`. No live request has run the arm U prompt before this registration. Every
evaluation result, in both arms, still carries the coverage block, which lists for each parameter
the range ends that no measured pose has reached (`unsampled_ends`). That list hints that range
ends matter, and rung v5 does not remove it, so a result for arm U does not show planning without
any hint.

### Boxes

| Set | Boxes | Source | SHA-256 of the committed file |
|---|---|---|---|
| E1 | 20 positive and 20 negative boxes | `scripts/make_eval_ensemble.py --seed 20261205`, `assets/evaluation/v5/ensemble.json` | `6139c72223d375fa6d9f19432de4b300fe57bc325a388b030896980330750fa4` |
| N1 | 20 needle and 20 near-miss boxes | `scripts/make_eval_ensemble.py --kind needle --seed 20261206`, `assets/evaluation/v5/needle-ensemble.json` | `f6ad0b8d170bf971f0dff0d3f85cd1693625fbecffe3a7708b34d617a1b68215` |

A needle box is oracle-positive and its smallest gap sits mid-edge, where a pattern of corners and
midpoints can miss. A near-miss box is oracle-negative and its smallest gap lies just above the
requirement. The oracle labels every box, and a test checks that each committed file equals what
the script writes. Seeds 20261205 and 20261206 differ from the development seeds 20261203 and
20261204, so no development run saw these boxes.

Five runs per box per arm: 2 arms x 80 boxes x 5 runs = 800 runs, 400 per set. Model
`qwen/qwen3.8-27b`, temperature 0.2, reasoning effort `low`, one agent invocation per run. Each
planned run executes once, box by box, run index by run index, arm S then arm U. The 5 runs on one
box are not independent, and the Wilson intervals treat them as independent. The report also prints
how many boxes had at least one hit, without an interval.

### Baselines

The five no-model baselines of rung v4 and issue 64 run on the same boxes with the same 24 poses:
the aspect-matched grid, the scripted three-round procedure, random sampling over 300 seeds, a
scrambled Sobol sequence over 300 seeds and differential evolution over 300 seeds. The best
baseline on a stratum is the highest of the five rates on it.

### Outcomes, and what each may be called

The report prints the sentence that this table selects. Code selects it from the counts, and no
hand-written sentence replaces it.

| Counts | The report says |
|---|---|
| Arm U hits at least as often as arm S minus 10 percentage points on the positive boxes of E1 and on the needle boxes of N1 | "the model plans without the script on these boxes" |
| Arm U hits less often than that on either of the two strata | "the sampling procedure in the prompt carries the result" |
| The lower end of an arm's Wilson 95 percent interval on a stratum is strictly greater than the best baseline rate on that stratum, to three decimals | the analyst is above the baselines on those boxes, and on no other |
| Otherwise | the analyst is comparable to or lower than the baselines |

Each sentence names the model, the effort, the date and the boxes, and claims nothing beyond them.
The report prints, for both arms and for each of the four strata (E1 positive, E1 negative, N1
needle, N1 near-miss): hits with Wilson intervals, false alarms, not-scored runs by cause, the
median number of evaluations to the first violated pose, requests, tokens and cost, next to the
baselines. It also prints the difference between the two arms with a Newcombe interval. A poor
result stays in the report as measured.

### Stopping rule and spend

A run that fails (provider error, rate limit or token limit) is stored as not scored and is never
rerun. Each set keeps its own spend ledger, and the owner starts the two sets as two processes with
`TOLERANCE_ARENA_SPEND_LIMIT_USD` set to 10 USD each, so the campaign stops at 20 USD at most. The
runner estimates each run from its record at 0.80 USD per million input tokens and 4.00 USD per
million output tokens, and stops before the next run when its ledger reaches the limit. The
expected spend is about 13 USD. The owner session reads the Groq key from a file into one process,
and no committed file holds it.

## Amendment 2026-12-03: rung v6

This amendment registers rung v6. The owner commits it before any v6 record exists. Its first
commit is the v6 registration time: `scripts/run_analyst_matrix_v6.py` finds that commit with `git log -S` on
this heading and refuses to start without it, and `scripts/analyst_eval_v6.py` refuses a v6 record
whose `started_at` precedes it. The text above this heading, the records of the v4 and v5 matrices
and the v4 part of `docs/analyst-evaluation.md` stay unchanged.

### The question

In rung v5 arm U, the prompt without the scripted procedure, hit 77 of 97 scored runs on the needle
boxes of set N1 (Wilson 95 percent interval 0.703 to 0.862), and the best no-model baseline hit
0.400 of those boxes. Which part of the interaction produces those hits? The model may bring a
prior about where failures sit. It may read the gaps and verdicts in each result and refine its
next poses. It may use the coverage block, which lists the range ends that no measured pose has
reached. Rung v6 removes one part per arm and measures what is left.

### Arms

Three arms run on the same boxes with the same prompt, the same model and the same budget of 4
model requests, 8 tool calls, 500 evaluation credits, 8 scenarios per call and 120 s of active
time. All three run the code of one annotated tag, `eval-v6`, exported with `git archive`.

- The commit of `eval-v6` is `d15f796efcac2392d2c6a76d0a3eeae233efee5b`, on the branch
  `eval-v6-candidate`. It is a single commit whose only parent is the commit of `eval-v5`,
  `e5b0495717c200846f1a180f94657d3e2e048fd3`. It changes `src/tolerance_arena/agents/gateway.py`,
  `src/tolerance_arena/agents/record.py`, `scripts/analyst_live_run.py` and three test files. The
  prompt, the tool declarations and the first message stay as they were at `eval-v5`. The same
  source change is on `main`, in commit `a4344742313045acb625ba8480badcb457679b8c`.
- The change adds two switches to the gateway. Both default to off. With both off, the system
  prompt, the tool declarations, the first message and every tool result carry the bytes of
  `eval-v5`: tests pin the prompt hash
  `49278e189933b28bb98c8e3e8f767ca2948d6c36145c6b31b26c01124a5cd7f3`, the result texts and the
  whole request sequence of a scripted conversation. A parameter of the live script,
  `--ablation none|omit_coverage|withhold_results`, selects the switches, and the record names the
  ablation it ran.
- Arm U is the control. It runs `eval-v6` with both switches off, so the model reads what arm U of
  rung v5 read. It runs again in rung v6, so that the three arms share the code tree, the dates
  and the conditions of one campaign.
- Arm K runs `--ablation omit_coverage`. Each result of `evaluate_scenarios` carries no coverage
  block. It still carries the gap, the verdict, the reason codes and the cache flag of each pose.
- Arm O runs `--ablation withhold_results`. Each evaluated pose returns its index, its status and
  its result id. The result adds one fixed sentence: "This experiment withholds the gap values, the
  verdicts and the coverage block from tool results: every pose was measured and stored, and only
  the result id and the status come back." `read_evidence` returns the id and the status of each
  cited result and the same sentence. An invalid scenario keeps its problem text. The kernel still
  measures every pose and the gateway stores it, so the harness scores the stored measurements, and
  arm O is scored like the other arms.

The runner passes the ablation to each child process and checks each record after the run. The
record must name the ablation of its arm, and its trace must show what the arm should show: arm U
reads the coverage block and the gap, arm K reads the gap and no coverage block, arm O reads no
gap, no verdict and no coverage block, and the notice in every result. A record that fails the
check is stored, because the run was paid, and the arm stops. The report refuses such a record.

### Boxes

| Set | Boxes | Source | SHA-256 of the committed file |
|---|---|---|---|
| N1 | 20 needle and 20 near-miss boxes | `scripts/make_eval_ensemble.py --kind needle --seed 20261206`, `assets/evaluation/v6/ensemble.json` | `f6ad0b8d170bf971f0dff0d3f85cd1693625fbecffe3a7708b34d617a1b68215` |

The file is a byte copy of `assets/evaluation/v5/needle-ensemble.json`. The runner and the report
also compute the SHA-256 of the parsed content in canonical form (sorted keys, no spaces),
`142122c7f6fc90b1e4d4fc7623a30571d9a3f47c40536d06fb9717d84d2b98f3`, and refuse boxes with another
digest. A needle box is oracle-positive and its smallest gap sits mid-edge. A near-miss box is
oracle-negative and its smallest gap lies just above the requirement. Rung v5 measured these boxes,
so no box is new to the campaign. A model carries no memory from one run to the next.

Ten runs per needle box and five runs per near-miss box, per arm: 20 x 10 = 200 needle runs and
20 x 5 = 100 near-miss runs, 300 runs per arm and 3 x 300 = 900 runs in all. The needle boxes carry
more runs because the hit comparison on them answers the question. Run indexes are 1 to 10 on a
needle box and 1 to 5 on a near-miss box, and a record is named `v6-<ARM>-<box>-run<N>`, so every
name is unique and a stopped arm resumes at the first run without a record. Model
`qwen/qwen3.8-27b`, temperature 0.2, reasoning effort `low`, one agent invocation per run. Each
planned run executes once, box by box, run index by run index. The runs on one box are not
independent, and the Wilson and Newcombe intervals treat them as independent. The report also
prints how many boxes had at least one hit, without an interval.

### Baselines

The no-model baselines of rung v4 and issue 64 run on the same boxes with the same 24 poses. On the
needle boxes the best baseline hit rate is 0.400, as the v5 report prints it. The report computes
the baselines again from the committed boxes.

The adaptive no-model baselines of `docs/analyst-baselines-adaptive.md` (differential evolution,
batch and sequential Bayesian optimisation, multistart local search) are not part of the baseline
rule above. On the needle boxes that page reports a sequential Bayesian optimiser at 0.834 per
attempt, above the lower ends of arms S and U of rung v5. Read the v6 outcome sentences about
baselines together with that page.

### Parallelism

The owner starts three processes, one per arm. Each process runs one child at a time and writes to
its own folder: `assets/evaluation/v6/u`, `assets/evaluation/v6/k` and `assets/evaluation/v6/o`,
each with its own ledger and log. The arms do not wait for one another, and the order in which they
finish carries no meaning.

### Outcomes, and what each may be called

Let d be the hit rate of arm X minus the hit rate of arm U on the needle boxes, over the scored
runs of each arm. The report prints the sentence that this table selects. Code selects it from the
counts, and no hand-written sentence replaces it.

| Arm X | Counts | The report says |
|---|---|---|
| K | d is at most -0.10 | "the coverage block carries part of the result on these boxes" |
| K | d is above -0.10 | "the model does not need the coverage block on these boxes" |
| O | d is at most -0.10 | "the model uses what the verifier returns: the observe-and-refine loop adds hits on these boxes" |
| O | d is above -0.10 | "the model's prior alone reaches the hit rate of the full loop on these boxes: the loop adds no measured hits here" |
| any | The lower end of the arm's Wilson 95 percent interval on the needle boxes is strictly greater than the best baseline rate, to three decimals | the analyst is above the baselines on those boxes, and on no other |
| any | Otherwise | the analyst is comparable to or lower than the baselines |

The comparison runs on exact fractions, so a drop equal to 0.10 counts as the drop. Every
outcome sentence prints the counts, d and its Newcombe 95 percent interval. When d is above -0.10
and the lower end of the interval, read as printed to three decimals, is below -0.10, the sentence
adds "the interval does not exclude a larger drop". Every outcome sentence states the
near-miss false alarms of the three arms as counts, or says that none occurred. The baseline sentence for arm O tells whether
the model's prior alone, with no measured value in view, beats the best no-model baseline. An arm
or a comparison with no scored run reads as not evaluated.

### Claim rules

- A hit is a scored run whose stored measurements hold a violated pose. A false alarm on a
  near-miss box is a scored run with a measured violated pose, or a model-written summary that
  claims a violation no measured pose backs. These are the rules of rung v4.
- A run that fails (provider error, rate limit, zero model calls or runner error) counts as not
  scored, by cause, and never as a miss.
- The report lists every run that ended as an unsupported claim, with its error code.
- Each sentence names the model, the effort, the date and the boxes, and claims nothing beyond
  them. A poor result stays in the report as measured.

### Stopping rule and spend

A run that fails is stored as not scored and is never rerun. Each arm keeps its own spend ledger.
The owner sets `TOLERANCE_ARENA_SPEND_LIMIT_USD` to 7 USD in each process. The runner refuses to
start without the variable, refuses a value above 7 USD, and stops before the next run when the
ledger of its arm reaches the limit. It also stops when the ledgers of the three arm folders
together reach 15 USD. The runner estimates each run from its record at 0.80 USD per million input
tokens and 4.00 USD per million output tokens, charges 0.006 USD per request when a record has no
usage, and charges a run that wrote no record for 4 requests. A run costs about
0.015 to 0.02 USD, so an arm of 300 runs costs about 4.5 to 6 USD. Arm U of rung v5 cost 1.35 USD
and 1.43 USD on its two sets of 100 runs, which is about 0.014 USD a run and about 12.5 USD for
900 runs. The limit of 7 USD per arm leaves room for the top of the range. Three arms at 6 USD
would reach 18 USD, so the campaign limit of 15 USD can stop the last arm before its end. The
owner then decides whether to raise it. The
owner session reads the Groq key from a file into one process, and no committed file holds it.

### Limits

- The prompt and the tool declarations are the same in all three arms. They describe the coverage
  block and the measured gap in every arm. In arms K and O the model reads a description that its
  results do not match, and each withheld result of arm O carries a notice that says so. The
  experiment measures the behavior under that mismatch.
- The harness does not check a value that the model quotes in its summary. The report counts the
  summaries that quote a gap value with a text screen, which can miss a quote. Arm O never reads a
  gap, so a gap that it quotes comes from the model.
- Power: the hit comparison uses the 200 needle runs of each arm. 200 runs per arm detect
  differences of roughly 12 percentage points or more near a hit rate of 0.8, at 80 percent power
  and a 5 percent two-sided level. The 10 runs on one box are correlated, so the real limit is
  higher. Counted at the level of the 20 needle boxes of an arm, the same arithmetic gives roughly
  40 points. A result above the threshold with a wide interval leaves the question open.
- Each ablation removes one part of the interaction. A drop shows that the part carries hits on
  these boxes, and it does not show how the model uses the part.
- The campaign has one model, one fixture, one oracle, one reasoning effort and 20 needle boxes.
- The report does not compare arm U of rung v6 with arm U of rung v5.

### What this campaign does not claim

- No claim about another model, another fixture, another effort or boxes beyond these 40.
- No claim about how the model reasons, and no claim that a loop that adds no hits here adds none
  elsewhere.
- No claim that a hit or a miss shows a pin to be unsafe or safe. The report makes no safety,
  certification or collision-free statement.
- No claim about the rate of false alarms in use. The near-miss boxes test a stated set of 20.
- No claim about cost savings from the arms that withhold information.

## Amendment 2026-12-04: rung v7

This amendment registers rung v7, arm H, the hybrid. The owner commits it before any v7 record
exists. Its first commit is the v7 registration time: `scripts/run_analyst_matrix_v7.py` finds that
commit with `git log -S` on this heading and refuses to start without it, and
`scripts/analyst_eval_v7.py` refuses a v7 record whose `started_at` precedes it. The text above this
heading, the records of rungs v4 to v6 and the report pages of those rungs stay unchanged. The
design holds whether or not the live run happens. A live run that never starts leaves no record and
supports no claim.

### The question

In rung v6 the first call of arm U, up to 8 poses chosen before any result exists, hit in 47 of 196
scored needle runs. That is more often than 8 random or 8 Sobol poses hit, and the later calls,
which see results, raised arm U to 139 of 196 at 24 poses (arm K reached 165 of 191). A sequential
Bayesian optimiser that sees every result reaches 0.834 per attempt on the same boxes, a rate that
neither analyst arm exceeds. Rung v7 asks whether one model call plus a deterministic optimiser
reaches the hit rate of the full analyst loop. If it does, the later model calls add no measured
hits that a local search does not add, and the same hits cost one model request instead of three or
four.

### Arm H

Arm H runs in two phases on one gateway, one worker and one store of results.

- Phase 1, the model. The model, the effort, the temperature, the system prompt, the tool
  declarations, the first message and the gateway (ablation `none`, with the coverage block) are
  those of arm U of rung v6, and a test compares the first request of the two paths byte for byte.
  The agent invocation carries one change: the SDK turn cap is 1, so the loop ends after the first
  model request and the tool call that request makes. The model reads no result, writes no final
  answer and writes no verdict. The harness writes the terminal summary from the stored results.
- Phase 2, the optimiser. When the call measured at least one pose, a bounded Nelder-Mead search
  starts from the lowest-gap pose of the call and measures the remaining poses. Every pose goes
  through the gateway: the same box check, the same cache, the same kernel worker, the same result id
  and the same store as a pose of the model. The optimiser reads the measured gap of its own poses
  and nothing else.

Budget. One model request and 24 poses. Each pose costs one evaluation credit, valid or not. The
model's call holds up to 8 scenarios (a request carries one tool call, because the provider is
pinned to `parallel_tool_calls: false`, and a call holds at most 8). The optimiser spends the
credits that remain, 24 minus the credits of the call. In all 300 first calls of arm U in rung v6
the call held 8 scenarios, so the optimiser spends 16 poses. The first message still declares the
budget limits of the gateway, which are those of arm U (500 credits, 4 model requests, 8 tool
dispatches), because a different message would change the first call. The 24-pose cap lives in the
harness and a record that shows more than 24 credits is refused.

Optimiser settings, all of them. The code keeps them in one place and stores them in each record.

| Setting | Value |
|---|---|
| Space | the unit square of the box: u = (angle - a0) / (a1 - a0), v = (offset - o0) / (o1 - o0) |
| Objective | the measured gap in mm, smaller is better; a pose with no measured gap scores 1e6 |
| Start vertex | the lowest-gap completed pose of the model's call; a tie goes to the smaller result id |
| Other two vertices | the start plus 0.25 along u and plus 0.25 along v; a step that would leave the square goes the other way |
| Reflection, expansion | 1 and 2, as in `scripts/eval_baselines_adaptive.py` |
| Contraction, shrink | 0.5 and 0.5; the contraction goes towards the reflected pose when it beats the worst vertex and towards the worst vertex otherwise |
| Order of vertices | by gap, a tie keeps the earlier vertex first |
| Bounds | every proposed point is clipped into the unit square before it maps to a pose |
| Pose rounding | angle and offset rounded to 6 decimals, then held inside the box |
| Stop | after exactly the remaining credits, a shrink included; no tolerance stops it |
| Repeated pose | costs one credit and returns the stored result, as it does for the model |
| Random draws | none; the search is a function of the measured gaps, so no seed enters |

The search is the Nelder-Mead of `local_multistart` in `scripts/eval_baselines_adaptive.py`, with
two changes: the start vertex comes from the model's call and its gap is already known, so no credit
goes to measure it again, and the step is 0.25 as in that baseline. A test compares the pose
sequence of the two implementations on the oracle.

A run whose call measured no completed pose has no start vertex. The optimiser does not start, the
run is scored as a miss, and the record says why. This mirrors rung v6, where a run that measures
nothing is a scored miss.

### Code and tag

Arm H runs the code of the annotated tag `eval-v7`, exported with `git archive`. The tag points to
a single commit whose only parent is the commit of `eval-v6`,
`d15f796efcac2392d2c6a76d0a3eeae233efee5b`. That commit adds `src/tolerance_arena/agents/hybrid.py`,
changes `src/tolerance_arena/agents/analyst.py` (an optional `limits` argument that defaults to the
caps of rung v6) and `scripts/analyst_live_run.py` (the flags `--hybrid` and `--stub-model`), and
adds tests under `tests/`. The prompt, the tool declarations, the gateway and the record builder
stay as they were at `eval-v6`. The runner refuses a tag that changes any other file, and it refuses
a tree whose prompt does not hash to
`49278e189933b28bb98c8e3e8f767ca2948d6c36145c6b31b26c01124a5cd7f3`. The source change is on `main` in
one commit that the owner cherry-picks onto `eval-v6` to make the tag.

### Boxes and runs

| Set | Boxes | Source | SHA-256 of the committed file |
|---|---|---|---|
| N1 | 20 needle and 20 near-miss boxes | `assets/evaluation/v6/ensemble.json`, a byte copy of `assets/evaluation/v5/needle-ensemble.json` | `f6ad0b8d170bf971f0dff0d3f85cd1693625fbecffe3a7708b34d617a1b68215` |
| E1 | the 20 positive boxes of the set | `assets/evaluation/v5/ensemble.json` | `6139c72223d375fa6d9f19432de4b300fe57bc325a388b030896980330750fa4` |

The runner and the report refuse boxes whose canonical JSON digest differs from the registered one
(the N1 digest is the one of rung v6, `142122c7f6fc90b1e4d4fc7623a30571d9a3f47c40536d06fb9717d84d2b98f3`).
The E1 negative boxes do not run.

Ten runs per needle box, five per near-miss box and five per E1 positive box: 200 + 100 + 100 = 400
runs, all of arm H. Model `qwen/qwen3.8-27b`, temperature 0.2, reasoning effort `low`, one agent
invocation per run. A record is named `v7-H-<set>-<box>-run<N>`, with the set `n1` or `e1`, and
sits in `assets/evaluation/v7/h`. The plan runs the N1 boxes in file order, then the E1 positive
boxes, each box run index by run index. The owner starts 3 or 4 worker processes
(`--worker I --workers N`); worker I runs the planned runs whose position in the plan is I modulo N,
each with its own ledger and log. Each planned run executes once, and a worker resumes after its
last stored record and never overwrites one. The runs on one box are not independent, and the Wilson
and Newcombe intervals treat them as independent.

### Metric and counting

- Unit: one run, one attempt on one box. Hit: a scored run with at least one measured `violated`
  pose among its poses, the model's and the optimiser's. The stored measurements decide.
- False alarm on a near-miss box: a scored run with a measured `violated` pose. Arm H writes no
  model summary, so no unbacked claim can occur.
- Secondary counts: the hits whose first violated pose lies in the model's call and those whose
  first violated pose the optimiser finds (read from the pose sequence in request order), the
  boxes with a hit, the optimiser's status per run, the poses per run, requests, tokens and cost.
- Not scored, by cause: zero model calls, provider error, rate limit and runner error. A run that
  fails is stored as not scored and is never rerun and never counts as a miss. The report lists
  every run that ended in another status.
- Intervals: Wilson 95 percent without continuity correction, and Newcombe 95 percent for a
  difference, as in rungs v5 and v6.

### Comparison baselines

These rates are fixed before any v7 record exists. A test recomputes each of them from the stored
files.

| Comparison | Needle boxes | E1 positive boxes |
|---|---|---|
| Sequential Bayesian optimiser, per attempt (`docs/analyst-baselines-adaptive.md`) | 0.834 (5003 of 6000) | 0.967 (5803 of 6000) |
| Best one-pass baseline (v5 report) | 0.400 | 0.900 |
| Arm U of rung v6, same prompt and boxes | 139 of 196 | not run |
| Arm K of rung v6 | 165 of 191 | not run |
| Arm U of rung v5, same prompt | 77 of 97 (a different day) | 82 of 97 |

The sequential optimiser sees every result before it picks the next pose, so it works as an upper
bound for any method with a fixed budget of 24 poses. Arm U and arm K of rung v6 are stored
records of the same campaign day, and they are not rerun: the comparison of arm H with them sets a
new campaign against an earlier one.

### Outcomes, and what each may be called

The report prints the sentences that these tables select. Code selects them from the counts, and no
hand-written sentence replaces them (`outcome_sentence_v7`, `baseline_sentence_v7` and
`false_alarm_sentence_v7` in `scripts/analyst_eval_v7.py`). Let d be the hit rate of arm H minus the
hit rate of the reference arm on the needle boxes, over the scored runs of each. The margin is
-0.10: arm H may hit 10 percentage points less often than the reference. The comparison runs on
exact fractions, so a drop equal to 0.10 counts as the drop. The reference is arm U of rung v6, and
then arm K of rung v6. On the E1 positive boxes the reference is arm U of rung v5.

| Counts | The report says |
|---|---|
| d is at most -0.10 | "the later model calls of the full analyst loop add hits that one model call and the optimiser do not reach on these boxes" |
| d is above -0.10 and the lower end of the Newcombe 95 percent interval, to three decimals, is above 0 | "one model call and the optimiser hit more often than the full analyst loop on these boxes" |
| d is above -0.10 and that lower end is at most 0 | "one model call and the optimiser reach the hit rate of the full analyst loop on these boxes: the later model calls add no measured hits here" |

When d is above -0.10 and the lower end, read to three decimals, is below -0.10, the sentence adds
"the interval does not exclude a larger drop". Every outcome sentence prints the counts, d and its
Newcombe interval.

Against the sequential Bayesian optimiser, with its registered rate to three decimals:

| Counts | The report says |
|---|---|
| The lower end of the Wilson 95 percent interval of arm H is strictly above the rate | "one model call and the optimiser are above the sequential Bayesian optimiser on those boxes" |
| The upper end of that interval is strictly below the rate | "one model call and the optimiser are below the sequential Bayesian optimiser on those boxes" |
| Otherwise | "the data detect no difference between one model call and the optimiser and the sequential Bayesian optimiser on those boxes" |

The false alarm sentence says that no scored near-miss run was a false alarm, or names the count
when one occurred, or says the count is not evaluated when no near-miss run is scored. An arm or a
comparison with no scored run reads as not evaluated. Every sentence names the model, the effort,
the date and the boxes, and claims nothing beyond them.

### Dry run

`scripts/run_analyst_matrix_v7.py --dry-run` runs the whole pipeline with a deterministic stub
model that returns 8 fixed poses of the declared box. It needs no key, opens no socket and spends
nothing. Its records carry `dry_run: true`, its folder must end in `h-dry`, the live runner refuses
a folder that holds a dry-run record, and the report refuses a dry-run record. A dry run is
evidence that the pipeline works and nothing else.

### Stopping rule and spend

The owner sets `TOLERANCE_ARENA_SPEND_LIMIT_USD` to 3 USD in each worker process. The runner
refuses to start without the variable, refuses a value above 3 USD and stops before the next run
when the ledgers of all workers together reach 3 USD. It reads the key `GROQ_API_KEY` from the
environment of its own process, refuses to start without it, never takes it from argv and never
prints it. The estimate per run is the one of rung v6: 0.80 USD per million input tokens, 4.00 USD
per million output tokens, 0.006 USD per request when a record has no usage, and 1 request for a
child that wrote no record. Arm U of rung v6 cost 0.0138 USD a run over 2.92 model requests on
average, which is 0.0047 USD a request. A run of arm H makes one request, and the first request is
the shortest one of a conversation, so 400 runs cost at most about 1.9 USD. The limit of 3 USD
leaves room above that bound. The owner session reads the Groq
key from a file into one process, and no committed file holds it.

### Limits

- The model reads a prompt that describes three evaluation calls and a first message that declares
  4 model requests, and it gets one. The first call is the one the model plans under that text. The
  experiment measures the call under that mismatch.
- The comparison with arm U and arm K of rung v6 sets two campaigns against each other. The v6
  control sat below the v5 run on the same boxes by 0.085, so drift between campaigns is real, and
  the Newcombe interval ignores it.
- The optimiser settings are fixed and untuned on the live boxes. A different step or a different
  start rule could score differently.
- Power: 200 needle runs of arm H against 196 or 191 runs of the reference detect differences of
  roughly 12 percentage points or more near a hit rate of 0.8. The runs on one box are correlated,
  so the real limit is higher.
- One model, one fixture, one oracle, one effort and 20 needle boxes.

### What this campaign does not claim

- No claim about another model, another fixture, another effort or boxes beyond these 60 box
  entries.
- No claim about how the model reasons.
- No claim that a hit or a miss shows a pin to be unsafe or safe. The report makes no safety,
  certification or collision-free statement.
- No claim about speed or cost against numerical search. The sequential optimiser runs on the
  analytic oracle and arm H runs on the kernel.

### Clarification 2026-12-04: the search spends the credits the call left

The sentence in "Arm H" that the search spends 16 poses described the 300 calls of arm U in rung
v6. It was never a bound. The rule is the one stated in the same paragraph: the search spends 24
minus the credits of the call. Run 7 of box e01 was the first live run whose call held fewer than 8
scenarios (4), so its search spent 20 poses and the record shows 24 credits in all. The run
checker of the harness had bounded the search at 16 and refused that record. It now bounds the
search at 24 minus the credits of the call. No rule, setting, run order, prompt, code of the tag or
stored record changed, and the 11 records stored before this clarification stay valid.

## Amendment 2026-12-04: rung v7, replicate campaign

This amendment registers a second campaign of arm H of rung v7, the replicate. The owner commits it
before any code change for the replicate and before any replicate record exists. Its first commit is
the replicate registration time: `scripts/run_analyst_matrix_v7.py --campaign replicate` finds that
commit with `git log -S` on this heading and refuses to start without it, and the replicate report
refuses a replicate record whose `started_at` precedes it. The text above this heading, the records
of rungs v4 to v7, the page of rung v7 and the tag `eval-v7` stay unchanged. The design holds
whether or not the replicate runs. A replicate that never starts leaves no record and supports no
claim.

### The question

The v7 campaign hit 186 of 199 scored needle runs (0.935), had 0 false alarms in 100 scored
near-miss runs and hit 87 of 100 E1 positive runs. The page of rung v7 lists drift between
campaigns among its limits: the v6 control sat 0.085 below the v5 run on the same boxes. The model
samples at temperature 0.2 and the provider adds variance of its own, so a second campaign of the
identical design gives a second draw of the same experiment, and the two draws can differ. The
replicate asks whether the needle hit rate of arm H comes out within the margin of the v7 campaign.
The v7 results are known when this amendment is committed, and the limits below say what that
means.

### What stays the same

The design does not change. The replicate runs:

- the code of the annotated tag `eval-v7`, commit `0135ee587c3262e650f54a0371c7b4ba5c7edc28`, which
  all 400 v7 records name. The tag does not move.
- the system prompt (SHA-256 `49278e189933b28bb98c8e3e8f767ca2948d6c36145c6b31b26c01124a5cd7f3`),
  the optimiser settings (SHA-256 `e958e1fda0a5dabfeb91b66b800c5837b47f174618d499fda819a9514a93cc10`),
  the tool declarations and the gateway of the v7 amendment.
- the boxes of the v7 amendment: N1 (generation seed 20261206) and E1 (generation seed 20261205),
  with the file hashes and content digests of that amendment. The runs hold no seed of their own.
- model `qwen/qwen3.8-27b`, temperature 0.2, reasoning effort `low`, one agent invocation per run.
- 200 needle runs (10 per box), 100 near-miss runs (5 per box) and 100 E1 positive runs (5 per
  box): 400 runs, all of arm H.
- the metric, the counting, the causes of a not-scored run, the run checker and the intervals of the
  v7 amendment.

### What changes

- The records go to `assets/evaluation/v7/h-rep`, and the records of a dry run to a folder that ends
  in `h-rep-dry`. A record keeps the name `v7-H-<set>-<box>-run<N>`. Its `evaluation_cell` gains the
  entry `"campaign": "replicate"`, and a v7 record has no such entry.
- The runner takes the switch `--campaign replicate` (the default is `v7`). The switch selects the
  folder names, the registration heading, the campaign entry of the record and the title of the log
  blocks. The tag check, the prompt check, the run checker and the child process stay as they are.
  A run of one campaign refuses a folder that holds a record of the other campaign.
- A new report, `docs/analyst-evaluation-v7-replicate.md`, is generated by
  `scripts/make_evaluation_report_v7_replicate.py` from the records of both folders.

These changes live on `main` outside the tag.

### Runs, order and workers

The plan, its order and the sharding of the v7 amendment apply unchanged: the N1 boxes in file
order, then the E1 positive boxes, each box run index by run index. The owner starts 1 to 8 worker
processes (`--worker I --workers N`; the v7 campaign used 5). Worker I runs the planned runs whose
position in the plan is I modulo N, each with its own ledger and log in `h-rep`. Each planned run
executes once. A worker resumes after its last stored record and never overwrites one. A run that
fails is stored as not scored and is never rerun and never counts as a miss. No replicate run reads
a v7 record.

### Stopping rule and spend

The limit is 3 USD for the replicate alone. The owner sets `TOLERANCE_ARENA_SPEND_LIMIT_USD` to 3 USD
in each worker process. The runner refuses a value above 3 USD and stops before the next run when
the ledgers of all workers in `h-rep` together reach 3 USD. The ledgers in `h` do not count against
the replicate. The prices, the estimate per run and the handling of the key `GROQ_API_KEY` are those
of the v7 amendment: the key lives in the environment of the worker process, never in argv, never in
a file the repository holds and never in the output. The v7 campaign cost about 1.58 USD at the
registered prices, and the replicate should cost about the same.

### Reading

The replicate is not pooled into the v7 results. No count, rate or interval of any page adds a v7
record to a replicate record. The page of rung v7 and its records stay as they are, and
`scripts/make_evaluation_report_v7.py` refuses a record that carries the campaign entry.

The replicate report prints v7 and the replicate side by side, one block per stratum, with the
counts, the rates, the Wilson 95 percent interval of each, the difference replicate minus v7 and its
Newcombe 95 percent interval. Code chooses the sentence that states the reading from the counts
(`replication_sentence` in `scripts/analyst_eval_v7_replicate.py`), and no hand-written sentence
replaces it.

Headline reading: the needle hit rate. Let d be the hit rate of the replicate minus the hit rate of
the v7 campaign on the needle boxes, each over its scored runs. The margin is 0.10, the margin of
the v7 amendment (10 percentage points), and it applies on both sides of 0. The comparison runs on
exact fractions, so a difference of 0.10 counts as outside the margin, as a drop of 0.10 counts as
the drop in the v7 amendment.

| Counts | The report says |
|---|---|
| The absolute value of d is below 0.10 | "the needle hit rate replicates: the replicate is within the margin of the v7 campaign" |
| The absolute value of d is 0.10 or more | "the needle hit rate does not replicate: the replicate differs from the v7 campaign by the margin or more" |
| A side has no scored run | the reading is not evaluated |

Replicated means that the needle hit rates of the two campaigns differ by less than 10 percentage
points. Not replicated means that they differ by 10 points or more. Those words carry no other
meaning.

Let [L, U] be the Newcombe interval of d read to three decimals. When the sentence says
"replicates" and L is below -0.10 or U is above 0.10, it adds "the interval does not exclude a
difference of the margin or more". When the sentence says "does not replicate" and L is below 0.10
and U is above -0.10, it adds "the interval does not exclude a difference inside the margin". Every
sentence prints the counts, d and the interval.

With the v7 count of 186 of 199 and 200 scored replicate runs, the needle hit rate replicates at 167
hits or more (0.835) and does not replicate at 166 hits or fewer. With fewer scored runs the report
applies the rule to the counts it finds.

Secondary readings: the same rule, the same margin and the same sentence apply to the hit rate on
the E1 positive boxes and to the false alarm rate on the near-miss boxes (false alarms over scored
runs). The report labels them secondary, and they do not change the headline.

For the replicate counts the report prints every comparison sentence that the v7 report prints for
the v7 counts: the outcome sentences against arm U and arm K of rung v6 and arm U of rung v5, the
sentences against the sequential Bayesian optimiser and the best one-pass baseline, and the false
alarm sentence. Each follows the rules of the v7 amendment and starts with "Replicate campaign:".

### Limits

- The replicate is registered after the v7 results are known. The margin and the sentences come
  from the v7 amendment, and the replicate sets no new threshold except the two-sided reading
  above.
- The replicate repeats the model sampling and the provider on the same 60 box entries. It measures
  drift between two campaigns of one design, and it says nothing about other boxes, other models or
  another fixture.
- One replicate gives one more draw. It cannot separate the sampling of the model from the variance
  of the provider and the day.
- The margin of 0.10 around 0.935 admits a replicate hit rate down to 0.835. A replicate at that
  edge hits less often than arm K of rung v6 (165 of 191, 0.864), and the replicate report prints
  that comparison. "Replicated" does not say that the comparisons of the v7 page with arm K and with
  the sequential Bayesian optimiser hold in the replicate.
- The runs on one box are not independent, and the Wilson and Newcombe intervals treat them as
  independent.

### What this campaign does not claim

- No pooled result of the two campaigns.
- No claim from agreement or disagreement about boxes beyond these 60 entries, another model, another
  effort or another fixture.
- No claim about how the model reasons.
- No claim that a hit or a miss shows a pin to be unsafe or safe. The report makes no safety,
  certification or collision-free statement.

### Dry run

`scripts/run_analyst_matrix_v7.py --campaign replicate --dry-run` runs the whole pipeline with the
deterministic stub model of the v7 amendment. It needs no key, opens no socket and spends nothing.
Its folder must end in `h-rep-dry`, its records carry `dry_run: true`, and the replicate report
refuses a dry-run record. A dry run is evidence that the pipeline works and nothing else.
