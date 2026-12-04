# Analyst-seeded optimiser

This page registers an analysis of the stored analyst runs. The protocol below went into the repository before any simulation of it ran. The sections after the protocol will hold the results, and `scripts/make_seeded_optimizer_report.py` will write them from `assets/evaluation/seeded/results.json`.

## Protocol, registered before the simulation

### Hypothesis

If a sequential Bayesian optimiser starts from the first call of the analyst and picks the rest of its 24 evaluations from the results it has seen, it hits a violated pose in more attempts than the analyst alone and in more attempts than the same optimiser alone. The first call holds up to 8 poses that the model chose before any result existed. The model supplies a prior over where the gap is small, and the optimiser exploits what the 8 results show. The prior art is LLAMBO, where a language model warm-starts a Bayesian optimiser, and LLM-Falsifier, where the model proposes and an outside selector exploits.

Two facts are known before the registration, from `docs/analyst-baselines-adaptive.md` and `docs/analyst-v6-pose-matched.md`. On the needle boxes the analyst alone and the sequential optimiser alone are tied, and on ordinary positive boxes the optimiser alone wins. The first call of the analyst finds a violated pose in more attempts than 8 random poses or 8 Sobol poses do. The analysis is post hoc: it runs on stored records and makes no new model call. The protocol fixes the simulation, the comparisons and the sentences before any seeded number exists. Before writing it we read the first calls of the stored records to check their shape, and we counted how many of them contain a violated pose. No seeded optimiser had run.

### Data

The analysis reads the committed analyst records of three box sets. It uses the runs on positive boxes and counts a run as scored under the rule of the evaluation reports: no provider error, no rate limit, no runner error and no run with zero model calls.

| Source | Record folder | Boxes | Planned runs | Scored runs |
|---|---|---|---|---|
| v5 n1 needle, arm S | `assets/evaluation/v5/n1` | 20 | 100 | 97 |
| v5 n1 needle, arm U | `assets/evaluation/v5/n1` | 20 | 100 | 97 |
| v5 e1 positive, arm S | `assets/evaluation/v5/e1` | 20 | 100 | 96 |
| v5 e1 positive, arm U | `assets/evaluation/v5/e1` | 20 | 100 | 97 |
| v4 cell C positive | `assets/evaluation/v4/cell-C-ensemble` | 20 | 60 | 52 |

The first call of a run is the first `evaluate_scenarios` result in the trace of its record: 8 poses, each with the angle, the offset and the gap that the verifier returned. Each scored run holds 8 distinct evaluated poses in its first call. The simulation recomputes each of these gaps with the analytic oracle (`make_eval_ensemble.gap_mm`) and stops when one differs from the stored gap by more than 1e-5 mm, the kernel-versus-oracle tolerance of `src/tolerance_arena/verify.py`. It also stops when the stored verdict `violated` disagrees with the rule gap below 1.5 mm minus 1e-5 mm. The report prints how many poses differ at all, and by how much. The simulation loads no kernel, calls no model and opens no socket.

### Seeded variants

- **Seeded sequential optimiser.** The sequential Bayesian optimiser of `scripts/eval_baselines_adaptive.py` (`bo_seq`): a Gaussian process with a radial basis kernel, the kernel length chosen from 0.15, 0.3, 0.6 and 1.2 by marginal likelihood, expected improvement over 2048 scrambled Sobol candidates, one pose per step. Its 8 opening Sobol poses are replaced by the 8 recorded first-call poses with their stored gaps, and 16 adaptive evaluations follow: 24 evaluations in all. Every setting stays as the adaptive baselines page lists it. An attempt of this variant is a pair of one scored run and one candidate seed. A run uses 300 divided by the number of runs per box candidate seeds: 60 for the v5 sets and 100 for v4 cell C. Run r of a box starts at seed (r - 1) times that number, so the attempts on one box carry distinct seeds from 0 to 299, the seeds of the controls.
- **Seeded Nelder-Mead search.** A bounded Nelder-Mead search that starts from the seeded pose with the lowest stored gap (the first one in call order on a tie). The simplex holds that pose and two poses at a step of 0.25 box units along the angle and along the offset (towards the inside when the step would leave the box). Reflection, expansion, contraction and shrink follow, and every pose is clipped into the box, as in the pose log of the adaptive baselines. It spends 16 evaluations after the 8 seeded poses: 24 in all. It has no random draw, so an attempt is one scored run.

### Controls

- The same two optimisers seeded with 8 random poses and with 8 Sobol poses, 300 seeds on each positive box, which makes 6000 attempts per box set. The random poses are uniform in the box and come from a numpy stream of their own. The Sobol poses are the scrambled Sobol poses that open `bo_seq`. The Nelder-Mead search starts from the lowest gap of the 8.
- The sequential optimiser seeded with 8 Sobol poses is the sequential optimiser alone at 24 evaluations, by construction. The simulation computes it with the new code. It must reproduce the `bo_seq` count of every box in `assets/evaluation/adaptive/results.json`, and the report refuses to render when one count differs. The Nelder-Mead search seeded with 8 Sobol poses is the Nelder-Mead search alone at 24 evaluations.
- The analyst alone: the stored record of the same scored runs, with up to 24 poses and a hit when one measured verdict is `violated`. Its counts must equal the analyst counts of the adaptive baselines page.
- Reference rows without a sentence: the first call of the analyst alone, and 8 random poses and 8 Sobol poses alone, counted as hits within those 8 poses.

### Box sets, unit and metric

- Three box sets: v5 n1 needle, v5 e1 positive and v4 cell C positive. The analysis simulates positive boxes only. Arms S and U of rung v5 are separate sources, so the n1 and e1 sets give two sources each and v4 cell C gives one.
- The unit is the attempt: one scored analyst run, one pair of a scored run and a candidate seed, or one seed on one box. The report compares attempt-level rates and ignores the grouping of attempts by box and by run.
- A hit is an attempt with a violated pose among its 24 evaluations. A pose is violated when its gap is below 1.5 mm by more than 1e-5 mm, the rule of the repository (`is_hit` in `scripts/eval_baselines_adaptive.py`). The 8 seeded poses count with their stored gaps, the later poses with the oracle gaps. An attempt spends all 24 evaluations even after a hit.

### Intervals, margin and outcome rule

Every rate gets a Wilson 95% interval and every difference between the seeded optimiser and a comparator gets a Newcombe 95% interval, both as `scripts/analyst_eval_v5.py` computes them. The margin is 0.02. A difference is above the margin when the lower end of its Newcombe interval, read as printed to three decimals, is greater than 0.02. Equality does not count.

The function `outcome_sentence` in `scripts/make_seeded_optimizer_report.py` takes the counts of the seeded optimiser, of the analyst alone and of the optimiser alone, and returns one of four sentences. The sentence follows from two tests: whether the difference to the analyst alone is above the margin, and whether the difference to the optimiser alone is above the margin. After the counts and the two differences with their intervals, the sentence ends with one of these phrases, where `{name}` is `sequential Bayesian optimiser` or `Nelder-Mead search`:

1. Both tests pass: "the seeded {name} is above both the analyst alone and the {name} alone on these boxes".
2. Only the test against the optimiser alone passes: "the seeded {name} is above the {name} alone, and the data do not show it above the analyst alone".
3. Only the test against the analyst alone passes: "the seeded {name} is above the analyst alone, and the data do not show it above the {name} alone".
4. Neither test passes: "the data do not show the seeded {name} above the analyst alone or above the {name} alone".

The hypothesis holds for a source only when the first phrase appears for the seeded sequential optimiser on that source. Any other phrase leaves it unsupported there, and the page states that result as measured.

The function `prior_sentence` in the same file compares the seeded optimiser with the same optimiser seeded with 8 random poses, and returns one of three phrases:

1. The lower end of the Newcombe interval of the difference is above the margin: "the first call of the analyst gives the {name} more than 8 random poses do".
2. The upper end, read as printed, is less than minus 0.02: "8 random poses give the {name} more than the first call of the analyst does".
3. Otherwise: "the data do not separate the first call of the analyst from 8 random poses as the start of the {name}".

Both functions return a sentence that says the comparison is not evaluated when a source has no scored run. Every result on the page comes from `assets/evaluation/seeded/results.json`, which `scripts/seeded_optimizer_sim.py` writes, and no result is typed by hand.
