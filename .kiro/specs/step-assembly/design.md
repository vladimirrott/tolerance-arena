# Design Document

## Overview

Three modules and one script carry issue 50. `src/tolerance_arena/assembly/sidecar.py` parses and
validates the sidecar text and resolves its part files. `src/tolerance_arena/assembly/step_import.py`
reads one STEP file with build123d and OCP and reports its declared unit and its solids.
`src/tolerance_arena/assembly/cli.py` is `arena assembly validate` and `arena assembly inspect`;
`src/tolerance_arena/cli.py` gets one hook that delegates to it. `scripts/make_assembly_samples.py`
writes the sample files under `fixtures/assembly/`.

`types.py` is the shared contract and stays unchanged. The sidecar produces its `JointSpec`,
`DeviationSpec` and `RequirementSpec` and an `Assembly`, and relies on their constructors for the
relations between values (unit axis, reversed range, joint to itself). The sidecar adds the checks
that need a field path.

Covers SA-01 to SA-08.

## Architecture

```mermaid
flowchart LR
    T["sidecar text, at most 1 MiB"] --> P["parse_sidecar: strict YAML, units, ids, specs"]
    P --> S["Sidecar value"]
    S --> W["Sidecar.to_text: mm and deg"]
    W --> P
    S --> R["resolve part paths: relative, no symlink, inside the folder"]
    R --> H["bounded read and SHA-256"]
    H --> I["step_import.read_step: unit, solids"]
    I --> C["choose solid: index or name, valid, positive volume"]
    C --> A["Assembly"]
    A --> V["arena assembly validate"]
    I --> N["arena assembly inspect"]
```

`parse_sidecar` is pure: it takes text and touches no file. Everything that needs a file goes through
`load_assembly`, which takes a `reader` argument. The default reader is `step_import.read_step`. A test
passes a stub reader, so every refusal that comes before the kernel runs in `scripts/check-fast.sh`
and proves that the kernel was not called.

## Components and interfaces

- `sidecar.SidecarError(ValueError)`: carries `field` and `reason`. `str(error)` is
  `"<field>: <reason>"`. Every refusal of `sidecar.py` raises it. Covers SA-01 to SA-05.
- `sidecar.parse_sidecar(text) -> Sidecar`: strict load (duplicate keys, aliases, non-text keys and
  extra documents refused), schema and unit checks, number checks, identifier checks, spec
  construction, unknown part ids. Wraps `AssemblyError` and `UnitError` with the section or field.
  Covers SA-01, SA-02, SA-05.
- `sidecar.Sidecar`: frozen dataclass with `parts` (tuple of `PartRef`), `joint`, `deviation` and
  `requirement`. `to_text()` writes it in mm and deg with `yaml.safe_dump`, keys in schema order.
  Covers SA-02.3 and SA-05.4.
- `sidecar.resolve_part_path(folder, relative, field) -> Path`: the text rules of SA-03.2, then one
  `lstat` per component from the folder down. A refusal comes before the next component is stat-ed, so
  a path outside the folder is never touched. Covers SA-03.
- `sidecar.load_assembly(path, reader=None) -> Assembly` and `load_assembly_detailed(...) ->
  LoadedAssembly`: read the sidecar with a 1 MiB cap and no symlink, parse, resolve and read each part
  (bounded read, SHA-256 compare, reader call, solid choice), build the `Assembly`. Covers SA-03 to
  SA-05.
- `step_import.read_bounded(path, limit)`: `lstat` (no symlink, regular file, size within `limit`),
  `os.open` with `O_NOFOLLOW`, a read of at most `limit + 1` bytes. Covers SA-01.6, SA-03.3, SA-07.4.
- `step_import.read_step(path) -> StepContent`: `STEPControl_Reader.ReadFile` must return done
  before `FileUnits` is called (a failed read followed by `FileUnits` crashes the process on the
  installed build, measured on 2026-12-02), then the unit check, the check that OCCT's target unit
  `xstep.cascade.unit` is `MM`, then `build123d.import_step` and a walk of the result that lists
  each solid with its label, volume, bounding box and validity. Covers SA-04.
- `step_import.solid_problem(solid) -> str | None`: the reason a listed solid cannot be used (invalid,
  non-finite or non-positive volume, non-finite box). Covers SA-04.6.
- `assembly.cli.main(argv, reader=None) -> int`: `validate` and `inspect`, text and `--json`, exit
  codes 0 and 2. Covers SA-06 and SA-07.
- `scripts/make_assembly_samples.py`: builds `pin` and `block` with build123d, exports them with a
  fixed header timestamp, writes the sidecar with the SHA-256 of each file. Covers SA-08.

## Data model

Sidecar schema v1, every number finite, every key listed, no other key:

```yaml
schema_version: 1
units: {length: mm, angle: deg}
parts:
  - {id: pin, step: {file: pin.step, sha256: <64 hex>, solid: 0}}
  - {id: block, step: {file: block.step, sha256: <64 hex>, solid: block}}
joint: {id: hinge, type: revolute, fixed_part: block, moving_part: pin,
        axis: [0, 0, 1], origin_mm: [0, 0, 0], range: [0, 90]}
deviation: {id: shift, part: block, direction: [0, 1, 0], range_mm: [-0.5, 0.5]}
requirement: {id: gap, type: minimum_clearance, parts: [pin, block], minimum_mm: 1.5}
```

`range` is degrees for a revolute joint and millimetres for a prismatic joint, both in the declared
units. The assembly id is the sidecar's file stem. The source is `sidecar <file name> sha256 <hex>`.

## Declared unit of a STEP file

OCCT reads the declared length unit and scales every coordinate to the target unit
`xstep.cascade.unit`, which is `MM` by default. The importer reads the declared name with
`FileUnits`, accepts `millimetre`, `centimetre`, `micrometre`, `metre`, `INCH` and `FOOT` (case
insensitive), and refuses an empty name, any other name and two different names. It then checks that
the target unit is `MM`. A test writes the same box in each unit and requires the same millimetre
size. The documentation states this behaviour after those tests.

## Correctness properties

Each property is stated over generated inputs and has a Hypothesis test, except where a native file
makes a generator too slow; those use a bounded `max_examples`. The Correctness panel of the Kiro IDE
does not exist in the CLI. These properties were derived by hand in a Kiro CLI session, and the pytest
output of their tests is the evidence.

- **P1 Round trip** (SA-05.4, SA-02.3): for every valid `Sidecar`, `parse_sidecar(s.to_text()) == s`,
  and loading the written file with the same reader gives an equal `Assembly`.
- **P2 Every refusal names its field** (SA-01, SA-02, SA-03, SA-05): for a valid sidecar document with
  one value replaced by a bad one (non-finite number, boolean, reversed range, non-unit axis, unknown
  id, unknown key, wrong unit), `parse_sidecar` raises `SidecarError` whose `field` is the replaced
  field and whose message starts with it.
- **P3 No path outside the folder is opened** (SA-03.2): for every generated relative path that is
  absolute, holds a `..`, `.`, empty segment, backslash or NUL, or runs through a symbolic link,
  `load_assembly` raises `SidecarError` naming `parts[i].step.file`, and the recorded `os.open`,
  `os.stat`, `os.lstat` and `open` calls hold no path outside the sidecar's folder.
- **P4 A changed byte is refused** (SA-03.4): for generated file bytes and one changed byte, the two
  SHA-256 values differ, the sidecar pinned to the first refuses the second naming
  `parts[i].step.sha256`, and the reader is not called.
- **P5 Units convert, never guess** (SA-02.1): a sidecar written in metres and radians loads to the
  same sidecar value as the one written in millimetres and degrees, up to a relative 1e-12.
- **P6 Bounded reads** (SA-03.3, SA-01.6): for a sparse file of any size above the cap, the loader
  refuses it naming the field, and the reader is not called.
- **P7 Choosing a solid** (SA-04.4, SA-04.5): for a file with n solids, an integer index below n picks
  that solid, an index of n or more is refused, and a name picks the one solid with that name or is
  refused when none or several carry it.
- **P8 Volumes survive the file** (SA-04.7, SA-04.1): for generated box sizes and each accepted unit,
  the solid read back from a written STEP file has the volume of the written shape within a relative
  1e-6, in millimetres cubed. This is the only property that runs the kernel.
- **P9 Determinism** (SA-05.5): loading the same bytes twice returns equal assemblies with the same
  source string.

### Property review against the requirements

Read in a second pass against SA-01 to SA-08, the first list had four gaps. Each is closed above.

1. The first P3 generated only `..` paths. SA-03.2 also names absolute paths, `.` and empty segments,
   backslash, NUL and a symbolic link in a directory component, so P3 now generates all of them and
   checks the recorded filesystem calls, not only the error.
2. SA-03.3 and SA-01.6 name a size cap that no property covered. P6 is new.
3. SA-04.4 and SA-04.5 (index or name, out of range, ambiguous) had only example tests. P7 is new.
4. The first P8 wrote only millimetre files. SA-04.1 asks for the accepted units, so P8 now crosses
   box sizes with the unit list.

Two statements are not properties and have example tests only: the OCCT crash on a failed read
(SA-04.2, a fixed file) and the exit codes of the CLI (SA-06.3, SA-07.4).

## Error handling

Every refusal is a `SidecarError` or a `StepImportError`, both `ValueError`. The CLI turns them into
`refused: <field>: <reason>` and exit 2, with `--json` into `{"valid": false, "field": ..., "error":
...}` on standard output. An `OSError` while reading the sidecar is a refusal naming `sidecar`. Any
other exception reaches `cli.main`, which prints `error: ...` and exits 2. Nothing returns a partial
assembly.

## Limits

- The STEP file is parsed in the calling process. A crafted file can crash or stall OCCT, and the
  50,000,000 byte cap, the header check and the read-status check reduce that risk without removing
  it. Reading in the supervised worker is future work and is named in `docs/assembly-sidecar.md`.
- The SHA-256 is computed over the bytes read first. The reader then opens the path again, so a file
  replaced between the two reads is not caught.
- OCCT's `xstep.cascade.unit` is process-wide state. The importer reads it and refuses anything but
  `MM`; it never sets it.

## Testing strategy

`tests/assembly/test_assembly_sidecar.py` (pure parsing, properties P1, P2, P5),
`test_assembly_loading.py` (files, a stub reader, P3, P4, P6, P7, P9),
`test_assembly_step_import.py` (native: real files, units, volumes, P8),
`test_assembly_cli.py` (stub reader and native), `test_assembly_samples.py` (native).
