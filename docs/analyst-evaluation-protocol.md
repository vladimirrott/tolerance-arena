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