# Contributing to ToleranceArena

ToleranceArena is a prototype that one person maintains. A small, tested change that follows the rules below is easy to review. A large change that arrives without an issue is not.

You need no API key for any of the paths below. The verifier, the search, the replay, the viewer and every gate run offline.

## Quick start

```sh
git clone https://github.com/vladimirrott/tolerance-arena
cd tolerance-arena
uv sync --locked                       # runtime and the dev tools (pytest, hypothesis, ruff, mypy)
git config core.hooksPath .githooks    # run the gates before every push
bash scripts/check-fast.sh             # ruff, format, mypy --strict, the tests that need no kernel
```

The project pins Python 3.12 (`requires-python` is `>=3.12,<3.13`) and uses [uv](https://docs.astral.sh/uv/) for the locked environment; `docs/progress.md` records uv 0.13.10. The suite is observed on Ubuntu 26.04 only, and the 1e-5 mm kernel tolerance was measured there. Results on another system may differ.

Two optional installs add the rest of the gates:

```sh
uv sync --locked --group agents        # the Strands analyst runtime, for check-agents.sh
npm ci --prefix web                    # the viewer's packages, for check-web.sh
```

## The gates

Ten scripts check this repository. Each exits 0 only when its checks pass. The five that run tests (`check-fast.sh`, `check-geometry.sh`, `check-agents.sh`, `check-web.sh` and `check-install.sh`) also require a floor of tests and print their count.

| Script | What it runs | What it needs |
|---|---|---|
| `scripts/check-fast.sh` | `ruff check`, `ruff format --check`, `mypy --strict` on `src/`, and pytest on every test that needs neither the kernel nor the agent runtime, under a hard timeout (`FAST_TIMEOUT_S`, 600 s by default) | `uv sync --locked` |
| `scripts/check-geometry.sh` | the tests marked `native`, which run the real OCCT kernel, under a hard timeout (`GEOMETRY_TIMEOUT_S`, 900 s by default) | `uv sync --locked` |
| `scripts/check-agents.sh` | the tests marked `agents`, then a count that proves every collected test belongs to exactly one gate | `uv sync --locked --group agents` |
| `scripts/check-web.sh` | `npm run typecheck`, `npm run build` and `npm test` in `web/` | `npm ci --prefix web` and Node (the gate passed on 22.20.0; other versions are untested) |
| `scripts/check-design.sh` | a scan of the `web/` source for the design patterns that `.kiro/steering/design.md` refuses | `uv sync --locked` |
| `scripts/check-docs.sh` | builds the mdBook site into a temporary folder and checks every internal link, asset and the share card | `mdbook` 0.4.40 (the version `.github/workflows/docs.yml` pins) |
| `scripts/check-demo.sh` | builds the public demo into a temporary folder and checks that it names no other origin, that every recorded data file is in the build and that the 0.8 mm recording is there; no workflow calls it | `npm ci --prefix web` and `uv sync --locked` |
| `scripts/check-ui.sh` | the fifteen user stories of `docs/user-stories.md` in a real browser against a real `arena serve`, with the real kernel and no model call; run it by hand, no workflow calls it | a built `web/dist`, Node and a global Playwright install |
| `scripts/check-mdbook-links.sh` | the link and asset check that `check-docs.sh` runs on a built site; run it alone on a book folder | a built site |
| `scripts/check-install.sh` | the install routes with real tools: wheel contents, a clean virtualenv, `uvx`, `install.sh`, the `Containerfile` and plain containers; the pre-push hook does not run it | `uv`, `git`, `podman` and a network |

`.githooks/pre-push` runs `check-fast.sh`, `check-geometry.sh` and `check-agents.sh` and refuses the push when one fails. It does not run `check-web.sh` or `check-design.sh`, so run those two yourself when you touch `web/`.

A gate fails closed. A missing runtime, a timeout or a count below the floor is a failure and never a skip. Each script holds its floor in a `MIN_TESTS=` line. Raise the floor in the same commit that adds tests to a gate, and lower it only with a recorded reason.

No test calls a model provider or any network. `tests/conftest.py` fails any test that opens an internet socket, and the agent tests run against a scripted model and a fake HTTP transport. Three scripts do call Groq and spend quota: `scripts/analyst_live_run.py`, `scripts/fixture_live_run.py` and `scripts/run_analyst_matrix.sh`. They need your own `GROQ_API_KEY`. Leave them alone unless you hold a key and the budget for it.

## How we work

**Test first.** Write the failing test, run it, and check that it fails for the reason you expect. Then write the smallest change that makes it pass. Count the tests a run selected: pytest reads zero selected tests as a pass, and a run that selected nothing proves nothing. Fixture truth comes from the closed-form oracle (`oracle.py`) and from first-principles geometry, never from a value copied out of the code under test.

**Add a mutation check for every guard.** `scripts/mutation_check.py` copies the tree, removes one guard at a time, and requires a test to fail for each removal. It reads each edit back, runs the suite under a time and memory cap, restores the pristine bytes and compares hashes, and runs a control before and after the batch. A mutant that survives means a guard has no test.

```sh
.venv/bin/python scripts/mutation_check.py --workdir runs/mut_demo --only '^RP' --python "$PWD/.venv/bin/python"
```

Give it an empty `--workdir` (the `runs/` folder is gitignored) and an absolute `--python`. The AG mutants need an interpreter that has the agents group.

**Every number in a document comes from command output.** Name the file or the command that produced it, and commit the two together. State what ran, where it ran and what it printed. A plan is not a result. Never write an accuracy or speed claim that no recorded run measured. The README makes none for the model, and `docs/progress.md` explains why.

**Write plain English.** Use active voice, short sentences and specific facts. Use no em dash or en dash, and cut filler words and adverbs. `.kiro/steering/writing.md` has the rules for `README.md` and `docs/`.

**Keep the engineering invariants.** `.kiro/steering/engineering-invariants.md` lists REQ-01 to REQ-16: the verifier runs without a model or a network, a kernel error never becomes a passing result, search exhaustion does not prove safety, and model output never sets a measured value or a verdict. The 1.5 mm requirement, the bounds, the units and the result semantics are frozen. A change that breaks an invariant stops and records the conflict.

**Mark each file.** Original source files start with `# SPDX-License-Identifier: EUPL-1.2`. Add no dependency without a reason that the pull request states. A new dependency needs a row in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md), and `tests/test_notices.py` fails the fast gate when the row is missing.

## Pull requests

1. For anything larger than a typo or a missing test, open an issue first and say so in the thread. The maintainer confirms the direction before you spend time on it.
2. Fork the repository and branch from `main`. Open the pull request against `main`.
3. Name the issue number in each commit message. Keep the message plain: no emoji, no tool trailers.
4. Run the three gates that the pre-push hook runs, and `check-web.sh` and `check-design.sh` when you touched `web/`. Paste the final line of each (`OK check-fast: ... tests passed`) into the pull request.
5. Fill in the pull request template. It repeats this checklist.

The maintainer commits to `main` and runs the same gates there. The repository has no hosted CI, so the gates you ran locally are the evidence the review starts from. Review happens when the maintainer has time, and no turnaround is promised.

By opening a pull request you offer your change under EUPL-1.2, the license of this repository. The project asks for no separate agreement.

## Where things live

| Path | What it holds |
|---|---|
| `src/tolerance_arena/` | the package: `oracle.py` (closed-form gap), `fixture.py` and `native.py` (solids and the kernel query), `worker.py` (supervised CAD process), `verify.py` (verdict rules and sweep), `search.py`, `evidence.py` and `replay.py`, `assembly/` (STEP and sidecar), `api.py`, `agents/` (the analyst, its own install group) and `cli.py` |
| `tests/` | pytest suites; `tests/agents/` needs the agents group; `test_repo_contract.py` guards the `.kiro` tree and the license hash |
| `scripts/` | the gates, the mutation harness, evaluation runners, figure and media builders |
| `web/` | the static React and Three.js viewer, with its own `package.json`, lock file and tests |
| `.kiro/` | steering files, feature specs, hooks, agents, skills and settings; this directory must stay tracked |
| `docs/` | `progress.md` (what each command printed, known limits, open work), `development-log.md`, `KIRO_USAGE.md` and the design notes |
| `fixtures/`, `assets/` | sample mechanisms and brand and recorded-run assets |
| `AGENTS.md` | the short index of the project contract |

`AGENTS.md` and `.kiro/steering/` hold the one set of project instructions that every coding tool and every person reads. `tests/test_repo_contract.py` fails if a second, tool-specific instruction file appears. Read the steering files and the spec of the feature you change before you edit. `docs/KIRO_USAGE.md` records only the Kiro sessions that ran. Preparing a `.kiro` file is not a Kiro session, and nobody should describe it as one.

## Reporting a bug or a security problem

Use the bug template in the issue tracker, and attach the output of `arena doctor` and the path of the evidence bundle if you have one. Report a vulnerability through the private channel in [SECURITY.md](SECURITY.md) and never in a public issue.

## Code of Conduct

This project follows the [Contributor Covenant](CODE_OF_CONDUCT.md). By taking part, you agree to it.
