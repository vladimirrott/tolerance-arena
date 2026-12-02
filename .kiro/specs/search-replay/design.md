# Design Document

## Overview

M3 adds four modules and two commands. `ledger.py` persists evaluation credits, native queries and
findings, and reconciles them on reopen. `search.py` runs deterministic diagnostics and a seeded
random, Sobol or SciPy differential evolution strategy through one evaluator. `evidence.py` writes
the counterexample bundle. `replay.py` validates the bundle and repeats the measurement.
`cli.py` adds `arena search` and `arena replay`. No module imports the agent runtime, a web
framework or a network client.

The search uses the existing verifier. `verify.evaluate` remains the only verdict rule, and
`models.VerificationResult` remains the result contract. The search objective is a search aid
only: it is the measured gap minus the requirement in millimetres, and it never sets a verdict.

## Architecture

```mermaid
flowchart LR
    S["arena search"] --> L["ledger.py: reserve, count, persist"]
    S --> E["search.py: diagnostics, seeded, Sobol, DE"]
    E --> V["verify.evaluate: one verdict rule"]
    E --> L
    E --> C["confirmation query"]
    C --> V
    C --> L
    E --> B["evidence.py: bundle + manifest"]
    B --> R["arena replay"]
    R --> Q["replay.py: validate, re-measure, compare"]
    Q --> V
```

Covers SR-01 to SR-07. `ledger.py` imports `hashing.py` and pydantic. `search.py` imports
`ledger.py`, `verify.py` and SciPy. `evidence.py` imports `models.py`, `verify.py`, `report.py`
and `hashing.py`. `replay.py` imports `evidence.py`, `models.py` and `verify.py`. The agent
package is not imported.

## Components and interfaces

- `ledger.LedgerState`, `LedgerEntry`, `LedgerCounters`, `SearchLedger`. `SearchLedger.create(path,
  budget)`, `open(path)`, and `in_memory(budget)`. `reserve_evaluation(scenario_key, *, cache_hit,
  retry, confirmation, polishing)` persists one credit and, for a cache hit, no native query.
  `complete(seq, result)` stores the measured result. `reject(scenario_key, reason)` records a
  rejected request with no credit. `record_finding(finding)` and `set_status(status)` persist
  findings and terminal state. `counters()`, `remaining()`, `cached_result(key)` and `findings()`
  read the reconciled state. Covers SR-02 and SR-03.
- `search.SearchBudget(max_evaluations, seed, strategy, max_wall_time_s, retries, polish)`. Strict
  validation: a positive integer budget, a non-negative integer seed, a supported strategy, a
  positive finite wall time when given, and a bounded non-negative retry count. Covers SR-01 and
  SR-03.
- `search.SearchSpace.from_spec(spec)`: the single joint limits and single uncertainty bounds, with
  `scenario(angle, offset)` and `contains(scenario)`. Covers SR-01 and SR-06.
- `search.SearchEvaluator(ledger, measure, variation, retries)`: validates and keys a scenario,
  checks the cache, reserves a credit, calls the injected measure exactly once per native entry,
  retries a failed query up to the declared limit, and confirms a violation with a fresh
  cache-bypassing query. `native_calls` counts the calls it made, for comparison with the ledger.
  Covers SR-02 and SR-06.
- `search.run_search(budget, space, ledger, measure, should_stop, clock)`: runs diagnostics, then
  the strategy, then optional polishing for differential evolution. It returns a `SearchOutcome`
  with status, conclusion, counts, findings, proposed scenarios, latency, scope statement and
  events. Covers SR-01, SR-03 and SR-06.
- `evidence.write_bundle(directory, spec, scenario_document, clearance, outcome, command)`:
  writes the eight files, records the manifest hashes and replay policy, and refuses a result that
  is not a confirmed violation. `evidence.typed_verification(spec, scenario, clearance)` builds the
  same `VerificationResult` as `arena verify --spec`. Covers SR-04.
- `replay.load_bundle(path)` and `replay.replay_bundle(path, measure)`: validate file hashes,
  seals, the frozen specification and design, the scenario and result bindings, and the replay
  policy, then re-measure and compare. `ReplayComparison` carries the stored and replayed verdicts
  and distances, the difference and the 1e-5 mm tolerance. Covers SR-05.
- `cli._search` and `cli._replay`: `arena search --spec ... --budget ... --seed ... [--strategy
  seeded|sobol|differential-evolution] [--output DIR] [--json] [--in-process]` and `arena replay
  BUNDLE [--json] [--in-process]`. A cancelled search exits 130, a confirmed violation exits 1, a
  match with a satisfied result exits 0, and invalid input, a mismatch or an inconclusive result
  exits 2. Covers SR-01, SR-04, SR-05 and SR-06.

## Data models

`LedgerEntry` is one persisted request: sequence number, kind (`evaluation`, `rejected`, `finding`
or `status`), scenario key, credits (0 or 1), native queries (0 or 1), cache-hit, retry,
confirmation and polishing flags, the measured result when complete, and a short detail. The
entry sequence is contiguous from 1. `LedgerState` holds the schema version, budget, entries,
findings, terminal status and a canonical SHA-256 seal over all of it. Loading recomputes the
counters from the entries and rejects a bad seal, a gap, a repeated sequence, an entry that spends
a credit without a reservation, or a budget that differs from the file.

The accounting policy is explicit:

- A candidate or confirmation request reserves one credit before any native call.
- A cache hit reserves one credit, makes no native query and returns the stored result.
- A rejected request records no credit and no native query.
- A retry, a confirmation and a polishing evaluation each reserve one credit and one native query
  when they call the kernel.
- A reservation is never refunded. A query that failed still spent its credit and its native call.
- A terminal state (`completed`, `exhausted`, `cancelled`) refuses every new charge.

`SearchOutcome` holds `strategy`, `seed`, `budget`, `status`, `stop_reason`, `execution`,
`conclusion`, `evaluations`, the separate counters, `findings`, the proposed candidate scenarios,
`latency_s`, `scope_statement`, `sequence` and `events`. A finding holds the scenario, the first
violated result and the independent confirmation result. A finding exists only when both
measurements are violated inside the declared bounds.

The bundle uses the section 5.3 layout this build can produce: canonical JSON for
`specification.json`, `design.json`, `scenario.json`, `result.json` and `counterexample.json`,
JSON lines for `events.jsonl`, a canonical `manifest.json`, and the Markdown report from
`report.py`. `counterexample.json` carries the replay policy: command, template identity, policy
and design hashes, scenario and result ids, expected verdict and distance, the 1e-5 mm replay
tolerance, the 1.5 mm requirement, the 1e-5 mm oracle tolerance and the 1e-5 mm ambiguity band.
The manifest carries the environment from `verify.environment()`, the algorithm and sequence
details, the budget and counters, the completion reason, and the SHA-256 of every other file.

Replay validates in this order, before a kernel query: manifest schema and file hashes, the
specification and design seals, the scenario seal and its policy and design bindings, the result
seal and its scenario, policy and design bindings, the counterexample seal and references, the
replay policy against the registered fixture and current numerical settings, and
`require_verifiable`. A bundle that fails any check is stale or tampered and is rejected. Replay
then measures the stored scenario and compares the verdict exactly and the distance within
1e-5 mm. The replayed result is never substituted for the stored one.

## Correctness properties

Written for the Kiro IDE Correctness workflow and reviewed in this session. Each property has an
ordinary Hypothesis test outside Kiro.

**Property 1: Credits spent never exceed the budget.** For any positive budget and any sequence of
reservations, cache hits, rejections and terminal transitions, the persisted credit total is at
most the budget, and a reservation that would exceed it is refused without a native query.
**Validates: Requirements SR-02, SR-03**

**Property 2: The ledger query count equals the native queries made.** For any mix of candidate
evaluations, cache hits, rejected requests, retries, confirmations and polishing evaluations, the
ledger native-query total equals the evaluator's count of calls to the measure function.
**Validates: Requirement SR-02**

**Property 3: Every reported finding re-measures as violated inside the bounds.** For any seed,
budget and strategy, every finding's scenario lies inside the declared joint and uncertainty
bounds, and a fresh measurement of that scenario is `violated`. **Validates: Requirements SR-01,
SR-06**

**Property 4: Replay reproduces verdict and distances.** For any bundle written from a real
measurement, a fresh-process replay returns the stored verdict and a distance within 1e-5 mm.
**Validates: Requirement SR-05**

**Property 5: A tampered bundle is rejected.** For any change to a bundle file, a seal, a manifest
hash or a cross-reference, loading raises before the verifier is called. **Validates: Requirement
SR-05**

**Property 6: An exhausted or cancelled search keeps its findings.** For any stop point after a
confirmed finding, the outcome and the reopened ledger still contain that finding and its spent
credits. **Validates: Requirement SR-03**

**Property 7: One seed gives one candidate sequence.** For any strategy, seed and budget, two runs
with the same evaluator propose the same candidate scenarios in the same order. **Validates:
Requirement SR-01**

**Property 8: Invalid budgets are refused before work.** For any zero, negative, boolean,
non-integer or non-finite budget, construction raises and no ledger entry or native query exists.
**Validates: Requirements SR-01, SR-03**

### Correctness review

Reviewed in Kiro IDE 1.5.49 on 2026-12-02 (issue 9). The six candidate properties in the issue
map to properties 1, 2, 3, 4, 5 and 6. Kept all six. Added properties 7 and 8 because the
acceptance criteria also require a reproducible seed and refusal of zero or invalid budgets.
Property 2 is stated over the evaluator's own call counter, not over ledger entries, so a cache
hit cannot make the two counts agree by construction. Property 3 requires the confirmation query,
so a violation that a second measurement does not reproduce is not a finding. Property 5 covers
both byte changes and a fully resealed but inconsistent bundle, because a hash alone cannot detect
an attacker who rewrites the manifest. Property 6 covers both the in-memory outcome and the
reopened ledger, so a restart cannot drop a finding.

## Testing strategy

- `tests/test_ledger.py` (fast): strict budgets, reserve-before-query, cache hits, rejected
  requests, retries, confirmations, polishing, terminal states, seal and sequence validation,
  restart reconciliation, and properties 1 and 8.
- `tests/test_search.py` (fast): diagnostics, the three strategies, seed reproducibility, budget
  exhaustion, cancellation, findings and confirmation, latency over seeds, the evaluator call
  count, and properties 2, 3, 6 and 7 with an injected perfect kernel.
- `tests/test_evidence.py` (fast): the eight files, manifest hashes, replay policy, typed result
  bindings, refusal of a non-violated result, and property 5.
- `tests/test_replay.py` (fast): matching replay, numerical mismatch, verdict mismatch, tampered
  files, stale replay policy, stale specification and the no-agent-import check.
- `tests/test_search_native.py` (native): fixed-seed and Sobol and differential evolution runs on
  the real kernel, latency over several seeds, and re-measurement of every finding.
- `tests/test_replay_native.py` (native): a fresh-process `arena replay` on a real bundle, with a
  socket guard and an assertion that no agent runtime module is imported, plus property 4.
- `tests/test_repo_contract.py`: the new spec directory is part of the required spec set.
- Mutation check: `BS` mutants in `scripts/mutation_check.py`, run with `--only 'BS[0-9]+'`.

## Decisions

- One credit is one requested evaluation, including a cache hit. A rejected invalid request is
  counted but spends nothing. A native query is counted only when the evaluator calls the measure
  function. This keeps the two resources independent and makes a restart unable to reset either.
- Diagnostics are derived from the declared bounds: the midpoint, each lower and upper value with
  the other at its midpoint, and the four corners. On the fixture this includes the known adverse
  45 degree, -1.2 mm boundary case, so a fixed-seed run finds it before the stochastic phase.
  Stochastic strategies are still exercised and tested on their own.
- A violation is confirmed by a fresh query that bypasses the cache. A candidate whose
  confirmation is not violated is not a finding, and the run reports the conflict as
  inconclusive rather than as a failure.
- Differential evolution uses SciPy with `polish=False`, then an explicit bounded
  `scipy.optimize.minimize` Nelder-Mead phase tagged as polishing. Every polishing call passes
  through the same evaluator and ledger, so polishing cannot escape the budget.
- The search objective is the measured gap minus 1.5 mm. A failed or indeterminate query gets a
  large positive score and is never rewarded as a discovery. The verdict always comes from
  `verify.evaluate`.
- `arena replay` uses the stored frozen specification. It rejects a bundle whose replay policy
  does not match the registered template and the current 1.5 mm, 1e-5 mm and 1e-5 mm settings, so
  a resealed bundle cannot move a bound or a tolerance.
- No requirement, bound or tolerance changes. The 1.5 mm requirement, the 1e-5 mm comparison
  tolerance, the 1e-5 mm ambiguity band and the 1e-5 mm replay tolerance keep their values.