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

NumPy and SciPy for sampling and search, NetworkX for the joint graph, FastAPI and Uvicorn for the local API, React with Three.js for the viewer, `strands-harness` 0.6.0 with `strands-agents[openai]` 1.68.0 for the agent runtime. Both pins resolved and installed on 2026-11-28 in the optional dependency group `agents` (`uv sync --group agents`); no normal command imports them.

## LLM provider: Groq (owner decision, 2026-11-28)

Spec v1.3 section 8.8 names Anthropic first. The owner chose Groq instead. This file overrides that section until the spec text is revised.

- Route: Strands `OpenAIModel(client=...)` with an injected `openai.AsyncOpenAI(base_url="https://api.groq.com/openai/v1")`, built in `src/tolerance_arena/agents/provider.py`. No LiteLLM extra and no hand-written model loop.
- Secrets: `GROQ_API_KEY` from the server-side environment only. `TOLERANCE_ARENA_MODEL_ID` names the model explicitly. Missing values disable the AI buttons; the verifier keeps working.
- Groq limits to cover in the M5 gate (read from the Groq docs on 2026-11-28; confirm on the installed build):
  - Structured outputs cannot be combined with tool use in one request. Test the Strands `structured_output_model` path against Groq with tools attached.
  - Groq answers HTTP 400 for `logprobs`, `logit_bias`, `top_logprobs`, `messages[].name`, and `n` other than 1. The request-admission hook must catch these before sending.
  - Assistant reasoning must not be replayed as `reasoning_content` in later turns. Another harness triggered a 400 that way. Assert on the real outbound body.
  - Strict structured output is documented for the `openai/gpt-oss` models only. Expect occasional `tool_use_failed` and `json_validate_failed` responses and count each as a model request.
  - Tool calling works best at low temperature. `provider.py` pins it with the other request parameters and the run record stores them.
- Groq refuses some VPN exit addresses with HTTP 403 that looks like a bad key. Test from a clean network path before debugging keys.
- Keep both provider HTTP retries and the Strands retry at zero. The controller owns the request budget.

## Commands

- `bash scripts/check-fast.sh`: ruff and every test that needs neither the native kernel nor the agent runtime.
- `bash scripts/check-geometry.sh`: the native-kernel tests under a hard timeout.
