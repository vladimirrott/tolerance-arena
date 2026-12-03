# Security Policy

ToleranceArena reads files it does not control (STEP geometry, sidecar YAML, evidence bundles), starts a CAD kernel in a subprocess, can serve a local HTTP API and can call a model provider through a tool gateway. Security bugs on those paths matter.

## Reporting a Vulnerability

Please do not open a public issue for a security problem.

Report it through GitHub's private vulnerability reporting:
<https://github.com/vladimirrott/tolerance-arena/security/advisories/new>. The report reaches the repository maintainer and nobody else. Vladimir Rotariu (`vladimirrott` on GitHub) reads every one.

If you cannot use that form, open a public issue titled "security report" with no details of the problem and ask for a private channel. The maintainer will open a private advisory and invite you to it.

## What to Include

- a short summary of the problem
- the component and the file or command involved
- exact steps to reproduce it, with the input file if one is needed
- what you expected and what happened
- logs or traces with secrets removed
- the impact as you see it

## What to Expect

ToleranceArena is a prototype that one person maintains, so the response is best effort. No response time is guaranteed. The maintainer acknowledges a report when he reads it, agrees a disclosure date with you, publishes a GitHub security advisory when a fix ships, and credits you in it unless you ask him not to.

## Supported Versions

The latest release tag gets security fixes. A fix ships as a new tag, never as a backport. Until the first tag exists, `main` is the only supported version. To upgrade, check out the new tag and run `uv sync --locked`.

## What Is in Scope

| Area | Where it lives | A report counts when |
|---|---|---|
| The CAD worker subprocess and its limits | `src/tolerance_arena/worker.py`, `native.py` | a query outlives the 10 s deadline without the worker being discarded, input runs code in the parent process, anything but JSON crosses the pipe, provider credentials reach the worker's environment, or a crash turns into a verdict |
| Path handling of STEP and sidecar inputs | `src/tolerance_arena/assembly/` (`step_import.py`, `sidecar.py`, the bundle writer) | a path leaves the directory it should stay in, a symbolic link is followed, the SHA-256 pin in a sidecar is bypassed, or a malformed STEP file produces a verdict instead of a refusal |
| The local API server | `arena serve`, `src/tolerance_arena/api.py` | the server binds an address other than `127.0.0.1`, a request with a foreign Host or Origin header is served, an artifact route returns a file outside the run directory, or the request body cap is bypassed |
| Evidence bundle parsing | `evidence.py`, `replay.py`, `reduce.py`, `report.py` | a crafted bundle makes replay print `match` for a number the kernel did not produce, a bundle value injects Markdown or HTML into `arena report`, or an escape sequence reaches the terminal |
| The agent tool gateway | `src/tolerance_arena/agents/` (`gateway.py`, `provider.py`, `tools.py`, the MCP server) | model output sets a measured number, a verdict or a campaign outcome, a tool outside the allowlist runs, a run exceeds its budget, or `GROQ_API_KEY` appears in a log, record, trace or error message |
| The Kiro tool guard | `src/tolerance_arena/kiro_hooks/` | a dangerous tool call that the guard documents as denied runs anyway |

## What Is Out of Scope

- **The geometric results.** The fixture is synthetic, and each gap is a measurement with a stated tolerance (1e-5 mm between kernel and formula). It certifies no design and gives no safety guarantee. A number that sits inside that tolerance is no vulnerability. A wrong verdict from a code defect is a bug: file it as a public bug report.
- **The wording of an analyst summary.** The phrase screen on model text is a minimal guard on advisory text, and a paraphrase passes it. The campaign outcome comes from stored verdicts, so a misleading sentence in a summary does not change a result.
- **Vulnerabilities inside a dependency** such as OCCT, Strands or Cloudscape. Report those to the dependency's maintainers. If the version pinned in `uv.lock` or `web/package-lock.json` is affected, tell the maintainer here so the pin can move.
- **A model provider's behavior.** What Groq or any other endpoint returns is outside this repository.
- **Exposure you create.** Putting `arena serve` behind a proxy, a tunnel or a port forward removes the loopback protection on purpose.

## Secrets and Dependencies

`GROQ_API_KEY` lives in the process environment and nowhere else. Nothing reads a `.env` file, and `.gitignore` excludes them. `.env.example` holds placeholders. The CAD supervisor removes provider credentials from the worker's environment, and no error message names a key value. This repository has no hosted CI and no scheduled dependency audit of its own, and `uv.lock` and `web/package-lock.json` pin every version. If you find an advisory against a pinned version, report it as described above. [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) lists every locked package.

## Known Limitations

[docs/progress.md](docs/progress.md#known-limits) keeps the list of what is not built or not measured. Four items matter for security work:

- The kernel tolerance was measured on Ubuntu 26.04 only.
- The worker has no process-group supervision, and it does not set the thread-count environment variables.
- The analyst runs in the parent process, and its budget ledger sits in memory.
- Nothing guards against OTLP telemetry from the locked `opentelemetry-sdk`.

## Rules for Contributors

- Never paste a key, a token or a private file into an issue or a pull request.
- Never disclose a vulnerability in public before the maintainer and you agree a date.
