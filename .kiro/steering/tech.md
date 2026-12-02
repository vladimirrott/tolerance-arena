---
inclusion: always
---

# Technology

## B0 stack (resolved and locked in `uv.lock`)

- CPython 3.12 and uv. Target: Ubuntu 24.04 x86-64. No GPU, no training.
- build123d 0.13.0 on `cadquery-ocp-novtk` 8.0.1.1.0. Never install the full `cadquery-ocp` next to it: both expose the `OCP` namespace.
- Distance queries call `OCP.BRepExtrema.BRepExtrema_DistShapeShape` directly (ADR-003). build123d's `distance_to` ignores `IsDone()`, so it cannot report a failed query.
- pydantic for input and result models. pytest and hypothesis for tests. ruff for lint and format.
- Add a dependency only when the task in hand uses it.

## Later milestones (not in B0)

NumPy and SciPy for sampling and search, NetworkX for the joint graph, FastAPI and Uvicorn for the local API, React with Three.js for the viewer, `strands-agents[openai]` 1.68.0 for the agent runtime, used as the core SDK through `strands.Agent` (no assembled harness). The pin sits in the optional dependency group `agents` (`uv sync --group agents`); no normal command imports it.

## LLM provider: Groq with one model (spec v1.4, owner decision 2026-11-30)

Spec v1.4 (28 November 2026) adopts Groq as the only provider and the core Strands SDK as the agent runtime. On 2026-11-30 the owner chose `qwen/qwen3.8-27b` as the only model. The gpt-oss list in spec v1.4 section 8.8 is superseded for this repository. The model is a Groq preview model, so Groq may retire it on short notice. The allowlist is one constant in `provider.py`, and recorded runs replay offline.

- Route: Strands `OpenAIModel(client=...)` with an injected `openai.AsyncOpenAI(base_url="https://api.groq.com/openai/v1")`, built in `src/tolerance_arena/agents/provider.py`. No LiteLLM extra and no hand-written model loop. The HTTP layer is `httpx2` because the locked `openai` 3.x requires it.
- Environment: `GROQ_API_KEY` from the server-side environment only; without it the AI buttons stay off and the verifier keeps working. `TOLERANCE_ARENA_MODEL_ID` is optional, defaults to `qwen/qwen3.8-27b`, and any other value is refused. `TOLERANCE_ARENA_REASONING_EFFORT` is optional and takes `none`, `default`, `low`, `medium` or `high`; the default `low` is an untested starting choice that a live smoke test tunes.
- Request parameters: temperature 0.2, `max_completion_tokens` 2000 (thinking tokens count against it), `reasoning_effort`, `reasoning_format` always `hidden` (Groq refuses `raw` with tools), `parallel_tool_calls` false because the gateway and the budget accounting are sequential, and `stream` false. `include_reasoning` is never sent: Groq documents it as exclusive with `reasoning_format`.
- The admission hook refuses an unlisted model, a parameter set that differs from the approved one, `reasoning_format` other than `hidden`, `include_reasoning`, and any body that carries `response_format` together with tools.
- HTTP 429 becomes the run status `provider_rate_limited` with the `retry-after` and `x-ratelimit-reset-*` values Groq sent. The run never retries and never falls back to another model.
- Groq limits to cover in the M5 gate (read from the Groq docs on 2026-11-28; confirm on the installed build):
  - Native JSON Schema structured outputs cannot be combined with tool use or streaming in one request. The SDK structured-output tool route stays, and no body carries `response_format` with tools. Test the Strands `structured_output_model` path against Groq with tools attached.
  - Groq answers HTTP 400 for `logprobs`, `logit_bias`, `top_logprobs`, `messages[].name`, and `n` other than 1. The request-admission hook must catch these before sending.
  - Assistant reasoning must not be replayed as `reasoning_content` or `reasoning` in later turns. Another harness triggered a 400 that way. Assert on the real outbound body.
  - Expect occasional `tool_use_failed` and `json_validate_failed` responses and count each as a model request.
  - Tool calling works best at low temperature. `provider.py` pins it with the other request parameters and the run record stores them.
- Groq refuses some VPN exit addresses with HTTP 403 that looks like a bad key. Test from a clean network path before debugging keys.
- Keep both provider HTTP retries and the Strands retry at zero. The controller owns the request budget.

## Commands

- `bash scripts/check-fast.sh`: ruff, `mypy --strict` on `src` and every test that needs neither the native kernel nor the agent runtime.
- `bash scripts/check-agents.sh`: the analyst layer; needs `uv sync --locked --group agents` and fails, never skips, without it.
- `bash scripts/check-geometry.sh`: the native-kernel tests under a hard timeout.
