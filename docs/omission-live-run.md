# Omission analyst live run

`scripts/omission_live_run.py` records one live run of the omission role (issue 22) on Groq for
the issue 4 amendment. The run analyses a stored search bundle: the script reads the joint limits
and uncertainty bounds from the bundle's `specification.json` and measures the omission proposals
inside that box. The model proposes contributors, the verifier measures each accepted proposal,
and the record keeps the measured result ids. The model's text sets no measured value or verdict.

One live run happened on 2026-12-03 and its record is committed as
`assets/recorded/omission-2026-12-03-live-unsupported-claim-3-results.json`. The run used
`qwen/qwen3.8-27b` at low reasoning effort on the bundle of step 1, took 14 s and spent 2 840 input
and 1 026 output tokens as the provider reported them. The verifier measured 3 proposals.
The run ended `unsupported_claim`: the model's summary claimed more than an assumption (the
rejected phrase was `real part`), so the guard refused it and the exit status was 1. The record
keeps the measured result ids and the refusal, and no model text sets a measured value. The
script is written and tested offline; no test makes a provider call.

## 1. Write a stored search bundle

The bundle is the output directory of `arena search`. Generate one in a scratch folder:

```
mkdir -p runs/omission_live_demo
.venv/bin/arena fixture rotating-pin --output runs/omission_live_demo/spec
.venv/bin/arena search --spec runs/omission_live_demo/spec/mechanism.yaml \
    --budget 12 --seed 42 --output runs/omission_live_demo/bundle --in-process
```

The search prints `conclusion: failure_found` and `bundle: runs/omission_live_demo/bundle`, and
exits 1 because it confirmed a violation. The bundle holds `specification.json`, the file the
live runner reads. On 2026-12-03 this command measured 12 evaluations, found
`angle_deg=45 offset_mm=-1.2 native_gap_mm=0.8 verdict=violated`, and wrote the eight evidence
files plus `ledger.json`. A search that finds nothing writes no `specification.json`, and the live
runner refuses that directory.

## 2. Run the live recording

Install the optional runtime once with `uv sync --locked --group agents`. Disconnect a VPN whose
exit address Groq refuses, then run:

```
GROQ_API_KEY=... .venv/bin/python scripts/omission_live_run.py \
    --bundle runs/omission_live_demo/bundle --out runs/omission-live.json
```

The key is read from the process environment only. The script refuses to start without it, and
removes it from its own environment before it starts the CAD worker, so neither the worker nor
the record can carry it. `--out` defaults to `runs/omission-<UTC timestamp>.json`. The file is
created exclusively before any provider call: an existing path stops the run with exit 2.
`TOLERANCE_ARENA_MODEL_ID` is optional and only `qwen/qwen3.8-27b` is admitted.
`TOLERANCE_ARENA_REASONING_EFFORT` is optional and takes `none`, `default`, `low`, `medium` or
`high`; the default is `low`.

The run spends one agent invocation, at most four model requests and at most eight tool
dispatches. The provider reports its own usage; the script never estimates it.

Exit status:

| Code | Meaning |
|---|---|
| 0 | The run completed, every tool call succeeded and the structured reply passed its schema. |
| 1 | The run ended in another typed status, a tool call failed, or the structured reply was schema-invalid. The record is written. |
| 2 | Nothing started: missing or invalid credentials, the agent runtime is not installed, the bundle has no `specification.json`, or the output path exists or is unwritable. No record is written. |
| 3 | An unexpected exception after the start. Only its class name is printed and the reserved output is removed. |

## 3. Record fields

The record is the omission record of `agents/omission.py` plus the live-run fields. It stays an
`omission_report` of schema version 1.0, so a copy named `omission.json` in a bundle directory
replays with `arena omissions <dir> --replay`. Every string is scrubbed of the key before the
file is written.

| Field | Content |
|---|---|
| `status` | The typed run status: `completed`, `missing_credentials`, `budget_exhausted`, `request_denied`, `cancelled`, `blocked_output`, `no_structured_output`, `unsupported_claim`, `provider_error` or `provider_rate_limited`. |
| `provider`, `model`, `base_url` | `groq`, the admitted model id and the Groq OpenAI-compatible URL. |
| `versions` | Python and the locked library versions from `agents.record.library_versions`. |
| `reasoning_effort`, `sampling` | The effort and the full pinned request parameters. |
| `started_at`, `elapsed_s` | UTC start and the measured run duration. |
| `admitted_tools` | The role's tool manifest, `propose_contributors`. |
| `tool_calls` | One `{name, status}` object per tool use and its result, in order, including the `OmissionSubmission` structured-output calls. |
| `tool_calls_ok` | True only when every tool result is `success`. |
| `schema_valid` | True when every `OmissionSubmission` reply passed its schema, false when one failed, null when the run received no structured reply. |
| `usage`, `usage_known` | The token usage the provider reported and whether it reported any. |
| `stop_reason`, `error_code`, `detail` | The SDK stop reason and the typed failure, when there is one. |
| `measured_result_ids` | The baseline result id and the baseline and augmented result id of every measured proposal, sorted. |
| `search_bundle` | The bundle path, the SHA-256 of its `specification.json` and the specification policy hash. |
| `proposals`, `baseline_search`, `report` | The validated proposals, the bounded baseline search and the ranked report with the measured entries. |
| `budget`, `counters`, `trace`, `summary` | The budget snapshot, the dispatch counters, the sanitized conversation and the advisory summary. |

## 4. Offline evidence

`tests/test_omission_live_run.py` uses the fake Groq wire and the independent oracle. It covers a
missing key, an existing output file, a bundle without `specification.json`, a provider error, a
schema-invalid reply, a tool-call failure, key removal before measurement and a clean run. The
key is a canary in every case. Mutants `OL01` to `OL09` in `scripts/mutation_check.py` remove the
key hygiene, the exclusive file, the schema and tool-call accounting, the measured result ids,
the stored search box and the exit status rule; the named test fails for each one.