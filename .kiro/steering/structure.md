---
inclusion: always
---

# Structure

## Layout rules

- One verifier. The CLI, the API, the viewer and the AI tools call the same functions and receive the same result objects.
- Native CAD runs in its own supervised worker process (`worker.py`). Never pickle OCCT shapes or share them between processes. Only JSON crosses the pipe.
- Evidence files belong to the evidence module once it exists. Until then the only file this project writes is the live-run record from `scripts/analyst_live_run.py`.
- Create a directory only when real work starts in it. No empty packages.

## B0 package (`src/tolerance_arena/`, flat)

| Module | Job |
|---|---|
| `oracle.py` | The analytic reference clearance. Imports only `math`. Shares no code with the native path. |
| `fixture.py` | Fixture constants and the build123d construction of `pin` and `obstacle`. |
| `kernel_types.py` | `NativeMeasurement`, `NativeQueryError`, `FixtureError`. Imports no CAD library, so the supervisor can share them. |
| `native.py` | The direct OCP distance query. Raises `NativeQueryError` on any failed, invalid or implausible result. |
| `worker.py` | The supervised CAD worker: spawn, JSON protocol, hard deadline, reaping. Imports no CAD library in the parent. |
| `verify.py` | Scenario and result models, the verdict rules, the sweep and its campaign conclusion. |
| `doctor.py` | `arena doctor`: environment and the capabilities this build advertises, each checked by doing it once. |
| `cli.py` | `verify`, `sweep` and `doctor` commands, text and JSON output, exit codes 0, 1 and 2. Queries go through the worker unless `--in-process` is given. |

Migrate to the planned module tree in `docs/community-spec.md` section 12.2 only when Kiro needs those boundaries.

## Agent package (`src/tolerance_arena/agents/`, its own install group)

Only the modules marked "runtime" import the Strands SDK, the OpenAI client or httpx2. A normal verifier command, a replay or a non-AI search imports none of them and needs no provider key. `tests/test_agent_isolation.py` scans the source to enforce that.

| Module | Job |
|---|---|
| `budget.py` | The in-memory budget ledger for one phase: credits, model requests, tool dispatches, time, invocations. A shim for the ledger from the search issue. |
| `gateway.py` | The only path from a model to the verifier. Takes raw JSON, validates it, charges the budget first, derives the outcome from stored verdicts. |
| `schemas.py` | `FailureAnalysis` and the check on its cited ids and claims. |
| `tools.py` (runtime) | The three domain tools as Strands tools. |
| `factory.py` (runtime) | The agent built directly from `strands.Agent`: the domain tools only, no session, plugins, context manager or tool-directory loading, domain prompt only. |
| `provider.py` (runtime) | Groq through `OpenAIModel` and the OpenAI client over `httpx2`, one allowed model, zero retries, and the request-admission hook. |
| `analyst.py` (runtime) | One analyst run with a typed status, including `provider_rate_limited` for HTTP 429. |
| `record.py` (runtime) | The live-run record and the grid baseline it is compared with. |
| `prompts/` | Reviewed domain prompts. No planted answer in any prompt. |

Runtime tests live in `tests/agents/` and `tests/test_analyst_live_run.py` and run through `scripts/check-agents.sh` (needs `uv sync --group agents`). Everything else under `tests/` runs without the runtime.

## Tests (`tests/`)

- `test_repo_contract.py`: `.kiro` tree, steering front matter, spec traceability, license hash. Needs no CAD.
- Files that need the kernel carry `pytestmark = pytest.mark.native`, or each kernel test carries `@pytest.mark.native`.
- Fixture truth comes from the oracle and from first-principles geometry (volume, bounding box, centre), never from a value copied out of the code under test.
