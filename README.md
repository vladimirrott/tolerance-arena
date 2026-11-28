# ToleranceArena

ToleranceArena looks for clearance violations in a moving mechanism under bounded manufacturing variation. A deterministic CAD kernel measures every candidate pose and records the numbers, so you can replay a failure without a model or a network connection.

This is a hackathon project for Kiroween 2026 (Frankenstein category). The repository is at checkpoint B0: one synthetic fixture, one measurement, one small command-line tool. Nothing here certifies a design.

## What B0 measures

The `rotating_pin_v1` fixture has two cylinders of radius 2 mm and height 8 mm. A pin orbits the world origin at radius 40 mm while its arm turns from 0 to 90 degrees about +Z. A fixed obstacle stands at polar radius 46 mm and 45 degrees. Its radial position may shift by up to 1.2 mm in either direction. The requirement is a surface-to-surface gap of at least 1.5 mm between `pin` and `obstacle`. No other pair is checked.

Two numbers must agree before a pose counts as safe. The OCCT kernel measures the gap between the two solids. An analytic formula that imports no CAD code computes the same gap. A pose is `satisfied` only when both agree within 1e-5 mm and the gap clears 1.5 mm by more than 1e-5 mm. A failed kernel query, a disagreement, or a gap inside the 1e-5 mm band around 1.5 mm gives `indeterminate`. Nothing replaces a missing measurement with the formula.

## Run it

You need Python 3.12 and [uv](https://docs.astral.sh/uv/).

```sh
uv sync
.venv/bin/arena verify --angle-deg 45 --offset-mm 0
.venv/bin/arena verify --angle-deg 45 --offset-mm=-1.2 --json
.venv/bin/arena sweep --angles-deg 0,30,60,90 --offsets-mm=-1.2
```

Write negative values with an equals sign (`--offset-mm=-1.2`). The nominal pose measures a 2.0 mm gap and exits 0. At 45 degrees with the obstacle shifted 1.2 mm toward the origin the gap is 0.8 mm and the command exits 1. The coarse sweep above samples 0, 30, 60 and 90 degrees, reports `no_failure_found`, and says it covers only those grid points. Add 45 degrees to the list and the sweep finds the violation.

Every kernel query runs in a separate worker process with a 10 s deadline. A crash or a hang gives exit 2 and a `worker_*` reason code, never a verdict. `--in-process` skips the worker. `arena doctor` prints the environment and checks each capability this build advertises by doing it once: a kernel query, a failed-query report, a worker round trip and a worker restart after `SIGKILL`.

Exit status: 0 for `satisfied` or `no_failure_found`, 1 for `violated` or `failure_found`, 2 for everything else (invalid input, a failed query, `indeterminate`, `inconclusive`, an unexpected error).

## Check it

```sh
bash scripts/check-fast.sh       # ruff, format check, every test that issues no kernel query
bash scripts/check-geometry.sh   # the tests that run the real OCCT kernel, under a hard timeout
.venv/bin/python scripts/mutation_check.py --workdir <empty scratch dir>
.venv/bin/python scripts/kernel_error_survey.py
```

`docs/progress.md` records what each command printed on the build machine and what is still open. The kernel is CadQuery's OCP build of OCCT, reached through build123d.

## Project layout

- `src/tolerance_arena/`: `oracle.py` (formula), `fixture.py` (solids), `native.py` (kernel query), `worker.py` (supervised CAD process), `verify.py` (verdict rules and sweep), `doctor.py` (capability check), `cli.py`.
- `.kiro/`: steering files and the `clearance-verifier` spec (requirements, design, tasks). `AGENTS.md` indexes them.
- `docs/community-spec.md`: the specification this work follows. `docs/progress.md`, `docs/development-log.md` and `docs/KIRO_USAGE.md`: the honest record.

## License

European Union Public Licence, version 1.2 only (`EUPL-1.2`). The full text is in `LICENSE`.
