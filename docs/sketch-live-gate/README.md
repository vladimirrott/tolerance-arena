# Sketch live gate (issue 24)

Run on 2026-12-03 against Groq with `qwen/qwen3.8-27b`. Seven sketches were drawn with Pillow: five
clean ones and two with a defect. Each was sent once as an image with a request for a plain-text
transcription at temperature 0 (`image-requests.jsonl` holds the seven requests, the returned text and
the token usage). Each transcription then went through `scripts/fixture_live_run.py`, the existing
prose path, once (`*.record.json`).

| sketch | what it shows | transcription | prose path | built solids against the sketch |
|---|---|---|---|---|
| s1 | clean, mm | all 8 values exact | echo built | equal |
| s2 | clean, cm | all 8 values exact | echo built | equal after cm to mm |
| s3 | rotated by 6 degrees | all 8 values exact | echo built | equal |
| s4 | speckle noise, rotated by 3 degrees | all 8 values exact | echo built | equal |
| s5 | clean, mm, other values | all 8 values exact | echo built | equal |
| n1 | no height label | no height line | question for `cylinder_height` | none built |
| n2 | post radius label blurred | the line was left out | question for `obstacle_radius` | none built |

Files per sketch: `<name>.png` (the image), `<name>.transcription.txt` (the text the model returned,
the description given to the prose path) and `<name>.record.json` (the sanitized record of the prose path).
