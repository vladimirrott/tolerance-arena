# Requirements Document

## Introduction

M3 is bounded search, a persisted credit ledger, a counterexample evidence bundle and offline
replay. A seeded search measures candidate poses with the same verifier as every other command,
confirms a candidate violation with a fresh query, and exports it with its frozen problem and
replay policy. A fresh process replays the stored scenario without the agent runtime, a model or a
network, and reports any numerical or verdict mismatch. The AI analyst, the viewer and
counterexample reduction are out of scope.

A search is a finite sample. It reports its evaluated scope and never proves that unevaluated
poses are safe. Credits and native kernel queries are different resources and are counted apart.

## Requirements

### Requirement SR-01: Bounded seeded search strategies

**User Story:** As an engineer, I want a bounded seeded search, so that a measured failure can be found without an unbounded run.

#### Acceptance Criteria

1. WHEN a search starts with a positive evaluation budget, an integer seed and a supported strategy THE SYSTEM SHALL evaluate deterministic nominal and boundary diagnostics first, then the selected seeded random, Sobol or SciPy differential evolution strategy, and stop when the evaluation budget or wall-time budget is reached, the strategy completes or cancellation is requested.
2. WHEN the same strategy, seed, budget and evaluator run twice THE SYSTEM SHALL propose the same candidate scenarios in the same order.
3. WHEN a search ends THE SYSTEM SHALL report its strategy, seed, budget, evaluated scope, completion reason and latency, and SHALL NOT claim AI advantage or whole-domain safety.

### Requirement SR-02: Credit ledger and separate native-query accounting

**User Story:** As a reviewer, I want every evaluation charged before it runs, so that a search cannot spend more than its budget or hide a kernel query.

#### Acceptance Criteria

1. WHEN an evaluation is requested THE SYSTEM SHALL persist a reservation of one evaluation credit before any native query and SHALL refuse the request when the credit budget is exhausted.
2. WHEN evaluations run THE SYSTEM SHALL count native queries separately from credits: a cache hit spends a credit and makes no native query, a rejected request spends neither, and a retry, confirmation query or optimizer polishing evaluation is recorded as its own entry.
3. WHEN the ledger is read after any sequence of requests THE SYSTEM SHALL show credits spent less than or equal to the budget and a native-query count equal to the number of native queries the evaluator made.

### Requirement SR-03: Cancellation, restart and terminal states

**User Story:** As an engineer, I want a stopped search to keep its findings and its spent budget, so that a restart cannot reset or repeat the accounting.

#### Acceptance Criteria

1. WHEN cancellation is requested THE SYSTEM SHALL stop before the next evaluation, keep every confirmed finding, and report the run as cancelled and inconclusive unless a confirmed finding exists.
2. WHEN a ledger is reopened THE SYSTEM SHALL validate its seal and entry sequence, recompute totals from its entries, refuse a different budget, keep spent credits and findings, and refuse new charges after a terminal state.
3. WHEN a budget is zero, negative, boolean, non-integer or non-finite THE SYSTEM SHALL reject it before any evaluation.

### Requirement SR-04: Counterexample evidence bundle

**User Story:** As a reviewer, I want a self-contained counterexample, so that the failure can be checked without the search process.

#### Acceptance Criteria

1. WHEN a confirmed violation is selected for export THE SYSTEM SHALL write `manifest.json`, `specification.json`, `design.json`, `scenario.json`, `result.json`, `counterexample.json`, `events.jsonl` and `report.md` with the frozen problem, concrete scenario, typed result, environment, algorithm, budgets, completion reason and replay policy.
2. WHEN the bundle is written THE SYSTEM SHALL record a SHA-256 hash of each evidence file in the manifest and bind the counterexample to the policy hash, design hash, scenario id and result id.
3. WHEN the selected result is not a confirmed violation THE SYSTEM SHALL refuse to write a counterexample bundle.

### Requirement SR-05: Offline replay

**User Story:** As a reviewer, I want `arena replay` to repeat the measurement offline, so that the stored verdict is checked rather than trusted.

#### Acceptance Criteria

1. WHEN `arena replay` runs in a fresh process THE SYSTEM SHALL validate the bundle, re-measure the stored scenario through the same verifier, and report the stored and replayed verdicts and distances without importing or calling the agent runtime, a model, a web server or a network socket.
2. WHEN the stored and replayed verdicts differ, or the distances differ by more than 1e-5 mm, THE SYSTEM SHALL report the mismatch and exit 2.
3. WHEN a bundle file hash, seal, policy hash, design hash, scenario id, result id or replay policy is stale or inconsistent THE SYSTEM SHALL reject the bundle before any kernel query.
4. WHEN replay matches a confirmed violation THE SYSTEM SHALL exit 1, and WHEN replay matches a satisfied result THE SYSTEM SHALL exit 0.

### Requirement SR-06: Search evidence and fixed-seed regressions

**User Story:** As a reviewer, I want fixed-seed evidence on the real fixture, so that the search claim rests on measurements.

#### Acceptance Criteria

1. WHEN a fixed-seed search runs on the registered fixture THE SYSTEM SHALL find the known 45 degree, -1.2 mm violation within the declared budget and record measured latency for several seeds without a claim of AI advantage.
2. WHEN a finding is reported THE SYSTEM SHALL re-measure it inside the declared bounds as violated before it is counted.
3. WHEN the feature is tested THE SYSTEM SHALL cover cancellation, restart reconciliation, zero and invalid budgets, exhausted searches and replay in a fresh process.

### Requirement SR-07: Offline and mutation-tested implementation

**User Story:** As a reviewer, I want the search path to stay offline and every guard exercised, so that a removed guard fails a test.

#### Acceptance Criteria

1. WHEN the search, ledger, evidence and replay tests run THE SYSTEM SHALL use no network socket, provider credential, model or web server.
2. WHEN a task is marked complete THE SYSTEM SHALL carry an `Evidence:` line with the command and the observed result.
3. WHEN a guard is added THE SYSTEM SHALL carry a mutation-check mutant with a `BS` id and a run that kills it.

## Proof

The Correctness review in `design.md`, the ordinary Hypothesis tests in `tests/test_ledger.py`,
`tests/test_search.py`, `tests/test_evidence.py`, `tests/test_replay.py`,
`tests/test_search_native.py` and `tests/test_replay_native.py`, the fresh-process replay output,
the three gates, the `BS` mutants, and `docs/KIRO_USAGE.md` row K27.