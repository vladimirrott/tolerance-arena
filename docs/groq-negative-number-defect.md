# Groq drops the minus sign of a number in a tool call (issue 58)

Found live on 2026-12-03. The failure analyst could not write a negative `offset_mm`, so it never measured the half of the offset range where the fixture fails.

## What was measured

The probe asked `qwen/qwen3.8-27b` on Groq for four negative offsets in one `evaluate_scenarios` call and counted how many arrived with their sign. It made ten calls per encoding, so each cell is out of 40 requested values.

| Field type in the tool schema | Model | Negative offsets kept |
|---|---|---|
| `number` | `qwen/qwen3.8-27b` | 0 of 40 |
| `number` with `minimum` -1.2 and `maximum` 1.2 (the schema before this change) | `qwen/qwen3.8-27b` | 0 of 40 |
| `string` (signed decimal text) | `qwen/qwen3.8-27b` | 40 of 40 |
| `integer` (values -2, -1, -3, -1) | `qwen/qwen3.8-27b` | 40 of 40 |
| `number` | `openai/gpt-oss-120b` | 40 of 40 |

For a request of -1.2 the API returned `{"offset_mm":1.2}`. The model's own text said it would test negative offsets, and the arguments that arrived carried none.

## Request shape

One `POST` to `https://api.groq.com/openai/v1/chat/completions` per call, with `Authorization: Bearer <key>` in the header and this body (the full builder is `request_body` in `scripts/groq_sign_probe.py`):

- `model`: `qwen/qwen3.8-27b` (the last row: `openai/gpt-oss-120b`)
- `temperature` 0.2, `max_tokens` 600, `reasoning_effort` `low`, `tool_choice` `auto`
- one tool, `evaluate_scenarios`, with the parameter `scenarios`: an array of objects with `angle_deg` (`number`) and `offset_mm` (the encoding under test), both required
- one user message: `Call evaluate_scenarios once with these four scenarios: angle 45 offset -1.2; angle 30 offset -0.6; angle 60 offset -0.3; angle 75 offset -1.0.` The integer case asks for offsets -2, -1, -3 and -1 at the same angles.

The ten-call tally per encoding came from a throwaway script on 2026-12-03. `scripts/groq_sign_probe.py` repeats it with the same bodies, reads the key from `GROQ_API_KEY` only, and runs in no gate and no test (its tests use a fake transport). It makes 50 live calls.

## What it is

This is a provider behaviour of `qwen/qwen3.8-27b` on Groq with `number` fields in tool-call arguments. It is not a property of the fixture: the same schema on `openai/gpt-oss-120b` kept all 40, and the same model kept all 40 when the field was text or an integer. The verifier, the oracle and the declared range (-1.2 to 1.2 mm) are unchanged and were never at fault. The fixture violates the 1.5 mm requirement near angle 45 degrees at offset -1.2 mm (`arena verify --angle-deg 45 --offset-mm=-1.2`: gap 0.8 mm, `violated`, see `docs/progress.md`).

## The fix

`offset_mm` is declared as `string` in the `evaluate_scenarios` schema, with the pattern `^-?[0-9]+(\.[0-9]+)?$`, the declared range and the example `"-1.2"` in its description. The angle stays a number. The gateway parses the text with the same pattern (`parse_offset_text` in `src/tolerance_arena/agents/gateway.py`) and hands a float to `validate_scenario`. A finite number still passes, because other callers send numbers. Any other text (an exponent, a space, a plus sign, `nan`, `inf`, a unit, a non-ASCII digit) is refused as an invalid scenario and costs one evaluation credit, as any invalid scenario does. The analyst prompt and the first message name the offset as signed decimal text. Declared ranges, budget limits and result shapes are unchanged.

A trial in a scratch copy of the repository on 2026-12-03 changed only this field and its parser. With the prompt unchanged, 5 of 5 runs measured a violated pose and all 5 measured negative offsets (about 0.014 USD per run). That trial is the issue's evidence. This session could not repeat it: it had no key and made no provider call.

## Repeat of the probe, 2026-12-03

`scripts/groq_sign_probe.py` ran again later on the same day against `qwen/qwen3.8-27b` (10 calls per encoding, 4 negative offsets per call, no call failed). The tool field typed as `number` kept 4 of 40 signs, `number` with `minimum` and `maximum` kept 0 of 40, signed decimal text kept 40 of 40 and `integer` kept 40 of 40. `openai/gpt-oss-120b` with a `number` field kept 40 of 40. The plain `number` field kept 0 of 40 in the first measurement and 4 of 40 in the repeat, so the provider's behaviour is not perfectly stable. The text encoding held in every measurement.

## Consequence for the earlier evaluation

Every recorded analyst run under `assets/evaluation/` ran with the old schema, a `number` field with `minimum` and `maximum`. The registered rungs `eval-v0`, `eval-v1`, `eval-v2` and `eval-v3` of `docs/analyst-evaluation-protocol.md` all ran with it. Their tallies stand as published, and this change does not edit them or the protocol file.

Counted from those records on 2026-12-03 (`measured` rows of the 125 JSON files in the twelve cell directories and the smoke directory): 124 files hold at least one measured pose, and together they hold 1607 poses. Four poses have a negative offset, and all four sit in one file, `assets/evaluation/cell-05-v2-full-low/fad17966a389-full-low-07.json` (angle 90 and 0 at -1.2, angle 45 at -1.2 and at -0.6). That file also holds the only two `violated` poses in the directory. The sign therefore survived in one run, so the defect drops the sign in almost every call, not in provably all of them, which matches 0 of 40 in the probe. The issue states 126 recorded runs; the directory holds 125 files, and this note does not explain the difference.

For every other run the analyst could not write the negative half of the range, so those runs say nothing about how the analyst behaves when it can. A comparison of the old results with a rerun of the fixed analyst needs a new evaluation with its own dated record. It is a separate step.
