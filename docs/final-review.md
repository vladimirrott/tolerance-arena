# Final review

Issue 38. Reviewed commit: `01b6303524298eebf4006aef9fdda0c6d2c7a986` (main, clean tree at
start). Reviewer: Kiro CLI 3.8.1 (`kiro-cli --version`), model `amazon-ergo`, invoked as
`kiro-cli chat --no-interactive`. Date: 2026-12-03. The session ran offline except
`gh issue view 38` and the Kiro CLI calls this issue names. No Groq call, no `GROQ_API_KEY`.
Credits: `kiro-cli chat --no-interactive --wrap never "/usage"` read 3032.76 of 4000 bonus credits
used at the start and 3401.54 of 4000 bonus credits used at the end, a difference of 368.78. The same command
ran at both ends with no other flags.

Method: five lanes, one after the other. Lane 1 read `src/` for correctness. Lane 2 looked for
tests that cannot fail and confirmed each suspect with a quick mutation in a scratch copy under
`runs/lane2`, a restore from a pristine copy and a SHA-256 comparison. Lane 3 traced the counts
in `README.md` to a command and checked the test, mutant, gate and file counts from the disk
side. Lane 4 covered secrets, workflow pins, license notices, the install and container download
steps and the demo build. Lane 5 looked for dead code, needless abstraction and comments that
restate the code. A finding is a lead. Each one was reproduced before it was fixed.

## Lane 1: code correctness in src/

**F1. `src/tolerance_arena/assembly/results.py:74-78`, fixed.** `AssemblyMeasurement` checked
`repeat_distance_mm` for finiteness but not for sign. Reproduction:

```text
measurement(1.0, repeat_mm=-0.1)  -> accepted
evaluate(...)                     -> pydantic ValidationError from AssemblyClearanceResult
```

A negative second measurement is not a distance. The measurement boundary now refuses it:
`repeat_distance_mm must be a finite float >= 0`. The test
`tests/assembly/test_assembly_results.py::test_a_repeat_distance_must_be_finite_and_not_negative`
failed before the fix with `DID NOT RAISE ValueError` for `-0.1` and passes after. The same test
pins the existing non-finite guard for `nan`, `inf` and `-inf`.

No other correctness defect was reproduced in `src/`. The duplicate status guard in `search.py`
is recorded under lane 5.

## Lane 2: tests that cannot fail

Each suspect was mutated in `runs/lane2` with `PYTHONPATH` pointed at the scratch `src`, then the
pristine file was restored and its SHA-256 compared. The full fast suite was also run for the
suspects that survived their own test file. The scratch copy has no `.git`, so three tests fail
there for reasons unrelated to any mutant (`test_the_wrapper_finishes_within_one_second_and_never_blocks`
and two `test_repo_contract.py` tests); a pristine control run printed the same three failures.
A mutant is a survivor only when it adds no failure beyond those three.

**F2. `tests/test_verify_invariants.py:368-369`, fixed.** The two `scope_statement` cases in
`test_a_sweep_whose_summary_contradicts_its_results_is_refused` pass even when the prefix guard
is removed, because `""` and `"All poses were checked."` are also rejected by the later
`"spacing"` guard. Reproduction: replacing
`if not self.scope_statement.startswith(SCOPE_PREFIX)` with `if False` left all 154 tests in
`tests/test_verify.py` and `tests/test_verify_invariants.py` green. The case
`{"scope_statement": "Grid spacing was checked."}` now pins the prefix guard. The same mutation
fails that one case and passes nothing else.

**F3. `src/tolerance_arena/replay.py:336-337`, fixed.** `replay_verification_result` refuses a
stored result with two constraints, but no test reached that guard. The `exactly one constraint`
test in `tests/test_replay.py:486` calls `replay_bundle`, which has its own check. Reproduction:
the mutation left 55 tests in `tests/test_replay.py` green and added no failure to the full fast
suite. The new
`test_verification_replay_refuses_a_result_with_two_constraints` builds a two-constraint
`VerificationResult` and expects `ReplayError`. The mutation now fails that test.

**F4. `src/tolerance_arena/verify.py:392-393`, fixed.** `evaluate` rejects a non-`Variation`
argument, and no test exercised that guard. The mutation was killed only after
`test_variation_must_be_a_variation_instance` was added to `tests/test_verify.py`. The same test
covers the sweep entry point.

**F5. `src/tolerance_arena/verify.py:487-488`, rejected with reproduction.** The sweep's own
non-`Variation` guard is redundant: `sweep` passes the value to `evaluate`, which raises the same
`InvalidScenario` with the same message. Reproduction: replacing the sweep guard with `if False`
left `test_variation_must_be_a_variation_instance` and the full fast suite at the three baseline
failures. No behavior changes, so the guard stays and no test is claimed for it.

**F6. `src/tolerance_arena/api.py:524`, fixed.** `create_run` rejects a verify payload whose keys
are not exactly `kind`, `angle_deg` and `offset_mm`, and no test exercised that check.
Reproduction: the mutation left `tests/test_api.py` green (32 passed) and added no failure to the
full fast suite. `test_invalid_run_input_is_rejected_before_any_query` now carries an extra-key
payload and a missing-key payload. The mutation fails that test.

**F7. `src/tolerance_arena/api.py:545`, fixed.** The search payload guard is the only thing that
turns a missing `spec` into a 422 instead of a `KeyError` and a 500. Reproduction: the mutation
left `tests/test_api.py` green. `test_a_search_run_needs_exactly_its_declared_keys` now covers a
missing `spec` and an extra key, and the mutation fails it.

**F8. `src/tolerance_arena/api.py:647`, fixed.** A failed fixture query must not export meshes.
Reproduction: replacing `if clearance.minimum_distance_mm is not None` with `if True` left
`tests/test_api.py` green. `test_a_failed_fixture_query_writes_no_mesh` now uses an exporter that
records calls and asserts it is never called for a failed query. The mutation fails it.

**F9. `src/tolerance_arena/api.py:393`, fixed.** The token bucket constructor refuses a
non-positive or non-finite rate or burst, and no test exercised it. Reproduction: the mutation
left `tests/test_api.py` green. `test_the_token_bucket_refuses_a_non_positive_or_non_finite_rate`
now covers zero, negative, NaN and infinite values. The mutation fails all five cases.

**F10. `src/tolerance_arena/agents/repair.py:225-228`, rejected with reproduction.** The
summary evidence-set check cannot differ from the proposal set in this build:
`RepairCampaign.approved_evidence()` returns one result, and `validate_analysis` already refuses
any other id. Reproduction: replacing `if summary and self._proposal is not None` with `if False`
left all 406 agent tests green. The guard stays as defence for a future multi-evidence campaign;
no test is claimed for it.

**F11. `src/tolerance_arena/cli.py:1297`, rejected with reproduction.** The `serve` port guard is
redundant with `api.make_server`, which validates the same range. Reproduction: removing the CLI
guard left `tests/test_cli.py` and `tests/test_typed_cli.py` green, and
`arena serve --port 70000` still exits 2 because `api.serve` raises `ValueError` and `_serve`
catches it. The user-visible exit code is unchanged.

**F12. `tests/test_oracle.py:67`, fixed.** The monotonicity property compared floats exactly and
failed on a 5.07e-15 mm offset difference: `29.37434711321714 <= 29.374347113217134` was false.
Reproduction: `.venv/bin/python -m pytest
tests/test_oracle.py::test_property_the_gap_never_shrinks_when_the_obstacle_moves_outward -q -p
no:cacheprovider` failed with that example. The test now allows a 1e-12 mm absolute roundoff.
Five consecutive runs passed.

## Lane 3: claims in README.md and docs/

Every count below was checked from the disk side in this checkout.

- `pytest --collect-only` printed `4291 tests collected` at the reviewed commit, split into 3436
  fast, 380 native, 464 agents and 11 install tests. After the fixes it prints 4305: 3450 fast,
  380 native, 464 agents and 11 install.
- `scripts/mutation_check.py` holds 1601 `MUTANTS` entries. No mutant was added: this issue is a
  review, and the mutation step of the issue instructions does not apply.
- `.kiro/steering/` holds 10 files, `.kiro/specs/` 15 directories and `.kiro/hooks/` 5 files, as
  the README says.
- `bash scripts/check-web.sh` printed `OK check-web: 204 tests passed, typecheck and build clean`.

**F13. `README.md:251`, fixed.** "Three Python gates split the 4291 tests" was wrong: the three
gates select 4280 tests, and the 11 install tests run only through `scripts/check-install.sh`.
The sentence now names four Python gates and the install route, and the counts are 4305, 3450,
380, 464 and 11.

**F14. `README.md:257`, fixed.** The web gate printed 204 tests, not 197. The line now says 204.

**F15. `README.md:260`, fixed.** "The repository has no CI workflow" was contradicted by
`.github/workflows/docs.yml`. The line now says that no CI workflow runs the gates and one
workflow publishes the docs site.

**F16. `README.md:326`, fixed.** The evidence index holds 44 rows at the reviewed commit, not 42:
36 `passed`, 5 `executed`, 1 `blocked` and 2 `planned`. Adding K52 makes 45 rows: 37 `passed`,
5 `executed`, 1 `blocked` and 2 `planned`. The line now carries those counts and a sentence naming
the final review model, surface, date and credits.

**F17. `docs/progress.md:24-31`, fixed.** The current-count rows and the test-count paragraph now
read 4305 collected, 3450 fast, 380 native, 464 agents and 11 install, with floors 3450, 380 and
464. Historical rows keep their dated counts.

**F18. `docs/KIRO_USAGE.md`, deferred.** The "What exists" table has two `Clearance report`
rows, one naming K18 and one naming K18 and K25, and the "Installed surfaces" table repeats the
Kiro CLI row with different session lists. These are merge artifacts, not false claims about the
code. They are left unchanged because parallel clones edit this file and the review's own rows
are append-only.

## Lane 4: security

**F19. Secrets, rejected after a scan.** A scan of every tracked blob and every blob in
`git rev-list --all` looked for Groq, OpenAI, GitHub and AWS key shapes and private-key blocks.
The only hit is `tests/test_coverage_plot.py:111`, a 28-character synthetic literal (`gsk_` plus
24 alphanumeric characters) that the test uses to prove a record with a credential is refused.
It is test data, not a credential. `.env.example` holds placeholders only. No secret is printed
here.

**F20. `.github/workflows/docs.yml`, no finding.** `actions/checkout`, `actions/setup-node`,
`actions/upload-pages-artifact` and `actions/deploy-pages` are pinned to full commit SHAs.
`persist-credentials: false` is set, the build job has `contents: read`, only the deploy job has
`pages: write` and `id-token: write`, mdBook 0.4.40 is checked against its SHA-256, and the demo
uses `npm ci --ignore-scripts`.

**F21. `LICENSE` and `THIRD_PARTY_NOTICES.md`, no finding.** `sha256sum LICENSE` prints
`6fc9e709ccbfe0d77fbffa2427a983282be2eb88e47b1cdb49f21a83b4d1e665`, the value pinned by
`tests/test_repo_contract.py:28`. The notices file lists 118 locked packages, names Strands as
Apache-2.0 and OCCT as LGPL-2.1 with an exception, and `tests/test_notices.py` ties its rows to
`uv.lock` and `web/package-lock.json`.

**F22. `install.sh:155-178`, deferred.** The script downloads the uv installer over HTTPS and
runs it with `sh` after the user confirms, but it does not verify a checksum or pin a uv version.
A compromised download endpoint would execute code in the user's account. A fix needs a reviewed
version and checksum, which this offline session cannot fetch. The prompt and the HTTPS URL are
the current mitigations.

**F23. `Containerfile:10`, deferred.** The base image uses the moving
`python:3.12-slim-bookworm` tag. The comment records the digest seen on 2026-12-03 and says to
pin it for a reproducible base. That is a release hardening choice, not a source defect, so the
tag is unchanged.

**F24. Demo build, no finding.** `npm ci --offline --ignore-scripts` restored `web/node_modules`
from the local cache. `npm run build:demo -- --outDir /tmp/ta-demo-38 --emptyOutDir` built the
static demo and `.venv/bin/python scripts/check_demo.py --dist /tmp/ta-demo-38` printed
`OK check_demo: 55 files, no other origin, every data file present`. The temporary build was
removed.

## Lane 5: simplification

**F25. `src/tolerance_arena/search.py:370-373`, fixed.** Two identical
`if ledger.status != "running": raise lg.SearchStopped(...)` statements ran in a row. One was
removed. The gates cover the behavior.

**F26. `src/tolerance_arena/omissions.py:643`, fixed.** `render_json` had no caller in `src/`,
`tests/` or `scripts/`. It was removed. `write_bundle` still writes the same JSON.

**F27. `src/tolerance_arena/replay.py:414`, deferred.** `distance_is_close` is a test helper in
production code, used only by `tests/test_api.py`. It stays because it is the replay comparison
rule itself, and moving it would copy that rule into the test.

**F28. `src/tolerance_arena/worker.py:102` and `src/tolerance_arena/api.py:83`, deferred.** Both
modules define the same `_reject_constant`. The two copies are two lines each and private; a
shared import would couple the HTTP layer to the worker for no behavioral gain.

## Fixes and gates

Fix commits on main, one per step:

- `3575a59` report skeleton.
- `b2bfe36` the code and test fixes of lanes 1, 2 and 5.
- `f233cfb` the progress counts.
- `d8bed75` the full report.
- `7c6c699` and `9da498a` the K52 evidence row and paragraph.
- `8d16904` the README counts.
- The final commit that contains this paragraph: the credit totals, the last report edits and the
  final gate run.

Final gate output on the fixed tree:

```text
OK check-fast: 3450 tests passed, no native query issued
OK check-geometry: 380 native tests passed
OK check-agents: 464 tests passed; all 4305 collected tests belong to a gate
OK check-web: 204 tests passed, typecheck and build clean
OK design: no refused pattern in web
OK check-docs: 20 pages, 0 broken links
OK check_demo: 55 files, no other origin, every data file present
```

The `MIN_TESTS` floors are 3450, 380 and 464. `check-install.sh` was not run: it needs a network,
uv, podman and container images, and this session was offline.
