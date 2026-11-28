# Progress

Active milestone: **B0 complete on 2026-11-28. Next owner: Kiro.** Next task: CV-T09 in `.kiro/specs/clearance-verifier/tasks.md` (Kiro IDE review of the spec and the Correctness run).

Claude Code has also finished the unblocked parts of issue #3 (supervised CAD worker, `arena doctor`) and built the offline parts of issue #4 (a restricted Strands analyst on Groq, tested against a scripted model and a fake wire). Issue #4 stays open: its live run, two-model comparison and recorded trace need the owner's `GROQ_API_KEY`.

Checkpoint commit: the commit that contains this file (`git log -1 --format=%h -- docs/progress.md`). Work went straight to `main`; there are no branches and no CI workflow. The local gates are the contract (see "Commands run").

## Build machine

| Item | Value |
|---|---|
| OS | Ubuntu 26.04.1 LTS, kernel 7.0.0-43-generic (spec target is Ubuntu 24.04; not measured there) |
| Python, uv | 3.12.11, 0.13.10 |
| CAD | build123d 0.13.0 on `cadquery-ocp-novtk` 8.0.1.1.0 (`OCP.__version__` 8.0.1.1; OCP exposes no OCCT version call) |
| Libraries | pydantic 2.14.4 |
| Test tools | pytest 9.2.0, hypothesis 6.170.23, ruff 0.17.6 |
| Agent runtime (optional group `agents`) | strands-agents 1.68.0, strands-harness 0.6.0, openai 3.60.0, httpx2 2.16.2. Both Strands pins from the spec resolve and install on Python 3.12.11. |

## Commands run and what they printed

| Command | Result |
|---|---|
| `bash scripts/check-fast.sh` | exit 0: ruff clean, format clean, 385 passed, 206 deselected |
| `bash scripts/check-geometry.sh` | exit 0: 112 native tests passed (about 55 s) |
| `bash scripts/check-agents.sh` | exit 0: 94 passed (about 10 s); needs `uv sync --group agents` and fails, never skips, without it |
| `.venv/bin/python scripts/mutation_check.py --workdir <empty dir> --only '^(?!AG)'` | 89 mutants, 89 killed in the latest run of each; controls passed before and after every run |
| `.venv/bin/python scripts/mutation_check.py --workdir <empty dir> --only '^AG'` | 93 mutants, 93 killed in the latest run of each (run with `--python` set to an interpreter that has the agents group); controls passed before and after every run |
| `.venv/bin/python scripts/kernel_error_survey.py` | 37 angles x 25 offsets = 925 queries; largest kernel/oracle difference 8.882e-15 mm; about 8.8 ms per query including solid construction |
| `.venv/bin/arena verify --angle-deg 45 --offset-mm 0` | gap 2 mm, `satisfied`, exit 0 |
| `.venv/bin/arena verify --angle-deg 45 --offset-mm=-1.2` | gap 0.8 mm, `violated`, exit 1 |
| `.venv/bin/arena verify --angle-deg 45 --offset-mm=-0.5` | `indeterminate` (`within_ambiguity_band`), exit 2 (covered by a test) |
| `.venv/bin/arena sweep --angles-deg 0,30,60,90 --offsets-mm=-1.2` | `no_failure_found`, smallest gap about 8.05 mm, grid-only statement, exit 0 (covered by a test) |
| the same sweep with 45 added | `failure_found`, smallest gap 0.8 mm, exit 1 (covered by a test) |

Test count: 591 (385 fast, 112 that issue a native kernel query, 94 that need the agent runtime). Each gate prints its own count, and each refuses to pass when it selects zero tests.

### The mutation check found real gaps

The first run killed 31 of 38 mutants. The seven survivors were guards that no test exercised: the `NaN` witness masked a missing non-finite check, the kernel flag was never asserted, the inclusion flag never reached a test, the fixture validity and volume checks had no tampered-solid test, the oracle's non-finite message was unchecked, and an unknown verdict in aggregation was accepted. Eight tests were added (226 total) and the full run was repeated: all 38 killed.

## Supervised worker and `arena doctor` (issue 3)

`arena verify` and `arena sweep` now send every kernel query to one spawned worker process (`--in-process` skips it). The parent speaks JSON only, over a pipe, with a hard deadline of 10 s. A crash, a hang, a malformed reply or a failed start becomes a `NativeQueryError` with a `worker_*` reason code, so the verdict is `indeterminate` and the exit status is 2, never 0. The parent terminates, then kills, then reaps the child, and starts a fresh process and a fresh pipe for the next query.

`arena doctor` output on the build machine (it exits 0 when every capability works and 2 when one is missing or when nothing was checked):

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
capability.worker_round_trip: ok (gap 0.8 mm from process 954629, oracle 0.8 mm, difference 3.33e-16 mm)
capability.worker_recovery: ok (fresh process 954685 answered correctly after SIGKILL of 954629)
measurement.worker_startup_s: 1.54112
measurement.worker_query_ms: 6.02593
measurement.worker_peak_rss_mib: 425.531
relation_policy: separated only; touching, overlap and inclusion report unknown; an invalid shape is a failed query
not_advertised: step_import, glb_export, pairs_other_than_pin_obstacle, intersection_and_containment_classification
doctor: ok
```

Each capability is checked by doing it once on the machine, so a check that raises, returns a wrong value or does not exist reads as `missing`. `worker_recovery` sends `SIGKILL` to the live worker and requires a fresh process to answer correctly.

| Measurement | Value | Conditions |
|---|---|---|
| Worker start-up (spawn, import `build123d`, ready message) | 1.54 to 1.62 s | one machine, four runs, load average about 2.8 (not idle) |
| One scenario through the worker | 5.5 to 6.8 ms | includes solid construction and the pipe round trip |
| Worker peak memory | 425.4 to 425.7 MiB | largest `ru_maxrss` the worker reported on any reply during the doctor run |

Relation fixtures (`tests/test_relations.py`, real kernel). The kernel answers confidently for invalid shapes, so the adapter refuses them before measuring.

| Fixture | Gap the kernel reports | Relation | Verdict | Reason codes |
|---|---|---|---|---|
| Separated cylinders | above 1.5 mm | `separated` | `satisfied` | none |
| Touching faces | about 7e-16 mm | `unknown` | `violated` | `clearance_below_minimum`, `relation_unclassified` |
| Overlapping solids | 0 mm | `unknown` | `violated` | `clearance_below_minimum`, `relation_unclassified` |
| One solid inside the other | 0 mm, inclusion flag set | `unknown` | `violated` | `clearance_below_minimum`, `relation_unclassified` |
| Invalid shape (open shell, zero-radius cylinder) | none | `unknown` | `indeterminate` | `kernel_query_failed` (`native_error` `invalid_shape`) |

## Strands analyst (issue 4)

Built and tested offline. Every test uses a scripted model or a fake httpx2 transport, so nothing reached a provider.

- **Restricted factory.** `create_harness` ships shell, file, web and subagent tools, sessions, skills and memory. The factory turns every one off, replaces the system prompt, and admits only `describe_problem`, `evaluate_scenarios` and `read_evidence`. Tests plant a hostile `AGENTS.md`, `CLAUDE.md`, skill, memory file and `tools/` directory in the working directory, and check that none of them reaches the model, that no file is written, and that a model call to `shell`, `bash`, `subagent` and twelve other names runs nothing.
- **Gateway.** The model's tool arguments reach the gateway as raw parsed JSON. It rejects booleans, numeric strings, NaN, infinity, unknown keys, empty and oversized batches, charges the budget before it does any work, and returns only what `verify.evaluate` measured. The campaign outcome is derived from stored verdicts: a run that measured nothing reads `inconclusive`.
- **Budgets.** In-memory shim of the spec 8.5 discovery limits: 500 credits, 4 model requests, 8 tool dispatches, 120 s, 1 invocation. The persisted ledger belongs to the search issue.
- **Provider.** Groq through Strands' `OpenAIModel` with zero client retries and no redirects. A request hook checks the endpoint, refuses `logprobs`, `logit_bias`, `top_logprobs`, `n` other than 1, `messages[].name` and `reasoning_content`, and reserves one model request before the request is sent. With the cap set to 2, the fake transport saw exactly 2 requests and the third was refused. Missing credentials turn the action off with an error that names the variables and never a value.
- **Run record.** `scripts/analyst_live_run.py` writes a recording with provider, model, library versions, admitted tools, result ids, usage, stop reason, a comparison with a declared 21-point grid baseline and a sanitised trace. The comparison states counts and gaps and claims no speed or success rate.

Not done: the live run on the public fixture, the comparison of at least two Groq models, and the recorded trace. They need `GROQ_API_KEY` and `TOLERANCE_ARENA_MODEL_ID` from the owner. `search_failure` waits for the search issue and `propose_revision` for the repair issue.

### Defects found while building these

- **A crash read as a protocol error.** After `SIGKILL` the OCCT worker is multi-threaded: the leader sits in state Z while its threads still exit, so `Process.is_alive()` stayed true and a reset pipe was classified from that snapshot as an oversized reply. The classification now follows the exception `recv_bytes` raised, and the tests and the doctor wait for the full exit with `waitid(WNOWAIT)`.
- **Invalid shapes got confident distances.** An open shell and a zero-radius cylinder returned finite gaps. `native.measure_distance` now checks validity and refuses with `invalid_shape`.
- **A mutant that never ends.** Removing the `SIGKILL` from the reaper left a SIGTERM-ignoring test child alive, and the interpreter waited for it at exit until the 300 s cap. The child now ends itself with `SIGALRM` after 30 s, so the same mutant fails a test instead of running out the clock.
- **A survivor that was right to survive, and three that were not.** The first agent mutant run kept one survivor in the tool adapter, a mutant that only echoed the model's own call back, which leaks nothing. It was replaced by a mutant that sends `str(exc)` to the model, the leak the adapter exists to prevent, and a test kills it. The last batch kept three real survivors: `arena doctor` with an empty default capability list (no test ran the command with the real checks), a pre-set cancel signal that still started a run (the SDK's own cancel check hid it, so the test now also asserts no invocation was spent and no agent was built), and the structured-output classifier (the SDK swallows that exception while an attempts limit applies, so the test feeds the classifier the exception chain directly).

## Decisions

- **ADR-003, direct OCP query.** build123d 0.13.0 `Shape.distance_to` returns `Value()` without checking `IsDone()`. `native.measure_distance` checks completion, solution count, finiteness and sign, and raises `NativeQueryError` with a reason code.
- **Tolerances stay at the spec values.** Comparison tolerance 1e-5 mm and ambiguity band 1e-5 mm. The observed kernel error on the survey grid is 8.9e-15 mm, so the comparison tolerance sits about 10^9 above it.
- **Added criterion CV-04.5.** A gap above 1.5 mm plus the band with an unclassified relation gives `indeterminate` (`relation_unclassified`). The first verdict table had no row for it.
- **LLM provider is Groq** (owner decision, 2026-11-28), recorded in `.kiro/steering/tech.md`. Spec sections 8.8, 9.4.1, 10.2 and 15.1 still say Anthropic first and need a text revision. `GROQ_API_KEY` was not set in the build environment. Groq refuses some VPN exit addresses with HTTP 403.
- **Public name is "ToleranceArena".** The spec title says "Community Edition"; the repository drops that label so it does not suggest a paid edition.
- **AI roles (planned, nothing measured yet).** The model does not find failures faster than numerical search, and no text may say it does. It supplies what search cannot: reading a mechanism from prose (#23), proposing contributors the problem omits, such as a coating on the cylinders (#22, the headline), and choosing among allowed bindings by a design note (#16). Every number still comes from the kernel and carries a result ID. A benchmark on planted cases with published raw tallies (#25) decides what the README may claim.
- **Supervisor over `multiprocessing` spawn, JSON only.** A pickle from a child is code the parent would run, and OCCT shapes cannot cross a process boundary anyway. The wire carries finite numbers only (`allow_nan=False`, NaN and Infinity rejected on read), with a size limit and strict reply validation.
- **Worker by default.** `arena verify` and `arena sweep` use the worker. `--in-process` exists for debugging and says so in its help.
- **Agent runtime stays optional.** `strands-harness` and `strands-agents[openai]` sit in the dependency group `agents`. No normal command imports them, a source scan enforces that, and `scripts/check-agents.sh` fails when they are missing.
- **Outcome derived, never quoted.** The analyst's text may not set the campaign outcome. The gateway derives it from stored verifier verdicts, and a phrase screen refuses a summary that claims a design is safe, optimal, certified or guaranteed, or that the model beat numerical search. The screen is minimal and advisory.
- **`caching=False` is redundant here.** With a pre-built model instance the harness logs that it applies no prompt caching, and the request bodies with `caching=False` and `"auto"` were byte-identical. The flag stays as defence against a default change, and no mutant claims to test it.
- **Design direction (planned).** The viewer uses the open Cloudscape design system for its shell and a custom Three.js workbench, with its own tokens, IBM Plex type and live scrubbing against the real kernel. The rules live in `.kiro/steering/design.md`, which loads only for files under `web/`. The `design-taste` skill is installed at user level, pinned to commit `3218793`, and is not part of the repository.

## Known limits

- One fixture, one pair (`pin` and `obstacle`), two cylinders. Nothing else is checked.
- `relation` is `separated` only when the gap exceeds the comparison tolerance and OCCT reports no inclusion. There is no intersection or containment classifier.
- For equal-height cylinders the witness z is not unique (the kernel reports two solutions at z = 8.0). Do not read meaning into witness z.
- Measured on Ubuntu 26.04 only. The 1e-5 mm tolerance was not re-checked on another kernel build or CPU.
- Worker: the thread-count variables (`OMP_NUM_THREADS` and similar) are not set, there is no process-group supervision, and there is no cooperative stop before the first `SIGTERM`. Timings come from one machine.
- `verify` imports the CAD stack when it loads, so an agent process that imports the gateway also loads OCP, about 400 MiB, even though it measures through the worker. Splitting the import is a later cleanup.
- Agent: only 3 of the 5 spec tools exist. The agent runs in the parent process, not in a supervised child with an IPC cancel bridge. The budget ledger is in memory. `trust_env=False` on the provider client has no test. How Groq itself handles the tool schemas and the structured-output tool together is unverified until the live run.
- No CI workflow. `.githooks/pre-push` runs both gates; enable with `git config core.hooksPath .githooks`.
- `tasks.md` uses Kiro-style checkboxes and requirement links, but Kiro does not document that syntax. CV-T09 confirms how the IDE reads it.

## Kiro credits (issue 1)

Credit request submitted by the owner about 8 hours before 2026-11-28 07:09 UTC. Review takes up to 48 business hours. Status: pending approval. The rules require redeeming credit codes by 2026-12-04, and unredeemed codes expire. Check the Kiro usage dashboard for the credit amount once approved.

## Open work

Work is tracked as GitHub issues, 26 in total: https://github.com/vladimirrott/tolerance-arena/issues. Each has an owner label (`owner:kiro-ide`, `owner:kiro-cli`, `owner:claude-code`, `owner:human`), a priority, a milestone and native `blocked by` links. The Kiro IDE owns the features whose requirements map to properties (typed verifier, motion and variation, search and replay, repair policy). The first IDE issue is the native spec review and Correctness run (CV-T09). Nothing Kiro-owned has started.

Issues #22 to #25 (omission analyst, prose-to-fixture, sketch input, benchmark) and #26 (design system and motion) were added after the first plan. Issue #3 meets its four acceptance criteria and has its proof in this file. Issue #4 is built and tested offline and waits for the live run. Both belong to Claude Code. Issues #11, #17, #22 to #24 and #26 wait on the Kiro IDE chain (#7, #8, #9, #10), so Claude Code cannot start them without taking work the ownership rule reserves for the IDE.

## Kiroween rules

The owner pasted the official rules on 2026-11-28. Facts taken from them: submission closes 2026-12-04 14:00 PT with no extensions; the credit request form closes 2026-12-01 12:00 PT and codes must be redeemed by 2026-12-04; the entry needs a functional URL that stays free until judging ends on 2027-01-29, a public GitHub repository with a detectable open source license and a root `.kiro/` directory that is not gitignored, a public YouTube video under three minutes, and a write-up on how Kiro was used. Insufficient use of Kiro leads to disqualification. Quebec, Argentina, Brazil, Italy, the Philippines, Russia, the UAE and sanctioned regions are excluded; Mexico and Romania are not on the list. The blog bonus accepts any third-party platform and requires a mention of the Kiroween 2026 hackathon.

Still to confirm by the owner: the Kiro features and models available in the owner's region, and the credit approval (issue 1).
