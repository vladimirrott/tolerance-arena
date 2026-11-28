---
inclusion: always
---

# Structure

## Layout rules

- One verifier. The CLI, the API, the viewer and the AI tools call the same functions and receive the same result objects.
- Native CAD runs in its own process once workers arrive (M0). Never pickle OCCT shapes or share them between processes.
- Evidence files belong to the evidence module. Nothing else writes run directories.
- Create a directory only when real work starts in it. No empty packages.

## B0 package (`src/tolerance_arena/`, flat)

| Module | Job |
|---|---|
| `oracle.py` | The analytic reference clearance. Imports only `math`. Shares no code with the native path. |
| `fixture.py` | Fixture constants and the build123d construction of `pin` and `obstacle`. |
| `native.py` | The direct OCP distance query. Raises `NativeQueryError` on any failed or implausible result. |
| `verify.py` | Scenario and result models, the verdict rules, the sweep and its campaign conclusion. |
| `cli.py` | `verify` and `sweep` commands, text and JSON output, exit codes 0, 1 and 2. |

Migrate to the planned module tree in `docs/community-spec.md` section 12.2 only when Kiro needs those boundaries.

## Tests (`tests/`)

- `test_repo_contract.py`: `.kiro` tree, steering front matter, spec traceability, license hash. Needs no CAD.
- Files that need the kernel carry `pytestmark = pytest.mark.native`.
- Fixture truth comes from the oracle and from first-principles geometry (volume, bounding box, centre), never from a value copied out of the code under test.
