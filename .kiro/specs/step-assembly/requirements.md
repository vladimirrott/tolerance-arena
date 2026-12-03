# Requirements Document

## Introduction

Issue 50 is the first step toward real CAD input. A user writes a sidecar YAML file that sits next
to one or more STEP files. The sidecar names the parts, pins each STEP file by SHA-256, and declares
one joint, one scalar deviation and one minimum-clearance requirement. `arena assembly validate`
turns the sidecar into the typed `Assembly` of `src/tolerance_arena/assembly/types.py`, or refuses it
with a message that names the field. `arena assembly inspect FILE.step` prints what a STEP file
holds, so the sidecar can be written by hand.

The sidecar is an untrusted input and a STEP file is an untrusted native-parser input. The loader
fails closed: a value it cannot use is a refusal, never a default, a clamp or a guess. The rotating
pin fixture stays untouched. This spec does not move parts, measure a gap or judge a requirement.

Non-goals: joint motion and measurement (issue 51), generated families (issue 52), the verify, search
and replay pipeline (issue 53), the viewer (issue 54), STEP export of an assembly, more than one joint
or deviation, and parsing STEP in a separate process (stated as a limit in `docs/assembly-sidecar.md`).

## Requirements

### Requirement SA-01: A strict sidecar document

**User Story:** As an engineer, I want a misspelled or duplicated key to stop the load, so that a
sidecar never means something other than what I wrote.

#### Acceptance Criteria

1. WHEN a sidecar is read THE SYSTEM SHALL accept only a UTF-8 YAML mapping of at most 1 MiB with the
   keys `schema_version`, `units`, `parts`, `joint`, `deviation` and `requirement`, and `schema_version`
   equal to the integer 1.
2. IF a mapping holds a key that the schema does not list THEN THE SYSTEM SHALL refuse the sidecar and
   name the key with its path.
3. IF a mapping repeats a key, or the document uses a YAML alias, a non-text key or more than one
   document THEN THE SYSTEM SHALL refuse the sidecar and name the key or the construct.
4. IF a number is a boolean, text, NaN or infinite THEN THE SYSTEM SHALL refuse the sidecar and name
   the field.
5. IF a required key is missing, or an identifier is not 1 to 64 characters of letters, digits, `_`,
   `.` and `-` that start with a letter or digit, THEN THE SYSTEM SHALL refuse the sidecar and name
   the field.
6. IF the sidecar file is larger than 1 MiB, is a symbolic link or is not a regular file THEN THE
   SYSTEM SHALL refuse it before parsing.

### Requirement SA-02: Units are declared, converted or refused

**User Story:** As an engineer, I want a sidecar in metres or radians to mean the same assembly as one
in millimetres and degrees, and a unit the code does not know to stop the load.

#### Acceptance Criteria

1. WHEN `units.length` and `units.angle` name a unit that `tolerance_arena.units` supports THE SYSTEM
   SHALL convert every length and angle of the sidecar to millimetres and degrees with that module.
2. IF a unit string is unknown, is not text or is missing THEN THE SYSTEM SHALL refuse the sidecar and
   name `units.length` or `units.angle`.
3. WHEN the loaded values are written back THE SYSTEM SHALL write them in millimetres and degrees
   under `units: {length: mm, angle: deg}`.

### Requirement SA-03: Part files are pinned, bounded and local

**User Story:** As a reviewer, I want a replay to prove that it used the same STEP bytes, and I want a
sidecar unable to make the tool open any file outside its own folder.

#### Acceptance Criteria

1. WHEN a part is loaded THE SYSTEM SHALL read the file at `step.file` relative to the sidecar's
   folder and compare the SHA-256 of its bytes with `step.sha256`, written as 64 lowercase hexadecimal
   characters.
2. IF the path is absolute, holds a `..`, `.` or empty segment, holds a backslash or a NUL, or any
   component under the sidecar's folder is a symbolic link THEN THE SYSTEM SHALL refuse the part and
   name `parts[i].step.file`, and SHALL NOT open or stat any path outside the sidecar's folder.
3. IF the file is missing, is not a regular file or is larger than 50,000,000 bytes THEN THE SYSTEM
   SHALL refuse the part and name `parts[i].step.file`, and SHALL NOT read it.
4. IF the hash differs from `step.sha256` THEN THE SYSTEM SHALL refuse the part, name
   `parts[i].step.sha256`, and SHALL NOT pass the file to the STEP reader.
5. IF the sidecar lists more than 16 parts, fewer than two parts or one part id twice THEN THE SYSTEM
   SHALL refuse the sidecar and name `parts`.

### Requirement SA-04: STEP content is read in millimetres or refused

**User Story:** As an engineer, I want an inch file and a metre file read at the right size, and a
file whose unit I cannot trust refused.

#### Acceptance Criteria

1. WHEN a STEP file is read THE SYSTEM SHALL read its declared length unit and accept millimetre,
   centimetre, micrometre, metre, inch and foot, and SHALL return solids whose coordinates are in
   millimetres.
2. IF the file cannot be read as STEP, declares no length unit, declares a unit outside that list or
   declares more than one different unit THEN THE SYSTEM SHALL refuse the file and state the reason.
3. IF the file holds no solid THEN THE SYSTEM SHALL refuse it.
4. WHEN `step.solid` is a non-negative integer THE SYSTEM SHALL select the solid at that index of the
   importer's order. WHEN it is text THE SYSTEM SHALL select the one solid with that name.
5. IF the index is out of range, or the name matches no solid or more than one solid THEN THE SYSTEM
   SHALL refuse the part and name `parts[i].step.solid`.
6. IF the selected solid is not valid, has a volume that is not finite and positive, or has a bounding
   box that is not finite THEN THE SYSTEM SHALL refuse the part and name `parts[i].step.solid`.
7. WHEN a sidecar with two generated STEP files loads THE SYSTEM SHALL return solids whose volumes
   equal the volumes of the written shapes within a relative 1e-6.

### Requirement SA-05: One typed assembly

**User Story:** As a downstream consumer, I want the loader to return the shared `Assembly` or a
refusal, so that a value that exists is usable.

#### Acceptance Criteria

1. WHEN a sidecar loads THE SYSTEM SHALL return an `Assembly` whose parts are the selected solids by
   part id, whose joint, deviation and requirement are the `JointSpec`, `DeviationSpec` and
   `RequirementSpec` of the sidecar, and whose source names the sidecar file and the SHA-256 of its
   bytes.
2. IF a joint, deviation or requirement names a part id that `parts` does not list THEN THE SYSTEM
   SHALL refuse the sidecar and name the field, such as `joint.fixed_part`.
3. IF a joint joins a part to itself, an axis or direction is not a unit vector, a range is reversed
   or out of bounds, a joint or requirement type is unknown, or a requirement names one part twice
   or a minimum that is not positive THEN THE SYSTEM SHALL refuse the sidecar and name the section and
   the field.
4. WHEN a sidecar loads and its values are written back with `Sidecar.to_text` THE SYSTEM SHALL load
   the written text to an equal sidecar.
5. WHEN a sidecar is loaded twice from the same bytes THE SYSTEM SHALL return equal assemblies.

### Requirement SA-06: `arena assembly validate`

**User Story:** As an engineer, I want one command that tells me whether my sidecar loads.

#### Acceptance Criteria

1. WHEN `arena assembly validate SIDECAR` loads THE SYSTEM SHALL print the assembly id, the source,
   each part with its file, hash, volume and bounding box, the joint, the deviation and the
   requirement, state that nothing was measured, and exit 0.
2. WHEN `--json` is given THE SYSTEM SHALL print one JSON document with the same content.
3. IF the sidecar is refused THEN THE SYSTEM SHALL print `refused: <field>: <reason>` on standard error,
   or `{"valid": false, ...}` on standard output with `--json`, and exit 2.
4. WHEN `arena assembly` is run THE SYSTEM SHALL delegate to `src/tolerance_arena/assembly/cli.py`
   through one hook in `cli.py`, and the existing commands SHALL behave as before.

### Requirement SA-07: `arena assembly inspect`

**User Story:** As an engineer, I want to read what a STEP file holds before I write its sidecar.

#### Acceptance Criteria

1. WHEN `arena assembly inspect FILE.step` runs THE SYSTEM SHALL print the file size, the SHA-256, the
   declared length unit and, for each solid, its index, name, volume in mm^3, bounding box in mm and
   validity, and exit 0.
2. WHEN `--json` is given THE SYSTEM SHALL print one JSON document with the same content.
3. WHEN a solid is invalid THE SYSTEM SHALL list it with `valid` false and not refuse the file.
4. IF the file is a symbolic link, is not a regular file, is larger than 50,000,000 bytes or cannot be
   read as STEP with a known unit THEN THE SYSTEM SHALL print `refused: <reason>` and exit 2.

### Requirement SA-08: Samples, documentation and mutants

**User Story:** As a reader, I want sample files I can regenerate and a page that states the rules, so
that the proof of this issue reproduces.

#### Acceptance Criteria

1. WHEN `scripts/make_assembly_samples.py` runs THE SYSTEM SHALL write two STEP files and one sidecar
   under `fixtures/assembly/`, byte-identical to the committed files.
2. WHEN `docs/assembly-sidecar.md` is read THE SYSTEM SHALL state the schema, every refusal, what the
   importer does with inch, foot and metre files, and the limits of the importer.
3. WHEN a guard of `sidecar.py`, `step_import.py` or `assembly/cli.py` is removed THE SYSTEM SHALL fail
   a test, shown by an `SX` mutant for each guard.
