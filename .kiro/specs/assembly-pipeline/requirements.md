# Requirements Document

## Introduction

Issue 53 runs the existing check chain on an assembly. `arena assembly verify`, `sweep`, `search`,
`replay` and `report` take a sidecar assembly (a sidecar file plus STEP files) or a named
parametric family, and produce a clearance result, a sampled sweep, a ledger, an evidence bundle
and a one-page report. They use the same verdicts, the same three numerical settings, the same
credit ledger and the same bundle and report layout as the rotating pin.

The pin commands (`arena verify`, `sweep`, `search`, `replay`, `report`) and every existing test
stay as they are. The scenario domain (0 to 90 degrees, plus or minus 1.2 mm) and the checked pair
pin/obstacle stay constants of the pin path. The assembly path passes its own domain and pair in.

Out of scope: the sidecar and STEP loader (issue 50), pose placement and measurement (issue 51),
the family catalogue (issue 52), the viewer (issue 54) and the worked sample (issue 55). A search
or a sweep is a finite sample and never says an assembly is safe.

## Requirements

### Requirement AP-01: The pin path does not change

**User Story:** As a maintainer, I want the pin commands to behave exactly as before, so that the new path cannot hide a regression in the verified fixture.

#### Acceptance Criteria

1. WHEN any pin command (`verify`, `sweep`, `search`, `replay`, `report`) runs with the same arguments before and after this change THE SYSTEM SHALL print byte-identical standard output and return the same exit code.
2. THE SYSTEM SHALL keep `ANGLE_RANGE_DEG`, `OFFSET_RANGE_MM`, `CHECKED_PAIR`, `FIXTURE_NAME` and the three numerical-setting constants unedited, and SHALL supply the assembly domain and pair by argument with defaults equal to those constants.
3. WHEN a pin scenario lies outside 0 to 90 degrees or plus or minus 1.2 mm THE SYSTEM SHALL still refuse it, whatever domain an assembly check uses in the same process.
4. THE SYSTEM SHALL pass the existing test suite without an edited expectation of an existing test, except the list of spec directory names in `tests/test_repo_contract.py`, which gains `assembly-pipeline`.

### Requirement AP-02: Verify one pose of an assembly

**User Story:** As an engineer, I want to check one pose of my assembly against its clearance requirement, so that I get the same verdict vocabulary as for the pin.

#### Acceptance Criteria

1. WHEN `arena assembly verify` receives a sidecar path or a family id, a joint value and a deviation value THE SYSTEM SHALL measure the minimum distance between the two parts of the requirement and return a clearance result with a verdict of `satisfied`, `violated` or `indeterminate`, the reason codes, the witness points and the three numerical settings.
2. THE SYSTEM SHALL take the checked pair, the requirement minimum, the joint range and the deviation range from the assembly requirement, joint and deviation, and SHALL name that pair in the result and in its scope statement.
3. THE SYSTEM SHALL decide the verdict with the same decision rule as the pin (`classify_clearance`), using the requirement minimum as the engineering requirement and the unchanged ambiguity band.
4. THE SYSTEM SHALL state in every result that only the declared pair at the declared pose was checked and that nothing else was checked.

### Requirement AP-03: Declared domain, never clamped

**User Story:** As a reviewer, I want a pose outside the declared ranges refused, so that no result describes a scenario the assembly never allowed.

#### Acceptance Criteria

1. IF a joint value lies outside the joint range, or a deviation value lies outside the deviation range, or either is not a finite number, a boolean or text, THEN THE SYSTEM SHALL refuse the scenario with a reason and SHALL NOT measure, clamp or round it.
2. WHEN a search proposes a candidate THE SYSTEM SHALL draw it only inside the declared joint and deviation ranges, and WHEN a request is refused THE SYSTEM SHALL record a rejected ledger entry that spends no credit and no native query.
3. THE SYSTEM SHALL read the search bounds from the assembly, and SHALL NOT widen them beyond the declared ranges.

### Requirement AP-04: Fail closed on measurement problems

**User Story:** As a reviewer, I want a failed or doubtful measurement to stay open, so that an assembly never passes on a missing number.

#### Acceptance Criteria

1. IF the measurement raises a native query error, a placement error or a fixture error THEN THE SYSTEM SHALL return an `indeterminate` result with the reason code `kernel_query_failed` or `fixture_check_failed` and no measured value, and SHALL NOT replace the value with a reference.
2. IF the distance is not finite, or the measurement does not agree with its reference within the oracle tolerance, or the relation is not `separated` THEN THE SYSTEM SHALL NOT return `satisfied`.
3. WHEN a family supplies an analytic reference gap THE SYSTEM SHALL compare the kernel distance with it, and WHEN no reference exists (a STEP assembly) THE SYSTEM SHALL compare it with an independent second measurement of the same pose and record which of the two it used.
4. WHEN the distance lies within the ambiguity band around the requirement THE SYSTEM SHALL return `indeterminate` and SHALL NOT round it to either side.

### Requirement AP-05: Sampled sweep on a grid

**User Story:** As an engineer, I want a coarse grid check, so that I see the clearance over the range and what the grid cannot see.

#### Acceptance Criteria

1. WHEN `arena assembly sweep` receives a grid of joint values and deviation values THE SYSTEM SHALL validate every grid point against the declared ranges before any measurement, and refuse the whole grid if one point is invalid.
2. WHEN the grid is evaluated THE SYSTEM SHALL return the results in joint-major grid order, the verdict counts, the smallest measured distance and the conclusion `failure_found`, `no_failure_found` or `inconclusive` by the existing aggregation rule.
3. THE SYSTEM SHALL start the scope statement with `Sampled grid only`, state the point count and the spacing, and say that nothing between the grid points, no other pair and no other assembly was checked.
4. WHEN the four-point grid of a planted family case is swept THE SYSTEM SHALL read the requirement as met at every point, and the planted violation SHALL lie outside that grid.

### Requirement AP-06: Bounded search with the same ledger

**User Story:** As an engineer, I want a bounded seeded search, so that a failure the grid misses is found within a stated cost.

#### Acceptance Criteria

1. WHEN `arena assembly search` runs with a budget, a seed and a strategy THE SYSTEM SHALL charge one credit before each evaluation through the existing ledger, run the diagnostics first, then the chosen strategy, and SHALL NOT spend more credits than the budget.
2. THE SYSTEM SHALL count credits and native queries apart, so that the ledger native-query total equals the number of calls to the measurement function.
3. WHEN a candidate is `violated` THE SYSTEM SHALL confirm it with a fresh query that bypasses the cache before recording a finding.
4. WHEN the same strategy, seed, budget and assembly run twice THE SYSTEM SHALL propose the same candidates in the same order.
5. WHEN the default budget is used on a planted family case THE SYSTEM SHALL find the planted violation, and WHEN a search ends without a finding THE SYSTEM SHALL report only its sampled scope.
6. THE SYSTEM SHALL keep the meaning of the budget, the credit ledger and the ambiguity band unchanged from the pin search.

### Requirement AP-07: Evidence bundle that binds its sources

**User Story:** As a reviewer, I want a bundle that names the exact files and version it was measured on, so that the result can be checked later.

#### Acceptance Criteria

1. WHEN a search finds a confirmed violation THE SYSTEM SHALL write a bundle holding the assembly provenance, the scenario, the stored result, the counterexample with its replay policy, the events, the report and a manifest with the hash of every file.
2. WHEN the assembly comes from a sidecar THE SYSTEM SHALL record the SHA-256 of the sidecar file and of every STEP file it references, and WHEN it comes from a family THE SYSTEM SHALL record the family id, the family version and the parameters.
3. IF a result is not a confirmed violation THEN THE SYSTEM SHALL refuse to write a bundle.
4. THE SYSTEM SHALL write canonical JSON and SHALL seal the manifest and counterexample, as the pin bundle does.
5. WHEN `arena replay` is given an assembly bundle, or `arena assembly replay` is given a pin bundle, THE SYSTEM SHALL refuse it with the reason and SHALL NOT measure.

### Requirement AP-08: Replay offline and fail closed

**User Story:** As a reviewer, I want to replay a stored bundle without a model or a network, so that I can trust the verdict without trusting the run that produced it.

#### Acceptance Criteria

1. WHEN `arena assembly replay` runs on an unchanged bundle THE SYSTEM SHALL re-measure the stored scenario, compare the verdict exactly and the distance within 1e-5 mm, and report `match`, with no agent runtime, model, web server or network client imported.
2. IF a STEP file, the sidecar or the family version differs from the recorded hash or version, THEN THE SYSTEM SHALL refuse the replay before any measurement and SHALL name the changed file or the recorded and current version in the reason.
3. IF any bundle file, seal, manifest hash or cross-reference is changed, including a bundle whose manifest alone was recomputed after the change, THEN THE SYSTEM SHALL refuse the replay before any measurement. A bundle changed and resealed consistently in every document cannot be told from a genuine one by hashes; for such a bundle THE SYSTEM SHALL still re-measure and let the verdict and distance comparison decide, and the report SHALL NOT call the bundle tamper-proof.
4. IF a recorded file is missing at its recorded path THEN THE SYSTEM SHALL refuse the replay with the file name, and SHALL NOT fall back to another file.
5. THE SYSTEM SHALL NOT replace the stored result with the replayed one.

### Requirement AP-09: Report from stored records only

**User Story:** As a reader, I want one page whose numbers all come from the stored result, so that nothing on it was computed or typed by hand.

#### Acceptance Criteria

1. WHEN `arena assembly report` runs on a bundle THE SYSTEM SHALL validate the bundle seals and links before rendering, and SHALL refuse a changed bundle instead of summarising it.
2. THE SYSTEM SHALL copy every number on the page from a stored record (result, scenario, provenance or manifest) and SHALL compute no engineering number.
3. THE SYSTEM SHALL name the checked pair, the requirement, the joint kind with its unit, the sources with their hashes or the family with its version, the scope limits and the replay command.
4. THE SYSTEM SHALL escape bundle text the same way the pin report does, and the HTML page SHALL request nothing from outside the file.
5. WHEN the pin report renders THE SYSTEM SHALL produce the same bytes as before this change.

### Requirement AP-10: Commands and exit codes

**User Story:** As a user, I want the five assembly commands to behave like the pin commands, so that scripts can treat them alike.

#### Acceptance Criteria

1. THE SYSTEM SHALL provide `arena assembly verify`, `sweep`, `search`, `replay` and `report`, each taking a sidecar path or a family id, and each with `--json` where the pin command has it.
2. THE SYSTEM SHALL map outcomes to exit codes with the pin function `exit_code_for`: 0 for `satisfied` and `no_failure_found`, 1 for `violated` and `failure_found`, 2 for `indeterminate`, `inconclusive`, a replay mismatch, a refused input and a refused bundle, and 130 for a cancelled search. A matching replay of a violated bundle exits 1, as the pin replay does.
3. IF both a sidecar path and a family id are given, or neither, THEN THE SYSTEM SHALL exit 2 with a usage message.
4. THE SYSTEM SHALL run offline, read no environment variable for a credential, and import no model client.

### Requirement AP-11: Guards are mutation-tested and the gates stay green

**User Story:** As a maintainer, I want every new guard backed by a mutant a test kills, so that a guard cannot be removed unnoticed.

#### Acceptance Criteria

1. THE SYSTEM SHALL have at least one mutant in `scripts/mutation_check.py` for each new guard (the domain check, the fail-closed measurement rules, the provenance hash checks, the replay refusals, the bundle kind check, the budget and the report number rule), and a named test SHALL kill each.
2. WHEN `scripts/check-fast.sh`, `scripts/check-geometry.sh` and `scripts/check-agents.sh` run THE SYSTEM SHALL pass, and no `MIN_TESTS` floor SHALL be lowered.
3. WHEN new tests join a gate THE SYSTEM SHALL raise that gate floor to the new count.

### Requirement AP-12: Documentation states the scope

**User Story:** As a user, I want the sidecar document to say what the assembly commands do and do not claim, so that I read a result at its real size.

#### Acceptance Criteria

1. WHEN the assembly commands are released THE SYSTEM SHALL describe in `docs/assembly-sidecar.md` the five commands, the bundle provenance, the replay refusals, the reference rule of AP-04 and the exclusions, following `.kiro/steering/writing.md`.
2. WHEN the task that closes issue 53 is committed THE SYSTEM SHALL record the proof (chain output for one family and one STEP sidecar, unchanged pin output, gate output and the mutant run) in `docs/assembly-sidecar.md` and in the K40 record of `docs/KIRO_USAGE.md`. The owner excluded `docs/progress.md` and `docs/development-log.md` from this commit.
