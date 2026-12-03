# Analyst evaluation rungs

Issue #35 phase 1 built the four rungs that `docs/analyst-evaluation-protocol.md` registers. Each
rung is an annotated tag in this clone. The owner fetches the tags into the main checkout before
the live matrix runs. No live call happened while the rungs were built or checked.

## Rungs

| Rung | Full SHA | Base | What it adds |
|---|---|---|---|
| `eval-v0` | `2eb89505b3af535ccf22a3261e645f6aa85ba5cd` | main at issue #29 | The declared narrower parameter box. This is the protocol's v0. |
| `eval-v1` | `9fb3683cd0d83cea1b98a6016b63b005d67cae36` | `eval-v0` | Issue #30, the analyst problem in the first message (`63364c6`), and issue #31, a measured run ends with a labelled `FailureAnalysis` (`af9aeb1`). |
| `eval-v2` | `ac04e0796976cfe561d47fcc679f96df834ffd3c` | `eval-v1` | Issue #32, boundary-value sampling in the analyst prompt (`9b0412d`). |
| `eval-v3` | `17da35f5b8d5bf9ba1729b11f1d38c98f7012278` | `eval-v2` | Issue #33, verifier-derived coverage in scenario evaluations (`a8b4f69`). |

The rungs carry the code, prompts, tests and mutants of their issues on the v0 base. Provenance
docs stayed on main. Later main commits, such as the MCP server and the Kiro hooks, are not in
the rungs, because the protocol compares analyst tuning on the v0 base.

## Offline verification

Each tag was exported with `git archive` into `runs/rung-<tag>`, given a local `git init` for the
repository-contract test, and linked to this clone's `.venv`. The gates ran in the export on
2026-12-02:

```
cd runs/rung-<tag>
bash scripts/check-fast.sh
bash scripts/check-agents.sh
```

| Rung | `check-fast.sh` | `check-agents.sh` |
|---|---|---|
| `eval-v0` | 657 passed, 187 deselected | 332 passed, 818 deselected |
| `eval-v1` | 663 passed, 187 deselected | 346 passed, 824 deselected |
| `eval-v2` | 663 passed, 187 deselected | 347 passed, 824 deselected |
| `eval-v3` | 671 passed, 187 deselected | 350 passed, 832 deselected |

Each `check-agents.sh` run also printed that all collected tests belong to a gate. The geometry
gate was not run on the exports: the rungs change no native path, and the analyst tests use the
oracle-backed measure.

The first export attempt linked `.venv` as one symbolic link. `test_kiro_tree_is_not_gitignored`
failed because `git check-ignore` refuses a path beyond a symbolic link. The exports were rerun
with a real `.venv` directory holding links to the environment's entries, and every fast gate
passed as recorded above. One v1 run also hit the timing-sensitive `active_seconds` comparison in
`test_without_a_box_describe_problem_equals_the_output_before_the_box_existed`; the rerun passed
with no code change.