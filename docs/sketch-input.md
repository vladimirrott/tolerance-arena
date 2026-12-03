# Dimensioned sketch input

`arena fixture-from-sketch IMAGE` is the image door into the prose-to-fixture path. One vision
request transcribes the image into plain text. That transcription then goes through
`screen_description`, the one fixture-extraction request, quote grounding, the issue 7 spec, solid
construction, kernel measurement and the prose echo. The image does not get a second geometry path
and it adds no supported mechanism.

## Use it

The command needs the optional agent runtime and a provider key in the server-side environment:

```sh
uv sync --locked --group agents
export GROQ_API_KEY=...   # your key; the command never prints or writes it
.venv/bin/arena fixture-from-sketch sketch.png --output mechanism.yaml
```

`--output` defaults to `mechanism.yaml`. A directory gets `mechanism.yaml`. The command writes two
files only after the echo succeeds:

- the validated spec, for example `mechanism.yaml`;
- the screened transcription, for example `mechanism.description.txt`.

It prints the image name, format, pixel size and byte count, the image SHA-256, the transcription,
the measured field table, and the confirmation hash. `--json` carries the same facts as
`image`, `transcription`, `description`, `spec`, `rows`, `confirmation_sha256`, `spec_path` and
`description_path`. Image bytes never appear in the output.

The first command runs no clearance verification. Read the echo, then pass the transcription, the
spec and the hash to the existing confirmation command:

```sh
.venv/bin/arena verify-fixture \
  --description mechanism.description.txt \
  --spec mechanism.yaml \
  --confirm 12-hex-hash-from-the-echo \
  --angle-deg 45 --offset-mm=-1.2
```

`verify-fixture` re-reads the transcription, re-measures the spec and recomputes the prose hash.
A changed transcription, a changed spec or a wrong hash stops before any clearance query. The
confirmation hash is the prose hash over the transcription, the validated spec and the measured
dimensions. The image SHA-256 identifies the source image; it is not a second geometry input.

## The echo for the recorded s1 sketch

A scratch-copy run of the recorded `s1` image and transcription, with canned model steps and the
real solid builder, printed this echo before the separate `verify-fixture` command. The native
measurement is pinned by `tests/test_sketch_native.py`, and the command and confirmation run is
recorded in `docs/KIRO_USAGE.md` row K49:

```text
image: s1.png (png, 1100 x 720, 43751 bytes)
image_sha256: 27d504b90f3188d99d5880cdcf0343b00e70baa095c7a3f4169e26cc64e7df48
transcription:
  fixture sketch s1
  post radius 2 mm
  POST
  post at 46 mm
  pin radius 2 mm
  PIN
  post angle 45 degrees
  base axis
  pin orbit radius 40 mm
  side view
  both cylinders 8 mm high
  requirement
  placement plus or minus 1.2 mm
  1.5 mm requirement
  pin and post must not touch
field                                  spec     measured  quoted phrase
pin_radius_mm                             2            2  'pin radius 2 mm'
pin_orbit_radius_mm                      40           40  'pin orbit radius 40 mm'
obstacle_radius_mm                        2            2  'post radius 2 mm'
cylinder_height_mm                        8            8  'both cylinders 8 mm high'
obstacle_placement_radius_mm             46           46  'post at 46 mm'
obstacle_placement_angle_deg             45           45  'post angle 45 degrees'
placement_offset_mm                     1.2            -  'placement plus or minus 1.2 mm'
minimum_clearance_mm                    1.5            -  '1.5 mm requirement'
confirmation_sha256: 6d949201df23
clearance verification: not run
```

`verify-fixture --description mechanism.description.txt --spec mechanism.yaml --confirm
6d949201df23 --angle-deg 45 --offset-mm=0 --in-process` then printed `native_gap_mm: 2`,
`verdict: satisfied` and exit 0. It checked the one declared pair at that one pose only.

## What the image must hold

The sketch must state the eight values of the rotating-pin family as readable text labels:

1. pin radius;
2. pin orbit radius;
3. post or obstacle radius;
4. cylinder height;
5. obstacle placement radius;
6. obstacle placement angle;
7. placement offset, such as `plus or minus 1.2 mm`;
8. minimum clearance.

Each cylinder label must say radius. A diameter or a bare cylinder size produces a
radius-or-diameter question, not a guess. Supported unit words go through the issue 7 unit parser,
so `cm` converts once to `mm` and `inch` is refused. The model must copy the labels, not correct
them or convert them. A missing or unreadable label stays `missing` and becomes a question, and no
spec is written.

The live gate record holds five clean sketches with different values, one in centimetres, one
rotated by 6 degrees and one with speckle noise rotated by 3 degrees. All five transcriptions
reached an echo whose built solids measured the sketched values. Two defective sketches ended in
a question: one had no height label and one had a blurred post-radius label. The images, the
transcriptions, the raw per-request log and the sanitized records are in
[`docs/sketch-live-gate/`](sketch-live-gate/README.md), with the gate table in its `README.md`.

That gate proves the two model steps as they were run on 2026-12-03. It is not a claim that the
shipped command has had a live end-to-end run. Session K49 had no provider key: its tests use an
injected transport and canned transcriptions. The owner's follow-up is one
`arena fixture-from-sketch` run with a key, using the same command shown above.

## What is refused

The image intake in `src/tolerance_arena/sketch_input.py` refuses, with `invalid_image`:

- a missing file, a directory, a symbolic link, a named pipe or any non-regular file;
- a file that changes size while it is read, including a change after the last read;
- an empty file, a file over `MAX_IMAGE_BYTES = 4 * 1024 * 1024` bytes, or an image over
  `MAX_IMAGE_PIXELS = 4096 * 4096` pixels;
- a format other than PNG or JPEG. The first bytes decide, never the file name;
- a PNG without a leading IHDR size or a JPEG without a readable, complete frame header.

The transcription screen refuses a non-text answer, an empty answer, more than
`MAX_DESCRIPTION_BYTES = 64 * 1024` bytes before edge trimming, and control or hidden format
characters other than newline. It then applies the prose screen, so instruction-like text returns
`prompt_injection` and a gear, slider, second joint or other unsupported mechanism returns
`unsupported_mechanism`. Text inside an image is data, never an instruction.

The vision request is one tool-less request at temperature 0 on `qwen/qwen3.8-27b`, with the same
admission hook as the other roles. Its budget is one model request and one agent invocation. The
HTTP client has zero retries and the Strands retry strategy has one attempt, so a failure cannot
send a second image. Provider credentials never enter the record or the output. The extraction
request that follows is the prose path's one request, with its own existing budget.

## Scope and limits

- Only `rotating_pin_v1` is supported: two cylinders, one revolute orbit, one radial offset
  binding and one clearance requirement. No new geometry comes from a sketch.
- The eight values must be text. Geometry without labels does not become a dimension.
- The transcription and the echo can still be wrong. The kernel-measured table is the check, and
  the confirmation hash is the gate before clearance verification.
- A sketch is an input convenience, not evidence of safety. The verifier checks the declared pair
  at the confirmed scenario only.
- The live gate used seven drawn sketches. It says nothing about other handwriting, lighting,
  languages, projections or image styles.
