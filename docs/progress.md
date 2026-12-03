# Progress

Active milestone: **B0 complete on 2026-11-28. Next owner: Kiro.** Next task: CV-T09 in `.kiro/specs/clearance-verifier/tasks.md` (Kiro IDE review of the spec and the Correctness run).

Claude Code also finished issue #3 (supervised CAD worker, `arena doctor`; the issue is closed) and built the offline parts of issue #4 (a restricted Strands analyst on Groq, tested against a scripted model and a fake wire) on 2026-11-28. On 2026-11-30 the analyst moved from the assembled `strands-harness` to the core Strands SDK under community spec v1.4 (issue #28), and the owner chose one model, `qwen/qwen3.8-27b`. One live run exists (2026-12-02): it ended at the turn cap with no failure found, so issue #4 stays open until a run that ends in a `FailureAnalysis` is recorded. This repository makes no accuracy or speed claim for the analyst. Issue #27 (owner: Kiro IDE) extends the `clearance-verifier` spec to the worker, `arena doctor` and the analyst; the spec files carry a note about it.

Checkpoint commit: the commit that contains this file (`git log -1 --format=%h -- docs/progress.md`). Work went straight to `main`; there are no branches and no CI workflow. The local gates are the contract (see "Commands run"). Results below come from 2026-11-30 on the working tree that includes the v1.4 migration, unless a row or heading gives another date.

## Build machine

| Item | Value |
|---|---|
| OS | Ubuntu 26.04.1 LTS, kernel 7.0.0-43-generic (spec target is Ubuntu 24.04; not measured there) |
| Python, uv | 3.12.11, 0.13.10 |
| CAD | build123d 0.13.0 on `cadquery-ocp-novtk` 8.0.1.1.0 (`OCP.__version__` 8.0.1.1; OCP exposes no OCCT version call) |
| Libraries | pydantic 2.14.4 |
| Test tools | pytest 9.2.0, hypothesis 6.170.23, ruff 0.17.6, mypy 2.4.1 |
| Agent runtime (optional group `agents`) | strands-agents 1.68.0 (core SDK, `strands-agents[openai]`), openai 3.60.0, httpx2 2.16.2. `strands-harness` 0.6.0 belonged to this group until 2026-11-30 and is gone from `pyproject.toml` and `uv.lock`. |

## Commands run and what they printed

| Command | Result |
|---|---|
| `bash scripts/check-fast.sh` | exit 0: ruff clean, format clean (218 files), `mypy --strict` clean (54 source files), 2692 passed, 388 deselected (2026-12-03, one run on the merged tree of issues 40, 42, 7, 6, 27, 43, 44, 41, 14, 8, 30, 31, 32, 33, 45, 12, 5, 34, 46, 9, 37, 22, 52, 51, 10, 23, 13, 35 phase 1, 56, 50 and 48, plus the schema, unit, symlink, evaluation-runner and Hypothesis-deadline fixes) |
| `bash scripts/check-geometry.sh` | exit 0: 338 native tests passed (2026-12-03, one run) |
| `bash scripts/check-agents.sh` | exit 0: 437 passed (2026-12-03, one run); needs `uv sync --group agents` and fails, never skips, without it; also checks that all 3467 collected tests belong to one gate |
| `.venv/bin/python scripts/mutation_check.py --workdir <empty dir>` | 1220 mutants (21 new `LX` mutants of issue 48, 47 new `SX` mutants of issue 50, 43 new `ST` mutants of issue 56, 7 new `EM` mutants of issue 35 and its runner fixes, 1 `CF` mutant,  27 new `FB` mutants of issue 23, 39 new `CR` mutants of issue 13, 66 new `PJ`, 44 new `AS` and 53 new `PI` mutants, 84 `FY` mutants of issue 52, 34 new `OM` mutants of issue 22, 17 new `CM` mutants of issue 37, 52 new `BS` mutants of issue 9, 22 new `FM`, `EA`, `BV` and `CS` mutants, 186 `AG` mutants, 19 `AGM` mutants, 14 `RP` mutants, 39 `MV` mutants and 405 others, including the 15 `PW` and 8 `KG` mutants, the 97 `TV`, 6 `IH` and 11 `SP` mutants and the 7 `AT`, 10 new `KH`, 16 `KF`, 17 `KP`, 8 `RQ`, 21 `YE`, 14 `RV`, 12 `TL` and 18 `MX` mutants). Full run of 2026-12-01 at 3bb0a44 over the first 273: 272 killed, 0 survived, 1 capped (`W10`), 0 invalid, 0 broken; control 1093 passed before and after. `W10` was then rescoped to one test and killed on its own in 3.5 s, and the 11 mutants added on 2026-12-02 (`F04`, `F05`, `C13` to `C16`, `AGP15` to `AGP19`) were killed in a separate run, controls clean. The 21 mutants added for issue 29 (`AGX29` to `AGX49`) were killed in a separate run on 2026-12-02, controls clean. The 25 mutants added for issue 39 (`KH01` to `KH25`) were killed in a separate run on 2026-12-02, controls clean. The 7 mutants added for issue 36 (`AT01` to `AT07`) were killed in a separate run on 2026-12-02, controls clean. The 60 mutants added for issues 23 and 13 (`FB01` to `FB22`, `CR01` to `CR38`) were killed in a separate run on 2026-12-03 on the merged tree, controls clean (314 passed before and after). The 6 mutants added with the review fixes (`FB23` to `FB27`, `CR39`) were killed in a second run, controls clean (104 passed before and after); the first run left `FB23` alive until the test gained a quote with no word after the number. The 4 `EM` mutants of issue 35 were killed in their own run on 2026-12-03 on the merged tree, controls clean (5 passed before and after). `EM05` to `EM07` (the runner fixes) and `CF01` (the Hypothesis profile) were killed in their own runs, controls clean (17 to 24 passed before and after). The 43 `ST` mutants of issue 56 were killed in one run on 2026-12-03 on the merged tree: `mutants: 43  KILLED=43  SURVIVED=0  CAPPED=0  INVALID=0  BROKEN=0`, controls clean (107 passed before and after). No single run covers all 619 |
| `.venv/bin/python scripts/kernel_error_survey.py` | 37 angles x 25 offsets = 925 queries; largest kernel/oracle difference 8.882e-15 mm (at 70 deg, offset 0.3 mm); 8.12 s in all, about 8.8 ms per query including solid construction (one run) |
| `.venv/bin/arena verify --angle-deg 45 --offset-mm 0` | gap 2 mm, relation `separated`, `satisfied`, exit 0 |
| `.venv/bin/arena verify --angle-deg 45 --offset-mm=-1.2` | gap 0.8 mm, relation `separated`, `violated` (`clearance_below_minimum`), exit 1 |
| `.venv/bin/arena verify --angle-deg 45 --offset-mm=-0.5` | gap 1.5 mm, `indeterminate` (`within_ambiguity_band`), exit 2 |
| `.venv/bin/arena sweep --angles-deg 0,30,60,90 --offsets-mm=-1.2` | `no_failure_found`, smallest gap 8.04831268601 mm, grid-only statement, exit 0 |
| `.venv/bin/arena sweep --angles-deg 0,30,45,60,90 --offsets-mm=-1.2` | `failure_found`, 1 violated point, smallest gap 0.8 mm, exit 1 |
| `arena export-lattice` (default 91 by 49 grid) | 4459 cells in 333.816 s: 4388 `satisfied`, 70 `violated`, 1 `indeterminate`; header `input_sha256 b0ea8550906aec5a1c95a18b1c5d0220c57ec824c2a6db932625daea64b6fd8f`, file SHA-256 `d05537d30eb43136fca4f3e5667883cc404d505aa9421adfba8cc0b176179237` (2026-12-02, one run) |

Test count: 3467 collected = 2692 selected by the fast gate (2692 passed) + 338 native tests + 437 selected by the agents gate (437 passed). Each gate prints its passed count and fails below a floor (2692, 338 and 437), and `check-agents.sh` fails when a collected test belongs to no gate. The mutation harness selections are `--only '^(?!AG)'` (1015 mutants, including `AT01` to `AT07`, `OM01` to `OM34`, `FY01` to `FY84`, `PJ`, `AS`, `PI`, `FB`, `CR`, `ST`, `SX` and `LX`) and `--only '^AG'` (205 mutants, counted from the `MUTANTS` list on 2026-12-03; the earlier 433 and 186 were stale). The AG mutants need `--python` set to an interpreter that has the agents group; the default `.venv/bin/python` has it.

### The mutation check found real gaps

The harness copies the tree, applies one mutant at a time, reads the edit back and runs the tests under a time and memory cap. A capped run is its own outcome and never counts as a kill. These are the first-run results, taken from the run logs and the B0 record:

- **B0, at c2dcb01 (2026-11-28).** The first run killed 31 of 38 mutants. The seven survivors were guards that no test exercised: the `NaN` witness masked a missing non-finite check, the kernel flag was never asserted, the inclusion flag never reached a test, the fixture validity and volume checks had no tampered-solid test, the oracle's non-finite message was unchecked, and an unknown verdict in aggregation was accepted. Eight tests were added (226 total) and the full run was repeated: all 38 killed, controls passed before and after.
- **First worker batch (2026-11-28).** 39 mutants: 38 killed, 0 survived, 1 capped. The capped mutant (`W06`, the reaper never sends `SIGKILL`) left a child that ignores `SIGTERM` alive until the 300 s cap. The test child now ends itself with `SIGALRM` after 30 s, and the next batch killed `W06`.
- **First agent batch (2026-11-28).** 77 mutants: 75 killed, 2 survived (`AGT05` and `AGF12`). `AGT05` only echoed the model's own call back, which leaks nothing, so a mutant that sends `str(exc)` to the model replaced it. That is the leak the adapter exists to prevent. `AGF12` (prompt caching switched on) proved equivalent and was removed.
- **Next batch (2026-11-28).** 33 mutants: 3 survived (`C12`, `AGA01`, `AGA12`). Each got a test, and the rerun killed all three (see the defects below).
- **Full run (2026-11-28).** 235 mutants: 4 survived (`V10`, `V11`, `W18`, `AGP13`) and 1 was capped (`W10`, the query deadline replaced by an hour). The run log is the source for these counts; the run was not repeated for this file.
- **Current harness (2026-11-30).** 1220 mutants, the length of `MUTANTS` in `scripts/mutation_check.py`. 273 of them existed for the full run on 2026-12-01, and 11 came with the drift audit of 2026-12-02. The full run (tree 3bb0a44, about 2 h 10 min) killed 272, left no survivor and capped one: `W10` (the query deadline replaced by an hour) hit the 300 s cap, as it had on 2026-11-28. The cause was the harness, not the test: `W10` ran the whole suite with `--maxfail=4`, and every hang test waits out its 25 s alarm first. `W10` now runs only `test_a_query_waits_for_its_own_deadline_not_a_longer_one`, which records the timeout passed to `_receive` and fails on 3600. Run alone with `--only '^W10$'` it is killed, control passed before and after. No full run has been repeated on the rescoped harness, so the kills of those 273 rest on two runs, and the 11 later mutants on a third. The 25 `KH` mutants added for issue 39 on 2026-12-02 were killed in their own run, controls clean, and the 21 `AGX` mutants of issue 29 in another. The 7 `AT` mutants of issue 36 were killed in their own run on 2026-12-02, controls clean. The 34 `OM` mutants of issue 22 were killed in their own run on 2026-12-02, controls clean. The 84 `FY` mutants of issue 52 were killed in their own run on 2026-12-02, controls clean. The 66 `PJ`, 44 `AS` and 53 `PI` mutants of issues 51 and 10 were killed in a separate run on 2026-12-02, controls clean. The 22 `FB` mutants of issue 23 and the 38 `CR` mutants of issue 13 were killed in a separate run on 2026-12-03, controls clean.

## Supervised worker and `arena doctor` (issue 3, closed)

`arena verify` and `arena sweep` send every kernel query to one spawned worker process (`--in-process` skips it). The parent speaks JSON only, over a pipe, with a hard deadline of 10 s per query and a 30 s start-up limit. A crash, a hang, a malformed reply or a failed start becomes a `NativeQueryError` with a `worker_*` code (`worker_start_failed`, `worker_crashed`, `worker_timeout`, `worker_protocol_error`, `worker_invalid_request`, `worker_exception`, `worker_unreapable`, `worker_closed`). The result is `indeterminate` with reason code `kernel_query_failed`, the `worker_*` code sits in `native_error`, and the exit status is 2, never 0. The parent terminates, then kills, then reaps the child, and starts a fresh process and a fresh pipe for the next query. The supervisor removes the provider credentials from the environment while it starts the child. A fixture error raised in the worker reaches the verifier as a fixed message with no worker text.

`arena doctor` output on the build machine, 2026-11-30. It exits 0 when every capability works and 2 when one is missing or when nothing was checked. `arena doctor --json` prints the same facts plus a `worker` block with `start_method`, `deadline_s`, `terminate_grace_s` and `kill_wait_s`.

```text
ToleranceArena doctor
os: Linux-7.0.0-43-generic-x86_64-with-glibc2.43
python: 3.12.11
build123d: 0.13.0
cadquery-ocp-novtk: 8.0.1.1.0
ocp: 8.0.1.1
occt: not exposed by OCP
tolerance-arena: 0.1.0
worker_start_method: spawn
worker_limits: deadline_s=10.0 terminate_grace_s=2.0 kill_wait_s=2.0
capability.kernel_distance_query: ok (gap 2 mm at 45 deg and 0 mm, oracle 2 mm, difference 2.44e-15 mm)
capability.failed_query_reporting: ok (an empty shape and an invalid shape raise NativeQueryError)
capability.worker_round_trip: ok (gap 0.8 mm from process 2779765, oracle 0.8 mm, difference 3.33e-16 mm)
capability.worker_recovery: ok (fresh process 2780604 answered correctly after SIGKILL of 2779765)
measurement.worker_startup_s: 1.96719
measurement.worker_query_ms: 27.0158
measurement.worker_peak_rss_mib: 385.465
relation_policy: separated only; touching, overlap and inclusion report unknown; an invalid shape is a failed query
not_advertised: step_import, glb_export, pairs_other_than_pin_obstacle, intersection_and_containment_classification
doctor: ok
```

Each capability is checked by doing it once on the machine, so a check that raises, returns a wrong value or does not exist reads as `missing`. `worker_recovery` sends `SIGKILL` to the live worker and requires a fresh process to give the right gap.

| Measurement | Value | Conditions |
|---|---|---|
| Worker start-up (spawn, import `build123d`, ready message) | 1.54 to 1.62 s on 2026-11-28; 1.97 s on 2026-11-30 | 2026-11-28: four runs, load average about 2.8. 2026-11-30: one run, load average about 3.5. The machine was not idle either time. |
| One scenario through the worker | 5.5 to 6.8 ms on 2026-11-28; 27.0 ms on 2026-11-30 | includes solid construction and the pipe round trip. The 2026-11-30 value is one run, and nobody investigated the difference. |
| Worker peak memory | 425.4 to 425.7 MiB on 2026-11-28; 385.5 MiB on 2026-11-30 | largest `ru_maxrss` the worker reported on any reply during the doctor run |

Relation fixtures (`tests/test_relations.py`, real kernel). The kernel returns a finite gap for invalid shapes, so the adapter refuses them before measuring. The first four rows are raw kernel measurements of cylinder pairs that are not the `rotating_pin_v1` fixture. The test reads the relation from `evaluate` and takes the verdict from `classify_clearance` with `agrees=True`. Those rows show the verdict a pair would get if the oracle agreed. A real scenario with these distances would also meet the oracle comparison and, on a mismatch, report `native_reference_mismatch`. The last row is the result of `evaluate` itself.

| Fixture | Gap the kernel reports | Relation | Verdict if the oracle agreed | Reason codes |
|---|---|---|---|---|
| Separated cylinders (centres 6 mm apart, radius 2 mm) | 2 mm | `separated` | `satisfied` | none |
| Touching faces (centres 4 mm apart) | 7.3e-16 mm | `unknown` | `violated` | `clearance_below_minimum`, `relation_unclassified` |
| Overlapping solids (centres 3 mm apart) | 0 mm | `unknown` | `violated` | `clearance_below_minimum`, `relation_unclassified` |
| One solid inside the other | 0 mm, inclusion flag set | `unknown` | `violated` | `clearance_below_minimum`, `relation_unclassified` |
| Invalid shape (zero-radius cylinder) | none | `unknown` | `indeterminate` (from `evaluate`) | `kernel_query_failed` (`native_error` `invalid_shape`) |

## Strands analyst (issue 4)

Built and tested offline on the core Strands SDK. Every test uses a scripted model or a fake httpx2 transport, and a suite-wide guard fails any test that opens an internet socket, so nothing reached a provider.

- **Restricted factory.** `build_role_agent` constructs `strands.Agent` directly. It passes the three domain tools as the whole tool list and the caller's system prompt, and it sets `callback_handler=None`, a sequential tool executor, one model attempt, `load_tools_from_directory=False`, `context_manager=False`, `plugins=[]` and `session_manager=None`. The SDK adds its own structured-output tool when a run asks for a structured answer, and tests check that the model sees the three domain tools plus that one. Tests plant a hostile `AGENTS.md`, `CLAUDE.md`, skill, memory file and `tools/` directory in the working directory, and check that none of them reaches the model, that no file is written, and that a model call to any of 15 prohibited names (`shell`, `bash`, `subagent` and twelve others) runs nothing.
- **Gateway.** The model's tool arguments reach the gateway as raw parsed JSON. It rejects booleans, numeric strings, NaN, infinity, unknown keys, empty and oversized batches, charges the budget before it does any work, and returns only what `verify.evaluate` measured. The campaign outcome is derived from stored verdicts: a run that measured nothing reads `inconclusive`. A failed query stays stored and readable, and an analysis may not cite it.
- **Budgets.** In-memory shim of the spec 8.5 discovery limits: 500 credits, 4 model requests, 8 tool dispatches, 120 s, 1 invocation, batches of at most 8 scenarios. The persisted ledger belongs to the search issue.
- **Provider.** Groq through Strands' `OpenAIModel` with an injected `openai.AsyncOpenAI` client: zero client retries, no redirects and `trust_env=False` (a test sets `HTTPS_PROXY` and checks that the HTTP client is built with `trust_env=False` and no redirects). The one allowed model is `qwen/qwen3.8-27b`. A request hook runs before every send. It checks the endpoint (POST to `https://api.groq.com/openai/v1/chat/completions`), the model and the full parameter set against the approved values: temperature 0.2, `max_completion_tokens` 2000, `reasoning_format` `hidden`, `parallel_tool_calls` false, `stream` false and `reasoning_effort` (`none`, `default`, `low`, `medium` or `high`; default `low`, an untested starting choice). It refuses `logprobs`, `logit_bias`, `top_logprobs`, `prompt_cache_key`, `prompt_cache_retention`, `include_reasoning`, `n` other than 1, `messages[].name`, `messages[].reasoning_content`, `messages[].reasoning`, any parameter outside the approved set, `response_format` together with tools and a body over 64 KiB. Then it reserves one model request before the request leaves. With the default budget the fake transport saw 4 requests and the fifth was refused. With the cap set to 2 it saw 2 and the third was refused. Missing credentials turn the action off with an error that names the variables and never a value. A model id or effort outside its list turns the action off the same way before any request.
- **HTTP 429.** A 429 ends the run with status `provider_rate_limited` and error code `http_429`. The record keeps only `retry-after` and `x-ratelimit-reset-*` values that are plain durations or HTTP dates of at most 32 characters, four entries at most. The request is sent once and counted once. The run neither retries nor falls back to another model.
- **Run statuses.** Each run ends in one of `completed`, `missing_credentials`, `budget_exhausted`, `request_denied`, `cancelled`, `blocked_output`, `no_structured_output`, `unsupported_claim`, `provider_error`, `provider_rate_limited`.
- **Phrase screen.** `validate_analysis` in `agents/schemas.py` checks that every cited id belongs to a completed verifier result and that `inspect_finding` cites one. It refuses a summary when a pattern from `_CLAIM_PATTERNS` matches, ignoring case: "no failure" or "no failures" followed by "exist", "exists", "anywhere", "at all" or "can occur"; "cannot fail", "never fail" or "never fails"; "guarantee", "guarantees", "guaranteed"; "optimal", "optimum", "optimised" or "optimized"; "faster than", "quicker than", "more efficient than" or "quicker"; "superior to"; "beat" or "beats" followed by "search" within 40 characters and no full stop; "outperform", "outperforms" or "outperformed"; "better than" followed by search, sampling or optimisation (with an optional random, grid, numerical or classical before it); "certify", "certifies", "certified" or "certification"; the word "safe" unless "not ", "n't " or "never " directly precedes it; "collision" and "free" joined by spaces, hyphens or underscores; and "all" or "every" followed by scenarios, poses, cases or angles and then "pass" or "satisfy". The screen matches those phrases and nothing else. A paraphrase passes, so it is a minimal guard on advisory text and no proof.
- **Run record.** `scripts/analyst_live_run.py` writes a recording with provider, model, reasoning effort, the sampling parameters, library versions, admitted tools, result ids, usage, stop reason, rate-limit metadata, a comparison with a declared 21-point grid baseline (7 angles x 3 offsets) and a sanitised trace. The comparison states counts and gaps and claims no speed or success rate.

- **Live run (2026-12-02).** One run on the public fixture with `qwen/qwen3.8-27b` through Groq, reasoning effort `low`: status `budget_exhausted`, stop reason `limit_turns`, outcome `no_failure_found`. The model used all 4 requests (11 996 tokens in 9.98 s of active time) and 20 evaluations over 19 poses, the 4-turn cap ended the run before it emitted a `FailureAnalysis`, and it did not reach the 45 degree, offset -1.2 pose where the gap is 0.8 mm. The 21-point grid baseline does find it. An earlier run on the same day ended in `provider_error` at its second request (HTTP 400); the record carried no provider body, and two later runs did not reproduce it. The analyst record now stores the provider's HTTP status, error code and a message cut at 300 characters, so the next 400 explains itself. This is one run: it supports no accuracy, success-rate or speed claim, and it shows that the analyst can miss a failure the grid finds.

Not done: a recorded run that ends in a `FailureAnalysis`, and the trace of such a run. Issue #4 also lists a comparison of at least two Groq models. The allowlist now holds one model, so that criterion needs an owner decision. `search_failure` waits for the search issue and `propose_revision` for the repair issue.

### Defects found while building these

- **A crash read as a protocol error.** After `SIGKILL` the OCCT worker is multi-threaded: the leader sits in state Z while its threads still exit, so `Process.is_alive()` stayed true and a reset pipe was classified from that snapshot as an oversized reply. The classification now follows the exception `recv_bytes` raised, and the tests and the doctor wait for the full exit with `waitid(WNOWAIT)`.
- **Invalid shapes got confident distances.** An open shell and a zero-radius cylinder returned finite gaps. `native.measure_distance` now checks validity and refuses with `invalid_shape`.
- **A mutant that never ends.** Removing the `SIGKILL` from the reaper left a SIGTERM-ignoring test child alive, and the interpreter waited for it at exit until the 300 s cap. The child now ends itself with `SIGALRM` after 30 s, so the same mutant fails a test instead of running out the clock.
- **Survivors that exposed gaps.** The first agent batch kept `AGT05` (replaced by a stronger mutant) and `AGF12` (removed as equivalent), described above. The batch after it kept three real survivors: `arena doctor` with an empty default capability list (no test ran the command with the real checks), a pre-set cancel signal that still started a run (the SDK's own cancel check hid it, so the test now also asserts that no invocation was spent and no agent was built), and the structured-output classifier (the SDK swallows that exception while an attempts limit applies, so the test feeds the classifier the exception chain directly).

## Decisions

- **ADR-003, direct OCP query.** build123d 0.13.0 `Shape.distance_to` returns `Value()` without checking `IsDone()`. `native.measure_distance` checks completion, solution count, finiteness and sign, and raises `NativeQueryError` with a reason code.
- **Tolerances stay at the spec values.** Comparison tolerance 1e-5 mm and ambiguity band 1e-5 mm. The observed kernel error on the survey grid is 8.9e-15 mm, so the comparison tolerance sits about 10^9 above it (ratio 1.13e+09 in the 2026-11-30 survey run).
- **Added criterion CV-04.5.** A gap above 1.5 mm plus the band with an unclassified relation gives `indeterminate` (`relation_unclassified`). The first verdict table had no row for it.
- **LLM provider is Groq, with one model.** The owner chose Groq on 2026-11-28 and `.kiro/steering/tech.md` recorded it, while spec v1.3 sections 8.8, 9.4.1, 10.2 and 15.1 still named Anthropic first. Community spec v1.4 (dated 28 November 2026; adopted into `docs/community-spec.md` on 2026-11-30, sha256 `be637eba...39ff`, byte-identical to the owner's Downloads file; v1.3 was `2923ed73...1e9a`) fixes Groq as the only provider and replaces the assembled `strands-harness` with the core Strands SDK, instantiated directly with `strands.Agent`. v1.4 lists `openai/gpt-oss-120b` (default) and `openai/gpt-oss-20b`. On 2026-11-30 the owner chose the single model `qwen/qwen3.8-27b`, which supersedes that list in this repository. Groq lists it as a preview model and may retire it on short notice. The allowlist is the constant `ALLOWED_MODELS` in `provider.py`, and recorded runs replay offline. v1.4 section 8.8 uses `include_reasoning` for the gpt-oss models. The code sends `reasoning_format` `hidden` and refuses `include_reasoning`, because a code comment in `provider.py` records that Groq documents the two as exclusive and this model needs `reasoning_format`. `GROQ_API_KEY` is not set in the build environment. Groq refuses some VPN exit addresses with HTTP 403.
- **`httpx2` stays.** v1.4 names `httpx` as the HTTP layer. `openai` 3.60.0 requires `httpx2`, so the provider, the hook and the transports use `httpx2`.
- **Public name is "ToleranceArena".** The spec title says "Community Edition"; the repository drops that label so it does not suggest a paid edition.
- **AI roles (planned, nothing measured yet).** The plan makes no claim that the model finds failures faster than numerical search, and no text may make one until a benchmark measures it. The model is meant to supply what search cannot: reading a mechanism from prose (#23), proposing contributors the problem omits, such as a coating on the cylinders (#22, the headline), and choosing among allowed bindings by a design note (#16). These roles are planned. Every number still comes from the kernel and carries a result ID. A benchmark on planted cases with published raw tallies (#25) decides what the README may claim.
- **Supervisor over `multiprocessing` spawn, JSON only.** A pickle from a child is code the parent would run, and OCCT shapes cannot cross a process boundary anyway. The wire carries finite numbers only (`allow_nan=False`, NaN and Infinity rejected on read), with a size limit and strict reply validation.
- **Worker by default.** `arena verify` and `arena sweep` use the worker. `--in-process` exists for debugging and says so in its help.
- **The agent runtime is a separate install group, and the analyst is a core feature.** `strands-agents[openai]` sits in the dependency group `agents`, so the deterministic verifier installs without it. No normal command imports it, a source scan enforces that, and `scripts/check-agents.sh` fails when it is missing.
- **Outcome derived, never quoted.** The analyst's text may not set the campaign outcome. The gateway derives it from stored verifier verdicts, and the phrase screen described above refuses a summary that matches its pattern list.
- **No prompt-caching flag in the direct-SDK factory.** On 2026-11-28 the harness factory passed `caching=False`, and the request bodies with `caching=False` and `"auto"` were byte-identical, so the mutant for it (`AGF12`) was removed as equivalent. The 2026-11-30 factory has no such flag, and the request hook refuses `prompt_cache_key` and `prompt_cache_retention`.
- **Design direction (planned).** The viewer uses the open Cloudscape design system for its shell and a custom Three.js workbench, with its own tokens, IBM Plex type and live scrubbing against the real kernel. The rules live in `.kiro/steering/design.md`, which loads only for files under `web/`. The `design-taste` skill is installed at user level, pinned to commit `3218793`, and is not part of the repository.

## Known limits

- One fixture, one pair (`pin` and `obstacle`), two cylinders. Nothing else is checked.
- `relation` is `separated` only when the gap exceeds the comparison tolerance and OCCT reports no inclusion. There is no intersection or containment classifier.
- For equal-height cylinders the witness z is not unique (the kernel reports two solutions at z = 8.0). Do not read meaning into witness z.
- Measured on Ubuntu 26.04 only. The 1e-5 mm tolerance was not re-checked on another kernel build or CPU.
- Worker: the thread-count variables (`OMP_NUM_THREADS` and similar) are not set, there is no process-group supervision, and there is no cooperative stop before the first `SIGTERM`. Timings come from one machine under load.
- `verify` imports the CAD stack when it loads, so an agent process that imports the gateway also loads OCP, about 400 MiB, even though it measures through the worker. Splitting the import is a later cleanup.
- Agent: only 3 of the 5 spec tools exist. The agent runs in the parent process, and no supervised child with an IPC cancel bridge exists. The budget ledger is in memory. Groq accepted the tool schemas and the structured-output tool over four requests in one run, and rejected one earlier run with an HTTP 400 that has not reproduced. The model is a Groq preview model. One run exists, and it supports no accuracy or speed claim.
- No CI workflow. `.githooks/pre-push` runs the three gates (`check-fast.sh`, `check-geometry.sh`, `check-agents.sh`); enable with `git config core.hooksPath .githooks`.
- `tasks.md` uses Kiro-style checkboxes and requirement links, but Kiro does not document that syntax. CV-T09 confirms how the IDE reads it.
- The spec files describe checkpoint B0. They carry a note that the worker, `arena doctor` and the analyst are implemented and have no requirements in the Kiro spec workflow yet (issue #27).
- Departures from spec v1.4 in the built scope, found by the drift audit of 2026-12-02 and confirmed against the code:
  - Exit code 130 is built (an interrupt prints one stderr line, writes no JSON and keeps no partial finding). Exit code 124 is not: a worker timeout exits 2 (CV-09.2), where spec 5.4 names 124 for a hard timeout.
  - GLB export scale and orientation, an M0 item, was never validated; `arena doctor` lists `glb_export` as not advertised.
  - The kernel runs with the OCP default deflection and algorithm, and neither is recorded. The fixture's own check tolerances (1e-6 mm and 1e-9) live in `fixture.py`.
  - `arena doctor` runs two of its four checks, the kernel query and the failed-query report, in its own process with no deadline.
  - The JSON has no separate execution field. A worker timeout reads as `indeterminate`, `kernel_query_failed` and the native error `worker_timeout`. Spec M1 schedules the execution state.
  - The sweep text omits the per-point reference gap and relation (the JSON has them), and the sweep takes any angle list without stating an angular resolution.
  - Analyst: Stop is checked between tool calls, so a batch of up to 8 scenarios already running is not cut short. No admission policy reads token headroom or rate-limit headers, no attempt ID is issued per send, `evaluate_scenarios` takes no request ID, and nothing guards against OTLP telemetry (`opentelemetry-sdk` is in the lock). The record omits the provider request ID, cached and reasoning tokens and cost. No progress events exist.
- Failure analyst manifest (issue #30): spec v1.4 section 8 lists `describe_problem` for `failure_analyst`. The Strands/Groq failure analyst no longer receives that tool, and `ALLOWED_TOOL_NAMES` no longer admits it. `analyst.render_problem_message` renders the first user message from `Gateway.describe_problem({})`, so the declared box, requirement and budget limits reach the first request without a model tool call. The gateway and the Kiro MCP manifest keep `describe_problem` for the repair and Kiro roles.
  - Analyst details the spec does not list: `structured_output_attempts` is a fourth SDK cap (2), and an answer that reports no usage ends as `provider_error` with `usage_not_reported` and the analysis is dropped, where spec 8.8 says to mark usage unknown.

## Kiro credits (issue 1)

Credit request submitted by the owner about 8 hours before 2026-11-28 07:09 UTC. Review takes up to 48 business hours. Status: the owner reported on 2026-12-01 that the credits arrived; the amount is not recorded here. The rules require redeeming credit codes by 2026-12-04, and unredeemed codes expire. Check the Kiro usage dashboard for the credit amount once approved.

## Open work

Work is tracked as GitHub issues, 43 in total (41 open: Kiro IDE 14, Kiro CLI 23, owner 4): https://github.com/vladimirrott/tolerance-arena/issues. Each has an owner label (`owner:kiro-ide`, `owner:kiro-cli`, `owner:human`) and a priority. The issues of the first plan also carry a milestone and native `blocked by` links. The Kiro IDE owns the features whose requirements map to properties (typed verifier, motion and variation, search and replay, repair policy). The first IDE issue is the native spec review and Correctness run (CV-T09). On 2026-12-02 nine issues (#29 to #37) turned the first live run into a tuning and evaluation plan: a declared parameter box (#29), the problem description in the first message (#30), an analysis at the end of every run (#31), boundary-value guidance (#32), a coverage summary (#33), a pre-registered protocol and runner (#34) and the published tallies (#35) go to Kiro CLI; the `analyst-tuning` spec with its steering file (#36) and a coverage figure (#37) go to Kiro IDE. Kiro CLI implemented #29 (row K08 in `docs/KIRO_USAGE.md`); it stays open until the owner reads that record. Issue #38 reserves the final review for Kiro on amazon-ergo. Five more issues followed the same day: a stop gate (#39), a tool guard (#40), the analyst as a Kiro agent over MCP (#41), file-scoped steering with a skill and a facts hook (#42) and a Power (#43). Issue #5 (reviewer agent and verifier MCP server) moved to must, and its reviewer agent is read-only by design. The new issues go to Kiro CLI on amazon-ergo.

Issues #22 to #25 (omission analyst, prose-to-fixture, sketch input, benchmark) and #26 (design system and motion) were added after the first plan. Issues #27 and #28 were added on 2026-11-30. Issue #27 (owner: Kiro IDE) extends the `clearance-verifier` spec to the worker, doctor and analyst, and the IDE writes requirements CV-11 to CV-13 there. Issue #28 (owner: Kiro CLI) tracks the move to the core Strands SDK. The code is committed and the full mutation run is what remains. Issue #3 is closed: it meets its four acceptance criteria and has its proof in this file. Issue #4 (owner: Kiro CLI) is open: it is built and tested offline and waits for the live run. On 2026-12-01 the owner reassigned ten issues by what each tool does well. Kiro IDE took #11, #23, #24 and #26 (web files, images, specs with properties). Kiro CLI took #4, #16, #17, #18, #22 and #28 (terminal runs, deploy, release). #4 and #28 can start now. The others wait on the Kiro IDE chain (#7 to #10) or on #4.

## Kiroween rules

The owner pasted the official rules on 2026-11-28. Facts taken from them: submission closes 2026-12-04 14:00 PT with no extensions; the credit request form closes 2026-12-01 12:00 PT and codes must be redeemed by 2026-12-04; the entry needs a functional URL that stays free until judging ends on 2027-01-29, a public GitHub repository with a detectable open source license and a root `.kiro/` directory that is not gitignored, a public YouTube video under three minutes, and a write-up on how Kiro was used. Insufficient use of Kiro leads to disqualification. Quebec, Argentina, Brazil, Italy, the Philippines, Russia, the UAE and sanctioned regions are excluded; Mexico and Romania are not on the list. The blog bonus accepts any third-party platform and requires a mention of the Kiroween 2026 hackathon.

Still to confirm by the owner: the Kiro features and models available in the owner's region, and the credit approval (issue 1).
## Search, ledger, evidence and replay (issue 9)

Added on 2026-12-02 by Kiro IDE 1.5.49 on amazon-ergo, baseline 336b245, offline except `gh issue view 9`. New modules `ledger.py`, `search.py`, `evidence.py` and `replay.py`, commands `arena search` and `arena replay`, spec `.kiro/specs/search-replay/`, six test files and 52 `BS` mutants. Counts below are from the final tree.

| Command | Result |
|---|---|
| `bash scripts/check-fast.sh` | exit 0: `OK check-fast: 1441 tests passed, no native query issued` |
| `bash scripts/check-geometry.sh` | exit 0: `OK check-geometry: 191 native tests passed` |
| `bash scripts/check-agents.sh` | exit 0: `OK check-agents: 346 tests passed; all 1983 collected tests belong to a gate` |
| `.venv/bin/python scripts/mutation_check.py --workdir runs/mut_9 --only 'BS[0-9]+' --python "$PWD/.venv/bin/python"` | `mutants: 52  KILLED=52  SURVIVED=0  CAPPED=0  INVALID=0  BROKEN=0`, `RESULT: every mutant killed, controls clean`, control 128 passed before and after |
| `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_ledger.py tests/test_search.py tests/test_evidence.py tests/test_replay.py -k property` | `4 passed, 119 deselected in 7.28s` |
| `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_search_native.py tests/test_replay_native.py -k property` | `2 passed, 6 deselected in 23.12s` |

Test count: 1983 collected = 1442 selected by the fast gate (1441 passed, 1 xfailed) + 191 native tests + 350 selected by the agents gate (346 passed, 4 xfailed). Floors: 1441, 191 and 346. The 128 new fast tests are 24 ledger, 69 search, 7 evidence and 28 replay; the 8 new native tests are 6 search and 2 replay. `numpy==2.5.5` and `scipy==1.18.1` are direct dependencies and were already locked through build123d; `uv lock --offline` updated only the project entry.

Search evidence: `arena search --spec runs/issue9_demo/mechanism.yaml --budget 12 --seed 42 --output runs/issue9_demo/bundle` printed `conclusion: failure_found`, `angle_deg=45 offset_mm=-1.2 native_gap_mm=0.8 verdict=violated`, `latency_s: 4.396723`, exit 1, and wrote the eight bundle files. Seeded real-kernel latency over seeds 1, 2 and 3 was 0.239934, 0.253542 and 0.222854 s at 12 credits and 12 native queries, each `failure_found`. `arena replay runs/issue9_demo/bundle` in a fresh process printed `replay: match`, `stored_verdict: violated`, `replayed_verdict: violated`, `distance_difference_mm: 0.0`, `numerical_match: true`, exit 1. The native subprocess blocked internet sockets and printed `agent_runtime: not imported`.

One real failure: a 12-credit differential-evolution search first exited 2 with `RuntimeError: The map-like callable must be of the form f(func, iterable)`. SciPy wraps a `BudgetExhausted` raised during the initial population. The new unwrap is tested and killed by BS52. The issue makes no AI-advantage claim.

## Web viewer (issue 49)

2026-12-02, Kiro IDE 1.5.49, model amazon-ergo. `web/` holds the static React, TypeScript and Three.js viewer with a Cloudscape shell, the typed manifest parser, the matrix-only placement and the nominal pose from `arena export-meshes`. `.kiro/specs/web-viewer/` holds the spec and `scripts/check-web.sh` is the web gate: `OK check-web: 45 tests passed, typecheck and build clean`. The Python gates are unchanged: 1436 fast, 190 geometry and 411 agents tests, all 2037 collected tests in a gate. Record: K34 in `docs/KIRO_USAGE.md`.


## Assembly families (issue 52)

Implemented outside Kiro (no Kiro session produced this code). Three mechanism families (`hinged-flap-post`, `sliding-block-post`, `lever-stop`) with closed-form reference distances in `src/tolerance_arena/assembly/`; the kernel agrees with the references within 1e-6 mm on every sampled pose (largest difference 2.1e-14 mm). The evidence log is `docs/assembly-log/families.md` and the pose tables are in `docs/assembly-families.md`.

## Repair policy (issue 10)
Added on 2026-12-02 by Kiro IDE 1.5.49 on amazon-ergo, baseline d9c7e9c, offline except two timed-out `gh issue view 10` attempts; the owner supplied the issue text. New `src/tolerance_arena/repair_policy.py`, `tests/test_repair_policy.py`, spec `.kiro/specs/repair-policy/` and 53 `PI` mutants. The module is the offline M6 contract: one allowed binding by default and at most three declared, each with its own range; the policy hash covers the requirement, motion and uncertainty bounds, allowed bindings, frozen validation cases and design note; the design-revision hash covers the geometry edit only; `proposal_scope` exposes only allowed bindings and ranges; candidate validation rejects stale identity, policy tampering, undeclared bindings, out-of-range values and no-change edits; apply and undo preserve the original revision, file digests and evidence. No AI proposal, comparison run, CLI command or API route.
| Command | Result |
|---|---|
| `bash scripts/check-fast.sh` | exit 0: `OK check-fast: 1605 tests passed, no native query issued` |
| `bash scripts/check-geometry.sh` | exit 0: `OK check-geometry: 198 native tests passed` |
| `bash scripts/check-agents.sh` | exit 0: `OK check-agents: 411 tests passed; all 2214 collected tests belong to a gate` |
| `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_repair_policy.py` | `41 passed in 8.80s` |
| `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_repair_policy.py -k property` | `8 passed, 33 deselected in 10.56s` |
| `.venv/bin/python scripts/mutation_check.py --workdir runs/mut_10 --only 'PI[0-9]+' --python "$PWD/.venv/bin/python"` | `mutants: 53  KILLED=53  SURVIVED=0  CAPPED=0  INVALID=0  BROKEN=0`, `RESULT: every mutant killed, controls clean`, control 41 passed before and after |
Test count: 2214 collected = 1605 selected by the fast gate + 198 native tests + 411 selected by the agents gate. `MIN_TESTS` floors unchanged at 1564, 198 and 411. The 41 new fast tests include the eight properties; no native or agents tests were added. The Correctness panel exposed no transcript to the agent in this session, so the review is recorded in `.kiro/specs/repair-policy/design.md` and `docs/KIRO_USAGE.md` row K36, not claimed as a captured panel. The first mutant run had 10 BROKEN malformed replacements and three survivors; the fixes and the removed redundant guard are recorded in K36.

## Joints and measurement (issue 51)

Implemented outside Kiro (no Kiro session produced this code). `src/tolerance_arena/assembly/pose.py` places the parts for a joint coordinate and a deviation and refuses out-of-range, non-finite and unknown input; `measure.py` measures the requirement pair in a spawned child under a 10 s deadline. The rotating pin matches `verify.measure_scenario` on 60 poses (worst difference 2.665e-14 mm) and a sliding block matches a closed form on 68 poses (worst difference 1.776e-15 mm). The evidence log is `docs/assembly-log/pose-measure.md`.

## Prose to fixture (issue 23)
Added on 2026-12-02 by Kiro IDE 1.5.49 on amazon-ergo, baseline d9c7e9c, offline except `gh issue view 23`. New modules `prose_fixture.py`, `agents/fixture_builder.py`, `agents/prompts/fixture_builder.md` and `scripts/fixture_live_run.py`, commands `arena fixture-from-prose` and `arena verify-fixture`, spec `.kiro/specs/fixture-from-prose/`, five test files and 21 `FB` mutants. Counts below are from the final tree.
| Command | Result |
|---|---|
| `bash scripts/check-fast.sh` | exit 0: `OK check-fast: 1631 tests passed, no native query issued` |
| `bash scripts/check-geometry.sh` | exit 0: `OK check-geometry: 202 native tests passed` |
| `bash scripts/check-agents.sh` | exit 0: `OK check-agents: 422 tests passed; all 2255 collected tests belong to a gate` |
| `.venv/bin/python scripts/mutation_check.py --workdir runs/mut_23 --only '^FB' --python "$PWD/.venv/bin/python"` | `mutants: 21  KILLED=21  SURVIVED=0  CAPPED=0  INVALID=0  BROKEN=0`, `RESULT: every mutant killed, controls clean`, control 82 passed before and after |
| `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_prose_fixture.py -k property` | `5 passed, 53 deselected in 1.09s` |
Test count: 2255 collected = 1631 selected by the fast gate + 202 native tests + 422 selected by the agents gate. Floors unchanged: 1564, 198 and 411. Per-file counts: `test_prose_fixture.py` 58, `test_prose_cli.py` 9, `test_prose_fixture_native.py` 4, `tests/agents/test_fixture_builder.py` 6 and `test_fixture_live_run.py` 5.
The model call is one request with no domain tools and `FixtureProposal` structured output, one model request in the budget and the existing provider admission. The target type is `models.MechanismSpec`; the proposal is an extraction record, not a second spec. `build_spec` asks for missing and ambiguous values, converts units through `units.parse_quantity`, requires an exact quote containing the stated number, and refuses unsupported units, unsupported mechanisms and instruction-like text before a model call. Real solids are measured for six dimensions, a difference over 1e-6 mm or 1e-6 deg is refused, and the echo hash is 12 hex characters over the description, the validated spec and the measured dimensions. `verify-fixture` re-measures and compares that hash before `require_verifiable`, `evaluate` and `typed_verification`; a non-nominal design is refused by the existing M1 rule. `scripts/fixture_live_run.py` reads the key only from the environment, refuses without it, removes it before CAD work, and writes an exclusive sanitized record. It is written and not run; the owner runs it.
The real-kernel echo for a complete description printed `confirmation_sha256: dbd32369d960` and `clearance verification: not run`, with spec and measured values 2, 40, 2, 8, 46 mm and 45 degrees. One surprise: the issue's literal example sentence does not state the obstacle radius or the cylinder height, so the ask-not-default rule returns two questions for it. The end-to-end echo uses a complete sentence that states both, and `design.md` records this rather than filling the values from the template. `inch` stays unsupported because `units.py` and its tests already refuse it.

## Counterexample reduction (issue 13)

Added on 2026-12-02 by Kiro IDE 1.5.49 on amazon-ergo, baseline d9c7e9c, offline except `gh issue view 13`. New module `reduce.py`, command `arena reduce`, optional bundle files `reduction.json` and `reduction-ledger.json`, spec `.kiro/specs/counterexample-reduction/` and 38 `CR` mutants. Counts below are from the final tree.

| Command | Result |
|---|---|
| `bash scripts/check-fast.sh` | exit 0: `OK check-fast: 1621 tests passed, no native query issued` |
| `bash scripts/check-geometry.sh` | exit 0: `OK check-geometry: 201 native tests passed` |
| `bash scripts/check-agents.sh` | exit 0: `OK check-agents: 411 tests passed; all 2233 collected tests belong to a gate` |
| `.venv/bin/python scripts/mutation_check.py --workdir runs/mut_13 --only 'CR[0-9]+' --python "$PWD/.venv/bin/python"` | `mutants: 38  KILLED=38  SURVIVED=0  CAPPED=0  INVALID=0  BROKEN=0`, `RESULT: every mutant killed, controls clean`, control 85 passed before and after |
| `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_reduce.py -k property` | `3 passed, 54 deselected in 5.39s` |
| `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_reduce_native.py -k property` | `1 passed, 2 deselected in 24.16s` |

Test count: 2233 collected. The fast gate selected 1621 passing tests, the geometry gate 201 and the agents gate 411. Floors stay 1564, 198 and 411. The new tests are 57 fast reduction tests and 3 native reduction tests. `reduce.py` holds the zero-anchored offset grid, `ReductionBudget`, the ledger-charged measurement loop and the fail-closed paths. `evidence.py` owns the optional reduction record and ledger, and `replay.py` accepts old bundles and hashes the optional files.

Demo: `arena search --spec runs/issue13_demo/mechanism.yaml --budget 12 --seed 42 --output runs/issue13_demo/bundle` found `angle_deg=45 offset_mm=-1.2 native_gap_mm=0.8 verdict=violated`. `arena reduce runs/issue13_demo/bundle --step-mm 0.1 --budget 12` measured 7 steps and printed `original_offset_mm: -1.2`, `reduced_offset_mm: -0.6`, `reduced_distance_mm: 1.4`, `reduced_verdict: violated`, `next_smaller_offset_mm: -0.5`, `next_smaller_verdict: indeterminate`, `already_minimal: false`, exit 1. `arena replay runs/issue13_demo/bundle` printed `replay: match`, `stored_distance_mm: 1.3999999999999948`, `replayed_distance_mm: 1.3999999999999948`, `distance_difference_mm: 0.0`, `numerical_match: true`, exit 1.

One real defect was found by the property test during the mutation run: rounding could make a step equal the original and append it twice. The duplicate guard is restored and pinned. The first mutant batch was contaminated by a stopped background child, and one draft left CR09 `BROKEN` and CR10 `SURVIVED`; the final batch is `38/38` with clean controls.

## Live check and review fixes for issue 23 (2026-12-03)

Implemented outside Kiro (no Kiro session produced this code). The schema fix, the unit-after-number check, the symbolic-link refusal in `write_bundle`, the script detail fix and the mutants `FB23` to `FB27` and `CR39` were written on main after the merge of issues 23 and 13, test first. The live record `assets/recorded/fixture-2026-12-03-live-completed.json` is one request on Groq with no clearance verification; the 11 failed requests before the fix and the 11 successful ones after it are counted in `docs/KIRO_USAGE.md`. No claim is made about the success rate on other descriptions: the sample is one description.

## STEP sample mechanisms with a sampled reference gap (issue 56)

Implemented outside Kiro (no Kiro session produced this code). Two mechanisms, `latch-hook` (revolute) and `drawer-carriage` (prismatic), are written as STEP files under `assets/step-samples/` with a truth file each. The reference gap comes from `src/tolerance_arena/assembly/sample_truth.py`, which samples both surfaces and does not call the kernel's distance query, so the kernel can be checked against it. `scripts/make_step_samples.py` regenerates all four files; `docs/assembly-step-samples.md` states the method and the error bound, and `docs/assembly-log/step-samples.md` holds the evidence. The 43 `ST` mutants were killed on the merged tree (see the mutation row above). Gates on the merged tree: 2323 fast, 303 native, 437 agents tests.

## STEP assembly loader (issue 50)

Written in a Kiro CLI session (K39, evidence in `docs/KIRO_USAGE.md`) and integrated onto main as one net diff. A sidecar YAML file pins each STEP file by SHA-256 and declares one joint, one deviation and one requirement; `arena assembly validate` turns it into the typed `Assembly` or refuses it and names the field, and `arena assembly inspect FILE.step` prints what a STEP file holds. Neither command measures a clearance or moves a part. The schema and its refusals are in `docs/assembly-sidecar.md`, the samples in `fixtures/assembly/`.

| Command | Result |
|---|---|
| `bash scripts/check-fast.sh` | `OK check-fast: 2649 tests passed, no native query issued`; format clean (215 files), `mypy --strict` clean (53 source files) |
| `bash scripts/check-geometry.sh` | `OK check-geometry: 334 native tests passed` |
| `bash scripts/check-agents.sh` | `OK check-agents: 437 tests passed; all 3420 collected tests belong to a gate` |
| `.venv/bin/python scripts/mutation_check.py --workdir <empty dir> --only '^SX' --python "$PWD/.venv/bin/python"` | 44 `SX` mutants, all killed. They ran in four parts (`SX01` to `SX05`, then 14, 13 and 12 more), each with `control before: PASS (927 passed)` and the same after. Three mutants (`SX13`, `SX25`, `SX26`) hit the 300 s cap while other runs shared the machine; run alone they ended `mutants: 3  KILLED=3  SURVIVED=0  CAPPED=0  INVALID=0  BROKEN=0` and `RESULT: every mutant killed, controls clean` |

Test count: 3420 collected = 2649 fast + 334 native + 437 agents. The floors in `check-fast.sh` and `check-geometry.sh` rise from 2323 and 303 to 2649 and 334; `check-agents.sh` stays at 437. The 45th mutant the session wrote (`SX44`, `allow_nan=False` in the JSON output) was removed: `_finite` turns every non-finite solid value into `null` first, so no input reaches that guard, and the guard stays in the code.

Post-merge fix to the validate text output (implemented outside Kiro): the assembly id, the sidecar file name in the source line and each part file name now pass through `printable_ascii`, so a file name holding an escape sequence no longer reaches the terminal (the JSON output was already safe). Two tests drive it with an escape byte in a part file name and in the sidecar file name. Mutants `SX46` to `SX48` cover the three fields: `mutants: 3  KILLED=3  SURVIVED=0  CAPPED=0  INVALID=0  BROKEN=0`, `RESULT: every mutant killed, controls clean`, control 929 passed before and after.
